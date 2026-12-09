
`timescale 1ns / 1ps

// ----------------------------------------------------------------------------
// Indexed-reduction extension (CS391R1 final project), enabled by REDSUM_EN.
// Encodings use the RISC-V custom-0 major opcode 0001011 (R-type layout):
//   cfgtab rs1          funct7=0000000 rs2=00000 funct3=000 rd=00000
//       TABBASE <- x[rs1]; invalidates the table-value cache.
//   redsum rd, rs1, rs2 funct7=0000000          funct3=001
//       rd <- sum_{i=0}^{x[rs2]-1} MEM32[TABBASE + 4*MEM32[x[rs1] + 4*i]]
//       (modulo 2^32). Blocking: no other instruction runs until it finishes.
// See docs/ISA_EXTENSION.md for operand, reset and error semantics.
// With REDSUM_EN=0 the custom-0 opcode is an illegal instruction exactly as in
// the original design, and no other behaviour changes.
// CACHE_ENTRIES=0 -> no cache (configuration B); 16/32/64 -> configuration C.
// ----------------------------------------------------------------------------
module control_unit #(
    parameter bit REDSUM_EN     = 1'b1,
    parameter int CACHE_ENTRIES = 0,
    parameter bit VECTOR_EN = 0,
    parameter integer VECTOR_LANES = 4,
    parameter bit PARALLEL_ACCUM = 1
)(
    input wire clk,
    input wire rst,
    output wire error,
    
        
    // axi interface
    output wire [19:0] araddr,
    output wire arvalid,
    input wire arready,

    input wire [31:0] rdata,
    input wire [1:0] rresp,
    input wire rvalid,
    output wire rready,
    
    // write address
    output wire [19:0] awaddr,
    output wire awvalid,
    input wire awready,

    // write data
    output wire [31:0] wdata,
    output wire [3:0] wstrb,
    output wire wvalid,
    input wire wready,

    // write response
    input wire [1:0] bresp,
    input wire bvalid,
    output wire bready,
    
    // exposing register outputs
    output wire [31:0] reg0,
    output wire [31:0] reg1,
    output wire [31:0] reg2,
    output wire [31:0] reg3,
    output wire [31:0] reg4,
    output wire [31:0] reg5,
    output wire [31:0] reg6,
    output wire [31:0] reg7,
    output wire [19:0] vec_araddr,
    output wire vec_arvalid,
    input wire vec_arready,
    input wire [127:0] vec_rdata,
    input wire [1:0] vec_rresp,
    input wire vec_rvalid,
    output wire vec_rready
    );
    
    reg [31:0] current_instruction; // register will contain the instruction
    reg [31:0] pc;
    
    // we have to maintain a state for the instruction now
    localparam READY      = 5'd0;
    localparam FETCHING   = 5'd1;
    localparam EXECUTE    = 5'd2;
    localparam HALT       = 5'd3;
    localparam LOAD_ADDR  = 5'd4;
    localparam LOAD_WAIT  = 5'd5;
    localparam STORE_REQ  = 5'd6;
    localparam STORE_RESP = 5'd7;
    // redsum sequencer states (only reachable when REDSUM_EN=1)
    localparam RS_IDX_ADDR = 5'd8;   // AR for index word  MEM32[ptr]
    localparam RS_IDX_WAIT = 5'd9;   // R  for index word (+cache lookup)
    localparam RS_TAB_ADDR = 5'd10;  // AR for table word  MEM32[TABBASE+4*idx]
    localparam RS_TAB_WAIT = 5'd11;  // R  for table word, accumulate, fill
    localparam RS_DONE     = 5'd12;  // write rd, pc += 4
    
    localparam V_IDX_ADDR=5'd13, V_IDX_WAIT=5'd14, V_TAB_ADDR=5'd15, V_TAB_WAIT=5'd16;
    localparam V_WIDE_ADDR=5'd17, V_WIDE_WAIT=5'd18, V_ACCUM=5'd19;
    localparam V_STORE_REQ=5'd20, V_STORE_RESP=5'd21, V_DONE=5'd22;
    reg [4:0] state;
    reg [31:0] out_base, v_out, v_ptr, v_count, v_table_addr;
    reg [31:0] v_acc [0:3];
    reg [1:0] v_lane;
    reg [127:0] v_buffer;
    wire v_store=(state==V_STORE_REQ)||(state==V_STORE_RESP);
    assign vec_araddr=v_table_addr[19:0];
    assign vec_arvalid=VECTOR_EN && state==V_WIDE_ADDR && !rst;
    assign vec_rready=VECTOR_EN && state==V_WIDE_WAIT && !rst;
    reg aw_done;
    reg w_done;
    
    // redsum datapath registers
    reg [31:0] tab_base;     // set by cfgtab, cleared by reset
    reg [31:0] rs_ptr;       // address of the next index word
    reg [31:0] rs_cnt;       // elements remaining
    reg [31:0] rs_acc;       // running modular sum
    reg [31:0] rs_tab_addr;  // byte address of the pending table word
    reg [31:0] rs_idx;       // index of the pending table word (cache fill key)

    assign araddr = (state == V_IDX_ADDR) ? v_ptr[19:0] :
                    (state == V_TAB_ADDR) ? v_table_addr[19:0]+{16'b0,v_lane,2'b00} :
                    (state == LOAD_ADDR)   ? {mem_addr[19:2], 2'b00} :
                    (state == RS_IDX_ADDR) ? {rs_ptr[19:2], 2'b00} :
                    (state == RS_TAB_ADDR) ? {rs_tab_addr[19:2], 2'b00} :
                                             pc[19:0];
    assign arvalid = ((state == READY) || (state == LOAD_ADDR) ||
                      (state == RS_IDX_ADDR) || (state == RS_TAB_ADDR) ||
                      (state == V_IDX_ADDR) || (state == V_TAB_ADDR)) && !rst;
    assign rready = (state == FETCHING) || (state == LOAD_WAIT) ||
                    (state == RS_IDX_WAIT) || (state == RS_TAB_WAIT) ||
                    (state == V_IDX_WAIT) || (state == V_TAB_WAIT);
    assign awaddr = v_store ? v_out[19:0]+{16'b0,v_lane,2'b00} : {mem_addr[19:2],2'b00};
    assign wdata = v_store ? v_acc[v_lane] : reg_read_2 << (mem_addr[1:0]*8);
    assign awvalid = ((state==STORE_REQ)||(state==V_STORE_REQ)) && !aw_done && !rst;
    assign wvalid = ((state==STORE_REQ)||(state==V_STORE_REQ)) && !w_done && !rst;
    assign bready = (state==STORE_RESP)||(state==V_STORE_RESP);
        
    //setting up instructions and inputs
    wire [6:0] opcode; // RISC V instructions!!
    wire [4:0] rd_sel;
    wire [4:0] rs1_sel;
    wire [4:0] rs2_sel;
    wire [2:0] funct3;
    wire [6:0] funct7;
    wire [31:0] immediate;
    wire [31:0] lui_value;
    wire [31:0] store_immediate;
    wire [31:0] branch_immediate;
    reg [3:0] store_strb;

    assign opcode  = current_instruction[6:0];
    assign rd_sel  = current_instruction[11:7];
    assign funct3  = current_instruction[14:12];
    assign rs1_sel = current_instruction[19:15];
    assign rs2_sel = current_instruction[24:20];
    assign funct7  = current_instruction[31:25];
    assign immediate = {{20{current_instruction[31]}}, current_instruction[31:20]};
    assign lui_value = {current_instruction[31:12], 12'b0};
    assign store_immediate = {{20{current_instruction[31]}}, current_instruction[31:25], current_instruction[11:7]};
    assign branch_immediate = {{19{current_instruction[31]}}, current_instruction[31], current_instruction[7], current_instruction[30:25], current_instruction[11:8], 1'b0};
    
    
    // register file 
    wire [31:0] reg_read_1;
    wire [31:0] reg_read_2;
    wire [31:0] reg_write;
    wire reg_we;
    
    wire [31:0] mem_addr; // load address cacluation
    assign mem_addr = reg_read_1 + ((opcode == 7'b0100011) ? store_immediate : immediate);
    
    wire [31:0] alu_op2;
    
    reg error_reg = 0;
    wire alu_error;

    reg [4:0] alu_control;
    reg use_imm;
    reg use_lui;
    reg writes_register;  
    reg decode_error;
    reg branch_taken; // beq/bne/blt/bge
    reg is_cfgtab;
    reg is_redsum;
    reg is_cfgout, is_redsum4;

    wire [31:0] alu_result;

    assign alu_op2 = use_imm ? immediate : reg_read_2;
    assign reg_write = (state==V_DONE) ? v_acc[0] : (state == RS_DONE) ? rs_acc :
                       (state == LOAD_WAIT) ? load_data : (use_lui ? lui_value : alu_result);
    assign reg_we = ((state == EXECUTE) && writes_register && !decode_error && !alu_error) || ((state == LOAD_WAIT) && rvalid && rready && rresp == 2'b00) ||
                    (state == RS_DONE) || (state == V_DONE);
    
    register_file #(
        .NUM_REG(32),
        .SIZE_REG(32)
    ) registers (
        .clk(clk),
        .rst(rst),
        .we(reg_we),
        .rd(rd_sel),
        .rs(rs1_sel),
        .rt(rs2_sel),
        .write(reg_write),
        .read_1(reg_read_1),
        .read_2(reg_read_2),
        
        .reg0(reg0),
        .reg1(reg1),
        .reg2(reg2),
        .reg3(reg3),
        .reg4(reg4),
        .reg5(reg5),
        .reg6(reg6),
        .reg7(reg7)
    );
    
    
    
    // alu
    alu #(
        .OP_WIDTH(32)
    ) alu_unit (
        .op1(reg_read_1),
        .op2(alu_op2),
        .control(alu_control),
        .res(alu_result),
        .error(alu_error)
    );
    
    assign error = error_reg;

    always_comb begin
        alu_control = 0;  // default *8 was the old default for add
        use_imm = 0;
        use_lui = 0;
        writes_register = 0;
        decode_error = 0;        
        is_cfgtab = 0;
        is_redsum = 0;
        is_cfgout = 0;
        is_redsum4 = 0;

        case (opcode)
            7'b0110011: begin // r type encoding (takes two registers)
                writes_register = 1;

                alu_control = {1'b0, funct7[5], funct3};

                if (funct7 != 7'b0000000 &&
                    funct7 != 7'b0100000)
                    decode_error = 1;

                if (funct7 == 7'b0100000 &&
                    funct3 != 3'b000 &&
                    funct3 != 3'b101)
                    decode_error = 1;

                if (funct3 == 3'b010 || funct3 == 3'b011)
                    decode_error = 1;
            end

            7'b0010011: begin // i type encoding (takes register and immediate)
                writes_register = 1;
                use_imm = 1;

                alu_control = {2'b00, funct3};

                if (funct3 == 3'b001) begin // SLLI
                    if (funct7 != 7'b0000000)
                        decode_error = 1;
                end
                else if (funct3 == 3'b101) begin 
                    if (funct7 == 7'b0000000) // SRLI
                        alu_control = 5;
                    else if (funct7 == 7'b0100000) //SRAI
                        alu_control = 13;
                    else
                        decode_error = 1;
                end

                else if (funct3 == 3'b010 || funct3 == 3'b011) begin
                    decode_error = 1; // SLTI and SLTIU, coming soon...
                end
            end

            7'b0110111: begin // LUI
                writes_register = 1;
                use_lui = 1;
            end
            
            7'b0000011: begin // loads
                if (funct3 != 3'b000 && funct3 != 3'b001 && funct3 != 3'b010)
                    decode_error = 1;
            end
            
            7'b0100011: begin // stores
                if (funct3 != 3'b000 && funct3 != 3'b001 && funct3 != 3'b010)
                    decode_error = 1;
            end
            
            7'b1100011: begin // branches
                if (funct3 != 3'b000 && funct3 != 3'b001 && funct3 != 3'b100 && funct3 != 3'b101)
                    decode_error = 1;
            end

            7'b0001011: begin // custom-0: cfgtab / redsum (rd written in RS_DONE)
                if (!REDSUM_EN || funct7 != 7'b0000000)
                    decode_error = 1;
                else if (funct3 == 3'b000 && rd_sel == 5'd0 && rs2_sel == 5'd0)
                    is_cfgtab = 1;
                else if (funct3 == 3'b001)
                    is_redsum = 1;
                else if (VECTOR_EN && funct3==3'b010 && rd_sel==0 && rs2_sel==0)
                    is_cfgout=1;
                else if (VECTOR_EN && funct3==3'b011)
                    is_redsum4=1;
                else
                    decode_error = 1;
            end
            
            default: begin
                decode_error = 1;
            end
        endcase
    end
    

    always @(posedge clk) begin
        if (rst) begin
            pc <= 0;
            current_instruction <= 0;
            state <= READY;
            error_reg <= 0;
            aw_done <= 0;
            w_done <= 0;
            tab_base <= 0;
            rs_ptr <= 0;
            rs_cnt <= 0;
            rs_acc <= 0;
            rs_tab_addr <= 0;
            rs_idx <= 0;
            out_base<=0; v_out<=0; v_ptr<=0; v_count<=0; v_table_addr<=0;
            v_lane<=0; v_buffer<=0;
            for(integer k=0;k<4;k=k+1) v_acc[k]<=0;
        end
    
        else begin
            case (state)
    
                READY: begin
                    if (arvalid && arready)
                        state <= FETCHING;
                end
    
                FETCHING: begin
                    if (rvalid && rready) begin
                        if (rresp != 2'b00) begin
                            error_reg <= 1;
                            state <= HALT;
                        end
                        else begin
                            current_instruction <= rdata;
                            state <= EXECUTE;
                        end
                    end
                end
    
                EXECUTE: begin
                    if (current_instruction == 32'h00100073) begin
                        state <= HALT;
                    end
                    else if (decode_error || alu_error) begin
                        error_reg <= 1;
                        state <= HALT;
                    end
                    else if(is_cfgout) begin
                        out_base<=reg_read_1; pc<=pc+4; state<=READY;
                    end
                    else if(is_redsum4) begin
                        if(reg_read_1[1:0]!=0 || tab_base[3:0]!=0 || out_base[1:0]!=0) begin
                            error_reg<=1; state<=HALT;
                        end else begin
                            v_out<=out_base; v_ptr<=reg_read_1; v_count<=reg_read_2;
                            v_lane<=0; aw_done<=0; w_done<=0;
                            for(integer k=0;k<4;k=k+1) v_acc[k]<=0;
                            state<=(reg_read_2==0)?V_STORE_REQ:V_IDX_ADDR;
                        end
                    end
                    else if (is_cfgtab) begin // cache invalidation is driven combinationally
                        tab_base <= reg_read_1;
                        pc <= pc + 4;
                        state <= READY;
                    end
                    else if (is_redsum) begin
                        // operands are latched here, so rd may overlap rs1/rs2
                        if (reg_read_1[1:0] != 2'b00 || tab_base[1:0] != 2'b00) begin
                            error_reg <= 1;   // misaligned index list or table
                            state <= HALT;
                        end
                        else begin
                            rs_ptr <= reg_read_1;
                            rs_cnt <= reg_read_2;
                            rs_acc <= 0;
                            state  <= (reg_read_2 == 0) ? RS_DONE : RS_IDX_ADDR;
                        end
                    end
                    else if (opcode == 7'b0000011) begin // load instruction
                        state <= LOAD_ADDR;
                    end
                    else if (opcode == 7'b0100011) begin // store instruction
                        aw_done <= 0;
                        w_done <= 0;
                        state <= STORE_REQ;
                    end
                    else if (opcode == 7'b1100011) begin // branching instruction
                        if (branch_taken)
                            pc <= pc + branch_immediate;
                        else
                            pc <= pc + 4;
                        state <= READY;
                    end
                    else begin
                        pc <= pc + 4;
                        state <= READY;
                    end
                end
                
                LOAD_ADDR: begin
                    if (arvalid && arready)
                        state <= LOAD_WAIT;
                end
                
                LOAD_WAIT: begin
                    if (rvalid && rready) begin
                        if (rresp != 2'b00) begin
                            error_reg <= 1;
                            state <= HALT;
                        end
                        else begin
                            pc <= pc + 4;
                            state <= READY;
                        end
                    end
                end
                
                STORE_REQ: begin
                    if (awvalid && awready)
                        aw_done <= 1;
                    if (wvalid && wready)
                        w_done <= 1;
                    if (aw_done && w_done)
                        state <= STORE_RESP;
                end
                
                STORE_RESP: begin
                    if (bvalid && bready) begin
                        if (bresp != 2'b00) begin
                            error_reg <= 1;
                            state <= HALT;
                        end
                        else begin
                            pc <= pc + 4;
                            state <= READY;
                        end
                    end
                end
    
                RS_IDX_ADDR: begin
                    if (arvalid && arready)
                        state <= RS_IDX_WAIT;
                end

                RS_IDX_WAIT: begin
                    if (rvalid && rready) begin
                        if (rresp != 2'b00) begin
                            error_reg <= 1;
                            state <= HALT;
                        end
                        else begin
                            rs_ptr      <= rs_ptr + 4;
                            rs_idx      <= rdata;
                            rs_tab_addr <= tab_base + {rdata[29:0], 2'b00};
                            if (cache_hit) begin   // table read skipped
                                rs_acc <= rs_acc + cache_data;
                                rs_cnt <= rs_cnt - 1;
                                state  <= (rs_cnt == 1) ? RS_DONE : RS_IDX_ADDR;
                            end
                            else
                                state <= RS_TAB_ADDR;
                        end
                    end
                end

                RS_TAB_ADDR: begin
                    if (arvalid && arready)
                        state <= RS_TAB_WAIT;
                end

                RS_TAB_WAIT: begin
                    if (rvalid && rready) begin
                        if (rresp != 2'b00) begin
                            error_reg <= 1;
                            state <= HALT;
                        end
                        else begin
                            rs_acc <= rs_acc + rdata;
                            rs_cnt <= rs_cnt - 1;
                            state  <= (rs_cnt == 1) ? RS_DONE : RS_IDX_ADDR;
                        end
                    end
                end

                RS_DONE: begin   // rd <- rs_acc via reg_we/reg_write above
                    pc <= pc + 4;
                    state <= READY;
                end

                V_IDX_ADDR: if(arvalid && arready) state<=V_IDX_WAIT;
                V_IDX_WAIT: if(rvalid && rready) begin
                    if(rresp!=0 || rdata[31:12]!=0) begin error_reg<=1;state<=HALT;end
                    else begin
                        v_table_addr<=tab_base+{rdata[27:0],4'b0};
                        v_ptr<=v_ptr+4;v_lane<=0;
                        state<=(VECTOR_LANES==4)?V_WIDE_ADDR:V_TAB_ADDR;
                    end
                end
                V_TAB_ADDR: if(arvalid && arready) state<=V_TAB_WAIT;
                V_TAB_WAIT: if(rvalid && rready) begin
                    if(rresp!=0) begin error_reg<=1;state<=HALT;end
                    else begin
                        v_acc[v_lane]<=v_acc[v_lane]+rdata;
                        if(v_lane!=3) begin v_lane<=v_lane+1;state<=V_TAB_ADDR;end
                        else begin
                            v_count<=v_count-1;v_lane<=0;
                            state<=(v_count==1)?V_STORE_REQ:V_IDX_ADDR;
                        end
                    end
                end
                V_WIDE_ADDR: if(vec_arvalid && vec_arready) state<=V_WIDE_WAIT;
                V_WIDE_WAIT: if(vec_rvalid && vec_rready) begin
                    if(vec_rresp!=0) begin error_reg<=1;state<=HALT;end
                    else if(PARALLEL_ACCUM) begin
                        // Four feature sums updated on the SAME edge.
                        for(integer k=0;k<4;k=k+1)
                            v_acc[k]<=v_acc[k]+vec_rdata[32*k+:32];
                        v_count<=v_count-1;v_lane<=0;
                        state<=(v_count==1)?V_STORE_REQ:V_IDX_ADDR;
                    end else begin v_buffer<=vec_rdata;v_lane<=0;state<=V_ACCUM;end
                end
                V_ACCUM: begin
                    // Same wide memory, one accumulator update per cycle.
                    v_acc[v_lane]<=v_acc[v_lane]+v_buffer[32*v_lane+:32];
                    if(v_lane!=3) v_lane<=v_lane+1;
                    else begin
                        v_count<=v_count-1;v_lane<=0;
                        state<=(v_count==1)?V_STORE_REQ:V_IDX_ADDR;
                    end
                end
                V_STORE_REQ: begin
                    if(awvalid && awready) aw_done<=1;
                    if(wvalid && wready) w_done<=1;
                    if(aw_done && w_done) state<=V_STORE_RESP;
                end
                V_STORE_RESP: if(bvalid && bready) begin
                    if(bresp!=0) begin error_reg<=1;state<=HALT;end
                    else if(v_lane==3) state<=V_DONE;
                    else begin v_lane<=v_lane+1;aw_done<=0;w_done<=0;state<=V_STORE_REQ;end
                end
                V_DONE: begin pc<=pc+4;state<=READY;end
                HALT: begin
                    state <= HALT;
                end
    
                default: begin
                    error_reg <= 1;
                    state <= HALT;
                end
    
            endcase
        end
    end
    
    // optional table-value cache (configuration C)
    wire        cache_hit;
    wire [31:0] cache_data;
    wire        cache_inval = (state == EXECUTE) && is_cfgtab && !decode_error;
    wire        cache_fill  = (state == RS_TAB_WAIT) && rvalid && rready && (rresp == 2'b00);

    generate
        if (REDSUM_EN && CACHE_ENTRIES > 0) begin : g_cache
            redsum_cache #(.ENTRIES(CACHE_ENTRIES), .KEY_W(18)) table_cache (
                .clk(clk), .rst(rst), .inval(cache_inval),
                .lookup_idx(rdata), .hit(cache_hit), .hit_data(cache_data),
                .fill_en(cache_fill), .fill_idx(rs_idx), .fill_data(rdata)
            );
        end
        else begin : g_nocache
            assign cache_hit  = 1'b0;
            assign cache_data = 32'h0;
        end
    endgenerate

    // loads
    wire [31:0] shifted_data;
    reg [31:0] load_data;
    
    assign shifted_data = rdata >> (mem_addr[1:0] * 8);
    assign wstrb = v_store ? 4'b1111 : store_strb;
    always_comb begin
        load_data = 0;
        branch_taken = 0;
        store_strb = 4'b0000;

        case (funct3)
            3'b000: load_data = {{24{shifted_data[7]}}, shifted_data[7:0]};
            3'b001: load_data = {{16{shifted_data[15]}}, shifted_data[15:0]};
            3'b010: load_data = rdata;
            default: load_data = 0;
        endcase
        
        case (funct3)
            3'b000: store_strb = 4'b0001 << mem_addr[1:0]; // SB
            3'b001: store_strb = 4'b0011 << mem_addr[1:0]; // SH
            3'b010: store_strb = 4'b1111; // SW
        endcase
        
        case (funct3)
            3'b000: branch_taken = (reg_read_1 == reg_read_2);  // BEQ
            3'b001: branch_taken = (reg_read_1 != reg_read_2);  // BNE
            3'b100: branch_taken = ($signed(reg_read_1) < $signed(reg_read_2)); // BLT
            3'b101: branch_taken = ($signed(reg_read_1) >= $signed(reg_read_2)); // BGE
        endcase
    end

    
endmodule
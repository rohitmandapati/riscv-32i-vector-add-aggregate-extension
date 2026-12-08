`timescale 1ns / 1ps

module register_file #(
    parameter NUM_REG = 32,
    parameter SIZE_REG = 32 // to use this to parametrize r_sel, requires $clog2 (ceiling of log base 2)
)(
    input wire clk,
    input wire rst,
    input wire we,
    
    // selection wires, use log of NUM_REG to parametrize these widths
    // $clog2 works at compile time, replaces it with a constant
    input wire [$clog2(NUM_REG)-1:0] rd, // write destination
    input wire [$clog2(NUM_REG)-1:0] rs, // first read output
    input wire [$clog2(NUM_REG)-1:0] rt, // second read output
    
    input wire [SIZE_REG-1:0] write,
    output wire [SIZE_REG-1:0] read_1,
    output wire [SIZE_REG-1:0] read_2,
    
    
    
    // for control unit test bench
    output wire [SIZE_REG-1:0] reg0,
    output wire [SIZE_REG-1:0] reg1,
    output wire [SIZE_REG-1:0] reg2,
    output wire [SIZE_REG-1:0] reg3,
    output wire [SIZE_REG-1:0] reg4,
    output wire [SIZE_REG-1:0] reg5,
    output wire [SIZE_REG-1:0] reg6,
    output wire [SIZE_REG-1:0] reg7
    );
    
    reg [SIZE_REG-1:0] regs [0:NUM_REG-1]; // instantiates NUM_REG registers of size SIZE_REG in "regs"
    
    assign read_1 = (rs == 0) ? 0 : regs[rs]; // default is 0 if not assigned now, gaurantees
    assign read_2 = (rt == 0) ? 0 : regs[rt];
    
    assign reg0  = 0;
    assign reg1  = regs[1];
    assign reg2  = regs[2];
    assign reg3  = regs[3];
    assign reg4  = regs[4];
    assign reg5  = regs[5];
    assign reg6  = regs[6];
    assign reg7  = regs[7];
    
    integer i;
    
    always @ (posedge clk) begin
        if (rst) begin
            // reset behavior, set all registers to 0
            for (i=0; i < NUM_REG; i = i+1) begin
                regs[i] <= 0;
            end
        end
        else if (we == 1 && rd != 0) begin
            // write behavior
            regs[rd] <= write;
        end
            
    
    end
        
    
endmodule
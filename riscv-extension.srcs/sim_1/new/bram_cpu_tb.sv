`timescale 1ns / 1ps

module bram_cpu_tb;

    reg clk;
    reg rst;
    reg bram_rst;

    //read ports:

    // AXI read addr
    wire [19:0] araddr;
    wire arvalid;
    wire arready;

    // AXI read data
    wire [31:0] rdata;
    wire [1:0] rresp;
    wire rvalid;
    wire rready;
    
    
    // write ports:
    wire [19:0] cpu_awaddr;
    wire cpu_awvalid;
    wire [31:0] cpu_wdata;
    wire [3:0] cpu_wstrb;
    wire cpu_wvalid;
    wire cpu_bready;
    reg loading;

    // AXI write address
    reg [19:0] awaddr;
    reg awvalid;
    wire awready;
    
    // AXI write data
    reg [31:0] wdata;
    reg wvalid;
    wire wready;
    
    // AXI write response
    reg bready;
    wire bvalid;
    wire [1:0] bresp;

    // CPU outputs
    wire ready;
    wire error;
    
    task write_word(input [19:0] address, input [31:0] data); // simple repetive write to BRAM task to load instructions, use for testing next
        reg addr_done;
        reg data_done;
        begin
            @(negedge clk);
            awaddr = address;
            wdata = data;
            awvalid = 1;
            wvalid = 1;
            bready = 0;
            addr_done = 0;
            data_done = 0;
            
            while (!addr_done || !data_done) begin
                @(posedge clk);
                if (awvalid && awready)
                    addr_done = 1;
                if (wvalid && wready)
                    data_done = 1;
                @(negedge clk);
    
                if (addr_done)
                    awvalid = 0;
                if (data_done)
                    wvalid = 0;
            end
    
            // wait for the write response, won't start next write until this is complete
            bready = 1;
    
            @(posedge clk);
            while (bvalid !== 1'b1)
                @(posedge clk);
    
            @(negedge clk);
            bready = 0;
        end
    
    endtask

    control_unit dut (
        .clk(clk),
        .rst(rst),
        .error(error),
    
        .araddr(araddr),
        .arvalid(arvalid),
        .arready(arready),
    
        .rdata(rdata),
        .rresp(rresp),
        .rvalid(rvalid),
        .rready(rready),
        
        .awaddr(cpu_awaddr),
        .awvalid(cpu_awvalid),
        .awready(awready),

        .wdata(cpu_wdata),
        .wstrb(cpu_wstrb),
        .wvalid(cpu_wvalid),
        .wready(wready),

        .bresp(bresp),
        .bvalid(bvalid),
        .bready(cpu_bready),
    
        .reg0(),
        .reg1(),
        .reg2(),
        .reg3(),
        .reg4(),
        .reg5(),
        .reg6(),
        .reg7()
    );

    axi_bram_ctrl_0 bram (
        .s_axi_aclk(clk),
        .s_axi_aresetn(~bram_rst),
        .s_axi_araddr(araddr),
        .s_axi_arprot(3'b000),
        .s_axi_arvalid(arvalid),
        .s_axi_arready(arready),
        .s_axi_rdata(rdata),
        .s_axi_rresp(rresp),
        .s_axi_rvalid(rvalid),
        .s_axi_rready(rready),

        .s_axi_awaddr(loading ? awaddr : cpu_awaddr),
        .s_axi_awprot(3'b000),
        .s_axi_awvalid(loading ? awvalid : cpu_awvalid),
        .s_axi_awready(awready),
        .s_axi_wdata(loading ? wdata : cpu_wdata),
        .s_axi_wstrb(loading ? 4'b1111 : cpu_wstrb),
        .s_axi_wvalid(loading ? wvalid : cpu_wvalid),
        .s_axi_wready(wready),
        .s_axi_bready(loading ? bready : cpu_bready),
        .s_axi_bresp(bresp),
        .s_axi_bvalid(bvalid)
    );

    always #5ns clk = ~clk;


    reg [7:0] program_bytes [0:1023]; // store bytes from hex file here
    
    
    initial begin
        clk = 0;
        rst = 1;
        bram_rst = 1;
        loading = 1;
    
        awaddr = 0;
        awvalid = 0;
        wdata = 0;
        wvalid = 0;
        bready = 0;
    
        $readmemh("binary_search.hex", program_bytes); // load program bytes from the supplied file

        // release BRAM reset
        repeat (5) @(negedge clk);
        bram_rst = 0;
    
        repeat (5) @(negedge clk);
    
        // write all instructions into BRAM, write the bytes backwards because we want little endian
        for (integer i = 0; i < 1024; i = i + 4) begin
            write_word(i[19:0], {
                program_bytes[i+3],
                program_bytes[i+2],
                program_bytes[i+1],
                program_bytes[i]
            });
        end

        // start the CPU
        @(negedge clk);
        loading = 0; // bram can start writing to CPU 
        rst = 0;
        // wait for the CPU to halt
        wait (dut.state == 2'd3);
        #20; // need to display halt
    
        // print the outputs
        $display("Program finished");
        $display("PC = %h", dut.pc);
        $display("error = %b", error);
        for (integer i = 0; i < 32; i = i + 1) begin
            $display("x%0d = %h", i, dut.registers.regs[i]);
        end
    
        $finish;
    end


integer cycles = 0;
integer instructions = 0;

// AXI transactions
integer axi_reads = 0;
integer axi_read_responses = 0;
integer axi_write_addresses = 0;
integer axi_write_data = 0;
integer axi_writes_completed = 0;

// Read latency
integer read_start_cycle = 0;
integer total_read_latency = 0;
integer read_wait_cycles = 0;

bit read_pending = 0;
bit results_printed = 0;

always @(posedge clk) begin
    if (loading || rst) begin
        cycles <= 0;
        instructions <= 0;
        axi_reads <= 0;
        axi_read_responses <= 0;
        axi_write_addresses <= 0;
        axi_write_data <= 0;
        axi_writes_completed <= 0;
        read_start_cycle <= 0;
        total_read_latency <= 0;
        read_wait_cycles <= 0;
        read_pending <= 0;
        results_printed <= 0;
    end

    else if (!results_printed) begin
        if (dut.state != 3'd3) begin
            cycles <= cycles + 1;

            // EXECUTE state (including EBREAK)
            if (dut.state == 3'd2)
                instructions <= instructions + 1;

            if (arvalid && arready) begin
                axi_reads <= axi_reads + 1;
                read_start_cycle <= cycles;
                read_pending <= 1;
            end

            if (read_pending && !rvalid)
                read_wait_cycles <= read_wait_cycles + 1;

            if (rvalid && rready) begin
                axi_read_responses <= axi_read_responses + 1;
                if (read_pending) begin
                    total_read_latency <= total_read_latency +
                                          (cycles - read_start_cycle);
                    read_pending <= 0;
                end
            end

            if (cpu_awvalid && awready)
                axi_write_addresses <= axi_write_addresses + 1;

            if (cpu_wvalid && wready)
                axi_write_data <= axi_write_data + 1;

            if (bvalid && cpu_bready)
                axi_writes_completed <= axi_writes_completed + 1;
        end

        else begin
            results_printed <= 1;

            $display("\nLab 4 CPU Performance");
            $display("Cycles: %0d", cycles);
            $display("Execution time (us): %f", cycles * 0.01);
            $display("Instructions: %0d", instructions);
            $display("AXI read requests: %0d", axi_reads);
            $display("AXI read responses: %0d", axi_read_responses);
            $display("AXI write addresses: %0d", axi_write_addresses);
            $display("AXI write data: %0d", axi_write_data);
            $display("AXI completed writes: %0d", axi_writes_completed);
            $display("Total AXI read latency: %0d cycles", total_read_latency);
            $display("Read wait cycles: %0d", read_wait_cycles);
            $display("Result x10: %h", dut.registers.regs[10]);
            $display("Result x11: %h", dut.registers.regs[11]);
            $display("Error: %b", error);
        end
    end
end


endmodule
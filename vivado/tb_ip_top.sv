`timescale 1ns / 1ps
// ============================================================================
// tb_ip_top -- same CPU, but memory is the real Xilinx axi_bram_ctrl_0 IP
// (AXI4-Lite, from riscv-extension.srcs/.../axi_bram_ctrl_0.xci). For Vivado
// xsim only. NOT YET RUN IN VIVADO: no Vivado on the development machine.
// Its own logic was checked in Verilator by substituting the behavioral
// model for the IP (scripts/check_ip_tb_logic.py).
//
// Host initialisation: the memory image (+MEM=file) is written through the
// IP's AXI write channel while the CPU is held in reset (like the original
// bram_cpu_tb.sv). Counters are held at zero during this phase, so host
// initialisation is never counted. After EBREAK the testbench reads
// MEM[RESULT_ADDR] back through AXI to check the stored result.
//
// Prints the same "RESULT key=value ..." line as sim/tb_top.sv.
//
// Watchdog: an independent counter of ALL clock edges, with a budget per
// phase (init = reset + AXI preload, exec = CPU run, readback = final AXI
// read of the result). If a phase exceeds its budget (e.g. a stalled AXI
// handshake), the testbench reports pass=0 watchdog=<phase> and finishes.
// Budgets: +WD_INIT (default 64*LOAD_WORDS+1000 edges), +WD_EXEC
// (default MAXCYC+1000), +WD_READ (default 1000).
// ============================================================================
module tb_ip_top #(
    parameter bit REDSUM_EN     = 1'b1,
    parameter int CACHE_ENTRIES = 0
);
    reg clk = 0, rst = 1, bram_rst = 1, loading = 1, host_rd = 0;
    always #5 clk = ~clk;

    wire [19:0] c_araddr, c_awaddr;
    wire c_arvalid, c_rready, c_awvalid, c_wvalid, c_bready;
    wire [31:0] c_wdata;
    wire [3:0] c_wstrb;
    wire arready, rvalid, awready, wready, bvalid, error;
    wire [31:0] rdata;
    wire [1:0] rresp, bresp;

    reg [19:0] h_awaddr = 0, h_araddr = 0;
    reg [31:0] h_wdata = 0;
    reg h_awvalid = 0, h_wvalid = 0, h_bready = 0, h_arvalid = 0, h_rready = 0;

`ifdef ORIGINAL_CPU
    control_unit dut (            // baseline/rohit_13661534 (parameterless)
`else
    control_unit #(.REDSUM_EN(REDSUM_EN), .CACHE_ENTRIES(CACHE_ENTRIES)) dut (
`endif
        .clk(clk), .rst(rst), .error(error),
        .araddr(c_araddr), .arvalid(c_arvalid), .arready(arready),
        .rdata(rdata), .rresp(rresp), .rvalid(rvalid), .rready(c_rready),
        .awaddr(c_awaddr), .awvalid(c_awvalid), .awready(awready),
        .wdata(c_wdata), .wstrb(c_wstrb), .wvalid(c_wvalid), .wready(wready),
        .bresp(bresp), .bvalid(bvalid), .bready(c_bready),
        .reg0(), .reg1(), .reg2(), .reg3(), .reg4(), .reg5(), .reg6(), .reg7()
    );

    wire [19:0] araddr  = host_rd ? h_araddr  : c_araddr;
    wire        arvalid = host_rd ? h_arvalid : c_arvalid;
    wire        rready  = host_rd ? h_rready  : c_rready;

    axi_bram_ctrl_0 bram (
        .s_axi_aclk(clk), .s_axi_aresetn(~bram_rst),
        .s_axi_araddr(araddr), .s_axi_arprot(3'b000), .s_axi_arvalid(arvalid), .s_axi_arready(arready),
        .s_axi_rdata(rdata), .s_axi_rresp(rresp), .s_axi_rvalid(rvalid), .s_axi_rready(rready),
        .s_axi_awaddr(loading ? h_awaddr : c_awaddr), .s_axi_awprot(3'b000),
        .s_axi_awvalid(loading ? h_awvalid : c_awvalid), .s_axi_awready(awready),
        .s_axi_wdata(loading ? h_wdata : c_wdata), .s_axi_wstrb(loading ? 4'b1111 : c_wstrb),
        .s_axi_wvalid(loading ? h_wvalid : c_wvalid), .s_axi_wready(wready),
        .s_axi_bresp(bresp), .s_axi_bvalid(bvalid), .s_axi_bready(loading ? h_bready : c_bready)
    );

    reg [31:0] img [0:262143];
    string memfile, resfile;
    int rfd;
    longint expect_val, idx_lo, idx_hi, tab_lo, tab_hi, result_addr;
    int load_words, maxcyc;

    task automatic host_write(input [19:0] a, input [31:0] d);
        bit ad, dd;
        @(negedge clk);
        h_awaddr = a; h_wdata = d; h_awvalid = 1; h_wvalid = 1; ad = 0; dd = 0;
        while (!ad || !dd) begin
            @(posedge clk);
            if (h_awvalid && awready) ad = 1;
            if (h_wvalid && wready) dd = 1;
            @(negedge clk);
            if (ad) h_awvalid = 0;
            if (dd) h_wvalid = 0;
        end
        h_bready = 1;
        do @(posedge clk); while (!bvalid);
        @(negedge clk); h_bready = 0;
    endtask

    task automatic host_read(input [19:0] a, output [31:0] d);
        @(negedge clk);
        h_araddr = a; h_arvalid = 1;
        do @(posedge clk); while (!arready);
        @(negedge clk); h_arvalid = 0; h_rready = 1;
        while (!rvalid) @(posedge clk);
        d = rdata;
        @(negedge clk); h_rready = 0;
    endtask

    localparam [3:0] S_READY = 4'd0, S_EXECUTE = 4'd2, S_HALT = 4'd3;
    wire [3:0] state = 4'(dut.state);
    // Measurement counters: explicitly initialised, and held at zero while the
    // CPU is in reset or memory is being preloaded. Counting starts on the
    // first rising edge after rst and loading drop together (same negedge),
    // and stops when the CPU reaches HALT, exactly as in sim/tb_top.sv.
    longint cycles = 0, instrs = 0, ar_fetch = 0, ar_idx = 0, ar_tab = 0, ar_other = 0, c_hit = 0, c_miss = 0;

    always @(posedge clk) begin
        if (rst || loading) begin
            cycles <= 0; instrs <= 0; ar_fetch <= 0; ar_idx <= 0;
            ar_tab <= 0; ar_other <= 0; c_hit <= 0; c_miss <= 0;
        end
        else if (state != S_HALT) begin
            cycles <= cycles + 1;
            if (state == S_EXECUTE) instrs <= instrs + 1;
            if (c_arvalid && arready && !host_rd) begin
                if (state == S_READY) ar_fetch <= ar_fetch + 1;
                else if (c_araddr >= idx_lo && c_araddr < idx_hi) ar_idx <= ar_idx + 1;
                else if (c_araddr >= tab_lo && c_araddr < tab_hi) ar_tab <= ar_tab + 1;
                else ar_other <= ar_other + 1;
            end
`ifndef ORIGINAL_CPU
            if (CACHE_ENTRIES > 0 && state == 4'd9 && rvalid && c_rready && rresp == 2'b00) begin
                if (dut.cache_hit) c_hit <= c_hit + 1; else c_miss <= c_miss + 1;
            end
`endif
        end
    end

    // ---------------- independent watchdog ----------------
    localparam int PH_INIT = 0, PH_EXEC = 1, PH_READ = 2;
    int     phase = PH_INIT;
    longint edges = 0, phase_start = 0;
    longint wd_lim [3] = '{64'd1 << 40, 64'd1 << 40, 64'd1 << 40};   // set at time 0 below
    bit     reported = 0;
    function automatic string phase_name(int ph);
        return ph == PH_INIT ? "init" : ph == PH_EXEC ? "exec" : "readback";
    endfunction

    task automatic report(input bit pass, input bit [31:0] memres, input string wd);
        longint x10;
        if (reported) return;
        reported = 1;
        x10 = longint'(dut.registers.regs[10]);
        if ($value$plusargs("RESULT_FILE=%s", resfile)) begin
            rfd = $fopen(resfile, "w");
            $fdisplay(rfd, "RESULT pass=%0d cycles=%0d instrs=%0d ar_fetch=%0d ar_idx=%0d ar_tab=%0d ar_other=%0d cache_hits=%0d cache_misses=%0d error=%0d x10=%08h mem_result=%08h timeout=%0d watchdog=%s",
                      pass, cycles, instrs, ar_fetch, ar_idx, ar_tab, ar_other, c_hit, c_miss, error, x10, memres, state != S_HALT, wd);
            $fclose(rfd);
        end
        $display("RESULT pass=%0d cycles=%0d instrs=%0d ar_fetch=%0d ar_idx=%0d ar_tab=%0d ar_other=%0d cache_hits=%0d cache_misses=%0d error=%0d x10=%08h mem_result=%08h timeout=%0d watchdog=%s memory=xilinx_axi_bram_ctrl_ip",
                 pass, cycles, instrs, ar_fetch, ar_idx, ar_tab, ar_other, c_hit, c_miss, error, x10, memres, state != S_HALT, wd);
    endtask

    always @(posedge clk) begin
        edges <= edges + 1;
        if (!reported && edges - phase_start > wd_lim[phase]) begin
            $display("ERROR: WATCHDOG expired in phase %s after %0d clock edges (budget %0d): stalled AXI transaction or hung CPU",
                     phase_name(phase), edges - phase_start, wd_lim[phase]);
            report(0, 32'h0, phase_name(phase));
            $finish;
        end
    end

    initial begin
        reg [31:0] memres;
        longint x10;
        bit pass;
        for (int i = 0; i < 262144; i++) img[i] = 0;
        if ($value$plusargs("MEM=%s", memfile)) $readmemh(memfile, img);
        if (!$value$plusargs("EXPECT=%h", expect_val)) expect_val = -1;
        if (!$value$plusargs("LOAD_WORDS=%d", load_words)) load_words = 'h2002;   // through 0x8004
        if (!$value$plusargs("MAXCYC=%d", maxcyc)) maxcyc = 2000000;
        if (!$value$plusargs("IDX_LO=%h", idx_lo)) idx_lo = 'h2000;
        if (!$value$plusargs("IDX_HI=%h", idx_hi)) idx_hi = 'h4000;
        if (!$value$plusargs("TAB_LO=%h", tab_lo)) tab_lo = 'h4000;
        if (!$value$plusargs("TAB_HI=%h", tab_hi)) tab_hi = 'h8000;
        if (!$value$plusargs("RESULT_ADDR=%h", result_addr)) result_addr = 'h8000;
        if (!$value$plusargs("WD_INIT=%d", wd_lim[PH_INIT])) wd_lim[PH_INIT] = 64 * longint'(load_words) + 1000;
        if (!$value$plusargs("WD_EXEC=%d", wd_lim[PH_EXEC])) wd_lim[PH_EXEC] = longint'(maxcyc) + 1000;
        if (!$value$plusargs("WD_READ=%d", wd_lim[PH_READ])) wd_lim[PH_READ] = 1000;
        repeat (5) @(negedge clk);
        bram_rst = 0;
        repeat (5) @(negedge clk);
        for (int i = 0; i < load_words; i++) host_write(20'(4 * i), img[i]);
        @(negedge clk);
        loading = 0;
        rst = 0;
        phase_start = edges; phase = PH_EXEC;
        fork
            wait (state == S_HALT);
            wait (cycles >= maxcyc);
        join_any
        repeat (3) @(posedge clk);
        phase_start = edges; phase = PH_READ;
        host_rd = 1;
        host_read(20'(result_addr), memres);
        x10 = longint'(dut.registers.regs[10]);
        pass = (state == S_HALT) && !error && (expect_val == -1 ||
               (x10 == (expect_val & 'hFFFFFFFF) && memres == 32'(expect_val)));
        report(pass, memres, "none");
        $finish;
    end
endmodule

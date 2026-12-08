`timescale 1ns / 1ps
// ============================================================================
// tb_top -- self-checking testbench: RTL CPU + BEHAVIORAL AXI4-Lite memory.
//
// Build-time:  -DORIGINAL_CPU instantiates the unmodified Rohit control_unit
//              (no parameters). Otherwise -GREDSUM_EN / -GCACHE_ENTRIES.
// Run-time plusargs (memory-model knobs are documented in axi_lite_mem_model):
//   +MEM=file.hex        memory image (backdoor, zero CPU time)
//   +EXPECT=hex          expected x10 AND expected MEM32[RESULT_ADDR]
//   +EXPECT_ERR=0|1      expected value of the CPU error output at halt
//   +EXPECT_X10=hex      expected x10 only (used by error-path tests)
//   +NO_RESULT_CHECK     skip the result checks (error-path tests)
//   +RESULT_ADDR=hex     default 8000
//   +IDX_LO/+IDX_HI/+TAB_LO/+TAB_HI=hex  byte ranges [lo,hi) used to classify
//                        data reads as index / table reads
//   +KSTART/+KEND=hex    PCs bounding the "kernel" window (optional)
//   +RESET_AT=n          assert CPU+memory reset at execution cycle n for
//                        +RESET_LEN cycles, then restart; +RESET_FLAG=hex word
//                        address written to 1 (backdoor) during that reset
//   +MAXCYC=n            timeout (default 5,000,000)
//   +VCD=file            dump waveform
//
// Timing boundary (cycles): counted on every rising edge with rst=0 and
// state != HALT, from the first fetch at PC 0 after reset release up to and
// including the cycle that executes EBREAK. Host initialisation ($readmemh)
// happens before time 0 and is never counted.
// ============================================================================
module tb_top #(
    parameter bit REDSUM_EN     = 1'b1,
    parameter int CACHE_ENTRIES = 0
);
    reg clk = 0;
    reg rst = 1;
    always #5 clk = ~clk;   // 100 MHz simulated clock (assumption, not Fmax)

    wire [19:0] araddr, awaddr;
    wire arvalid, arready, rvalid, rready, awvalid, awready, wvalid, wready, bvalid, bready;
    wire [31:0] rdata, wdata;
    wire [1:0] rresp, bresp;
    wire [3:0] wstrb;
    wire error;

`ifdef ORIGINAL_CPU
    control_unit dut (
`else
    control_unit #(.REDSUM_EN(REDSUM_EN), .CACHE_ENTRIES(CACHE_ENTRIES)) dut (
`endif
        .clk(clk), .rst(rst), .error(error),
        .araddr(araddr), .arvalid(arvalid), .arready(arready),
        .rdata(rdata), .rresp(rresp), .rvalid(rvalid), .rready(rready),
        .awaddr(awaddr), .awvalid(awvalid), .awready(awready),
        .wdata(wdata), .wstrb(wstrb), .wvalid(wvalid), .wready(wready),
        .bresp(bresp), .bvalid(bvalid), .bready(bready),
        .reg0(), .reg1(), .reg2(), .reg3(), .reg4(), .reg5(), .reg6(), .reg7()
    );

    axi_lite_mem_model mem (
        .clk(clk), .aresetn(!rst),
        .araddr(araddr), .arvalid(arvalid), .arready(arready),
        .rdata(rdata), .rresp(rresp), .rvalid(rvalid), .rready(rready),
        .awaddr(awaddr), .awvalid(awvalid), .awready(awready),
        .wdata(wdata), .wstrb(wstrb), .wvalid(wvalid), .wready(wready),
        .bresp(bresp), .bvalid(bvalid), .bready(bready)
    );

    // ---------------- configuration ----------------
    longint expect_val, expect_x10, result_addr, idx_lo, idx_hi, tab_lo, tab_hi, kstart, kend, reset_flag;
    int expect_err, maxcyc, reset_at, reset_len;
    bit check_result;
    string vcd;

    localparam [3:0] S_READY = 4'd0, S_EXECUTE = 4'd2, S_HALT = 4'd3;
    wire [3:0] state = 4'(dut.state);

    // ---------------- counters ----------------
    longint cycles, instrs, k_cycles, k_instrs;
    longint ar_fetch, ar_idx, ar_tab, ar_other, r_hs, aw_hs, w_hs, b_hs;
    longint k_ar_fetch, k_ar_idx, k_ar_tab;
    longint c_hit, c_miss, proto_err, resets_done;
    int reset_state = -1;   // CPU state when the injected reset was asserted
    bit in_kernel, k_seen_end;

    // previous-cycle values for AXI stability checks
    reg p_arv, p_arr, p_awv, p_awr, p_wv, p_wr, p_rv, p_rr, p_bv, p_br;
    reg [19:0] p_ara, p_awa;
    reg [31:0] p_wd, p_rd;

    task automatic fail(input string msg);
        $display("TBERROR %s", msg);
    endtask

    initial begin
        if (!$value$plusargs("EXPECT=%h", expect_val)) expect_val = -1;
        if (!$value$plusargs("EXPECT_ERR=%d", expect_err)) expect_err = 0;
        if (!$value$plusargs("EXPECT_X10=%h", expect_x10)) expect_x10 = -1;
        check_result = !$test$plusargs("NO_RESULT_CHECK") && (expect_val != -1);
        if (!$value$plusargs("RESULT_ADDR=%h", result_addr)) result_addr = 'h8000;
        if (!$value$plusargs("IDX_LO=%h", idx_lo)) idx_lo = 'h2000;
        if (!$value$plusargs("IDX_HI=%h", idx_hi)) idx_hi = 'h4000;
        if (!$value$plusargs("TAB_LO=%h", tab_lo)) tab_lo = 'h4000;
        if (!$value$plusargs("TAB_HI=%h", tab_hi)) tab_hi = 'h8000;
        if (!$value$plusargs("KSTART=%h", kstart)) kstart = -1;
        if (!$value$plusargs("KEND=%h", kend)) kend = -1;
        if (!$value$plusargs("MAXCYC=%d", maxcyc)) maxcyc = 5000000;
        if (!$value$plusargs("RESET_AT=%d", reset_at)) reset_at = -1;
        if (!$value$plusargs("RESET_LEN=%d", reset_len)) reset_len = 3;
        if (!$value$plusargs("RESET_FLAG=%h", reset_flag)) reset_flag = -1;
        if ($value$plusargs("VCD=%s", vcd)) begin
            $dumpfile(vcd);
            $dumpvars(0, tb_top);
        end
        repeat (5) @(negedge clk);
        rst = 0;
    end

    // mid-run reset injection (CPU and memory together, as one AXI reset domain)
    initial begin
        if (reset_at >= 0) begin
            wait (!rst);
            wait (cycles == reset_at);
            @(negedge clk);
            reset_state = int'(state);
            rst = 1;
            if (reset_flag != -1) mem.mem[reset_flag[17:0]] = 32'h1;
            repeat (reset_len) @(negedge clk);
            rst = 0;
            resets_done++;
        end
    end

    function automatic bit in_rng(input longint a, input longint lo, input longint hi);
        return (a >= lo) && (a < hi);
    endfunction

    always @(posedge clk) begin
        if (rst) begin
            // counters deliberately NOT cleared on a mid-run reset: the reset
            // test measures the whole run; benchmarks never reset mid-run.
            in_kernel <= 0;
            {p_arv, p_arr, p_awv, p_awr, p_wv, p_wr, p_rv, p_rr, p_bv, p_br} <= '0;
        end else if (state != S_HALT) begin
            cycles <= cycles + 1;
            if (state == S_EXECUTE) instrs <= instrs + 1;

            // kernel window: entered when the CPU fetches PC==KSTART
            if (state == S_READY && dut.pc == 32'(kstart)) in_kernel <= 1;
            if (state == S_READY && dut.pc == 32'(kend) && in_kernel) begin
                in_kernel <= 0; k_seen_end <= 1;
            end
            if (in_kernel && !(state == S_READY && dut.pc == 32'(kend))) begin
                k_cycles <= k_cycles + 1;
                if (state == S_EXECUTE) k_instrs <= k_instrs + 1;
            end

            // accepted handshakes only
            if (arvalid && arready) begin
                if (state == S_READY) begin
                    ar_fetch <= ar_fetch + 1;
                    if (in_kernel) k_ar_fetch <= k_ar_fetch + 1;
                end else if (in_rng(araddr, idx_lo, idx_hi)) begin
                    ar_idx <= ar_idx + 1;
                    if (in_kernel) k_ar_idx <= k_ar_idx + 1;
                end else if (in_rng(araddr, tab_lo, tab_hi)) begin
                    ar_tab <= ar_tab + 1;
                    if (in_kernel) k_ar_tab <= k_ar_tab + 1;
                end else
                    ar_other <= ar_other + 1;
            end
            if (rvalid && rready) r_hs <= r_hs + 1;
            if (awvalid && awready) aw_hs <= aw_hs + 1;
            if (wvalid && wready) w_hs <= w_hs + 1;
            if (bvalid && bready) b_hs <= b_hs + 1;
        end

`ifndef ORIGINAL_CPU
        if (!rst && dut.state == 4'd9 && rvalid && rready && rresp == 2'b00 && CACHE_ENTRIES > 0) begin
            if (dut.cache_hit) c_hit <= c_hit + 1;
            else               c_miss <= c_miss + 1;
        end
`endif

        // AXI master-side rules: once VALID is asserted it stays asserted with
        // stable payload until the handshake. Slave side: RVALID/BVALID held.
        if (!rst) begin
            if (p_arv && !p_arr && (!arvalid || araddr != p_ara)) begin proto_err <= proto_err + 1; fail("ARVALID dropped/ARADDR changed before ARREADY"); end
            if (p_awv && !p_awr && (!awvalid || awaddr != p_awa)) begin proto_err <= proto_err + 1; fail("AWVALID dropped/AWADDR changed before AWREADY"); end
            if (p_wv && !p_wr && (!wvalid || wdata != p_wd)) begin proto_err <= proto_err + 1; fail("WVALID dropped/WDATA changed before WREADY"); end
            if (p_rv && !p_rr && (!rvalid || rdata != p_rd)) begin proto_err <= proto_err + 1; fail("RVALID dropped before RREADY"); end
            if (p_bv && !p_br && !bvalid) begin proto_err <= proto_err + 1; fail("BVALID dropped before BREADY"); end
            p_arv <= arvalid; p_arr <= arready; p_ara <= araddr;
            p_awv <= awvalid; p_awr <= awready; p_awa <= awaddr;
            p_wv <= wvalid; p_wr <= wready; p_wd <= wdata;
            p_rv <= rvalid; p_rr <= rready; p_rd <= rdata;
            p_bv <= bvalid; p_br <= bready;
        end
    end

    // ---------------- end of run ----------------
    initial begin
        bit pass;
        longint x10, memres;
        wait (!rst);
        fork
            begin
                // a HALT that is followed by a pending mid-run reset is not final
                wait (state == S_HALT && !rst && (reset_at < 0 || resets_done > 0));
            end
            begin
                wait (cycles >= maxcyc);
            end
        join_any
        repeat (2) @(posedge clk);
        x10    = longint'(dut.registers.regs[10]);
        memres = longint'(mem.mem[result_addr[19:2]]);
        pass = 1;
        if (state != S_HALT) begin pass = 0; fail("timeout"); end
        if (32'(error) != 32'(expect_err)) begin pass = 0; fail($sformatf("error=%0d expected %0d", error, expect_err)); end
        if (check_result) begin
            if (x10 != (expect_val & 'hFFFFFFFF)) begin pass = 0; fail($sformatf("x10=%08h expected %08h", x10, expect_val)); end
            if (memres != (expect_val & 'hFFFFFFFF)) begin pass = 0; fail($sformatf("MEM[result]=%08h expected %08h", memres, expect_val)); end
        end
        if (expect_x10 != -1 && x10 != (expect_x10 & 'hFFFFFFFF)) begin pass = 0; fail($sformatf("x10=%08h expected %08h", x10, expect_x10)); end
        if (proto_err != 0) begin pass = 0; fail("AXI protocol violations"); end
        if (reset_at < 0 && r_hs != ar_fetch + ar_idx + ar_tab + ar_other) begin
            // every accepted AR must have exactly one accepted R (none pending at HALT)
            pass = 0; fail($sformatf("AR/R handshake mismatch ar=%0d r=%0d", ar_fetch + ar_idx + ar_tab + ar_other, r_hs));
        end
        $display("RESULT pass=%0d cycles=%0d instrs=%0d ar_fetch=%0d ar_idx=%0d ar_tab=%0d ar_other=%0d r_hs=%0d aw_hs=%0d w_hs=%0d b_hs=%0d cache_hits=%0d cache_misses=%0d reset_state=%0d k_cycles=%0d k_instrs=%0d k_ar_fetch=%0d k_ar_idx=%0d k_ar_tab=%0d k_window=%0d error=%0d x10=%08h mem_result=%08h pc=%08h",
                 pass, cycles, instrs, ar_fetch, ar_idx, ar_tab, ar_other, r_hs, aw_hs, w_hs, b_hs, c_hit, c_miss, reset_state,
                 k_cycles, k_instrs, k_ar_fetch, k_ar_idx, k_ar_tab, k_seen_end, error, x10, memres, dut.pc);
        $finish;
    end
endmodule

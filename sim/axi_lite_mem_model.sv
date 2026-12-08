`timescale 1ns / 1ps
// ============================================================================
// axi_lite_mem_model -- BEHAVIORAL AXI4-Lite memory model (simulation only).
//
// THIS IS NOT THE XILINX axi_bram_ctrl_0 IP. It is a portable stand-in used so
// the RTL CPU can be simulated with open-source tools (Verilator) on machines
// without Vivado. Cycle counts measured with this model are labelled
// "behavioral-memory" results and must not be presented as Vivado-IP results.
//
// Geometry matches axi_bram_ctrl_0.xci: 20-bit byte address, 32-bit data,
// 262144 words (1 MiB), AXI4-Lite (one transfer per transaction, no bursts).
//
// Timing knobs (runtime plusargs, all in clock cycles):
//   +AR_LAT=n   cycles ARVALID must be held before ARREADY is given (0 = ready
//               while idle). Same for +AW_LAT (AWREADY and WREADY).
//   +R_LAT=n    idle cycles between the AR-handshake cycle and the first
//               RVALID cycle (0 = RVALID in the cycle right after the
//               handshake; 1 = one idle cycle, like a BRAM with registered
//               output). Default 1.
//   +B_LAT=n    cycles from the write commit to BVALID (>= 1).
//   +STALL_PCT=p  with probability p% per cycle, withhold ARREADY/AWREADY/
//               WREADY and delay RVALID/BVALID (random backpressure, seeded by
//               +SEED=s). 0 for benchmarks.
//   +RERR_ADDR=a  read of word address a returns RRESP=SLVERR (2'b10).
//   +WERR_ADDR=a  write to word address a returns BRESP=SLVERR.
//
// Read and write channels are independent (like the IP's dual-port BRAM
// configuration, C_SINGLE_PORT_BRAM=0). Only one read and one write may be
// outstanding at a time (AXI4-Lite). RVALID/BVALID are held until accepted.
// Memory is initialised by backdoor $readmemh (+MEM=file, one 32-bit word per
// line, word 0 = byte address 0); this takes zero simulated CPU time.
// ============================================================================
module axi_lite_mem_model #(
    parameter int ADDR_W = 20,
    parameter int WORDS  = 262144
)(
    input  wire              clk,
    input  wire              aresetn,

    input  wire [ADDR_W-1:0] araddr,
    input  wire              arvalid,
    output reg               arready,
    output reg  [31:0]       rdata,
    output reg  [1:0]        rresp,
    output reg               rvalid,
    input  wire              rready,

    input  wire [ADDR_W-1:0] awaddr,
    input  wire              awvalid,
    output reg               awready,
    input  wire [31:0]       wdata,
    input  wire [3:0]        wstrb,
    input  wire              wvalid,
    output reg               wready,
    output reg  [1:0]        bresp,
    output reg               bvalid,
    input  wire              bready
);
    reg [31:0] mem [0:WORDS-1];

    int ar_lat, r_lat, aw_lat, b_lat, stall_pct;
    int unsigned seed;
    longint rerr_addr, werr_addr;
    string memfile;

    initial begin
        if (!$value$plusargs("AR_LAT=%d", ar_lat))       ar_lat = 0;
        if (!$value$plusargs("R_LAT=%d", r_lat))         r_lat = 1;
        if (!$value$plusargs("AW_LAT=%d", aw_lat))       aw_lat = 0;
        if (!$value$plusargs("B_LAT=%d", b_lat))         b_lat = 1;
        if (!$value$plusargs("STALL_PCT=%d", stall_pct)) stall_pct = 0;
        if (!$value$plusargs("SEED=%d", seed))           seed = 1;
        if (!$value$plusargs("RERR_ADDR=%h", rerr_addr)) rerr_addr = -1;
        if (!$value$plusargs("WERR_ADDR=%h", werr_addr)) werr_addr = -1;
        if (b_lat < 1) b_lat = 1;
        for (int i = 0; i < WORDS; i++) mem[i] = 32'h0;
        if ($value$plusargs("MEM=%s", memfile)) $readmemh(memfile, mem);
        void'($urandom(seed));
    end

    function automatic [1:0] rerr(input [ADDR_W-1:0] a);
        return ({{(64-ADDR_W+2){1'b0}}, a[ADDR_W-1:2]} == rerr_addr) ? 2'b10 : 2'b00;
    endfunction

    function automatic bit stall();
        return (stall_pct > 0) && (($urandom % 100) < stall_pct);
    endfunction

    // ---------------- read channel ----------------
    reg         r_busy;          // AR accepted, response not yet accepted
    int         ar_wait, r_cnt;
    reg [ADDR_W-1:0] r_addr;

    // ARREADY is a registered decision for the *next* cycle, so it never
    // depends combinationally on ARVALID (legal AXI either way).
    always @(posedge clk) begin
        if (!aresetn) begin
            arready <= 1'b0; rvalid <= 1'b0; rdata <= 32'h0; rresp <= 2'b00;
            r_busy <= 1'b0; ar_wait <= 0; r_cnt <= 0; r_addr <= '0;
        end else begin
            if (arvalid && arready) begin
                r_busy  <= 1'b1;
                r_addr  <= araddr;
                arready <= 1'b0;
                ar_wait <= 0;
                if (r_lat == 0 && !stall()) begin   // data in the very next cycle
                    rvalid <= 1'b1;
                    rdata  <= mem[araddr[ADDR_W-1:2]];
                    rresp  <= rerr(araddr);
                    r_cnt  <= 0;
                end else begin
                    r_cnt  <= (r_lat == 0) ? 1 : r_lat;
                end
            end else if (!r_busy) begin
                if (arvalid) ar_wait <= ar_wait + 1;
                // ready once ARVALID has been held ar_lat cycles (or at once)
                arready <= ((ar_lat == 0) || (arvalid && (ar_wait + 1 >= ar_lat))) && !stall();
            end else if (r_busy && !rvalid) begin
                if (r_cnt > 1) begin
                    r_cnt <= r_cnt - 1;
                end else if (!stall()) begin
                    rvalid <= 1'b1;
                    rdata  <= mem[r_addr[ADDR_W-1:2]];
                    rresp  <= rerr(r_addr);
                end
            end else if (rvalid && rready) begin
                rvalid  <= 1'b0;
                r_busy  <= 1'b0;
                rdata   <= 32'hDEAD_BEEF;   // poison: data only valid with RVALID
                rresp   <= 2'b00;
                arready <= (ar_lat == 0) && !stall();
            end
        end
    end

    // ---------------- write channel ----------------
    reg aw_got, w_got;
    reg [ADDR_W-1:0] w_addr;
    reg [31:0] w_data;
    reg [3:0]  w_strb;
    int aw_wait, b_cnt;
    reg b_pending;

    always @(posedge clk) begin
        if (!aresetn) begin
            awready <= 1'b0; wready <= 1'b0; bvalid <= 1'b0; bresp <= 2'b00;
            aw_got <= 1'b0; w_got <= 1'b0; aw_wait <= 0; b_cnt <= 0; b_pending <= 1'b0;
            w_addr <= '0; w_data <= '0; w_strb <= '0;
        end else begin
            if (awvalid && awready) begin
                aw_got <= 1'b1; w_addr <= awaddr; awready <= 1'b0;
            end else if (!aw_got && !b_pending) begin
                awready <= ((aw_lat == 0) || (awvalid && (aw_wait + 1 >= aw_lat))) && !stall();
            end
            if (wvalid && wready) begin
                w_got <= 1'b1; w_data <= wdata; w_strb <= wstrb; wready <= 1'b0;
            end else if (!w_got && !b_pending) begin
                wready <= ((aw_lat == 0) || (wvalid && (aw_wait + 1 >= aw_lat))) && !stall();
            end
            if (!aw_got && !b_pending && (awvalid || wvalid)) aw_wait <= aw_wait + 1;

            if (aw_got && w_got && !b_pending) begin
                for (int b = 0; b < 4; b++)
                    if (w_strb[b]) mem[w_addr[ADDR_W-1:2]][8*b +: 8] <= w_data[8*b +: 8];
                b_pending <= 1'b1;
                b_cnt     <= b_lat;
                bresp     <= ({{(64-ADDR_W+2){1'b0}}, w_addr[ADDR_W-1:2]} == werr_addr) ? 2'b10 : 2'b00;
            end
            if (b_pending && !bvalid) begin
                if (b_cnt > 1 || (b_cnt == 1 && stall())) begin
                    if (b_cnt > 1) b_cnt <= b_cnt - 1;
                end else begin
                    bvalid <= 1'b1;
                end
            end
            if (bvalid && bready) begin
                bvalid <= 1'b0; b_pending <= 1'b0; aw_got <= 1'b0; w_got <= 1'b0; aw_wait <= 0;
            end
        end
    end

    // backdoor read for the testbench (result checking only)
    function automatic [31:0] peek(input int unsigned byte_addr);
        return mem[byte_addr[ADDR_W-1:2]];
    endfunction
endmodule

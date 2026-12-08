`timescale 1ns / 1ps
// ============================================================================
// system_top -- FULL-SYSTEM build wrapper: CPU + Xilinx axi_bram_ctrl_0 IP
// (1 MiB, AXI4-Lite, as in the committed .xci). For synthesis/implementation
// only (vivado/synth_system.tcl). Memory starts empty; the point is timing and
// utilization of the real CPU<->BRAM-controller paths, not execution.
// `dbg` exposes x1..x7 (XOR-folded) so register-file logic is not trimmed.
// ============================================================================
module system_top #(
    parameter bit REDSUM_EN     = 1'b1,
    parameter int CACHE_ENTRIES = 0
)(
    input  wire        clk,
    input  wire        rst,
    output wire        error,
    output wire [31:0] dbg
);
    wire [19:0] araddr, awaddr;
    wire arvalid, arready, rvalid, rready, awvalid, awready, wvalid, wready, bvalid, bready;
    wire [31:0] rdata, wdata;
    wire [1:0] rresp, bresp;
    wire [3:0] wstrb;
    wire [31:0] r1, r2, r3, r4, r5, r6, r7;

`ifdef ORIGINAL_CPU
    control_unit cpu (
`else
    control_unit #(.REDSUM_EN(REDSUM_EN), .CACHE_ENTRIES(CACHE_ENTRIES)) cpu (
`endif
        .clk(clk), .rst(rst), .error(error),
        .araddr(araddr), .arvalid(arvalid), .arready(arready),
        .rdata(rdata), .rresp(rresp), .rvalid(rvalid), .rready(rready),
        .awaddr(awaddr), .awvalid(awvalid), .awready(awready),
        .wdata(wdata), .wstrb(wstrb), .wvalid(wvalid), .wready(wready),
        .bresp(bresp), .bvalid(bvalid), .bready(bready),
        .reg0(), .reg1(r1), .reg2(r2), .reg3(r3), .reg4(r4), .reg5(r5), .reg6(r6), .reg7(r7)
    );
    assign dbg = r1 ^ r2 ^ r3 ^ r4 ^ r5 ^ r6 ^ r7;

    axi_bram_ctrl_0 bram (
        .s_axi_aclk(clk), .s_axi_aresetn(~rst),
        .s_axi_araddr(araddr), .s_axi_arprot(3'b000), .s_axi_arvalid(arvalid), .s_axi_arready(arready),
        .s_axi_rdata(rdata), .s_axi_rresp(rresp), .s_axi_rvalid(rvalid), .s_axi_rready(rready),
        .s_axi_awaddr(awaddr), .s_axi_awprot(3'b000), .s_axi_awvalid(awvalid), .s_axi_awready(awready),
        .s_axi_wdata(wdata), .s_axi_wstrb(wstrb), .s_axi_wvalid(wvalid), .s_axi_wready(wready),
        .s_axi_bresp(bresp), .s_axi_bvalid(bvalid), .s_axi_bready(bready)
    );
endmodule

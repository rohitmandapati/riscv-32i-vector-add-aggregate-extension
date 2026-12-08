`timescale 1ns / 1ps
// TEST-ONLY STAND-IN, NOT THE XILINX IP. It lets the own logic of
// vivado/tb_ip_top.sv (AXI preload, result read-back, counters, pass/fail) run
// in an open-source simulator. Same port list as axi_bram_ctrl_0; it wraps the
// behavioral model.
// Test hooks (to exercise the testbench watchdog): +STUB_HANG_AFTER_AR=n /
// +STUB_HANG_AFTER_AW=n stop accepting read / write addresses after n
// accepted handshakes, i.e. a permanently stalled AXI transaction.
module axi_bram_ctrl_0(input s_axi_aclk, input s_axi_aresetn,
 input [19:0] s_axi_araddr, input [2:0] s_axi_arprot, input s_axi_arvalid, output s_axi_arready,
 output [31:0] s_axi_rdata, output [1:0] s_axi_rresp, output s_axi_rvalid, input s_axi_rready,
 input [19:0] s_axi_awaddr, input [2:0] s_axi_awprot, input s_axi_awvalid, output s_axi_awready,
 input [31:0] s_axi_wdata, input [3:0] s_axi_wstrb, input s_axi_wvalid, output s_axi_wready,
 output [1:0] s_axi_bresp, output s_axi_bvalid, input s_axi_bready);
 int hang_ar = -1, hang_aw = -1, n_ar = 0, n_aw = 0;
 initial begin
  void'($value$plusargs("STUB_HANG_AFTER_AR=%d", hang_ar));
  void'($value$plusargs("STUB_HANG_AFTER_AW=%d", hang_aw));
 end
 wire blk_ar = hang_ar >= 0 && n_ar >= hang_ar, blk_aw = hang_aw >= 0 && n_aw >= hang_aw;
 wire m_arready, m_awready;
 assign s_axi_arready = m_arready && !blk_ar;
 assign s_axi_awready = m_awready && !blk_aw;
 always @(posedge s_axi_aclk) begin
  if (s_axi_arvalid && s_axi_arready) n_ar <= n_ar + 1;
  if (s_axi_awvalid && s_axi_awready) n_aw <= n_aw + 1;
 end
 axi_lite_mem_model m(.clk(s_axi_aclk), .aresetn(s_axi_aresetn), .araddr(s_axi_araddr), .arvalid(s_axi_arvalid && !blk_ar),
  .arready(m_arready), .rdata(s_axi_rdata), .rresp(s_axi_rresp), .rvalid(s_axi_rvalid), .rready(s_axi_rready),
  .awaddr(s_axi_awaddr), .awvalid(s_axi_awvalid && !blk_aw), .awready(m_awready), .wdata(s_axi_wdata), .wstrb(s_axi_wstrb),
  .wvalid(s_axi_wvalid), .wready(s_axi_wready), .bresp(s_axi_bresp), .bvalid(s_axi_bvalid), .bready(s_axi_bready));
endmodule

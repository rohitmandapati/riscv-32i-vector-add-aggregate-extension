// Full CPU + synthesizable banked memory; no AMD AXI BRAM IP.
module gnn4_system_top #(
 parameter integer VECTOR_LANES=4, parameter bit PARALLEL_ACCUM=1,
 parameter integer READ_DELAY=0
)(input wire clk,rst,pause_req,output wire error,output wire [31:0] dbg);
 wire [19:0] araddr,awaddr,vec_araddr;
 wire arvalid,arready,rvalid,rready,awvalid,awready,wvalid,wready,bvalid,bready;
 wire vec_arvalid,vec_arready,vec_rvalid,vec_rready;
 wire [31:0] rdata,wdata;
 wire [127:0] vec_rdata;
 wire [1:0] rresp,bresp,vec_rresp;
 wire [3:0] wstrb;
 wire [31:0] r1,r2,r3,r4,r5,r6,r7;
`ifdef ORIGINAL_CPU
 assign vec_araddr=0;assign vec_arvalid=0;assign vec_rready=0;
 control_unit cpu(
`else
 control_unit #(.VECTOR_EN(1),.VECTOR_LANES(VECTOR_LANES),
 .PARALLEL_ACCUM(PARALLEL_ACCUM),.CACHE_ENTRIES(0)) cpu(
 .vec_araddr(vec_araddr),.vec_arvalid(vec_arvalid),.vec_arready(vec_arready),
 .vec_rdata(vec_rdata),.vec_rresp(vec_rresp),.vec_rvalid(vec_rvalid),.vec_rready(vec_rready),
`endif
 .clk(clk),.rst(rst),.error(error),
 .araddr(araddr),.arvalid(arvalid),.arready(arready),
 .rdata(rdata),.rresp(rresp),.rvalid(rvalid),.rready(rready),
 .awaddr(awaddr),.awvalid(awvalid),.awready(awready),
 .wdata(wdata),.wstrb(wstrb),.wvalid(wvalid),.wready(wready),
 .bresp(bresp),.bvalid(bvalid),.bready(bready),
 .reg0(),.reg1(r1),.reg2(r2),.reg3(r3),.reg4(r4),.reg5(r5),.reg6(r6),.reg7(r7));
 assign dbg=r1^r2^r3^r4^r5^r6^r7;
 gnn_banked_memory #(.READ_DELAY(READ_DELAY)) mem(.*);
endmodule

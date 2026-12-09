// Synthesizable 128-KiB unified memory: four interleaved 32-bit banks.
// Port A = scalar AXI access. Port B = aligned 128-bit native row read.
// Reset clears transactions, never storage. CPU performs no concurrent
// write/native read, so cross-port write/read collisions are outside contract.
module gnn_banked_memory #(parameter integer READ_DELAY=0)(
 input wire clk,rst,pause_req,
 input wire [19:0] araddr,input wire arvalid,output wire arready,
 output wire [31:0] rdata,output reg [1:0] rresp,output reg rvalid,input wire rready,
 input wire [19:0] awaddr,input wire awvalid,output wire awready,
 input wire [31:0] wdata,input wire [3:0] wstrb,input wire wvalid,output wire wready,
 output reg [1:0] bresp,output reg bvalid,input wire bready,
 input wire [19:0] vec_araddr,input wire vec_arvalid,output wire vec_arready,
 output wire [127:0] vec_rdata,output reg [1:0] vec_rresp,
 output reg vec_rvalid,input wire vec_rready
);
 reg r_busy,v_busy,aw_got,w_got;
 reg [19:0] wa;
 reg [31:0] wd;
 reg [3:0] ws;
 reg [1:0] r_bank;
 integer r_delay,v_delay;
 wire read_fire=arvalid&&arready, wide_fire=vec_arvalid&&vec_arready;
 wire commit_write=aw_got&&w_got&&!bvalid;
 wire [12:0] arow=commit_write?wa[16:4]:araddr[16:4];
 wire [31:0] aq[0:3],bq[0:3];
 assign arready=!rst&&!pause_req&&!r_busy&&!commit_write;
 assign awready=!rst&&!pause_req&&!aw_got&&!bvalid;
 assign wready=!rst&&!pause_req&&!w_got&&!bvalid;
 assign vec_arready=!rst&&!pause_req&&!v_busy;
 assign rdata=aq[r_bank];
 assign vec_rdata={bq[3],bq[2],bq[1],bq[0]};
 for(genvar g=0;g<4;g=g+1) begin:g_bank
  (* ram_style="block" *) reg [31:0] words[0:8191];
  reg [31:0] qa,qb;
  assign aq[g]=qa;assign bq[g]=qb;
  always @(posedge clk) begin
   if(read_fire||commit_write) begin
    qa<=words[arow];
    if(commit_write&&wa[19:17]==0&&wa[3:2]==g)
     for(integer b=0;b<4;b=b+1)
      if(ws[b]) words[arow][8*b+:8]<=wd[8*b+:8];
   end
  end
  always @(posedge clk)
   if(wide_fire) qb<=words[vec_araddr[16:4]];
 end
 always @(posedge clk) begin
  if(rst) begin
   r_busy<=0;v_busy<=0;aw_got<=0;w_got<=0;
   rvalid<=0;vec_rvalid<=0;bvalid<=0;
   rresp<=0;vec_rresp<=0;bresp<=0;
   r_delay<=0;v_delay<=0;r_bank<=0;wa<=0;wd<=0;ws<=0;
  end else begin
   if(read_fire) begin
    r_busy<=1;r_bank<=araddr[3:2];
    rresp<=(araddr[19:17]!=0)?2'b10:2'b00;
    r_delay<=READ_DELAY;if(READ_DELAY==0)rvalid<=1;
   end else if(r_busy&&!rvalid) begin
    if(r_delay>1)r_delay<=r_delay-1;
    else if(!pause_req)rvalid<=1;
   end else if(rvalid&&rready)begin rvalid<=0;r_busy<=0;end
   if(wide_fire)begin
    v_busy<=1;
    vec_rresp<=(vec_araddr[19:17]!=0||vec_araddr[3:0]!=0)?2'b10:2'b00;
    v_delay<=READ_DELAY;if(READ_DELAY==0)vec_rvalid<=1;
   end else if(v_busy&&!vec_rvalid)begin
    if(v_delay>1)v_delay<=v_delay-1;
    else if(!pause_req)vec_rvalid<=1;
   end else if(vec_rvalid&&vec_rready)begin vec_rvalid<=0;v_busy<=0;end
   if(awvalid&&awready)begin aw_got<=1;wa<=awaddr;end
   if(wvalid&&wready)begin w_got<=1;wd<=wdata;ws<=wstrb;end
   if(commit_write)begin bvalid<=1;bresp<=(wa[19:17]!=0)?2'b10:2'b00;end
   else if(bvalid&&bready)begin bvalid<=0;aw_got<=0;w_got<=0;end
  end
 end
endmodule

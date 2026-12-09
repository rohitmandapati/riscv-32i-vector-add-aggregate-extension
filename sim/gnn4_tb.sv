`timescale 1ns/1ps
module gnn4_tb #(
 parameter integer VECTOR_LANES=4,parameter bit PARALLEL_ACCUM=1,
 parameter integer READ_DELAY=0
);
 reg clk=0,rst=1,pause_req=0;
 always #5 clk=~clk;
 wire error;wire [31:0] dbg;
 gnn4_system_top #(.VECTOR_LANES(VECTOR_LANES),.PARALLEL_ACCUM(PARALLEL_ACCUM),
 .READ_DELAY(READ_DELAY)) dut(.*);
 reg [31:0] image[0:32767],expected[0:3];
 integer expected_error,max_cycles,stall_pct,seed,reset_at,reset_state,out_addr;
 reg [31:0] expected_x10;
 integer unsigned rng;
 bit check_outputs,reset_done;
 string memfile,vcd,resultfile;
 longint cycles=0,instrs=0,reads=0,responses=0,idx_reads=0,feature_reads=0;
 longint wide_reads=0,wide_responses=0,writes=0,write_data=0,write_responses=0,parallel_updates=0;
 integer violations=0;
 reg [19:0] oa,owa,ova;
 reg [31:0] owd,ord;
 reg [127:0] ovd;
 reg [3:0] ows;
 reg [1:0] orr,ovr,obr;
 reg ha=0,hwa=0,hw=0,hr=0,hva=0,hvr=0,hb=0;
 reg check_parallel=0;
 reg [31:0] next_acc[0:3];
 task automatic poke(input integer a,input reg [31:0] x);
  case((a>>2)&3)
   0:dut.mem.g_bank[0].words[a>>4]=x;
   1:dut.mem.g_bank[1].words[a>>4]=x;
   2:dut.mem.g_bank[2].words[a>>4]=x;
   3:dut.mem.g_bank[3].words[a>>4]=x;
  endcase
 endtask
 function automatic [31:0] peek(input integer a);
  case((a>>2)&3)
   0:peek=dut.mem.g_bank[0].words[a>>4];
   1:peek=dut.mem.g_bank[1].words[a>>4];
   2:peek=dut.mem.g_bank[2].words[a>>4];
   3:peek=dut.mem.g_bank[3].words[a>>4];
  endcase
 endfunction
 initial begin
  if(!$value$plusargs("MEM=%s",memfile))$fatal(1,"MEM required");
  for(integer i=0;i<32768;i=i+1)image[i]=0;
  $readmemh(memfile,image);
  for(integer i=0;i<32768;i=i+1)poke(4*i,image[i]);
  if(!$value$plusargs("E0=%h",expected[0]))expected[0]=0;
  if(!$value$plusargs("E1=%h",expected[1]))expected[1]=0;
  if(!$value$plusargs("E2=%h",expected[2]))expected[2]=0;
  if(!$value$plusargs("E3=%h",expected[3]))expected[3]=0;
  if(!$value$plusargs("EXPECT_ERR=%d",expected_error))expected_error=0;
  if(!$value$plusargs("EXPECT_X10=%h",expected_x10))expected_x10=expected[0];
  if(!$value$plusargs("OUT=%h",out_addr))out_addr='h8000;
  if(!$value$plusargs("MAXCYC=%d",max_cycles))max_cycles=2000000;
  if(!$value$plusargs("STALL_PCT=%d",stall_pct))stall_pct=0;
  if(!$value$plusargs("SEED=%d",seed))seed=1;
  if(!$value$plusargs("RESET_AT=%d",reset_at))reset_at=-1;
  if(!$value$plusargs("RESULT_FILE=%s",resultfile))resultfile="";
  rng=32'(seed);reset_done=0;reset_state=-1;
  check_outputs=!$test$plusargs("NO_OUTPUT_CHECK");
  if($value$plusargs("VCD=%s",vcd))begin $dumpfile(vcd);$dumpvars(0,gnn4_tb);end
  repeat(5)@(negedge clk);rst=0;
 end
 always @(negedge clk)begin
  rng=rng^(rng<<13);rng=rng^(rng>>17);rng=rng^(rng<<5);
  pause_req=!rst&&stall_pct>0&&(rng%100)<stall_pct;
`ifndef ORIGINAL_CPU
  if(check_parallel&&!rst)
   for(integer k=0;k<4;k=k+1)
    if(dut.cpu.v_acc[k]!==next_acc[k])begin
     $display("ERROR parallel accumulator lane %0d did not update",k);
     violations=violations+1;
    end
`endif
 end
 initial begin
  wait(!rst);
  if(reset_at>=0)begin
   wait(cycles>=reset_at);@(negedge clk);
   reset_state=int'(dut.cpu.state);rst=1;
   repeat(4)@(negedge clk);rst=0;reset_done=1;
  end
 end
 always @(posedge clk)begin
  check_parallel<=0;
  if(rst)begin ha<=0;hwa<=0;hw<=0;hr<=0;hva<=0;hvr<=0;hb<=0;end
  else if(dut.cpu.state!=3)begin
   cycles<=cycles+1;if(dut.cpu.state==2)instrs<=instrs+1;
   if(dut.arvalid&&dut.arready)begin
    reads<=reads+1;
    if(dut.cpu.state!=0&&dut.araddr>='h2000&&dut.araddr<'h3000)idx_reads<=idx_reads+1;
    if(dut.cpu.state!=0&&dut.araddr>='h10000&&dut.araddr<'h20000)feature_reads<=feature_reads+1;
   end
   if(dut.rvalid&&dut.rready)responses<=responses+1;
   if(dut.vec_arvalid&&dut.vec_arready)wide_reads<=wide_reads+1;
   if(dut.vec_rvalid&&dut.vec_rready)wide_responses<=wide_responses+1;
   if(dut.awvalid&&dut.awready)writes<=writes+1;
   if(dut.wvalid&&dut.wready)write_data<=write_data+1;
   if(dut.bvalid&&dut.bready)write_responses<=write_responses+1;
`ifndef ORIGINAL_CPU
   if(dut.cpu.state==18&&dut.vec_rvalid&&dut.vec_rready&&dut.vec_rresp==0&&PARALLEL_ACCUM)begin
    parallel_updates<=parallel_updates+1;check_parallel<=1;
    for(integer k=0;k<4;k=k+1)next_acc[k]<=dut.cpu.v_acc[k]+dut.vec_rdata[32*k+:32];
   end
`endif
   if((ha&&(!dut.arvalid||dut.araddr!=oa))||
      (hwa&&(!dut.awvalid||dut.awaddr!=owa))||
      (hw&&(!dut.wvalid||dut.wdata!=owd||dut.wstrb!=ows))||
      (hr&&(!dut.rvalid||dut.rdata!=ord||dut.rresp!=orr))||
      (hva&&(!dut.vec_arvalid||dut.vec_araddr!=ova))||
      (hvr&&(!dut.vec_rvalid||dut.vec_rdata!=ovd||dut.vec_rresp!=ovr))||
      (hb&&(!dut.bvalid||dut.bresp!=obr)))violations<=violations+1;
   ha<=dut.arvalid&&!dut.arready;oa<=dut.araddr;
   hwa<=dut.awvalid&&!dut.awready;owa<=dut.awaddr;
   hw<=dut.wvalid&&!dut.wready;owd<=dut.wdata;ows<=dut.wstrb;
   hr<=dut.rvalid&&!dut.rready;ord<=dut.rdata;orr<=dut.rresp;
   hva<=dut.vec_arvalid&&!dut.vec_arready;ova<=dut.vec_araddr;
   hvr<=dut.vec_rvalid&&!dut.vec_rready;ovd<=dut.vec_rdata;ovr<=dut.vec_rresp;
   hb<=dut.bvalid&&!dut.bready;obr<=dut.bresp;
  end
 end
 initial begin:finish_run
  bit pass;string report;integer fd;
  wait(!rst);
  wait((dut.cpu.state==3&&(reset_at<0||reset_done))||cycles>=max_cycles);
  @(negedge clk);
  pass=dut.cpu.state==3&&int'(error)==expected_error&&violations==0;
  pass=pass&&dut.cpu.registers.regs[10]===expected_x10;
  if(check_outputs)begin
   for(integer k=0;k<4;k=k+1)if(peek(out_addr+4*k)!==expected[k])pass=0;
   if(peek(out_addr-4)!==32'hC0FFEE11||peek(out_addr+16)!==32'hC0FFEE11)pass=0;
  end
  if(reset_at<0)pass=pass&&reads==responses&&wide_reads==wide_responses&&writes==write_data&&writes==write_responses;
  if(reset_at>=0)pass=pass&&reset_state>=13&&reset_state<=19;
  report=$sformatf("RESULT pass=%0d cycles=%0d instrs=%0d reads=%0d idx_reads=%0d feature_reads=%0d wide_reads=%0d writes=%0d parallel_updates=%0d violations=%0d error=%0d reset_state=%0d x10=%08h lane0=%08h lane1=%08h lane2=%08h lane3=%08h",
   pass,cycles,instrs,reads,idx_reads,feature_reads,wide_reads,writes,parallel_updates,violations,error,reset_state,
   dut.cpu.registers.regs[10],peek(out_addr),peek(out_addr+4),peek(out_addr+8),peek(out_addr+12));
  $display("%s",report);
  if(resultfile!="")begin fd=$fopen(resultfile,"w");if(fd==0)$fatal(1,"result file");$fdisplay(fd,"%s",report);$fclose(fd);end
  $finish;
 end
endmodule

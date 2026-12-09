# Vivado 2025.1. First: python3 scripts/run_gnn4.py --export --set all
# Then: vivado -mode batch -source vivado/run_gnn4.tcl -tclargs smoke
# Modes: smoke/tests/bench/bench_full/all/synth. No existing project or result is overwritten.
set mode [expr {[llength $argv] ? [lindex $argv 0] : "smoke"}]
if {$mode ni {smoke tests bench bench_full all synth}} {error "Unknown mode: $mode"}
set root [file normalize [file dirname [info script]]/..]
if {[string first " " $root]>=0} {error "Use a path without spaces"}
set new $root/riscv-extension.srcs/sources_1/new
set old $root/baseline/rohit_13661534
set outd $root/results/gnn4
set part xck26-sfvc784-2LV-c
file mkdir $outd $root/build_vivado/gnn4
proc load_project {cfg kind} {
 global root new old part
 create_project -force gnn4_[set kind]_[set cfg] $root/build_vivado/gnn4/[set kind]_[set cfg] -part $part
 if {$cfg eq "A4"} {
  add_files -norecurse [list $old/alu.sv $old/register_file.sv $old/control_unit.sv]
  set_property verilog_define ORIGINAL_CPU [get_filesets sources_1]
  set_property verilog_define ORIGINAL_CPU [get_filesets sim_1]
 } else {
  add_files -norecurse [list $new/alu.sv $new/register_file.sv $new/control_unit.sv $new/redsum_cache.sv]
 }
 add_files -norecurse [list $new/gnn_banked_memory.sv $root/vivado/gnn4_system_top.sv]
 if {$kind eq "sim"} {
  add_files -fileset sim_1 -norecurse $root/sim/gnn4_tb.sv
  set_property top gnn4_tb [get_filesets sim_1]
  set_property xsim.simulate.runtime 1ns [get_filesets sim_1]
 } else {set_property top gnn4_system_top [get_filesets sources_1]}
}
proc generics {cfg delay} {
 switch $cfg {
  A4 - S4 {set lanes 1;set parallel 0}
  W4 {set lanes 4;set parallel 0}
  P4 {set lanes 4;set parallel 1}
  default {error "Unknown config $cfg"}
 }
 return "VECTOR_LANES=$lanes PARALLEL_ACCUM=$parallel READ_DELAY=$delay"
}
proc utilval {txt label} {
 if {[regexp "\\|\\s*[set label]\\*?\\s*\\|\\s*(\\d+)" $txt -> value]} {return $value}
 return ""
}
if {$mode eq "synth"} {
 set summ [open $outd/vivado_system.csv w]
 puts $summ "config,luts,registers,bram_tiles,wns_ns,whs_ns,status"
 set fails 0
 foreach cfg {A4 S4 W4 P4} {
  if {[catch {
   catch {close_project}
   load_project $cfg synth
   set_property generic [generics $cfg 0] [get_filesets sources_1]
   read_xdc $root/vivado/gnn4_system.xdc
   synth_design -top gnn4_system_top -part $part -mode out_of_context
   report_utilization -file $outd/[set cfg]_util_synth.rpt
   opt_design
   place_design
   route_design
   report_utilization -file $outd/[set cfg]_util_route.rpt
   report_utilization -hierarchical -file $outd/[set cfg]_util_hier.rpt
   report_timing_summary -file $outd/[set cfg]_timing_route.rpt
   check_timing -verbose -file $outd/[set cfg]_check_timing.rpt
   report_methodology -file $outd/[set cfg]_methodology.rpt
   set u [report_utilization -return_string]
   set wns [get_property SLACK [get_timing_paths -setup -max_paths 1]]
   set whs [get_property SLACK [get_timing_paths -hold -max_paths 1]]
   set bram [utilval $u {Block RAM Tile}]
   if {$bram eq "" || $bram==0} {error "No BRAM inferred; inspect RAM synthesis"}
   set status [expr {$wns>=0 && $whs>=0 ? "timing_met" : "timing_failed"}]
   if {$status ne "timing_met"} {incr fails}
   puts $summ "$cfg,[utilval $u {CLB LUTs}],[utilval $u {CLB Registers}],$bram,$wns,$whs,$status"
  } err]} {
   incr fails
   puts "ERROR $cfg: $err"
   puts $summ "$cfg,,,,,,FAILED"
  }
  flush $summ
 }
 close $summ
 exit [expr {$fails ? 1 : 0}]
}
set manifest $root/build/gnn4/manifest_$mode.csv
if {![file exists $manifest]} {error "Missing manifest; run Python export first"}
set fh [open $manifest r]
set header [split [gets $fh] ,]
set rows {}
while {[gets $fh line]>=0} {if {$line ne ""} {lappend rows [split [string trim $line] ,]}}
close $fh
proc col {r k} {global header;return [lindex $r [lsearch -exact $header $k]]}
set csv [open $outd/xsim_$mode.csv w]
puts $csv "name,config,delay,n,pass,cycles,instrs,idx_reads,feature_reads,wide_reads,writes,parallel_updates,violations"
set fails 0
set current ""
foreach row $rows {
 set cfg [col $row config]
 if {$cfg ne $current} {
  catch {close_project}
  load_project $cfg sim
  set current $cfg
 }
 set_property generic [generics $cfg [col $row delay]] [get_filesets sim_1]
 set name [col $row name]
 set rf $root/build_vivado/gnn4/$name.result
 file delete -force $rf
 set plus "-testplusarg MEM=$root/build/gnn4/cases/[col $row hex] -testplusarg RESULT_FILE=$rf"
 foreach {arg key} {E0 e0 E1 e1 E2 e2 E3 e3 EXPECT_X10 expect_x10 EXPECT_ERR expect_err STALL_PCT stall SEED seed} {
  append plus " -testplusarg $arg=[col $row $key]"
 }
 if {[col $row no_output_check]} {append plus " -testplusarg NO_OUTPUT_CHECK"}
 if {[col $row reset_at]>=0} {append plus " -testplusarg RESET_AT=[col $row reset_at]"}
 set_property -name xsim.simulate.xsim.more_options -value $plus -objects [get_filesets sim_1]
 set failed 0
 if {[catch {launch_simulation -simset sim_1 -mode behavioral;run all} err]} {
  puts "ERROR $name: $err";set failed 1
 }
 if {[catch {close_sim -force} err]} {set failed 1}
 array unset kv
 if {[file exists $rf]} {
  set fh [open $rf r];set result [read $fh];close $fh
  foreach token [lrange [split [string trim $result]] 1 end] {
   if {[regexp {^([^=]+)=(.*)$} $token -> key value]} {set kv($key) $value}
  }
 }
 if {![info exists kv(pass)] || $kv(pass) ne "1"} {set failed 1}
 if {!$failed && [col $row normal]} {
  set n [col $row n]
  set wide [expr {$cfg in {W4 P4} ? $n : 0}]
  set features [expr {$cfg in {W4 P4} ? 0 : 4*$n}]
  set parallel [expr {$cfg eq "P4" ? $n : 0}]
  foreach {key expected} [list idx_reads $n feature_reads $features wide_reads $wide writes 4 parallel_updates $parallel] {
   if {![info exists kv($key)] || $kv($key)!=$expected} {set failed 1}
  }
 }
 incr fails $failed
 puts "[expr {$failed ? "FAIL" : "PASS"}] $name"
 set values [list $name $cfg [col $row delay] [col $row n] [expr {!$failed}]]
 foreach k {cycles instrs idx_reads feature_reads wide_reads writes parallel_updates violations} {
  lappend values [expr {[info exists kv($k)] ? $kv($k) : ""}]
 }
 puts $csv [join $values ,]
 flush $csv
}
close $csv
puts "GNN4 xsim: [expr {[llength $rows]-$fails}]/[llength $rows] passed"
exit [expr {$fails ? 1 : 0}]

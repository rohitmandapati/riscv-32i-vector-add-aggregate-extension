# ============================================================================
# Real-IP xsim runs: CPU + Xilinx axi_bram_ctrl_0 (from the committed .xci).
# NOT YET RUN: no Vivado on the development Mac. Written for Vivado 2025.1.
#
#   vivado -mode batch -nojournal -source vivado/run_ip_sim.tcl -tclargs smoke
#   vivado -mode batch -nojournal -source vivado/run_ip_sim.tcl -tclargs bench
#
# Two throw-away projects are created under build_vivado/ (the team .xpr is
# not touched): "ip_orig" compiles Rohit's pinned baseline RTL with
# ORIGINAL_CPU defined; "ip_ext" compiles the modified RTL, with generics set
# per case. A case PASSES only if (a) launch_simulation, run and close_sim
# raised no Tcl error, (b) this case's freshly written RESULT file exists,
# and (c) it says pass=1 (testbench checks the expected sum, HALT without
# error, and that no watchdog fired). Anything else is FAIL. Output:
#   results/vivado/ip_<set>.csv   (real-IP numbers next to the behavioral ones)
# Exit status 1 if any case fails or produces no RESULT.
# ============================================================================
set set_name [expr {[llength $argv] > 0 ? [lindex $argv 0] : "smoke"}]
set root  [file normalize [file dirname [info script]]/..]
set part  xck26-sfvc784-2LV-c
set xci   $root/riscv-extension.srcs/sources_1/ip/axi_bram_ctrl_0/axi_bram_ctrl_0.xci
set cases $root/vivado/cases/$set_name.csv
set outd  $root/results/vivado
file mkdir $outd $root/build_vivado

proc make_proj {name rtl defines} {
    global root part xci
    create_project -force $name $root/build_vivado/$name -part $part
    add_files -norecurse $rtl
    import_ip $xci
    upgrade_ip -quiet [get_ips axi_bram_ctrl_0]
    generate_target simulation [get_ips axi_bram_ctrl_0]
    add_files -fileset sim_1 -norecurse $root/vivado/tb_ip_top.sv
    set_property top tb_ip_top [get_filesets sim_1]
    if {$defines ne ""} {
        set_property verilog_define $defines [get_filesets sim_1]
        set_property verilog_define $defines [get_filesets sources_1]
    }
    set_property -name xsim.simulate.runtime -value 1ns -objects [get_filesets sim_1]
}

set new $root/riscv-extension.srcs/sources_1/new
set old $root/baseline/rohit_13661534
set fh [open $cases r]
set header [split [gets $fh] ,]
set rows {}
while {[gets $fh line] >= 0} { if {$line ne ""} { lappend rows [split $line ,] } }
close $fh
proc col {row name} { global header; return [lindex $row [lsearch $header $name]] }

set out [open $outd/ip_$set_name.csv w]
puts $out "name,variant,pass,cycles,behav_cycles,cycles_minus_behav,instrs,ar_fetch,behav_ar_fetch,ar_idx,ar_tab,behav_ar_tab,cache_hits,behav_cache_hits,error,x10,expect,vivado,watchdog,fail_reason"
set fails 0
set cur ""
foreach row $rows {
    set var [col $row variant]
    set proj [expr {$var eq "orig" ? "ip_orig" : "ip_ext"}]
    if {$proj ne $cur} {
        catch {close_project}
        if {$proj eq "ip_orig"} {
            make_proj ip_orig [list $old/alu.sv $old/register_file.sv $old/control_unit.sv] ORIGINAL_CPU
        } else {
            make_proj ip_ext [list $new/alu.sv $new/register_file.sv $new/redsum_cache.sv $new/control_unit.sv] ""
        }
        set cur $proj
    }
    set name [col $row name]
    set resf $root/build_vivado/$name.result
    file delete -force $resf
    set_property generic "REDSUM_EN=[col $row redsum_en] CACHE_ENTRIES=[col $row cache_entries]" [get_filesets sim_1]
    set_property -name xsim.simulate.xsim.more_options -objects [get_filesets sim_1] -value \
        "-testplusarg MEM=$root/vivado/cases/[col $row hex] -testplusarg EXPECT=[col $row expect] -testplusarg LOAD_WORDS=[col $row load_words] -testplusarg RESULT_FILE=$resf"
    set simerr ""
    if {[catch {launch_simulation -simset sim_1 -mode behavioral; run all} err]} {
        set simerr "simulation error: $err"
        puts "ERROR in $name: $err"
    }
    if {[catch {close_sim -force} err] && $simerr eq ""} {
        set simerr "close_sim error: $err"
        puts "ERROR in $name: $err"
    }
    set r ""
    if {[file exists $resf]} { set f [open $resf r]; set r [string trim [read $f]]; close $f }
    array unset kv
    foreach tok [lrange [split $r " "] 1 end] { lassign [split $tok =] k v; set kv($k) $v }
    # a caught simulation error always fails the case, even if a RESULT file exists
    set reason ""
    if {$simerr ne ""} {
        set reason $simerr
    } elseif {$r eq ""} {
        set reason "no RESULT file"
    } elseif {![info exists kv(pass)] || $kv(pass) ne "1"} {
        set reason [expr {[info exists kv(watchdog)] && $kv(watchdog) ne "none" ? "watchdog expired in $kv(watchdog)" : "testbench check failed"}]
    }
    if {$reason ne ""} {
        incr fails
        puts "FAIL $name: $reason [expr {$r eq "" ? "" : "| $r"}]"
        set kv(pass) 0
    } else {
        puts "PASS $name cycles=$kv(cycles) (behavioral [col $row behav_cycles])"
    }
    foreach k {cycles instrs ar_fetch ar_idx ar_tab cache_hits error x10 watchdog} { if {![info exists kv($k)]} { set kv($k) "" } }
    set diff [expr {$kv(cycles) eq "" ? "" : $kv(cycles) - [col $row behav_cycles]}]
    puts $out "$name,$var,$kv(pass),$kv(cycles),[col $row behav_cycles],$diff,$kv(instrs),$kv(ar_fetch),[col $row behav_ar_fetch],$kv(ar_idx),$kv(ar_tab),[col $row behav_ar_tab],$kv(cache_hits),[col $row behav_cache_hits],$kv(error),$kv(x10),[col $row expect],[version -short],$kv(watchdog),[string map {, ; \n " "} $reason]"
    flush $out
}
close $out
puts "real-IP $set_name: [expr {[llength $rows] - $fails}]/[llength $rows] passed -> $outd/ip_$set_name.csv"
exit [expr {$fails > 0 ? 1 : 0}]

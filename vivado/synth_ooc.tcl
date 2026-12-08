# ============================================================================
# CPU-ONLY, OUT-OF-CONTEXT synthesis + place & route of control_unit for each
# configuration (orig = Rohit's pinned baseline, B, C16, C32, C64).
# NOT YET RUN: no Vivado on the development Mac.
#
#   vivado -mode batch -nojournal -log results/vivado/synth_ooc.log -source vivado/synth_ooc.tcl
#
# Constraints: vivado/ooc_cpu.xdc (10 ns clock + ASSUMED 2 ns I/O budget),
# read BEFORE synthesis so synthesis optimises against them.
# These are CPU-core-only numbers (no AXI BRAM IP, no BRAM, no board I/O).
# Implemented timing = routed WNS at the 10 ns constraint. "est_fmax_mhz" is
# only the estimate 1000/(10 - WNS); the design was not re-implemented at
# that frequency, so it is not an achieved Fmax.
# Output: results/vivado/ooc/<cfg>_*.rpt and results/vivado/ooc_summary.csv
# ============================================================================
set root [file normalize [file dirname [info script]]/..]
set part xck26-sfvc784-2LV-c
set new  $root/riscv-extension.srcs/sources_1/new
set old  $root/baseline/rohit_13661534
set outd $root/results/vivado/ooc
file mkdir $outd

proc util_val {rpt label} {
    if {[regexp "\\|\\s*${label}\\*?\\s*\\|\\s*(\\d+)" $rpt -> v]} { return $v }
    return ""
}

set summ [open $root/results/vivado/ooc_summary.csv w]
puts $summ "config,clb_luts,lut_as_logic,lut_as_memory,clb_regs,bram_tiles,dsps,wns_synth_ns,wns_route_ns,tns_route_ns,failing_endpoints,unconstrained_report,est_fmax_mhz,status"
set fails 0
foreach {cfg redsum cache} {orig - - B 1 0 C16 1 16 C32 1 32 C64 1 64} {
    if {[catch {
        close_project -quiet
        create_project -in_memory -part $part
        if {$cfg eq "orig"} {
            read_verilog -sv [list $old/alu.sv $old/register_file.sv $old/control_unit.sv]
            set gen {}
        } else {
            read_verilog -sv [list $new/alu.sv $new/register_file.sv $new/redsum_cache.sv $new/control_unit.sv]
            set gen [list -generic REDSUM_EN=$redsum -generic CACHE_ENTRIES=$cache]
        }
        read_xdc $root/vivado/ooc_cpu.xdc
        synth_design -top control_unit -part $part -mode out_of_context {*}$gen
        report_clocks -file $outd/${cfg}_clocks.rpt
        check_timing -verbose -file $outd/${cfg}_check_timing_synth.rpt
        report_utilization -file $outd/${cfg}_util_synth.rpt
        report_timing_summary -file $outd/${cfg}_timing_synth.rpt
        set wns_s [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -setup]]
        opt_design
        place_design
        route_design
        check_timing -verbose -file $outd/${cfg}_check_timing_route.rpt
        report_utilization -file $outd/${cfg}_util_route.rpt
        report_utilization -hierarchical -file $outd/${cfg}_util_route_hier.rpt
        report_timing_summary -max_paths 10 -file $outd/${cfg}_timing_route.rpt
        # the cache lookup path starts at the AXI rdata input
        report_timing -from [get_ports rdata*] -max_paths 5 -nworst 1 -file $outd/${cfg}_timing_from_rdata.rpt
        report_methodology -file $outd/${cfg}_methodology.rpt
        set path [get_timing_paths -max_paths 1 -nworst 1 -setup]
        set wns [get_property SLACK $path]
        set ts [report_timing_summary -return_string]
        # Design Timing Summary: header line, dashes line, then the values row
        set tns ""; set nfail ""
        set lines [split $ts \n]
        set hi [lsearch -regexp $lines {^\s*WNS\(ns\)\s+TNS\(ns\)}]
        if {$hi >= 0} {
            set f [regexp -all -inline {\S+} [lindex $lines [expr {$hi + 2}]]]
            set tns [lindex $f 1]; set nfail [lindex $f 2]
        }
        set u [report_utilization -return_string]
        set est [expr {$wns eq "" ? "" : [format %.1f [expr {1000.0 / (10.0 - $wns)}]]}]
        puts $summ "$cfg,[util_val $u {CLB LUTs}],[util_val $u {LUT as Logic}],[util_val $u {LUT as Memory}],[util_val $u {CLB Registers}],[util_val $u {Block RAM Tile}],[util_val $u {DSPs}],$wns_s,$wns,$tns,$nfail,${cfg}_check_timing_route.rpt,$est,ok"
    } err]} {
        incr fails
        puts "ERROR $cfg: $err"
        puts $summ "$cfg,,,,,,,,,,,,,FAILED: [string map {, ;} [lindex [split $err \n] 0]]"
    }
    flush $summ
}
close $summ
puts "done -> $root/results/vivado/ooc_summary.csv"
exit [expr {$fails > 0 ? 1 : 0}]

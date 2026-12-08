# ============================================================================
# FULL-SYSTEM synthesis + implementation: system_top = CPU + axi_bram_ctrl_0
# (from the committed .xci, unmodified). Configs: orig, B, C16 (C32/C64 with
# -tclargs all). NOT YET RUN: no Vivado on the development Mac.
#
#   vivado -mode batch -nojournal -log results/vivado/synth_system.log \
#          -source vivado/synth_system.tcl [-tclargs all]
#
# EXPECTED TO FAIL AS CONFIGURED: the IP is 262144 x 32 bit (1 MiB = 8 Mbit)
# of internal block RAM, about 228 RAMB36; the xck26 has 144 RAMB36
# (~5.1 Mbit, vendor data). Opt/place should then stop on BRAM
# over-utilization. The failure and its message are recorded in
# system_summary.csv; the IP is NOT silently resized. CPU-only results come
# from synth_ooc.tcl.
# Output: results/vivado/system/<cfg>_*.rpt, results/vivado/system_summary.csv
# ============================================================================
set which [expr {[llength $argv] > 0 ? [lindex $argv 0] : "core"}]
set root [file normalize [file dirname [info script]]/..]
set part xck26-sfvc784-2LV-c
set new  $root/riscv-extension.srcs/sources_1/new
set old  $root/baseline/rohit_13661534
set outd $root/results/vivado/system
set ipd  $root/build_vivado/system_ip
file mkdir $outd $ipd

proc util_val {rpt label} {
    if {[regexp "\\|\\s*${label}\\*?\\s*\\|\\s*(\\d+)" $rpt -> v]} { return $v }
    return ""
}

# synthesize the IP once (out-of-context IP checkpoint) in a scratch copy
file copy -force $root/riscv-extension.srcs/sources_1/ip/axi_bram_ctrl_0/axi_bram_ctrl_0.xci $ipd/
if {[catch {
    create_project -in_memory -part $part
    read_ip $ipd/axi_bram_ctrl_0.xci
    upgrade_ip -quiet [get_ips axi_bram_ctrl_0]
    generate_target all [get_ips axi_bram_ctrl_0]
    synth_ip [get_ips axi_bram_ctrl_0]
    close_project
} err]} {
    set summ [open $root/results/vivado/system_summary.csv w]
    puts $summ "config,status"
    puts $summ "all,FAILED in IP synthesis: [string map {, ;} [lindex [split $err \n] 0]]"
    close $summ
    puts "ERROR IP synthesis: $err"
    exit 1
}

set cfgs {orig - - B 1 0 C16 1 16}
if {$which eq "all"} { lappend cfgs C32 1 32 C64 1 64 }
set summ [open $root/results/vivado/system_summary.csv w]
puts $summ "config,clb_luts,lut_as_memory,clb_regs,bram_tiles,uram,wns_synth_ns,wns_route_ns,est_fmax_mhz,status"
set fails 0
foreach {cfg redsum cache} $cfgs {
    if {[catch {
        close_project -quiet
        create_project -in_memory -part $part
        read_ip $ipd/axi_bram_ctrl_0.xci
        if {$cfg eq "orig"} {
            read_verilog -sv [list $old/alu.sv $old/register_file.sv $old/control_unit.sv $root/vivado/system_top.sv]
            set gen [list -verilog_define ORIGINAL_CPU]
        } else {
            read_verilog -sv [list $new/alu.sv $new/register_file.sv $new/redsum_cache.sv $new/control_unit.sv $root/vivado/system_top.sv]
            set gen [list -generic REDSUM_EN=$redsum -generic CACHE_ENTRIES=$cache]
        }
        read_xdc $root/vivado/system.xdc
        synth_design -top system_top -part $part {*}$gen
        report_clocks -file $outd/${cfg}_clocks.rpt
        check_timing -verbose -file $outd/${cfg}_check_timing_synth.rpt
        report_utilization -file $outd/${cfg}_util_synth.rpt
        set wns_s [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -setup]]
        opt_design
        place_design
        route_design
        check_timing -verbose -file $outd/${cfg}_check_timing_route.rpt
        report_utilization -file $outd/${cfg}_util_route.rpt
        report_utilization -hierarchical -file $outd/${cfg}_util_route_hier.rpt
        report_timing_summary -max_paths 10 -file $outd/${cfg}_timing_route.rpt
        report_timing -through [get_pins -hier -filter {NAME =~ cpu/*cache*}] -max_paths 5 -nworst 1 -file $outd/${cfg}_timing_cache.rpt -quiet
        set wns [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -setup]]
        set u [report_utilization -return_string]
        set est [expr {$wns eq "" ? "" : [format %.1f [expr {1000.0 / (10.0 - $wns)}]]}]
        puts $summ "$cfg,[util_val $u {CLB LUTs}],[util_val $u {LUT as Memory}],[util_val $u {CLB Registers}],[util_val $u {Block RAM Tile}],[util_val $u {URAM}],$wns_s,$wns,$est,ok"
    } err]} {
        incr fails
        puts "ERROR $cfg: $err"
        puts $summ "$cfg,,,,,,,,,FAILED: [string map {, ;} [lindex [split $err \n] 0]]"
    }
    flush $summ
}
close $summ
puts "done -> $root/results/vivado/system_summary.csv"
exit [expr {$fails > 0 ? 1 : 0}]

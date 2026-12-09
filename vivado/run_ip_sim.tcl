# ============================================================================
# Real-IP xsim runs: CPU + Xilinx axi_bram_ctrl_0 (from the committed .xci).
# Written for Vivado 2025.1 (smoke and bench were run with it on a BU lab
# machine; see results/vivado/).
#
#   vivado -mode batch -nojournal -source vivado/run_ip_sim.tcl -tclargs smoke
#   vivado -mode batch -nojournal -source vivado/run_ip_sim.tcl -tclargs bench
#   bash vivado/run_ip_cache_sizes.sh [c3264|full1024]   (C32/C64; optional set)
#
# Sets: smoke, bench (orig/B/C16), c3264 (C32/C64 only), full1024 (optional);
# see scripts/export_vivado_cases.py. Each set gets its OWN directory
# build_vivado/<set>/, so a new set never replaces the projects, waveform
# databases or RESULT files of another set, and the script refuses to start
# if results/vivado/ip_<set>.csv already exists (set REDSUM_IP_OVERWRITE=1 to
# allow it). Two throw-away projects are created in build_vivado/<set>/ (the
# team .xpr is not touched): "ip_orig" compiles Rohit's pinned baseline RTL with
# ORIGINAL_CPU defined; "ip_ext" compiles the modified RTL, with generics set
# per case. A case PASSES only if (a) launch_simulation, run and close_sim
# raised no Tcl error, (b) this case's freshly written RESULT file exists,
# and (c) it says pass=1 (testbench checks the expected sum, HALT without
# error, and that no watchdog fired). Anything else is FAIL. Output:
#   results/vivado/ip_<set>.csv      (real-IP numbers next to the behavioral ones)
#   results/vivado/ip_<set>_raw.txt  (every case's raw RESULT line, verbatim)
#   build_vivado/<set>/wdb/<case>.wdb (each case's xsim database, if written)
# Exit status 1 if any case fails or produces no RESULT. The testbench, the
# measurement window and the pass criterion are the same for every set.
# ============================================================================
set set_name [expr {[llength $argv] > 0 ? [lindex $argv 0] : "smoke"}]
set root  [file normalize [file dirname [info script]]/..]
set part  xck26-sfvc784-2LV-c
set xci   $root/riscv-extension.srcs/sources_1/ip/axi_bram_ctrl_0/axi_bram_ctrl_0.xci
set cases $root/vivado/cases/$set_name.csv
set outd  $root/results/vivado
set bdir  $root/build_vivado/$set_name
if {[file exists $outd/ip_$set_name.csv] && !([info exists ::env(REDSUM_IP_OVERWRITE)] && $::env(REDSUM_IP_OVERWRITE) eq "1")} {
    puts "ERROR: $outd/ip_$set_name.csv already exists; refusing to overwrite it (set REDSUM_IP_OVERWRITE=1 to allow)"
    exit 2
}
file mkdir $outd $bdir $bdir/wdb

proc make_proj {name rtl defines} {
    global root part xci bdir
    create_project -force $name $bdir/$name -part $part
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
set raw [open $outd/ip_${set_name}_raw.txt w]
puts $out "name,variant,pass,cycles,behav_cycles,cycles_minus_behav,instrs,ar_fetch,behav_ar_fetch,ar_idx,ar_tab,behav_ar_tab,cache_hits,behav_cache_hits,error,x10,expect,vivado,watchdog,fail_reason,ar_other,cache_misses,mem_result,timeout,behav_instrs,behav_ar_idx,behav_ar_other,behav_cache_misses,cache_entries,seed"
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
    set resf $bdir/$name.result
    file delete -force $resf
    set_property generic "REDSUM_EN=[col $row redsum_en] CACHE_ENTRIES=[col $row cache_entries]" [get_filesets sim_1]
    set_property -name xsim.simulate.xsim.more_options -objects [get_filesets sim_1] -value \
        "-testplusarg MEM=$root/vivado/cases/[col $row hex] -testplusarg EXPECT=[col $row expect] -testplusarg LOAD_WORDS=[col $row load_words] -testplusarg RESULT_FILE=$resf"
    # the previous case's database was already copied; remove it (only inside
    # this set's throw-away project) so a failed launch cannot leave it behind
    foreach w [glob -nocomplain $bdir/$cur/$cur.sim/sim_1/behav/xsim/*.wdb] { catch {file delete -force $w} }
    set simerr ""
    if {[catch {launch_simulation -simset sim_1 -mode behavioral; run all} err]} {
        set simerr "simulation error: $err"
        puts "ERROR in $name: $err"
    }
    if {[catch {close_sim -force} err] && $simerr eq ""} {
        set simerr "close_sim error: $err"
        puts "ERROR in $name: $err"
    }
    # keep this case's xsim waveform database (the next launch would replace it)
    foreach w [glob -nocomplain $bdir/$cur/$cur.sim/sim_1/behav/xsim/*.wdb] {
        catch {file copy -force $w $bdir/wdb/$name.wdb}
    }
    set r ""
    if {[file exists $resf]} { set f [open $resf r]; set r [string trim [read $f]]; close $f }
    puts $raw "$name [expr {$r eq "" ? "NO_RESULT" : $r}]"
    flush $raw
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
    foreach k {cycles instrs ar_fetch ar_idx ar_tab ar_other cache_hits cache_misses error x10 mem_result timeout watchdog} { if {![info exists kv($k)]} { set kv($k) "" } }
    set diff [expr {$kv(cycles) eq "" ? "" : $kv(cycles) - [col $row behav_cycles]}]
    puts $out "$name,$var,$kv(pass),$kv(cycles),[col $row behav_cycles],$diff,$kv(instrs),$kv(ar_fetch),[col $row behav_ar_fetch],$kv(ar_idx),$kv(ar_tab),[col $row behav_ar_tab],$kv(cache_hits),[col $row behav_cache_hits],$kv(error),$kv(x10),[col $row expect],[version -short],$kv(watchdog),[string map {, ; \n " "} $reason],$kv(ar_other),$kv(cache_misses),$kv(mem_result),$kv(timeout),[col $row behav_instrs],[col $row behav_ar_idx],[col $row behav_ar_other],[col $row behav_cache_misses],[col $row cache_entries],[col $row seed]"
    flush $out
}
close $out
close $raw
puts "real-IP $set_name: [expr {[llength $rows] - $fails}]/[llength $rows] passed -> $outd/ip_$set_name.csv"
exit [expr {$fails > 0 ? 1 : 0}]

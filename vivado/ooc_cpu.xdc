# Out-of-context constraints for control_unit (CPU core only).
# 10 ns = 100 MHz target. The AXI ports connect to the BRAM controller inside
# the FPGA; without I/O delays the paths from AXI inputs (rdata, rvalid,
# arready, ...) through the decode/cache-lookup logic would be UNCONSTRAINED in
# an OOC run. A 2.0 ns input/output budget (20% of the period) is an
# ASSUMPTION standing in for the IP's clock-to-out and routing; the
# full-system run (synth_system.tcl) times the real paths.
create_clock -name clk -period 10.000 [get_ports clk]
set_input_delay  -clock clk 2.000 [get_ports -filter {DIRECTION == IN && NAME != clk}]
set_output_delay -clock clk 2.000 [get_ports -filter {DIRECTION == OUT}]

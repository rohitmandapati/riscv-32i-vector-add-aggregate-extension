# Full-system (CPU + AXI BRAM controller IP) constraints. 10 ns clock.
# No pin locations: this is a timing/utilization build, not a board build.
# Top-level I/O (rst in; error/dbg out) is excluded from timing so the report
# reflects internal register-to-register paths, including the real
# BRAM-controller rdata -> CPU decode / cache-lookup paths.
create_clock -name clk -period 10.000 [get_ports clk]
set_false_path -from [get_ports rst]
set_false_path -to [get_ports {error dbg[*]}]

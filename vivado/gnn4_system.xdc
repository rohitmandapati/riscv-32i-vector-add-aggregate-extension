# Core + memory, out-of-context. External I/O budgets are assumptions.
create_clock -name sysclk -period 10.000 [get_ports clk]
set_input_delay 2.000 -clock [get_clocks sysclk] [get_ports {rst pause_req}]
set_output_delay 2.000 -clock [get_clocks sysclk] [get_ports -filter {DIRECTION == OUT}]

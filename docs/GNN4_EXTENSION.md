# Four feature GNN aggregation extension — implementation draft

Status: UNVALIDATED. The execution workspace failed during the first build.
No completed HDL simulation, benchmark, synthesis or timing result is supplied
for this extension. Do not use projected cycles as measured results.

## Goal

For a 4096-node table with four unsigned 32-bit features per node:
    result[k] = sum(table[indices[i]][k] for i in range(N)) mod 2^32
for k=0..3. This is feature-parallel aggregation. Neighbors are still processed
sequentially; there is no multi-neighbor parallel gather or scalar adder tree.

Rinat's scalar instruction/cache experiment remains a separate experiment.
The new comparison uses the SAME four-feature input, addresses and banked
memory in all configurations. Do not compare it directly with the old
one-feature benchmark or present the new memory as the AMD AXI BRAM IP.

## What changes

Only control_unit.sv is replaced. New files:
- gnn_banked_memory.sv: unified 128-KiB, four-bank storage.
- gnn4_system_top.sv: CPU plus banked memory.
- gnn4_tb.sv: self-checking harness.
- gnn4_programs.py: scalar/custom programs, small program assembler, reference.
- run_gnn4.py: test/benchmark images, Verilator runner.
- run_gnn4.tcl and gnn4_system.xdc: Vivado simulation/implementation.
The original .xpr, baseline files, scalar scripts and committed results are
not changed. This installer makes no network calls or Git operations.

## Instruction semantics

Existing cfgtab rs1 sets TABBASE and invalidates the old scalar cache.
cfgout rs1 sets OUTBASE.
redsum4 rd,rs1,rs2 latches index-list pointer/count, clears four accumulators,
reads each neighbor's four features, stores four result words to OUTBASE,
then writes lane 0 to rd and advances PC.

Encoding: custom-0 opcode 0x0b, funct7=0.
cfgtab funct3=0; cfgout funct3=2 with rd=rs2=x0; redsum4 funct3=3.
GNU assembly:
    .insn r 0x0b,0,0,x0,s0,x0
    .insn r 0x0b,2,0,x0,s1,x0
    .insn r 0x0b,3,0,a0,a1,a2

VECTOR_EN defaults to 0, keeping cfgout/redsum4 illegal unless enabled.
VECTOR_EN also depends on REDSUM_EN being enabled.
N=0 still writes four zeros and returns zero.
TABBASE must be 16-byte aligned; index and output pointers 4-byte aligned.
Node IDs must be <4096. Misalignment/invalid ID/read errors halt with error
and leave rd unwritten. Output write errors can leave partially stored output;
rd is written only after all four responses succeed. No rollback is promised.
rd may overlap rs1/rs2 because operands are latched. rd=x0 discards the
register result but still stores all four words.
Reset clears configuration/accumulators/sequencer, not RAM. CPU and memory
transaction logic are reset together. The reset test checks restart after
abandoning a reduction, not every reset phase or CPU-only reset.
No vector cache is implemented. A scalar cache parameter may coexist but
is disabled in all four-feature comparisons.

## Memory and actual parallelism

Memory layout:
- code below 0x2000
- indices at 0x2000, at most 1024 words in the benchmarks
- output at 0x8000, four words with guard words around it
- table at 0x10000, 4096 rows x16 bytes
- mapped memory: 0x00000..0x1ffff (128 KiB)

The CPU bus still truncates addresses to 20 bits. The new memory returns
SLVERR when those 20-bit addresses lie outside the mapped 128-KiB region.
The memory is intentionally smaller than the old 1-MiB IP. It must not
replace that IP in the old scalar experiment or tests that require 1 MiB.

bank = address[3:2]; row = address[16:4].
Feature k of node j is at TABLE+16*j+4*k and therefore in bank k.
All banks have 8192 32-bit words and synchronous read ports.
A scalar load selects one word. A native read accesses all four banks at
the same row. Both paths access the same underlying arrays: there is no
duplicated feature-table copy. Ordinary scalar stores update the data
seen by native reads. Cross-port write/read collisions are outside the
blocking CPU's contract.

P4 uses four simultaneous additions on the native response edge:
    for k in 0..3: acc[k] <= acc[k] + feature[k]
The testbench checks all four updates at the following falling edge.

Each native feature read moves 16 bytes; each scalar read moves 4 bytes.
Both approaches move the same feature bytes. The optimization increases
available feature bandwidth and reduces transaction/control overhead.

## Comparisons

A4: pinned ORIGINAL CPU, unrolled-16 four-feature scalar software.
S4: new instruction, four sequential scalar feature reads per neighbor.
W4: native 128-bit read, buffer then accumulate one lane/cycle.
P4: native 128-bit read, four simultaneous accumulator updates.

A4->S4 measures the fused instruction against software.
S4->P4 combines bandwidth, native-interface/control changes and parallel math.
W4->P4 keeps wide memory fixed and measures the accumulation implementation.
W4 intentionally serializes accumulation; it is an ablation, not a claimed
optimal alternative. Without stalls it should take 4*N more cycles than P4.
That is a prediction to test, not a reported measurement.

Patterns are Rinat's hub/powerlaw/uniform/nonrepeat/contiguous generators.
Lengths are 64/256/1024; benchmark seeds 101/102/103.
Without a cache or content-dependent controller timing, cycle counts should
be independent of the pattern at a fixed length and memory delay.
Primary metric: reset release through EBREAK, including setup and ALL FOUR
result-store responses. Testbench readout is outside the window.

## Running on your machine

Work in a separate COPY of the linked branch, in a path without spaces.
Save the installer from the handoff and run its dry-run, then --apply.
It replaces one source file and adds the files listed above. No push occurs.

No cross compiler is needed for the new test image generation:
    python3 scripts/run_gnn4.py --export --set all

Use Vivado 2025.1 from the repository root:
    vivado -mode batch -source vivado/run_gnn4.tcl -tclargs smoke

Smoke includes zero/one neighbor for all four configurations plus a P4
alignment-fault case. A failure stops acceptance: inspect the log and
results/gnn4/xsim_smoke.csv before running bigger experiments.

Then:
    vivado -mode batch -source vivado/run_gnn4.tcl -tclargs tests
    vivado -mode batch -source vivado/run_gnn4.tcl -tclargs bench
    vivado -mode batch -source vivado/run_gnn4.tcl -tclargs synth

The "bench" xsim mode selects 28 representative cases: seed 101, delay 0,
five patterns at N=256 and hub/uniform at N=1024, on A4/S4/W4/P4.
Use mode "bench_full" for the full 360-case multi-seed benchmark.
The full xsim matrix is intentionally large and can be slow. Run smoke
first. It is acceptable to run a clearly labeled representative benchmark
subset tonight, rather than claiming the entire exported matrix ran.

With an installed Verilator >=5 and C++ toolchain:
    python3 scripts/run_gnn4.py --set smoke
    python3 scripts/run_gnn4.py --set all
The script uses only standard-library Python and the simulator/compiler.
It writes separate results/gnn4/verilator_*.json and a summary. Images and
readable assembly are in build/gnn4/cases.

Existing scalar regression (needs its original RISC-V binutils dependency):
    python3 scripts/run_tests.py
This is still required before claiming scalar backward compatibility; it
has NOT been rerun against the delivered replacement.

## Acceptance and reporting

Check all four stored results, x10, output guards, error paths, bus stability,
request/response counts, per-mode read counts and simultaneous P4 updates.
Directed cases include N=0/1/2/3/7/64/257/1024, repeats, last row, lane order,
overflow, rd aliases/x0, malformed encoding, alignment, mapped-memory faults,
back-to-back reductions, store visibility and reset during execution.
Backpressure uses a deterministic request-pause signal; it is not exhaustive
independent AXI-channel or external-master stress testing.

Record source hash, simulator version, selected cases and raw output.
Do not present zero failures in exported cases as tests run.
Vivado synth mode attempts synthesis/place/route of CPU PLUS the banked
memory, OOC on xck26, constrained to 10 ns. It assumes 2-ns external I/O
budgets and does not set a board clock source or board pins. Report these
qualifications with any area/timing numbers; do not infer Fmax or board
throughput from slack. Check BRAM inference and warnings in the reports.

What to send back for help debugging:
- Python traceback, if image export fails;
- the first ERROR from Vivado plus results/gnn4/xsim_smoke.csv;
- synthesis RAM-inference/utilization and timing reports.

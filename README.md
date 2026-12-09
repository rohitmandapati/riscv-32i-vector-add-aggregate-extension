# Indexed-reduction extension for an RV32I-subset CPU (CS391R1 final project)

This project accelerates GNN-style neighbour aggregation,
`sum = Σ table[indices[i]]` (mod 2^32), on Rohit's multi-cycle RV32I-subset
CPU. It adds two custom instructions, `cfgtab` and `redsum`
([spec](docs/ISA_EXTENSION.md)), plus an optional direct-mapped cache of table
values. Three configurations are compared:

* **A**: optimised scalar software on the **unmodified** CPU.
* **B**: `cfgtab` + `redsum`, without a cache.
* **C16/C32/C64**: the same instructions with a 16-, 32- or 64-entry cache.

Start with [AUDIT.md](AUDIT.md), which covers the source state, the
supported ISA, missing files and deviations. Then see
[EXPERIMENT_LOG.md](EXPERIMENT_LOG.md), [results/summary.md](results/summary.md)
and [docs/REPORT_DRAFT.md](docs/REPORT_DRAFT.md) and [SUBMISSION_CHECKLIST.md](SUBMISSION_CHECKLIST.md).

> **Evidence levels. Keep them apart.**
> 1. **Verilator + behavioral AXI4-Lite memory model**: all regressions and
>    the 1,980-run benchmark (multi-seed). The headline below comes from here.
> 2. **AMD-IP functional simulation** (Vivado 2025.1 xsim with the real
>    `axi_bram_ctrl_0`): 3 smoke + 21 benchmark cases, seed 101 only,
>    orig/B/C16 only. The same 8 cases for C32/C64 are prepared
>    (`vivado/run_ip_cache_sizes.sh`) but **not yet run**.
> 3. **CPU-only out-of-context implementation** (Vivado 2025.1, routed,
>    xck26): `control_unit` alone, orig/B/C16/C32/C64, at a 10 ns constraint
>    with *assumed* 2 ns I/O delays.
>
> Not done: full-system (CPU + AXI BRAM IP) implementation, and any run on
> an FPGA board. No Fmax is claimed.

## Headline (evidence level 1; mean of held-out seeds 101–103, `pg078ish` memory timing, N = 1024)

Ratios are **simulated cycle-count ratios** (behavioral memory model), not
demonstrated FPGA throughput.

| pattern | A cycles | B cycles | C16 cycles | A→B | B→C16 | B→C64 |
|---|---|---|---|---|---|---|
| hub-heavy | 19,887 | 4,129 | 2,959 | 4.82× | 1.40× | 1.67× |
| power-law | 19,887 | 4,129 | 3,795 | 4.82× | 1.09× | 1.19× |
| uniform | 19,887 | 4,129 | 4,125 | 4.82× | 1.00× | 1.01× |
| nonrepeating | 19,887 | 4,129 | 4,129 | 4.82× | 1.00× | 1.00× |
| contiguous | 19,887 | 4,129 | 4,129 | 4.82× | 1.00× | 1.00× |

Cycle counts run from the first cycle after reset release through setup,
`cfgtab`, the kernel, the result store (including its AXI write response) and
the EBREAK. They do not include any external readout of the result.
`results/measurement_audit.txt` re-derives these counts from raw waveforms. See `results/summary.md` for N = 64 and 256, the slow
memory preset and the breakdown of AXI reads.

## Vivado results (BU lab machine, Vivado 2025.1, measured commit `1afa7b2`)

Full tables: [results/vivado_summary.md](results/vivado_summary.md), produced
by `scripts/analyze_vivado.py` from the unmodified raw CSVs, logs and
reports in `results/vivado/`.

**AMD-IP functional simulation (level 2).** 3/3 smoke and 21/21 benchmark
cases pass, all with the correct sum. Every real-IP cycle count is
**exactly one below** the behavioral count for the same case and seed.
Instructions, fetches, table reads and cache hits are identical. The −1 is
a measurement-window difference, not a CPU difference. The behavioral
testbench releases CPU and memory-model reset together, so its first
counted cycle has no handshake while the model's registered ARREADY leaves
reset. The real-IP testbench preloads memory over AXI with the IP already
out of reset, so that cycle does not exist there. Example (seed 101, N=1024,
hub): orig+A 19,886 vs 19,887; B 4,128 vs 4,129; C16 2,892 vs 2,893.

**CPU-only OOC implementation (level 3).** All five configurations
synthesized, placed and routed, and met the 10 ns (100 MHz) constraint.
There are no failing setup or hold endpoints and check_timing is 0 in every
category.

| config | CLB LUTs | registers | LUTRAM | ΔLUTs / Δregs vs orig | routed setup WNS | routed hold WHS |
|---|---|---|---|---|---|---|
| orig | 1,311 | 1,057 | 0 | — | 3.695 ns | 0.107 ns |
| B | 1,493 | 1,179 | 0 | +182 (+13.9%) / +122 (+11.5%) | 2.926 ns | 0.106 ns |
| C16 | 1,592 | 1,209 | 28 | +281 (+21.4%) / +152 (+14.4%) | 3.540 ns | 0.041 ns |
| C32 | 1,616 | 1,225 | 28 | +305 (+23.3%) / +168 (+15.9%) | 3.717 ns | 0.038 ns |
| C64 | 1,683 | 1,257 | 56 | +372 (+28.4%) / +200 (+18.9%) | 3.668 ns | 0.043 ns |

Qualifications:
* These are CPU-core-only numbers: no AXI BRAM IP, no BRAM and no board I/O.
* The AXI-port timing rests on an **assumed** 2 ns input/output delay. The
  same value is used for min and max, which triggers 380 XDCH-2
  methodology warnings per configuration.
* HD.CLK_SRC is not set on the OOC clock port (Timing 38-242, Route
  35-197), so clock delay and skew are not estimated from a real clock
  buffer.
* Slack is not converted into a maximum frequency: the `est_fmax_mhz`
  column in `ooc_summary.csv` is a slack-based extrapolation, not a measured
  frequency.
* **No full-system (CPU + AXI BRAM IP) implementation result exists**
  (`vivado/synth_system.tcl`). Whether the 1 MiB memory fits the xck26 is
  therefore an open question, not an observed result.

## Layout

```
riscv-extension.srcs/sources_1/new/   RTL (control_unit.sv modified, redsum_cache.sv new)
riscv-extension.srcs/sim_1/new/       Rohit's original bram_cpu_tb.sv (unchanged; needs missing binary_search.hex)
riscv-extension.srcs/sources_1/ip/    axi_bram_ctrl_0.xci (unchanged)
sim/          Verilator testbench + BEHAVIORAL AXI4-Lite memory model
sw/           assembler wrapper + ISA-subset checker, programs, data generator, tests
scripts/      sim.py (build/run), run_tests.py, run_bench.py, analyze.py, waveforms.py
baseline/     pinned verbatim copy of Rohit's original RTL (configuration A hardware)
vivado/       real-IP testbench, Vivado Tcl flows, exported cases. tb_ip_top.sv, the
              synthesis flows and the smoke/bench cases are byte-identical to the measured
              commit 1afa7b2 (their "NOT YET RUN" header comments predate the run);
              run_ip_sim.tcl later gained per-set build directories, an overwrite guard
              and extra output columns, and run_ip_cache_sizes.sh was added for C32/C64
results/      bench.csv, tests.json, summary.md/json, figures/, waveforms/,
              vivado/ (raw Vivado CSVs, logs, reports), vivado_summary.md/json
docs/         ISA spec, literature, report outline
```

## Prerequisites (macOS or Linux)

```sh
brew install verilator riscv64-elf-binutils   # Verilator >= 5.0 (needs --timing)
python3 -m pip install matplotlib             # figures only
```

On Linux, install `verilator` (5.x) and `binutils-riscv64-unknown-elf`, then
set `RISCV_PREFIX=riscv64-unknown-elf-`. Builds go to `build/`, or to
`~/.cache/cs391r1-redsum-build` when the checkout path contains a space,
because Verilator's make cannot build there. Override with `SIM_BUILD_DIR`.

## Commands

```sh
python3 scripts/verify_baseline.py      # pinned original RTL: SHA-256 (+ git blob ids if in a clone)
python3 scripts/run_tests.py            # full regression: 660 runs, exit 1 on any failure (~1 min)
python3 scripts/run_tests.py --quick    # fewer memory-timing seeds
python3 scripts/run_bench.py            # 1980 benchmark runs -> results/bench.csv
python3 scripts/analyze.py              # -> results/summary.md, summary.json, figures/*.png
python3 scripts/waveforms.py            # -> results/waveforms/*.vcd + rendered *.png
python3 scripts/audit_measurements.py   # re-derive counters from VCDs, check every CSV row, recompute summary
python3 scripts/analyze_vivado.py       # summarise + cross-check imported Vivado evidence -> results/vivado_summary.md
```

Simulation variants, built by `scripts/sim.py`:

| variant | RTL | parameters |
|---|---|---|
| `orig` | `baseline/rohit_13661534/` (verbatim copy of commit `13661534`, SHA-256 checked) | — |
| `ext0` | modified RTL | `REDSUM_EN=0` (custom-0 illegal, as originally) |
| `B` | modified RTL | `REDSUM_EN=1 CACHE_ENTRIES=0` (the module's default) |
| `C16`/`C32`/`C64` | modified RTL | `REDSUM_EN=1 CACHE_ENTRIES=16/32/64` |

To run one simulation by hand (after `run_tests.py` has built the binaries):

```sh
~/.cache/cs391r1-redsum-build/B/Vtb_top +MEM=<image.hex> +EXPECT=<hex sum> \
    +AR_LAT=0 +R_LAT=0 +KSTART=<pc> +KEND=<pc> [+VCD=wave.vcd] [+STALL_PCT=35 +SEED=1]
```

The testbench prints one `RESULT pass=… cycles=… instrs=… ar_fetch=…
ar_idx=… ar_tab=… cache_hits=… …` line. Its plusargs are documented at the
top of `sim/tb_top.sv` and `sim/axi_lite_mem_model.sv`.

### Vivado (needs a machine with Vivado 2025.1, e.g. the BU lab machines)

```sh
bash vivado/run_all_vivado.sh          # all stages below, stops at the first failure
bash vivado/run_all_vivado.sh smoke    # only the real-IP smoke test
# individually:
vivado -mode batch -nojournal -source vivado/run_ip_sim.tcl -tclargs smoke   # orig A, B, C16 on the real IP
vivado -mode batch -nojournal -source vivado/run_ip_sim.tcl -tclargs bench   # 21 representative cases
vivado -mode batch -nojournal -source vivado/synth_ooc.tcl                   # CPU-only OOC, orig/B/C16/C32/C64
vivado -mode batch -nojournal -source vivado/synth_system.tcl [-tclargs all] # CPU + AXI BRAM IP
# cache sizes not yet run with the IP (do not repeat orig/B/C16):
bash vivado/run_ip_cache_sizes.sh            # c3264: C32 + C64, the same 8 seed-101 cases (16 runs)
bash vivado/run_ip_cache_sizes.sh full1024   # optional: N=1024, 5 patterns, seeds 101-103 (65 runs)
```

`run_ip_cache_sizes.sh` verifies the SHA-256 of every input (RTL, baseline,
testbench, IP `.xci`, case list, memory images) against
`vivado/cases/<set>.inputs.sha256`, refuses to overwrite earlier output, and
afterwards checks that every pre-existing file under `results/` and every
`*.wdb`/`*.result` under `build_vivado/` is unchanged. Each set builds in its
own `build_vivado/<set>/` and keeps one waveform database per case
(`build_vivado/<set>/wdb/`). Before using Vivado time,
`python3 scripts/precheck_ip_cases.py c3264 full1024` runs every case through
the same testbench with the behavioral stand-in for the IP (not a Vivado
result).

No full-system result exists yet. As configured, the 1 MiB IP needs
about 228 RAMB36 and the xck26 has 144 (vendor data), so a capacity failure
is *anticipated* but not observed. The script records whatever happens and
does not resize the IP.

Outputs go to `results/vivado/`: `ip_smoke.csv`, `ip_bench.csv`, and later
`ip_c3264.csv`/`ip_full1024.csv` with `_raw.txt` and `.SOURCE_VERSION` (real-IP
counts next to the behavioral counts for the same case), `ooc_summary.csv`,
`system_summary.csv`, the per-config `.rpt` files and the `.log` files. The
`.rpt`/`.log` files under `results/vivado/` are deliberately committed even
though `.gitignore` excludes those extensions elsewhere. The cases in
`vivado/cases/` are regenerated with `python3 scripts/export_vivado_cases.py`.
Without Vivado, `python3 scripts/check_ip_tb_logic.py` checks the IP
testbench's own logic against a labelled behavioral stand-in for the IP.

All scripts create throw-away projects under `build_vivado/` or in memory;
the team's `riscv-extension.xpr` is not modified. In the GUI, the existing
project now builds `control_unit` with the module defaults, which is
configuration B. Report out-of-context numbers as "CPU core only, OOC, with
an assumed 2 ns I/O budget", and full-system numbers as "CPU + AXI BRAM IP,
no pin constraints". Take implemented timing from the routed (`_route`)
reports, never from synthesis estimates or from the simulation clock.

## Memory map used by all programs

| bytes | contents |
|---|---|
| 0x00000–0x01FFF | code |
| 0x02000–0x02FFF | index list (≤ 1,024 words) |
| 0x04000–0x07FFF | feature table (4,096 words) |
| 0x08000 | result word (`sw a0` before `ebreak`) |
| 0x08004 | flag word (reset test) |
| 0x10000–0x13FFF | second table (cfgtab-invalidation test) |

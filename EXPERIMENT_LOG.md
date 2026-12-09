# Experiment log

> Wording rule: every "×" below is a **simulated cycle-count ratio** under
> the behavioral memory model, not a demonstrated FPGA throughput.

Results E0–E6 come from RTL simulation (Verilator 5.054) of the CPU with
the **behavioral AXI4-Lite memory model**. E7, E9 and E10 (AMD-IP
functional simulation) and E8 (CPU-only implementation) come from Vivado
2025.1. Keep
the three evidence classes apart. The
machine-readable data are `results/bench.csv` (one row per run, including
the commit, configuration, seed, correctness, cycles, instructions, AXI reads
by type and cache hits/misses) and `results/tests.json`. The summaries are
`results/summary.md` and `results/summary.json`.

## Frozen protocol (fixed before any optimisation)

* **Reference.** sum = Σ table[idx[i]] mod 2^32, computed in Python
  (`sw/datagen.py: reference_sum`), independently of the RTL and the
  assembly.
* **Inputs.** A 4,096 × uint32 table, `Random(f"table-{seed}")`. Five
  patterns (hub, powerlaw, uniform, nonrepeat, contiguous) with the frozen
  definitions in `sw/datagen.py`. N ∈ {64, 256, 1024}.
* **Seeds.** Primary seeds 1, 2 and 3 are the only ones used to make
  choices. Held-out seeds 101, 102 and 103 are used for validation and for
  every reported number.
* **Memory timing.** Preset `pg078ish` (AR_LAT=0, R_LAT=0, AW_LAT=0, B_LAT=1)
  is primary and `slow` (1/2/1/2) is a sensitivity check. Within a preset,
  timing is identical for every program and configuration.
* **Timing boundary.** From the first cycle after reset release (fetch at
  PC 0) through the EBREAK cycle. This includes the `li` setup, `cfgtab`,
  the kernel and the result store `sw a0, 0x8000`, including its AXI write
  response. It excludes any external readout of the result, which the
  testbench does by backdoor after the halt. In the behavioral testbench,
  cycle 1 carries no handshake, because the memory model's registered
  ARREADY is leaving reset (see the audit below). Host memory
  initialisation is a `$readmemh` backdoor before time 0 and is never
  counted. A "kernel" window (PC `kernel_start` → `kernel_end`) is recorded
  separately for diagnosis.
* **Counting.** Only accepted handshakes (VALID && READY) are counted. AR
  handshakes in state READY are instruction fetches; other AR handshakes are
  classified by address as index reads (0x2000–0x3FFF) or table reads
  (0x4000–0x7FFF). Instructions are EXECUTE-state cycles (one per
  instruction).
* **Acceptance.** x10 == MEM[0x8000] == reference, `error` == 0, zero AXI
  stability violations, AR count == R count, and (for C) RTL cache hits ==
  an independent Python direct-mapped model.

## Experiments (in order)

| id | hypothesis | single change | result | decision |
|---|---|---|---|---|
| E0 | The flow works end to end | Verilator TB + behavioral memory; `A_unroll8` on the **original** CPU, uniform, N=64, seed 1 | pass, 1,311 cycles, 350 instructions, 478 reads (350 fetch / 64 index / 64 table) | baseline flow retained |
| E1 | `redsum` removes per-element instruction fetches, giving ~4–5× | Add `cfgtab`/`redsum` (B) | Same input: pass, 289 cycles, 9 instructions, 137 reads. Held-out N=1024: A_unroll16 19,887 vs B 4,129 cycles = **4.82×** (`slow` preset: 4.06×) | retained (commit 16b3208) |
| E2 | The extension does not perturb ordinary code | Run scalar A on `orig`, `ext0` (REDSUM_EN=0), `B` and `C16` | `A_unroll8`: cycles, instructions and every handshake count identical in all 180 (preset, pattern, N, seed) groups. `isa_regression`: 3,247 cycles on all six configurations, identical under random backpressure too | confirmed |
| E3 | Unrolling makes A a fairer, stronger baseline | Sweep A_simple / unroll 4 / 8 / 16 (primary seeds) | N=1024 `pg078ish`: 25,635 / 21,039 / 20,271 / **19,887** cycles. A's cycle count is data-independent, so held-out seeds give identical numbers. Lower bound for the 5-instruction body (lw, slli, add, lw, add) at this timing is 19 cycles/element; unroll16 reaches 19.42 | **A = A_unroll16** |
| E4 | A 16-entry table cache helps hub and powerlaw but not uniform, nonrepeat or contiguous | Add `redsum_cache`, 16 entries (C16) | N=1024 held-out, B/C16: hub **1.40×** (57.1% hits), powerlaw 1.09× (16.3%), uniform 1.00× (0.2%), nonrepeat 1.00×, contiguous 1.00×. Misses cost 0 extra cycles. The table-read count falls from 1,024 to 439 (hub) | retained (prediction confirmed) |
| E5 | Larger caches help skewed traffic more | C32, C64 | hub B/C: 1.40 → 1.60 → 1.67×; powerlaw 1.09 → 1.13 → 1.19×; others ≤1.01× | reported; area cost measured in E8 (CPU-only OOC) |
| E6 | Results generalise beyond the seeds used for choices | Compare primary and held-out seeds | B/C16 speedup at N=1024: hub 1.383 vs 1.395, powerlaw 1.094 vs 1.088 (primary vs held-out); the full table is in `results/summary.md` | consistent |
| E7 | The behavioral `pg078ish` model matches the real AMD `axi_bram_ctrl_0` | Vivado 2025.1 xsim, `vivado/tb_ip_top.sv`, commit `1afa7b2`. Smoke: hub N=16 on orig+A, B, C16. Bench: five patterns at N=256, hub/uniform at N=1024, on orig+A, B, C16. Seed 101 only; no C32/C64 | 3/3 + 21/21 pass with the correct sum. Instructions, fetches, index/table reads and cache hits identical to the behavioral run of the same case. Cycles exactly −1 in all 24 cases (testbench start-up window, see below). E.g. hub N=1024: orig 19,886, B 4,128, C16 2,892 (618 hits) | confirmed for these cases |
| E8 | What do B and the cache cost in area and timing? | Vivado 2025.1 out-of-context synth + place + route of `control_unit` (CPU only), xck26, 10 ns clock, assumed 2 ns I/O delays | All five met 10 ns; no failing setup/hold endpoints; check_timing clean. LUTs / FFs: orig 1,311 / 1,057; B 1,493 / 1,179; C16 1,592 / 1,209 (28 LUTRAM); C32 1,616 / 1,225 (28 LUTRAM); C64 1,683 / 1,257 (56 LUTRAM). Routed WNS 2.926–3.717 ns, WHS 0.038–0.107 ns. Cache `rdata` lookup path slack 4.694–5.106 ns, not critical | measured (CPU-only; no Fmax claimed; full system not built) |

### Observations worth reporting

* **Hub hit rate is only ~57% with 16 entries.** That looks low for "16 hub
  nodes", but 16 randomly placed hub IDs collide in a 16-set direct-mapped
  cache (birthday effect). 64 entries reach 81%. This argues for
  associativity, or hashing the set index, as future work.
* **Contiguous IDs get no cache benefit.** The cache is keyed by index with
  one word per entry, so there is no spatial locality to exploit, and every
  index appears once.
* **Where the A→B speedup comes from.** At N=1024, A issues 5,262 fetches,
  1,024 index reads and 1,024 table reads; B issues 9 fetches plus the same
  2,048 data reads. Almost all of the 4.8× comes from removing instruction
  fetches and execution, which answers the proposal's central question. The
  cache then removes up to 57% (C16) or 81% (C64) of the table reads on
  hub traffic.
* **The slower memory preset shrinks A→B** (4.82× → 4.06×) but not B→C
  (1.40× in both). Each read costs more, and B is entirely read-bound.

## Failures, bugs and regressions (kept on purpose)

| id | what happened | fix |
|---|---|---|
| F1 | Icarus Verilog rejects the original `control_unit.sv` (use before declaration) | Use Verilator; RTL unchanged |
| F2 | Verilator's make refuses build directories whose path contains a space (`Final Project`) | Build in `~/.cache/cs391r1-redsum-build`, or set `SIM_BUILD_DIR` |
| F3 | The ISA-regression program assembled to contain **JAL**: `as` relaxed a long `bne … fail` into `beq` + `jal`. `rvasm.check_isa` caught it before simulation | Use short forward branches only and log failures to memory |
| F4 | `store_then_cfgtab_same_base` did **not** detect a mutant with cfgtab invalidation removed. The modified row shared a set with other indices and had been evicted anyway | Test pinned to a conflict-free row (700) with an assertion; the mutant is now killed on C16/C32/C64 |
| F5 | Figure 3 (cache-size sweep) included scalar-A runs on C16 hardware, giving a bogus 0.35× point | Filter on program; the tables were never affected |
| F6 | The waveform renderer drew constant zeros: the VCD timescale is 1 ps, not 1 ns | Parse `$timescale` |
| F7 | One test generator indexed the 4,096-row table with out-of-range IDs (Python IndexError) | The expected value is built explicitly |
| F8 | **Weak test:** `reset_mid_redsum` expected sum was 0x00000000. After reset (TABBASE=0) the hub indices addressed empty memory, so a CPU that wrongly returned 0 would have passed. The targeted mutants were still killed, through cache/TABBASE leakage | Hubs placed so MEM32[4·hub] holds nonzero decoy values; expected sum is now 0x79797975. Both reset mutants re-checked and still killed. The test also now asserts that the reset landed in a `redsum` state (8–11). It did in all 20 runs (states 8, 9, 10) |
| F9 | The audit's own start-up-cycle check wrongly required the first handshake in cycle 2 under random backpressure | Assertion restricted to no-stall runs |
| F10 | A comment line beginning "Verilator." in the IP stub was parsed as a Verilator pragma | Comment reworded |
| F11 | Real-IP testbench robustness, found before the first Vivado run. (a) Counters relied on default initialisation. They are `longint`, a 2-state type that starts at 0, so this was not a live X bug. (b) A stalled AXI handshake in preload, execution or readback could hang xsim forever. (c) `run_ip_sim.tcl` could report PASS from a result file even after a caught simulation error | (a) Counters explicitly initialised and held at 0 during reset/preload; smoke cycles unchanged (356/96/92 with the stub). (b) Independent per-phase watchdog writes pass=0 watchdog=<phase>; stub hang injection shows all three phases caught. (c) Any caught `launch_simulation`/`run`/`close_sim` error fails the case; checked with a tclsh mock of the Vivado commands (6 scenarios) |

## Measurement audit (scripts/audit_measurements.py → results/measurement_audit.txt)

No defect was found in the measurement or reporting code. What was checked:

* **Counters vs raw waveforms.** For 5 runs (A, B, C16, with and without
  random backpressure), cycles, EXECUTE cycles, fetch/index/table AR
  handshakes and cache hits were recomputed from the VCD alone. They equal
  the testbench's counters.
* **Boundaries.** The first counted cycle is the first rising edge after
  reset release. The last counted cycle is the EXECUTE of EBREAK. The result
  store's B handshake completes before the EBREAK fetch, and
  MEM[0x8000] == x10.
* **Raw rows (all 1,980).** Correct result, AR count == R count, fetches ==
  instructions, index reads == N, table reads == N − hits,
  hits + misses == N, hits == the independent Python cache model, exactly
  one store.
* **Exact cycle model, matching every row.**
  * `pg078ish`: cycles = 5 + 3·instructions + 2·data_reads + 1·redsum.
  * `slow`: cycles = 6 + 6·instructions + 5·data_reads + 1·redsum.
  * The constant lumps the start-up cycle with the single store's extra
    cycles; they cannot be separated, because every program has exactly one
    store.
* **Why a miss adds no cycles, and a hit saves exactly one read.** The
  lookup is combinational on the AXI `rdata` in the same `RS_IDX_WAIT`
  cycle in which the index arrives. A miss then follows exactly B's path
  (`RS_TAB_ADDR`, `RS_TAB_WAIT`), and the fill happens in `RS_TAB_WAIT` in
  parallel with the accumulate. A hit skips those two states, saving 2
  cycles (`pg078ish`) or 5 cycles (`slow`).
* **Timing cost (measured CPU-only, E8).** This puts a new combinational path
  into the CPU: `rdata` → cache set select (`rdata[log2E-1:0]` muxes tag and
  value) → tag compare with `rdata[17:log2E]` → `cache_hit` → next-state,
  `rs_cnt` and `rs_acc` enables. In parallel, `cache_data` feeds the 32-bit
  `rs_acc + cache_data` adder. In the full system `rdata` comes from the
  BRAM controller's output, so this is the path to read in
  `*_timing_from_rdata.rpt` (OOC) and `*_timing_cache.rpt` (system). A
  registered lookup would remove the path at the cost of +1 cycle per
  element. In the CPU-only OOC implementation, with the assumed 2 ns input
  delay, the worst `rdata`-sourced path has 4.694–5.106 ns slack in
  C16–C64 and is not the critical path. The real IP's output timing in a
  full system is still unverified.
* **Summary.** `summary.json` and the README headline table were
  recomputed from the raw CSV using held-out seeds only. They match
  exactly.

## Mutation check of the test suite

Each mutant was applied to the RTL, the quick suite was run, and the RTL was
restored. Restoration was verified with `git diff`.

| mutant | killed by |
|---|---|
| cfgtab does not invalidate the cache | cfgtab_invalidates_new_base, store_then_cfgtab_same_base (after F4) |
| reset does not invalidate the cache | reset_mid_redsum |
| TABBASE not cleared by reset | reset_mid_redsum |
| accumulator off by one on the last element | 8+ redsum tests |
| table-read SLVERR ignored | slverr_on_table_read |
| SRA implemented as SRL (base ISA) | isa_regression |
| cache tag compare removed | 8+ redsum tests |

## ZIP reproduction (2026-12-07)

`bash scripts/verify_zip.sh <empty dir>` builds the submission ZIP with
`git archive`. It extracts the ZIP into an empty directory (no `.git`, no
build cache, fresh `SIM_BUILD_DIR`) and runs the documented commands there.
Result for the ZIP of commit `a2d3b2a`:
* `SOURCE_VERSION` was stamped correctly.
* Baseline SHA-256 OK. The git blob check was skipped, as expected without
  `.git`.
* 660/660 regression runs passed and 1,980/1,980 benchmark runs passed.
* Regenerated `bench.csv` was identical to the committed one, ignoring the
  commit column.
* Audit ALL PASS; the IP-testbench stub check passed.

This is separate from the earlier fresh-clone check: the ZIP check uses no
git history at all.

## Not yet done

* Full-system (CPU + AXI BRAM IP) implementation: no result. A
  BRAM-capacity problem with the 1 MiB IP is anticipated, not observed.
* Execution on an FPGA board.
* Real-IP simulation of the `slow`-like timing: not possible with the
  committed IP (one fixed timing). C32/C64 and seeds 102–103 were run
  later; see "Final outcomes" (E9, E10).
* Vivado (real-IP or OOC) runs of the merged `control_unit.sv` (after the
  four-feature merge); only Verilator equivalence was checked (E11).
* A `SINGLE_PORT_BRAM=1` vs `=0` timing comparison (Vivado only).

## C32/C64 real-IP preparation (2026-12-08; run afterwards, see E9/E10)

* New case sets (`scripts/export_vivado_cases.py`): `c3264` is the same 8
  seed-101 cases as smoke+bench (hub N=16; five patterns at N=256; hub and
  uniform at N=1024) for C32 and C64 only, 16 runs. `full1024` (optional)
  is N=1024 for all five patterns, seeds 101–103 and all five
  configurations, minus the 10 N=1024 cases already in bench/c3264: 65
  runs. C32/C64 use the existing `B_redsum_*_101.hex` images. The exporter
  never rewrites an existing image with different content. Regenerating
  left `smoke.csv`, `bench.csv` and all 16 earlier images byte-identical.
* RTL, baseline, `tb_ip_top.sv`, the IP `.xci` and the smoke/bench cases
  are unchanged since the measured commit `1afa7b2`, checked with git diff.
  So the testbench, measurement window and pass criterion are the ones
  used for C16.
* `vivado/run_ip_sim.tcl` changes (runner only):
  * each set builds in `build_vivado/<set>/` and refuses to overwrite an
    existing `results/vivado/ip_<set>.csv`;
  * it keeps every case's raw RESULT line (`ip_<set>_raw.txt`) and xsim
    database (`build_vivado/<set>/wdb/`), removing the previous database
    first so that a failed launch cannot leave a stale one behind;
  * it adds the columns ar_other, cache_misses, mem_result, timeout and the
    matching behavioral values.
* Driver `vivado/run_ip_cache_sizes.sh`: checks the Vivado version (2025.1
  required), the input SHA-256 manifest, that no earlier output exists, and
  afterwards that every pre-existing result/waveform file is unchanged.
  Tested with a fake `vivado` (mocked Tcl commands): success, a failing
  case (exit 1), a rerun (refused, exit 2), a tampered input (refused, exit
  2), and a modified pre-existing result (exit 3).
* Pre-check without Vivado (`scripts/precheck_ip_cases.py c3264
  full1024`): all 81 cases ran through `tb_ip_top.sv` with the behavioral
  stand-in for the IP. All passed, with every counter equal to the
  behavioral reference and cycles = behavioral − 1. This validates the
  case files only. It is **not** a real-IP result.
* `scripts/analyze_vivado.py` picks up `ip_c3264.csv` / `ip_full1024.csv`
  once imported. It checks every counter against the case list,
  `results/bench.csv` and the raw RESULT lines, and draws
  `results/figures/ip_cycles_seed101.png`, plus `ip_cycles_n1024_3seeds.png`
  only when all 75 N=1024 cases exist. Until then the figure shows C32/C64
  as dashed outlines labelled "not run".

## Final outcomes (2026-12-08)

| # | question | setup | result | status |
|---|---|---|---|---|
| E9 | Does the real IP match the behavioral model for C32/C64? | Vivado 2025.1 xsim on `cs730-test4.bu.edu`, set `c3264` (the same 8 seed-101 cases as C16), measured commit `3aeb40f`, `vivado/run_ip_cache_sizes.sh` | 16/16 pass with the correct sum. Cycles exactly −1, and every recorded counter (fetches, index/table/other reads, hits, misses) equals the behavioral run. Hub N=1024: C32 2,634 cycles (747 hits), C64 2,490 (819 hits) | confirmed |
| E10 | Do the held-out three-seed results hold on the real IP for all patterns? | Set `full1024`: N=1024, five patterns, seeds 101–103, all five configurations, minus cases already run (65 runs), commit `3aeb40f` | 65/65 pass with the same −1 / identical-counter result. With E7 and E9, all 75 N=1024 cases are covered. Mean real-IP cycles: A 19,886; B 4,128; hub C16/C32/C64 2,958 / 2,578 / 2,467.3; powerlaw 3,794 / 3,666.7 / 3,480; uniform 4,124 / 4,118 / 4,103.3; nonrepeat and contiguous 4,128. Speedup A→C64: hub 8.06×, powerlaw 5.71× | confirmed; the behavioral means in E4/E5 carry over (each is real-IP + 1) |
| E11 | Is the merged `control_unit.sv` (four-feature extension, `VECTOR_EN=0`) backward-compatible with the measured single-feature design? | Trial merge of this branch (`aa04d77`) with `main` (`d4a7d18`) in a scratch clone; Verilator 5.054 | 660/660 regression runs pass. All 1,980 benchmark rows identical to `results/bench.csv` (commit column ignored). 105/105 real-IP cases pass `tb_ip_top.sv` with the behavioral stand-in for the IP. Measurement audit ALL PASS. Four-feature smoke (`run_gnn4.py --set smoke`) 9/9 | equivalent in simulation. **Not** re-measured in Vivado: E7–E10 and E8 apply to `control_unit.sv` blob `3c2d93b` |

Summary of the final evidence:

* **Real IP.** 105/105 cases with the AMD `axi_bram_ctrl_0`, covering all
  five configurations. Each real-IP cycle count equals the behavioral count
  minus one start-up cycle, and every other recorded counter is identical.
  Cross-checks (`scripts/analyze_vivado.py`) report "ALL CONSISTENT". Raw
  evidence is in `results/vivado/ip_{smoke,bench,c3264,full1024}*`.
* **Implementation.** CPU-only OOC numbers (E8) are unchanged. No Fmax,
  no full-system implementation and no board run.
* **Four-feature extension.** Rohit Mandapati's work, documented in
  `docs/GNN4_EXTENSION.md` with results in `results/gnn4/`: 597/597 xsim
  cases pass. At N=1024 with zero additional memory delay, A4 44,497 → P4 4,145 cycles. Its
  128 KiB banked memory differs from the AMD IP, so its numbers are not
  compared with E0–E10.
* **Waveforms.** Figure 3 of the final report includes an actual Vivado
  XSim waveform. That screenshot is in the report, not in this repository.
  The waveform renderings in `results/waveforms/` come from Verilator VCDs.
  This replaces the earlier "Not yet done" item, which said there were no
  xsim waveform screenshots.
* **Archived.** The pre-submission audit, checklist and report draft
  moved to `docs/archive/`.


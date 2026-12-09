> **Archived 2026-12-08.** Pre-submission working document, kept for provenance. It predates the C32/C64 and three-seed real-IP runs and the merge with the four-feature extension, so its "pending"/"not yet run" statements are out of date. Current results: `README.md`, `EXPERIMENT_LOG.md`, `results/vivado_summary.md`.

# DRAFT: Accelerating GNN Neighbourhood Aggregation with a RISC-V Indexed-Reduction Instruction and a Small Table-Value Cache

CS391R1 Final Project Report: **DRAFT, not submission-ready** (see
`SUBMISSION_CHECKLIST.md`)
Rinat Rizvanov (rinatr) · Mohammad Habibeh (mhabibeh) · Rohit Mandapati (rohitm06)

**Source code:** `<private GitHub URL: to be filled in once the repository is private>`
(work currently on branch `rinat/indexed-reduction`)

> **Evidence levels. Every number is labelled with one of these.**
> 1. **Verilator + behavioral memory.** RTL simulation in Verilator 5.054
>    with a behavioral AXI4-Lite memory model written for this project. This
>    covers all regressions and the multi-seed benchmark. Headline ratios
>    are means over held-out seeds 101–103.
> 2. **AMD-IP functional simulation.** Vivado 2025.1 xsim with the real
>    `axi_bram_ctrl_0` IP (v4.1). This covers 24 cases at seed 101 only,
>    on orig/B/C16 only. [PENDING: the same cases for C32/C64 are prepared
>    but not yet run with the IP.]
> 3. **CPU-only implementation.** Vivado 2025.1 out-of-context synthesis,
>    placement and routing of `control_unit` alone (xck26) at a 10 ns
>    constraint, with assumed 2 ns I/O delays.
>
> All ratios are *simulated cycle-count ratios*, not measured FPGA
> throughput. Nothing was implemented as a full system (CPU + AXI BRAM IP)
> or run on an FPGA board. No maximum frequency is claimed. Vivado evidence
> comes from commit `1afa7b2` (`results/vivado/MEASURED_SOURCE_VERSION`).
> The RTL and Vivado scripts are unchanged since then.

---

## 1. Introduction

**Goal.** Graph-neural-network message passing spends much of its time in
neighbourhood aggregation. For one feature per node this is the indexed
reduction `sum = Σ table[indices[i]] (mod 2^32)`, where `indices` lists
neighbour IDs and `table` holds one 32-bit feature per node. We extended
Rohit's Lab 3/4 processor with a custom indexed-reduction instruction and,
as a second step, a small cache of table values. The central question was
how much of the cost comes from repeated **instruction fetch and execute**,
and how much from **repeated table reads**. The A→B and B→C comparisons
separate the two.

**Scope** (from the proposal): A = optimised scalar software on the
unmodified CPU; B = `cfgtab` + `redsum` without a cache; C = B plus a
direct-mapped table-value cache (16 entries, and also 32/64). The vector
stretch goal was not started.

## 2. Approach

### 2.1 Baseline processor (as found)
* Non-pipelined, multi-cycle FSM: READY (AR) → FETCHING (R) → EXECUTE, plus
  LOAD and STORE states.
* One AXI4-Lite master to the `axi_bram_ctrl_0` IP: 20-bit address,
  32-bit data, 1 MiB.
* It implements a **subset** of RV32I. There is **no JAL/JALR/AUIPC**, no
  SLT*, no LBU/LHU and no BLTU/BGEU (AUDIT.md §3). Every program was
  therefore written in assembly with branch-only loops and checked by an
  instruction-subset checker. That checker caught the assembler silently
  turning a long branch into a JAL.

### 2.2 Idea for improving processor performance
Two instructions in the RISC-V **custom-0** opcode space (`0001011`). The
RISC-V unprivileged spec reserves custom-0 for custom extensions (Table 70).

| instruction | semantics |
|---|---|
| `cfgtab rs1` | TABBASE ← x[rs1]; invalidate the table-value cache |
| `redsum rd, rs1, rs2` | rd ← Σ_{i<x[rs2]} MEM32[TABBASE + 4·MEM32[x[rs1] + 4i]] mod 2^32 |

* `redsum` is **blocking** and uses the CPU's single existing AXI read
  port, so there is no second master and no arbiter.
* N=0 writes 0 to `rd`. `rd = x0` discards the result. Operands are
  latched at issue, so `rd` may overlap `rs1` or `rs2`.
* A misaligned list or table base, or any AXI error response, sets `error`
  and halts without writing `rd`. This follows the CPU's existing fault
  convention.
* Addresses wrap modulo 2^20, like ordinary loads (the 1 MiB space is fully
  populated).
* Full specification: `docs/ISA_EXTENSION.md`.

**Cache (C).**
* Direct-mapped and read-only. It caches **table values only**; the index
  stream is never cached.
* Each entry holds a valid bit, a tag and a 32-bit value. The key is index
  bits [17:0], the only bits that affect the address.
* It is invalidated on reset and on every `cfgtab`. The table must not
  change between a `cfgtab` and the `redsum` that uses it; software
  re-issues `cfgtab` after modifying the table.

**Reconciling "single-port BRAM".** The proposal cited a Lab 5 IP with
`SINGLE_PORT_BRAM=1`, while Rohit's project uses `=0` ("2 BRAM ports").
According to PG078, that parameter controls the IP's *internal* BRAM ports:
with `=0`, Port A is the write port and Port B the read port. On the CPU
side both settings present one AXI4-Lite slave. Our CPU never overlaps a
read with a write, so the proposal's "one AXI interface, blocking" design is
unaffected.

### 2.3 Code walk-through
`riscv-extension.srcs/sources_1/new/control_unit.sv`, issue (lines 343–355):

```systemverilog
else if (is_redsum) begin
    // operands are latched here, so rd may overlap rs1/rs2
    if (reg_read_1[1:0] != 2'b00 || tab_base[1:0] != 2'b00) begin
        error_reg <= 1;   // misaligned index list or table
        state <= HALT;
    end
    else begin
        rs_ptr <= reg_read_1;
        rs_cnt <= reg_read_2;
        rs_acc <= 0;
        state  <= (reg_read_2 == 0) ? RS_DONE : RS_IDX_ADDR;
    end
end
```

Index arrives, with the cache lookup in the same cycle (lines 422–440):

```systemverilog
RS_IDX_WAIT: begin
    if (rvalid && rready) begin
        if (rresp != 2'b00) begin error_reg <= 1; state <= HALT; end
        else begin
            rs_ptr      <= rs_ptr + 4;
            rs_idx      <= rdata;
            rs_tab_addr <= tab_base + {rdata[29:0], 2'b00};
            if (cache_hit) begin   // table read skipped
                rs_acc <= rs_acc + cache_data;
                rs_cnt <= rs_cnt - 1;
                state  <= (rs_cnt == 1) ? RS_DONE : RS_IDX_ADDR;
            end
            else
                state <= RS_TAB_ADDR;
        end
    end
end
```

`RS_TAB_WAIT` (lines 448–460) accumulates `rdata`, fills the cache and
loops. `RS_DONE` writes `rd`. The cache itself
(`redsum_cache.sv`, lines 46–53):

```systemverilog
assign hit      = valid[l_set] && (tags[l_set] == l_tag);
assign hit_data = vals[l_set];
always @(posedge clk) begin
    if (rst || inval) valid <= '0;          // reset and cfgtab
    else if (fill_en) valid[f_set] <= 1'b1;
end
```

With `REDSUM_EN=0` the CPU decodes exactly like the original, and custom-0
is illegal. The state register grew from 3 to 4 bits, and the original
state encodings are unchanged.

## 3. Testing

### 3.1 Testing approach
* **Simulator and memory.** Verilator, with a behavioral AXI4-Lite slave
  (`sim/axi_lite_mem_model.sv`). It has registered ready signals, holds
  RVALID/BVALID until accepted, takes configurable latency, adds seeded
  random backpressure, and can inject SLVERR.
* **Independent reference.** Expected sums come from Python
  (`sw/datagen.py`), independent of the RTL and the assembly.
* **Self-checking testbench** (`sim/tb_top.sv`). It checks x10 and
  MEM[0x8000] against the reference. It also enforces the AXI
  valid/payload stability rules and requires every accepted AR to have
  exactly one accepted R.
* **Directed tests.** 31 tests × configurations × 5 memory timings (nominal,
  slow, three random-backpressure seeds) = **660 runs, all passing**
  (`results/tests_summary.txt`). They cover:
  * a 233-check regression of the supported ISA subset and illegal
    instructions;
  * N=0/1/2, repeated indices, cache-set conflicts, 32-bit overflow and
    20-bit address wrap;
  * `rd=x0`, `rd==rs1`, `rd==rs2`, `rs1==rs2`;
  * `cfgtab` invalidation (new base; same base after a store);
  * misalignment, SLVERR on index and table reads, and reserved encodings;
  * one reset scenario: CPU and memory reset during a 256-element `redsum`.
    The test asserts that the reset landed in a `redsum` state.
* **Test-the-tests.** Seven injected RTL bugs (mutants) were all caught.
  Two weak tests found this way were strengthened (EXPERIMENT_LOG F4, F8).
* **AMD-IP functional simulation** (`vivado/tb_ip_top.sv`, Vivado 2025.1
  xsim). This is the same CPU RTL attached to the real `axi_bram_ctrl_0`
  IP in place of our behavioral model.
  * The testbench preloads memory and reads the stored result back through
    the IP's AXI port.
  * It checks the sum in x10 and in memory.
  * An independent per-phase watchdog fails a stalled preload, execution
    or readback.
  * The Tcl runner fails a case on any simulation error.
  * Scope: 3 smoke cases plus 21 benchmark cases (five patterns at N=256;
    hub and uniform at N=1024), seed 101, on orig+A, B and C16. **All 24
    pass** (`results/vivado/ip_*.csv`, `.log`).
* **Measurement audit** (`results/measurement_audit.txt`):
  * every counter was re-derived from raw VCD waveforms;
  * all 1,980 benchmark rows satisfy the invariants;
  * an exact cycle model matches every row;
  * the summary tables were recomputed from raw data.

### 3.2 Benchmark programs for evaluation
* **Five synthetic neighbour patterns** (frozen definitions,
  `sw/datagen.py`): hub-heavy (90% of accesses to 16 hubs), power-law
  (Zipf s=1), uniform, nonrepeating, and contiguous (a locality control).
* **Sizes.** N = 64, 256 and 1024, with a 4,096-entry table of random
  uint32 values, so the sums overflow.
* **Seeds.** Seeds 1–3 were used for the only design choice (A's unroll
  factor). Held-out seeds 101–103 give every reported number.
* **A** = `A_unroll16`: unrolled ×16, with a remainder loop and N as a
  runtime register. That is 5 instructions per element (lw, slli, add, lw,
  add). It reaches 19.42 cycles/element against a 19-cycle floor for that
  instruction sequence at this memory timing.
* **B/C** = `li` setup → `cfgtab` → `redsum` → `sw` result → `ebreak`.

### 3.3 Quantitative metrics
* **Primary:** complete-operation cycles, from the first cycle after reset
  release through setup, kernel and the result store (including its AXI
  write response) to EBREAK. External result readout is not included.
* **Diagnostic counts:**
  * dynamic instructions;
  * **accepted** AR handshakes, split into instruction fetch, index read
    and table read;
  * cache hits and misses, cross-checked against an independent Python
    cache model on every run.

### 3.4 Measuring performance on the baseline processor
* A runs on Rohit's original RTL, pinned verbatim in
  `baseline/rohit_13661534/`. The SHA-256 sums and git blob ids match
  commit 13661534.
* A also gives identical cycles, instructions and handshakes on the modified
  CPU with the extension disabled, B, and C16 (all 180 groups). The ISA
  regression likewise takes 3,247 cycles on all six configurations. The
  extension therefore does not perturb ordinary code.

### 3.5 Measuring performance on the improved processor
* B and C16/C32/C64 run the same inputs under the same memory timing.
* A second, slower memory timing (`slow`) checks sensitivity.

### 3.6 Testbench excerpt
Counting **accepted** handshakes by type (`sim/tb_top.sv`, lines 155–168):

```systemverilog
// accepted handshakes only
if (arvalid && arready) begin
    if (state == S_READY)                     ar_fetch <= ar_fetch + 1;
    else if (in_rng(araddr, idx_lo, idx_hi))  ar_idx   <= ar_idx + 1;
    else if (in_rng(araddr, tab_lo, tab_hi))  ar_tab   <= ar_tab + 1;
    else                                      ar_other <= ar_other + 1;
end
```

AXI stability check (lines 182–186): once VALID is high it must stay high,
with a stable payload, until READY.

```systemverilog
if (p_arv && !p_arr && (!arvalid || araddr != p_ara)) begin
    proto_err <= proto_err + 1; fail("ARVALID dropped/ARADDR changed before ARREADY");
end
```

(Excerpt condensed; the file keeps the kernel-window counters alongside.)

Real-IP testbench watchdog (`vivado/tb_ip_top.sv`). It counts every
clock edge independently of the measurement counters, with one budget per
phase:

```systemverilog
always @(posedge clk) begin
    edges <= edges + 1;
    if (!reported && edges - phase_start > wd_lim[phase]) begin
        $display("ERROR: WATCHDOG expired in phase %s ...", phase_name(phase), ...);
        report(0, 32'h0, phase_name(phase));   // RESULT pass=0 watchdog=<phase>
        $finish;
    end
end
```

## 4. Results

### 4.1 Outcomes (level 1: Verilator + behavioral memory; mean of held-out seeds 101–103; `pg078ish` timing)

A and B cycle counts do not depend on the seed. C counts and hit rates are
three-seed means.


| pattern | N | A cycles | B cycles | C16 cycles | C64 cycles | A/B | B/C16 | B/C64 | C16 hit rate |
|---|---|---|---|---|---|---|---|---|---|
| hub | 64 | 1,287 | 289 | 226 | 216 | 4.45 | 1.28 | 1.34 | 49.0% |
| hub | 1024 | 19,887 | 4,129 | 2,959 | 2,468 | 4.82 | 1.40 | 1.67 | 57.1% |
| power-law | 1024 | 19,887 | 4,129 | 3,795 | 3,481 | 4.82 | 1.09 | 1.19 | 16.3% |
| uniform | 1024 | 19,887 | 4,129 | 4,125 | 4,104 | 4.82 | 1.00 | 1.01 | 0.2% |
| nonrepeating | 1024 | 19,887 | 4,129 | 4,129 | 4,129 | 4.82 | 1.00 | 1.00 | 0% |
| contiguous | 1024 | 19,887 | 4,129 | 4,129 | 4,129 | 4.82 | 1.00 | 1.00 | 0% |

Full tables (N=64/256/1024 and the `slow` timing) are in
`results/summary.md`. Under `slow` timing, A/B falls to 4.06× at N=1024,
while B/C16 for hub stays at 1.40×.

**Where the cycles go** (N=1024, accepted AR handshakes):
* A: 5,262 instruction fetches + 1,024 index reads + 1,024 table reads.
* B: 9 + 1,024 + 1,024.
* C16 on hub: 9 + 1,024 + 439.

So nearly all of the A→B reduction comes from removing instruction fetch
and execute. The cache then removes table reads only where indices repeat.

**Exact cycle model** (matches all 990 `pg078ish` rows):
cycles = 5 + 3·instructions + 2·data_reads + 1·(redsum completions).
* A miss costs exactly what B costs, because the lookup is combinational in
  the cycle the index arrives.
* A hit saves exactly one table read (2 cycles).

Figures:
* `results/figures/cycles_per_element_n1024.png`
* `results/figures/axi_reads_n1024.png`
* `results/figures/cache_size_speedup_n1024.png`

**Observations.**
1. The 16-entry hub hit rate is only 57%. Sixteen randomly placed hubs
   collide in 16 direct-mapped sets; 64 entries reach 81%.
2. Contiguous IDs gain nothing: each index appears once, and the cache has
   one word per entry, so there is no spatial locality to use.
3. The proposal's prediction holds: larger caches help skewed traffic, not
   unique indices.

### 4.2 AMD-IP functional simulation (level 2; seed 101 only; orig/B/C16)

Each real-IP count is compared with the Verilator/behavioral run of the
**same** case (seed 101), not with the three-seed means of §4.1. Ratios in
the last two columns are computed within the real-IP runs only.

| pattern | N | orig+A: IP / behav | B: IP / behav | C16: IP / behav | C16 hits | A/B (IP) | B/C16 (IP) |
|---|---|---|---|---|---|---|---|
| hub | 16 | 356 / 357 | 96 / 97 | 92 / 93 | 2/16 | 3.71 | 1.04 |
| contiguous | 256 | 5,006 / 5,007 | 1,056 / 1,057 | 1,056 / 1,057 | 0/256 | 4.74 | 1.00 |
| hub | 256 | 5,006 / 5,007 | 1,056 / 1,057 | 762 / 763 | 147/256 | 4.74 | 1.39 |
| nonrepeat | 256 | 5,006 / 5,007 | 1,056 / 1,057 | 1,056 / 1,057 | 0/256 | 4.74 | 1.00 |
| powerlaw | 256 | 5,006 / 5,007 | 1,056 / 1,057 | 968 / 969 | 44/256 | 4.74 | 1.09 |
| uniform | 256 | 5,006 / 5,007 | 1,056 / 1,057 | 1,056 / 1,057 | 0/256 | 4.74 | 1.00 |
| hub | 1024 | 19,886 / 19,887 | 4,128 / 4,129 | 2,892 / 2,893 | 618/1024 | 4.82 | 1.43 |
| uniform | 1024 | 19,886 / 19,887 | 4,128 / 4,129 | 4,122 / 4,123 | 3/1024 | 4.82 | 1.00 |

* **Correctness.** All 24 cases produce the expected sum.
* **Counts.** Instruction, fetch, index-read, table-read and cache-hit
  counts are identical to the behavioral run of the same case.
* **Cycles.** Every real-IP cycle count is exactly **one below** the
  behavioral count. The difference is in the measurement window, not in
  the CPU:
  * The behavioral testbench releases CPU and memory-model reset together.
    Its first counted cycle therefore has no handshake, because the model's
    registered ARREADY is still leaving reset.
  * The real-IP testbench preloads memory over AXI with the IP already out
    of reset, so that start-up cycle does not exist.
* **What this adds.** The AMD `axi_bram_ctrl_0` (AXI4-Lite, read latency
  1) shows exactly the per-access timing that our `pg078ish` behavioral
  preset assumed, so the level-1 cycle model carries over unchanged for
  these cases.
* **Limits.** This is a single seed, so the C16 hit counts are those of
  seed 101 (hub N=1024: 618/1024 = 60.4%), not the 57.1% three-seed mean.
  [PENDING: C32/C64 real-IP runs (same 8 cases, seed 101) are prepared but
  not yet run. When they are, take the rows and Figure
  `results/figures/ip_cycles_seed101.png` from `results/vivado_summary.md`.]

### 4.3 Waveforms
Renderings of Verilator VCD output (`results/waveforms/*.png`; the raw
`.vcd` files are alongside). They are **not** Vivado xsim screenshots: no
xsim waveform screenshots were captured.

* **`A_scalar_n4.png`** (program `A_simple`, original CPU). Each
  instruction takes READY (AR handshake), FETCH (R) and EXEC. Each `lw` adds
  LD_A/LD_W. Data reads to 0x2000+ (index) and 0x4000+ (table) are sparse
  among instruction fetches.
* **`B_redsum_n8.png`**. After `cfgtab` and the `redsum` fetch (pc 0x14),
  the FSM cycles IDX_A → IDX_W → TAB_A → TAB_W: 4 cycles per element, with
  `rs_cnt` counting 8→0 and `rs_acc` accumulating. It then enters DONE and
  pc advances to 0x18. `rdata` shows `deadbeef` whenever RVALID is low: the
  model poisons data outside valid beats, and the result is still correct.
* **`C16_redsum_n8.png`** (indices 5, 900, 5, 5, 17, 900, 5, 4000).
  * `cache_hit` rises in IDX_W for the repeated indices 5, 5, 900 and 5,
    and the FSM goes straight back to IDX_A (TAB_A/TAB_W skipped).
  * 4 hits × 2 cycles = 8 cycles fewer than B (57 vs 65 total).
  * After DONE, the store (ST_RQ, ST_RS) completes before the EBREAK fetch,
    whose `rdata` is `00100073`.

### 4.4 CPU-only implementation: area and timing (level 3)

Vivado 2025.1 synthesized, placed and routed `control_unit` out of context
(xck26-sfvc784-2LV-c) for all five configurations. All of them **met the
10 ns (100 MHz) constraint** with no failing setup or hold endpoints.
check_timing on the routed designs reports 0 in every category: no
unclocked registers, no unconstrained endpoints, no ports without I/O
delay, and no combinational loops. Source:
`results/vivado/ooc/*_route.rpt`, summarised in `results/vivado_summary.md`.

| config | CLB LUTs | registers | LUTRAM | ΔLUTs / Δregs vs orig | ΔLUTs / Δregs vs B | routed setup WNS | routed hold WHS |
|---|---|---|---|---|---|---|---|
| orig | 1,311 | 1,057 | 0 | — | — | 3.695 ns | 0.107 ns |
| B | 1,493 | 1,179 | 0 | +182 (+13.9%) / +122 (+11.5%) | — | 2.926 ns | 0.106 ns |
| C16 | 1,592 | 1,209 | 28 | +281 (+21.4%) / +152 (+14.4%) | +99 / +30 | 3.540 ns | 0.041 ns |
| C32 | 1,616 | 1,225 | 28 | +305 (+23.3%) / +168 (+15.9%) | +123 / +46 | 3.717 ns | 0.038 ns |
| C64 | 1,683 | 1,257 | 56 | +372 (+28.4%) / +200 (+18.9%) | +190 / +78 | 3.668 ns | 0.043 ns |

No BRAM and no DSPs are used. Figures:
`results/figures/ooc_area_by_part.png` (area split by module) and
`results/figures/area_vs_cycles.png` (area vs level-1 cycles).

**Area tradeoffs.** Cycle figures in this paragraph are level-1
three-seed means at N=1024.
* **The register file dominates.** It accounts for ≈1,260–1,430 LUTs and
  992 FFs in every configuration (31 × 32-bit registers in flip-flops), so
  percentages are relative to a CPU that is mostly register file.
* **B over orig.** `cfgtab`/`redsum` cost +182 LUTs and +122 FFs. Which
  registers make up the +122 is inferred from the RTL, not itemised by
  Vivado: TABBASE and the sequencer's pointer, count, accumulator and
  table address, after constant and unused bits are trimmed. In exchange,
  cycles fall 4.82× on every pattern.
* **C16 over B.** The cache costs +99 LUTs, including 28 LUTRAM, and +30
  FFs (16 of them valid bits). It saves 1.40× on hub, 1.09× on power-law
  and ≈1.00× on uniform, nonrepeating and contiguous traffic.
* **C32 over C16.** Only +24 LUTs and +16 FFs: the LUTRAM stays at 28,
  because a 32-deep LUTRAM primitive holds 16 or 32 entries alike. Hub
  cycles still fall from 2,959 to 2,579.
* **C64.** LUTRAM doubles to 56 and LUTs rise by +91 over C16, for hub
  2,468 cycles. Over C32 that is only 111 cycles fewer (2,579 → 2,468) for
  +67 LUTs.
* **Per-module numbers are approximate.** They come from
  `report_utilization -hierarchical`, and cross-hierarchy optimisation
  shifts some logic between modules.

**Timing paths.**
* **Where the worst setup path sits.** The worst routed path is a general
  CPU path in every configuration: instruction register to register file
  for orig, C32 and C64, and instruction register to an AXI output port
  (`araddr` for B, `wdata` for C16).
* **The new cache-lookup path is not the worst path.** It starts at the
  AXI `rdata` input and goes through the LUTRAM read and the tag compare
  to `state`/`rs_cnt`. Its worst slack is 4.694–5.106 ns in C16–C64
  (C16: 4.796 ns, 7 logic levels through a RAMD32).
* **These path slacks depend on the I/O assumption.** Both observations
  rest on the assumed 2 ns input/output delays; the real delays are
  unknown until a full-system build.
* **Hold slack.** It is small but positive in the cache configurations
  (0.038–0.043 ns, against 0.106–0.107 ns without the cache).

**Qualifications. Keep these whenever the numbers are quoted.**
* CPU core only: no AXI BRAM IP, no BRAM, no board I/O.
* The 2 ns I/O delay is an assumption. The same value is used for min and
  max, which raises 380 XDCH-2 methodology warnings per configuration.
* HD.CLK_SRC is not set on the OOC clock port (warnings Timing 38-242 and
  Route 35-197), so clock delay and skew are not estimated from a real
  clock buffer.
* Ports have no HD.PARTPIN_LOCS (Route 35-198), so port timing is
  approximate.
* The positive slack is **not** turned into an Fmax claim. The
  `est_fmax_mhz` column in the raw CSV is a slack-based extrapolation, not
  a measured or implemented frequency.
* The synthesis log has 0 critical warnings and 0 errors.

**Throughput projection, not a measurement.** If a full system ran at the
100 MHz that the CPU-only implementation met, the B kernel at N=1024
(4,129 cycles) would take 41.3 µs, or 24.8 M elements/s. A at 19,887
cycles would take 198.9 µs, or 5.1 M elements/s. Neither the full system
nor a board run has been demonstrated.

**Full-system implementation: no result.** No CPU + AXI BRAM IP
implementation result exists (`vivado/synth_system.tcl`). As configured,
the IP's 1 MiB of internal block RAM (about 228 RAMB36) exceeds the
xck26's 144 RAMB36 (vendor data). That is an **anticipated** problem, not
an observed one.

## 5. Reflections

**Challenges.**
* No Vivado on the development laptop. The Vivado flows were therefore
  prepared and checked against a stand-in for the IP first, then run on a
  BU lab machine.
* The CPU's instruction subset, especially missing JAL.
* The original regression input (`binary_search.hex`) is missing.
* Making the testbench measure *accepted* handshakes and exact boundaries,
  then proving that with an independent waveform audit.
* A weak reset test, caught only when its expected value turned out to
  be 0.

**Potential design choices** (proposal topic).
* Blocking vs decoupled execution.
* Overlapping the index read for element i+1 with the table read for
  element i (needs outstanding reads: an AXI4 IP or a second port).
* Combinational vs registered cache lookup: 0 vs 1 cycle of miss penalty,
  against the new `rdata` → tag compare → accumulate path. In the CPU-only
  implementation, with the assumed 2 ns input delay, this path had 4.7–5.1
  ns of slack and was not the critical path. Real-IP output timing in a
  full system remains unverified.
* Direct-mapped vs 2-way or hashed set index (hub conflicts).
* Cache size: 16/32/64 entries. C32 costs only +24 LUTs over C16, because
  the LUTRAM count is unchanged, so it is the best area/benefit point for
  hub traffic in our data. All three sizes add nothing for unique
  indices.

**Related work** (full texts read; see `docs/LITERATURE.md`).
* Stream Semantic Registers [Schuiki et al., TC 2021] map a few registers
  to memory streams fed by a decoupled data mover on a single-issue core.
  The program still issues one compute instruction per element.
* ISSR [Scheffler et al., DATE 2021] and Sparse SSRs [Scheffler et al.,
  TPDS 2023] add hardware indirection (and intersection/union). Indices
  stream through a separate port into a FIFO, feeding an FP core with a
  banked scratchpad.
* IMP [Yu et al., MICRO 2015] prefetches `A[B[i]]` patterns without
  changing instruction count.
* Our design is a much simpler **blocking** sequencer. It folds the whole
  gather-and-reduce into one instruction on one AXI4-Lite port, plus a tiny
  value cache. We claim no novelty. Our cycle ratios are not comparable to
  those papers' speedups.

**Future work / advice.**
* Add JAL/JALR to the base CPU.
* Constrain the clock in the project.
* Keep the regression hex files in the repository.
* Build the full system with a memory size that fits the device. Set
  HD.CLK_SRC and realistic I/O delays, then run on the board.
* Try a registered lookup and a 2-way cache.
* Overlap index and table reads.
* Implement the four-feature vector variant.

## 6. Individual Contributions (appendix; required, one sub-section per student)

> Fill in from real work only. Nothing below claims a task that has not been
> done; keep this section accurate.

**Rinat Rizvanov.** *Draft, to be confirmed by Rinat.*
* Set the scope, requirements and acceptance criteria for the work on
  branch `rinat/indexed-reduction`, and directed it. The work covers the RTL
  extension and cache, testbench and memory model, tests, benchmark and
  audit scripts, Vivado scripts, and documentation. The commits on that
  branch are under Rinat's GitHub identity.
* Ran the Vivado 2025.1 flows on the BU lab machine `cs730-test4.bu.edu`:
  real-IP smoke and benchmark simulation, and CPU-only OOC implementation
  of five configurations. The raw logs record that host and the `rinatr`
  account.
* ⟨Rinat: add any further decisions or reviews you want listed.⟩

**Mohammad Habibeh.** ⟨To be written by Mohammad: code contribution and
quantitative results actually completed for the final project.⟩

**Rohit Mandapati.** Author of the baseline processor and of the
repository's initial commit (`13661534`, 2026-12-05), which is the CPU this
project extends. ⟨Rohit: add final-project code and measurement
contributions actually completed, e.g. Vivado runs.⟩

**Project management.** ⟨What worked and what did not.⟩

## Appendix: reproduction
From the source ZIP or a checkout: `python3 scripts/verify_baseline.py`,
`python3 scripts/run_tests.py`, `python3 scripts/run_bench.py`,
`python3 scripts/analyze.py`, `python3 scripts/audit_measurements.py`.
Vivado: `bash vivado/run_all_vivado.sh`, then `python3
scripts/analyze_vivado.py` to summarise and cross-check `results/vivado/`.
See README.md.

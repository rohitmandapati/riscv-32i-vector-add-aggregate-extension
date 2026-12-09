> **Archived 2026-12-08.** Pre-submission working document, kept for provenance. It predates the C32/C64 and three-seed real-IP runs and the merge with the four-feature extension, so its "pending"/"not yet run" statements are out of date. Current results: `README.md`, `EXPERIMENT_LOG.md`, `results/vivado_summary.md`.

# Repository audit (2026-12-07)

The audit was done by Rinat Rizvanov's assisted session on branch
`rinat/indexed-reduction`. Nothing has been pushed.

## 1. Source state at the start

* Remote: `github.com/rohitmandapati/riscv-32i-vector-add-aggregate-extension`.
  It is **public**, but the course handout requires one *private* repository
  with all teammates added. **Action for the team:** the owner (Rohit) must
  change the visibility. This session did not change it.
* History: one commit, `13661534` ("Init commit. 2 BRAM ports, might need to
  modify some code.", Rohit Mandapati), with 7 tracked files:
  `alu.sv`, `register_file.sv`, `control_unit.sv`, `bram_cpu_tb.sv`,
  `axi_bram_ctrl_0.xci`, `riscv-extension.xpr` and `.gitignore`.
* Vivado project: Vivado **2025.1**, part `xck26-sfvc784-2LV-c` (KV260 SOM
  board part), sim top `bram_cpu_tb`, synth top `control_unit`. The
  constraints fileset `constrs_1` is **empty** (no clock constraint, so no
  meaningful timing report as committed).
* As committed, `control_unit.sv` contains **no custom instructions and no
  cache**, which confirms the observation in the task brief.

## 2. Tools available on the development machine (macOS, arm64)

| tool | status |
|---|---|
| Vivado / xsim | **not available locally**. On 2026-12-07 a non-interactive SSH attempt from this Mac to the BU lab machine `cs730-test4.bu.edu` timed out at TCP connect (port 22), probably because the BU VPN or campus network is needed. No credentials were used or stored. The Vivado 2025.1 flows were later run on that machine from the ZIP of commit `1afa7b2`, and the results imported into `results/vivado/` (see §6 and README) |
| Verilator 5.054 | installed via Homebrew; used for every simulation here |
| Icarus Verilog 13.0 | installed, but **cannot compile** the original RTL: `control_unit.sv` uses signals (`mem_addr`, `reg_read_2`, `load_data`) before declaring them. Vivado and Verilator accept this; Icarus does not. |
| riscv64-elf-binutils 2.47 | installed; `as`/`ld`/`objcopy` with `-march=rv32i` |
| RISC-V GCC | not installed and not needed: programs are hand-written assembly, because compiled C would emit JAL/JALR, which this CPU lacks |
| Python 3.9 + matplotlib | available (benchmarks, analysis, figures) |
| OpenAlex API key | `OPENALEX_API_KEY` **not set**. The literature check used Crossref, arXiv and publisher pages instead. |

## 3. Supported instruction subset (from the `control_unit.sv` decode)

| class | supported | decoded as illegal (error + halt) |
|---|---|---|
| R | ADD SUB SLL XOR SRL SRA OR AND | SLT SLTU, any other funct7 |
| I-ALU | ADDI SLLI XORI SRLI SRAI ORI ANDI | SLTI SLTIU |
| U | LUI | **AUIPC** |
| loads | LB LH LW | **LBU LHU** |
| stores | SB SH SW | — |
| branches | BEQ BNE BLT BGE | **BLTU BGEU** |
| jumps | — | **JAL JALR** |
| system | EBREAK (`0x00100073`) halts cleanly | ECALL, FENCE, CSR* |

The CPU is therefore **not a full RV32I**. In particular there are no jumps,
so there are no function calls, and loops must use conditional branches.
`sw/rvasm.py` rejects every program containing an instruction outside this
subset. This caught a real problem: GNU `as` silently relaxed a long `bne`
into `beq` + `jal` (EXPERIMENT_LOG F3). All 233 checks in
`isa_regression` pass on every configuration.

The micro-architecture is a multi-cycle FSM (READY → FETCHING → EXECUTE,
plus LOAD and STORE states). It is not pipelined and issues one AXI
transaction at a time on a single AXI4-Lite master interface (20-bit
address, 32-bit data).

Pre-existing behaviours, observed but **not changed** (none affects the
benchmarks):

* A misaligned LW/LH reads the aligned word, with no trap.
* `error_reg` has both a declaration initialiser and a reset. This is lint
  style only.
* Resetting the CPU without the AXI slave could, by inspection, leave a
  stale RVALID that the CPU then accepts as an instruction. All testbenches
  here reset both together.

**No correctness fixes were needed or applied to the baseline.** Scalar
program A runs on Rohit's original files, pinned verbatim in
`baseline/rohit_13661534/`. SHA-256 sums and git blob ids are recorded and
match commit `13661534` (`scripts/verify_baseline.py`).

## 4. Specific observations from the task brief

1. **No custom instructions or cache in `control_unit.sv`.** Confirmed (see
   §1). They were added in commit `16b3208`, behind parameters.
2. **`bram_cpu_tb.sv` references `binary_search.hex`, which is absent.**
   Confirmed, and the file is not anywhere in history. The original TB
   loads only the first 1,024 bytes, as a byte-per-line image, and its
   counters are reset during loading. It was left unchanged. It still
   compiles against the modified CPU, because its `dut.state == 2'd3` (HALT)
   test still works with the 4-bit state register, but it **cannot be run**
   without the missing hex. **The original binary-search regression was not
   run, and no claim is made that it passes.** The Lab 3/4 supplied binaries
   named in the proposal are also not in the repository.
3. **`axi_bram_ctrl_0.xci`.** `C_S_AXI_PROTOCOL=AXI4LITE`,
   `C_SINGLE_PORT_BRAM=0`, `C_READ_LATENCY=1`, `MEM_DEPTH=262144`,
   `C_S_AXI_ADDR_WIDTH=20`, `DATA_WIDTH=32`, ECC off,
   `BMG_INSTANCE=INTERNAL`, family zynquplus. Confirmed.
4. **Single-port BRAM vs CPU AXI interfaces (reconciliation).** The
   proposal's reference [5] cites a *different* file, the team's Lab 5
   `instruction_bram.xci`, with `SINGLE_PORT_BRAM=1`. Rohit's repository
   uses `SINGLE_PORT_BRAM=0`, and the commit message says "2 BRAM ports".
   These are **internal BRAM-port** settings of the IP. According to PG078
   v4.1 (p.8, p.9 and "AXI4-Lite Controller Design"), with `=0` BRAM Port A
   is the write port and Port B the read port. With `=1`, AR and AW are
   arbitrated onto one BRAM port and only one operation is active at a time.
   **On the CPU side, both settings present one AXI4-Lite slave interface.**
   The CPU is one AXI master that never overlaps a read with a write, so the
   second BRAM port cannot add concurrency for this CPU. The proposal's
   design point therefore still holds unchanged: blocking, one AXI
   interface, no extra master or arbiter. The `.xci` was left as committed.
   Whether `=0` and `=1` differ in cycle timing can only be measured in
   Vivado. Only the committed `=0` IP was simulated. It gave exactly the
   per-access timing of the `pg078ish` preset (every count identical; cycles
   −1 from the testbench start-up window). `=1` was not simulated.
5. **Baseline preserved.** The modified `control_unit.sv` defaults to
   `REDSUM_EN=1, CACHE_ENTRIES=0`. With `REDSUM_EN=0` it decodes exactly
   like the original. Evidence: the ISA regression (3,247 cycles) and every
   scalar benchmark (180 combinations) produce **cycle-, instruction- and
   handshake-identical** results on `orig`, `ext0`, `B` and `C16/32/64`
   (EXPERIMENT_LOG E2).
6. **Memory model.** `sim/axi_lite_mem_model.sv` is a *behavioral* AXI4-Lite
   slave, labelled as such in every output. It has registered ready
   signals, holds RVALID/BVALID until accepted, takes configurable
   latencies, adds seeded random backpressure, and can inject SLVERR. The
   testbench checks AXI valid/payload stability and that every accepted AR
   is matched by exactly one accepted R. The `pg078ish` timing preset
   follows PG078 Fig. 3-3 (ARREADY high while idle, RVALID the cycle after
   the AR handshake). It was designed as an approximation. **Vivado 2025.1
   xsim with the real `axi_bram_ctrl_0` later matched it** on all 24
   real-IP cases (seed 101; orig/B/C16): identical instruction, fetch,
   table-read and cache-hit counts, and cycles exactly −1, because the
   real-IP testbench has no start-up cycle. C32/C64 have no real-IP
   counterpart yet (runs prepared in `vivado/run_ip_cache_sizes.sh`); the
   `slow` preset has none. The real-IP testbench's own logic is also
   checked without Vivado by `scripts/check_ip_tb_logic.py`, against a
   labelled behavioral stand-in (`sim/stubs/`).

## 5. Deviations from the proposal

| proposal | what was done | why |
|---|---|---|
| Measurements on the Vivado AXI BRAM IP | Main benchmark: Verilator + behavioral AXI4-Lite model (multi-seed). **Real IP (xsim):** 24 cases, seed 101, orig/B/C16; all pass, cycles = behavioral − 1 | Vivado only on the BU lab machine; xsim with the IP is slow, so a representative subset was run |
| Synthesized/implemented LUT/FF/BRAM and Fmax; elements/s at the achieved clock | **CPU-only OOC implementation** of orig/B/C16/C32/C64: LUTs, FFs, LUTRAM, routed setup/hold slack; 10 ns met (assumed 2 ns I/O delays; no HD.CLK_SRC). **No Fmax claimed. No full-system result.** Elements/s only as a projection at the 100 MHz constraint | No full-system build result; no board run |
| Lab 3/4 supplied binaries as regressions | Own 233-check ISA-subset regression + illegal-instruction tests | Binaries (and `binary_search.hex`) not in the repository |
| Compute-only control | Covered by cycle-identical ISA regression and scalar-A runs on every hardware configuration | Same question, stronger evidence |
| "illegal/misaligned or out-of-range addresses" | Misaligned list/table base → error. "Out of range" does not exist: the 20-bit space is fully populated, so addresses wrap mod 2^20 like ordinary loads | Follows the existing CPU convention, documented in docs/ISA_EXTENSION.md |
| Reset during execution | **One scenario tested:** CPU and memory reset together for 4 cycles at execution cycle 300 of a 256-element `redsum`, on B/C16/C32/C64 under 5 memory timings (20 runs). The test asserts that the reset landed in a `redsum` state (8–11). Not tested: reset during ordinary instructions, `cfgtab` or stores; CPU-only reset; repeated resets | AXI reset semantics |
| Cache 16, then optionally 32/64 | 16, 32 and 64 all built and measured | Required deliverables were secure first |
| Vector stretch goal | **Not started** | Explicitly out of scope for this phase |
| Proposal preliminary result (10,272 cycles, 256 elements) | Not reused | Different CPU, memory model and program; not comparable |

## 6. Remaining blockers

* **Full-system implementation and board execution are unverified.** No
  CPU + AXI BRAM IP implementation result exists, and nothing has run on
  an FPGA board.
* **Full-system memory size risk (anticipated, not observed):** the
  committed IP is 1 MiB (8 Mbit) of internal BRAM. Vendor data puts the
  xck26's block RAM at about 5.1 Mbit, so a full-system implementation may
  not fit as configured. `vivado/synth_system.tcl` records the outcome and
  does not resize the IP.
* **Repository visibility** (public → private) and the collaborator list
  (the GitHub collaborators API currently lists only `rohitmandapati` and
  `rinatrizvanov`; pending invitations were not checked; Mohammad must be
  added).
* **`binary_search.hex`**, if the team wants the original Lab 4 regression.

> **Archived 2026-12-08.** Pre-submission working document, kept for provenance. It predates the C32/C64 and three-seed real-IP runs and the merge with the four-feature extension, so its "pending"/"not yet run" statements are out of date. Current results: `README.md`, `EXPERIMENT_LOG.md`, `results/vivado_summary.md`.

# Submission checklist (status as of 2026-12-08)

**Status: NOT submission-ready.** Required handout items below are still
open.

Deadlines (America/New_York), no late submissions:
* Report PDF and source ZIP: **Tue Dec 8, 11:59 PM**.
* Slides PDF: **Wed Dec 9, 11:59 PM**.
* Presentation: Thu Dec 10, in lecture, 12 minutes, roughly equal time per
  member.

## A. Required by the handout

| # | requirement | status | evidence / what is missing |
|---|---|---|---|
| H1 | Report PDF with the six sections (Intro, Approach, Testing, Results, Reflections, Individual Contributions) | **open** | `docs/REPORT_DRAFT.md` now has the real-IP and CPU-only Vivado results (§4.2, §4.4). It still needs teammate sections, the repository URL, a final edit and PDF export |
| H2 | Report covers the proposal topics: idea, benchmarks, metrics, baseline and improved measurement, design choices | drafted | REPORT_DRAFT §2–§5 |
| H3 | Code excerpts and testbench excerpts walked through | drafted | REPORT_DRAFT §2.3, §3.6 |
| H4 | Results incl. **waveform screenshots** and discussion | partial | Verilator VCD renderings in `results/waveforms/` (real simulation output). No xsim waveform screenshots were captured; capture them on the lab machine if the team wants Vivado waveforms |
| H5 | "Individual Contributions" appendix, one sub-section per student, detailed | **open** | Only placeholders for Mohammad and Rohit; Rinat's draft needs confirmation |
| H6 | **Every member contributes to at least one part of the source code** | **open** | Repository history shows only Rohit's base commit and Rinat-identity commits. Mohammad has none |
| H7 | **Every member contributes at least one set of quantitative results** | **open** | Rinat: Vivado runs on the BU machine (logs record the `rinatr` account). Not yet true for Mohammad or Rohit |
| H8 | Report contains the GitHub link to the code | **open** | Needs the final private repository URL |
| H9 | **One private GitHub repository**, all members added as contributors, all making commits **and comments** | **open** | The repository is **public**. The collaborators API lists only rohitmandapati and rinatrizvanov. The branch is not pushed. Owner action plus a team decision is needed |
| H10 | Source-code ZIP uploaded to Gradescope (identical copies from every member) | built, not yet uploaded | `~/Desktop/cs391r1_final_src.zip` from the final local commit (§C); tested from an extracted ZIP |
| H11 | Slides PDF (Dec 9) following the report outline; 12 minutes; equal speaking time | **open** | Not started |
| H12 | Each member uploads identical copies of all deliverables | open | At submission time |

## B. Promised in the proposal (not all required by the handout)

| # | proposal item | status |
|---|---|---|
| P1 | Correct scalar `redsum` with directed tests (N=0/1, repeats, overflow, misalignment/out-of-range, reset during execution) | **done** (simulation). Reset: one tested scenario only. "Out of range" is defined as a 20-bit wrap (documented deviation) |
| P2 | Fair software baseline A, matched memory timing | **done** (behavioral model; confirmed on the real IP for seed 101: identical counts, −1 cycle window offset) |
| P3 | Five patterns × N=64/256/1024, 4,096-entry table | **done** |
| P4 | Accepted-AR counts by fetch/index/table, dynamic instructions, cache hits and misses | **done** |
| P5 | Cache, 16 entries (then 32/64) | **done** |
| P6 | Synthesized/implemented LUTs, FFs, BRAMs, timing / Fmax | **partly done**. CPU-only OOC implementation for orig/B/C16/C32/C64: LUTs, FFs, LUTRAM, 0 BRAM, routed setup/hold slack, 10 ns constraint met. Assumed 2 ns I/O delays; no HD.CLK_SRC. **No Fmax claimed. No full-system result** |
| P7 | Elements/s at the *achieved* clock | **not met as promised**. There is only a projection at the 100 MHz constraint that the CPU-only implementation met; the full system is unverified |
| P8 | Measurements on the real AXI BRAM IP | **done for functional simulation**: 24/24 xsim cases (seed 101; orig/B/C16). C32/C64 (16 cases) prepared, **not yet run**; optional N=1024 three-seed set (65 cases) prepared. Not on a board |
| P9 | Supplied Lab 3/4 binaries as regressions | **not possible**: binaries and `binary_search.hex` are not in the repository. Replaced by an own ISA regression (documented deviation) |
| P10 | Compute-only control for unintended effects | done, as cycle-identical ISA regression and A runs on all configurations |
| P11 | Vector stretch goal | not started, out of scope by decision |

## C. Building the source ZIP

From a clean checkout of the final commit:

```sh
git archive --format=zip --prefix=cs391r1_redsum/ -o cs391r1_final_src.zip HEAD
```

`SOURCE_VERSION` inside the archive records the exact commit (via
`export-subst`). Verified procedure (see EXPERIMENT_LOG "ZIP
reproduction"): unzip into an empty directory and use a fresh
`SIM_BUILD_DIR`, then run `verify_baseline.py`, `run_tests.py`,
`run_bench.py`, `analyze.py` and `audit_measurements.py`.

## D. Vivado evidence (imported 2026-12-08)

Run on a BU lab machine (Vivado 2025.1) from the ZIP of commit `1afa7b2`.
The raw CSVs, logs and reports are in `results/vivado/` (`.rpt`/`.log`
force-added despite `.gitignore`). They are summarised and cross-checked by
`scripts/analyze_vivado.py` into `results/vivado_summary.md`.

| stage | status |
|---|---|
| Real-IP smoke (orig A, B, C16) | 3/3 pass |
| Real-IP bench (21 cases, seed 101) | 21/21 pass; all cycles = behavioral − 1 |
| Real-IP C32/C64 (16 cases, seed 101; `vivado/run_ip_cache_sizes.sh`) | **prepared, not yet run**; stub pre-check consistent |
| Real-IP N=1024, 5 patterns, seeds 101–103 (65 more cases; optional) | **prepared, not yet run** |
| CPU-only OOC implementation (orig, B, C16, C32, C64) | all routed; 10 ns met; check_timing clean |
| Full system (CPU + AXI BRAM IP) | **no result**. A BRAM-capacity problem is anticipated, not observed |
| FPGA board execution | **not done** |

## E. Information still needed from teammates

* **Mohammad Habibeh:**
  * an Individual Contributions sub-section;
  * code contributed (H6) and at least one quantitative result
    (H7). No commits from Mohammad are in the repository yet;
  * GitHub access. Mohammad is not listed as a collaborator, so needs to be
    added (H9).
* **Rohit Mandapati:**
  * final-project contributions beyond the baseline CPU (code and at
    least one quantitative result);
  * as repository owner: make the repository private, add Mohammad, and
    agree on how `rinat/indexed-reduction` is merged (H8/H9).
* **All:**
  * confirm the Individual Contributions text;
  * GitHub comments from every member (H9);
  * slides and a speaking split for the 12-minute talk (H11);
  * each member uploads identical copies (H12).
* **Before any push to a public repository:** the raw Vivado logs and
  reports contain the BU lab home path (`/home/r/rinatr`) and the hostname.
  They hold no credentials, but decide whether that is acceptable.

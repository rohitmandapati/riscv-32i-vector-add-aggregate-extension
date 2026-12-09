# Focused literature (verified 2026-12-07)

Each item's metadata was checked through Crossref, arXiv or the publisher's
page. OpenAlex was **not** used, because no API key was configured. The
"Read" column says how deeply each source was examined. Do not cite a
finding from a source marked "metadata only" as if it came from the full
text.

| # | Source | DOI / URL | Legal full text | Read | Design question it informs |
|---|---|---|---|---|---|
| 1 | *The RISC-V Instruction Set Manual, Vol. I: Unprivileged Architecture*, release 20240411 | github.com/riscv/riscv-isa-manual/releases/tag/20240411 | [unpriv-isa-asciidoc.pdf](https://github.com/riscv/riscv-isa-manual/releases/download/20240411/unpriv-isa-asciidoc.pdf) | full text searched: Table 70 "RISC-V base opcode map" (custom-0 = 0001011); §2.2 R-type format; Ch. 35 "Extending RISC-V" | Encoding: custom-0 is reserved for custom extensions |
| 2 | AMD/Xilinx PG078 *AXI Block RAM (BRAM) Controller* v4.1 (May 22, 2019) | docs.amd.com/r/en-US/pg078-axi-bram-ctrl | [pg078-axi-bram-ctrl.pdf](https://www.xilinx.com/content/dam/xilinx/support/documents/ip_documentation/axi_bram_ctrl/v4_1/pg078-axi-bram-ctrl.pdf) | full text; pp. 8–9 and "AXI4-Lite Controller Design" quoted in docs/archive/AUDIT.md §4 | Memory interface: AXI4-Lite is single-beat with no bursts; SINGLE_PORT_BRAM semantics; Fig. 3-3 read timing (basis of the `pg078ish` preset). Newer PG078 versions may exist (the portal is JavaScript-rendered) |
| 3 | P. Scheffler et al., "Indirection Stream Semantic Register Architecture for Efficient Sparse-Dense Linear Algebra," DATE 2021 | 10.23919/DATE51398.2021.9474230 | [arXiv:2011.08070](https://arxiv.org/pdf/2011.08070) | full text (arXiv v2) | Closest prior work: hardware indirection `x[idx[j]]` streamed into an FP64 RISC-V core |
| 4 | F. Schuiki et al., "Stream Semantic Registers: A Lightweight RISC-V ISA Extension Achieving Full Compute Utilization in Single-Issue Cores," IEEE TC 70(2), 2021 | 10.1109/TC.2020.2987314 | [arXiv:1911.08356](https://arxiv.org/pdf/1911.08356) | full text (arXiv v3) | Contrast: decoupled streams from single-cycle scratchpad, still one compute instruction per element |
| 5 | P. Scheffler et al., "Sparse Stream Semantic Registers: A Lightweight ISA Extension Accelerating General Sparse Linear Algebra," IEEE TPDS 34(12), 2023 | 10.1109/TPDS.2023.3322029 | [arXiv:2305.05559](https://arxiv.org/pdf/2305.05559) | full text (arXiv v2) | Contrast: decoupled indirection/intersection/union streams on an FP core, no value cache |
| 6 | X. Yu, C. J. Hughes, N. Satish, S. Devadas, "IMP: Indirect Memory Prefetcher," MICRO-48, 2015 | 10.1145/2830772.2830807 | [author copy](https://pages.cs.wisc.edu/~yxy/pubs/imp.pdf) | full text (author copy) | Contrast: hardware prefetching of `A[B[i]]` with no instruction-count change |
| 7 | M. Yan et al., "Characterizing and Understanding GCNs on GPU," IEEE CAL 19(1), 2020 | 10.1109/LCA.2020.2970395 | [arXiv:2001.10160](https://arxiv.org/pdf/2001.10160) | abstract + keyword search | The aggregation phase has low cache hit rates; reuse-aware (degree-aware) caching motivates C |
| 8 | M. Yan et al., "HyGCN: A GCN Accelerator with Hybrid Architecture," HPCA 2020 | 10.1109/HPCA47549.2020.00012 | [arXiv:2001.02514](https://arxiv.org/pdf/2001.02514) | abstract + introduction | GNN aggregation is irregular and dynamic, the workload motivation |

## PDFs to download through the BU library (publisher versions)

Every item above has a legal free version (arXiv or author copy), so no
download is strictly required. If you want to cite publisher page numbers,
get these:

* IEEE TC, 10.1109/TC.2020.2987314 (SSR)
* IEEE TPDS, 10.1109/TPDS.2023.3322029 (SSSR)
* IEEE Xplore / DATE, 10.23919/DATE51398.2021.9474230 (ISSR)
* ACM DL, 10.1145/2830772.2830807 (IMP)

## Full-text findings used for comparisons (items 3–6)

The full texts were read page by page. Every passage
used below was re-checked against the text extracted from the PDF. Pages
are PDF page numbers of the free versions linked above. Items 7–8 were only
read at abstract/introduction level, so cite them for motivation only.

* **SSR (4).** Reading or writing a few designated registers streams data
  to or from memory. Integer registers (t0, t1) as well as FP registers are
  supported (p.2). A data mover fetches ahead, decoupled from the core
  (p.4). The program "must still issue the exact number of compute
  instructions" (p.6). Evaluation assumes an ideal memory with one-cycle
  latency, and a banked single-cycle TCDM in the cluster (pp.7, 10).
  Reported: 2×–5× architectural speedup at 11% core area (p.1) and
  3.5× fewer fetched instructions (p.15). Indirection is mentioned only as
  a possibility (p.5).
* **ISSR (3).** Built on Snitch's FP64 subsystem, configured through
  memory-mapped registers. Indices (16- or 32-bit) are fetched through an
  extra read-only port into a decoupling FIFO, and the index and data ports
  share a round-robin multiplexer (pp.2–3). The integer core keeps running
  while the FPU consumes streams (p.4). Reported: up to 7.2× single-core
  speedup and up to 80% FPU utilization (p.1). Memory is a banked
  scratchpad (TCDM) with no data cache.
* **SSSR (5).** Generalizes the design to indirection, intersection and
  union streams on Snitch FP registers, configured with custom
  instructions, as a decoupled access/execute design (pp.2, 5–6, 11).
  Reported: up to 7.0×, 7.7× and 9.8× single-core speedups on three
  sparse kernels, and 1.8% cluster area (p.1). Repeated indices appear
  only as a test case, not as a cache (p.7).
* **IMP (6).** An L1-attached hardware prefetcher that learns `A[B[i]]`
  patterns and leaves instruction count unchanged (pp.3, 9). Reported: 56%
  average speedup (up to 2.3×) on a 64-core in-order system (p.1).

**Defensible contrast (our interpretation).** These works decouple
streaming from computation on pipelined cores with scratchpads or caches.
Our `redsum` is a simple blocking sequencer that folds the whole
gather-and-reduce loop into one instruction on a non-pipelined core with
one AXI4-Lite port, plus a tiny table-value cache. We claim no novelty, and
our cycle-count ratios are not comparable with their reported speedups
(different cores, memory systems, workloads and baselines). Avoid quoting
ISSR/SSSR utilization figures tied to a specific index width: the papers
pair widths and percentages inconsistently between sections.

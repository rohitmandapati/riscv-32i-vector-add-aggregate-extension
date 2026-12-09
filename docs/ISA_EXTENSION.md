# Indexed-reduction ISA extension: `cfgtab` / `redsum`

This is the specification of the extension as built in
`riscv-extension.srcs/sources_1/new/control_unit.sv` (parameter `REDSUM_EN=1`).
It is a custom extension for a course project and makes no claim of novelty.

## Encoding

Both instructions use the RISC-V **custom-0** major opcode `0001011` (`0x0B`).
The RISC-V Unprivileged ISA (release 20240411, Table 70 "RISC-V base opcode
map") reserves custom-0/custom-1 for custom extensions. Both use the R-type
layout.

| insn | funct7 | rs2 | rs1 | funct3 | rd | opcode |
|---|---|---|---|---|---|---|
| `cfgtab rs1` | `0000000` | `00000` | rs1 | `000` | `00000` | `0001011` |
| `redsum rd, rs1, rs2` | `0000000` | rs2 | rs1 | `001` | rd | `0001011` |

GNU `as` syntax: `.insn r 0x0B, 0, 0, x0, rs1, x0` and
`.insn r 0x0B, 1, 0, rd, rs1, rs2` (see `sw/programs.py`).

Any other custom-0 encoding is an **illegal instruction**: `funct7 != 0`,
`funct3` not 000/001, or `cfgtab` with a nonzero `rd`/`rs2`. With
`REDSUM_EN=0`, every custom-0 word is illegal, exactly as in the original
CPU. An illegal instruction follows the CPU's existing convention: `error`
goes to 1 and the CPU halts.

## Architectural state

* `TABBASE` (32 bits): the table base byte address. It is reset to 0 and
  written only by `cfgtab`.
* The optional table-value cache is not architecturally visible, except
  through the immutability rule below.

## Semantics

```
cfgtab rs1:
    TABBASE <- x[rs1]
    invalidate all table-value cache entries
    pc <- pc + 4

redsum rd, rs1, rs2:
    ptr <- x[rs1]; n <- x[rs2] (unsigned)        # latched at issue
    if ptr[1:0] != 0 or TABBASE[1:0] != 0: error, halt (rd not written)
    acc <- 0
    for i in 0 .. n-1:
        idx <- MEM32[(ptr + 4*i)       mod 2^20]
        acc <- acc + MEM32[(TABBASE + 4*idx) mod 2^32 mod 2^20]   (mod 2^32)
    rd <- acc                                     # x0: discarded
    pc <- pc + 4
```

* **Blocking.** No other instruction is fetched until `redsum` completes.
  All reads go through the CPU's single existing AXI4-Lite read channel, so
  there is no second master and no arbiter.
* **N = 0** writes 0 to `rd` without any memory access.
* **Operand overlap.** `rs1`, `rs2` and `TABBASE` are latched at issue, and
  `rd` is written only at completion, so `rd == rs1`, `rd == rs2` and
  `rs1 == rs2` are all legal (tested).
* **`rd = x0`.** The reads are performed and the result is discarded.
* **Addresses.** As with ordinary loads and stores on this CPU, only address
  bits [19:2] reach the bus. The memory is the 1 MiB AXI BRAM
  (262,144 words, `C_S_AXI_ADDR_WIDTH=20`), so every 20-bit address exists
  and there is no "out of range" response: addresses wrap modulo 2^20. Index
  bits above 17 therefore do not change the address (tested by
  `index_range_wrap20`). Software that needs range checking must do it
  before issuing the instruction.
* **Alignment.** A misaligned index-list base (`x[rs1]`) or `TABBASE` raises
  `error` and halts **before** any memory access, and `rd` is not written.
  This is stricter than the base CPU, whose `LW` silently reads the aligned
  word.
* **Bus errors.** An `RRESP != OKAY` on an index read or a table read raises
  `error` and halts, and `rd` is not written. This mirrors the base CPU's
  load behaviour. Note that the AXI BRAM controller with ECC off never
  returns SLVERR; the tests inject it with the behavioral model.
* **Reset.** By design (RTL reset branch), reset clears `TABBASE`, all
  `redsum` sequencer registers and all cache valid bits, and abandons an
  in-flight `redsum`. The AXI slave must be reset together with the CPU so
  that no stale RVALID survives the reset. **Tested scenario (only this
  one):** `reset_mid_redsum` asserts CPU and memory reset together for 4
  cycles while a 256-element `redsum` is executing; the testbench records
  and the test requires a `redsum` sequencer state at that moment. After
  restart the program skips `cfgtab`, so a correct result shows that
  TABBASE was 0 and that no cache entry survived. This runs on B, C16, C32
  and C64 under 5 memory timings. Reset during other instructions,
  CPU-only reset and repeated resets are not tested.
* **Immutable-table rule (cache configurations).** Software must not modify
  the table between a `cfgtab` and the `redsum` operations that use it. To
  change table contents, store the new values and then re-issue `cfgtab`
  (even with the same base), which invalidates the cache. Test:
  `store_then_cfgtab_same_base`. Without the cache (configuration B), the
  rule is harmless.

## Micro-architecture (states added to the original FSM)

`EXECUTE` → `RS_IDX_ADDR` (AR for the index) → `RS_IDX_WAIT` (R; on a cache
hit, accumulate and go to the next index) → `RS_TAB_ADDR` (AR for the table
word) → `RS_TAB_WAIT` (R; accumulate, fill the cache, decrement) → … →
`RS_DONE` (write `rd`, `pc += 4`). The FSM state register grew from 3 to 4
bits, and the original eight state encodings are unchanged.

With the `pg078ish` memory timing, each element costs 4 cycles (2 per AXI
read) and a cache hit costs 2 cycles. A miss costs the same as configuration
B, because the lookup is combinational on `rdata` in `RS_IDX_WAIT`. That path
(rdata → 16:1 mux and tag compare → 32-bit add) is the one to watch in
timing reports. In the CPU-only OOC implementation its worst path has
4.694–5.106 ns slack for C16–C64 at 10 ns and is not critical (assumed
2 ns input delay; see `results/vivado_summary.md`).

## Cache (configuration C, `CACHE_ENTRIES` = 16/32/64)

* Direct-mapped, read-only, holding table values only (index-list reads are
  never cached).
* Key: index bits [17:0], the only bits that affect the address.
  Set = key[log2(E)-1:0], tag = key[17:log2(E)].
* Each entry holds a valid bit, a (18 − log2 E)-bit tag and a 32-bit value.
  The valid bits are flip-flops, so they can be flash-cleared. Tags and
  values have no reset and can map to LUTRAM.
* Filled on every successful table read. There is no write path from
  ordinary stores (hence the immutable-table rule).

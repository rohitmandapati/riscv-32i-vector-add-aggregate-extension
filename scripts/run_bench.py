#!/usr/bin/env python3
"""Benchmark matrix for A (scalar software), B (redsum, no cache) and
C (redsum + table-value cache). Writes results/bench.csv (one row per run).

Frozen protocol (decided before any optimisation; see EXPERIMENT_LOG.md):
  patterns  : hub, powerlaw, uniform, nonrepeat, contiguous (sw/datagen.py)
  N         : 64, 256, 1024; table 4096 x uint32
  seeds     : primary 1,2,3 (used to choose A's unroll factor);
              held-out 101,102,103 (validation only)
  memory    : behavioral model presets pg078ish (primary) and slow;
              identical for every program/variant within a preset
  acceptance: x10 == MEM[RESULT] == Python reference, error == 0, no AXI
              protocol violations, every AR matched by one R.
  boundary  : reset release -> EBREAK (setup, cfgtab, kernel, result store
              incl. its write response, EBREAK). No external result readout.

Usage: python3 scripts/run_bench.py [--quick] [--jobs 8]
"""
import argparse
import csv
import os
import sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sim  # noqa: E402
sys.path.insert(0, os.path.join(sim.ROOT, "sw"))
import datagen as D  # noqa: E402
import programs as P  # noqa: E402
import rvasm  # noqa: E402

PRIMARY_SEEDS = [1, 2, 3]
HELDOUT_SEEDS = [101, 102, 103]
NS = [64, 256, 1024]

# (program, variant) pairs
RUNS = [("A_simple", "orig"), ("A_unroll4", "orig"), ("A_unroll8", "orig"), ("A_unroll16", "orig"),
        ("A_unroll8", "ext0"), ("A_unroll8", "B"), ("A_unroll8", "C16"),
        ("B_redsum", "B"), ("B_redsum", "C16"), ("B_redsum", "C32"), ("B_redsum", "C64")]

FIELDS = ["commit", "mem", "program", "variant", "pattern", "n", "seed", "seed_set", "pass",
          "expected", "x10", "mem_result", "error", "cycles", "instrs", "ar_fetch", "ar_idx",
          "ar_tab", "ar_other", "r_hs", "aw_hs", "w_hs", "b_hs", "cache_hits", "cache_misses",
          "k_cycles", "k_instrs", "k_ar_fetch", "k_ar_idx", "k_ar_tab", "code_words", "distinct",
          "pred_hits_16", "pred_hits_32", "pred_hits_64", "overflowed"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="seed 1 only, pg078ish only")
    ap.add_argument("--jobs", type=int, default=os.cpu_count())
    ap.add_argument("--out", default=os.path.join(sim.ROOT, "results", "bench.csv"))
    a = ap.parse_args()
    seeds = [(1, "primary")] if a.quick else [(s, "primary") for s in PRIMARY_SEEDS] + [(s, "heldout") for s in HELDOUT_SEEDS]
    mems = ["pg078ish"] if a.quick else ["pg078ish", "slow"]
    commit = sim.git_rev()
    exes = {v: sim.build(v) for v in sorted({v for _, v in RUNS})}
    work = os.path.join(sim.BUILD, "bench")
    os.makedirs(work, exist_ok=True)

    progs = {}
    for name in sorted({p for p, _ in RUNS}):
        for n in NS:
            words, syms = rvasm.assemble(P.PROGRAMS[name](n))
            rvasm.check_isa(words, allow_custom=name.startswith("B"))
            assert 4 * len(words) <= P.IDX_BASE
            progs[(name, n)] = (words, syms)

    jobs = []
    for seed, sset in seeds:
        table = D.make_table(seed)
        for pat in D.PATTERNS:
            for n in NS:
                idx = D.make_indices(pat, n, seed)
                exp = D.reference_sum(table, idx)
                st = D.trace_stats(idx)
                over = int(sum(table[i] for i in idx) >= (1 << 32))
                for prog, var in RUNS:
                    words, syms = progs[(prog, n)]
                    img = {4 * i: w for i, w in enumerate(words)}
                    img.update({P.IDX_BASE + 4 * i: v for i, v in enumerate(idx)})
                    img.update({P.TAB_BASE + 4 * i: v for i, v in enumerate(table)})
                    hexf = os.path.join(work, f"{prog}_{pat}_{n}_{seed}.hex")
                    rvasm.write_hex(hexf, img)   # always regenerate (no stale images)
                    for mem in mems:
                        plus = {"MEM": hexf, "EXPECT": f"{exp:x}", **sim.MEM_PRESETS[mem],
                                "KSTART": f"{syms['kernel_start']:x}", "KEND": f"{syms['kernel_end']:x}"}
                        meta = {"commit": commit, "mem": mem, "program": prog, "variant": var,
                                "pattern": pat, "n": n, "seed": seed, "seed_set": sset,
                                "expected": exp, "code_words": len(words), "overflowed": over, **st}
                        jobs.append((exes[var], plus, meta))

    def go(j):
        exe, plus, meta = j
        r = sim.run(exe, plus)
        row = dict(meta)
        row.update({k: r.get(k) for k in FIELDS if k not in meta})
        row["pass"] = int(r.get("pass") == 1)
        return row

    with ThreadPoolExecutor(a.jobs) as ex:
        rows = list(ex.map(go, jobs))
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    bad = [r for r in rows if not r["pass"]]
    # independent cross-check of the RTL cache counters
    mism = [r for r in rows if r["variant"].startswith("C") and r["program"] == "B_redsum"
            and r["cache_hits"] != r[f"pred_hits_{r['variant'][1:]}"]]
    print(f"{len(rows)} runs, {len(bad)} failed, {len(mism)} cache-hit mismatches vs Python model -> {a.out}")
    for r in (bad + mism)[:10]:
        print("  ", r)
    sys.exit(1 if bad or mism else 0)


if __name__ == "__main__":
    main()

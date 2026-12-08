#!/usr/bin/env python3
"""Write memory images and case lists for the real-IP Vivado flow
(vivado/run_ip_sim.tcl). Inputs are drawn from the frozen generators with the
HELD-OUT seed 101 (no tuning happens on them).

  vivado/cases/smoke.csv : N=16 hub, original CPU running A, B, C16
  vivado/cases/bench.csv : N=256 for all five patterns, plus N=1024 for hub and
                           uniform; same three configurations

Each row also records the cycle count the BEHAVIORAL model gives for the same
case (pg078ish preset, Verilator), so that real-IP numbers can be compared
without overwriting either. The real-IP testbench preloads memory over AXI
while the CPU is held in reset, so its count lacks the behavioral TB's one
start-up cycle (see EXPERIMENT_LOG).
"""
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sim  # noqa: E402
sys.path.insert(0, os.path.join(sim.ROOT, "sw"))
import datagen as D  # noqa: E402
import programs as P  # noqa: E402
import rvasm  # noqa: E402

OUT = os.path.join(sim.ROOT, "vivado", "cases")
SEED = 101
CONFIGS = [("orig", "A_unroll16"), ("B", "B_redsum"), ("C16", "B_redsum")]
SETS = {"smoke": [("hub", 16)],
        "bench": [(p, 256) for p in D.PATTERNS] + [("hub", 1024), ("uniform", 1024)]}
FIELDS = ["name", "variant", "hex", "redsum_en", "cache_entries", "expect", "load_words", "behav_cycles",
          "behav_ar_fetch", "behav_ar_idx", "behav_ar_tab", "behav_cache_hits"]


def main():
    os.makedirs(OUT, exist_ok=True)
    table = D.make_table(SEED)
    exes = {v: sim.build(v) for v, _ in CONFIGS}
    for setname, items in SETS.items():
        rows = []
        for pat, n in items:
            idx = D.make_indices(pat, n, SEED)
            exp = D.reference_sum(table, idx)
            for var, prog in CONFIGS:
                words, syms = rvasm.assemble(P.PROGRAMS[prog](n))
                rvasm.check_isa(words, allow_custom=prog.startswith("B"))
                img = {4 * i: w for i, w in enumerate(words)}
                img.update({P.IDX_BASE + 4 * i: v for i, v in enumerate(idx)})
                img.update({P.TAB_BASE + 4 * i: v for i, v in enumerate(table)})
                hexname = f"{prog}_{pat}_{n}_{SEED}.hex"
                rvasm.write_hex(os.path.join(OUT, hexname), img)
                r = sim.run(exes[var], {"MEM": os.path.join(OUT, hexname), "EXPECT": f"{exp:x}",
                                        **sim.MEM_PRESETS["pg078ish"]})
                assert r["pass"] == 1, r
                rows.append({"name": f"{setname}_{var}_{pat}_{n}", "variant": var, "hex": hexname,
                             "redsum_en": 0 if var == "orig" else 1,
                             "cache_entries": int(var[1:]) if var.startswith("C") else 0,
                             "expect": f"{exp:x}", "load_words": (P.RESULT_ADDR >> 2) + 2,
                             "behav_cycles": r["cycles"], "behav_ar_fetch": r["ar_fetch"],
                             "behav_ar_idx": r["ar_idx"], "behav_ar_tab": r["ar_tab"],
                             "behav_cache_hits": r["cache_hits"]})
        # group by variant so each Vivado project is elaborated once per generic set
        rows.sort(key=lambda r: ["orig", "B", "C16"].index(r["variant"]))
        with open(os.path.join(OUT, f"{setname}.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            w.writerows(rows)
        print(f"{setname}: {len(rows)} cases -> {OUT}/{setname}.csv")


if __name__ == "__main__":
    main()

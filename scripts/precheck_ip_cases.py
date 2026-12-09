#!/usr/bin/env python3
"""Dry run of a real-IP case set WITHOUT Vivado: every case of
vivado/cases/<set>.csv is run through vivado/tb_ip_top.sv in Verilator with
the AMD IP replaced by the behavioral stub (sim/stubs/). Checks that each case
passes (expected sum, HALT, no watchdog) and that every count the testbench
reports equals the behavioral reference stored in the case list, and that
cycles = behavioral - 1 (no start-up cycle in this testbench, as measured
with the real IP for orig/B/C16). This validates the case files and memory
images before Vivado time is spent; it is NOT a Vivado or real-IP result and
nothing is written under results/.

  python3 scripts/precheck_ip_cases.py c3264 [full1024 ...]
Exit 1 on any mismatch."""
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sim  # noqa: E402
from check_ip_tb_logic import NEW, OLD, STUB, build  # noqa: E402

KEYS = [("instrs", "behav_instrs"), ("ar_fetch", "behav_ar_fetch"), ("ar_idx", "behav_ar_idx"),
        ("ar_tab", "behav_ar_tab"), ("ar_other", "behav_ar_other"), ("cache_hits", "behav_cache_hits"),
        ("cache_misses", "behav_cache_misses")]


def main():
    sets = sys.argv[1:] or ["c3264"]
    tb = [os.path.join(sim.ROOT, "vivado", "tb_ip_top.sv")]
    cases = os.path.join(sim.ROOT, "vivado", "cases")
    exes, bad, total = {}, 0, 0
    for s in sets:
        for row in csv.DictReader(open(os.path.join(cases, f"{s}.csv"))):
            var = row["variant"]
            if var not in exes:
                exes[var] = build(f"iptb_{var}", OLD, ["-DORIGINAL_CPU"], "tb_ip_top", STUB + tb) if var == "orig" else \
                    build(f"iptb_{var}", NEW, ["-GREDSUM_EN=1", f"-GCACHE_ENTRIES={row['cache_entries']}"], "tb_ip_top", STUB + tb)
            r = sim.run(exes[var], {"MEM": os.path.join(cases, row["hex"]), "EXPECT": row["expect"],
                                    "LOAD_WORDS": row["load_words"], "R_LAT": "0"})
            diffs = [f"{a}={r.get(a)} vs {b}={row[b]}" for a, b in KEYS if b in row and str(r.get(a)) != row[b]]
            if r.get("cycles") != int(row["behav_cycles"]) - 1:
                diffs.append(f"cycles={r.get('cycles')} vs behav-1={int(row['behav_cycles']) - 1}")
            ok = r.get("pass") == 1 and r.get("watchdog") == "none" and r.get("x10") == int(row["expect"], 16) and not diffs
            bad += not ok
            total += 1
            print(f"{'PASS' if ok else 'FAIL'} {row['name']}: stub cycles {r.get('cycles')} (behavioral {row['behav_cycles']})"
                  + ("" if ok else f" | pass={r.get('pass')} {'; '.join(diffs)}"))
    print(f"stub pre-check: {total - bad}/{total} cases consistent (behavioral stub, not the AMD IP)")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()

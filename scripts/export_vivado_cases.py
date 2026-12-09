#!/usr/bin/env python3
"""Write memory images and case lists for the real-IP Vivado flow
(vivado/run_ip_sim.tcl). Inputs are drawn from the frozen generators with the
HELD-OUT seed 101 (no tuning happens on them).

  vivado/cases/smoke.csv    : N=16 hub, original CPU running A, B, C16
  vivado/cases/bench.csv    : N=256 for all five patterns, plus N=1024 for hub
                              and uniform; same three configurations
  vivado/cases/c3264.csv    : the same 8 cases (smoke + bench) for C32 and C64
                              only (A, B and C16 are not repeated); seed 101
  vivado/cases/full1024.csv : optional: N=1024, all five patterns, seeds
                              101-103, all five configurations, minus the
                              N=1024 cases already in bench/c3264 (65 cases)

C32/C64 run the same B_redsum binary as B/C16: their memory images are the
existing B_redsum_*_101.hex files. An existing image is never rewritten with
different content (the script stops instead), so smoke/bench stay identical.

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
PROG = {"orig": "A_unroll16", "B": "B_redsum", "C16": "B_redsum", "C32": "B_redsum", "C64": "B_redsum"}
ORDER = list(PROG)
BASE = ["orig", "B", "C16"]
SMOKE = [("hub", 16, SEED)]
BENCH = [(p, 256, SEED) for p in D.PATTERNS] + [("hub", 1024, SEED), ("uniform", 1024, SEED)]
FULL = [(p, 1024, s) for s in (101, 102, 103) for p in D.PATTERNS]
# set -> list of (variant, pattern, n, seed); smoke/bench keep their original names and columns
SETS = {
    "smoke": [(v, *c) for c in SMOKE for v in BASE],
    "bench": [(v, *c) for c in BENCH for v in BASE],
    "c3264": [(v, *c) for c in SMOKE + BENCH for v in ("C32", "C64")],
    "full1024": [(v, *c) for c in FULL for v in ORDER
                 if not (c[2] == SEED and c[0] in ("hub", "uniform"))],   # those are in bench / c3264
}
FIELDS = ["name", "variant", "hex", "redsum_en", "cache_entries", "expect", "load_words", "behav_cycles",
          "behav_ar_fetch", "behav_ar_idx", "behav_ar_tab", "behav_cache_hits"]
FIELDS_V2 = FIELDS + ["seed", "pattern", "n", "behav_instrs", "behav_ar_other", "behav_cache_misses"]


def write_image(path, img):
    """Write a memory image; if the file exists it must already hold exactly
    this content (existing images are never changed)."""
    tmp = path + ".tmp"
    rvasm.write_hex(tmp, img)
    new = open(tmp, "rb").read()
    os.remove(tmp)
    if os.path.exists(path):
        if open(path, "rb").read() != new:
            raise SystemExit(f"{path} exists with different content: refusing to overwrite")
        return
    open(path, "wb").write(new)


# Everything a real-IP run depends on besides Vivado itself: the RTL, the
# pinned baseline, the testbench, the IP configuration, the case list and its
# memory images. vivado/run_ip_cache_sizes.sh checks these hashes before it
# starts Vivado (sha256sum -c format, paths relative to the repository root).
INPUTS = ["riscv-extension.srcs/sources_1/new/" + f for f in ("alu.sv", "register_file.sv", "redsum_cache.sv", "control_unit.sv")] \
    + ["baseline/rohit_13661534/" + f for f in ("alu.sv", "register_file.sv", "control_unit.sv")] \
    + ["riscv-extension.srcs/sources_1/ip/axi_bram_ctrl_0/axi_bram_ctrl_0.xci", "vivado/tb_ip_top.sv", "vivado/run_ip_sim.tcl"]


def write_manifest(setname, rows):
    import hashlib
    files = INPUTS + [f"vivado/cases/{setname}.csv"] + sorted({f"vivado/cases/{r['hex']}" for r in rows})
    lines = [f"{hashlib.sha256(open(os.path.join(sim.ROOT, f), 'rb').read()).hexdigest()}  {f}" for f in files]
    with open(os.path.join(OUT, f"{setname}.inputs.sha256"), "w") as fh:
        fh.write("\n".join(lines) + "\n")


def main():
    sets = sys.argv[1:] or list(SETS)
    bad = [s for s in sets if s not in SETS]
    if bad:
        raise SystemExit(f"unknown set(s) {bad}; choose from {list(SETS)}")
    os.makedirs(OUT, exist_ok=True)
    exes = {}
    for setname in sets:
        rows = []
        for var, pat, n, seed in SETS[setname]:
            table = D.make_table(seed)
            idx = D.make_indices(pat, n, seed)
            exp = D.reference_sum(table, idx)
            prog = PROG[var]
            words, syms = rvasm.assemble(P.PROGRAMS[prog](n))
            rvasm.check_isa(words, allow_custom=prog.startswith("B"))
            img = {4 * i: w for i, w in enumerate(words)}
            img.update({P.IDX_BASE + 4 * i: v for i, v in enumerate(idx)})
            img.update({P.TAB_BASE + 4 * i: v for i, v in enumerate(table)})
            hexname = f"{prog}_{pat}_{n}_{seed}.hex"
            write_image(os.path.join(OUT, hexname), img)
            if var not in exes:
                exes[var] = sim.build(var)
            r = sim.run(exes[var], {"MEM": os.path.join(OUT, hexname), "EXPECT": f"{exp:x}",
                                    **sim.MEM_PRESETS["pg078ish"]})
            assert r["pass"] == 1, r
            legacy = setname in ("smoke", "bench")
            row = {"name": f"{setname}_{var}_{pat}_{n}" + ("" if legacy else f"_s{seed}"), "variant": var,
                   "hex": hexname, "redsum_en": 0 if var == "orig" else 1,
                   "cache_entries": int(var[1:]) if var.startswith("C") else 0,
                   "expect": f"{exp:x}", "load_words": (P.RESULT_ADDR >> 2) + 2,
                   "behav_cycles": r["cycles"], "behav_ar_fetch": r["ar_fetch"],
                   "behav_ar_idx": r["ar_idx"], "behav_ar_tab": r["ar_tab"],
                   "behav_cache_hits": r["cache_hits"]}
            if not legacy:
                row.update(seed=seed, pattern=pat, n=n, behav_instrs=r["instrs"], behav_ar_other=r["ar_other"],
                           behav_cache_misses=r["cache_misses"])
            rows.append(row)
        # group by variant so each Vivado project is elaborated once per generic set
        rows.sort(key=lambda r: ORDER.index(r["variant"]))
        with open(os.path.join(OUT, f"{setname}.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS if setname in ("smoke", "bench") else FIELDS_V2)
            w.writeheader()
            w.writerows(rows)
        print(f"{setname}: {len(rows)} cases -> {OUT}/{setname}.csv")
        if setname not in ("smoke", "bench"):
            write_manifest(setname, rows)


if __name__ == "__main__":
    main()

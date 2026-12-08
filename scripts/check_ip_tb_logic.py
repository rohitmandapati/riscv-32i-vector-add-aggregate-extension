#!/usr/bin/env python3
"""Exercise vivado/tb_ip_top.sv's OWN logic without Vivado: the Xilinx IP is
replaced by sim/stubs/axi_bram_ctrl_0_behav_stub.sv (behavioral model). This
checks AXI preload, result read-back, counters, pass/fail and RESULT_FILE for
the orig, B and C16 smoke cases, that a wrong expected value FAILS, and
that the watchdog ends a stalled init / exec / readback phase with pass=0.
It says nothing about the real IP's timing. Also lints vivado/system_top.sv.
Exit 1 on any problem."""
import csv
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sim  # noqa: E402

NEW = [os.path.join(sim.RTL, f) for f in ("alu.sv", "register_file.sv", "redsum_cache.sv", "control_unit.sv")]
OLD = [os.path.join(sim.BASELINE_DIR, f) for f in ("alu.sv", "register_file.sv", "control_unit.sv")]
STUB = [os.path.join(sim.SIM, "axi_lite_mem_model.sv"), os.path.join(sim.SIM, "stubs", "axi_bram_ctrl_0_behav_stub.sv")]
rel = lambda p: os.path.relpath(p, sim.ROOT) if p.startswith(sim.ROOT) else p


def build(name, rtl, defs, top, srcs, binary=True):
    out = os.path.join(sim.BUILD, name)
    os.makedirs(out, exist_ok=True)   # a fresh SIM_BUILD_DIR may not exist yet
    cmd = ["verilator", "--timing", "-Wno-fatal", "-Wno-lint", "-Wno-style", "--top-module", top, "-Mdir", out] + defs
    cmd += (["--binary", "-j", "0", "-o", "V"] if binary else ["--lint-only"]) + [rel(x) for x in rtl + srcs]
    r = subprocess.run(cmd, cwd=sim.ROOT, capture_output=True, text=True)
    if r.returncode:
        print(r.stdout[-3000:], r.stderr[-3000:])
        raise SystemExit(f"build failed: {name}")
    return os.path.join(out, "V")


def main():
    bad = 0
    tb = [os.path.join(sim.ROOT, "vivado", "tb_ip_top.sv")]
    exes = {"orig": build("iptb_orig", OLD, ["-DORIGINAL_CPU"], "tb_ip_top", STUB + tb),
            "B": build("iptb_B", NEW, ["-GREDSUM_EN=1", "-GCACHE_ENTRIES=0"], "tb_ip_top", STUB + tb),
            "C16": build("iptb_C16", NEW, ["-GREDSUM_EN=1", "-GCACHE_ENTRIES=16"], "tb_ip_top", STUB + tb)}
    cases = os.path.join(sim.ROOT, "vivado", "cases")
    for row in csv.DictReader(open(os.path.join(cases, "smoke.csv"))):
        resf = os.path.join(sim.BUILD, row["name"] + ".result")
        if os.path.exists(resf):
            os.remove(resf)
        plus = {"MEM": os.path.join(cases, row["hex"]), "EXPECT": row["expect"], "LOAD_WORDS": row["load_words"],
                "RESULT_FILE": resf, "R_LAT": "0"}
        r = sim.run(exes[row["variant"]], plus)
        filed = open(resf).read().strip() if os.path.exists(resf) else ""
        ok = r.get("pass") == 1 and filed.startswith("RESULT pass=1") and r["ar_fetch"] == int(row["behav_ar_fetch"]) \
            and r["ar_tab"] == int(row["behav_ar_tab"]) and r["cache_hits"] == int(row["behav_cache_hits"])
        wrong = sim.run(exes[row["variant"]], dict(plus, EXPECT=f"{(int(row['expect'], 16) ^ 1):x}"))
        ok &= wrong.get("pass") == 0
        bad += not ok
        print(f"{'PASS' if ok else 'FAIL'} {row['name']}: stub cycles {r.get('cycles')} vs tb_top {row['behav_cycles']} "
              f"(tb_top counts one extra start-up cycle), wrong-expect run pass={wrong.get('pass')}")
    # Watchdog: a permanently stalled AXI handshake in each phase must end the
    # run with pass=0 and the right watchdog phase, and still write RESULT_FILE.
    row = next(r for r in csv.DictReader(open(os.path.join(cases, "smoke.csv"))) if r["variant"] == "B")
    n_ar = int(row["behav_ar_fetch"]) + int(row["behav_ar_idx"]) + int(row["behav_ar_tab"])
    for label, extra, want in (("init (AW stalls during preload)", {"STUB_HANG_AFTER_AW": "100"}, "init"),
                               ("exec (AR stalls mid-program)", {"STUB_HANG_AFTER_AR": "20", "WD_EXEC": "3000"}, "exec"),
                               ("readback (AR stalls on result read)", {"STUB_HANG_AFTER_AR": str(n_ar)}, "readback")):
        resf = os.path.join(sim.BUILD, "wd_" + want + ".result")
        if os.path.exists(resf):
            os.remove(resf)
        plus = {"MEM": os.path.join(cases, row["hex"]), "EXPECT": row["expect"], "LOAD_WORDS": row["load_words"],
                "RESULT_FILE": resf, "R_LAT": "0", **extra}
        r = sim.run(exes["B"], plus, timeout=120)
        filed = open(resf).read().strip() if os.path.exists(resf) else ""
        ok = r.get("pass") == 0 and r.get("watchdog") == want and filed.startswith("RESULT pass=0") \
            and f"watchdog={want}" in filed
        bad += not ok
        print(f"{'PASS' if ok else 'FAIL'} watchdog {label}: pass={r.get('pass')} watchdog={r.get('watchdog')}")
    for name, rtl, defs in (("sys_orig", OLD, ["-DORIGINAL_CPU"]), ("sys_C16", NEW, ["-GCACHE_ENTRIES=16"])):
        build(name, rtl, defs, "system_top", STUB + [os.path.join(sim.ROOT, "vivado", "system_top.sv")], binary=False)
        print(f"PASS lint system_top {name}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()

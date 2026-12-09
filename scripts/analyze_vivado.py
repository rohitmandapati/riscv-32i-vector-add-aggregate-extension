#!/usr/bin/env python3
"""Summarise the imported Vivado evidence in results/vivado/ (raw files are
never modified). Every number is re-derived from the raw reports/CSVs and
cross-checked; exit 1 on any inconsistency.

Evidence classes kept separate:
  * AMD-IP functional simulation (xsim + axi_bram_ctrl_0): sets smoke/bench
    (orig/B/C16, seed 101), and, once their results are imported, c3264
    (C32/C64, the same seed-101 cases) and the optional full1024 (N=1024, all
    patterns, seeds 101-103). Every real-IP case is compared with the
    behavioral-model Verilator run of the SAME case (the case list and
    results/bench.csv) -- never with multi-seed means of other cases.
  * CPU-only out-of-context (OOC) synthesis + implementation of control_unit
    (orig/B/C16/C32/C64) at a 10 ns constraint with ASSUMED 2 ns I/O delays.
Outputs: results/vivado_summary.md, results/vivado_summary.json,
         results/figures/ooc_area_by_part.png, results/figures/area_vs_cycles.png,
         results/figures/ip_cycles_seed101.png,
         results/figures/ip_cycles_n1024_3seeds.png (only when full1024 is complete)
"""
import csv
import json
import os
import re
import statistics as st
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
V = os.path.join(ROOT, "results", "vivado")
OOC = os.path.join(V, "ooc")
CFGS = ["orig", "B", "C16", "C32", "C64"]
problems = []


def check(cond, msg):
    if not cond:
        problems.append(msg)
    return cond


def read(p):
    with open(p, errors="replace") as f:
        return f.read()


# ---------------------------------------------------------------- real-IP sim
IP_SETS = ["smoke", "bench", "c3264", "full1024"]   # the last two only once imported
COUNTS = ["instrs", "ar_fetch", "ar_idx", "ar_tab", "ar_other", "cache_hits", "cache_misses"]


def ip_section():
    """Returns {set: rows}; each row is the real-IP CSV row plus case metadata
    (pattern, n, seed) and the matching results/bench.csv behavioral row."""
    bench = list(csv.DictReader(open(os.path.join(ROOT, "results", "bench.csv"))))
    out = {}
    for s in IP_SETS:
        f = os.path.join(V, f"ip_{s}.csv")
        if not os.path.exists(f):
            check(s not in ("smoke", "bench"), f"ip_{s}.csv missing")
            continue
        rows = list(csv.DictReader(open(f)))
        cases = {c["name"]: c for c in csv.DictReader(open(os.path.join(ROOT, "vivado", "cases", f"{s}.csv")))}
        check(sorted(cases) == sorted(r["name"] for r in rows), f"ip_{s}.csv: cases differ from vivado/cases/{s}.csv")
        log = read(os.path.join(V, f"ip_{s}.log"))
        m = re.search(r"real-IP %s: (\d+)/(\d+) passed" % s, log)
        check(m and m.group(1) == m.group(2) == str(len(rows)), f"ip_{s}.log pass line")
        check("axi_bram_ctrl_v4_1" in log, f"ip_{s}.log: AMD axi_bram_ctrl model not compiled?")
        check("WATCHDOG" not in log, f"ip_{s}.log: watchdog fired")
        check(re.search(r"Vivado v2025\.1", log) is not None, f"ip_{s}.log: not Vivado 2025.1")
        raw = {}
        rawf = os.path.join(V, f"ip_{s}_raw.txt")
        if s not in ("smoke", "bench"):   # newer runner: raw RESULT lines and source version kept
            check(os.path.exists(rawf), f"ip_{s}_raw.txt missing")
            check(os.path.exists(os.path.join(V, f"ip_{s}.SOURCE_VERSION")), f"ip_{s}.SOURCE_VERSION missing")
            if os.path.exists(rawf):
                for line in read(rawf).splitlines():
                    name, _, rest = line.partition(" ")
                    raw[name] = dict(kv.split("=", 1) for kv in rest.split()[1:])
        for r in rows:
            n = r["name"]
            c = cases.get(n, {})
            prog, pat, nn, seed = c.get("hex", "x_x_x_x_x").rsplit(".", 1)[0].rsplit("_", 3)
            r.update(pattern=pat, n=int(nn), seed=seed, program=prog)
            check(r["variant"] == c.get("variant"), f"{n}: variant differs from case list")
            check(r["pass"] == "1" and r["watchdog"] == "none" and r["fail_reason"] == "", f"{n}: not a clean pass")
            check(r["x10"] == r["expect"] == c.get("expect"), f"{n}: x10/expect mismatch")
            if r.get("mem_result"):
                check(r["mem_result"] == r["expect"] and r["timeout"] == "0", f"{n}: stored result / timeout")
            check(int(r["cycles"]) - int(r["behav_cycles"]) == int(r["cycles_minus_behav"]) == -1, f"{n}: cycle delta != -1")
            # real-IP counter == behavioral counter of the same case (case list)
            for k in COUNTS:
                if r.get(k) not in (None, "") and c.get("behav_" + k, "") != "":
                    check(r[k] == c["behav_" + k], f"{n}: {k} {r[k]} != behavioral {c['behav_' + k]}")
            for k in ("behav_cycles", "behav_ar_fetch", "behav_ar_tab", "behav_cache_hits"):
                check(r[k] == c.get(k), f"{n}: {k} in result differs from case list")
            check(r["instrs"] == r["ar_fetch"], f"{n}: instrs != fetches")
            if raw:
                q = raw.get(n, {})
                check(all(q.get(k) == r[k] for k in ("pass", "cycles", "instrs", "ar_fetch", "ar_idx", "ar_tab", "ar_other", "cache_hits",
                                                     "cache_misses", "x10")), f"{n}: CSV row differs from raw RESULT line")
            # behavioral reference must equal results/bench.csv (same seed); N=16 is not in bench.csv
            r["bench"] = None
            if r["n"] != 16:
                ref = [b for b in bench if b["mem"] == "pg078ish" and b["seed"] == seed and b["variant"] == r["variant"]
                       and b["program"] == prog and b["pattern"] == pat and b["n"] == nn]
                if check(len(ref) == 1, f"{n}: no unique bench.csv row"):
                    b = r["bench"] = ref[0]
                    check(b["pass"] == "1" and int(b["cycles"]) == int(r["cycles"]) + 1 == int(c["behav_cycles"]),
                          f"{n}: bench.csv cycles {b['cycles']} != real-IP + 1")
                    for k in COUNTS:
                        if r.get(k) not in (None, ""):
                            check(r[k] == b[k], f"{n}: {k} {r[k]} != bench.csv {b[k]}")
        out[s] = rows
    return out


# ---------------------------------------------------------------- OOC impl
def num(s):
    return float(s) if "." in s else int(s)


def util(txt, label):
    m = re.search(r"\|\s*%s\*?\s*\|\s*(\d+)" % re.escape(label), txt)
    return int(m.group(1)) if m else None


def ooc_section():
    summ = {r["config"]: r for r in csv.DictReader(open(os.path.join(V, "ooc_summary.csv")))}
    res = {}
    for c in CFGS:
        t = read(os.path.join(OOC, f"{c}_timing_route.rpt"))
        lines = t.splitlines()
        i = next(k for k, l in enumerate(lines) if re.match(r"^\s*WNS\(ns\)\s+TNS\(ns\)", l))
        f = lines[i + 2].split()
        tim = dict(wns=float(f[0]), tns=float(f[1]), setup_fail=int(f[2]), setup_endpoints=int(f[3]),
                   whs=float(f[4]), ths=float(f[5]), hold_fail=int(f[6]), wpws=float(f[8]))
        hdr = re.search(r"Design State\s*:\s*(.+)", read(os.path.join(OOC, f"{c}_methodology.rpt")))
        check(hdr and "Fully Routed" in hdr.group(1), f"{c}: methodology not on routed design")
        check("All user specified timing constraints are met" in t, f"{c}: constraints not met")
        u = read(os.path.join(OOC, f"{c}_util_route.rpt"))
        area = {k: util(u, lab) for k, lab in (("luts", "CLB LUTs"), ("lut_logic", "LUT as Logic"), ("lut_mem", "LUT as Memory"),
                                               ("regs", "CLB Registers"), ("clb", "CLB"), ("bram", "Block RAM Tile"), ("dsp", "DSPs"))}
        hier = {}
        for l in read(os.path.join(OOC, f"{c}_util_route_hier.rpt")).splitlines():
            p = [x.strip() for x in l.split("|")]
            if len(p) > 8 and p[1] in ("control_unit", "(control_unit)", "registers", "g_cache.table_cache"):
                hier[p[1]] = dict(luts=int(p[3]), lutram=int(p[5]), ffs=int(p[7]))
        ct = read(os.path.join(OOC, f"{c}_check_timing_route.rpt"))
        ct_nonzero = [l.strip() for l in ct.splitlines() if re.match(r"^\s*\d+\. checking", l) and "(0)" not in l]
        meth = Counter(re.findall(r"^([A-Z]+-\d+)#\d+", read(os.path.join(OOC, f"{c}_methodology.rpt")), re.M))
        rd = read(os.path.join(OOC, f"{c}_timing_from_rdata.rpt"))
        mrd = re.search(r"Slack \(MET\)\s*:\s*([-\d.]+)ns.*?Destination:\s*(\S+).*?Logic Levels:\s*(\d+)\s*\(([^)]*)\)", rd, re.S)
        mw = re.search(r"Max Delay Paths.*?Slack \(MET\)\s*:\s*([-\d.]+)ns.*?Source:\s*(\S+).*?Destination:\s*(\S+)", t, re.S)
        res[c] = dict(timing=tim, area=area, hier=hier, check_timing_nonzero=ct_nonzero, methodology=dict(meth),
                      rdata=dict(slack=float(mrd.group(1)), dest=mrd.group(2), levels=int(mrd.group(3)), cells=mrd.group(4)),
                      worst=dict(slack=float(mw.group(1)), src=mw.group(2), dst=mw.group(3)))
        s = summ[c]
        check(s["status"] == "ok", f"{c}: summary status")
        check(abs(float(s["wns_route_ns"]) - tim["wns"]) < 1e-6 and abs(float(s["tns_route_ns"]) - tim["tns"]) < 1e-6
              and int(s["failing_endpoints"]) == tim["setup_fail"], f"{c}: ooc_summary timing != report")
        check(int(s["clb_luts"]) == area["luts"] and int(s["clb_regs"]) == area["regs"] and int(s["lut_as_memory"]) == area["lut_mem"],
              f"{c}: ooc_summary area != report")
        check(tim["wns"] > 0 and tim["whs"] > 0 and tim["wpws"] > 0 and tim["setup_fail"] == 0 and tim["hold_fail"] == 0, f"{c}: timing not met")
        check(not ct_nonzero, f"{c}: check_timing reports {ct_nonzero}")
        check(area["bram"] == 0 and area["dsp"] == 0, f"{c}: unexpected BRAM/DSP")
    log = read(os.path.join(V, "synth_ooc.log"))
    warn = Counter(re.findall(r"^WARNING: \[([A-Za-z]+ [\d-]+)\]", log, re.M))
    crit = len(re.findall(r"^CRITICAL WARNING", log, re.M))
    err = len(re.findall(r"^ERROR", log, re.M))
    check(crit == 0 and err == 0, "synth_ooc.log has critical warnings/errors")
    check(warn.get("Timing 38-242", 0) > 0 and warn.get("Route 35-197", 0) > 0, "HD.CLK_SRC warnings expected in log")
    return res, dict(warnings=dict(warn), critical=crit, errors=err)


# ---------------------------------------------------------------- figures
def figures(ooc):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.ticker  # noqa: F401
    TEXT, TEXT2, GRID = "#191919", "#666666", "#e6e6e6"
    PART = [("register file", "#257de0"), ("rest of control_unit", "#f47230"), ("redsum_cache", "#00b894")]
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.8), dpi=150)
    for ax, key, title in ((axes[0], "luts", "CLB LUTs"), (axes[1], "ffs", "registers (FFs)")):
        for j, c in enumerate(CFGS):
            h = ooc[c]["hier"]
            parts = [h["registers"][key], h["(control_unit)"][key] if "(control_unit)" in h else
                     h["control_unit"][key] - h["registers"][key], h.get("g_cache.table_cache", {}).get(key, 0)]
            bottom = 0
            for (lab, col), v in zip(PART, parts):
                if v:
                    ax.bar(j, v, bottom=bottom, color=col, width=0.62, edgecolor="white", linewidth=2,
                           label=lab if j == 4 else None)
                bottom += v
            tot = ooc[c]["area"]["luts" if key == "luts" else "regs"]
            ax.text(j, bottom + 15, f"{tot:,}", ha="center", va="bottom", fontsize=8, color=TEXT)
        ax.set_xticks(range(len(CFGS)), CFGS, color=TEXT)
        ax.set_title(title, fontsize=10, color=TEXT, loc="left")
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        ax.spines[["left", "bottom"]].set_color(TEXT2)
        ax.tick_params(colors=TEXT2, labelsize=9)
        ax.yaxis.grid(True, color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
    axes[1].legend(frameon=False, fontsize=8, loc="lower right")
    fig.suptitle("CPU-only OOC implementation (routed), xck26, 10 ns constraint; parts from report_utilization -hierarchical "
                 "(top-level totals labelled)", fontsize=8.5, color=TEXT2, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(os.path.join(ROOT, "results", "figures", "ooc_area_by_part.png"))
    plt.close(fig)

    # area vs cycles: OOC LUTs (x) vs Verilator behavioral cycles, mean of held-out seeds (y)
    bench = list(csv.DictReader(open(os.path.join(ROOT, "results", "bench.csv"))))

    def cyc(var, pat):
        prog = "A_unroll16" if var == "orig" else "B_redsum"
        return st.mean(int(r["cycles"]) for r in bench if r["mem"] == "pg078ish" and r["seed_set"] == "heldout"
                       and r["variant"] == var and r["program"] == prog and r["pattern"] == pat and r["n"] == "1024")
    fig, ax = plt.subplots(figsize=(7.5, 4), dpi=150)
    pts = {pat: [cyc(c, pat) for c in CFGS] for pat in ("hub", "powerlaw")}
    xs = [ooc[c]["area"]["luts"] for c in CFGS]
    for pat, col in (("powerlaw", "#f47230"), ("hub", "#257de0")):
        ax.plot(xs[1:], pts[pat][1:], color=col, linewidth=2, marker="o", markersize=8, markeredgecolor="white",
                markeredgewidth=2, label=f"{pat} pattern", zorder=3)
    for k, c in enumerate(CFGS[1:], 1):
        lab = "B (no cache; same for both patterns)" if c == "B" else c
        ax.annotate(lab, (xs[k], pts["hub"][k]), textcoords="offset points", xytext=(6, -14 if c != "B" else 8),
                    fontsize=8, color=TEXT)
    ax.set_ylim(0, max(pts["powerlaw"][1:]) * 1.15)
    ax.set_xlim(xs[1] - 15, xs[-1] + 25)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    ax.set_xlabel("CPU-only OOC CLB LUTs (routed)", color=TEXT2)
    ax.set_ylabel("cycles, N=1024", color=TEXT2)
    ax.set_title("Area vs simulated cycles. x: Vivado OOC implementation; y: Verilator + behavioral memory,\n"
                 "mean of held-out seeds 101-103 (not the single-seed real-IP runs).\n"
                 f"Off chart: orig CPU + A software, {xs[0]:,} LUTs, {pts['hub'][0]:,.0f} cycles.",
                 fontsize=8.5, color=TEXT, loc="left")
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    ax.spines[["left", "bottom"]].set_color(TEXT2)
    ax.tick_params(colors=TEXT2, labelsize=9)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, fontsize=8, loc="lower left")
    fig.tight_layout()
    fig.savefig(os.path.join(ROOT, "results", "figures", "area_vs_cycles.png"))
    plt.close(fig)
    return {p: dict(zip(CFGS, v)) for p, v in pts.items()}


# ---------------------------------------------------------------- real-IP figures
CFG_COL = {"orig": "#257de0", "B": "#f47230", "C16": "#00b894", "C32": "#6a4ce2", "C64": "#f2a600"}  # validated (CVD)
CFG_LAB = {"orig": "A (orig CPU, scalar SW)", "B": "B (redsum)", "C16": "C16", "C32": "C32", "C64": "C64"}
PATS = ["hub", "powerlaw", "uniform", "nonrepeat", "contiguous"]
IP_TAG = "Vivado 2025.1 XSim + AMD AXI BRAM Controller IP"
BEH_TAG = "Verilator + behavioral AXI memory (pg078ish), same cases"


def ip_rows(ip):
    return [r for s in ip.values() for r in s]


def bench_cycles(var, pat, n, seed):
    bench = ip_figures.bench
    prog = "A_unroll16" if var == "orig" else "B_redsum"
    ref = [int(b["cycles"]) for b in bench if b["mem"] == "pg078ish" and b["seed"] == str(seed) and b["variant"] == var
           and b["program"] == prog and b["pattern"] == pat and b["n"] == str(n)]
    return ref[0] if len(ref) == 1 else None


def _style(ax, TEXT2="#666666", GRID="#e6e6e6"):
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    ax.spines[["left", "bottom"]].set_color(TEXT2)
    ax.tick_params(colors=TEXT2, labelsize=9)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def _grouped(ax, groups, n, seeds, rows, TEXT, label_values):
    """bar: speedup over A from real-IP cycles of the same case (A run with the IP too), mean over
    `seeds` of per-seed speedups, solid only if every needed real-IP run exists; black line: the
    same quantity from the behavioral runs. Returns the number of bars without real-IP data."""
    w = 0.16
    missing = 0
    ipc = {(r["variant"], r["pattern"], r["n"], r["seed"]): int(r["cycles"]) for r in rows}
    for g, pat in enumerate(groups):
        for k, c in enumerate(CFG_COL):
            x = g + (k - 2) * w
            yb = st.mean(bench_cycles("orig", pat, n, sd) / bench_cycles(c, pat, n, sd) for sd in seeds)
            keys = [((c, pat, n, str(sd)), ("orig", pat, n, str(sd))) for sd in seeds]
            if all(kc in ipc and ka in ipc for kc, ka in keys):
                sps = [ipc[ka] / ipc[kc] for kc, ka in keys]
                y = st.mean(sps)
                ax.bar(x, y, width=w - 0.025, color=CFG_COL[c], edgecolor="white", linewidth=1)
                if len(seeds) > 1 and max(sps) - min(sps) > 1e-9:
                    ax.plot([x, x], [min(sps), max(sps)], color=TEXT, linewidth=0.8, zorder=5)
                if label_values:
                    ax.text(x, max(y, yb, max(sps)) + 0.15, f"{y:.2f}×", ha="center", va="bottom", fontsize=6.5, color=TEXT, rotation=90)
            else:
                missing += 1
                ax.bar(x, yb, width=w - 0.025, facecolor="none", edgecolor=CFG_COL[c], linewidth=1, linestyle=(0, (2, 2)))
                if label_values:
                    ax.text(x, yb + 0.12, "not run", ha="center", va="bottom", fontsize=6.5, color=TEXT, rotation=90)
            ax.plot([x - w / 2 + 0.01, x + w / 2 - 0.01], [yb, yb], color=TEXT, linewidth=1.6, solid_capstyle="butt", zorder=4)
    ax.set_xticks(range(len(groups)), groups, color=TEXT)
    _style(ax)
    return missing


def _legend(fig, plt, TEXT, missing):
    from matplotlib.patches import Patch
    from matplotlib.lines import Line2D
    h = [Patch(facecolor=CFG_COL[c], label=CFG_LAB[c]) for c in CFG_COL]
    h += [Patch(facecolor="#bbbbbb", label=f"bar: {IP_TAG}"),
          Line2D([], [], color=TEXT, linewidth=1.6, label=f"black line: {BEH_TAG}")]
    h[5].set_label(f"coloured bars: {IP_TAG}")
    if missing:
        h.append(Patch(facecolor="none", edgecolor="#888888", linestyle=(0, (2, 2)), label="dashed outline: not yet run with the AMD IP (behavioral value)"))
    fig.legend(handles=h, loc="lower center", ncol=4, frameon=False, fontsize=7.5, bbox_to_anchor=(0.5, 0.0))


def ip_figures(ip):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    TEXT, TEXT2 = "#191919", "#666666"
    ip_figures.bench = list(csv.DictReader(open(os.path.join(ROOT, "results", "bench.csv"))))
    rows = ip_rows(ip)
    made = {}
    # Fig 1: seed 101, everything measured at N=256 and N=1024
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.6), dpi=160, gridspec_kw=dict(width_ratios=[5, 2.3]))
    m1 = _grouped(axes[0], PATS, 256, [101], rows, TEXT, False)
    m2 = _grouped(axes[1], ["hub", "uniform"], 1024, [101], rows, TEXT, True)
    axes[0].set_title("N = 256, all five index patterns", fontsize=9.5, color=TEXT, loc="left")
    axes[1].set_title("N = 1024", fontsize=9.5, color=TEXT, loc="left")
    axes[0].set_ylabel("speedup over A (A cycles / config cycles)", color=TEXT2)
    for ax in axes:
        ax.set_ylim(0, 9.6)
    claim = ("Each real-IP cycle count is exactly 1 below the behavioral run of the same case (no start-up cycle in the "
             "real-IP testbench); the other recorded counters are identical." if not problems else
             "CONSISTENCY PROBLEMS between real-IP and behavioral runs: see results/vivado_summary.md")
    fig.suptitle("Real-IP functional simulation, seed 101: speedup over A for all five configurations, same cases\n" + claim,
                 fontsize=9, color=TEXT, x=0.01, ha="left")
    _legend(fig, plt, TEXT, m1 + m2)
    fig.tight_layout(rect=(0, 0.11, 1, 1))
    fig.savefig(os.path.join(ROOT, "results", "figures", "ip_cycles_seed101.png"))
    plt.close(fig)
    made["ip_cycles_seed101.png"] = dict(missing_real_ip=m1 + m2)
    # Fig 2: N=1024, all patterns, seeds 101-103 -- only when every case was run with the IP
    have = {(r["variant"], r["pattern"], r["seed"]) for r in rows if r["n"] == 1024}
    need = {(c, p, str(sd)) for c in CFG_COL for p in PATS for sd in (101, 102, 103)}
    path = os.path.join(ROOT, "results", "figures", "ip_cycles_n1024_3seeds.png")
    if need <= have:
        fig, ax = plt.subplots(figsize=(11, 4.6), dpi=160)
        _grouped(ax, PATS, 1024, [101, 102, 103], rows, TEXT, True)
        ax.set_ylim(0, 9.6)
        ax.set_ylabel("speedup over A (A cycles / config cycles)", color=TEXT2)
        fig.suptitle("Real-IP functional simulation, N = 1024: speedup over A, mean of seeds 101-103 (thin line: min-max over seeds)\n"
                     "Black line: the same from the behavioral runs of the same 3 seeds. " + ("Real-IP = behavioral - 1 cycle in every case."
                     if not problems else "CONSISTENCY PROBLEMS: see results/vivado_summary.md"),
                     fontsize=9, color=TEXT, x=0.01, ha="left")
        _legend(fig, plt, TEXT, 0)
        fig.tight_layout(rect=(0, 0.11, 1, 1))
        fig.savefig(path)
        plt.close(fig)
        made["ip_cycles_n1024_3seeds.png"] = dict(cases=len(need))
    else:
        made["ip_cycles_n1024_3seeds.png"] = dict(not_generated=f"{len(need - have)} of {len(need)} N=1024 cases not yet run with the IP")
    return made


def ip_markdown(ip, measured, figs):
    md = ["## 1. AMD-IP functional simulation (xsim, real `axi_bram_ctrl_0`)\n",
          "Each real-IP count is compared with the Verilator/behavioral-model run of the **same** case (same binary, "
          "memory image and seed), never with multi-seed means of other cases. Cycles, instruction fetches, index reads, "
          "table reads, other reads, cache hits and cache misses are re-checked against both the case list and "
          "`results/bench.csv`.\n",
          "| set | configurations | cases | measured source commit | status |", "|---|---|---|---|---|"]
    desc = {"smoke": ("orig, B, C16", "N=16 hub, seed 101"), "bench": ("orig, B, C16", "N=256 x 5 patterns + N=1024 hub/uniform, seed 101"),
            "c3264": ("C32, C64", "same 8 cases as smoke+bench, seed 101"),
            "full1024": ("all five", "N=1024 x 5 patterns x seeds 101-103, minus cases above")}
    for s in IP_SETS:
        if s in ip:
            sv = measured if s in ("smoke", "bench") else read(os.path.join(V, f"ip_{s}.SOURCE_VERSION")).split()[0]
            md.append(f"| {s} | {desc[s][0]} | {len(ip[s])} ({desc[s][1]}) | `{sv[:7]}` | {len(ip[s])}/{len(ip[s])} pass |")
        else:
            md.append(f"| {s} | {desc[s][0]} | {desc[s][1]} | — | **not yet run** (vivado/run_ip_cache_sizes.sh{'' if s == 'c3264' else ' full1024'}) |")
    md += ["", "| case | config | pattern | N | seed | real-IP cycles | behavioral cycles | Δ | instr fetches | index reads | "
           "table reads | cache hits | cache misses | result |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in ("smoke", "bench", "c3264"):
        for r in ip.get(s, []):
            miss = r.get("cache_misses") or (r["bench"]["cache_misses"] + " ‡" if r["bench"] else "—")
            md.append(f"| {r['name']} | {r['variant']} | {r['pattern']} | {r['n']} | {r['seed']} | {r['cycles']} | {r['behav_cycles']} | "
                      f"{r['cycles_minus_behav']} | {r['ar_fetch']} | {r['ar_idx']} | {r['ar_tab']} | {r['cache_hits']} | {miss} | pass ({r['x10']}) |")
    md += ["", "‡ smoke/bench were run before the runner recorded cache misses: the value shown is the behavioral one "
           "(results/bench.csv), not a real-IP measurement. For smoke (N=16, not in bench.csv) it is omitted."]
    allr = ip_rows(ip)
    md += [f"\nAll {len(allr)} real-IP cases passed; in every one the real-IP cycle count is exactly one below the behavioral count and "
           "every other counter the run recorded is identical. Why −1: the behavioral testbench (sim/tb_top.sv) releases CPU and memory-model "
           "reset together, so its first counted cycle carries no handshake while the model's registered ARREADY leaves "
           "reset; the real-IP testbench preloads memory over AXI with the IP already out of reset, so that start-up "
           "cycle does not exist. The difference is in the measurement window, not in the CPU.\n"]
    # speedups from real-IP cycles only, seed 101, N=1024
    sp = {}
    for r in allr:
        if r["n"] == 1024 and r["seed"] == "101":
            sp[(r["variant"], r["pattern"])] = int(r["cycles"])
    pats = [p for p in PATS if all((c, p) in sp for c in CFG_COL)]
    if pats:
        md += ["Speedup over A computed from real-IP cycles only (seed 101, N=1024):\n",
               "| pattern | " + " | ".join(CFG_LAB[c] for c in CFG_COL) + " |", "|---" * (len(CFG_COL) + 1) + "|"]
        for p in pats:
            md.append(f"| {p} | " + " | ".join(f"{sp[('orig', p)] / sp[(c, p)]:.2f}× ({sp[(c, p)]:,} cyc)" for c in CFG_COL) + " |")
        md.append("")
    if "full1024" in ip and "cases" in figs["ip_cycles_n1024_3seeds.png"]:
        md += ["Real-IP N=1024, mean cycles over seeds 101-103 (behavioral mean of the same cases in brackets):\n",
               "| pattern | " + " | ".join(CFG_LAB[c] for c in CFG_COL) + " |", "|---" * (len(CFG_COL) + 1) + "|"]
        for p in PATS:
            cells = []
            for c in CFG_COL:
                v = [int(r["cycles"]) for r in allr if r["variant"] == c and r["pattern"] == p and r["n"] == 1024]
                b = [bench_cycles(c, p, 1024, sd) for sd in (101, 102, 103)]
                cells.append(f"{st.mean(v):,.1f} [{st.mean(b):,.1f}]")
            md.append(f"| {p} | " + " | ".join(cells) + " |")
        md.append("")
    pending = figs["ip_cycles_seed101.png"]["missing_real_ip"]
    md += ["Figures: `results/figures/ip_cycles_seed101.png` (speedup over A, all five configurations, seed 101; solid bars = "
           "real-IP" + (", dashed outlines = not yet run with the IP" if pending else "") + "; black line = behavioral run of the same case)"
           + ("; `results/figures/ip_cycles_n1024_3seeds.png` (N=1024, all patterns, seeds 101-103).\n"
              if "cases" in figs["ip_cycles_n1024_3seeds.png"] else
              f". `ip_cycles_n1024_3seeds.png` is not generated: {figs['ip_cycles_n1024_3seeds.png']['not_generated']}.\n")]
    return md


# ---------------------------------------------------------------- report
def main():
    measured = read(os.path.join(V, "MEASURED_SOURCE_VERSION")).strip()
    ip = ip_section()
    ooc, logs = ooc_section()
    cyc = figures(ooc)
    figs = ip_figures(ip)
    b, o = ooc["B"]["area"], ooc["orig"]["area"]
    md = ["# Vivado results summary (generated by scripts/analyze_vivado.py from raw files in results/vivado/)\n",
          f"Measured source commit: `{measured}` (results/vivado/MEASURED_SOURCE_VERSION). Vivado v2025.1 "
          "(lin64), part xck26-sfvc784-2LV-c, run on a BU lab machine. Raw CSVs, logs and reports are kept unmodified.\n",
          ]
    md += ip_markdown(ip, measured, figs)
    md += [
           "## 2. CPU-only out-of-context implementation (control_unit; no AXI IP, no BRAM, no board I/O)\n",
           "10 ns clock constraint; **assumed** 2 ns input and output delay on every AXI/debug port (same value for min "
           "and max); routed design. These are not full-system or on-board results.\n",
           "| config | CLB LUTs | LUT as logic | LUTRAM | registers | CLBs | Δ LUTs / regs vs orig | Δ LUTs / regs vs B | setup WNS (ns) | TNS | hold WHS (ns) | THS | pulse-width WPWS (ns) | failing endpoints |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for c in CFGS:
        a, t = ooc[c]["area"], ooc[c]["timing"]
        md.append(f"| {c} | {a['luts']:,} | {a['lut_logic']:,} | {a['lut_mem']} | {a['regs']:,} | {a['clb']} | "
                  f"{a['luts'] - o['luts']:+d} ({100 * (a['luts'] / o['luts'] - 1):+.1f}%) / {a['regs'] - o['regs']:+d} ({100 * (a['regs'] / o['regs'] - 1):+.1f}%) | "
                  f"{a['luts'] - b['luts']:+d} / {a['regs'] - b['regs']:+d} | {t['wns']:.3f} | {t['tns']:.3f} | {t['whs']:.3f} | "
                  f"{t['ths']:.3f} | {t['wpws']:.3f} | {t['setup_fail'] + t['hold_fail']} |")
    md += ["", "Hierarchical split (report_utilization -hierarchical; cross-hierarchy optimisation makes per-module "
           "numbers approximate):\n", "| config | register file LUTs / FFs | rest of control_unit LUTs / FFs | redsum_cache LUTs (LUTRAM) / FFs |",
           "|---|---|---|---|"]
    for c in CFGS:
        h = ooc[c]["hier"]
        top = h.get("(control_unit)") or {"luts": h["control_unit"]["luts"] - h["registers"]["luts"], "ffs": h["control_unit"]["ffs"] - h["registers"]["ffs"]}
        ca = h.get("g_cache.table_cache")
        md.append(f"| {c} | {h['registers']['luts']:,} / {h['registers']['ffs']} | {top['luts']} / {top['ffs']} | "
                  + (f"{ca['luts']} ({ca['lutram']}) / {ca['ffs']} |" if ca else "— |"))
    md += ["", "Worst routed setup path and the worst path starting at the AXI `rdata` input (the cache-lookup path "
           "starts there; its slack depends on the assumed 2 ns input delay):\n",
           "| config | worst path slack (ns): source → destination | worst rdata path slack (ns) → destination, logic levels |", "|---|---|---|"]
    for c in CFGS:
        w, r = ooc[c]["worst"], ooc[c]["rdata"]
        md.append(f"| {c} | {w['slack']:.3f}: {w['src']} → {w['dst']} | {r['slack']:.3f} → {r['dest']}, {r['levels']} ({r['cells']}) |")
    md += ["", "Checks: check_timing on the routed designs reports 0 in every category (no unclocked registers, no "
           "unconstrained endpoints, no ports without I/O delay, no loops) for all five configurations. "
           f"report_methodology: only XDCH-2 ('Same min and max delay values on IO port'), "
           f"{ooc['B']['methodology'].get('XDCH-2', 0)} instances per configuration, caused by the single assumed 2 ns "
           "value. synth_ooc.log: "
           f"{sum(logs['warnings'].values())} warnings, {logs['critical']} critical warnings, {logs['errors']} errors; "
           f"includes Timing 38-242 ×{logs['warnings'].get('Timing 38-242', 0)} and Route 35-197 ×{logs['warnings'].get('Route 35-197', 0)} "
           "(HD.CLK_SRC not set on the OOC clock port, so clock delay/skew is not estimated from a real clock buffer) and "
           f"Route 35-198 ×{logs['warnings'].get('Route 35-198', 0)} (no HD.PARTPIN_LOCS, so port timing is approximate).\n",
           "Not reported here: any Fmax. `est_fmax_mhz` in ooc_summary.csv is a slack-based extrapolation, not a "
           "measured or implemented frequency, and is not used. No full-system (CPU + AXI BRAM IP) implementation "
           "result exists (a BRAM-capacity problem is anticipated, not observed), and nothing has run on an FPGA board.\n",
           "## 3. Area vs simulated cycles (figure `results/figures/area_vs_cycles.png`)\n",
           "Area: OOC CLB LUTs above. Cycles: Verilator + behavioral memory (`pg078ish`), N=1024, **mean of held-out "
           "seeds 101-103** (different evidence class from §1).\n", "| config | LUTs | hub cycles | powerlaw cycles |", "|---|---|---|---|"]
    for c in CFGS:
        md.append(f"| {c} | {ooc[c]['area']['luts']:,} | {cyc['hub'][c]:,.0f} | {cyc['powerlaw'][c]:,.0f} |")
    md.append("")
    if problems:
        md.append("## CONSISTENCY PROBLEMS\n" + "\n".join(f"* {p}" for p in problems))
    open(os.path.join(ROOT, "results", "vivado_summary.md"), "w").write("\n".join(md) + "\n")
    json.dump(dict(measured_commit=measured, ip={k: [{x: y for x, y in r.items() if x != "bench"} for r in v] for k, v in ip.items()},
                   ip_figures=figs, ooc=ooc, ooc_log=logs,
                   area_vs_cycles_heldout_mean=cyc, problems=problems),
              open(os.path.join(ROOT, "results", "vivado_summary.json"), "w"), indent=1)
    print("\n".join(problems) if problems else "vivado evidence: ALL CONSISTENT")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()

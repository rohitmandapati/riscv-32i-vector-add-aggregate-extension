#!/usr/bin/env python3
"""Summarise the imported Vivado evidence in results/vivado/ (raw files are
never modified). Every number is re-derived from the raw reports/CSVs and
cross-checked; exit 1 on any inconsistency.

Evidence classes kept separate:
  * AMD-IP functional simulation (xsim + axi_bram_ctrl_0, seed 101 only,
    orig/B/C16 only) vs the behavioral-model Verilator run of the SAME case
    (results/bench.csv, seed 101) -- never vs multi-seed means.
  * CPU-only out-of-context (OOC) synthesis + implementation of control_unit
    (orig/B/C16/C32/C64) at a 10 ns constraint with ASSUMED 2 ns I/O delays.
Outputs: results/vivado_summary.md, results/vivado_summary.json,
         results/figures/ooc_area_by_part.png, results/figures/area_vs_cycles.png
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
def ip_section():
    bench = list(csv.DictReader(open(os.path.join(ROOT, "results", "bench.csv"))))
    out = {}
    for s in ("smoke", "bench"):
        rows = list(csv.DictReader(open(os.path.join(V, f"ip_{s}.csv"))))
        log = read(os.path.join(V, f"ip_{s}.log"))
        m = re.search(r"real-IP %s: (\d+)/(\d+) passed" % s, log)
        check(m and m.group(1) == m.group(2) == str(len(rows)), f"ip_{s}.log pass line")
        check("axi_bram_ctrl_v4_1" in log, f"ip_{s}.log: AMD axi_bram_ctrl model not compiled?")
        check("WATCHDOG" not in log, f"ip_{s}.log: watchdog fired")
        for r in rows:
            n = r["name"]
            check(r["pass"] == "1" and r["watchdog"] == "none" and r["fail_reason"] == "", f"{n}: not a clean pass")
            check(r["x10"] == r["expect"], f"{n}: x10 != expect")
            check(int(r["cycles"]) - int(r["behav_cycles"]) == int(r["cycles_minus_behav"]) == -1, f"{n}: cycle delta != -1")
            for a, b in (("ar_fetch", "behav_ar_fetch"), ("ar_tab", "behav_ar_tab"), ("cache_hits", "behav_cache_hits")):
                check(r[a] == r[b], f"{n}: {a} {r[a]} != {b} {r[b]}")
            check(r["instrs"] == r["ar_fetch"], f"{n}: instrs != fetches")
            if s == "bench":   # behavioral reference must equal results/bench.csv, seed 101
                _, var, pat, nn = n.split("_")
                prog = "A_unroll16" if var == "orig" else "B_redsum"
                ref = [b for b in bench if b["mem"] == "pg078ish" and b["seed"] == "101" and b["variant"] == var
                       and b["program"] == prog and b["pattern"] == pat and b["n"] == nn]
                check(len(ref) == 1 and ref[0]["cycles"] == r["behav_cycles"], f"{n}: behav_cycles not in bench.csv seed 101")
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


# ---------------------------------------------------------------- report
def main():
    measured = read(os.path.join(V, "MEASURED_SOURCE_VERSION")).strip()
    ip = ip_section()
    ooc, logs = ooc_section()
    cyc = figures(ooc)
    b, o = ooc["B"]["area"], ooc["orig"]["area"]
    md = ["# Vivado results summary (generated by scripts/analyze_vivado.py from raw files in results/vivado/)\n",
          f"Measured source commit: `{measured}` (results/vivado/MEASURED_SOURCE_VERSION). Vivado v2025.1 "
          "(lin64), part xck26-sfvc784-2LV-c, run on a BU lab machine. Raw CSVs, logs and reports are kept unmodified.\n",
          "## 1. AMD-IP functional simulation (xsim, real `axi_bram_ctrl_0`)\n",
          "Single seed (101), configurations orig (A software), B and C16 only; C32/C64 were not simulated with the IP. "
          "Each real-IP count is compared with the Verilator/behavioral-model run of the **same** case (seed 101), "
          "not with multi-seed means.\n",
          "| case | real-IP cycles | behavioral cycles (same case) | Δ | instrs | fetch ARs | table ARs | cache hits | result |",
          "|---|---|---|---|---|---|---|---|---|"]
    for s in ("smoke", "bench"):
        for r in ip[s]:
            md.append(f"| {r['name']} | {r['cycles']} | {r['behav_cycles']} | {r['cycles_minus_behav']} | {r['instrs']} | "
                      f"{r['ar_fetch']} | {r['ar_tab']} | {r['cache_hits']} | pass ({r['x10']}) |")
    md += ["", f"{len(ip['smoke'])}/{len(ip['smoke'])} smoke and {len(ip['bench'])}/{len(ip['bench'])} bench cases passed. "
           "Every real-IP cycle count is exactly one below the behavioral count; instruction, fetch, table-read and "
           "cache-hit counts are identical. Why −1: the behavioral testbench (sim/tb_top.sv) releases CPU and memory-model "
           "reset together, so its first counted cycle carries no handshake while the model's registered ARREADY leaves "
           "reset; the real-IP testbench preloads memory over AXI with the IP already out of reset, so that start-up "
           "cycle does not exist. The difference is in the measurement window, not in the CPU.\n",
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
    json.dump(dict(measured_commit=measured, ip={k: v for k, v in ip.items()}, ooc=ooc, ooc_log=logs,
                   area_vs_cycles_heldout_mean=cyc, problems=problems),
              open(os.path.join(ROOT, "results", "vivado_summary.json"), "w"), indent=1)
    print("\n".join(problems) if problems else "vivado evidence: ALL CONSISTENT")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()

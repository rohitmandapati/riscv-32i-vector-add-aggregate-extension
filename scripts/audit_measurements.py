#!/usr/bin/env python3
"""Audit the measurement and reporting code (does not change any result).

Check 1 -- VCD re-derivation. Re-runs a few small cases with waveform
          dumping and recomputes, from the raw VCD only (independent of
          tb_top's counters): counted cycles, the first and last counted
          cycle, EXECUTE cycles, accepted AR handshakes split into fetch /
          index / table, cache hits, and the ordering of the result store's
          B handshake against the EBREAK fetch. These are compared with the
          RESULT line that tb_top printed.
Check 2 -- raw-row invariants on results/bench.csv (every row).
Check 3 -- exact analytic cycle model per memory preset, fitted on the data
          and required to match EVERY row:
            cycles = F + (kr+1)*I + kr*D + R
          I = instructions, D = data reads (index + table), R = completed
          redsum instructions, kr = cycles per AXI read, F = fixed cycles.
          Every program has exactly one store, so F lumps together the
          start-up cycle and the store's extra cycles (they cannot be
          separated from these data; check 1 shows the start-up cycle).
Check 4 -- recompute results/summary.json and the README headline table from
          the raw CSV with independent code.
Exit 1 on any failure. Writes results/measurement_audit.txt.
"""
import csv
import itertools
import json
import os
import re
import statistics as st
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sim  # noqa: E402
import waveforms as W  # noqa: E402
sys.path.insert(0, os.path.join(sim.ROOT, "sw"))
import datagen as D  # noqa: E402
import programs as P  # noqa: E402
import rvasm  # noqa: E402

RES = os.path.join(sim.ROOT, "results")
log = []
fails = 0


def say(msg, ok=True):
    global fails
    fails += not ok
    line = ("PASS " if ok else "FAIL ") + msg
    log.append(line)
    print(line)


# ---------------------------------------------------------------- check 1
def vcd_check():
    sigs = {n: f"tb_top.{n}" for n in ("clk", "rst", "arvalid", "arready", "rvalid", "rready",
                                       "araddr", "awvalid", "awready", "wvalid", "wready",
                                       "bvalid", "bready")}
    sigs["state"] = "tb_top.dut.state"
    sigs["hit"] = "tb_top.dut.cache_hit"
    table = D.make_table(5)
    cases = [("orig", "A_unroll16", "hub", 40, {}), ("B", "B_redsum", "hub", 40, {}),
             ("C16", "B_redsum", "hub", 40, {}),
             ("C16", "B_redsum", "powerlaw", 40, {"STALL_PCT": 35, "SEED": 3}),
             ("orig", "A_unroll16", "uniform", 17, {"STALL_PCT": 35, "SEED": 2})]
    work = os.path.join(sim.BUILD, "audit")
    os.makedirs(work, exist_ok=True)
    for var, prog, pat, n, extra in cases:
        idx = D.make_indices(pat, n, 5)
        words, syms = rvasm.assemble(P.PROGRAMS[prog](n))
        img = {4 * i: w for i, w in enumerate(words)}
        img.update({P.IDX_BASE + 4 * i: v for i, v in enumerate(idx)})
        img.update({P.TAB_BASE + 4 * i: v for i, v in enumerate(table)})
        hexf = os.path.join(work, "a.hex")
        rvasm.write_hex(hexf, img)
        vcd = os.path.join(work, "a.vcd")
        plus = {"MEM": hexf, "EXPECT": f"{D.reference_sum(table, idx):x}", "VCD": vcd,
                **sim.MEM_PRESETS["pg078ish"], **extra}
        r = sim.run(sim.build(var), plus)
        vals = W.parse_vcd(vcd, set(sigs.values()))
        at = lambda name, t: W.value_at(vals.get(sigs[name], [(0, 0)]), t)
        t_end = max(t for s in vals.values() for t, _ in s)
        posedges = [t for t in range(5, int(t_end) + 1, 10)]   # clk: 0 at t=0, period 10 ns
        cyc = ex = fetch = di = dt = hits = 0
        first_ar_cycle = None
        first = last = None
        b_hs_cycle = ebreak_fetch_cycle = None
        for t in posedges:
            pre = t - 1                       # values sampled just before the edge
            if at("rst", pre) or at("state", pre) == 3:
                continue
            cyc += 1
            first = first if first is not None else t
            last = t
            stt = at("state", pre)
            ex += stt == 2
            if at("arvalid", pre) and at("arready", pre):
                a = at("araddr", pre)
                first_ar_cycle = first_ar_cycle or cyc
                if stt == 0:
                    fetch += 1
                    ebreak_fetch_cycle = cyc  # last fetch is the EBREAK
                elif 0x2000 <= a < 0x4000:
                    di += 1
                elif 0x4000 <= a < 0x8000:
                    dt += 1
            if at("bvalid", pre) and at("bready", pre):
                b_hs_cycle = cyc
            if stt == 9 and at("rvalid", pre) and at("rready", pre) and var.startswith("C"):
                hits += at("hit", pre)
        state_last = at("state", last - 1)
        tag = f"{var}/{prog}/{pat}/N={n}{'/stall' if extra else ''}"
        ok = (r["pass"] == 1 and cyc == r["cycles"] and ex == r["instrs"] and fetch == r["ar_fetch"]
              and di == r["ar_idx"] and dt == r["ar_tab"] and (not var.startswith("C") or hits == r["cache_hits"]))
        say(f"VCD re-derivation {tag}: cycles {cyc}/{r['cycles']}, instrs {ex}/{r['instrs']}, "
            f"fetch {fetch}/{r['ar_fetch']}, idx {di}/{r['ar_idx']}, tab {dt}/{r['ar_tab']}, hits {hits}/{r['cache_hits']}", ok)
        say(f"  boundary {tag}: first counted edge t={first} ns is 1st edge after reset release; "
            f"last counted cycle state={state_last} (2=EXECUTE of EBREAK); first AR handshake in counted cycle "
            f"{first_ar_cycle} (cycle 1 = memory model's registered ARREADY leaving reset)",
            state_last == 2 and first == 55 and (first_ar_cycle == 2 or bool(extra)))  # stalls may delay it
        say(f"  store completes before EBREAK {tag}: B handshake in cycle {b_hs_cycle}, EBREAK fetched in cycle "
            f"{ebreak_fetch_cycle}; MEM[0x8000]={r['mem_result']:#010x} == x10",
            b_hs_cycle is not None and b_hs_cycle < ebreak_fetch_cycle and r["mem_result"] == r["x10"])


# ---------------------------------------------------------------- check 2/3
def load_rows():
    rows = list(csv.DictReader(open(os.path.join(RES, "bench.csv"))))
    for r in rows:
        for k, v in r.items():
            if k not in ("commit", "mem", "program", "variant", "pattern", "seed_set"):
                r[k] = int(v)
    return rows


def row_checks(rows):
    bad = []
    for r in rows:
        n, isB = r["n"], r["program"] == "B_redsum"
        c = [r["pass"] == 1, r["error"] == 0, r["x10"] == r["expected"] == r["mem_result"],
             r["ar_other"] == 0, r["r_hs"] == r["ar_fetch"] + r["ar_idx"] + r["ar_tab"],
             r["aw_hs"] == r["w_hs"] == r["b_hs"] == 1, r["ar_fetch"] == r["instrs"], r["ar_idx"] == n]
        if isB:
            c += [r["instrs"] == 9, r["ar_tab"] == n - r["cache_hits"]]
            if r["variant"].startswith("C"):
                c += [r["cache_hits"] + r["cache_misses"] == n,
                      r["cache_hits"] == r[f"pred_hits_{r['variant'][1:]}"]]
            else:
                c += [r["cache_hits"] == 0 and r["cache_misses"] == 0]
        else:
            c += [r["ar_tab"] == n]
        if not all(c):
            bad.append((r, c))
    say(f"raw-row invariants on {len(rows)} bench rows (correctness, AR==R, fetch==instructions, "
        f"idx reads==N, table reads==N-hits, hits+misses==N, hits==Python model, 1 store)", not bad)
    for r, c in bad[:5]:
        log.append(f"   bad row {r['program']} {r['variant']} {r['pattern']} {r['n']} {r['seed']}: {c}")


def cycle_model(rows):
    for mem in sorted({r["mem"] for r in rows}):
        rs = [r for r in rows if r["mem"] == mem]
        assert all(r["aw_hs"] == 1 for r in rs)
        feats = lambda r: (r["instrs"], r["ar_idx"] + r["ar_tab"], int(r["program"] == "B_redsum"))
        found = None
        for F, kr in itertools.product(range(0, 20), range(1, 8)):
            if all(r["cycles"] == F + (kr + 1) * I + kr * Dd + R
                   for r in rs for I, Dd, R in [feats(r)]):
                found = (F, kr)
                break
        if found:
            F, kr = found
            say(f"exact cycle model [{mem}] matches all {len(rs)} rows: cycles = {F} (start-up + one store) "
                f"+ {kr+1}*instructions + {kr}*data_reads + 1*redsum_completions  (=> each cache hit saves "
                f"exactly {kr} cycles = one table read; a miss costs the same as configuration B)")
        else:
            say(f"no exact linear cycle model found for [{mem}]", False)


# ---------------------------------------------------------------- check 4
def summary_check(rows):
    summ = json.load(open(os.path.join(RES, "summary.json")))
    A = summ["a_program"]
    worst = 0.0
    for mem, tab in summ["tables"].items():
        for rec in tab:
            sel = lambda prog, var: [r["cycles"] for r in rows if r["mem"] == mem and r["seed_set"] == "heldout"
                                     and r["program"] == prog and r["variant"] == var
                                     and r["pattern"] == rec["pattern"] and r["n"] == rec["n"]]
            vals = {"A": sel(A, "orig"), "B": sel("B_redsum", "B"), "C16": sel("B_redsum", "C16"),
                    "C32": sel("B_redsum", "C32"), "C64": sel("B_redsum", "C64")}
            for k, v in vals.items():
                if len(v) != 3:
                    say(f"summary {mem} {rec['pattern']} {rec['n']} {k}: expected 3 held-out seeds, got {len(v)}", False)
                worst = max(worst, abs(st.mean(v) - rec[k]))
            worst = max(worst, abs(st.mean(vals["A"]) / st.mean(vals["B"]) - rec["A_over_B"]))
            worst = max(worst, abs(st.mean(vals["B"]) / st.mean(vals["C16"]) - rec["B_over_C16"]))
    say(f"summary.json recomputed from raw CSV (held-out seeds only, means of 3 seeds): max abs diff {worst:.2e}", worst < 1e-9)
    # README headline table
    readme = open(os.path.join(sim.ROOT, "README.md")).read()
    tab = {r["pattern"]: r for r in summ["tables"]["pg078ish"] if r["n"] == 1024}
    names = {"hub-heavy": "hub", "power-law": "powerlaw", "uniform": "uniform",
             "nonrepeating": "nonrepeat", "contiguous": "contiguous"}
    ok = True
    for lab, pat in names.items():
        m = re.search(rf"^\| {lab} \| ([\d,]+) \| ([\d,]+) \| ([\d,]+) \| ([\d.]+)× \| ([\d.]+)× \| ([\d.]+)× \|", readme, re.M)
        if not m:
            ok = False
            continue
        a, b, c = (int(x.replace(",", "")) for x in m.group(1, 2, 3))
        t = tab[pat]
        ok &= (a == round(t["A"]) and b == round(t["B"]) and c == round(t["C16"])
               and m.group(4) == f"{t['A_over_B']:.2f}" and m.group(5) == f"{t['B_over_C16']:.2f}"
               and m.group(6) == f"{t['B_over_C64']:.2f}")
    say("README headline table equals summary.json (N=1024, pg078ish, held-out)", ok)


def main():
    vcd_check()
    rows = load_rows()
    row_checks(rows)
    cycle_model(rows)
    summary_check(rows)
    seeds_used = sorted({(r["seed_set"], r["seed"]) for r in rows})
    log.append(f"seed sets present: {seeds_used}; reported numbers use held-out only; "
               f"A unroll factor was chosen on primary seeds (EXPERIMENT_LOG E3)")
    open(os.path.join(RES, "measurement_audit.txt"), "w").write(
        f"measurement audit, sources {sim.git_rev()}\n" + "\n".join(log) + f"\n{'ALL PASS' if not fails else f'{fails} FAILURES'}\n")
    print("ALL PASS" if not fails else f"{fails} FAILURES")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()

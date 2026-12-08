#!/usr/bin/env python3
"""Run three short simulations with VCD dumping and render the relevant
signals to PNG (results/waveforms/). These are renderings of Verilator VCD
output with the BEHAVIORAL memory model -- not Vivado xsim screenshots.

  A_scalar_n4.png : two iterations of the scalar loop (fetch-dominated)
  B_redsum_n8.png : redsum sequencer, index/table read pairs, rd write-back
  C16_redsum_n8.png : same trace on C16; repeated indices hit (table read skipped)
VCD files are also kept in results/waveforms/*.vcd for GTKWave/Surfer.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sim  # noqa: E402
sys.path.insert(0, os.path.join(sim.ROOT, "sw"))
import datagen as D  # noqa: E402
import programs as P  # noqa: E402
import rvasm  # noqa: E402

OUT = os.path.join(sim.ROOT, "results", "waveforms")
STATE_NAMES = {0: "READY", 1: "FETCH", 2: "EXEC", 3: "HALT", 4: "LD_A", 5: "LD_W", 6: "ST_RQ",
               7: "ST_RS", 8: "IDX_A", 9: "IDX_W", 10: "TAB_A", 11: "TAB_W", 12: "DONE"}

SIGNALS = [("clk", "tb_top.clk"), ("state", "tb_top.dut.state"), ("pc", "tb_top.dut.pc"),
           ("arvalid", "tb_top.arvalid"), ("arready", "tb_top.arready"), ("araddr", "tb_top.araddr"),
           ("rvalid", "tb_top.rvalid"), ("rdata", "tb_top.rdata"),
           ("rs_cnt", "tb_top.dut.rs_cnt"), ("rs_acc", "tb_top.dut.rs_acc"),
           ("cache_hit", "tb_top.dut.cache_hit"), ("x10", None)]


def parse_vcd(path, wanted):
    ids, scope, vals, t, div = {}, [], {}, 0, 1
    units = {"1ps": 1000, "1ns": 1, "100ps": 10, "10ps": 100}
    with open(path) as f:
        for line in f:
            tok = line.split()
            if not tok:
                continue
            if tok[0] == "$timescale":
                div = units.get(tok[1], 1)          # convert to ns
            elif tok[0] == "$scope":
                scope.append(tok[2])
            elif tok[0] == "$upscope":
                scope.pop()
            elif tok[0] == "$var":
                name = ".".join(scope + [tok[4]])
                if name in wanted:
                    ids.setdefault(tok[3], []).append(name)
            elif tok[0].startswith("#"):
                t = int(tok[0][1:]) / div
            elif tok[0][0] in "01xz" and len(tok) == 1 and tok[0][1:] in ids:
                for n in ids[tok[0][1:]]:
                    vals.setdefault(n, []).append((t, int(tok[0][0]) if tok[0][0] in "01" else 0))
            elif tok[0][0] == "b" and len(tok) == 2 and tok[1] in ids:
                v = tok[0][1:]
                v = int(v, 2) if set(v) <= {"0", "1"} else 0
                for n in ids[tok[1]]:
                    vals.setdefault(n, []).append((t, v))
    return vals


def value_at(series, t):
    v = 0
    for tt, vv in series:
        if tt > t:
            break
        v = vv
    return v


def render(vcd, png, title, t0, t1):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    sigs = [(lab, path) for lab, path in SIGNALS if path]
    vals = parse_vcd(vcd, {p for _, p in sigs})
    sigs = [(l, p) for l, p in sigs if p in vals]
    period = 10
    edges = list(range(t0, t1 + 1, period))
    ncyc = (t1 - t0) // period
    fig, ax = plt.subplots(figsize=(max(13, 0.5 * ncyc), 0.48 * len(sigs) + 1), dpi=150)
    for row, (lab, path) in enumerate(sigs):
        y = len(sigs) - row - 1
        ser = vals[path]
        ax.text(t0 - 4, y + 0.35, lab, ha="right", va="center", fontsize=8, color="#191919")
        if lab == "clk":
            xs, ys = [], []
            for t in range(t0, t1, 5):
                v = value_at(ser, t)
                xs += [t, t + 5]; ys += [y + 0.7 * v, y + 0.7 * v]
            ax.plot(xs, ys, color="#666666", linewidth=1)
            continue
        one_bit = lab in ("arvalid", "arready", "rvalid", "cache_hit")
        # sample at mid-cycle (after the rising edge at t%10==5 in this TB)
        for e in edges[:-1]:
            v = value_at(ser, e + 7)
            nv = value_at(ser, e + 17)
            if one_bit:
                ax.plot([e + 5, e + 15], [y + 0.7 * v] * 2, color="#257de0", linewidth=1.6)
                if nv != v:
                    ax.plot([e + 15, e + 15], [y, y + 0.7], color="#257de0", linewidth=1.6)
            else:
                ax.fill_between([e + 5, e + 15], y + 0.05, y + 0.65, color="#eef4fc", edgecolor="#257de0", linewidth=0.6)
                if lab == "state":
                    txt = STATE_NAMES.get(v, str(v))
                elif lab in ("araddr", "pc"):
                    txt = f"{v:x}"
                elif lab == "rs_cnt":
                    txt = str(v)
                else:
                    txt = f"{v:08x}" if v else "0"
                ax.text(e + 10, y + 0.35, txt, ha="center", va="center",
                        fontsize=5.2 if len(txt) <= 6 else 4.3, color="#191919")
    ax.set_xlim(t0 - 40, t1)
    ax.set_ylim(-0.3, len(sigs))
    ax.set_yticks([])
    ax.set_xlabel("simulation time (ns), 10 ns/cycle", fontsize=8, color="#666666")
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.set_title(title, fontsize=9, loc="left", color="#191919")
    fig.tight_layout()
    fig.savefig(png)
    plt.close(fig)


def main():
    os.makedirs(OUT, exist_ok=True)
    table = D.make_table(7)
    idx = [5, 900, 5, 5, 17, 900, 5, 4000]   # repeats -> hits in C16
    exp = D.reference_sum(table, idx)
    cases = [("A_scalar_n4", "orig", "A_simple", idx[:4], (300, 620)),
             ("B_redsum_n8", "B", "B_redsum", idx, (180, 600)),
             ("C16_redsum_n8", "C16", "B_redsum", idx, (180, 600))]
    for name, var, prog, ix, (t0, t1) in cases:
        exe = sim.build(var)
        words, syms = rvasm.assemble(P.PROGRAMS[prog](len(ix)))
        img = {4 * i: w for i, w in enumerate(words)}
        img.update({P.IDX_BASE + 4 * i: v for i, v in enumerate(ix)})
        img.update({P.TAB_BASE + 4 * i: v for i, v in enumerate(table)})
        hexf = os.path.join(OUT, name + ".hex")
        rvasm.write_hex(hexf, img)
        vcd = os.path.join(OUT, name + ".vcd")
        r = sim.run(exe, {"MEM": hexf, "EXPECT": f"{D.reference_sum(table, ix):x}", "VCD": vcd,
                          **sim.MEM_PRESETS["pg078ish"]})
        assert r["pass"] == 1, r
        os.remove(hexf)
        render(vcd, os.path.join(OUT, name + ".png"),
               f"{name}: program {prog} on {var} hardware, indices {ix}, result {r['x10']:#010x} (expected "
               f"{D.reference_sum(table, ix):#010x}); Verilator VCD, behavioral AXI4-Lite memory", t0, t1)
        print(name, "cycles", r["cycles"], "hits", r.get("cache_hits"))


if __name__ == "__main__":
    main()

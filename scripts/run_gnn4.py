#!/usr/bin/env python3
"""Export portable xsim cases, or run them using a locally installed Verilator.
Python standard library only. All output is under build/gnn4 and results/gnn4.
Existing scalar benchmark files are never overwritten.
"""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import statistics
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sw"))
import gnn4_programs as P
import datagen

BUILD = ROOT / "build/gnn4"
RESULTS = ROOT / "results/gnn4"
NEW = ROOT / "riscv-extension.srcs/sources_1/new"
CONFIGS = {"A4": None, "S4": (1, 0), "W4": (4, 0), "P4": (4, 1)}


def make_table(seed):
    rng = random.Random(f"gnn4-table-{seed}")
    return [[rng.getrandbits(32) for _ in range(4)] for _ in range(4096)]


def write_image(name, asm, data):
    words = P.assemble(asm)
    assert len(words)*4 <= P.IDX
    image = {4*i: value for i, value in enumerate(words)}
    image.update(data)
    assert all(a % 4 == 0 and 0 <= a < 0x20000 for a in image)
    folder = BUILD / "cases"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.s").write_text(asm)
    with (folder / f"{name}.hex").open("w") as out:
        last = -2
        for addr, value in sorted(image.items()):
            word = addr >> 2
            if word != last+1:
                out.write(f"@{word:x}\n")
            out.write(f"{value & P.MASK:08x}\n")
            last = word
    return f"{name}.hex"


def export_cases():
    P.self_check()
    cases = []
    def add(name, cfg, n, indices, table, *, group="tests", delay=0, stall=0,
            seed=1, kw=None, error=0, sentinel=False, no_output=0, reset=-1,
            x10=None, asm=None, data=None, normal=True, smoke=False):
        kw = kw or {}
        expected = [0xDEADC0DE]*4 if sentinel else P.reference(table, indices)
        if asm is None:
            asm = P.scalar(n) if cfg == "A4" else P.custom(n, **kw)
        hexfile = write_image(name, asm, P.data_image(table, indices) if data is None else data)
        cases.append(dict(name=name, group=group, config=cfg, delay=delay, stall=stall, seed=seed,
                          hex=hexfile, e0=f"{expected[0]:08x}", e1=f"{expected[1]:08x}",
                          e2=f"{expected[2]:08x}", e3=f"{expected[3]:08x}",
                          expect_x10=f"{expected[0] if x10 is None else x10:08x}",
                          expect_err=error, no_output_check=no_output, reset_at=reset,
                          n=n, normal=int(normal), smoke=int(smoke)))
    table = make_table(7)
    tests = [(f"n{n}", [(37*i+9)%4096 for i in range(n)], table)
             for n in (0, 1, 2, 3, 7, 64, 257, 1024)]
    tests += [("repeats", [3]*100, table), ("last_row", [4095, 0, 4095], table),
              ("lane_order", [0, 1, 2], [[1, 10, 100, 1000]]*4096),
              ("overflow", [1, 2, 3, 4, 5], [[0xffffffff, 0x80000000, 3, 0x80000001]]*4096)]
    timings = [(0, 0, 1), (2, 0, 1), (0, 35, 1), (2, 35, 2)]
    for title, idx, tab in tests:
        for cfg in CONFIGS:
            for delay, stall, seed in timings:
                add(f"{title}_{cfg}_d{delay}_s{stall}_{seed}", cfg, len(idx), idx, tab,
                    delay=delay, stall=stall, seed=seed,
                    smoke=title in ("n0", "n1") and delay == 0 and stall == 0)
    for cfg in ("S4", "W4", "P4"):
        for rd in ("a1", "a2", "x0"):
            add(f"alias_{rd}_{cfg}", cfg, 3, [5, 8, 9], table, kw={"rd": rd},
                x10=0x77 if rd == "x0" else None)
        for title, kw, idx in (
            ("misaligned_index", {"ptr": P.IDX+2}, [3]),
            ("misaligned_table", {"table": P.TABLE+4}, [3]),
            ("misaligned_output", {"out": P.OUT+2}, [3]),
            ("index_bus_error", {"ptr": 0x20000}, [3]),
            ("feature_bus_error", {"table": 0x20000}, [3]),
            ("bad_node_id", {}, [4096]),
        ):
            add(f"{title}_{cfg}", cfg, len(idx), idx, table, kw=kw, error=1,
                sentinel=True, x10=0x77, normal=False,
                smoke=title == "misaligned_index" and cfg == "P4")
        add(f"output_bus_error_{cfg}", cfg, 1, [3], table, kw={"out": 0x20000},
            error=1, no_output=1, x10=0x77, normal=False)
        asm = P.custom(3).replace("ebreak", ".insn r 0x0b,3,0,a0,a1,a2\nebreak")
        add(f"back_to_back_{cfg}", cfg, 3, [2, 3, 2], table, asm=asm, normal=False)
        modified = [list(row) for row in table]
        modified[2][2] = 0x12345678
        asm = P.custom(3)
        prefix = f"li t0,{P.TABLE+16*2+8}\nli t1,0x12345678\nsw t1,0(t0)\n"
        add(f"store_visibility_{cfg}", cfg, 3, [2, 3, 2], modified, asm=prefix+asm,
            data=P.data_image(table, [2, 3, 2]), normal=False)
        for delay in (0, 2):
            add(f"reset_mid_reduce_{cfg}_d{delay}", cfg, 128, list(range(128)), table,
                delay=delay, reset=160, normal=False)
        # Invalid funct7 on redsum4: must error before executing it.
        asm = P.custom(1).replace(".insn r 0x0b,3,0,", ".insn r 0x0b,3,1,")
        add(f"reserved_encoding_{cfg}", cfg, 1, [3], table, asm=asm,
            error=1, sentinel=True, x10=0x77, normal=False)
    for seed in (101, 102, 103):
        table = make_table(seed)
        for pattern in datagen.PATTERNS:
            for n in (64, 256, 1024):
                idx = datagen.make_indices(pattern, n, seed)
                for cfg in CONFIGS:
                    for delay in (0, 2):
                        add(f"bench_{pattern}_{n}_{seed}_{cfg}_d{delay}", cfg, n, idx, table,
                            group="bench", delay=delay, seed=seed)
    for group in ("smoke", "tests", "bench", "bench_full", "all"):
        selected = select_cases(cases, group)
        with (BUILD / f"manifest_{group}.csv").open("w", newline="") as out:
            writer = csv.DictWriter(out, fieldnames=list(cases[0]))
            writer.writeheader()
            writer.writerows(selected)
    return cases


def select_cases(cases, group):
    if group == "all":
        return cases
    if group == "smoke":
        return [r for r in cases if r["smoke"]]
    if group == "bench_full":
        return [r for r in cases if r["group"] == "bench"]
    if group == "bench":
        return [r for r in cases if r["group"] == "bench" and r["seed"] == 101 and r["delay"] == 0
                and (r["n"] == 256 or (r["n"] == 1024 and
                     (r["name"].startswith("bench_hub_") or r["name"].startswith("bench_uniform_"))))]
    return [r for r in cases if r["group"] == group]


def build(cfg, delay):
    out = BUILD / f"{cfg}_d{delay}"
    out.mkdir(parents=True, exist_ok=True)
    if cfg == "A4":
        rtl = [ROOT / "baseline/rohit_13661534" / p
               for p in ("alu.sv", "register_file.sv", "control_unit.sv")]
        flags = ["-DORIGINAL_CPU"]
    else:
        rtl = [NEW / p for p in ("alu.sv", "register_file.sv", "control_unit.sv", "redsum_cache.sv")]
        lanes, parallel = CONFIGS[cfg]
        flags = [f"-GVECTOR_LANES={lanes}", f"-GPARALLEL_ACCUM={parallel}"]
    rtl += [NEW / "gnn_banked_memory.sv", ROOT / "vivado/gnn4_system_top.sv", ROOT / "sim/gnn4_tb.sv"]
    ver = shutil.which("verilator")
    if ver is None:
        raise RuntimeError("Install Verilator >=5 or use the Vivado xsim commands in docs/GNN4_EXTENSION.md.")
    cmd = [ver, "--binary", "--trace", "--timing", "-j", "2", "-Wno-fatal",
           "--top-module", "gnn4_tb", "-Mdir", str(out), f"-GREAD_DELAY={delay}"] + flags + list(map(str, rtl))
    p = subprocess.run(cmd, cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    (out / "build.log").write_text(p.stdout)
    if p.returncode:
        raise RuntimeError(p.stdout[-5000:])
    return out / "Vgnn4_tb"


def plusargs(row):
    args = {"MEM": BUILD / "cases" / row["hex"],
            **{f"E{k}": row[f"e{k}"] for k in range(4)},
            "EXPECT_X10": row["expect_x10"], "EXPECT_ERR": row["expect_err"],
            "STALL_PCT": row["stall"], "SEED": row["seed"]}
    if row["no_output_check"]:
        args["NO_OUTPUT_CHECK"] = 1
    if row["reset_at"] >= 0:
        args["RESET_AT"] = row["reset_at"]
    return args


def parse_result(text):
    lines = [line for line in text.splitlines() if line.startswith("RESULT ")]
    if len(lines) != 1:
        raise RuntimeError(text[-3000:])
    result = {}
    for word in lines[0].split()[1:]:
        k, value = word.split("=")
        result[k] = int(value, 16 if k == "x10" or k.startswith("lane") else 10)
    return result


def check_counts(case, result):
    ok = result["pass"] == 1
    if case["normal"]:
        n, cfg = case["n"], case["config"]
        ok &= result["idx_reads"] == n
        ok &= result["writes"] == 4
        ok &= result["wide_reads"] == (n if cfg in ("W4", "P4") else 0)
        ok &= result["feature_reads"] == (0 if cfg in ("W4", "P4") else 4*n)
        ok &= result["parallel_updates"] == (n if cfg == "P4" else 0)
    return bool(ok)


def summarize(rows, backend):
    bench = [r for r in rows if r["group"] == "bench" and r["delay"] == 0 and r["n"] == 1024]
    lines = ["# Four feature GNN reduction", "",
             f"Backend: {backend}. CPU plus the synthesizable four-bank memory.",
             f"Benchmark seeds present: {sorted({r['seed'] for r in rows if r['group'] == 'bench'})}.",
             "Cycle counts include setup, all four output-store responses and EBREAK.",
             "No cache. Neighbor processing remains sequential.", "",
             "| Pattern | A4 | S4 | W4 | P4 | S4/P4 | W4/P4 |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for pat in datagen.PATTERNS:
        sel = [r for r in bench if r["name"].startswith(f"bench_{pat}_")]
        if not sel:
            continue
        means = {}
        for c in CONFIGS:
            vals = [r["cycles"] for r in sel if r["config"] == c]
            if vals:
                means[c] = statistics.mean(vals)
        if len(means) == 4:
            a, s, w, p = (means[c] for c in CONFIGS)
            lines.append(f"| {pat} | {a:.0f} | {s:.0f} | {w:.0f} | {p:.0f} | {s/p:.2f} | {w/p:.2f} |")
    lines += ["", "A4: scalar software on the pinned original CPU. S4: custom instruction, four scalar feature reads.",
              "W4: native wide read, four serial accumulator cycles. P4: native wide read, simultaneous feature accumulation.",
              "W4/P4 isolates removing the four serial accumulator cycles with the wide-read path held constant.",
              "S4/P4 combines memory bandwidth, interface/control changes and arithmetic parallelism. Neither is a board throughput measurement."]
    (RESULTS / f"{backend}_summary.md").write_text("\n".join(lines)+"\n")


def source_hash():
    h = hashlib.sha256()
    for p in sorted([NEW / "control_unit.sv", NEW / "gnn_banked_memory.sv",
                     ROOT / "vivado/gnn4_system_top.sv", ROOT / "sim/gnn4_tb.sv",
                     ROOT / "sw/gnn4_programs.py", Path(__file__)]):
        h.update(str(p.relative_to(ROOT)).encode())
        h.update(p.read_bytes())
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=("smoke", "tests", "bench", "bench_full", "all"), default="smoke")
    ap.add_argument("--export", action="store_true", help="export only; no HDL simulator needed")
    ap.add_argument("--skip-build", action="store_true")
    a = ap.parse_args()
    cases = export_cases()
    selected = select_cases(cases, a.set)
    print(f"Exported {len(cases)} cases; selected {len(selected)} for {a.set}.")
    if a.export:
        return 0
    RESULTS.mkdir(parents=True, exist_ok=True)
    pairs = sorted({(r["config"], r["delay"]) for r in selected})
    exes = {}
    for cfg, delay in pairs:
        print(f"Building {cfg}, READ_DELAY={delay}", flush=True)
        exes[cfg, delay] = BUILD / f"{cfg}_d{delay}/Vgnn4_tb" if a.skip_build else build(cfg, delay)
    rows = []
    for c in selected:
        args = plusargs(c)
        p = subprocess.run([str(exes[c["config"], c["delay"]])] + [f"+{k}={v}" for k, v in args.items()],
                           text=True, capture_output=True, timeout=120)
        if p.returncode:
            raise RuntimeError(p.stdout[-2000:]+p.stderr[-2000:])
        r = parse_result(p.stdout)
        r["pass"] = int(check_counts(c, r))
        rows.append({**c, **r})
        print(("PASS " if r["pass"] else "FAIL ")+c["name"], flush=True)
    (RESULTS / f"verilator_{a.set}.json").write_text(json.dumps(
        dict(source_sha256=source_hash(), backend="Verilator plus synthesizable banked memory", results=rows), indent=2))
    failures = [r for r in rows if not r["pass"]]
    summarize(rows, "verilator")
    print(f"{len(rows)-len(failures)}/{len(rows)} pass.")
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())

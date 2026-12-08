#!/usr/bin/env python3
"""Self-checking regression: ISA subset, illegal instructions, redsum directed
tests, AXI backpressure/latency/error responses, reset. Exit code 1 on any
failure. Results: results/tests.json and results/tests_summary.txt.

Usage: python3 scripts/run_tests.py [--quick] [--variants orig,ext0,B,C16]
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sim  # noqa: E402
sys.path.insert(0, os.path.join(sim.ROOT, "sw"))
import rvasm  # noqa: E402
import tests as T  # noqa: E402

REDSUM_VARIANTS = ["B", "C16", "C32", "C64"]


def mem_configs(quick):
    cfgs = [("pg078ish", dict(sim.MEM_PRESETS["pg078ish"])),
            ("slow", dict(sim.MEM_PRESETS["slow"]))]
    seeds = [1] if quick else [1, 2, 3]
    for s in seeds:
        c = dict(sim.MEM_PRESETS["pg078ish"]); c.update({"STALL_PCT": 35, "SEED": s})
        cfgs.append((f"stall35_s{s}", c))
    return cfgs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--variants", default="orig,ext0,B,C16,C32,C64")
    a = ap.parse_args()
    variants = a.variants.split(",")
    work = os.path.join(sim.BUILD, "tests")
    os.makedirs(work, exist_ok=True)

    cases = [T.isa_regression(),
             T.illegal("illegal_jal", 0x0000006F, None),
             T.illegal("illegal_jalr", 0x00008067, None),
             T.illegal("illegal_ecall", 0x00000073, None),
             T.illegal("illegal_lbu", 0x0000C503, None),
             dict(T.illegal("redsum_on_baseline", 0x00C5950B, ["orig", "ext0"]), custom=True)]
    cases += T.redsum_tests()
    cases.append(T.reset_test())

    exes = {v: sim.build(v) for v in variants}
    results, fails = [], 0
    for t in cases:
        words, syms = rvasm.assemble(t["asm"])
        allow_ill = tuple(4 * i for i, w in enumerate(words) if rvasm.classify(w) is None) if t.get("allow_illegal") else ()
        used = rvasm.check_isa(words, allow_custom=t.get("custom", False), allow_illegal_at=allow_ill)
        image = {4 * i: w for i, w in enumerate(words)}
        image.update(t.get("data", {}))
        hexf = os.path.join(work, t["name"] + ".hex")
        rvasm.write_hex(hexf, image)
        expect = t.get("expect")
        if expect == "from_image":
            expect = T.resolve_expect(t, image)
        if t.get("variants"):
            vs = [v for v in variants if v in t["variants"]]
        elif t.get("custom"):
            vs = [v for v in variants if v in REDSUM_VARIANTS]
        else:
            vs = variants
        for v in vs:
            for mname, mcfg in mem_configs(a.quick):
                plus = {"MEM": hexf, **mcfg, **t.get("plus", {})}
                if expect is not None:
                    plus["EXPECT"] = f"{expect:x}"
                if "expect_x10" in t:
                    plus["EXPECT_X10"] = f"{t['expect_x10']:x}"
                plus["EXPECT_ERR"] = str(t.get("expect_err", 0))
                r = sim.run(exes[v], plus)
                ok = r.get("pass") == 1
                if t.get("reset_in_states"):   # the reset must really hit the intended phase
                    ok = ok and r.get("reset_state") in t["reset_in_states"]
                fails += not ok
                results.append({"test": t["name"], "variant": v, "mem": mname, "pass": ok,
                                "cycles": r.get("cycles"), "error": r.get("error"), "reset_state": r.get("reset_state"),
                                "x10": r.get("x10"), "expect": expect,
                                "cache_hits": r.get("cache_hits"), "cache_misses": r.get("cache_misses"),
                                "tb_errors": r.get("tb_errors", r.get("raw"))})
                print(f"{'PASS' if ok else 'FAIL'} {t['name']:<32} {v:<5} {mname:<11} "
                      f"cyc={r.get('cycles')} err={r.get('error')} x10={r.get('x10', 0):#010x}"
                      + ("" if ok else f"  {r.get('tb_errors', r.get('raw'))}"))
    out = os.path.join(sim.ROOT, "results")
    os.makedirs(out, exist_ok=True)
    meta = {"commit": sim.git_rev(), "quick": a.quick, "variants": variants,
            "memory_model": "behavioral axi_lite_mem_model (NOT Vivado IP)"}
    json.dump({"meta": meta, "results": results}, open(os.path.join(out, "tests.json"), "w"), indent=1)
    n = len(results)
    summary = f"{n - fails}/{n} test runs passed ({len(cases)} tests x variants x memory configs), commit {meta['commit']}\n"
    open(os.path.join(out, "tests_summary.txt"), "w").write(summary)
    print(summary)
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()

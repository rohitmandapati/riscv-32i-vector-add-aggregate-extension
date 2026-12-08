"""Build and run the Verilator simulation (RTL CPU + behavioral AXI4-Lite
memory model). Used by run_tests.py and run_bench.py.

Variants:
  orig  : Rohit's original RTL, pinned verbatim in baseline/rohit_13661534/
          (from commit 13661534; SHA-256 verified before every build);
          parameterless.
  ext0  : modified control_unit with REDSUM_EN=0 (extension disabled)
  B     : REDSUM_EN=1, CACHE_ENTRIES=0
  C16/C32/C64 : REDSUM_EN=1, CACHE_ENTRIES=16/32/64
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "sw"))

RTL = os.path.join(ROOT, "riscv-extension.srcs", "sources_1", "new")
SIM = os.path.join(ROOT, "sim")
# GNU Make (used by Verilator) cannot build in a directory whose path contains
# a space, so builds go to SIM_BUILD_DIR or, if ROOT has a space, ~/.cache.
BUILD = os.environ.get("SIM_BUILD_DIR") or (
    os.path.expanduser("~/.cache/cs391r1-redsum-build") if " " in ROOT else os.path.join(ROOT, "build"))
BASELINE_COMMIT = "13661534c07d7f5024de041573a3130f5471b047"
BASELINE_DIR = os.path.join(ROOT, "baseline", "rohit_13661534")

VARIANTS = {
    "orig": None,
    "ext0": {"REDSUM_EN": 0, "CACHE_ENTRIES": 0},
    "B":    {"REDSUM_EN": 1, "CACHE_ENTRIES": 0},
    "C16":  {"REDSUM_EN": 1, "CACHE_ENTRIES": 16},
    "C32":  {"REDSUM_EN": 1, "CACHE_ENTRIES": 32},
    "C64":  {"REDSUM_EN": 1, "CACHE_ENTRIES": 64},
}

# Memory timing presets (identical for A, B and C within one preset)
MEM_PRESETS = {
    # PG078 Fig. 3-3 reading: ARREADY high while idle, RVALID the cycle after
    # the AR handshake. Approximation of the IP, NOT a Vivado measurement.
    "pg078ish": {"AR_LAT": 0, "R_LAT": 0, "AW_LAT": 0, "B_LAT": 1},
    # slower memory sensitivity point
    "slow":     {"AR_LAT": 1, "R_LAT": 2, "AW_LAT": 1, "B_LAT": 2},
}


def git_rev():
    """Commit id of the sources: from git if this is a checkout, otherwise
    from SOURCE_VERSION (filled in by `git archive` via export-subst)."""
    if not os.path.isdir(os.path.join(ROOT, ".git")):
        try:
            v = open(os.path.join(ROOT, "SOURCE_VERSION")).read().strip()
            if v and not v.startswith("$Format"):
                return v[:7] + "-archive"
        except OSError:
            pass
        return "unknown"
    try:
        rev = subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"],
                             capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", ROOT, "status", "--porcelain", "--",
                                "riscv-extension.srcs", "sim", "sw", "scripts", "baseline"],
                               capture_output=True, text=True).stdout.strip()
        return rev + ("-dirty" if dirty else "")
    except Exception:
        return "unknown"


def build(variant, trace=True, quiet=True):
    out = os.path.join(BUILD, variant)
    exe = os.path.join(out, "Vtb_top")
    if variant == "orig":
        import verify_baseline
        if not verify_baseline.check_sha256(verbose=False):
            raise RuntimeError("baseline/rohit_13661534 does not match SHA256SUMS")
        rtl = [os.path.join(BASELINE_DIR, f) for f in ("alu.sv", "register_file.sv", "control_unit.sv")]
        defs = ["-DORIGINAL_CPU"]
    else:
        rtl = [os.path.join(RTL, f) for f in ("alu.sv", "register_file.sv", "redsum_cache.sv", "control_unit.sv")]
        defs = [f"-G{k}={v}" for k, v in VARIANTS[variant].items()]
    srcs = rtl + [os.path.join(SIM, "axi_lite_mem_model.sv"), os.path.join(SIM, "tb_top.sv")]
    # relative paths: Verilator's generated Makefile cannot handle spaces
    rel = lambda p: os.path.relpath(p, ROOT) if p.startswith(ROOT) else p
    cmd = ["verilator", "--binary", "--timing", "-j", "0", "--top-module", "tb_top",
           "-Wno-fatal", "-Wno-lint", "-Wno-style", "-Mdir", rel(out), "-o", "Vtb_top"] + defs + [rel(x) for x in srcs]
    if trace:
        cmd.insert(1, "--trace")
    r = subprocess.run(cmd, capture_output=quiet, text=True, cwd=ROOT)
    if r.returncode != 0:
        if quiet:
            print(r.stdout[-4000:], r.stderr[-4000:])
        raise RuntimeError(f"verilator build failed for {variant}")
    return exe


RESULT_RE = re.compile(r"^RESULT (.*)$", re.M)


def run(exe, plusargs, timeout=600):
    args = [exe] + [f"+{k}={v}" if v is not None else f"+{k}" for k, v in plusargs.items()]
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    m = RESULT_RE.search(p.stdout)
    if not m:
        return {"pass": 0, "raw": p.stdout[-2000:] + p.stderr[-2000:]}
    d = {}
    for kv in m.group(1).split():
        k, v = kv.split("=", 1)
        try:
            d[k] = int(v, 16) if k in ("x10", "mem_result", "pc") else int(v)
        except ValueError:
            d[k] = v
    d["tb_errors"] = [l for l in p.stdout.splitlines() if l.startswith("TBERROR")]
    return d

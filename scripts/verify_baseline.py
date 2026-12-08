#!/usr/bin/env python3
"""Verify the pinned original-baseline RTL (baseline/rohit_13661534/).
1. SHA-256 of each file must match SHA256SUMS (works without git).
2. If run in a git checkout that contains the source commit, each file's git
   blob id must equal the blob in that commit.
Exit 1 on any mismatch."""
import hashlib
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.join(ROOT, "baseline", "rohit_13661534")
COMMIT = "13661534c07d7f5024de041573a3130f5471b047"
FILES = ("alu.sv", "register_file.sv", "control_unit.sv")


def check_sha256(verbose=True):
    sums = {}
    for line in open(os.path.join(BASE, "SHA256SUMS")):
        h, name = line.split()
        sums[name] = h
    ok = True
    for f in FILES:
        h = hashlib.sha256(open(os.path.join(BASE, f), "rb").read()).hexdigest()
        good = sums.get(f) == h
        ok &= good
        if verbose:
            print(f"sha256 {'OK ' if good else 'BAD'} {f} {h}")
    return ok


def check_git():
    try:
        subprocess.run(["git", "-C", ROOT, "cat-file", "-e", COMMIT], check=True, capture_output=True)
    except Exception:
        print(f"git: commit {COMMIT[:8]} not available here (e.g. extracted ZIP) -> blob check skipped")
        return True
    ok = True
    for f in FILES:
        want = subprocess.run(["git", "-C", ROOT, "rev-parse", f"{COMMIT}:riscv-extension.srcs/sources_1/new/{f}"],
                              capture_output=True, text=True, check=True).stdout.strip()
        got = subprocess.run(["git", "hash-object", os.path.join(BASE, f)],
                             capture_output=True, text=True, check=True).stdout.strip()
        good = want == got
        ok &= good
        print(f"git blob {'OK ' if good else 'BAD'} {f} {got} (commit {COMMIT[:8]}: {want})")
    return ok


if __name__ == "__main__":
    sys.exit(0 if (check_sha256() & check_git()) else 1)

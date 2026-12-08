#!/usr/bin/env bash
# Build the submission ZIP from HEAD with `git archive`, extract it into an
# EMPTY directory (no .git, no build cache, fresh SIM_BUILD_DIR) and run the
# documented commands there. Compares the regenerated benchmark numbers with
# the committed results/bench.csv (ignoring the commit column).
#   bash scripts/verify_zip.sh [workdir]    (workdir must not contain spaces)
# Exit status non-zero on any failure.
set -euo pipefail
repo=$(git -C "$(dirname "$0")/.." rev-parse --show-toplevel)
work=${1:-$(mktemp -d /tmp/cs391zip.XXXXXX)}
case "$work" in *" "*) echo "workdir must not contain spaces"; exit 2;; esac
rm -rf "$work"; mkdir -p "$work"
head=$(git -C "$repo" rev-parse HEAD)
git -C "$repo" archive --format=zip --prefix=cs391r1_redsum/ -o "$work/cs391r1_final_src.zip" HEAD
( cd "$work" && unzip -q cs391r1_final_src.zip )
src="$work/cs391r1_redsum"
echo "ZIP: $work/cs391r1_final_src.zip ($(du -h "$work/cs391r1_final_src.zip" | cut -f1)), HEAD $head"
echo "SOURCE_VERSION in ZIP: $(cat "$src/SOURCE_VERSION")"
[ "$(cat "$src/SOURCE_VERSION")" = "$head" ] || { echo "SOURCE_VERSION mismatch"; exit 1; }
[ ! -e "$src/.git" ] && [ ! -e "$src/build" ] || { echo "ZIP contains .git or build/"; exit 1; }
cp "$src/results/bench.csv" "$work/bench_committed.csv"
export SIM_BUILD_DIR="$work/simbuild"
cd "$src"
python3 scripts/verify_baseline.py
python3 scripts/run_tests.py > "$work/tests.log"; tail -1 "$work/tests.log" | sed '/^$/d'; cat results/tests_summary.txt
python3 scripts/run_bench.py
python3 scripts/analyze.py > /dev/null
python3 scripts/audit_measurements.py | tail -1
python3 scripts/check_ip_tb_logic.py | tail -3
python3 - "$work/bench_committed.csv" results/bench.csv <<'PY'
import csv, sys
k = lambda r: (r['mem'], r['program'], r['variant'], r['pattern'], r['n'], r['seed'])
strip = lambda r: {f: v for f, v in r.items() if f != 'commit'}
a = {k(r): strip(r) for r in csv.DictReader(open(sys.argv[1]))}
b = {k(r): strip(r) for r in csv.DictReader(open(sys.argv[2]))}
d = [x for x in a if a[x] != b.get(x)]
print(f"bench rows: committed {len(a)}, regenerated-from-ZIP {len(b)}, differing (ignoring commit) {len(d)}")
sys.exit(1 if d or len(a) != len(b) else 0)
PY
echo "ZIP REPRODUCTION OK"

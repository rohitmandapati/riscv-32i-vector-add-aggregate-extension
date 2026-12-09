#!/usr/bin/env bash
# Real-IP xsim runs (AMD axi_bram_ctrl_0) for the cache sizes not yet covered.
# Run on the BU lab machine, from the extracted source tree, after
# `source <Vivado 2025.1>/settings64.sh`:
#
#   bash vivado/run_ip_cache_sizes.sh            # c3264: C32 + C64, the same 8
#                                                # seed-101 cases as C16 (16 runs)
#   bash vivado/run_ip_cache_sizes.sh full1024   # optional: N=1024, 5 patterns,
#                                                # seeds 101-103, all 5 configs,
#                                                # minus cases already run (65 runs)
#
# Does NOT run smoke/bench (orig, B, C16) again. Same testbench, memory images,
# measurement window and pass criterion as the C16 runs (vivado/run_ip_sim.tcl).
# Before Vivado starts it checks: Vivado 2025.1, no space in the path, no
# earlier output of this set (never overwritten), and the SHA-256 of every
# input (RTL, baseline, testbench, IP .xci, case list, memory images) against
# vivado/cases/<set>.inputs.sha256. Afterwards it checks that every file that
# existed before under results/ and every *.wdb / *.result under build_vivado/
# is byte-identical. Exit status: 0 all cases passed and nothing changed,
# 1 a case failed, 2 a precondition failed, 3 an existing file changed.
set -uo pipefail
cd "$(dirname "$0")/.."
set_name=${1:-c3264}
case "$set_name" in c3264|full1024) ;; *) echo "usage: $0 [c3264|full1024]"; exit 2;; esac
command -v vivado >/dev/null || { echo "vivado not on PATH: source <Vivado 2025.1>/settings64.sh"; exit 2; }
case "$PWD" in *" "*) echo "path contains a space (breaks xsim plusargs): extract elsewhere"; exit 2;; esac
ver=$(vivado -version 2>/dev/null | head -1)
echo "Using: $ver"
case "$ver" in *v2025.1*) ;; *) echo "ERROR: the C16 runs used Vivado 2025.1; refusing to mix tool versions"; exit 2;; esac
out=results/vivado
for f in "$out/ip_$set_name.csv" "$out/ip_$set_name.log" "$out/ip_${set_name}_raw.txt" "$out/ip_$set_name.SOURCE_VERSION" "build_vivado/$set_name"; do
    [ -e "$f" ] && { echo "ERROR: $f already exists; this script never overwrites earlier results. Move it away first."; exit 2; }
done
echo "--- input checksums (vivado/cases/$set_name.inputs.sha256)"
sha256sum --quiet -c "vivado/cases/$set_name.inputs.sha256" || { echo "ERROR: inputs differ from the prepared ones"; exit 2; }
echo "    all $(wc -l < "vivado/cases/$set_name.inputs.sha256") inputs match"
mkdir -p "$out"
snap() { { find results -type f; find build_vivado \( -name '*.wdb' -o -name '*.result' \) -type f 2>/dev/null; } \
         | grep -v -e "^build_vivado/$set_name/" -e "^$out/ip_${set_name}[._]" | tr '\n' '\0' | xargs -0 sha256sum | LC_ALL=C sort; }
before=$(mktemp); snap > "$before"
echo "--- protecting $(wc -l < "$before") existing result/waveform files"
echo "=== ip_$set_name ($(date))"
vivado -mode batch -nojournal -log "$out/ip_$set_name.log" -source vivado/run_ip_sim.tcl -tclargs "$set_name"
rc=$?
echo "=== ip_$set_name vivado exit $rc ($(date))"
{ cat SOURCE_VERSION 2>/dev/null; echo "vivado: $ver"; echo "inputs: vivado/cases/$set_name.inputs.sha256 verified"; } > "$out/ip_$set_name.SOURCE_VERSION"
grep -c "^WARNING" "$out/ip_$set_name.log" | sed "s/^/    warnings: /"
grep "^CRITICAL WARNING\|^ERROR" "$out/ip_$set_name.log" | sort | uniq -c | head -20
after=$(mktemp); snap > "$after"
changed=$(comm -23 "$before" "$after")
if [ -n "$changed" ]; then echo "ERROR: these existing files changed or disappeared:"; echo "$changed"; exit 3; fi
echo "--- all $(wc -l < "$before") pre-existing result/waveform files unchanged"
# one archive to copy back (results + per-case RESULT files; waveform databases separately)
tar czf "ip_${set_name}_results.tar.gz" "$out"/ip_"$set_name".csv "$out"/ip_"$set_name".log "$out"/ip_"${set_name}"_raw.txt \
    "$out"/ip_"$set_name".SOURCE_VERSION $(ls build_vivado/"$set_name"/*.result 2>/dev/null)
[ -d "build_vivado/$set_name/wdb" ] && tar czf "ip_${set_name}_wdb.tar.gz" "build_vivado/$set_name/wdb"
echo "--- copy back: $PWD/ip_${set_name}_results.tar.gz (and ip_${set_name}_wdb.tar.gz)"
[ $rc -eq 0 ] && echo "ALL ip_$set_name CASES PASSED"
exit $rc

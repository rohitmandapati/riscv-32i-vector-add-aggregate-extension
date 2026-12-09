#!/usr/bin/env bash
# Import a real-IP results archive made by vivado/run_ip_cache_sizes.sh on the
# lab machine:   bash scripts/import_ip_results.sh <path>/ip_c3264_results.tar.gz
# Extracts into a fresh temporary directory, accepts only the expected file
# names, never overwrites an existing file, copies the four results/vivado
# files in unchanged (the per-case .result files stay in the archive), then
# runs scripts/analyze_vivado.py.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
arc=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
set_name=$(basename "$arc" | sed -E -n 's/^ip_(c3264|full1024)_results\.tar\.gz$/\1/p')
[ -n "$set_name" ] || { echo "expected ip_c3264_results.tar.gz or ip_full1024_results.tar.gz"; exit 2; }
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
tar xzf "$arc" -C "$tmp"
unexpected=$(cd "$tmp" && find . -type f | sed 's|^\./||' | grep -v -E "^results/vivado/ip_${set_name}(\.csv|\.log|_raw\.txt|\.SOURCE_VERSION)$|^build_vivado/${set_name}/[A-Za-z0-9_]+\.result$" || true)
[ -z "$unexpected" ] || { echo "unexpected files in archive:"; echo "$unexpected"; exit 2; }
for f in csv log SOURCE_VERSION; do
    [ -f "$tmp/results/vivado/ip_${set_name}.$f" ] || { echo "missing ip_${set_name}.$f"; exit 2; }
done
for f in "ip_${set_name}.csv" "ip_${set_name}.log" "ip_${set_name}_raw.txt" "ip_${set_name}.SOURCE_VERSION"; do
    [ -e "$root/results/vivado/$f" ] && { echo "results/vivado/$f already exists; not overwriting"; exit 2; }
done
for f in "ip_${set_name}.csv" "ip_${set_name}.log" "ip_${set_name}_raw.txt" "ip_${set_name}.SOURCE_VERSION"; do
    cp -p "$tmp/results/vivado/$f" "$root/results/vivado/$f"
    shasum -a 256 "$root/results/vivado/$f" | sed "s|$root/||"
done
echo "imported; measured source: $(head -1 "$root/results/vivado/ip_${set_name}.SOURCE_VERSION")"
python3 "$root/scripts/analyze_vivado.py"

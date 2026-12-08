#!/usr/bin/env bash
# One-shot Vivado validation for a BU lab machine. Run from the extracted
# source tree after `source <Vivado>/settings64.sh`:
#     bash vivado/run_all_vivado.sh            # smoke, bench, CPU OOC, full system
#     bash vivado/run_all_vivado.sh smoke      # only the real-IP smoke test
# Stops at the first failing stage (non-zero exit). Logs: results/vivado/*.log
set -uo pipefail
cd "$(dirname "$0")/.."
command -v vivado >/dev/null || { echo "vivado not on PATH: source <Vivado 2025.1>/settings64.sh"; exit 2; }
case "$PWD" in *" "*) echo "path contains a space (breaks xsim plusargs): extract the ZIP elsewhere"; exit 2;; esac
ver=$(vivado -version 2>/dev/null | head -1)
echo "Using: $ver"
case "$ver" in *v2025.1*) ;; *) echo "WARNING: the committed IP (.xci) was made with Vivado 2025.1; an older Vivado may lock it." ;; esac
mkdir -p results/vivado
run() {  # name, args...
    local name=$1; shift
    echo "=== $name ($(date))"
    vivado -mode batch -nojournal -log "results/vivado/$name.log" "$@"
    local rc=$?
    echo "=== $name exit $rc"
    grep -c "^WARNING" "results/vivado/$name.log" | sed "s/^/    warnings: /"
    grep "^CRITICAL WARNING\|^ERROR" "results/vivado/$name.log" | sort | uniq -c | head -20
    return $rc
}
run ip_smoke -source vivado/run_ip_sim.tcl -tclargs smoke || exit 1
[ "${1:-all}" = smoke ] && exit 0
run ip_bench -source vivado/run_ip_sim.tcl -tclargs bench || exit 1
run synth_ooc -source vivado/synth_ooc.tcl || exit 1
run synth_system -source vivado/synth_system.tcl -tclargs "${SYSTEM_CFGS:-core}" || exit 1
echo "ALL VIVADO STAGES PASSED"

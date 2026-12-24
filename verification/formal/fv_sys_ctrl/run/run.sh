#!/usr/bin/env bash
# run.sh: run the sys_ctrl formal job (inside pe-verif).
#   verification/formal/fv_sys_ctrl/run/run.sh          all tasks (prove, prove_no_sc, bmc, cover, cover_long)
#   verification/formal/fv_sys_ctrl/run/run.sh prove    one task
# Results in run/: fv_sys_ctrl_<task>/ (status, logfile.txt, engine_0/trace.vcd)
# and fv_sys_ctrl[_<task>].log. A failing property goes to ../issues/ (see README there).
set -euo pipefail
cd "$(dirname "$0")"                       # sby resolves [files] against cwd
task="${1:-}"
sby -f --prefix fv_sys_ctrl ../src/fv_sys_ctrl.sby ${task} 2>&1 \
  | tee "fv_sys_ctrl${task:+_$task}.log"

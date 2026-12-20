#!/usr/bin/env bash
# run.sh: run the subcore formal job (inside pe-verif).
#   verification/formal/fv_subcore/run/run.sh                all tasks
#   verification/formal/fv_subcore/run/run.sh prove_m        one task
#   verification/formal/fv_subcore/run/run.sh bmc_m bmc_p    several tasks
# Tasks: prove_m prove_p bmc_m bmc_p cover_m cover_p
# Split (smaller runs): prove_{m,p}_{a,b,c} prove_p_a{1,2,3} cover_{m,p}_{a,b}
# (_m = IS_MASTER 1, _p = IS_MASTER 0; see ../src/fv_subcore.sby).
# Results in run/: fv_subcore_<task>/ (status, logfile.txt, engine_0/trace*.vcd)
# and fv_subcore[_<tasks>].log. A failing property goes to ../issues/ (see README there).
set -euo pipefail
cd "$(dirname "$0")"                       # sby resolves [files] against cwd
tasks="$*"
sby -f --prefix fv_subcore ../src/fv_subcore.sby ${tasks} 2>&1 \
  | tee "fv_subcore${tasks:+_${tasks// /_}}.log"

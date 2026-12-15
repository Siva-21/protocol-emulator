#!/usr/bin/env bash
# run.sh: run the pin_layer formal job (inside pe-verif).
#   verification/formal/fv_pin_layer/run/run.sh              all tasks
#   verification/formal/fv_pin_layer/run/run.sh prove        one task
#   verification/formal/fv_pin_layer/run/run.sh bmc cover    several tasks
# Tasks: prove prove_no_oc bmc cover (see ../src/fv_pin_layer.sby).
# Results in run/: fv_pin_layer_<task>/ (status, logfile.txt, engine_0/trace*.vcd)
# and fv_pin_layer[_<tasks>].log. A failing property goes to ../issues/ (see README there).
set -euo pipefail
cd "$(dirname "$0")"                       # sby resolves [files] against cwd
tasks="$*"
sby -f --prefix fv_pin_layer ../src/fv_pin_layer.sby ${tasks} 2>&1 \
  | tee "fv_pin_layer${tasks:+_${tasks// /_}}.log"

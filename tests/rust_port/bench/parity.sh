#!/bin/bash
# Phase 3 bench parity, one task at a time: for each task, wait until no inference run of any
# session is active, run the Python host (recorder = baseline + recording), then the Rust host.
# Interleaving keeps Ollama's state and the machine load comparable for both hosts, and leaves a
# gap for other sessions between tasks. Launch as `bash tests/rust_port/bench/parity.sh <model>`
# (a script file, so this shell's own command line never matches the wait pattern; LEARNINGS
# 2026-10-25 "A wait loop must not find itself").
set -u
cd "$(dirname "$0")/../../.."
MODEL="${1:?model tag}"
TASKS="${2:-hw-can-dbc-decode-node hw-cobs-rust hw-modbus-rtu-rust hw-sensor-frames-python ml-kmeans-python ml-logreg-rust sw-csv-group-report-rust sw-kv-http-node sw-markdown-html-rust sys-hexdump-rust sys-macho-inspect-rust sys-page-replacement-rust sys-ustar-writer-rust sys-wordfreq-threads-rust u05-python-mlp-circle}"
PY=/opt/homebrew/bin/python3
LOG=output/rust-migration/parity-$(date +%Y%m%d-%H%M%S)-${MODEL//[:\/]/_}.log
mkdir -p output/rust-migration
busy() {
  # Interpreter-path match: an inference run of any session (bench, evaluations, our wrappers, and
  # main's bench/tools/earendel_bridge.py serve, which runs Heavy without bench/run.py).
  pgrep -f '^/opt/homebrew.*(bench/run\.py|developer_evaluation\.py|review_evaluation\.py|earendel_bridge\.py)' >/dev/null
}
wait_free() {
  # PARITY_QUIET_MIN: quiet minutes required before each run (default 3; 1 when Rust holds GPU priority).
  local quiet=0
  while [ "$quiet" -lt "${PARITY_QUIET_MIN:-3}" ]; do
    if busy; then quiet=0; else quiet=$((quiet + 1)); fi
    sleep 60
  done
}
for task in $TASKS; do
  echo "$(date '+%F %T') wait $task" >> "$LOG"
  wait_free
  echo "$(date '+%F %T') python $task" >> "$LOG"
  $PY -B tests/rust_port/recorder/record.py --marker bench/run.py --task "$task" --model "$MODEL" --loop tool >> "$LOG" 2>&1
  echo "$(date '+%F %T') python $task exit $?" >> "$LOG"
  wait_free
  echo "$(date '+%F %T') rust $task" >> "$LOG"
  $PY -B tests/rust_port/bench/run_rust.py --marker bench/run.py --task "$task" --model "$MODEL" --loop tool --offline >> "$LOG" 2>&1
  echo "$(date '+%F %T') rust $task exit $?" >> "$LOG"
done
echo "$(date '+%F %T') done" >> "$LOG"

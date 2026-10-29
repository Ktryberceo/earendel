#!/bin/bash
# Review benchmark parity on the GPU (docs/rust-migration/bench/review-plan.md), only in quiet gaps.
#
#   bash tests/rust_port/review_bench/run.sh [model] [output]
#
# Stage A: every item, repeats 1 and 2 on both hosts (Python reviewer, Rust reviewer). Stage B:
# items whose verdicts disagree get repeats 3..5 on both hosts. Then analyze.py writes the verdict.
# Before each item block it waits until no inference run of any session has been seen for three
# minutes (the same wait as tests/rust_port/bench/parity.sh), and re-checks before every review,
# so other sessions get a gap every ~15 minutes. Host order alternates per item and repeat, so
# drift of the engine or the machine load does not favour one host. Rerunning with the same output
# resumes: finished reviews are kept (review_evaluation skips existing item files).
# Launch as a script file, so this shell's command line never matches the wait pattern (LEARNINGS
# 2026-10-25 "A wait loop must not find itself"); the harness carries `--marker review_evaluation.py`
# and runs on /opt/homebrew's python3, so every other session's wait sees it as an inference run.
set -u
cd "$(dirname "$0")/../../.."
MODEL="${1:-qwen3.6:35b-coding}"
OUT="${2:-output/rust-migration/review-bench/${MODEL//[:\/]/_}}"
REPEATS=2
MAX_REPEATS=5
PY=/opt/homebrew/bin/python3
LOG="$OUT/run-$(date +%Y%m%d-%H%M%S).log"
mkdir -p "$OUT"
busy() {
  # Interpreter-path match: an inference run of any session (bench, evaluations, our wrappers,
  # the main session's `bench/tools/earendel_bridge.py serve` on Heavy).
  pgrep -f '^/opt/homebrew.*(bench/run\.py|developer_evaluation\.py|review_evaluation\.py|earendel_bridge\.py)' >/dev/null
}
wait_free() {
  local quiet=0
  while [ "$quiet" -lt 3 ]; do
    if busy; then quiet=0; else quiet=$((quiet + 1)); fi
    sleep 60
  done
}
review() {  # host repeat project
  while busy; do wait_free; done
  echo "$(date '+%F %T') $1 r$2 $3" >> "$LOG"
  $PY -B tests/rust_port/review_bench/run_rust_review.py --marker review_evaluation.py --host "$1" \
    --model "$MODEL" --reviewer v2 --output "$OUT" --repeat "$2" --only "$3" >> "$LOG" 2>&1
  echo "$(date '+%F %T') $1 r$2 exit $?" >> "$LOG"
}
pair() {  # repeat project index
  if [ $((($1 + $3) % 2)) -eq 0 ]; then review python "$1" "$2"; review rust "$1" "$2"
  else review rust "$1" "$2"; review python "$1" "$2"; fi
}
(cd host && cargo build --release -p earendel-core-bridge) >> "$LOG" 2>&1 || { echo "bridge build failed" >> "$LOG"; exit 1; }
export EARENDEL_CORE_BRIDGE="$PWD/host/target/release/earendel-core-bridge"
ITEMS=$($PY -c "import json; print('\n'.join(i['project'] for i in json.load(open('tests/review-benchmark/labels.json'))['items']))")
for repeat in $(seq 1 $REPEATS); do
  index=0
  for project in $ITEMS; do
    echo "$(date '+%F %T') wait r$repeat $project" >> "$LOG"
    wait_free
    pair "$repeat" "$project" "$index"
    index=$((index + 1))
  done
done
for repeat in $(seq $((REPEATS + 1)) $MAX_REPEATS); do
  DISPUTED=$($PY -B tests/rust_port/review_bench/analyze.py "$OUT" --disputed)
  [ -z "$DISPUTED" ] && break
  index=0
  for project in $DISPUTED; do
    echo "$(date '+%F %T') wait r$repeat (disputed) $project" >> "$LOG"
    wait_free
    pair "$repeat" "$project" "$index"
    index=$((index + 1))
  done
done
$PY -B tests/rust_port/review_bench/analyze.py "$OUT" > "$OUT/analysis.json"
echo "$(date '+%F %T') done: analyze exit $? ($OUT/analysis.json)" >> "$LOG"

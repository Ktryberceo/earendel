#!/bin/bash
# bench/leaderboards/run_pilot.sh <dist-dir> <code-commit>: the Aider polyglot pilot of
# docs/leaderboards.md §6 on this Mac. Qwen3.6 35B-A3B Q8_0 + MTP at 262144, memory_mode one, the
# exercises in <primary>/output/leaderboards/pilot-keywords.txt, a 3-hour budget. The GPU lock is
# held for the whole model phase; model-engine.json is backed up and restored byte for byte; the app
# it opened is quit and its own grader container removed. Evidence: <primary>/output/leaderboards/.
set -uo pipefail
DIST=$1; COMMIT=$2
WT=$(cd "$(dirname "$0")/../.." && pwd)
P=$(cd "$(git -C "$WT" rev-parse --path-format=absolute --git-common-dir)/.." && pwd)
L=$P/output/leaderboards
SUP="$HOME/Library/Application Support/Earendel"
LOCK=$P/output/gpu.lock
STAMP=$(date +%Y%m%d-%H%M%S)
LOG=$L/pilot-$STAMP.log
exec > >(tee -a "$LOG") 2>&1
echo "pilot $STAMP dist=$DIST commit=$COMMIT adapter=$(git -C "$WT" rev-parse --short HEAD)"

# 1. Nothing of Earendel or llama.cpp running.
if pgrep -fl 'llama-server'; then echo "REFUSED: llama-server running"; exit 2; fi
if pgrep -f 'Earendel.app/Contents/(MacOS|Resources/earendel-)' >/dev/null; then echo "REFUSED: an Earendel app is running"; exit 2; fi
[ -d "$DIST/Earendel.app" ] || { echo "REFUSED: no $DIST/Earendel.app"; exit 2; }

# 2. CPU-only preparation before the lock: the runner from the build's commit, the grader image.
SRC=$L/runner-src
[ -d "$SRC" ] || git -C "$P" worktree add --detach "$SRC" "$COMMIT" || exit 2
git -C "$SRC" checkout -q --detach "$COMMIT" || exit 2
(cd "$SRC/host" && cargo build --release --locked -p earendel-job --bin earendel-job-runner -p earendel-data --bin earendel-migrate) || { echo "runner build failed"; exit 2; }
RUNNER=$SRC/host/target/release/earendel-job-runner
docker image inspect aider-benchmark >/dev/null 2>&1 || (cd "$L/aider" && docker build --file benchmark/Dockerfile -t aider-benchmark .) || { echo "grader image build failed"; exit 2; }
RUNS=$L/runs; mkdir -p "$RUNS"
docker rm -f aider-bench >/dev/null 2>&1
docker run -d --name aider-bench -e AIDER_DOCKER=1 -v "$RUNS:$RUNS" aider-benchmark sleep infinity >/dev/null || exit 2

# 3. Lock, settings, app.
mkdir "$LOCK" || { echo "REFUSED: GPU lock held: $(cat "$LOCK"/owner 2>/dev/null)"; docker rm -f aider-bench >/dev/null; exit 2; }
echo "classifiche-pubbliche, Aider polyglot pilot, started $(date), pid $$" > "$LOCK/owner"
# The Mac's load beside the times: other sessions may compile (nice 15) during the run.
(while true; do echo "$(date +%H:%M:%S) $(sysctl -n vm.loadavg) $(pgrep -fl 'cargo|rustc' | grep -c .)"; sleep 60; done) > "$L/pilot-$STAMP-load.txt" 2>&1 &
LOADPID=$!
cleanup() {
  kill "$LOADPID" 2>/dev/null
  osascript -e 'tell application id "com.formray.earendel" to quit' 2>/dev/null
  for i in $(seq 1 60); do pgrep -f 'Earendel.app/Contents/(MacOS|Resources/earendel-)|llama-server( |$)' >/dev/null || break; sleep 2; done
  cp -p "$L/model-engine.json.before-$STAMP" "$SUP/model-engine.json" && cmp -s "$L/model-engine.json.before-$STAMP" "$SUP/model-engine.json" && echo "model-engine.json restored"
  pgrep -fl 'Earendel.app/Contents/(MacOS|Resources/earendel-)|llama-server( |$)' && echo "STILL RUNNING" || echo "nothing left running"
  docker rm -f aider-bench >/dev/null 2>&1 && echo "grader container removed"
  rm -rf "$LOCK" && echo "GPU lock released"
}
trap cleanup EXIT
cp -p "$SUP/model-engine.json" "$L/model-engine.json.before-$STAMP"
/opt/homebrew/bin/python3 -I - "$SUP/model-engine.json" <<'PY'
import json, sys
p = sys.argv[1]; v = json.load(open(p))
v.setdefault("roles", {})["heavy"] = {"gguf": "/Volumes/M2 990 PRO/Earendel-bench-2026-11-24/offers/ollama--qwen3.6/qwen3.6-35b-a3b-mtp-q8_0.gguf", "mtp": True}
v["ctx"] = {"qwen3.6:35b-coding": 262144}
v["memory_mode"] = "one"
json.dump(v, open(p, "w"), indent=2)
PY
cp -p "$SUP/model-engine.json" "$L/model-engine.json.during-$STAMP"
E0=$(wc -c < "$SUP/engine.log" 2>/dev/null || echo 0)
open -g "$DIST/Earendel.app"
# The engine's address, read again each time (it is recorded when the engine binds).
engine() { python3 -B "$WT/scripts/engine_address.py"; }
for i in $(seq 1 180); do curl -sf "$(engine)/api/tags" | grep -q 'qwen3.6:35b-coding' && break; sleep 5; done
curl -sf "$(engine)/api/tags" | grep -q 'qwen3.6:35b-coding' || { echo "engine not ready"; exit 3; }

# 4. The pilot.
cd "$WT"
OLLAMA_URL="$(engine)" caffeinate -d -i /opt/homebrew/bin/python3 -B bench/leaderboards/aider_polyglot.py run \
  --exercises-dir "$L/polyglot-benchmark" --aider-dir "$L/aider" --out "$RUNS/earendel-pilot-qwen36-q8-mtp" \
  --model qwen3.6:35b-coding --display-model "Earendel (Qwen3.6 35B-A3B Q8_0 + MTP, local)" \
  --runner "$RUNNER" --keywords "$(cat "$L/pilot-keywords.txt")" --budget-hours 3 --reserve-minutes 60 \
  --test-prefix 'docker exec -w {dir} aider-bench'
echo "EXIT $?"
tail -c +$((E0+1)) "$SUP/engine.log" > "$L/pilot-$STAMP-engine.log" 2>/dev/null

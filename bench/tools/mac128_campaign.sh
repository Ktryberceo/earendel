#!/bin/bash
# Model campaign for the 128 GB Mac (docs/research/model-refresh-2026-10/PROCEDURE-128GB.md).
#   bash bench/tools/mac128_campaign.sh [model ...]
# For each model: engine speed, then the bench quick tier with the model as actor (the Rust job,
# tests/rust_port/bench/run_rust.py). The routing and review evaluations ran the Python host and
# left with it (2026-11-29). One model job at a time, serial.
# At the end (or on Ctrl-C) everything measured is packed into one zip on the Desktop.
set -uo pipefail
cd "$(dirname "$0")/../.."
PY=/opt/homebrew/bin/python3
STAMP="$(date +%Y%m%d-%H%M)"
OUT="output/mac128/$STAMP"
mkdir -p "$OUT"
touch "$OUT/.start"
MODELS=("$@")
[ ${#MODELS[@]} -gt 0 ] || MODELS=(qwen3.6:35b-coding qwen3.8:27b gpt-oss:120b qwen3.5:122b-a10b-q4_K_M
  hf.co/unsloth/Mistral-Small-4-119B-2603-GGUF:UD-Q4_K_M hf.co/unsloth/Qwen3.8-Flash-Next-GGUF:UD-Q3_K_XL
  gemma4:31b-it-q4_K_M hf.co/NousResearch/Hermes-4.3-36B-GGUF:Q4_K_M)
RESULTS=docs/rust-migration/bench/rust-results.jsonl   # where run_rust.py appends
RESULTS_BEFORE="$(wc -l < "$RESULTS" 2>/dev/null || echo 0)"

pack() {
  {
    echo "machine: $(sysctl -n hw.model) $(sysctl -n machdep.cpu.brand_string) $(( $(sysctl -n hw.memsize) / 1073741824 )) GB"
    echo "macOS: $(sw_vers -productVersion)  ollama: $(ollama --version 2>&1 | tail -1)"
    echo "git: $(git rev-parse HEAD)  started: $STAMP  packed: $(date '+%F %T')"
    ollama list
  } > "$OUT/machine.txt"
  tail -n +"$((RESULTS_BEFORE + 1))" "$RESULTS" > "$OUT/results-new.jsonl"
  find output/rust-migration/bench-rust -mindepth 2 -maxdepth 2 -type d -newer "$OUT/.start" > "$OUT/evidence-dirs.txt"
  zip -qr "$HOME/Desktop/earendel-mac128-$STAMP.zip" "$OUT" $(cat "$OUT/evidence-dirs.txt") -x '*/project/build/*' '*/target/*'
  echo "packed: $HOME/Desktop/earendel-mac128-$STAMP.zip"
}
trap 'pack; exit 130' INT

for model in "${MODELS[@]}"; do
  name="${model//[:\/]/_}"
  if ! ollama list | awk '{print $1}' | grep -qxF "$model"; then
    echo "$(date '+%F %T') skip $model: not installed (ollama pull $model)" | tee -a "$OUT/campaign.log"; continue
  fi
  echo "$(date '+%F %T') $model: speed" | tee -a "$OUT/campaign.log"
  $PY -B bench/tools/engine_speed.py --model "$model" --repeat 2 --output "$OUT/speed-$name.json" > "$OUT/speed-$name.log" 2>&1
  echo "$(date '+%F %T') $model: bench quick tier" | tee -a "$OUT/campaign.log"
  $PY -B tests/rust_port/bench/run_rust.py --marker bench/run.py --task quick --model "$model" --loop tool --offline > "$OUT/bench-$name.log" 2>&1
  echo "$(date '+%F %T') $model: done" | tee -a "$OUT/campaign.log"
done
pack

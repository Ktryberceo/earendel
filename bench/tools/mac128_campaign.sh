#!/bin/bash
# Model campaign for the 128 GB Mac (docs/research/model-refresh-2026-10/PROCEDURA-128GB.md).
#   bash bench/tools/mac128_campaign.sh [model ...]
# For each model: engine speed, routing held-out set, review benchmark (when its evidence was
# copied), then the bench quick tier with the model as actor. One model job at a time, serial.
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
RESULTS_BEFORE="$(wc -l < bench/results.jsonl)"

pack() {
  {
    echo "machine: $(sysctl -n hw.model) $(sysctl -n machdep.cpu.brand_string) $(( $(sysctl -n hw.memsize) / 1073741824 )) GB"
    echo "macOS: $(sw_vers -productVersion)  ollama: $(ollama --version 2>&1 | tail -1)"
    echo "git: $(git rev-parse HEAD)  started: $STAMP  packed: $(date '+%F %T')"
    ollama list
  } > "$OUT/machine.txt"
  tail -n +"$((RESULTS_BEFORE + 1))" bench/results.jsonl > "$OUT/results-new.jsonl"
  find output/bench -mindepth 2 -maxdepth 2 -type d -newer "$OUT/.start" > "$OUT/evidence-dirs.txt"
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
  echo "$(date '+%F %T') $model: routing" | tee -a "$OUT/campaign.log"
  $PY -B bench/routing/evaluate.py --model "$model" --set bench/routing/heldout-h1.json --output "$OUT/routing" > "$OUT/routing-$name.log" 2>&1
  if [ -d output/ear-104 ]; then
    echo "$(date '+%F %T') $model: review benchmark" | tee -a "$OUT/campaign.log"
    $PY -B tests/review_evaluation.py --model "$model" --reviewer v2 --output "$OUT/review-$name" > "$OUT/review-$name.log" 2>&1
  fi
  echo "$(date '+%F %T') $model: bench quick tier" | tee -a "$OUT/campaign.log"
  $PY -B bench/run.py --task quick --model "$model" --loop tool --offline > "$OUT/bench-$name.log" 2>&1
  echo "$(date '+%F %T') $model: done" | tee -a "$OUT/campaign.log"
done
pack

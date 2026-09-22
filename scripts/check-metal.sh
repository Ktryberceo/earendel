#!/bin/sh
# Ask the local Ollama for a short reply and print which processor ran it.
# Caps context at 8192 so a model with a huge default window does not fill memory.
set -eu

MODEL="${1:-qwen3:4b}"
OUT="$(mktemp)"
trap 'rm -f "$OUT"' EXIT

curl -sS http://127.0.0.1:11434/api/generate \
  -d "{\"model\":\"${MODEL}\",\"prompt\":\"Reply with ok\",\"stream\":false,\"think\":false,\"options\":{\"num_predict\":8,\"num_ctx\":8192}}" \
  >"$OUT" &
pid=$!

sleep 3
echo "While the model is loading:"
ollama ps

wait "$pid"
echo
echo "Reply:"
python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("response","").strip())' "$OUT"
echo
echo "Processor (100% GPU on Apple Silicon means Metal):"
ollama ps

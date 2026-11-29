#!/bin/sh
# Ask the local Ollama for a short reply and print which processor ran it.
# The server cap is 32768. This probe asks for that window so a 256k default cannot load.
set -eu

MODEL="${1:-qwen3:4b}"
OUT="$(mktemp)"
trap 'rm -f "$OUT"' EXIT

# The engine's address: one setting (scripts/engine_address.py).
ENGINE="$(python3 -B "$(dirname "$0")/engine_address.py")"
curl -sS "${ENGINE}/api/generate" \
  -d "{\"model\":\"${MODEL}\",\"prompt\":\"Reply with ok\",\"stream\":false,\"think\":false,\"options\":{\"num_predict\":8,\"num_ctx\":32768}}" \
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

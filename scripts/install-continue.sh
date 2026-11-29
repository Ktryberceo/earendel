#!/bin/bash
# Points Continue at Earendel's local models. Does not replace a config that already lists models.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${HOME}/.continue/config.yaml"
SRC="${ROOT}/continue/config.yaml"

mkdir -p "${HOME}/.continue"
if [ -f "$DEST" ] && grep -q 'model:' "$DEST"; then
  printf '%s\n' "Continue ha già dei modelli. Non li tocco."
  exit 0
fi
# The template names the default address; the engine's own (it moves off 11434 when another
# program holds it) is written instead.
sed "s|http://127.0.0.1:11434|$(python3 -B "${ROOT}/scripts/engine_address.py")|g" "$SRC" > "$DEST"
printf '%s\n' "Continue usa i modelli di Earendel, su questo Mac."

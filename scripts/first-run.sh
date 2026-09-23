#!/bin/bash
# Same installer as Earendel.app, pointed at this folder. Opens the chat window.
set -euo pipefail

cd "$(dirname "$0")/.."
ROOT="$(pwd)"
APP="${ROOT}/dist/Earendel.app"
BIN="${APP}/Contents/MacOS/Earendel"

if [ ! -x "$BIN" ] \
  || [ packaging/EarendelWindow.swift -nt "$BIN" ] \
  || [ scripts/mac-setup.sh -nt "$BIN" ] \
  || [ packaging/loader.js -nt "$BIN" ]; then
  ./scripts/build-mac-app.sh
fi

open "$APP" --env EARENDEL_ROOT="$ROOT"

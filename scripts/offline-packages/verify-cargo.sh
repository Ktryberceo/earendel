#!/usr/bin/env bash
# Builds every smoke project of the curated crate set the way a job would: a fresh copy with no
# Cargo.lock, CARGO_HOME pointing at the offline mirror, `cargo build --offline`, network denied
# by sandbox-exec (localhost only), nice 15, -j 4 (CARGO_JOBS). Window programs are run and their window is looked up
# on screen by pid. One line per project goes to <work>/results.jsonl.
#
# Usage: scripts/offline-packages/verify-cargo.sh <work-dir> [smoke-name ...]
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
SUPPORT="${EARENDEL_SUPPORT_DIR:-$HOME/Library/Application Support/Earendel}"
OP="${EARENDEL_OFFLINE_PACKAGES_DIR:-$SUPPORT/offline-packages}"
CARGO_HOME_OFFLINE="$OP/cargo/home"
WORK="${1:?usage: verify-cargo.sh <work-dir> [smoke ...]}"
shift
NAMES=("$@")
if [ ${#NAMES[@]} -eq 0 ]; then
  for d in "$HERE"/cargo/smoke/*/; do NAMES+=("$(basename "$d")"); done
fi
WINDOWED=" bevy bevy2d macroquad minifb pixels eframe "
CARGO_BIN="$(command -v cargo)"
PROFILE='(version 1)(allow default)(deny network-outbound)(allow network-outbound (remote ip "localhost:*"))(allow network-outbound (remote unix-socket))'

[ -f "$CARGO_HOME_OFFLINE/config.toml" ] || { echo "no offline mirror at $CARGO_HOME_OFFLINE (run scripts/offline-packages.sh)" >&2; exit 1; }
mkdir -p "$WORK"
swiftc -O -o "$WORK/window_check" "$HERE/window_check.swift"

for name in "${NAMES[@]}"; do
  proj="$WORK/proj/$name"
  rm -rf "$proj"
  mkdir -p "$WORK/proj"
  cp -R "$HERE/cargo/smoke/$name" "$proj"
  log="$WORK/$name.build.log"
  start=$(date +%s)
  status=ok
  ( cd "$proj" && CARGO_HOME="$CARGO_HOME_OFFLINE" nice -n 15 sandbox-exec -p "$PROFILE" \
      "$CARGO_BIN" build --offline -j "${CARGO_JOBS:-4}" ) >"$log" 2>&1 || status=build_failed
  build_s=$(( $(date +%s) - start ))
  run_out=""
  window=""
  if [ "$status" = ok ]; then
    bin="$proj/target/debug/smoke-$name"
    if [[ "$WINDOWED" == *" $name "* ]]; then
      SMOKE_SECONDS=8 "$bin" >"$WORK/$name.run.log" 2>&1 &
      pid=$!
      sleep 5
      window="$("$WORK/window_check" "$pid" || true)"
      wait "$pid" || status=run_failed
      [ -n "$window" ] || status=no_window
    else
      sandbox-exec -p "$PROFILE" "$bin" >"$WORK/$name.run.log" 2>&1 || status=run_failed
    fi
    run_out="$(grep '^smoke-' "$WORK/$name.run.log" | tail -1 || true)"
  fi
  python3 -I -c 'import json,sys; print(json.dumps(dict(zip(["name","status","build_seconds","window","output"], [sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4], sys.argv[5]]))))' \
    "$name" "$status" "$build_s" "$window" "$run_out" | tee -a "$WORK/results.jsonl"
done

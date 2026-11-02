#!/bin/bash
# Earendel live suite: drives the running Earendel.app in the background (accessibility and key
# events posted to its pid, never the person's mouse or keyboard) and writes a dated report to
# output/live/<date>/report.md. Usage: tests/live/run.sh [--quick] [--dry-run] [--only a,b] [--list]
#   [--launch /path/Earendel.app [--relaunch]] [--hid-hotkey] [--pasteboard-attach]
# Exit: 0 all passed or skipped, 1 a check failed, 2 refused to start, 3 could not drive the app.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"

pick_python() {
  for candidate in "${EARENDEL_PYTHON:-}" /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
    [ -n "$candidate" ] || continue
    command -v "$candidate" >/dev/null 2>&1 || continue
    if "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
      echo "$candidate"; return 0
    fi
  done
  return 1
}
PYTHON="$(pick_python)" || { echo "No Python >= 3.11 found (set EARENDEL_PYTHON)"; exit 2; }

# The Swift driver, rebuilt when its source is newer than the binary.
TOOL="$HERE/.build/live"
if [ ! -x "$TOOL" ] || [ "$HERE/tools/live.swift" -nt "$TOOL" ]; then
  mkdir -p "$HERE/.build"
  swiftc -O -o "$TOOL" "$HERE/tools/live.swift" || { echo "could not build $TOOL"; exit 2; }
fi

export PYTHONDONTWRITEBYTECODE=1
exec "$PYTHON" "$HERE/suite.py" "$@"

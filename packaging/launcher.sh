#!/bin/bash
# Double-clicked from Finder. Reopens itself in Terminal so the progress is visible.
set -euo pipefail

export PATH="/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"

RESOURCES="$(cd "$(dirname "$0")/../Resources" && pwd)"
SELF="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"

if [ -z "${EARENDEL_IN_TERMINAL:-}" ]; then
  osascript - "$SELF" <<'EOF'
on run argv
  set scriptPath to item 1 of argv
  tell application "Terminal"
    activate
    do script "export EARENDEL_IN_TERMINAL=1; /bin/bash " & quoted form of scriptPath
  end tell
end run
EOF
  exit 0
fi

export EARENDEL_ROOT="${HOME}/Library/Application Support/Earendel"
exec /bin/bash "${RESOURCES}/mac-setup.sh"

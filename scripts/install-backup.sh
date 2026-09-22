#!/bin/bash
# Run the Earendel backup every night at 03:15, when the Mac is awake.
set -euo pipefail

cd "$(dirname "$0")/.."
ROOT="$(pwd)"
SUPPORT="${HOME}/Library/Application Support/Earendel"
PLIST_DIR="${HOME}/Library/LaunchAgents"
PLIST="${PLIST_DIR}/com.formray.earendel.backup.plist"
LABEL="com.formray.earendel.backup"

mkdir -p "$SUPPORT" "$PLIST_DIR"
chmod 700 "$SUPPORT"

cat >"$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>${LABEL}</string>
  <key>WorkingDirectory</key>
  <string>${ROOT}</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>${ROOT}/scripts/backup.sh</string>
  </array>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key>
    <integer>3</integer>
    <key>Minute</key>
    <integer>15</integer>
  </dict>
  <key>StandardOutPath</key>
  <string>${SUPPORT}/backup.log</string>
  <key>StandardErrorPath</key>
  <string>${SUPPORT}/backup.log</string>
</dict>
</plist>
EOF

launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Nightly backup is set for 03:15. The chat pauses while the copy runs."

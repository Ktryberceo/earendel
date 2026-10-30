#!/bin/sh
# Keep Ollama from filling the Mac. Two models at a time: the chat model and,
# briefly, the one that reads a photo. Context capped at 32768 tokens.
# These values apply to the next launch of the Ollama app, including after reboot.
set -eu

PLIST_DIR="${HOME}/Library/LaunchAgents"
PLIST="${PLIST_DIR}/com.formray.earendel.ollama-limits.plist"
LABEL="com.formray.earendel.ollama-limits"
context="${EARENDEL_NUM_CTX:-262144}"
slots="${EARENDEL_MODEL_SLOTS:-2}"
case "$context:$slots" in 262144:1|262144:2|8192:1|32768:2) ;; *) echo "Invalid memory profile" >&2; exit 1 ;; esac

mkdir -p "${PLIST_DIR}"
cat >"${PLIST}" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.formray.earendel.ollama-limits</string>
  <key>RunAtLoad</key>
  <true/>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/sh</string>
    <string>-c</string>
    <string>launchctl setenv OLLAMA_CONTEXT_LENGTH ${context}; launchctl setenv OLLAMA_MAX_LOADED_MODELS ${slots}; launchctl setenv OLLAMA_KEEP_ALIVE 5m</string>
  </array>
</dict>
</plist>
EOF

launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "${PLIST}"
launchctl kickstart -k "gui/$(id -u)/${LABEL}"
launchctl setenv OLLAMA_CONTEXT_LENGTH "$context"
launchctl setenv OLLAMA_MAX_LOADED_MODELS "$slots"
launchctl setenv OLLAMA_KEEP_ALIVE 5m

echo "Ollama limits are set for the next launch of the app."

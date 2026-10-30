#!/bin/bash
# Builds the zip you send. It contains Earendel.app and ISTRUZIONI.txt.
set -euo pipefail

cd "$(dirname "$0")/.."
VERSION="$(tr -d '[:space:]' < VERSION)"
IDENTITY="Developer ID Application: Giuseppe Albrizio (G82L8GHKMW)"
if ! security find-identity -v -p codesigning | grep -F -q "$IDENTITY"; then
  echo "Developer ID signing identity missing; no distributable package was created." >&2
  exit 1
fi
DIST="${EARENDEL_DIST_DIR:-dist}"
mkdir -p "$DIST"
BUILD="$(mktemp -d "${DIST}/.build-XXXXXX")"
trap 'rm -rf "$BUILD"' EXIT
APP="${BUILD}/Earendel.app"
STAGE="${BUILD}/Earendel-${VERSION}"
mkdir -p "${APP}/Contents/MacOS" "${APP}/Contents/Resources"

cp docker-compose.yml "${APP}/Contents/Resources/docker-compose.yml"
cp scripts/mac-setup.sh "${APP}/Contents/Resources/mac-setup.sh"
cp scripts/setup_diagnostics.py "${APP}/Contents/Resources/setup_diagnostics.py"
cp scripts/installer_io.py "${APP}/Contents/Resources/installer_io.py"
cp assets/brand/final/earendel-symbol-white-1024.png "${APP}/Contents/Resources/SetupSymbol.png"
cp scripts/setup-runner.py "${APP}/Contents/Resources/setup-runner.py"
bash scripts/bundle-python.sh "${APP}/Contents/Resources" "$IDENTITY"
# The chat without Docker (Open WebUI 0.11.4, its dependencies, signed): earendel-host runs it.
bash scripts/bundle-open-webui.sh "${APP}/Contents/Resources" "$IDENTITY"
# The chat's speech-to-text model, pinned (scripts/prepare_whisper_model.py; chat_server.rs finds it).
"${PYTHON:-python3}" scripts/prepare_whisper_model.py --output "${APP}/Contents/Resources/whisper/faster-whisper-base"
cp scripts/pin-chat-models.py "${APP}/Contents/Resources/pin-chat-models.py"
cp scripts/write_file_tool.py "${APP}/Contents/Resources/write_file_tool.py"
cp scripts/see_image_filter.py "${APP}/Contents/Resources/see_image_filter.py"
cp scripts/runtime_diagnostics.py "${APP}/Contents/Resources/runtime_diagnostics.py"
cp scripts/portable_verification.py "${APP}/Contents/Resources/portable_verification.py"
cp -R scripts/verification-fixtures "${APP}/Contents/Resources/verification-fixtures"
cp scripts/literal_input.py "${APP}/Contents/Resources/literal_input.py"
cp scripts/task_loop.py "${APP}/Contents/Resources/task_loop.py"
cp scripts/heavy_model.py "${APP}/Contents/Resources/heavy_model.py"
cp packaging/heavy-discovery.js "${APP}/Contents/Resources/heavy-discovery.js"
cp scripts/prepare_models.py "${APP}/Contents/Resources/prepare_models.py"
cp scripts/resident_model.py "${APP}/Contents/Resources/resident_model.py"
cp scripts/chat_context.py "${APP}/Contents/Resources/chat_context.py"
cp scripts/context_budget.py "${APP}/Contents/Resources/context_budget.py"
cp scripts/calculator.py "${APP}/Contents/Resources/calculator.py"
cp scripts/frontend_prototype.py "${APP}/Contents/Resources/frontend_prototype.py"
cp scripts/developer_intent.py "${APP}/Contents/Resources/developer_intent.py"
cp scripts/developer_brief.py "${APP}/Contents/Resources/developer_brief.py"
cp scripts/chat_agent.py "${APP}/Contents/Resources/chat_agent.py"
cp scripts/chat_commands.py "${APP}/Contents/Resources/chat_commands.py"
cp scripts/rea_intent.py "${APP}/Contents/Resources/rea_intent.py"
cp scripts/rea_contract.py "${APP}/Contents/Resources/rea_contract.py"
cp scripts/rea_adapter.py "${APP}/Contents/Resources/rea_adapter.py"
cp scripts/rea_job.py "${APP}/Contents/Resources/rea_job.py"
cp scripts/prepare-rea-tools.py "${APP}/Contents/Resources/prepare-rea-tools.py"
mkdir -p "${APP}/Contents/Resources/skills/rea-static"
cp docs/skills/rea-static/SKILL.md "${APP}/Contents/Resources/skills/rea-static/SKILL.md"
cp scripts/developer_data.py "${APP}/Contents/Resources/developer_data.py"
cp scripts/developer_workspace.py "${APP}/Contents/Resources/developer_workspace.py"
cp scripts/developer_jobs.py "${APP}/Contents/Resources/developer_jobs.py"
cp scripts/developer_context.py "${APP}/Contents/Resources/developer_context.py"
cp scripts/developer_python_diagnostics.py "${APP}/Contents/Resources/developer_python_diagnostics.py"
cp scripts/developer_review.py "${APP}/Contents/Resources/developer_review.py"
cp scripts/developer_review_v2.py "${APP}/Contents/Resources/developer_review_v2.py"
cp scripts/developer_tools.py "${APP}/Contents/Resources/developer_tools.py"
cp scripts/developer_subagent.py "${APP}/Contents/Resources/developer_subagent.py"
cp scripts/developer_docker.py "${APP}/Contents/Resources/developer_docker.py"
cp scripts/developer_skills.py "${APP}/Contents/Resources/developer_skills.py"
cp scripts/developer_skill_learning.py "${APP}/Contents/Resources/developer_skill_learning.py"
cp scripts/skill_usage.py "${APP}/Contents/Resources/skill_usage.py"
mkdir -p "${APP}/Contents/Resources/licenses"
cp scripts/licenses/*.txt "${APP}/Contents/Resources/licenses/"
# Learned skills refuse bench task text; the app carries only hashes of it (M1.24).
"${PYTHON:-python3}" scripts/developer_skill_learning.py bench-shingles > "${APP}/Contents/Resources/bench_shingles.json"
cp scripts/developer_acceptance.py "${APP}/Contents/Resources/developer_acceptance.py"
cp scripts/developer_checker.py "${APP}/Contents/Resources/developer_checker.py"
cp scripts/developer_variants.py "${APP}/Contents/Resources/developer_variants.py"
cp scripts/developer_memory.py "${APP}/Contents/Resources/developer_memory.py"
cp -R scripts/developer-skills "${APP}/Contents/Resources/developer-skills"
cp scripts/developer_settings.py "${APP}/Contents/Resources/developer_settings.py"
cp scripts/developer_runtime.py "${APP}/Contents/Resources/developer_runtime.py"
cp scripts/developer_projects.py "${APP}/Contents/Resources/developer_projects.py"
cp scripts/developer_preview.py "${APP}/Contents/Resources/developer_preview.py"
cp scripts/developer_sessions.py "${APP}/Contents/Resources/developer_sessions.py"
cp scripts/developer_api.py "${APP}/Contents/Resources/developer_api.py"
cp -R scripts/developer-support "${APP}/Contents/Resources/developer-support"
cp scripts/file_contract.py "${APP}/Contents/Resources/file_contract.py"
cp scripts/reasoning.py "${APP}/Contents/Resources/reasoning.py"
cp scripts/backup.sh "${APP}/Contents/Resources/backup.sh"
cp scripts/backup-common.sh "${APP}/Contents/Resources/backup-common.sh"
cp scripts/backup-state.py "${APP}/Contents/Resources/backup-state.py"
cp scripts/backup-extract.py "${APP}/Contents/Resources/backup-extract.py"
cp scripts/restore.sh "${APP}/Contents/Resources/restore.sh"
cp scripts/install-ollama-limits.sh "${APP}/Contents/Resources/install-ollama-limits.sh"
cp searxng/settings.yml.template "${APP}/Contents/Resources/searxng-settings.yml"
cp packaging/loader.js "${APP}/Contents/Resources/loader.js"
mkdir -p "${APP}/Contents/Resources/brand"
cp packaging/brand/* "${APP}/Contents/Resources/brand/"
sed "s/VERSION_PLACEHOLDER/${VERSION}/g" packaging/Info.plist > "${APP}/Contents/Info.plist"
printf 'APPL????' > "${APP}/Contents/PkgInfo"

ICON_SRC="assets/brand/final/earendel-app-icon-1024.png"
ICONSET="$(mktemp -d)/AppIcon.iconset"
mkdir -p "$ICONSET"
sips -z 16 16 "$ICON_SRC" --out "$ICONSET/icon_16x16.png" >/dev/null
sips -z 32 32 "$ICON_SRC" --out "$ICONSET/icon_16x16@2x.png" >/dev/null
sips -z 32 32 "$ICON_SRC" --out "$ICONSET/icon_32x32.png" >/dev/null
sips -z 64 64 "$ICON_SRC" --out "$ICONSET/icon_32x32@2x.png" >/dev/null
sips -z 128 128 "$ICON_SRC" --out "$ICONSET/icon_128x128.png" >/dev/null
sips -z 256 256 "$ICON_SRC" --out "$ICONSET/icon_128x128@2x.png" >/dev/null
sips -z 256 256 "$ICON_SRC" --out "$ICONSET/icon_256x256.png" >/dev/null
sips -z 512 512 "$ICON_SRC" --out "$ICONSET/icon_256x256@2x.png" >/dev/null
sips -z 512 512 "$ICON_SRC" --out "$ICONSET/icon_512x512.png" >/dev/null
sips -z 1024 1024 "$ICON_SRC" --out "$ICONSET/icon_512x512@2x.png" >/dev/null
iconutil -c icns "$ICONSET" -o "${APP}/Contents/Resources/AppIcon.icns"
rm -rf "$(dirname "$ICONSET")"

swiftc -O -parse-as-library -target arm64-apple-macosx13.0 \
  -o "${APP}/Contents/MacOS/Earendel" \
  packaging/ChatPolicy.swift \
  packaging/ArcActivity.swift \
  packaging/WindowChrome.swift \
  packaging/Palette.swift \
  packaging/SetupModel.swift \
  packaging/SetupBackdrop.swift \
  packaging/SetupControls.swift \
  packaging/SetupView.swift \
  packaging/VerificationWindow.swift \
  packaging/DeveloperWindow.swift \
  packaging/Workspace.swift \
  packaging/Downloads.swift \
  packaging/SidebarControls.swift \
  packaging/CapabilitiesPage.swift \
  packaging/WorkspaceViews.swift \
  packaging/AgentsPanel.swift \
  packaging/ArtifactsPage.swift \
  packaging/RoutinesView.swift \
  packaging/WorkspacePages.swift \
  packaging/EarendelWindow.swift \
  -framework Cocoa -framework WebKit -framework UserNotifications -framework Metal -framework MetalKit

# Rust host (branch rust/migration, docs/rust-migration/S4-integration.md): earendel-host serves
# 47321 by default (mac-setup.sh ensure_task_loop; EARENDEL_HOST=python selects task_loop.py) and
# finds earendel-migrate (data migrations) and earendel-documents beside itself. EARENDEL_HOST_BIN_DIR takes
# all three from a release build made elsewhere (for example from a pinned commit); otherwise cargo
# builds them here, into CARGO_TARGET_DIR when set.
HOST_BIN_DIR="${EARENDEL_HOST_BIN_DIR:-}"
if [ -z "$HOST_BIN_DIR" ]; then
  HOST_TARGET="${CARGO_TARGET_DIR:-$PWD/host/target}"
  (cd host && CARGO_TARGET_DIR="$HOST_TARGET" cargo build --release --locked -q \
    -p earendel-verify --bin earendel-host -p earendel-data --bin earendel-migrate \
    -p earendel-engine --bin earendel-engine -p earendel-setup --bin earendel-setup \
    -p earendel-documents --bin earendel-documents)
  HOST_BIN_DIR="${HOST_TARGET}/release"
fi
# earendel-documents reads attached PDF/Office/notebook files for the job, in a process of its own.
for name in earendel-host earendel-migrate earendel-engine earendel-setup earendel-documents; do
  cp "${HOST_BIN_DIR}/${name}" "${APP}/Contents/Resources/${name}"
  chmod 755 "${APP}/Contents/Resources/${name}"
  codesign --force --timestamp --options runtime --sign "$IDENTITY" "${APP}/Contents/Resources/${name}"
done

# Embedded model engine, the default where it is shipped (mac-setup.sh default_model_engine;
# model-engine.json {"engine": "ollama"} goes back to Ollama). earendel-setup prepares its models:
# earendel-engine serves Ollama's API on 11434 and supervises llama.cpp's llama-server beside it.
bash scripts/bundle-llama-cpp.sh "${APP}/Contents/Resources" "$IDENTITY"

required=(
  earendel-host
  earendel-migrate
  earendel-engine
  earendel-setup
  llama.cpp/llama-server
  llama.cpp/PROVENANCE.txt
  licenses/llama.cpp-MIT.txt
  earendel-documents
  resident_model.py
  prepare_models.py
  heavy_model.py
  heavy-discovery.js
  chat_context.py
  context_budget.py
  calculator.py
  reasoning.py
  file_contract.py
  frontend_prototype.py
  developer_intent.py
  developer_brief.py
  chat_agent.py
  chat_commands.py
  rea_intent.py
  rea_contract.py
  rea_adapter.py
  rea_job.py
  prepare-rea-tools.py
  skills/rea-static/SKILL.md
  developer_data.py
  developer_workspace.py
  developer_jobs.py
  developer_context.py
  developer_python_diagnostics.py
  developer_review.py
  developer_review_v2.py
  developer_tools.py
  developer_subagent.py
  developer_docker.py
  developer_settings.py
  developer_runtime.py
  developer_projects.py
  developer_preview.py
  developer_sessions.py
  developer_api.py
  developer_acceptance.py
  developer_checker.py
  developer_variants.py
  developer_memory.py
  developer_skills.py
  developer_skill_learning.py
  skill_usage.py
  licenses/hermes-agent-MIT.txt
  licenses/pdf-extract-MIT.txt
  licenses/lopdf-MIT.txt
  licenses/calamine-MIT.txt
  licenses/zip-MIT.txt
  licenses/quick-xml-MIT.txt
  licenses/flate2-MIT.txt
  bench_shingles.json
  developer-support/earendel_macos.rs
  developer-support/screen_pattern.swift
  developer-support/web_check.swift
  developer-support/leggi_dati.py
  developer-support/leggi_dati.js
  backup.sh
  backup-common.sh
  backup-state.py
  backup-extract.py
  restore.sh
  task_loop.py
  literal_input.py
  runtime_diagnostics.py
  portable_verification.py
  verification-fixtures/quick-v1.json
  verification-fixtures/extended-v1.json
  mac-setup.sh
  pin-chat-models.py
  write_file_tool.py
  see_image_filter.py
  loader.js
  setup-runner.py
  setup_diagnostics.py
  installer_io.py
  SetupSymbol.png
  python/bin/python3
  open-webui/serve.py
  open-webui/site-packages/open_webui/__init__.py
  open-webui/site-packages/open_webui/frontend/index.html
  open-webui/MANIFEST.tsv
  open-webui/PROVENANCE.txt
  docker-compose.yml
  AppIcon.icns
)
for name in "${required[@]}"; do
  if [ ! -f "${APP}/Contents/Resources/${name}" ]; then
    printf '%s\n' "Manca ${name} nel pacchetto." >&2
    exit 1
  fi
done

# Bytecode shipped in the signed app: without it every Python start compiled the host from source
# (task module 0.37 s of CPU, 0.07 s with it; docs/research/rust-migration). unchecked-hash: the app
# is sealed and the launchers keep -B / PYTHONDONTWRITEBYTECODE, so nothing is written at run time;
# the tool refuses a missing, timestamp or stale .pyc.
RES_PY="${APP}/Contents/Resources/python/bin/python3"
"$RES_PY" -I -B scripts/bundle_bytecode.py "${APP}/Contents/Resources" "python/lib/python3.12"

chmod 755 "${APP}/Contents/MacOS/Earendel" \
  "${APP}/Contents/Resources/mac-setup.sh" \
  "${APP}/Contents/Resources/install-ollama-limits.sh"

codesign --force --timestamp --options runtime --sign "$IDENTITY" "${APP}"
codesign --verify --deep --strict "$APP"

mkdir -p "$STAGE"
cp -R "$APP" "${STAGE}/Earendel.app"
cp packaging/ISTRUZIONI.txt "${STAGE}/ISTRUZIONI.txt"
ditto -c -k --keepParent "$STAGE" "${BUILD}/Earendel-${VERSION}.zip"
rm -rf "$STAGE"

if [ -d "${DIST}/Earendel.app" ]; then
  mv "${DIST}/Earendel.app" "${DIST}/Earendel-previous-$(date +%Y%m%d-%H%M%S).app"
fi
mv "$APP" "${DIST}/Earendel.app"
mv "${BUILD}/Earendel-${VERSION}.zip" "${DIST}/Earendel-${VERSION}.zip"
printf '%s\n' "${DIST}/Earendel-${VERSION}.zip"

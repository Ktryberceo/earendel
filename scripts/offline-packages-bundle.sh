#!/usr/bin/env bash
# Ships the offline package mirror with the app: verifies the mirror against the pins kept in
# scripts/offline-packages/ and copies it to <destination> (the build passes
# Earendel.app/Contents/Resources/offline-packages). The host uses it when the person's support
# folder has no mirror (host/crates/sandbox/src/toolchains.rs, bundled_offline_packages).
# Fails, and the build with it, when the mirror is missing or any file differs from its pin.
#
# Usage: scripts/offline-packages-bundle.sh <destination>
# Env:   EARENDEL_OFFLINE_PACKAGES_DIR or EARENDEL_SUPPORT_DIR (as scripts/offline-packages.sh)
set -euo pipefail

DEST="${1:?usage: offline-packages-bundle.sh <destination>}"
SUPPORT="${EARENDEL_SUPPORT_DIR:-$HOME/Library/Application Support/Earendel}"
OP="${EARENDEL_OFFLINE_PACKAGES_DIR:-$SUPPORT/offline-packages}"
PYTHON="${EARENDEL_PYTHON:-python3}"
exec "$PYTHON" -I "$(cd "$(dirname "$0")" && pwd)/offline-packages/bundle.py" "$OP" "$DEST"

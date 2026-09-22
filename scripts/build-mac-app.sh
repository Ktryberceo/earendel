#!/bin/bash
# Builds the zip you send. It contains Earendel.app and ISTRUZIONI.txt.
set -euo pipefail

cd "$(dirname "$0")/.."
VERSION="$(tr -d '[:space:]' < VERSION)"
APP="dist/Earendel.app"
STAGE="dist/Earendel-${VERSION}"

rm -rf dist
mkdir -p "${APP}/Contents/MacOS" "${APP}/Contents/Resources"

cp docker-compose.yml "${APP}/Contents/Resources/docker-compose.yml"
cp scripts/mac-setup.sh "${APP}/Contents/Resources/mac-setup.sh"
cp scripts/pin-chat-models.py "${APP}/Contents/Resources/pin-chat-models.py"
cp scripts/install-ollama-limits.sh "${APP}/Contents/Resources/install-ollama-limits.sh"
cp searxng/settings.yml.template "${APP}/Contents/Resources/searxng-settings.yml"
cp packaging/launcher.sh "${APP}/Contents/MacOS/earendel"
sed "s/VERSION_PLACEHOLDER/${VERSION}/g" packaging/Info.plist > "${APP}/Contents/Info.plist"
printf 'APPL????' > "${APP}/Contents/PkgInfo"

chmod 755 "${APP}/Contents/MacOS/earendel" \
  "${APP}/Contents/Resources/mac-setup.sh" \
  "${APP}/Contents/Resources/install-ollama-limits.sh"

codesign --force --deep --sign - "${APP}"

mkdir -p "$STAGE"
cp -R "$APP" "${STAGE}/Earendel.app"
cp packaging/ISTRUZIONI.txt "${STAGE}/ISTRUZIONI.txt"
ditto -c -k --keepParent "$STAGE" "dist/Earendel-${VERSION}.zip"
rm -rf "$STAGE"

printf '%s\n' "dist/Earendel-${VERSION}.zip"

#!/usr/bin/env bash
# Builds packaging/code-editor/code-editor.js from editor.src.js and the pinned packages in
# package-lock.json. Run by hand when the editor changes; the result is committed, and
# scripts/build-mac-app.sh only copies it (no npm, no network at app build or run time).
# The work happens in a temporary folder, so no node_modules lands in the repository.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/earendel-code-editor.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
cp "$HERE/package.json" "$HERE/editor.src.js" "$WORK/"
if [ -f "$HERE/package-lock.json" ]; then
  cp "$HERE/package-lock.json" "$WORK/"
  (cd "$WORK" && npm ci --ignore-scripts --no-audit --no-fund)
else
  (cd "$WORK" && npm install --ignore-scripts --no-audit --no-fund --save-exact)
  cp "$WORK/package-lock.json" "$HERE/package-lock.json"
fi
# esbuild's own binary comes from its pinned platform package; --ignore-scripts skips its install
# check, so it is called through its JS API's binary path.
ESBUILD="$WORK/node_modules/@esbuild/darwin-arm64/bin/esbuild"
[ -x "$ESBUILD" ] || ESBUILD="$WORK/node_modules/.bin/esbuild"
"$ESBUILD" "$WORK/editor.src.js" --bundle --format=iife --global-name=EarendelEditor \
  --minify --target=safari16 --legal-comments=eof --outfile="$HERE/code-editor.js"
shasum -a 256 "$HERE/code-editor.js"

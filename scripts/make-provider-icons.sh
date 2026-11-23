#!/bin/bash
# Draws the selector's provider icons (packaging/provider-icons/*.svg) as 64×64 PNG for the host
# (host/crates/host/assets/provider-icons/), with Google Chrome headless. Open WebUI 0.11.4 serves a
# model's data: image only as PNG/JPEG/GIF/WebP, never SVG (routers/models.py, profile/image).
# Generic monograms, not the providers' logos: none of their brand pages allows a logo without asking
# (output/t3code-design/proposta.md §4).
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
chrome="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
profile="$(mktemp -d)"
for svg in "$root"/packaging/provider-icons/*.svg; do
  name="$(basename "$svg" .svg)"
  "$chrome" --headless=new --disable-gpu --user-data-dir="$profile" --hide-scrollbars \
    --default-background-color=00000000 --force-device-scale-factor=1 --window-size=64,64 \
    --screenshot="$root/host/crates/host/assets/provider-icons/$name.png" "file://$svg" >/dev/null 2>&1
done
rm -rf "$profile"
ls -l "$root/host/crates/host/assets/provider-icons"

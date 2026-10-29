#!/bin/bash
# Rebuild the small document fixtures of earendel-documents (run by hand, never by the tests).
# Needs Google Chrome (PDF), pandoc (docx, pptx) and Python 3.11+ (xlsx, ipynb written by hand).
# Usage: bash make_fixtures.sh <scratch dir>
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
TMP="${1:?scratch dir}"
mkdir -p "$TMP"
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
pdf() {  # html file, pdf file
  "$CHROME" --headless=new --disable-gpu --no-pdf-header-footer --user-data-dir="$TMP/chrome-$(basename "$2")" \
    --print-to-pdf="$2" "file://$1" 2>/dev/null || true  # Chrome exits 2 after printing
  [ -s "$2" ]
}
cat > "$TMP/datasheet.html" <<'HTML'
<html><body style="font-family: Helvetica"><h1>TS-42 temperature sensor</h1>
<p>Digital sensor with an I2C interface. Overview page.</p>
<div style="page-break-before: always"></div><h2>Electrical characteristics</h2>
<table border=1><tr><th>Parameter</th><th>Min</th><th>Typ</th><th>Max</th><th>Unit</th></tr>
<tr><td>Supply voltage</td><td>2.7</td><td>3.3</td><td>5.5</td><td>V</td></tr>
<tr><td>Conversion time</td><td></td><td>100</td><td>300</td><td>ms</td></tr></table>
<p>I2C address: 0x4A. Resolution: 0.0625 °C per LSB, accuracy ±0.5 °C.</p>
<div style="page-break-before: always"></div><h2>Package</h2><p>SOT-23, 6 pins.</p></body></html>
HTML
pdf "$TMP/datasheet.html" "$HERE/datasheet.pdf"
cat > "$TMP/scan.html" <<'HTML'
<html><body><svg width="400" height="300"><rect x="20" y="20" width="300" height="200" fill="#888"/></svg></body></html>
HTML
pdf "$TMP/scan.html" "$HERE/scan.pdf"
cat > "$TMP/notes.md" <<'MD'
# Wiring notes

Connect SDA to pin 3 and SCL to pin 5.

| Signal | Pin |
|--------|-----|
| SDA    | 3   |
| SCL    | 5   |

Pull-up resistors: 4.7 kΩ.
MD
pandoc "$TMP/notes.md" -o "$HERE/notes.docx"
cat > "$TMP/slides.md" <<'MD'
# Training plan

- learning rate 0.003
- batch size 64

# Results

Validation accuracy 91.4 %
MD
pandoc "$TMP/slides.md" -o "$HERE/slides.pptx"
python3 -I "$HERE/make_fixtures.py" "$HERE"

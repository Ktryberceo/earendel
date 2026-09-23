#!/usr/bin/env python3
"""Rebuild the final Earendel identity. Python stdlib + rsvg-convert."""
from pathlib import Path
import json
import shutil
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets/brand/final"
PALETTE = {"night": "#081321", "ice": "#C7E6F3", "paper": "#F2F5F7"}

# Two positive masses. The asymmetric channel is genuinely transparent.
# Circular outside, high crest at the left, longer low sweep on the right.
MARK = (
    "M4 256 A252 252 0 0 1 508 256 "
    "C492 305 444 333 391 324 C326 315 292 277 257 224 "
    "C217 160 193 116 153 116 C99 116 54 170 4 256 Z",
    "M5.145 280 C14 228 58 186 97 192 C148 200 179 263 215 307 "
    "C265 368 318 382 371 370 C437 356 488 321 506.855 280 "
    "A252 252 0 0 1 5.145 280 Z",
)
E = ("M98 55 H17 C19 74 32 85 50 85 C65 85 77 78 84 66 L97 73 "
     "C86 91 72 101 50 101 C20 101 0 79 0 51 C0 22 20 0 50 0 "
     "C80 0 98 21 98 49 Z M17 41 H81 C78 24 66 15 50 15 "
     "C33 15 21 25 17 41 Z")
O = ("M50 0 C21 0 0 21 0 51 C0 81 21 101 50 101 "
     "C79 101 99 81 99 51 C99 21 79 0 50 0 Z "
     "M50 16 C70 16 82 31 82 51 C82 71 70 85 50 85 "
     "C30 85 17 71 17 51 C17 31 30 16 50 16 Z")
GLYPHS = {
    "e": [E],
    "a": [O, "M82 1 H99 V100 H82 Z"],
    "r": ["M4 1 H21 V16 C33 2 52 -3 70 2 L67 19 C43 13 21 27 21 48 V100 H4 Z"],
    "n": ["M4 1 H21 V15 C32 4 44 0 58 0 C83 0 97 18 97 46 V100 H80 V48 "
          "C80 28 70 16 54 16 C35 16 21 30 21 49 V100 H4 Z"],
    "d": [O, "M82 -34 H99 V100 H82 Z"],
    "l": ["M6 -34 H23 V100 H6 Z"],
}
# Optical placements are explicit, so every export has identical kerning.
LETTER_X = (0, 112, 227, 306, 418, 533, 649, 764)


def mark(color):
    return f'<g fill="{color}">' + ''.join(f'<path d="{d}"/>' for d in MARK) + '</g>'


def wordmark(color):
    return f'<g fill="{color}">' + ''.join(
        f'<g transform="translate({x} 0)">' + ''.join(
            f'<path fill-rule="evenodd" d="{d}"/>' for d in GLYPHS[letter]
        ) + '</g>' for letter, x in zip('earendel', LETTER_X)
    ) + '</g>'


def lockup(symbol_color, type_color):
    # Visible symbol height: 220.5; type: 168.75. Ratio: 1.307.
    # Both center optically at y=200. Mark-to-type gap: 74.75 units.
    return (f'<g transform="translate(48 88) scale(.4375)">{mark(symbol_color)}</g>'
            f'<g transform="translate(345 158.125) scale(1.25)">{wordmark(type_color)}</g>')


def svg(width, height, body, title):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="title">'
            f'<title id="title">{title}</title>{body}</svg>\n')


def build():
    renderer = shutil.which('rsvg-convert')
    if not renderer:
        raise SystemExit('Requires rsvg-convert (Homebrew: librsvg).')
    OUT.mkdir(parents=True, exist_ok=True)

    def export(name, width, height, body, sizes):
        path = OUT / f'{name}.svg'
        path.write_text(svg(width, height, body, f'Earendel — {name}'))
        for size in sizes:
            subprocess.run([renderer, '-w', str(size), '-o', str(OUT / f'{name}-{size}.png'), str(path)], check=True)

    modes = {
        'night': (PALETTE['ice'], PALETTE['paper']),
        'light': (PALETTE['night'], PALETTE['night']),
        'black': ('#000000', '#000000'),
        'white': ('#FFFFFF', '#FFFFFF'),
    }
    for mode, (symbol_color, type_color) in modes.items():
        export(f'earendel-logo-{mode}', 1380, 400, lockup(symbol_color, type_color), (2760,))
        export(f'earendel-symbol-{mode}', 576, 576,
               f'<g transform="translate(32 32)">{mark(symbol_color)}</g>', (256, 512, 1024))

    # Reusable app artwork, with safe inset and identical symbol geometry.
    # The native platform can supply its own corner mask.
    export('earendel-app-icon', 1024, 1024,
           f'<rect width="1024" height="1024" fill="{PALETTE["night"]}"/>'
           f'<g transform="translate(192 192) scale(1.25)">{mark(PALETTE["ice"])}</g>', (1024,))

    presentation = (
        f'<rect width="1600" height="680" fill="{PALETTE["night"]}"/>'
        f'<g transform="translate(248 180) scale(.8)">{lockup(PALETTE["ice"], PALETTE["paper"])}</g>'
        f'<rect y="680" width="1600" height="420" fill="{PALETTE["paper"]}"/>'
        f'<g transform="translate(352 760) scale(.65)">{lockup(PALETTE["night"], PALETTE["night"])}</g>'
    )
    export('earendel-final-preview', 1600, 1100, presentation, (1600,))

    # Small-size proof uses real display pixels, not enlarged miniatures.
    proof = f'<rect width="900" height="320" fill="{PALETTE["paper"]}"/>'
    for x, size in zip((72, 150, 240, 360, 540), (16, 24, 32, 48, 96)):
        proof += f'<g transform="translate({x} 88) scale({size/512})">{mark(PALETTE["night"])}</g>'
        proof += f'<text x="{x}" y="220" font-family="sans-serif" font-size="14" fill="{PALETTE["night"]}">{size} px</text>'
    export('earendel-size-proof', 900, 320, proof, (900,))
    (OUT / 'brand.json').write_text(json.dumps({
        'name': 'Earendel', 'revision': 'final-1', 'date': '2026-09-23',
        'status': 'final identity delivered', 'scope': 'Earendel product identity',
        'palette': PALETTE, 'default': 'earendel-logo-night.svg',
        'light_background': 'earendel-logo-light.svg',
        'source': 'scripts/build-brand-final.py',
        'predecessor': 'assets/brand/pre-beta/',
    }, indent=2) + '\n')
    archive = OUT / 'earendel-final-1.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
        for path in sorted(OUT.iterdir()):
            if path.is_file() and path != archive:
                z.write(path, f'earendel-final-1/{path.name}')
        z.write(Path(__file__), 'earendel-final-1/source/build-brand-final.py')
    print(f'Final brand kit: {OUT}')


if __name__ == '__main__':
    build()

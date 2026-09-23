#!/usr/bin/env python3
"""Build Earendel's pre-beta vector masters and PNG exports (requires rsvg-convert)."""
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets/brand/pre-beta"

# Native Bezier reconstruction of the approved asymmetric concept's large mark.
# The channel is empty space, not a white shape: both variants have real alpha.
MARK = [
    "M4 252 C7 115 118 4 256 4 C396 4 506 115 508 252 "
    "C496 300 442 330 391 321 C310 312 279 269 246 211 "
    "C217 157 196 114 157 117 C94 119 51 176 4 252 Z",
    "M4 278 C7 236 50 192 90 194 C146 196 175 254 209 298 "
    "C263 367 321 378 371 367 C440 352 486 320 508 278 "
    "C494 408 388 508 256 508 C118 508 4 411 4 278 Z",
]

# Geometric lettering drawn as paths; no font file, font substitution or raster.
E = ("M99 55 H20 C22 74 36 84 52 84 C66 84 77 78 84 67 L97 76 "
     "C86 93 72 100 52 100 C22 100 2 79 2 51 C2 22 23 1 51 1 "
     "C81 1 99 22 99 51 Z M20 40 H80 C76 25 66 17 51 17 "
     "C36 17 24 26 20 40 Z")
O = ("M51 1 C22 1 2 22 2 51 C2 80 22 101 51 101 "
     "C80 101 100 80 100 51 C100 22 80 1 51 1 Z "
     "M51 18 C70 18 82 32 82 51 C82 70 70 84 51 84 "
     "C32 84 20 70 20 51 C20 32 32 18 51 18 Z")
GLYPHS = {
    "e": (E, 111),
    "a": (O + " M83 1 H101 V100 H83 Z", 114),
    "r": ("M5 1 H23 V17 C35 1 53 -2 72 2 V21 C48 14 24 25 24 47 V100 H5 Z", 81),
    "n": ("M5 1 H23 V15 C35 3 45 0 59 0 C85 0 98 19 98 47 V100 H79 V49 "
          "C79 29 70 18 54 18 C37 18 24 31 24 49 V100 H5 Z", 114),
    "d": (O + " M83 -40 H101 V100 H83 Z", 114),
    "l": ("M7 -40 H25 V100 H7 Z", 36),
}


def mark():
    return "".join(f'<path d="{d}"/>' for d in MARK)


def wordmark():
    x = 0
    paths = []
    for letter in "earendel":
        d, advance = GLYPHS[letter]
        # The circular counter and upright overlap intentionally. Separate the
        # upright so evenodd counters cannot knock out the overlapping fill.
        if letter in "ad":
            paths.append(f'<g transform="translate({x} 0)"><path fill-rule="evenodd" d="{O}"/>'
                         f'<path d="{d[len(O):]}"/></g>')
        else:
            paths.append(f'<path transform="translate({x} 0)" fill-rule="evenodd" d="{d}"/>')
        x += advance
    return "".join(paths)


def lockup():
    return (f'<g transform="translate(64 64)">{mark()}</g>'
            f'<g transform="translate(656 284) scale(1.2)">{wordmark()}</g>')


def svg(width, height, content, color, title):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="title">'
            f'<title id="title">{title}</title><g fill="{color}">{content}</g></svg>\n')


def build():
    renderer = shutil.which("rsvg-convert")
    if not renderer:
        raise SystemExit("rsvg-convert is required (macOS: brew install librsvg)")
    OUT.mkdir(parents=True, exist_ok=True)
    for mode, color in (("black", "#000000"), ("white", "#FFFFFF")):
        for name, width, height, content, sizes in (
            ("symbol", 576, 576, f'<g transform="translate(32 32)">{mark()}</g>', (256, 512, 1024)),
            ("logo", 1664, 640, lockup(), (2048,)),
        ):
            dest = OUT / f"earendel-{name}-{mode}.svg"
            dest.write_text(svg(width, height, content, color, f"Earendel pre-beta {name}"))
            for size in sizes:
                subprocess.run([renderer, "-w", str(size), "-o",
                                str(OUT / f"earendel-{name}-{mode}-{size}.png"), str(dest)], check=True)
    proof = ('<rect width="1664" height="1280" fill="#FAFAF7"/>'
             '<rect y="640" width="1664" height="640" fill="#111111"/>'
             f'<g fill="#000000">{lockup()}</g>'
             f'<g fill="#FFFFFF" transform="translate(0 640)">{lockup()}</g>')
    preview = OUT / "earendel-pre-beta-preview.svg"
    preview.write_text(svg(1664, 1280, proof, "#000000", "Earendel pre-beta — light and dark"))
    subprocess.run([renderer, "-w", "1664", "-o", str(OUT / "earendel-pre-beta-preview.png"), str(preview)], check=True)
    print(f"Built pre-beta brand assets: {OUT}")


if __name__ == "__main__":
    build()

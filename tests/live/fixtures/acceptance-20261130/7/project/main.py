#!/usr/bin/env python3
"""Rename every .jpg file in a folder to the date it was taken.

Reads the EXIF date (DateTimeOriginal, falling back to DateTime) of each
.jpg directly inside the folder and renames the file to e.g. 2024-05-17.jpg.

Files with no readable EXIF date are left unchanged, as are files whose
target name already exists. No file is ever overwritten or deleted.

Usage: python3 main.py <folder>
"""

import argparse
import os
import re
import sys
from datetime import date
from pathlib import Path

DATE_RE = re.compile(r"(\d{4})[:\-](\d{2})[:\-](\d{2})")


def _ensure_pillow():
    """Re-exec inside the project venv if Pillow is not importable."""
    try:
        import PIL  # noqa: F401
        return
    except ImportError:
        pass
    here = Path(__file__).resolve()
    venv_python = here.parent / ".venv" / "bin" / "python3"
    if venv_python.is_file():
        os.execv(str(venv_python), [str(venv_python), str(here), *sys.argv[1:]])
    print("error: Pillow is not installed for this Python.\n"
          "Create the virtual environment with:\n"
          "  python3 -m venv .venv && .venv/bin/pip install -r requirements.txt",
          file=sys.stderr)
    sys.exit(1)


def exif_date(path):
    """Return the capture date of the image as 'YYYY-MM-DD', or None."""
    try:
        from PIL import Image
        with Image.open(path) as img:
            exif = img.getexif()
            text = None
            try:
                sub = exif.get_ifd(0x8769)  # Exif sub-IFD (DateTimeOriginal)
                if sub:
                    text = sub.get(36867)
            except Exception:
                text = None
            if not text and 36867 in exif:
                text = exif[36867]  # some files put DateTimeOriginal in the main IFD
            if not text:
                text = exif.get(306)  # DateTime, main IFD
    except Exception:
        return None
    if isinstance(text, bytes):
        try:
            text = text.decode("utf-8", "replace")
        except Exception:
            return None
    if not isinstance(text, str) or not text.strip():
        return None
    match = DATE_RE.search(text)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
    except ValueError:
        return None


def rename_jpgs(folder):
    folder = Path(folder)
    files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".jpg")
    if not files:
        print(f"No .jpg files found in {folder}")
        return 0
    renamed = skipped = unchanged = 0
    for path in files:
        try:
            date_str = exif_date(path)
            if date_str is None:
                print(f"skipped: {path.name} - no readable EXIF date")
                skipped += 1
                continue
            target = path.with_name(f"{date_str}.jpg")
            if target == path:
                print(f"unchanged: {path.name} - already named for its date")
                unchanged += 1
                continue
            if target.exists():
                print(f"skipped: {path.name} - {target.name} already exists")
                skipped += 1
                continue
            path.rename(target)
            print(f"renamed: {path.name} -> {target.name}")
            renamed += 1
        except OSError as exc:
            print(f"error: {path.name} - {exc}")
            skipped += 1
    print(f"{renamed} renamed, {unchanged} unchanged, {skipped} skipped")
    return 0


def main(argv=None):
    _ensure_pillow()
    parser = argparse.ArgumentParser(
        description="Rename every .jpg file in a folder to the date it was taken "
                    "(from its EXIF metadata). Files with no readable EXIF date are "
                    "left unchanged, and no file is ever overwritten or deleted.")
    parser.add_argument("folder", help="folder containing the .jpg files (not searched recursively)")
    args = parser.parse_args(argv)
    folder = Path(args.folder)
    if not folder.is_dir():
        print(f"error: not a folder: {args.folder}", file=sys.stderr)
        return 1
    return rename_jpgs(folder)


if __name__ == "__main__":
    sys.exit(main())

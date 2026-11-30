# Third-party Python packages of the chat's file tool

Added 2026-11-30 so that a PDF made in the chat (`scripts/write_file_tool.py`, `write_file`) keeps
bold and italic text, tables, lists, links, code and page numbers (live test
`output/prova-dal-vivo-2026-11-30`, item 2). Pinned with hashes in
`packaging/open-webui/requirements.txt` and installed into the chat bundle by
`scripts/bundle-open-webui.sh` (`uv pip install --require-hashes`), like every other package of
the chat; nothing is downloaded at run time. Their license texts are in `scripts/licenses/` and
are copied into the app (`Contents/Resources/licenses/`); the wheels' own `dist-info/licenses`
stay in the bundle's site-packages and `MANIFEST.tsv` lists them.

| Package | Version | License | sha256 (wheel used) |
|---|---|---|---|
| fpdf2 | 2.9.0 | LGPL-3.0-only | `e57f9eb183a61bbfc1a16ccb3eb68654f9ef3de0d9a78e37015a0df2eb29ab89` (py3-none-any) |
| fonttools | 4.68.0 | MIT | `f265c85432c398d86f26add143423924a4747879b2dce001a3ffe0a5fed30638` (cp312 macosx universal2) |

- fpdf2 is pure Python and ships as source in the bundle, so it can be replaced as the LGPL asks;
  Pillow (already in the bundle for Open WebUI) is its other dependency.
- fonttools subsets the embedded fonts. Its `LICENSE.external` covers test fonts it carries
  (SIL Open Font License 1.1), which Earendel does not use.
- Fonts: macOS's own Arial and Courier New TrueType files in `/System/Library/Fonts/Supplemental`
  (checked present on the development Mac, macOS 27; not checked on older macOS), embedded as subsets in each PDF, and Arial Unicode for signs
  Arial lacks. Without them the writer uses the PDF core fonts (WinAnsi: accents, «€», quotes and
  dashes still print); without fpdf2 it falls back to its plain writer.

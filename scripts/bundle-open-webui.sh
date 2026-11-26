#!/bin/bash
# The chat without Docker: Open WebUI 0.11.4 and its Python dependencies inside the app.
#   bundle-open-webui.sh <Resources> <signing identity>
# Needs <Resources>/python (bundle-python.sh) and uv at build time; nothing is downloaded when the
# app runs. Wheels come from PyPI, pinned with hashes in packaging/open-webui/requirements.txt,
# through uv's cache (a second build is offline), less the distributions packaging/open-webui/
# exclude.txt leaves out (scripts/chat_requirements.py). Writes <Resources>/open-webui/:
#   site-packages/  Open WebUI and its dependencies, with bytecode, every Mach-O signed
#   serve.py        the launcher earendel-host supervises (scripts/open_webui_serve.py)
#   MANIFEST.tsv    every distribution: name, version, license, size
#   PROVENANCE.txt  versions, hashes, sizes
# The Earendel files Docker mounted over Open WebUI's static/ folder go into its frontend's
# static/ folder: Open WebUI copies that folder into STATIC_DIR (Application Support) at start.
set -euo pipefail
resources="$1"
identity="$2"
cd "$(dirname "$0")/.."
python="${resources}/python/bin/python3"
requirements="packaging/open-webui/requirements.txt"
exclude="packaging/open-webui/exclude.txt"
dest="${resources}/open-webui"
uv_bin="${UV:-$(command -v uv || true)}"
if [ -z "$uv_bin" ]; then
  echo "uv is needed to build the chat bundle (brew install uv)." >&2
  exit 1
fi
rm -rf "$dest"
mkdir -p "$dest"
installed="$(mktemp -t earendel-chat-requirements)"
trap 'rm -f "$installed"' EXIT
"$python" -I -B scripts/chat_requirements.py "$requirements" "$exclude" > "$installed"
# --no-deps: the lock is already the full resolve, and an excluded distribution must not return as
# a dependency of one that stays.
MACOSX_DEPLOYMENT_TARGET=14.0 "$uv_bin" pip install --quiet --require-hashes --no-deps -r "$installed" \
  --python "$python" --python-platform aarch64-apple-darwin --target "${dest}/site-packages" \
  --no-compile --link-mode copy
site="${dest}/site-packages"
static="${site}/open_webui/frontend/static"
if [ ! -f "${site}/open_webui/__init__.py" ] || [ ! -d "$static" ]; then
  echo "Open WebUI is incomplete in ${site}." >&2
  exit 1
fi
# The frontend's source maps (74 MB) are read only by a browser's developer tools.
find "${site}/open_webui/frontend" -name '*.map' -type f -delete
# The distributions' own test suites (pandas/tests, numpy/*/tests, chromadb/test…, 63 MB): no code
# the chat runs imports them (tests/test_chat_bundle.py --trace-imports).
find "$site" -mindepth 2 -type d \( -name tests -o -name test \) -not -path "${site}/open_webui/*" -prune \
  -exec rm -rf {} +
# Earendel's fixes to the pinned version (scripts/patch_open_webui.py); a mismatch stops the build.
"$python" -I -B scripts/patch_open_webui.py "$site"
cp packaging/loader.js "${static}/loader.js"
cp packaging/brand/chat.css "${static}/custom.css"
for name in favicon.png favicon.svg favicon-96x96.png splash.png splash-dark.png logo.png \
  apple-touch-icon.png web-app-manifest-192x192.png web-app-manifest-512x512.png; do
  cp "packaging/brand/${name}" "${static}/${name}"
done
cp scripts/open_webui_serve.py "${dest}/serve.py"
# Read by serve.py (Open WebUI's CSV loader) and by the chat's search_document tool.
cp scripts/earendel_tabular.py "${site}/earendel_tabular.py"
cp scripts/earendel_media.py "${site}/earendel_media.py"
cp scripts/earendel_project_reply.py "${site}/earendel_project_reply.py"
# A console script carries the build machine's interpreter path; the host never runs them.
rm -rf "${site}/bin"
# Bytecode for the bundled 3.12, never checked against sources (the app is sealed, the child runs -B).
"$python" -I -B -m compileall -q -j 0 --invalidation-mode unchecked-hash "$site" >/dev/null || true
"$python" -I -B -m compileall -q --invalidation-mode unchecked-hash "${site}/open_webui" "${site}/earendel_project_reply.py" "${dest}/serve.py" >/dev/null
"$python" -I -B - "$site" "$dest" "$requirements" <<'PY'
import hashlib, os, sys
from importlib.metadata import distributions
from pathlib import Path
site, dest, requirements = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])

def license_of(meta):
    expression = meta.get('License-Expression')
    if expression:
        return expression
    classifiers = [c.split('::')[-1].strip() for c in meta.get_all('Classifier') or [] if c.startswith('License ::')]
    if classifiers:
        return '; '.join(classifiers)
    text = (meta.get('License') or '').strip().splitlines()
    return text[0][:80] if text else 'see license files'

def size_of(dist):
    total = 0
    for file in dist.files or []:
        path = Path(dist.locate_file(file))
        if path.is_file():
            total += path.stat().st_size
    return total

rows = sorted((d.metadata['Name'], d.version, license_of(d.metadata), size_of(d))
              for d in distributions(path=[str(site)]))
with open(dest / 'MANIFEST.tsv', 'w') as out:
    out.write('name\tversion\tlicense\tbytes\n')
    for row in rows:
        out.write('\t'.join(str(v) for v in row) + '\n')
total = sum(p.stat().st_size for p in site.rglob('*') if p.is_file() and not p.is_symlink())
digest = hashlib.sha256(requirements.read_bytes()).hexdigest()
(dest / 'PROVENANCE.txt').write_text(
    'Open WebUI 0.11.4 (Open WebUI License, branding clause: see open_webui-0.11.4.dist-info/licenses)\n'
    f'Python {sys.version.split()[0]} (bundled CPython), macOS 14+ arm64\n'
    f'Distributions: {len(rows)}\n'
    f'requirements.txt SHA256 {digest} (every wheel pinned by hash; left out: packaging/open-webui/exclude.txt)\n'
    f'site-packages bytes: {total}\n')
PY
# Sign each real Mach-O before sealing the app, as bundle-python.sh does.
"$python" -I -B - "$dest" "$identity" <<'PY'
from pathlib import Path
import subprocess, sys
from concurrent.futures import ThreadPoolExecutor
root, identity = Path(sys.argv[1]), sys.argv[2]
def macho(path):
    with path.open('rb') as f:
        return f.read(4) in (b'\xcf\xfa\xed\xfe', b'\xfe\xed\xfa\xcf', b'\xca\xfe\xba\xbe')
paths = [p for p in sorted(root.rglob('*')) if p.is_file() and not p.is_symlink() and macho(p)]
def sign(path):
    subprocess.run(['codesign', '--force', '--timestamp', '--options', 'runtime',
                    '--sign', identity, str(path)], check=True, capture_output=True)
with ThreadPoolExecutor(8) as pool:
    list(pool.map(sign, paths))
print(f'Signed {len(paths)} Mach-O files in the chat bundle')
PY
du -sh "$dest" | awk '{print "Chat bundle ready: " $1}'

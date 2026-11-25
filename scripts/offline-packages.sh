#!/usr/bin/env bash
# Earendel offline packages: fills <support>/offline-packages with the curated libraries a job can
# use without internet, from pinned lists with checksums kept in scripts/offline-packages/:
#   cargo/Cargo.lock          crates (versions + sha256) -> cargo/vendor + cargo/home/config.toml
#   python/wheels-cp312.txt   wheels for the app's bundled Python 3.12 -> python/cp312
#   python/wheels-cp315.txt   wheels for Homebrew's Python 3.15        -> python/cp315
#   npm/package-lock.json     npm tarballs (integrity hashes)           -> npm/cache
# Then writes MANIFEST.md (what is there, the exact lines to use) and manifest.json (name, version,
# licence of every package). Sources: crates.io, PyPI, registry.npmjs.org only. Re-running is safe.
#
# Usage: scripts/offline-packages.sh [cargo|python|npm|manifest|all]   (default all)
# Env:   EARENDEL_SUPPORT_DIR (default ~/Library/Application Support/Earendel)
#        EARENDEL_OFFLINE_PACKAGES_DIR to place the folder elsewhere (e.g. an external SSD).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)/offline-packages"
SUPPORT="${EARENDEL_SUPPORT_DIR:-$HOME/Library/Application Support/Earendel}"
OP="${EARENDEL_OFFLINE_PACKAGES_DIR:-$SUPPORT/offline-packages}"
WHAT="${1:-all}"
MIN_FREE_GB=60

need_space() {
  local free_gb
  free_gb=$(df -g "$(dirname "$OP")" | awk 'NR==2 {print $4}')
  if [ "$free_gb" -lt $((MIN_FREE_GB + 3)) ]; then
    echo "only ${free_gb} GB free on the disk of $OP; set EARENDEL_OFFLINE_PACKAGES_DIR to a larger disk" >&2
    exit 1
  fi
}

do_cargo() {
  mkdir -p "$OP/cargo/home"
  # --locked: exactly the versions and checksums in Cargo.lock; --versioned-dirs keeps two versions
  # of a crate side by side (rand 0.8 and 0.10).
  (cd "$HERE/cargo" && cargo vendor --locked --versioned-dirs --quiet "$OP/cargo/vendor" >/dev/null)
  cat >"$OP/cargo/home/config.toml" <<EOF
# Written by scripts/offline-packages.sh. Use with CARGO_HOME pointing at this folder.
[source.crates-io]
replace-with = "earendel-offline"

[source.earendel-offline]
directory = "$OP/cargo/vendor"

[net]
offline = true
EOF
  echo "cargo: $(ls "$OP/cargo/vendor" | wc -l | tr -d ' ') crates in $OP/cargo/vendor"
}

do_python() {
  for tag in cp312 cp315; do
    local list="$HERE/python/wheels-$tag.txt" dest="$OP/python/$tag"
    local ver="3.${tag#cp3}"
    mkdir -p "$dest"
    # Requirement lines only (the file's comments carry filename and licence for people).
    python3 -m pip download --quiet --no-deps --only-binary=:all: --require-hashes \
      --platform macosx_14_0_arm64 --python-version "$ver" --implementation cp \
      -d "$dest" -r "$list"
    echo "python $ver: $(ls "$dest" | wc -l | tr -d ' ') wheels in $dest"
  done
}

do_npm() {
  local work
  work="$(mktemp -d)"
  cp "$HERE/npm/package.json" "$work/"
  # A job's package.json has no lock: `npm install --offline` then needs each package's registry
  # metadata in the cache, which `npm ci` does not store. So: resolve from package.json with no lock
  # (that fetches every package's metadata into the cache),
  # then npm ci from that lock (stores the tarballs, integrity checked; no install scripts). The
  # metadata lists the versions current at fetch time, so the lock is re-resolved here and kept
  # beside the cache; a difference from the committed lock is reported, not hidden.
  (cd "$work" && npm install --package-lock-only --ignore-scripts --no-audit --no-fund --cache "$OP/npm/cache" >/dev/null \
    && npm ci --ignore-scripts --no-audit --no-fund --cache "$OP/npm/cache" >/dev/null)
  cp "$work/package-lock.json" "$OP/npm/package-lock.json"
  cmp -s "$work/package-lock.json" "$HERE/npm/package-lock.json" \
    || echo "npm: the registry moved since the committed lock; used lock saved as $OP/npm/package-lock.json (commit it after review)" >&2
  case "$work" in */tmp.*) rm -rf "$work" ;; esac  # only the mktemp folder made above
  echo "npm: cache in $OP/npm/cache ($(du -sh "$OP/npm/cache" | cut -f1))"
}

do_manifest() {
  python3 -I "$HERE/manifest.py" "$HERE" "$OP"
}

need_space
case "$WHAT" in
  cargo) do_cargo ;;
  python) do_python ;;
  npm) do_npm ;;
  manifest) do_manifest ;;
  all) do_cargo; do_python; do_npm; do_manifest ;;
  *) echo "usage: $0 [cargo|python|npm|manifest|all]" >&2; exit 2 ;;
esac

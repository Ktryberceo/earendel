#!/bin/bash
# Run on the clean commit that passed scripts/check.sh. Output must be a new directory.
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1
die() { echo "$*" >&2; exit 1; }
preflight() {
  local changes
  changes="$(git status --porcelain --untracked-files=all)"
  [[ -z "$changes" ]] || die "A clean checkout is required / Serve un checkout pulito: $changes"
  commit="$(git rev-parse HEAD)"
  version="$(tr -d '[:space:]' < VERSION)"
  [[ "$version" =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]] || die "Invalid VERSION / VERSION non valida"
  notes="docs/releases/$version.md"
  [[ -s "$notes" ]] || die "Missing release notes / Note di rilascio mancanti: $notes"
  dist="${EARENDEL_DIST_DIR:-dist/release-$version-${commit:0:8}}"
  mkdir -p "$(dirname "$dist")"
  mkdir "$dist" || die "Use a new output directory / Usare una nuova cartella: $dist"
  dist="$(cd "$dist" && pwd)"
  work="$dist/.candidate"
  mkdir "$work"
  app="$work/Earendel.app"
  archive="Earendel-$version.zip"
}
build_candidate() {
  EARENDEL_DIST_DIR="$work" bash scripts/build-mac-app.sh
}
check_inventory() {
  local prior=docs/third-party/release
  python3 packaging/release_inventory.py "$app/Contents/Resources" "$work/inventory"
  if ! diff -ru "$prior" "$work/inventory"; then
    diff -u <(gzip -dc "$prior/bundle-paths.txt.gz") <(gzip -dc "$work/inventory/bundle-paths.txt.gz") || true
    printf 'Review the diff, then update and commit / Verificare le differenze, aggiornare e registrare:\n  cp -R %q/. %q/\n  git add %q && git commit -m "chore: update release inventory"\n' "$work/inventory" "$prior" "$prior" >&2
    die "Run checks again and use a new directory / Ripetere i test e usare una nuova cartella."
  fi
}
check_notices() {
  cargo tree --manifest-path host/Cargo.toml --locked --offline --target aarch64-apple-darwin \
    -e normal --prefix none --format '{p}' -p earendel-verify -p earendel-data -p earendel-engine \
    -p earendel-setup -p earendel-documents > "$work/rust-tree.txt"
  python3 packaging/licences.py "$app/Contents/Resources" --cargo-tree "$work/rust-tree.txt"
}
verify_signatures() {
  codesign --verify --deep --strict "$app"
  python3 packaging/release_inventory.py "$app/Contents/Resources" --verify-runtime
}
notarize_candidate() {
  if [[ -n "${EARENDEL_NOTARY_PROFILE:-}" ]]; then
    # The existing script staples, validates the ticket, runs spctl and replaces the ZIP.
    bash scripts/notarize-mac-app.sh "$work"
    notary="Accepted, stapled and assessed / Accettata, ticket allegato e verificato"
  else
    notary="Notarization, stapler and Gatekeeper assessment skipped (no profile) / Notarizzazione, ticket e verifica Gatekeeper omessi (profilo assente)"
    echo "$notary"
  fi
}
checksum_archive() {
  (cd "$work" && shasum -a 256 "$archive" > "$archive.sha256" && shasum -a 256 -c "$archive.sha256")
}
write_release_notes() {
  {
    cat "$notes"
    printf '\n## Release build / Build di rilascio\n\nCommit: `%s`\n\n%s\n\n```text\n' "$commit" "$notary"
    cat "$work/$archive.sha256"
    sw_vers
    xcodebuild -version
    swiftc --version
    rustc --version
    cargo --version
    python3 --version
    printf '```\n'
  } > "$work/RELEASE.md"
}
deliver() {
  mv "$app" "$work/$archive" "$work/$archive.sha256" "$dist/"
  if [[ -n "${EARENDEL_NOTARY_PROFILE:-}" ]]; then mv "$work/notarization-$version.json" "$dist/"; fi
  mv "$work/RELEASE.md" "$dist/"
  rm -rf "$work"
  printf 'Release kit / Kit di rilascio: %s\n' "$dist"
}
preflight
trap 'echo "Release stopped / Rilascio interrotto: $work" >&2' ERR
build_candidate
check_inventory
check_notices
verify_signatures
notarize_candidate
checksum_archive
write_release_notes
deliver

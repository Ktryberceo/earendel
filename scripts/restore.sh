#!/bin/bash
# Put an encrypted archive back on this Mac.
# Takes a safety copy first. Leaves Ollama's models alone.
set -euo pipefail
export COPYFILE_DISABLE=1

cd "$(dirname "$0")/.."
EARENDEL_ROOT="$(pwd)"
export EARENDEL_ROOT
# shellcheck source=backup-common.sh
source "${EARENDEL_ROOT}/scripts/backup-common.sh"

usage() {
  echo "Usage: ./scripts/restore.sh --yes [archive.tar.gpg]" >&2
  echo "With no archive, the newest backup is used." >&2
}

yes=0
archive=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --yes) yes=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *)
      if [[ -n "$archive" ]]; then
        usage
        exit 2
      fi
      archive="$1"
      shift
      ;;
  esac
done

if [[ -z "$archive" ]]; then
  archive="$(earendel_latest_archive || true)"
fi
if [[ -z "$archive" || ! -f "$archive" ]]; then
  echo "No backup archive found." >&2
  exit 1
fi

if [[ "$yes" -ne 1 ]]; then
  echo "This replaces chats, documents, and the database with:"
  echo "$archive"
  echo "Run: ./scripts/restore.sh --yes"
  exit 2
fi

umask 077
earendel_lock
export EARENDEL_LOCK_HELD=1

WORK=""
webui_stopped=0
qdrant_stopped=0
rolling_back=0

bring_back() {
  if [[ "$qdrant_stopped" -eq 1 || "$webui_stopped" -eq 1 ]]; then
    docker compose start qdrant open-webui >&2 || return 1
    earendel_wait_healthy || return 1
    qdrant_stopped=0
    webui_stopped=0
  fi
}

cleanup() {
  local status=$?
  bring_back || true
  if [[ -n "$WORK" ]]; then
    rm -rf "$WORK"
  fi
  earendel_unlock
  exit "$status"
}
trap cleanup EXIT

earendel_require_stack
earendel_ensure_key

WORK="$(earendel_make_work)"
cp "$archive" "${WORK}/chosen.tar.gpg"
chmod 600 "${WORK}/chosen.tar.gpg"

echo "Taking a safety copy before restore." >&2
safety_line="$("${EARENDEL_ROOT}/scripts/backup.sh")"
safety="${safety_line#backup: }"
if [[ ! -f "$safety" ]]; then
  echo "Safety copy failed." >&2
  exit 1
fi
echo "Safety copy: ${safety}" >&2

prepare_stage() {
  local src="$1" dest="$2"
  earendel_decrypt "$src" "$dest" || return 1
  python3 - "$dest" <<'PY' || return 1
import pathlib, sys
stage = pathlib.Path(sys.argv[1])
allowed = {
    "manifest.json",
    "checksums.sha256",
    "postgres.dump",
    "chats.json",
    "open-webui.tar",
    "qdrant.tar",
}
found = {path.name for path in stage.iterdir() if path.name != "."}
if found != allowed:
    raise SystemExit("archive contents are not an Earendel backup")
import tarfile
for name in ("open-webui.tar", "qdrant.tar"):
    with tarfile.open(stage / name) as bundle:
        for member in bundle.getmembers():
            parts = member.name.split("/")
            if member.name.startswith("/") or ".." in parts:
                raise SystemExit("archive contains an unsafe path")
PY
  if ! (cd "$dest" && shasum -a 256 -c checksums.sha256 >/dev/null); then
    echo "Archive checksum failed." >&2
    return 1
  fi
  python3 - "$dest/manifest.json" <<'PY' || return 1
import json, sys
manifest = json.load(open(sys.argv[1]))
if manifest.get("format") != 1:
    raise SystemExit("This restore understands backup format 1.")
PY
}

restore_postgres() {
  local dump="$1"
  docker exec earendel-postgres dropdb -U earendel --force --if-exists earendel >/dev/null || return 1
  docker exec earendel-postgres createdb -U earendel earendel || return 1
  docker exec -i earendel-postgres pg_restore \
    -U earendel -d earendel --no-owner --no-acl --exit-on-error --single-transaction \
    <"$dump" || return 1
}

restore_files() {
  local bundle="$1"
  local root="${EARENDEL_ROOT}/data/open-webui"
  local prev="${WORK}/open-webui.prev"
  rm -rf "$prev"
  mkdir -p "$prev" "$root"
  find "$root" -mindepth 1 -maxdepth 1 -exec mv {} "$prev/" \;
  if ! tar -C "$root" -xf "$bundle"; then
    find "$root" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
    find "$prev" -mindepth 1 -maxdepth 1 -exec mv {} "$root/" \;
    return 1
  fi
}

restore_qdrant() {
  local bundle="$1" image="$2"
  local bundle_dir bundle_name
  bundle_dir="$(cd "$(dirname "$bundle")" && pwd)" || return 1
  bundle_name="$(basename "$bundle")"
  docker run --rm \
    -v earendel_qdrant:/qdrant/storage:ro \
    -v "${WORK}:/backup" \
    --entrypoint tar \
    "$image" \
    -C /qdrant/storage -cf /backup/qdrant.prev.tar . || return 1
  docker run --rm \
    -v earendel_qdrant:/qdrant/storage \
    --entrypoint bash \
    "$image" \
    -c 'find /qdrant/storage -mindepth 1 -delete' || return 1
  if ! docker run --rm \
    -v earendel_qdrant:/qdrant/storage \
    -v "${bundle_dir}:/backup:ro" \
    --entrypoint tar \
    "$image" \
    -C /qdrant/storage -xf "/backup/${bundle_name}"; then
    docker run --rm \
      -v earendel_qdrant:/qdrant/storage \
      -v "${WORK}:/backup:ro" \
      --entrypoint tar \
      "$image" \
      -C /qdrant/storage -xf /backup/qdrant.prev.tar
    return 1
  fi
}

apply_stage() {
  local stage="$1"
  local qd_image
  qd_image="$(docker inspect -f '{{.Config.Image}}' earendel-qdrant)" || return 1
  docker compose stop open-webui >&2 || return 1
  webui_stopped=1
  restore_postgres "${stage}/postgres.dump" || return 1
  restore_files "${stage}/open-webui.tar" || return 1
  docker compose stop qdrant >&2 || return 1
  qdrant_stopped=1
  restore_qdrant "${stage}/qdrant.tar" "$qd_image" || return 1
  bring_back || return 1
  python3 "${EARENDEL_ROOT}/scripts/backup-state.py" \
    --output "${WORK}/live-state.json" \
    --files-root "${EARENDEL_ROOT}/data/open-webui" || return 1
  python3 - "${stage}/manifest.json" "${WORK}/live-state.json" <<'PY' || return 1
import json, sys
manifest = json.load(open(sys.argv[1]))
live = json.load(open(sys.argv[2]))
problems = []
for key in ("users", "chats", "messages"):
    if live[key] != manifest[key]:
        problems.append(f"{key} {live[key]} != {manifest[key]}")
if live["files"] != manifest["files"]:
    problems.append("documents differ")
if live["qdrant"] != manifest["qdrant"]:
    problems.append("vectors differ")
if problems:
    raise SystemExit("restore check failed: " + ", ".join(problems))
print(
    f"restored accounts={live['users']} chats={live['chats']} "
    f"messages={live['messages']} files={len(live['files'])}"
)
PY
}

mkdir -p "${WORK}/stage"
set +e
prepare_stage "${WORK}/chosen.tar.gpg" "${WORK}/stage"
prepare_status=$?
set -e
if [[ "$prepare_status" -ne 0 ]]; then
  exit 1
fi

echo "Restoring chats, documents, and the database." >&2
set +e
apply_stage "${WORK}/stage"
apply_status=$?
set -e
if [[ "$apply_status" -ne 0 ]]; then
  echo "Restore failed. Putting the safety copy back." >&2
  rolling_back=1
  mkdir -p "${WORK}/safety"
  set +e
  prepare_stage "$safety" "${WORK}/safety"
  prepare_status=$?
  set -e
  if [[ "$prepare_status" -ne 0 ]]; then
    echo "Rollback failed. Safety copy: ${safety}" >&2
    exit 1
  fi
  set +e
  apply_stage "${WORK}/safety"
  apply_status=$?
  set -e
  if [[ "$apply_status" -ne 0 ]]; then
    echo "Rollback failed. Safety copy: ${safety}" >&2
    exit 1
  fi
  echo "Running copy matches the safety archive." >&2
  exit 1
fi

echo "Restore finished." >&2

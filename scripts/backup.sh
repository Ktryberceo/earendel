#!/bin/bash
# Copy chats, documents, and the database into one encrypted archive.
# Pauses the chat while the copy runs. Leaves Ollama's models alone.
set -euo pipefail
export COPYFILE_DISABLE=1

if [[ -z "${EARENDEL_ROOT:-}" ]]; then
  cd "$(dirname "$0")/.."
  EARENDEL_ROOT="$(pwd)"
  export EARENDEL_ROOT
else
  cd "$EARENDEL_ROOT"
fi
# shellcheck source=backup-common.sh
source "${EARENDEL_ROOT}/scripts/backup-common.sh"

umask 077
locked=0
if [[ "${EARENDEL_LOCK_HELD:-}" != "1" ]]; then
  earendel_lock
  locked=1
fi

WORK=""
webui_stopped=0
qdrant_stopped=0

bring_back() {
  if [[ "$qdrant_stopped" -eq 1 || "$webui_stopped" -eq 1 ]]; then
    docker compose start qdrant open-webui >&2
    earendel_wait_healthy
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
  if [[ "$locked" -eq 1 ]]; then
    earendel_unlock
  fi
  exit "$status"
}
trap cleanup EXIT

if ! command -v gpg >/dev/null 2>&1; then
  echo "GnuPG is not installed, so the archive cannot be written." >&2
  exit 1
fi
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is not installed, so the archive cannot be written." >&2
  exit 1
fi

earendel_require_stack
earendel_ensure_key
WORK="$(earendel_make_work)"

echo "Pausing the chat to copy it." >&2
docker compose stop open-webui >&2
webui_stopped=1

docker exec earendel-postgres pg_dump -U earendel -d earendel -Fc --no-owner --no-acl \
  >"${WORK}/postgres.dump"
if [[ ! -s "${WORK}/postgres.dump" ]]; then
  echo "Postgres dump is empty." >&2
  exit 1
fi

docker exec -i earendel-postgres psql -U earendel -d earendel -v ON_ERROR_STOP=1 -Atq \
  >"${WORK}/chats.json" <<'SQL'
SELECT json_build_object(
  'chats', COALESCE((SELECT json_agg(to_jsonb(c) ORDER BY c.created_at) FROM chat AS c), '[]'::json),
  'messages', COALESCE((SELECT json_agg(to_jsonb(m) ORDER BY m.created_at) FROM chat_message AS m), '[]'::json),
  'files', COALESCE((
    SELECT json_agg(json_build_object(
      'id', f.id,
      'filename', f.filename,
      'hash', f.hash,
      'path', f.path,
      'created_at', f.created_at
    ) ORDER BY f.created_at)
    FROM file AS f
  ), '[]'::json)
);
SQL

python3 "${EARENDEL_ROOT}/scripts/backup-state.py" \
  --output "${WORK}/state.json" \
  --files-root "${EARENDEL_ROOT}/data/open-webui"

tar -C "${EARENDEL_ROOT}/data/open-webui" -cf "${WORK}/open-webui.tar" .

echo "Copying document vectors." >&2
docker compose stop qdrant >&2
qdrant_stopped=1
qd_image="$(docker inspect -f '{{.Config.Image}}' earendel-qdrant)"
docker run --rm \
  -v earendel_qdrant:/qdrant/storage:ro \
  -v "${WORK}:/backup" \
  --entrypoint tar \
  "$qd_image" \
  -C /qdrant/storage -cf /backup/qdrant.tar .
if [[ ! -s "${WORK}/qdrant.tar" ]]; then
  echo "Qdrant archive is empty." >&2
  exit 1
fi

python3 - "${WORK}" "${EARENDEL_ROOT}/VERSION" <<'PY'
import hashlib
import json
import pathlib
import sys
from datetime import datetime, timezone

work = pathlib.Path(sys.argv[1])
version = pathlib.Path(sys.argv[2]).read_text().strip()
state = json.loads((work / "state.json").read_text())
names = ("postgres.dump", "chats.json", "open-webui.tar", "qdrant.tar")
payloads = {}
lines = []
for name in names:
    digest = hashlib.sha256((work / name).read_bytes()).hexdigest()
    payloads[name] = digest
    lines.append(f"{digest}  {name}")
(work / "checksums.sha256").write_text("\n".join(lines) + "\n")
manifest = {
    "format": 1,
    "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "earendel": version,
    "includes": ["postgres.dump", "chats.json", "open-webui", "qdrant"],
    "leaves_in_place": ["ollama models", ".env"],
    "users": state["users"],
    "chats": state["chats"],
    "messages": state["messages"],
    "files": state["files"],
    "qdrant": state["qdrant"],
    "payloads": payloads,
}
(work / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
(work / "state.json").unlink()
PY

bring_back
echo "Chat is open again." >&2

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
payload="${WORK}/payload.tar"
tar -C "$WORK" -cf "$payload" \
  manifest.json checksums.sha256 postgres.dump chats.json open-webui.tar qdrant.tar

out="$(earendel_backup_dir)/earendel-${stamp}.tar.gpg"
earendel_encrypt "$payload" "$out"
rm -f "$payload"

mkdir -p "${WORK}/verify"
earendel_decrypt "$out" "${WORK}/verify"
if ! (cd "${WORK}/verify" && shasum -a 256 -c checksums.sha256 >/dev/null); then
  rm -f "$out"
  echo "The archive failed its checksum." >&2
  exit 1
fi
rm -rf "${WORK}/verify"
earendel_prune

printf 'backup: %s\n' "$out"

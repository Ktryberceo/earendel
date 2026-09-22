#!/bin/bash
# Restore the newest archive onto empty Postgres and Qdrant, then compare.
# The running chat is copied, not replaced.
set -euo pipefail
export COPYFILE_DISABLE=1

cd "$(dirname "$0")/.."
EARENDEL_ROOT="$(pwd)"
export EARENDEL_ROOT
# shellcheck source=backup-common.sh
source "${EARENDEL_ROOT}/scripts/backup-common.sh"

umask 077
earendel_lock
export EARENDEL_LOCK_HELD=1

WORK=""
cleanup() {
  local status=$?
  docker rm -f earendel-backup-pg earendel-backup-qd >/dev/null 2>&1 || true
  docker volume rm earendel-backup-pg earendel-backup-qd >/dev/null 2>&1 || true
  docker network rm earendel-backup-check >/dev/null 2>&1 || true
  if [[ -n "$WORK" ]]; then
    rm -rf "$WORK"
  fi
  earendel_unlock
  exit "$status"
}
trap cleanup EXIT

earendel_require_stack

docker rm -f earendel-backup-pg earendel-backup-qd >/dev/null 2>&1 || true
docker volume rm earendel-backup-pg earendel-backup-qd >/dev/null 2>&1 || true
docker network rm earendel-backup-check >/dev/null 2>&1 || true

WORK="$(earendel_make_work)"
line="$("${EARENDEL_ROOT}/scripts/backup.sh")"
archive="${line#backup: }"
if [[ ! -f "$archive" ]]; then
  echo "Backup failed." >&2
  exit 1
fi

python3 "${EARENDEL_ROOT}/scripts/backup-state.py" \
  --output "${WORK}/live.json" \
  --files-root "${EARENDEL_ROOT}/data/open-webui"

earendel_decrypt "$archive" "${WORK}/stage"
if ! (cd "${WORK}/stage" && shasum -a 256 -c checksums.sha256 >/dev/null); then
  echo "Archive checksum failed." >&2
  exit 1
fi

python3 - "${WORK}/stage" <<'PY'
import pathlib, sys, tarfile
stage = pathlib.Path(sys.argv[1])
allowed = {
    "manifest.json",
    "checksums.sha256",
    "postgres.dump",
    "chats.json",
    "open-webui.tar",
    "qdrant.tar",
}
found = {path.name for path in stage.iterdir()}
if found != allowed:
    raise SystemExit("archive contents are not an Earendel backup")
for name in ("open-webui.tar", "qdrant.tar"):
    with tarfile.open(stage / name) as bundle:
        for member in bundle.getmembers():
            parts = member.name.split("/")
            if member.name.startswith("/") or ".." in parts:
                raise SystemExit("archive contains an unsafe path")
PY

mkdir -p "${WORK}/files"
tar -C "${WORK}/files" -xf "${WORK}/stage/open-webui.tar"

pg_image="$(docker inspect -f '{{.Config.Image}}' earendel-postgres)"
qd_image="$(docker inspect -f '{{.Config.Image}}' earendel-qdrant)"
pw="$(openssl rand -hex 16)"
printf 'POSTGRES_PASSWORD=%s\nPOSTGRES_USER=earendel\nPOSTGRES_DB=earendel\n' "$pw" >"${WORK}/pg.env"
chmod 600 "${WORK}/pg.env"
unset pw

docker volume create earendel-backup-pg >/dev/null
docker run -d --name earendel-backup-pg \
  --env-file "${WORK}/pg.env" \
  -v earendel-backup-pg:/var/lib/postgresql/data \
  "$pg_image" >/dev/null

ready=0
for _ in $(seq 1 40); do
  if docker exec earendel-backup-pg pg_isready -U earendel -d earendel >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 1
done
if [[ "$ready" -ne 1 ]]; then
  echo "Empty Postgres did not start." >&2
  exit 1
fi

docker exec -i earendel-backup-pg pg_restore \
  -U earendel -d earendel --no-owner --no-acl --exit-on-error --single-transaction \
  <"${WORK}/stage/postgres.dump"

docker volume create earendel-backup-qd >/dev/null
docker run --rm \
  -v earendel-backup-qd:/qdrant/storage \
  -v "${WORK}/stage:/backup:ro" \
  --entrypoint tar \
  "$qd_image" \
  -C /qdrant/storage -xf /backup/qdrant.tar
docker network create earendel-backup-check >/dev/null
docker run -d --name earendel-backup-qd \
  --network earendel-backup-check \
  -v earendel-backup-qd:/qdrant/storage \
  "$qd_image" >/dev/null

ready=0
for _ in $(seq 1 40); do
  if docker exec earendel-backup-qd bash -c 'exec 3<>/dev/tcp/127.0.0.1/6333' 2>/dev/null; then
    ready=1
    break
  fi
  sleep 1
done
if [[ "$ready" -ne 1 ]]; then
  echo "Empty Qdrant did not start." >&2
  exit 1
fi

python3 "${EARENDEL_ROOT}/scripts/backup-state.py" \
  --output "${WORK}/restored.json" \
  --postgres-container earendel-backup-pg \
  --qdrant-host earendel-backup-qd \
  --network earendel-backup-check \
  --files-root "${WORK}/files"
python3 "${EARENDEL_ROOT}/scripts/check-backup.py" \
  --manifest "${WORK}/stage/manifest.json" \
  --chats "${WORK}/stage/chats.json" \
  --restored "${WORK}/restored.json" \
  --live "${WORK}/live.json"

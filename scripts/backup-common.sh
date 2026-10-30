# Shared paths for Earendel backups. Sourced, not executed.
# shellcheck shell=bash

earendel_support() {
  printf '%s\n' "${HOME}/Library/Application Support/Earendel"
}

earendel_backup_dir() {
  printf '%s/backups\n' "$(earendel_support)"
}

earendel_key_file() {
  printf '%s/backup.key\n' "$(earendel_support)"
}

earendel_ensure_dirs() {
  local support backup_dir
  support="$(earendel_support)"
  backup_dir="$(earendel_backup_dir)"
  mkdir -p "$support" "$backup_dir"
  chmod 700 "$support" "$backup_dir"
}

earendel_ensure_key() {
  local key
  key="$(earendel_key_file)"
  earendel_ensure_dirs
  if [[ ! -f "$key" ]]; then
    umask 077
    openssl rand -hex 32 >"$key"
    chmod 600 "$key"
  fi
  chmod 600 "$key"
}

# The steps that were Python (state, tar checks, manifest, comparisons) are earendel-setup
# subcommands: EARENDEL_SETUP, beside these scripts, the checkout's build, then the installed app.
earendel_setup() {
  local candidate
  for candidate in "${EARENDEL_SETUP:-}" "${EARENDEL_ROOT}/scripts/earendel-setup" \
    "${EARENDEL_ROOT}/host/target/release/earendel-setup" "${EARENDEL_ROOT}/host/target/debug/earendel-setup" \
    "${EARENDEL_APP:-/Applications/Earendel.app}/Contents/Resources/earendel-setup"; do
    if [[ -n "$candidate" && -x "$candidate" ]]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  echo "earendel-setup is missing: build it (cd host && cargo build --release -p earendel-setup) or set EARENDEL_SETUP." >&2
  return 1
}

earendel_lock() {
  local dir pid
  if [[ "${EARENDEL_LOCK_HELD:-}" == "1" ]]; then
    return 0
  fi
  earendel_ensure_dirs
  dir="$(earendel_support)/backup.lock"
  if [[ -d "$dir" ]]; then
    pid="$(cat "$dir/pid" 2>/dev/null || true)"
    if [[ -n "${pid}" ]] && kill -0 "$pid" 2>/dev/null; then
      echo "A backup is already running." >&2
      exit 1
    fi
    rm -rf "$dir"
  fi
  mkdir "$dir"
  echo $$ >"$dir/pid"
}

earendel_unlock() {
  rm -rf "$(earendel_support)/backup.lock"
}

# The chat's files are in the host folder mounted as Open WebUI's data, wherever the scripts run
# from: run from the repository, EARENDEL_ROOT is the code, not the app's data (S4, 2026-10-29).
earendel_files_root() {
  local mounted
  mounted="$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/app/backend/data"}}{{.Source}}{{end}}{{end}}' \
    earendel-open-webui 2>/dev/null || true)"
  if [[ -n "$mounted" && -d "$mounted" ]]; then
    printf '%s\n' "$mounted"
  else
    printf '%s/data/open-webui\n' "${EARENDEL_ROOT}"
  fi
}

# The app's support folder has no VERSION file; the archive then records "unknown".
earendel_version() {
  if [[ -f "${EARENDEL_ROOT}/VERSION" ]]; then
    tr -d '[:space:]' <"${EARENDEL_ROOT}/VERSION"
    printf '\n'
  else
    printf 'unknown\n'
  fi
}

earendel_make_work() {
  local parent dir
  parent="${EARENDEL_ROOT}/data/.backup-work"
  mkdir -p "$parent"
  chmod 700 "$parent"
  dir="$(mktemp -d "${parent}/work.XXXXXX")"
  chmod 700 "$dir"
  printf '%s\n' "$dir"
}

earendel_encrypt() {
  local src="$1" dest="$2"
  umask 077
  gpg --batch --yes --quiet --pinentry-mode loopback --no-symkey-cache \
    --passphrase-file "$(earendel_key_file)" \
    --symmetric --cipher-algo AES256 \
    --output "$dest" \
    "$src"
  chmod 600 "$dest"
}

earendel_decrypt() {
  local src="$1" dest="$2" spool
  if ! command -v gpg >/dev/null 2>&1; then
    echo "GnuPG is not installed, so the archive cannot be opened." >&2
    return 1
  fi
  mkdir -p "$dest"
  chmod 700 "$dest"
  spool="$(mktemp)"
  chmod 600 "$spool"
  if ! gpg --batch --yes --quiet --pinentry-mode loopback --no-symkey-cache \
    --passphrase-file "$(earendel_key_file)" \
    --decrypt "$src" >"$spool"; then
    rm -f "$spool"
    return 1
  fi
  if ! "$(earendel_setup)" backup-extract extract "$spool" "$dest" --outer; then
    rm -f "$spool"
    return 1
  fi
  rm -f "$spool"
}

earendel_latest_archive() {
  find "$(earendel_backup_dir)" -maxdepth 1 -type f -name 'earendel-20*.tar.gpg' | sort | tail -n 1
}

earendel_prune() {
  local -a old=()
  local f count keep remove i
  while IFS= read -r f; do
    [[ -n "$f" ]] || continue
    old+=("$f")
  done < <(find "$(earendel_backup_dir)" -maxdepth 1 -type f -name 'earendel-20*.tar.gpg' | sort)
  count="${#old[@]}"
  keep=14
  if (( count > keep )); then
    remove=$((count - keep))
    for ((i = 0; i < remove; i++)); do
      rm -f "${old[$i]}"
    done
  fi
}

earendel_require_stack() {
  local name running
  for name in earendel-postgres earendel-qdrant earendel-open-webui; do
    running="$(docker inspect -f '{{.State.Running}}' "$name" 2>/dev/null || echo false)"
    if [[ "$running" != "true" ]]; then
      echo "Start Earendel first: docker compose up -d" >&2
      exit 1
    fi
  done
}

earendel_wait_healthy() {
  local name status i
  for name in earendel-postgres earendel-qdrant earendel-open-webui; do
    status="missing"
    for i in $(seq 1 90); do
      status="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$name" 2>/dev/null || echo missing)"
      if [[ "$status" == "healthy" ]]; then
        break
      fi
      sleep 1
    done
    if [[ "$status" != "healthy" ]]; then
      echo "${name} is ${status}." >&2
      return 1
    fi
  done
}

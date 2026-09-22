#!/bin/bash
# Installs and starts Earendel on a Mac.
# The same script runs from the repo (./scripts/first-run.sh) and from Earendel.app.
set -euo pipefail

export PATH="/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="${EARENDEL_ROOT:-}"
if [ -z "$ROOT" ]; then
  if [ -f "${SCRIPT_DIR}/../docker-compose.yml" ]; then
    ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
  else
    ROOT="${HOME}/Library/Application Support/Earendel"
  fi
fi

CHAT_URL="http://127.0.0.1:3000"
CACHE="${HOME}/Library/Caches/Earendel"
CREATED_ENV=0
email=""
admin=""

note() {
  printf '%s\n' "$1" >&2
}

trap 'note "Qualcosa è andato storto. Chiudi questa finestra e fai di nuovo doppio clic su Earendel: riprende da dove era arrivato."' ERR

if [ "$(uname -s)" != "Darwin" ]; then
  note "Earendel, in questa versione, si installa su un Mac."
  exit 1
fi

note "Ciao."
note "Preparo Earendel su questo Mac. La prima volta può volerci un po'."
note "Lascia questa finestra aperta."

chat_is_up() {
  curl -sf -o /dev/null --max-time 3 "${CHAT_URL}/"
}

open_chat() {
  open "${CHAT_URL}"
}

as_admin() {
  osascript - "$@" <<'EOF'
on run argv
  do shell script (item 1 of argv) with administrator privileges
end run
EOF
}

download() {
  local url="$1"
  local dest="$2"
  if [ -f "$dest" ]; then
    return 0
  fi
  mkdir -p "$(dirname "$dest")"
  if ! curl -fL --retry 3 --retry-delay 2 -C - --progress-bar -o "${dest}.partial" "$url"; then
    rm -f "${dest}.partial"
    curl -fL --retry 3 --retry-delay 2 --progress-bar -o "${dest}.partial" "$url"
  fi
  mv "${dest}.partial" "$dest"
}

detach_mount() {
  local mount="$1"
  if [ -n "$mount" ]; then
    hdiutil detach "$mount" >/dev/null 2>&1 || hdiutil detach -force "$mount" >/dev/null 2>&1 || true
  fi
}

mount_dmg() {
  local dmg="$1"
  local mount
  mount="$(hdiutil attach -nobrowse -readonly "$dmg" | awk '/\/Volumes\// { found=$NF } END { print found }')"
  if [ -z "$mount" ] || [ ! -d "$mount" ]; then
    return 1
  fi
  printf '%s\n' "$mount"
}

install_docker() {
  local arch url dmg mount install_bin
  case "$(uname -m)" in
    arm64) arch="arm64" ;;
    x86_64) arch="amd64" ;;
    *)
      note "Questo Mac non è supportato."
      exit 1
      ;;
  esac
  url="https://desktop.docker.com/mac/main/${arch}/Docker.dmg"
  dmg="${CACHE}/Docker.dmg"
  note "Manca Docker. Lo scarico."
  note "Il Mac ti chiederà la password del computer: è quella che usi per installare i programmi."
  download "$url" "$dmg"
  if ! mount="$(mount_dmg "$dmg")"; then
    rm -f "$dmg"
    note "Non sono riuscito ad aprire il file scaricato. Al prossimo tentativo lo scarico di nuovo."
    exit 1
  fi
  install_bin="$(find "$mount" -maxdepth 4 -type f -path '*/MacOS/install' -print -quit || true)"
  if [ -z "$install_bin" ]; then
    detach_mount "$mount"
    note "Il file di Docker non è quello che mi aspettavo."
    exit 1
  fi
  if ! as_admin "$(printf '%q' "$install_bin") --accept-license --user $(printf '%q' "$(id -un)")"; then
    detach_mount "$mount"
    note "Senza la password del computer non posso installare Docker."
    exit 1
  fi
  detach_mount "$mount"
  rm -f "$dmg"
}

ensure_docker() {
  if ! command -v docker >/dev/null 2>&1; then
    if [ -d /Applications/Docker.app ]; then
      note "Finisco l'installazione di Docker."
      if ! as_admin "/Applications/Docker.app/Contents/MacOS/install --accept-license --user $(printf '%q' "$(id -un)")"; then
        note "Senza la password del computer non posso finire l'installazione di Docker."
        exit 1
      fi
    else
      install_docker
    fi
  fi
  if docker info >/dev/null 2>&1; then
    return 0
  fi
  note "Avvio Docker."
  open -a Docker || true
  note "Se si è aperta una finestra di Docker, segui le sue richieste. Io aspetto."
  local i=0
  while [ "$i" -lt 150 ]; do
    if docker info >/dev/null 2>&1; then
      return 0
    fi
    i=$((i + 1))
    if [ $((i % 8)) -eq 0 ]; then
      note "Aspetto che Docker sia pronto."
    fi
    sleep 2
  done
  note "Docker non è partito. Aprilo dalle app, aspetta che sia pronto, e fai di nuovo doppio clic su Earendel."
  exit 1
}

install_ollama() {
  local dmg mount app
  dmg="${CACHE}/Ollama.dmg"
  note "Manca Ollama. Lo scarico."
  download "https://ollama.com/download/Ollama.dmg" "$dmg"
  if ! mount="$(mount_dmg "$dmg")"; then
    rm -f "$dmg"
    note "Non sono riuscito ad aprire il file scaricato. Al prossimo tentativo lo scarico di nuovo."
    exit 1
  fi
  app="$(find "$mount" -maxdepth 2 -type d -name 'Ollama.app' -print -quit || true)"
  if [ -z "$app" ]; then
    detach_mount "$mount"
    note "Il file di Ollama non è quello che mi aspettavo."
    exit 1
  fi
  if ! as_admin "rm -rf /Applications/Ollama.app && cp -R $(printf '%q' "$app") /Applications/Ollama.app && xattr -dr com.apple.quarantine /Applications/Ollama.app"; then
    detach_mount "$mount"
    note "Senza la password del computer non posso installare Ollama."
    exit 1
  fi
  detach_mount "$mount"
  rm -f "$dmg"
}

ollama_bin() {
  if command -v ollama >/dev/null 2>&1; then
    command -v ollama
    return 0
  fi
  if [ -x /Applications/Ollama.app/Contents/Resources/ollama ]; then
    printf '%s\n' /Applications/Ollama.app/Contents/Resources/ollama
    return 0
  fi
  return 1
}

ensure_ollama() {
  if [ ! -d /Applications/Ollama.app ]; then
    install_ollama
  fi
  local limits="${SCRIPT_DIR}/install-ollama-limits.sh"
  if [ -f "$limits" ]; then
    bash "$limits" >/dev/null
    note "Ho messo un limite alla memoria, così il Mac resta usabile."
  fi
  export OLLAMA_CONTEXT_LENGTH=8192
  export OLLAMA_MAX_LOADED_MODELS=1
  export OLLAMA_KEEP_ALIVE=5m
  if curl -sf --max-time 3 http://127.0.0.1:11434/api/version >/dev/null; then
    return 0
  fi
  note "Avvio Ollama."
  open -a Ollama
  local i=0
  while [ "$i" -lt 30 ]; do
    if curl -sf --max-time 3 http://127.0.0.1:11434/api/version >/dev/null; then
      return 0
    fi
    i=$((i + 1))
    sleep 2
  done
  note "Ollama non risponde. Aprilo dalle app e fai di nuovo doppio clic su Earendel."
  exit 1
}

pull_model() {
  local name="$1"
  local bin
  bin="$(ollama_bin)"
  if "$bin" show "$name" >/dev/null 2>&1; then
    note "Già presente: ${name}"
    return 0
  fi
  note "Scarico ${name}. È un file grande."
  "$bin" pull "$name"
}

ensure_database() {
  local i=0
  while [ "$i" -lt 30 ]; do
    if docker exec earendel-postgres psql -U earendel -d earendel -c 'SELECT 1' >/dev/null 2>&1; then
      return 0
    fi
    i=$((i + 1))
    sleep 2
  done
  note "Sistemo il database."
  docker exec earendel-postgres createdb -U earendel earendel
  docker restart earendel-open-webui >/dev/null
}

wait_for_chat() {
  local i=0
  while [ "$i" -lt 90 ]; do
    if chat_is_up; then
      return 0
    fi
    i=$((i + 1))
    if [ $((i % 5)) -eq 0 ]; then
      note "Aspetto che la chat sia pronta."
    fi
    sleep 2
  done
  note "La chat non si è aperta. Fai di nuovo doppio clic su Earendel."
  exit 1
}

containers_exist() {
  [ -n "$(docker ps -a --filter 'name=^earendel-open-webui$' --format '{{.Names}}')" ]
}

ensure_searxng_settings() {
  local dest="${ROOT}/searxng/settings.yml"
  local template=""
  local secret
  if [ -f "${ROOT}/searxng/settings.yml.template" ]; then
    template="${ROOT}/searxng/settings.yml.template"
  elif [ -f "${SCRIPT_DIR}/searxng-settings.yml" ]; then
    template="${SCRIPT_DIR}/searxng-settings.yml"
  fi
  if [ -f "$dest" ]; then
    return 0
  fi
  if [ -z "$template" ]; then
    note "Manca la configurazione della ricerca web."
    exit 1
  fi
  mkdir -p "${ROOT}/searxng"
  secret="$(openssl rand -hex 32)"
  sed "s/__SECRET__/${secret}/" "$template" > "$dest"
  chmod 600 "$dest"
}

start_existing() {
  note "Earendel c'è già. Lo riaccendo."
  ensure_ollama
  pull_model qwen3:4b
  pull_model qwen3-embedding:4b
  if [ -f "${ROOT}/docker-compose.yml" ]; then
    ensure_searxng_settings
    docker compose --project-directory "$ROOT" -f "${ROOT}/docker-compose.yml" up -d
  else
    docker start earendel-postgres earendel-qdrant earendel-open-webui >/dev/null
    if [ -n "$(docker ps -a --filter 'name=^earendel-searxng$' --format '{{.Names}}')" ]; then
      docker start earendel-searxng >/dev/null
    fi
  fi
  ensure_database
  wait_for_chat
  open_chat
  note "Ho aperto la chat nel browser. Puoi chiudere questa finestra."
}

ask_name() {
  local answer
  answer="$(osascript <<'EOF'
try
  set r to display dialog "Come ti chiami?" default answer "Utente" buttons {"Continua"} default button "Continua" with title "Earendel"
  return text returned of r
on error
  return "__cancel__"
end try
EOF
)"
  if [ "$answer" = "__cancel__" ]; then
    printf '%s' "$answer"
    return 0
  fi
  answer="$(printf '%s' "$answer" | tr -cd '[:alnum:][:space:]-' | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
  if [ -z "$answer" ]; then
    answer="Utente"
  fi
  printf '%s' "$answer"
}

write_env() {
  local name="$1"
  local slug pw secret
  slug="$(printf '%s' "$name" | tr '[:upper:]' '[:lower:]' | LC_ALL=C tr -cd 'abcdefghijklmnopqrstuvwxyz')"
  if [ -z "$slug" ]; then
    slug="utente"
  fi
  email="${slug}@earendel.local"
  pw="$(openssl rand -hex 24)"
  secret="$(openssl rand -hex 32)"
  admin="$(openssl rand -hex 18)"
  umask 077
  cat >"${ROOT}/.env" <<EOF
POSTGRES_PASSWORD=${pw}
WEBUI_SECRET_KEY=${secret}
WEBUI_ADMIN_EMAIL=${email}
WEBUI_ADMIN_PASSWORD=${admin}
WEBUI_ADMIN_NAME=${name}
EOF
  chmod 600 "${ROOT}/.env"
  CREATED_ENV=1
}

load_login() {
  email="$(grep '^WEBUI_ADMIN_EMAIL=' "${ROOT}/.env" | cut -d= -f2-)"
  admin="$(grep '^WEBUI_ADMIN_PASSWORD=' "${ROOT}/.env" | cut -d= -f2-)"
}

show_login() {
  umask 077
  cat >"${ROOT}/primo-accesso.txt" <<EOF
Email: ${email}
Password: ${admin}
EOF
  chmod 600 "${ROOT}/primo-accesso.txt"
  osascript - "$email" "$admin" "${ROOT}/primo-accesso.txt" <<'EOF' || true
on run argv
  set email to item 1 of argv
  set password to item 2 of argv
  set pathNote to item 3 of argv
  display dialog "La chat è pronta." & return & return & "Per entrare:" & return & email & return & password & return & return & "L'ho salvata anche qui:" & return & pathNote buttons {"Apri la chat"} default button "Apri la chat" with title "Earendel"
end run
EOF
  note "Email e password sono in questo file:"
  note "${ROOT}/primo-accesso.txt"
}

cap_context() {
  local token
  token="$(curl -s --max-time 20 "${CHAT_URL}/api/v1/auths/signin" \
    -H 'Content-Type: application/json' \
    -d "{\"email\":\"${email}\",\"password\":\"${admin}\"}" \
    | sed -n 's/.*"token":"\([^"]*\)".*/\1/p' || true)"
  if [ -z "$token" ]; then
    return 0
  fi
  curl -s --max-time 20 -o /dev/null -X POST "${CHAT_URL}/api/v1/configs/models" \
    -H "Authorization: Bearer ${token}" \
    -H 'Content-Type: application/json' \
    -d '{"DEFAULT_MODELS":"qwen3:4b","DEFAULT_PINNED_MODELS":"qwen3:4b","MODEL_ORDER_LIST":["qwen3:4b"],"DEFAULT_MODEL_METADATA":{},"DEFAULT_MODEL_PARAMS":{"num_ctx":8192}}' \
    || true
}

if chat_is_up; then
  note "Earendel è già acceso. Apro la chat."
  open_chat
  note "Puoi chiudere questa finestra."
  exit 0
fi

ensure_docker

if containers_exist; then
  start_existing
  exit 0
fi

if [ ! -f "${ROOT}/.env" ]; then
  name="$(ask_name)"
  if [ "$name" = "__cancel__" ]; then
    note "Mi fermo qui. Puoi rifare doppio clic quando vuoi."
    exit 0
  fi
else
  name=""
fi

mkdir -p "${ROOT}/data"
if [ ! -f "${ROOT}/docker-compose.yml" ]; then
  cp "${SCRIPT_DIR}/docker-compose.yml" "${ROOT}/docker-compose.yml"
fi

ensure_ollama
pull_model qwen3:4b
pull_model qwen3-embedding:4b

if [ ! -f "${ROOT}/.env" ]; then
  write_env "$name"
else
  load_login
fi

note "Avvio la chat."
ensure_searxng_settings
docker compose --project-directory "$ROOT" -f "${ROOT}/docker-compose.yml" up -d
ensure_database
wait_for_chat
if [ "$CREATED_ENV" -eq 1 ] || [ ! -f "${ROOT}/primo-accesso.txt" ]; then
  cap_context
  show_login
fi
open_chat
note "Ho aperto la chat nel browser. Puoi chiudere questa finestra."

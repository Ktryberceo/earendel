#!/bin/bash
# Installs and starts Earendel on a Mac.
# The same script runs from the repo (./scripts/first-run.sh) and from Earendel.app.
set -euo pipefail

export PATH="/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"
# Python must not write __pycache__ beside the scripts inside the signed app.
# A new file there breaks the notarized seal on the first launch.
export PYTHONDONTWRITEBYTECODE=1

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -x "${SCRIPT_DIR}/python/bin/python3" ]; then
  export PATH="${SCRIPT_DIR}/python/bin:${PATH}"
fi
ROOT="${EARENDEL_ROOT:-}"
if [ -z "$ROOT" ]; then
  if [ -f "${SCRIPT_DIR}/../docker-compose.yml" ]; then
    ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
  else
    ROOT="${HOME}/Library/Application Support/Earendel"
  fi
fi

# Test seam only, never set by the app (the same variable earendel-host reads): the task
# module's port, so tests/test_host_selection.py never touches the live 47321.
TASK_PORT="${EARENDEL_TEST_TASK_LOOP_PORT:-47321}"
CHAT_URL="http://127.0.0.1:${TASK_PORT}"
CREATED_ENV=0
# Set when the chat refused .env's first-run password (pin_chat_models): show_login then writes nothing.
SIGN_IN_REFUSED=0
email=""
admin=""

note() {
  printf '%s\n' "$1" >&2
}

phase() {
  export EARENDEL_STAGE="$1"
  printf 'EARENDEL_STAGE\t%s\t%s\n' "$1" "$2" >&2
}

failure() {
  printf 'EARENDEL_FAILURE\t%s\n' "$1" >&2
}

# How a failure tells the person to try again: the app's window has a Riprova button (closing the
# window quits the app); from a terminal there is no button.
again() {
  if [ -n "${EARENDEL_WINDOW:-}" ]; then
    printf 'premi Riprova'
  else
    printf 'avvia di nuovo Earendel'
  fi
}

phase check "Controllo questo Mac."

trap 'retry="$(again)"; note "Qualcosa è andato storto: ${retry}, riprende da dove era arrivato."' ERR

if [ "$(uname -s)" != "Darwin" ]; then
  failure "Earendel, in questa versione, si installa su un Mac."
  exit 1
fi
if [ "$(uname -m)" != "arm64" ]; then
  failure "Questa versione di Earendel richiede un Mac con chip Apple Silicon."
  exit 1
fi
if [ "$(sw_vers -productVersion | cut -d. -f1)" -lt 14 ]; then
  failure "Questa versione richiede macOS 14 o successivo."
  exit 1
fi

# The chat and Arc's programs need this interpreter; the host is told which one and its version.
if ! PYTHON_VERSION="$(python3 -B -c 'import asyncio, platform, ssl, sys; assert sys.version_info >= (3, 10); print(platform.python_version())' 2>/dev/null)"; then
  failure "Manca Python 3. La chat su questo Mac ne ha bisogno."
  exit 1
fi
PYTHON_BIN="$(command -v python3)"

note "Ciao."
note "Preparo Earendel su questo Mac. La prima volta può volerci un po'."
note "Lascia questa finestra aperta."
memory_gb=$(( $(sysctl -n hw.memsize) / 1073741824 ))
# 256K context on every Mac (founder decision 2026-10-29); with less memory, one model at a time.
if [ "$memory_gb" -lt 32 ]; then
  export EARENDEL_NUM_CTX=262144 EARENDEL_MODEL_SLOTS=1
  note "Uso un modello alla volta per contenere la memoria."
else
  export EARENDEL_NUM_CTX=262144 EARENDEL_MODEL_SLOTS=2
fi

chat_is_up() {
  curl -sf -o /dev/null --max-time 3 "${CHAT_URL}/"
}

module_is_up() {
  local code
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 "${CHAT_URL}/earendel/task-loop" || true)"
  [ "$code" = "200" ] || [ "$code" = "503" ]
}

# Which program runs the models: embedded (earendel-engine with the bundled llama.cpp, the default)
# or ollama, only when model-engine.json names it; an app without earendel-engine has only Ollama.
model_engine() {
  if [ -x "${SCRIPT_DIR}/earendel-engine" ]; then
    "${SCRIPT_DIR}/earendel-engine" selected 2>/dev/null || printf 'embedded\n'
  else
    printf 'ollama\n'
  fi
}

# The bundled engine is the default where it is shipped: an app with earendel-engine runs without
# the Ollama app. Only model-engine.json naming Ollama, or EARENDEL_MODEL_ENGINE for one launch,
# chooses otherwise. Live 2026-11-02: «Torna al modello di Arc» wrote {"roles": {}}, and the file's
# mere presence dropped this default, so the preparation opened the Ollama app.
default_model_engine() {
  local settings="${HOME}/Library/Application Support/Earendel/model-engine.json"
  if [ -z "${EARENDEL_MODEL_ENGINE:-}" ] && [ -x "${SCRIPT_DIR}/earendel-engine" ] \
    && ! grep -Eq '"engine"[[:space:]]*:[[:space:]]*"ollama"' "$settings" 2>/dev/null; then
    export EARENDEL_MODEL_ENGINE=embedded
  fi
}
default_model_engine

# Before any download: a Mac whose memory can never hold Arc Light (8 GB) is told so now, instead
# of downloading about 5 GB that then cannot load. The engine answers with its own budget rule and
# the person's reserve (`earendel-engine fits`, plan::mac_fits); anything but a clear «small» (no
# engine, Ollama chosen, an older engine) lets the setup go on.
check_memory() {
  local answer have need
  [ "$(model_engine)" = embedded ] || return 0
  answer="$("${SCRIPT_DIR}/earendel-engine" fits 2>/dev/null || true)"
  if [[ "$answer" =~ ^small\ ([0-9]+)\ ([0-9]+)$ ]]; then
    have="${BASH_REMATCH[1]}"
    need="${BASH_REMATCH[2]}"
    failure "Earendel ha bisogno di un Mac con almeno ${need} GB di memoria; questo ne ha ${have} GB. I modelli di Arc non possono caricarsi qui."
    exit 1
  fi
  # Light fits this Mac but not the memory free now (the engine's own reading and margin): said
  # before the download, which goes on; the engine loads Light once the apps leave it room.
  if [[ "$answer" =~ ^tight\ ([0-9.]+)\ ([0-9.]+)$ ]]; then
    # A start with the engine already up (Riprova, a relaunch): Arc's own loaded models take that
    # memory, so the apps are not to blame and nothing is said.
    if curl -sf --max-time 2 http://127.0.0.1:11434/api/version 2>/dev/null | grep -q '"engine"'; then
      return 0
    fi
    need="${BASH_REMATCH[1]}"
    have="${BASH_REMATCH[2]}"
    note "EARENDEL_SETUP {\"stage\":\"check\",\"phase\":\"warning\",\"message\":\"Arc Light ha bisogno di ${need} GB liberi per caricarsi; macOS ne ha liberi ${have} adesso.\",\"detail\":\"Chiudi le app che non ti servono prima che il modello si carichi: intanto il download va avanti.\"}"
  fi
}
check_memory

# The engine's address: one setting with one default (host/crates/address). EARENDEL_ENGINE_PORT
# for one launch, else the port the engine recorded when it bound (it takes the next free port when
# another program, Ollama most often, holds 11434), else 11434. Read again at each call: the engine
# may have just recorded it.
engine_port() {
  local p="${EARENDEL_ENGINE_PORT:-}" default=11434
  if [ -z "$p" ]; then
    p="$(cat "${EARENDEL_SUPPORT_DIR:-${HOME}/Library/Application Support/Earendel}/engine-port" 2>/dev/null || true)"
  fi
  p="$(printf '%s' "$p" | tr -d '[:space:]')"
  case "$p" in
    ''|*[!0-9]*|0) p="$default" ;;
  esac
  [ "$p" -le 65535 ] || p="$default"
  printf '%s\n' "$p"
}

engine_url() {
  printf 'http://127.0.0.1:%s\n' "$(engine_port)"
}

# Ollama chosen in model-engine.json: its own port is the engine's address for every caller.
record_engine_port() {
  local support="${EARENDEL_SUPPORT_DIR:-${HOME}/Library/Application Support/Earendel}"
  mkdir -p "$support"
  printf '%s\n' "$1" > "${support}/.engine-port.$$"
  mv -f "${support}/.engine-port.$$" "${support}/engine-port"
}

# The embedded engine answers Ollama's /api/version with an "engine" field; Ollama does not.
engine_is_up() {
  curl -sf --max-time 3 "$(engine_url)/api/version" | grep -q '"engine"'
}

ollama_is_up() {
  if [ "$(model_engine)" = embedded ]; then
    engine_is_up
    return
  fi
  curl -sf -o /dev/null --max-time 3 "$(engine_url)/api/version"
}

stack_ready() {
  local body
  body="$(curl -s --max-time 3 "${CHAT_URL}/earendel/task-loop" || true)"
  # Exit 0 only for a JSON object with "upstream": true (earendel-setup mac-setup stack-ready).
  printf '%s' "$body" | "${SCRIPT_DIR}/earendel-setup" mac-setup stack-ready || return 1
  ollama_is_up
}

# The task module on the chat port is the Rust host, Resources/earendel-host. The Python host
# (task_loop.py) left the bundle on 2026-10-30; a listener of an older release is still replaced.
HOST_BIN="${SCRIPT_DIR}/earendel-host"
SETUP_BIN="${SCRIPT_DIR}/earendel-setup"
task_host() {
  if [ ! -x "$HOST_BIN" ]; then
    failure "Manca earendel-host nel pacchetto."
    return 1
  fi
  printf 'rust\n'
}

# Where the chat (Open WebUI) runs. native: earendel-host runs the copy bundled in the app
# (Resources/open-webui, host/crates/host/src/chat_server.rs), SQLite and Chroma in Application
# Support, no Docker. docker: docker-compose.yml, only when asked for (EARENDEL_CHAT=docker) or from
# a checkout without the bundle. Docker is never run to choose: an old earendel-open-webui
# container does not change the answer.
CHAT_BUNDLE="${SCRIPT_DIR}/open-webui"
SUPPORT="${HOME}/Library/Application Support/Earendel"
chat_mode() {
  case "${EARENDEL_CHAT:-}" in
    native|docker) printf '%s\n' "$EARENDEL_CHAT"; return 0 ;;
    "") ;;
    *) failure "EARENDEL_CHAT può valere native o docker."; return 1 ;;
  esac
  if [ -f "${CHAT_BUNDLE}/serve.py" ] && [ -x "$HOST_BIN" ]; then
    printf 'native\n'
    return 0
  fi
  if [ -f "${SCRIPT_DIR}/../docker-compose.yml" ]; then
    printf 'docker\n'
    return 0
  fi
  failure "Il pacchetto di Earendel è incompleto: manca la chat. Scarica di nuovo Earendel."
  return 1
}

ensure_task_loop() {
  task_host >/dev/null || return 1
  if [ ! -x "$SETUP_BIN" ]; then
    failure "Manca earendel-setup nel pacchetto. Scarica di nuovo Earendel."
    return 1
  fi
  local expected live
  if ! expected="$(EARENDEL_SCRIPTS_DIR="$SCRIPT_DIR" "$HOST_BIN" revision)"; then
    failure "Il pacchetto di Earendel è incompleto. Scarica di nuovo Earendel."
    return 1
  fi
  live="$(curl -s --max-time 3 "${CHAT_URL}/earendel/task-loop" || true)"
  # Same host and sources (the revision is a sha256): keep it while the chat mode is the same.
  case "$live" in
    *"\"revision\":\"${expected}\""*|*"\"revision\": \"${expected}\""*)
      # The chat it runs was given the engine's address at its start: a moved engine needs a new one.
      if [ "$(cat "${SUPPORT}/chat-mode" 2>/dev/null)" = "$CHAT_MODE" ] \
        && [ "$(cat "${SUPPORT}/task-loop.engine-port" 2>/dev/null)" = "$(engine_port)" ]; then
        return 0
      fi ;;
  esac
  # Only replace the known Earendel listener; never kill an unrelated port user.
  local pid command holder retry replaced=""
  for pid in $(lsof -nP -t -iTCP:"$TASK_PORT" -sTCP:LISTEN 2>/dev/null || true); do
    command="$(ps -p "$pid" -o args= 2>/dev/null || true)"
    # Gone between lsof and ps (an old host finishing its own exit): nothing holds the port.
    [ -n "$command" ] || continue
    case "$command" in
      *task_loop.py*|*/earendel-host|*/earendel-host\ *)
        kill -TERM "$pid" 2>/dev/null || true
        replaced="${replaced} ${pid}" ;;
      *)
        # A failure the window shows: which program, its pid and how to try again.
        holder="$(ps -p "$pid" -o comm= 2>/dev/null || true)"
        holder="${holder##*/}"
        [ -n "$holder" ] || holder="?"
        retry="$(again)"
        failure "La porta ${TASK_PORT}, che serve a Earendel, è usata da un altro processo: ${holder} (pid ${pid}). Chiudi quel programma e ${retry}."
        return 1 ;;
    esac
  done
  # A host being replaced answers while it closes its chat: wait until it is gone (then stop only
  # these Earendel pids), so the answer waited for below is the new host's.
  local i=0
  for pid in $replaced; do
    while kill -0 "$pid" 2>/dev/null && [ "$i" -lt 80 ]; do
      i=$((i + 1))
      sleep 0.25
    done
    kill -KILL "$pid" 2>/dev/null || true
  done
  local support="$SUPPORT"
  mkdir -p "$support"
  unset EARENDEL_OPENWEBUI_DIR EARENDEL_OPENWEBUI_DATA EARENDEL_OPENWEBUI_ENV_FILE
  if [ "$CHAT_MODE" = native ]; then
    export EARENDEL_OPENWEBUI_DIR="$CHAT_BUNDLE" EARENDEL_OPENWEBUI_DATA="${support}/open-webui" \
      EARENDEL_OPENWEBUI_ENV_FILE="${ROOT}/.env"
  fi
  printf '%s\n' "$CHAT_MODE" > "${support}/chat-mode"
  engine_port > "${support}/task-loop.engine-port"
  # A detached start in a session of its own; the host reads its plug-in sources from
  # SCRIPT_DIR and runs Arc's programs with this interpreter (EARENDEL_PYTHON).
  # EARENDEL_HOST_FOLLOW: the host (and the native chat it runs) stops once the app is gone.
  EARENDEL_CHAT_UPSTREAM="http://127.0.0.1:47322" EARENDEL_SCRIPTS_DIR="$SCRIPT_DIR" \
    EARENDEL_PYTHON="$PYTHON_BIN" EARENDEL_PYTHON_VERSION="$PYTHON_VERSION" EARENDEL_HOST_FOLLOW=Earendel \
    "$SETUP_BIN" mac-setup spawn-detached "${support}/task-loop.log" "${support}/task-loop.pid" "$HOST_BIN"
  # The new host: up to 60 s (it prepares its sessions before listening); one that exited is not
  # waited for.
  local started
  started="$(cat "${support}/task-loop.pid" 2>/dev/null || true)"
  i=0
  while [ "$i" -lt 240 ]; do
    if module_is_up; then return 0; fi
    if [ -n "$started" ] && ! kill -0 "$started" 2>/dev/null; then break; fi
    i=$((i + 1))
    sleep 0.25
  done
  retry="$(again)"
  failure "Il servizio locale di Earendel non è partito. Il registro è in Application Support/Earendel/task-loop.log. Per riprovare, ${retry}."
  return 1
}

ensure_resident() {
  if [ -z "${EARENDEL_WINDOW:-}" ]; then
    return 0
  fi
  if pgrep -f "earendel-host resident hold" >/dev/null 2>&1; then
    return 0
  fi
  if [ ! -x "$HOST_BIN" ] || [ ! -x "${SCRIPT_DIR}/earendel-setup" ]; then
    return 0
  fi
  local log="${HOME}/Library/Application Support/Earendel/resident-model.log"
  mkdir -p "$(dirname "$log")"
  "${SCRIPT_DIR}/earendel-setup" mac-setup spawn-resident "$HOST_BIN" "$log"
}

open_chat() {
  if [ -n "${EARENDEL_WINDOW:-}" ]; then
    return 0
  fi
  open "${CHAT_URL}"
}

# The fourth step of the first-start screen. An empty query proves the host serves web search
# without sending anything to the network: 400 empty_query means ready, 503 means switched off.
check_web_search() {
  phase search "Preparo la ricerca web."
  local code
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 'http://127.0.0.1:47321/earendel/web/search?q=' || true)"
  case "$code" in
    400) note 'EARENDEL_SETUP {"stage":"search","phase":"done","message":"Ricerca web pronta.","detail":"Cerca in rete solo quando lo chiedi."}' ;;
    503) note 'EARENDEL_SETUP {"stage":"search","phase":"warning","message":"Ricerca web disattivata.","detail":"La chat funziona senza ricerca in rete."}' ;;
    *) note 'EARENDEL_SETUP {"stage":"search","phase":"warning","message":"Ricerca web non disponibile adesso.","detail":"La chat funziona. Riprovo al prossimo avvio."}' ;;
  esac
}

chat_ready() {
  check_web_search
  phase ready "Earendel è pronto."
  open_chat
  if [ -n "${EARENDEL_WINDOW:-}" ]; then
    note "La chat è pronta."
  else
    note "Ho aperto la chat nel browser. Puoi chiudere questa finestra."
  fi
}

ensure_docker() {
  phase docker "Preparo i servizi locali."
  # Only the chat in Docker, chosen explicitly, gets here; Earendel never installs Docker.
  if ! command -v docker >/dev/null 2>&1; then
    failure "La chat in Docker richiede Docker Desktop, ma Earendel non installa Docker. Apri Earendel senza EARENDEL_CHAT=docker: la chat è già nel pacchetto."
    exit 1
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
  local retry
  retry="$(again)"
  failure "Docker non è partito. Aprilo dalle app, aspetta che sia pronto, e ${retry}."
  exit 1
}

OLLAMA_APP=/Applications/Ollama.app
ollama_bin() {
  if command -v ollama >/dev/null 2>&1; then
    command -v ollama
    return 0
  fi
  if [ -x "${OLLAMA_APP}/Contents/Resources/ollama" ]; then
    printf '%s\n' "${OLLAMA_APP}/Contents/Resources/ollama"
    return 0
  fi
  return 1
}

ensure_engine() {
  phase ollama "Preparo il motore dei modelli."
  if engine_is_up; then
    return 0
  fi
  # Another program on 11434 (Ollama, most often) is not in the way: the engine binds the next free
  # port and records it (engine_port), which the wait below and every caller read.
  note "Avvio il motore integrato."
  local support="${HOME}/Library/Application Support/Earendel"
  mkdir -p "$support"
  # EARENDEL_ENGINE_FOLLOW: the engine stops (downloads paused, partial files kept) once the app
  # has been gone for two checks, so Quit leaves nothing using memory, network or GPU.
  EARENDEL_ENGINE_FOLLOW=Earendel EARENDEL_MODEL_SLOTS="$EARENDEL_MODEL_SLOTS" \
    "${SCRIPT_DIR}/earendel-setup" mac-setup spawn-detached "${support}/engine.log" - "${SCRIPT_DIR}/earendel-engine" serve
  local i=0
  while [ "$i" -lt 30 ]; do
    if engine_is_up; then
      return 0
    fi
    i=$((i + 1))
    sleep 2
  done
  failure "Il motore integrato non risponde. Il registro è in Application Support/Earendel/engine.log."
  exit 1
}

ensure_ollama() {
  if [ "$(model_engine)" = embedded ]; then
    ensure_engine
    return
  fi
  phase ollama "Preparo il motore dei modelli."
  # Ollama only when model-engine.json chooses it; Earendel never installs the Ollama app.
  if [ ! -d "$OLLAMA_APP" ]; then
    failure "Il motore scelto è Ollama, ma Ollama non è su questo Mac e Earendel non installa Ollama. Togli model-engine.json da Application Support/Earendel per usare il motore integrato."
    exit 1
  fi
  local limits="${SCRIPT_DIR}/install-ollama-limits.sh"
  if [ -f "$limits" ]; then
    bash "$limits" >/dev/null
    note "Ho messo un limite alla memoria, così il Mac resta usabile."
  fi
  export OLLAMA_CONTEXT_LENGTH="$EARENDEL_NUM_CTX"
  export OLLAMA_MAX_LOADED_MODELS="$EARENDEL_MODEL_SLOTS"
  export OLLAMA_KEEP_ALIVE=5m
  # Ollama serves on its own port, 11434: every caller reads it as the engine's address.
  record_engine_port 11434
  if curl -sf --max-time 3 "$(engine_url)/api/version" >/dev/null; then
    return 0
  fi
  note "Avvio Ollama."
  open -a Ollama
  local i=0
  while [ "$i" -lt 30 ]; do
    if curl -sf --max-time 3 "$(engine_url)/api/version" >/dev/null; then
      return 0
    fi
    i=$((i + 1))
    sleep 2
  done
  local retry
  retry="$(again)"
  failure "Ollama non risponde. Aprilo dalle app e ${retry}."
  exit 1
}

# Arc Heavy from the menu: with the embedded engine nothing is downloaded (it is on disk or not).
# The preparation is told the chosen engine: it pulls through Ollama only when told "ollama",
# never because Ollama answers on the model port (live 2026-11-02: the Ollama app pulled 6.5 GB).
install_heavy() {
  EARENDEL_MODEL_ENGINE="$(model_engine)" "${SCRIPT_DIR}/earendel-setup" prepare-models heavy
}

prepare_models() {
  if [ "$(model_engine)" = embedded ]; then
    # The embedded engine: the Rust preparation downloads nothing and warms Heavy, then Light.
    phase models "Preparo Arc Heavy e Arc Light."
  else
    phase models "Preparo Light e Medium."
    # Retire the old timer before warming: older releases could reload a model while the user
    # was chatting (Python resident monitors only).
    "${SCRIPT_DIR}/earendel-setup" mac-setup retire-monitors
  fi
  EARENDEL_MODEL_ENGINE="$(model_engine)" "${SCRIPT_DIR}/earendel-setup" prepare-models startup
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
  local i=0 taken
  while [ "$i" -lt 90 ]; do
    if chat_is_up; then
      return 0
    fi
    # The host refuses to use a chat port another program holds (chat_server.rs owner).
    taken="$(curl -s --max-time 3 -D - -o /dev/null "${CHAT_URL}/" | tr -d '\r' | grep -i '^x-earendel-chat: port-taken' || true)"
    if [ -n "$taken" ]; then
      failure "$(curl -s --max-time 3 "${CHAT_URL}/" || true)"
      exit 1
    fi
    i=$((i + 1))
    if [ $((i % 5)) -eq 0 ]; then
      note "Aspetto che la chat sia pronta."
    fi
    sleep 2
  done
  local retry
  retry="$(again)"
  failure "La chat non si è aperta: ${retry}."
  exit 1
}

containers_exist() {
  [ -n "$(docker ps -a --filter 'name=^earendel-open-webui$' --format '{{.Names}}')" ]
}

install_brand() {
  local src=""
  if [ -d "${SCRIPT_DIR}/brand" ]; then
    src="${SCRIPT_DIR}/brand"
  elif [ -d "${SCRIPT_DIR}/../packaging/brand" ]; then
    src="${SCRIPT_DIR}/../packaging/brand"
  fi
  if [ -z "$src" ]; then
    return 0
  fi
  mkdir -p "${ROOT}/packaging/brand"
  [ "$(cd "$src" && pwd -P)" = "$(cd "${ROOT}/packaging/brand" && pwd -P)" ] && return 0
  cp -R "$src/." "${ROOT}/packaging/brand/"
}

install_chat_download() {
  local src=""
  if [ -f "${SCRIPT_DIR}/loader.js" ]; then
    src="${SCRIPT_DIR}/loader.js"
  elif [ -f "${SCRIPT_DIR}/../packaging/loader.js" ]; then
    src="${SCRIPT_DIR}/../packaging/loader.js"
  fi
  if [ -z "$src" ]; then
    return 0
  fi
  mkdir -p "${ROOT}/packaging"
  if [ "$src" != "${ROOT}/packaging/loader.js" ]; then
    cp "$src" "${ROOT}/packaging/loader.js"
  fi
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
    failure "Manca la configurazione della ricerca web."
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
  prepare_models
  phase chat "Avvio la chat."
  if [ -f "${ROOT}/docker-compose.yml" ]; then
    ensure_searxng_settings
    install_brand
    install_chat_download
    install_support_scripts
    EARENDEL_ENGINE_PORT="$(engine_port)" docker compose --project-directory "$ROOT" -f "${ROOT}/docker-compose.yml" up -d
    ensure_task_loop
  else
    docker start earendel-postgres earendel-qdrant earendel-open-webui >/dev/null
    if [ -n "$(docker ps -a --filter 'name=^earendel-searxng$' --format '{{.Names}}')" ]; then
      docker start earendel-searxng >/dev/null
    fi
  fi
  ensure_task_loop
  ensure_resident
  ensure_database
  wait_for_chat
  pin_chat_models
  chat_ready
}

# The chat account's name. In the app's window nothing is asked (final26: the first start waited
# 201 s on a dialog that could hide behind the window): the macOS full name, else «Utente";
# la presentazione renames the account with the name the person writes there.
ask_name() {
  local answer
  if [ -n "${EARENDEL_WINDOW:-}" ]; then
    answer="$(id -F 2>/dev/null || true)"
  else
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
  # The chat refused these credentials (.env made again while webui.db stayed): writing them as the
  # way in would be wrong and could overwrite the note that holds the password that works.
  if [ "${SIGN_IN_REFUSED:-0}" -eq 1 ]; then
    return 0
  fi
  umask 077
  cat >"${ROOT}/primo-accesso.txt" <<EOF
Email: ${email}
Password: ${admin}
EOF
  chmod 600 "${ROOT}/primo-accesso.txt"
  # The app's window signs in by itself: no macOS dialog over it. Elsewhere the dialog's errors stay
  # out of the log, which must never hold a credential (final26: «password» is an AppleScript word,
  # so «set password to …» failed and its message carried the password into the diagnostics).
  if [ -z "${EARENDEL_WINDOW:-}" ]; then
    osascript - "$email" "$admin" "${ROOT}/primo-accesso.txt" >/dev/null 2>&1 <<'EOF' || true
on run argv
  set accountEmail to item 1 of argv
  set accountSecret to item 2 of argv
  set pathNote to item 3 of argv
  display dialog "La chat è pronta." & return & return & "Per entrare:" & return & accountEmail & return & accountSecret & return & return & "L'ho salvata anche qui:" & return & pathNote buttons {"Apri la chat"} default button "Apri la chat" with title "Earendel"
end run
EOF
  fi
  note "Email e password sono in questo file:"
  note "${ROOT}/primo-accesso.txt"
}

pin_chat_models() {
  phase chat "Configuro la chat e verifico i collegamenti."
  if [ ! -f "${ROOT}/.env" ] || [ ! -x "${SCRIPT_DIR}/earendel-setup" ]; then
    return 0
  fi
  load_login
  if [ -z "$email" ] || [ -z "$admin" ]; then
    return 0
  fi
  local database=""
  if [ "$CHAT_MODE" = native ]; then
    database="${SUPPORT}/open-webui/webui.db"
  fi
  local code=0
  # EARENDEL_CHAT_ENV: where the native chat's key is, so pin-chat-models can make the session of
  # .env's account on this Mac when the chat refuses the first-run password (session.rs).
  CHAT_URL="$CHAT_URL" EARENDEL_EMAIL="$email" EARENDEL_PASSWORD="$admin" EARENDEL_CHAT_DB="$database" \
    EARENDEL_CHAT_ENV="${ROOT}/.env" "${SCRIPT_DIR}/earendel-setup" pin-chat-models || code=$?
  case "$code" in
    0) ;;
    # EXIT_DONE_WITH_SESSION: done, with the session made on this Mac because the chat refused the
    # first-run password (changed in the chat). That password is never written as the way in.
    4) SIGN_IN_REFUSED=1 ;;
    # EXIT_SIGN_IN_REFUSED: the chat refuses the first-run password (changed in the chat, or a .env
    # that no longer matches webui.db). Retrying never helps, so the chat opens with the previous
    # start's menu and its own sign-in page, instead of this step stopping every launch.
    3)
      SIGN_IN_REFUSED=1
      note "EARENDEL_SETUP {\"stage\":\"chat\",\"phase\":\"warning\",\"message\":\"La chat non accetta la password del primo accesso.\",\"detail\":\"Se la password è stata cambiata nella chat, entra con quella nuova. Il menu della chat resta quello dell'avvio precedente.\"}"
      ;;
    *)
      failure "La configurazione della chat non è completa. Riapri Earendel per riprovare."
      return 1
      ;;
  esac
}

# The conversations of an earlier install whose chat ran in Docker (earendel-setup docker-chats,
# host/crates/setup/src/docker_chats.rs): their Postgres files are in ${ROOT}/data/postgres and only
# Postgres reads them, so they come into this chat when Docker runs. Without Docker the window says
# where they are, and once the chat opens the app says how they come over and offers to do it
# (EARENDEL_DOCKER_CHATS; the setup screen itself never names Docker). Never a stop.
import_docker_chats() {
  [ "$CHAT_MODE" = native ] || return 0
  [ -f "${ROOT}/data/postgres/PG_VERSION" ] || return 0
  [ -x "${SCRIPT_DIR}/earendel-setup" ] || return 0
  local answer code=0 count reason
  answer="$(EARENDEL_ROOT="$ROOT" CHAT_URL="$CHAT_URL" "${SCRIPT_DIR}/earendel-setup" docker-chats 2>&1)" || code=$?
  answer="$(printf '%s\n' "$answer" | tail -n 1)"
  if [ "$code" -ne 0 ]; then
    reason="$(printf '%s' "$answer" | tr -d '"\\')"
    note "EARENDEL_SETUP {\"stage\":\"chat\",\"phase\":\"warning\",\"message\":\"Le conversazioni della versione precedente non sono ancora qui.\",\"detail\":\"Non sono riuscito a portarle nella chat: ${reason}. Riprovo al prossimo avvio.\"}"
    return 0
  fi
  case "$answer" in
    "docker-chats: imported "*)
      count="${answer#docker-chats: imported }"
      note "EARENDEL_SETUP {\"stage\":\"chat\",\"phase\":\"done\",\"message\":\"Ho portato nella chat ${count} conversazioni della versione precedente.\",\"detail\":\"Gli allegati e i documenti caricati là restano in Application Support/Earendel/data.\"}"
      ;;
    "docker-chats: docker-stopped")
      note "EARENDEL_SETUP {\"stage\":\"chat\",\"phase\":\"warning\",\"message\":\"Le conversazioni della versione precedente non sono ancora qui.\",\"detail\":\"Sono in Application Support/Earendel/data/postgres. Appena si apre la chat ti dico come portarle qui.\"}"
      note 'EARENDEL_DOCKER_CHATS {"state":"docker-stopped"}'
      ;;
    "docker-chats: docker-missing")
      note "EARENDEL_SETUP {\"stage\":\"chat\",\"phase\":\"warning\",\"message\":\"Le conversazioni della versione precedente non sono ancora qui.\",\"detail\":\"Sono in Application Support/Earendel/data/postgres. Appena si apre la chat ti dico come portarle qui.\"}"
      note 'EARENDEL_DOCKER_CHATS {"state":"docker-missing"}'
      ;;
  esac
}

install_support_scripts() {
  # An installed app may reuse a developer's running stack. Do not overwrite
  # that checkout with bundled source files.
  if [ "$ROOT" != "${HOME}/Library/Application Support/Earendel" ] && [ "$SCRIPT_DIR" != "${ROOT}/scripts" ]; then
    return 0
  fi
  local dest="${ROOT}/scripts"
  local name source
  mkdir -p "$dest"
  if [ -d "${SCRIPT_DIR}/verification-fixtures" ] && [ "$SCRIPT_DIR" != "$dest" ]; then
    cp -R "${SCRIPT_DIR}/verification-fixtures" "$dest/"
  fi
  if [ -d "${SCRIPT_DIR}/developer-support" ] && [ "$SCRIPT_DIR" != "$dest" ]; then
    cp -R "${SCRIPT_DIR}/developer-support" "$dest/"
  fi
  source="${SCRIPT_DIR}/skills/rea-static/SKILL.md"
  if [ ! -f "$source" ]; then
    source="${SCRIPT_DIR}/../docs/skills/rea-static/SKILL.md"
  fi
  if [ -f "$source" ] && [ "$source" != "${dest}/skills/rea-static/SKILL.md" ]; then
    mkdir -p "${dest}/skills/rea-static"
    cp "$source" "${dest}/skills/rea-static/SKILL.md"
  fi
  for name in backup.sh backup-common.sh restore.sh context_budget.py calculator.py reasoning.py file_contract.py frontend_prototype.py rea_intent.py developer_intent.py write_file_tool.py see_image_filter.py; do
    source=""
    if [ -f "${SCRIPT_DIR}/${name}" ]; then
      source="${SCRIPT_DIR}/${name}"
    elif [ -f "${SCRIPT_DIR}/../scripts/${name}" ]; then
      source="${SCRIPT_DIR}/../scripts/${name}"
    fi
    if [ -z "$source" ]; then
      continue
    fi
    if [ "$source" != "${dest}/${name}" ]; then
      cp "$source" "${dest}/${name}"
    fi
  done
  chmod 755 "${dest}/backup.sh" "${dest}/restore.sh" 2>/dev/null || true
}

CHAT_MODE="$(chat_mode)" || exit 1

# Reuse the data belonging to the running singleton stack, including on this
# development Mac. Otherwise setup silently skips filters because .env is elsewhere.
if [ "$CHAT_MODE" = docker ] && [ ! -f "${ROOT}/.env" ] && command -v docker >/dev/null 2>&1; then
  existing_root="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' earendel-open-webui 2>/dev/null || true)"
  if [ -n "$existing_root" ] && [ -f "${existing_root}/.env" ]; then
    ROOT="$existing_root"
    export EARENDEL_ROOT="$ROOT"
  fi
fi

if [ "${1:-}" = "--install-heavy" ]; then
  if ! stack_ready; then
    failure "Apri la chat prima di installare Arc Heavy."
    exit 1
  fi
  install_heavy
  pin_chat_models
  note "EARENDEL_MODEL {\"phase\":\"installed\",\"message\":\"Arc Heavy installato.\",\"detail\":\"La disponibilità si aggiorna automaticamente. Heavy non viene caricato in memoria.\",\"percent\":100}"
  exit 0
fi

# The window's restart of the model engine alone, when nothing listened on its port mid-session
# (ServiceRecovery in packaging/ArcActivity.swift): a live engine is left as it is, and the host and
# the chat are not touched (ensure_task_loop would replace a busy host it cannot read in 3 s).
if [ "${1:-}" = "--engine" ]; then
  ensure_ollama
  exit 0
fi

if stack_ready; then
  phase docker "Servizi locali disponibili."
  phase ollama "Motore dei modelli disponibile."
  prepare_models
  note "Earendel è già acceso. Apro la chat."
  install_chat_download
  install_support_scripts
  ensure_task_loop
  ensure_resident
  pin_chat_models
  import_docker_chats
  chat_ready
  exit 0
fi

if module_is_up; then
  note "Il modulo risponde, ma la chat o Ollama no. Riprendo i servizi."
fi

# The chat without Docker: everything it needs is inside the app.
if [ "$CHAT_MODE" = native ]; then
  phase docker "Servizi locali nel pacchetto: nessun Docker."
  mkdir -p "$ROOT"
  name=""
  if [ ! -f "${ROOT}/.env" ]; then
    name="$(ask_name)"
    if [ "$name" = "__cancel__" ]; then
      retry="$(again)"
      note "Mi fermo qui. Quando vuoi, ${retry}."
      exit 0
    fi
  fi
  ensure_ollama
  prepare_models
  if [ ! -f "${ROOT}/.env" ]; then
    write_env "$name"
  else
    load_login
  fi
  phase chat "Avvio la chat."
  install_support_scripts
  ensure_task_loop
  ensure_resident
  wait_for_chat
  pin_chat_models
  import_docker_chats
  if [ "$CREATED_ENV" -eq 1 ] || [ ! -f "${ROOT}/primo-accesso.txt" ]; then
    show_login
  fi
  chat_ready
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
    retry="$(again)"
    note "Mi fermo qui. Quando vuoi, ${retry}."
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
prepare_models

if [ ! -f "${ROOT}/.env" ]; then
  write_env "$name"
else
  load_login
fi

phase chat "Avvio la chat."
ensure_searxng_settings
install_brand
install_chat_download
install_support_scripts
EARENDEL_ENGINE_PORT="$(engine_port)" docker compose --project-directory "$ROOT" -f "${ROOT}/docker-compose.yml" up -d
ensure_task_loop
ensure_resident
ensure_database
wait_for_chat
pin_chat_models
if [ "$CREATED_ENV" -eq 1 ] || [ ! -f "${ROOT}/primo-accesso.txt" ]; then
  show_login
fi
chat_ready

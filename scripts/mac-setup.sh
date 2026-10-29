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
CACHE="${HOME}/Library/Caches/Earendel"
CREATED_ENV=0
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

phase check "Controllo questo Mac."

trap 'note "Qualcosa è andato storto. Chiudi questa finestra e fai di nuovo doppio clic su Earendel: riprende da dove era arrivato."' ERR

if [ "$(uname -s)" != "Darwin" ]; then
  failure "Earendel, in questa versione, si installa su un Mac."
  exit 1
fi
if [ "$(uname -m)" != "arm64" ]; then
  failure "Questa versione di Earendel richiede un Mac con chip Apple Silicon."
  exit 1
fi
if [ "$(sw_vers -productVersion | cut -d. -f1)" -lt 14 ]; then
  failure "Questa versione richiede macOS 14 o successivo e una versione compatibile di Docker Desktop."
  exit 1
fi

if ! python3 -B -c 'import asyncio, ssl; import sys; assert sys.version_info >= (3, 10)' >/dev/null 2>&1; then
  failure "Manca Python 3. La chat su questo Mac ne ha bisogno."
  exit 1
fi

note "Ciao."
note "Preparo Earendel su questo Mac. La prima volta può volerci un po'."
note "Lascia questa finestra aperta."
memory_gb=$(( $(sysctl -n hw.memsize) / 1073741824 ))
if [ "$memory_gb" -lt 32 ]; then
  export EARENDEL_NUM_CTX=8192 EARENDEL_MODEL_SLOTS=1
  note "Uso un contesto più breve e un modello alla volta per contenere la memoria."
else
  export EARENDEL_NUM_CTX=32768 EARENDEL_MODEL_SLOTS=2
fi

chat_is_up() {
  curl -sf -o /dev/null --max-time 3 "${CHAT_URL}/"
}

module_is_up() {
  local code
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 "${CHAT_URL}/earendel/task-loop" || true)"
  [ "$code" = "200" ] || [ "$code" = "503" ]
}

# Which program runs the models: ollama (the default and the fallback) or embedded
# (earendel-engine with the bundled llama.cpp), chosen in model-engine.json.
model_engine() {
  if [ -x "${SCRIPT_DIR}/earendel-engine" ]; then
    "${SCRIPT_DIR}/earendel-engine" selected 2>/dev/null || printf 'ollama\n'
  else
    printf 'ollama\n'
  fi
}

# The bundled engine is the default where it is shipped: an app with earendel-engine runs without
# the Ollama app. Giuseppe's model-engine.json, or EARENDEL_MODEL_ENGINE for one launch, still wins.
default_model_engine() {
  if [ -z "${EARENDEL_MODEL_ENGINE:-}" ] && [ -x "${SCRIPT_DIR}/earendel-engine" ] \
    && [ ! -f "${HOME}/Library/Application Support/Earendel/model-engine.json" ]; then
    export EARENDEL_MODEL_ENGINE=embedded
  fi
}
default_model_engine

# The embedded engine answers Ollama's /api/version with an "engine" field; Ollama does not.
engine_is_up() {
  curl -sf --max-time 3 http://127.0.0.1:11434/api/version | grep -q '"engine"'
}

ollama_is_up() {
  if [ "$(model_engine)" = embedded ]; then
    engine_is_up
    return
  fi
  curl -sf -o /dev/null --max-time 3 http://127.0.0.1:11434/api/version
}

stack_ready() {
  local body
  body="$(curl -s --max-time 3 "${CHAT_URL}/earendel/task-loop" || true)"
  printf '%s' "$body" | python3 -c 'import json,sys
try:
    data = json.loads(sys.stdin.read())
except json.JSONDecodeError:
    raise SystemExit(1)
raise SystemExit(0 if isinstance(data, dict) and data.get("upstream") is True else 1)' || return 1
  ollama_is_up
}

# Which task module serves the chat port. Branch rust/migration: the Rust host
# (Resources/earendel-host) by default; EARENDEL_HOST=python brings back the Python module
# (task_loop.py) unchanged, on the same data. Without the binary (repo runs) it is Python.
task_host() {
  local choice="${EARENDEL_HOST:-}"
  if [ -z "$choice" ]; then
    if [ -x "${SCRIPT_DIR}/earendel-host" ]; then choice=rust; else choice=python; fi
  fi
  case "$choice" in
    python) ;;
    rust)
      if [ ! -x "${SCRIPT_DIR}/earendel-host" ]; then
        failure "Manca earendel-host nel pacchetto."
        return 1
      fi ;;
    *) failure "EARENDEL_HOST può valere python o rust."; return 1 ;;
  esac
  printf '%s\n' "$choice"
}

# The kind of the Earendel listener on the chat port: rust, python or nothing.
listener_host() {
  local pid command
  for pid in $(lsof -nP -t -iTCP:"$TASK_PORT" -sTCP:LISTEN 2>/dev/null || true); do
    command="$(ps -p "$pid" -o args= || true)"
    case "$command" in
      */earendel-host|*/earendel-host\ *) printf 'rust\n'; return 0 ;;
      *task_loop.py*) printf 'python\n'; return 0 ;;
    esac
  done
}

# Where the chat (Open WebUI) runs. native: earendel-host runs the copy bundled in the app
# (Resources/open-webui, host/crates/host/src/chat_server.rs), SQLite and Chroma in Application
# Support, no Docker. docker: docker-compose.yml as before. EARENDEL_CHAT chooses; by default native
# when the bundle is there, the host is Rust and Docker's chat container is not running (that
# stack keeps serving its own data until it is stopped).
CHAT_BUNDLE="${SCRIPT_DIR}/open-webui"
SUPPORT="${HOME}/Library/Application Support/Earendel"
docker_chat_running() {
  command -v docker >/dev/null 2>&1 || return 1
  [ -n "$(docker ps -q --filter 'name=^earendel-open-webui$' --filter status=running 2>/dev/null || true)" ]
}

chat_mode() {
  case "${EARENDEL_CHAT:-}" in
    native|docker) printf '%s\n' "$EARENDEL_CHAT"; return 0 ;;
    "") ;;
    *) failure "EARENDEL_CHAT può valere native o docker."; return 1 ;;
  esac
  if [ -f "${CHAT_BUNDLE}/serve.py" ] && [ "$(task_host 2>/dev/null)" = rust ] && ! docker_chat_running; then
    printf 'native\n'
  else
    printf 'docker\n'
  fi
}

ensure_task_loop() {
  local host
  host="$(task_host)" || return 1
  local script="${SCRIPT_DIR}/task_loop.py"
  if [ ! -f "$script" ]; then
    script="${ROOT}/scripts/task_loop.py"
  fi
  if [ ! -f "$script" ]; then
    failure "Manca il giro del compito."
    return 1
  fi
  local expected live
  expected="$(python3 -c 'import hashlib,pathlib,sys; p=pathlib.Path(sys.argv[1]); print(hashlib.sha256(b"".join((p.parent / n).read_bytes() for n in ("heavy_model.py","task_loop.py","literal_input.py","reasoning.py","calculator.py","resident_model.py","file_contract.py","frontend_prototype.py","rea_intent.py","rea_contract.py","rea_adapter.py","rea_job.py","developer_intent.py","developer_brief.py","chat_agent.py","chat_commands.py","developer_data.py","developer_workspace.py","developer_jobs.py","developer_context.py","developer_python_diagnostics.py","developer_review.py","developer_review_v2.py","developer_tools.py","developer_settings.py","developer_runtime.py","developer_projects.py","developer_preview.py","developer_sessions.py","developer_api.py","developer-support/earendel_macos.rs","write_file_tool.py","context_budget.py","pin-chat-models.py","runtime_diagnostics.py","chat_context.py","portable_verification.py","verification-fixtures/quick-v1.json", "verification-fixtures/extended-v1.json"))).hexdigest())' "$script")"
  live="$(curl -s --max-time 3 "${CHAT_URL}/earendel/task-loop" || true)"
  if printf '%s' "$live" | python3 -c 'import json,sys
try: value=json.load(sys.stdin)
except ValueError: raise SystemExit(1)
raise SystemExit(0 if value.get("revision")==sys.argv[1] else 1)' "$expected"; then
    # Same sources: keep it, unless the other host serves them (the selection changed).
    local other=rust
    [ "$host" = rust ] && other=python
    if [ "$(listener_host)" != "$other" ] && [ "$(cat "${SUPPORT}/chat-mode" 2>/dev/null)" = "$CHAT_MODE" ]; then
      return 0
    fi
  fi
  # Only replace the known Earendel listener; never kill an unrelated port user.
  local pid command
  for pid in $(lsof -nP -t -iTCP:"$TASK_PORT" -sTCP:LISTEN 2>/dev/null || true); do
    command="$(ps -p "$pid" -o args=)"
    case "$command" in
      *task_loop.py*) kill -TERM "$pid" ;;
      */earendel-host|*/earendel-host\ *) kill -TERM "$pid" ;;
      *) note "La porta della chat è usata da un altro processo."; return 1 ;;
    esac
  done
  local support="$SUPPORT"
  mkdir -p "$support"
  unset EARENDEL_OPENWEBUI_DIR EARENDEL_OPENWEBUI_DATA EARENDEL_OPENWEBUI_ENV_FILE
  if [ "$CHAT_MODE" = native ]; then
    if [ "$host" != rust ]; then
      failure "La chat senza Docker richiede earendel-host."
      return 1
    fi
    export EARENDEL_OPENWEBUI_DIR="$CHAT_BUNDLE" EARENDEL_OPENWEBUI_DATA="${support}/open-webui" \
      EARENDEL_OPENWEBUI_ENV_FILE="${ROOT}/.env"
  fi
  printf '%s\n' "$CHAT_MODE" > "${support}/chat-mode"
  if [ "$host" = rust ]; then
    # The same detached start as PYLAUNCH; the host reads the sources beside $script and
    # runs Arc's programs with this interpreter (Python's sys.executable).
    python3 - "${SCRIPT_DIR}/earendel-host" "$support" "$(dirname "$script")" <<'RUSTLAUNCH'
import os, pathlib, platform, subprocess, sys
binary, support, scripts = sys.argv[1], pathlib.Path(sys.argv[2]), sys.argv[3]
env = dict(os.environ, EARENDEL_CHAT_UPSTREAM="http://127.0.0.1:47322", EARENDEL_SCRIPTS_DIR=scripts,
           EARENDEL_PYTHON=sys.executable, EARENDEL_PYTHON_VERSION=platform.python_version())
with (support / 'task-loop.log').open('ab') as log:
    child = subprocess.Popen([binary], stdin=subprocess.DEVNULL,
        stdout=log, stderr=log, env=env, start_new_session=True)
(support / 'task-loop.pid').write_text(str(child.pid) + '\n')
RUSTLAUNCH
  else
  python3 - "$script" "$support" <<'PYLAUNCH'
import os, pathlib, subprocess, sys
script, support = sys.argv[1], pathlib.Path(sys.argv[2])
env = dict(os.environ, EARENDEL_CHAT_UPSTREAM="http://127.0.0.1:47322")
with (support / 'task-loop.log').open('ab') as log:
    child = subprocess.Popen([sys.executable, script], stdin=subprocess.DEVNULL,
        stdout=log, stderr=log, env=env, start_new_session=True)
(support / 'task-loop.pid').write_text(str(child.pid) + '\n')
PYLAUNCH
  fi
  local i=0
  while [ "$i" -lt 40 ]; do
    if module_is_up; then return 0; fi
    i=$((i + 1))
    sleep 0.25
  done
  failure "Il giro del compito non risponde."
  return 1
}

ensure_resident() {
  if [ -z "${EARENDEL_WINDOW:-}" ]; then
    return 0
  fi
  if pgrep -f "resident_model.py hold" >/dev/null 2>&1; then
    return 0
  fi
  local script=""
  if [ -f "${SCRIPT_DIR}/resident_model.py" ]; then
    script="${SCRIPT_DIR}/resident_model.py"
  elif [ -f "${ROOT}/scripts/resident_model.py" ]; then
    script="${ROOT}/scripts/resident_model.py"
  fi
  if [ -z "$script" ]; then
    return 0
  fi
  local log="${HOME}/Library/Application Support/Earendel/resident-model.log"
  mkdir -p "$(dirname "$log")"
  python3 - "$script" "$log" <<'PYRESIDENT'
import subprocess, sys
with open(sys.argv[2], 'ab') as log:
    subprocess.Popen([sys.executable, sys.argv[1], 'hold'], stdin=subprocess.DEVNULL,
                     stdout=log, stderr=log, start_new_session=True)
PYRESIDENT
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
  [ "$(task_host 2>/dev/null)" = rust ] || return 0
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

as_admin() {
  osascript - "$@" <<'EOF'
on run argv
  do shell script (item 1 of argv) with administrator privileges
end run
EOF
}

download() {
  python3 -B "${SCRIPT_DIR}/installer_io.py" download "$1" "$2"
}

detach_mount() {
  local mount="$1"
  if [ -n "$mount" ]; then
    hdiutil detach "$mount" >/dev/null 2>&1 || hdiutil detach -force "$mount" >/dev/null 2>&1 || true
    case "$mount" in */Earendel-mount-*) rmdir "$mount" 2>/dev/null || true ;; esac
  fi
}

mount_dmg() {
  python3 -B "${SCRIPT_DIR}/installer_io.py" mount "$1"
}

install_docker() {
  local arch url dmg mount install_bin
  case "$(uname -m)" in
    arm64) arch="arm64" ;;
    x86_64) arch="amd64" ;;
    *)
      failure "Questo Mac non è supportato."
      exit 1
      ;;
  esac
  url="https://desktop.docker.com/mac/main/${arch}/Docker.dmg"
  dmg="${CACHE}/Docker.dmg"
  note "Manca Docker. Lo scarico."
  note "Il Mac ti chiederà la password del computer: è quella che usi per installare i programmi."
  download "$url" "$dmg"
  if ! mount="$(mount_dmg "$dmg")"; then
    failure "Non riesco ad aprire il pacchetto. Il file scaricato è conservato e il rapporto contiene il dettaglio."
    exit 1
  fi
  install_bin="$(find "$mount" -maxdepth 4 -type f -path '*/MacOS/install' -print -quit || true)"
  if [ -z "$install_bin" ]; then
    detach_mount "$mount"
    failure "Il file di Docker non è quello che mi aspettavo."
    exit 1
  fi
  if ! as_admin "$(printf '%q' "$install_bin") --user $(printf '%q' "$(id -un)")"; then
    detach_mount "$mount"
    failure "Senza la password del computer non posso installare Docker."
    exit 1
  fi
  detach_mount "$mount"
  rm -f "$dmg"
}

ensure_docker() {
  phase docker "Preparo i servizi locali."
  if ! command -v docker >/dev/null 2>&1; then
    if [ -d /Applications/Docker.app ]; then
      note "Finisco l'installazione di Docker."
      if ! as_admin "/Applications/Docker.app/Contents/MacOS/install --user $(printf '%q' "$(id -un)")"; then
        failure "Senza la password del computer non posso finire l'installazione di Docker."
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
  failure "Docker non è partito. Aprilo dalle app, aspetta che sia pronto, e fai di nuovo doppio clic su Earendel."
  exit 1
}

install_ollama() {
  local dmg mount app
  dmg="${CACHE}/Ollama.dmg"
  note "Manca Ollama. Lo scarico."
  download "https://ollama.com/download/Ollama.dmg" "$dmg"
  if ! mount="$(mount_dmg "$dmg")"; then
    failure "Non riesco ad aprire il pacchetto. Il file scaricato è conservato e il rapporto contiene il dettaglio."
    exit 1
  fi
  app="$(find "$mount" -maxdepth 2 -type d -name 'Ollama.app' -print -quit || true)"
  if [ -z "$app" ]; then
    detach_mount "$mount"
    failure "Il file di Ollama non è quello che mi aspettavo."
    exit 1
  fi
  if ! as_admin "cp -R $(printf '%q' "$app") /Applications/Ollama.app"; then
    detach_mount "$mount"
    failure "Senza la password del computer non posso installare Ollama."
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

ensure_engine() {
  phase ollama "Preparo il motore dei modelli."
  if engine_is_up; then
    return 0
  fi
  if curl -sf -o /dev/null --max-time 3 http://127.0.0.1:11434/api/version; then
    failure "Ollama è aperto e usa la porta del motore integrato. Chiudi Ollama e fai di nuovo doppio clic su Earendel."
    exit 1
  fi
  note "Avvio il motore integrato."
  local support="${HOME}/Library/Application Support/Earendel"
  mkdir -p "$support"
  EARENDEL_MODEL_SLOTS="$EARENDEL_MODEL_SLOTS" python3 - "${SCRIPT_DIR}/earendel-engine" "$support" <<'ENGINELAUNCH'
import pathlib, subprocess, sys
binary, support = sys.argv[1], pathlib.Path(sys.argv[2])
with (support / 'engine.log').open('ab') as log:
    subprocess.Popen([binary, 'serve'], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                     start_new_session=True)
ENGINELAUNCH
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
  if [ ! -d /Applications/Ollama.app ]; then
    install_ollama
  fi
  local limits="${SCRIPT_DIR}/install-ollama-limits.sh"
  if [ -f "$limits" ]; then
    bash "$limits" >/dev/null
    note "Ho messo un limite alla memoria, così il Mac resta usabile."
  fi
  export OLLAMA_CONTEXT_LENGTH="$EARENDEL_NUM_CTX"
  export OLLAMA_MAX_LOADED_MODELS="$EARENDEL_MODEL_SLOTS"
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
  failure "Ollama non risponde. Aprilo dalle app e fai di nuovo doppio clic su Earendel."
  exit 1
}

# Arc Heavy from the menu: with the embedded engine nothing is downloaded (it is on disk or not).
install_heavy() {
  if [ "$(model_engine)" = embedded ] && [ -x "${SCRIPT_DIR}/earendel-setup" ]; then
    "${SCRIPT_DIR}/earendel-setup" prepare-models heavy
    return
  fi
  python3 -B "${SCRIPT_DIR}/prepare_models.py" heavy
}

prepare_models() {
  if [ "$(model_engine)" = embedded ] && [ -x "${SCRIPT_DIR}/earendel-setup" ]; then
    # The embedded engine: the Rust preparation downloads nothing and warms Heavy, then Light.
    phase models "Preparo Arc Heavy e Arc Light."
    "${SCRIPT_DIR}/earendel-setup" prepare-models startup
    return
  fi
  phase models "Preparo Light e Medium."
  # Retire the old timer before warming: older releases could reload a model
  # while the user was chatting. Match only Python resident monitors.
  python3 -B - <<'PYMONITOR'
import os, signal, subprocess
for line in subprocess.check_output(['ps', '-axo', 'pid=,command='], text=True).splitlines():
    pid, _, command = line.strip().partition(' ')
    if command.rstrip().endswith('/resident_model.py hold') and 'python' in command.lower():
        try: os.kill(int(pid), signal.SIGTERM)
        except ProcessLookupError: pass
PYMONITOR
  python3 -B "${SCRIPT_DIR}/prepare_models.py" startup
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
  failure "La chat non si è aperta. Fai di nuovo doppio clic su Earendel."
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
    docker compose --project-directory "$ROOT" -f "${ROOT}/docker-compose.yml" up -d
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

pin_chat_models() {
  phase chat "Configuro la chat e verifico i collegamenti."
  if [ ! -f "${ROOT}/.env" ] || [ ! -f "${SCRIPT_DIR}/pin-chat-models.py" ]; then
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
  if ! CHAT_URL="$CHAT_URL" EARENDEL_EMAIL="$email" EARENDEL_PASSWORD="$admin" EARENDEL_CHAT_DB="$database" \
    python3 "${SCRIPT_DIR}/pin-chat-models.py"; then
    failure "La configurazione della chat non è completa. Riapri Earendel per riprovare."
    return 1
  fi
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
  for name in backup.sh backup-common.sh backup-state.py backup-extract.py restore.sh task_loop.py literal_input.py resident_model.py heavy_model.py prepare_models.py chat_context.py context_budget.py calculator.py reasoning.py file_contract.py frontend_prototype.py rea_intent.py rea_contract.py rea_adapter.py rea_job.py developer_intent.py developer_brief.py chat_agent.py chat_commands.py developer_data.py developer_workspace.py developer_jobs.py developer_context.py developer_python_diagnostics.py developer_review.py developer_review_v2.py developer_tools.py developer_settings.py developer_runtime.py developer_projects.py developer_preview.py developer_sessions.py developer_api.py runtime_diagnostics.py portable_verification.py pin-chat-models.py write_file_tool.py see_image_filter.py; do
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
      note "Mi fermo qui. Puoi rifare doppio clic quando vuoi."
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
docker compose --project-directory "$ROOT" -f "${ROOT}/docker-compose.yml" up -d
ensure_task_loop
ensure_resident
ensure_database
wait_for_chat
pin_chat_models
if [ "$CREATED_ENV" -eq 1 ] || [ ! -f "${ROOT}/primo-accesso.txt" ]; then
  show_login
fi
chat_ready

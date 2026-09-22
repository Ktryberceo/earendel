#!/bin/sh
# First start on a Mac. Downloads only what is missing:
# Ollama (the app), the two models this version uses, and the container images.
set -eu

cd "$(dirname "$0")/.."

say() {
  printf '%s\n' "$1"
}

if ! command -v docker >/dev/null 2>&1; then
  say "Manca Docker. Installalo da https://www.docker.com/products/docker-desktop/ e riapri questo script."
  exit 1
fi

if ! docker info >/dev/null 2>&1; then
  say "Docker è installato ma non è avviato. Apri Docker Desktop, aspetta che sia pronto, e riapri questo script."
  exit 1
fi

if ! command -v ollama >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    say "Manca Ollama. Lo installo."
    brew install --cask ollama
  else
    say "Manca Ollama. Installalo da https://ollama.com/download e riapri questo script."
    exit 1
  fi
fi

if ! curl -sf http://127.0.0.1:11434/api/version >/dev/null; then
  say "Avvio Ollama."
  open -a Ollama
  i=0
  while [ "$i" -lt 30 ]; do
    if curl -sf http://127.0.0.1:11434/api/version >/dev/null; then
      break
    fi
    i=$((i + 1))
    sleep 2
  done
  if ! curl -sf http://127.0.0.1:11434/api/version >/dev/null; then
    say "Ollama non risponde. Aprilo dal menu delle app e riapri questo script."
    exit 1
  fi
fi

./scripts/install-ollama-limits.sh

pull_if_missing() {
  if ollama show "$1" >/dev/null 2>&1; then
    say "Modello già presente: $1"
  else
    say "Scarico il modello: $1"
    ollama pull "$1"
  fi
}

pull_if_missing qwen3:4b
pull_if_missing qwen3-embedding:4b

if [ ! -f .env ]; then
  say "Creo i segreti locali in .env"
  python3 - <<'PY'
import secrets, pathlib
root = pathlib.Path(".env")
root.write_text(
    "POSTGRES_PASSWORD={pw}\n"
    "WEBUI_SECRET_KEY={secret}\n"
    "WEBUI_ADMIN_EMAIL=giuseppe@earendel.local\n"
    "WEBUI_ADMIN_PASSWORD={admin}\n"
    "WEBUI_ADMIN_NAME=Giuseppe\n".format(
        pw=secrets.token_hex(24),
        secret=secrets.token_hex(32),
        admin=secrets.token_urlsafe(18),
    )
)
root.chmod(0o600)
PY
  say "Account: giuseppe@earendel.local"
  say "La password è in .env, riga WEBUI_ADMIN_PASSWORD"
fi

say "Scarico i contenitori che mancano e avvio Earendel."
docker compose up -d

say "Pronto. Apri http://127.0.0.1:3000"

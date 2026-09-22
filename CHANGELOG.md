# Changelog

## 0.1.1 - 2026-09-22

One file to send to another Mac. Double-click installs what is missing and opens the chat.

- `./scripts/build-mac-app.sh` builds `dist/Earendel-0.1.1.zip` (Earendel.app and Italian instructions).
- The first launch installs Docker Desktop and Ollama when they are absent, downloads `qwen3:4b` and `qwen3-embedding:4b`, and opens the browser.
- A new account's email and password are shown once. They are also saved in `primo-accesso.txt`, mode 600.
- If Earendel is already running, the same double-click only opens the chat.
- macOS still asks for the computer password once, because installing Docker needs an administrator.

## 0.1.0 - 2026-09-22

Local chat on one Mac. Ollama runs natively. Open WebUI, Postgres, and Qdrant run in Docker.

- Accounts and chats live in Postgres and survive a container restart.
- Signup closes after the first admin account.
- Document vectors go to Qdrant. The embedding model is `qwen3-embedding:4b`.
- The default chat model is `qwen3:4b`, with context capped at 8192 tokens.
- `scripts/first-run.sh` installs Ollama if it is missing, downloads the two models, and starts the containers.
- Secrets and the `data/` directory stay out of git.
- No GitHub remote. Versioning is local, tagged `v0.1.0`.

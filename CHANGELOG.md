# Changelog

## 0.1.3 - 2026-09-22

Chats, documents, and the database can be backed up and restored on this Mac.

- The chat menu is `qwen3.5:4b`, `qwen3.8:27b`, and `qwen3.6:35b-coding`. Continue uses the same models through Ollama on this Mac.
- `scripts/backup.sh` pauses the chat, writes one encrypted archive, and opens the chat again. The archive holds a Postgres dump, a JSON export of the chats, the uploaded files, and the Qdrant volume.
- Ollama's models stay where they are. The archive stays on this Mac.
- `scripts/restore.sh --yes` puts an archive back, after a safety copy.
- `scripts/check-backup.sh` restores an archive onto empty Postgres and Qdrant and checks accounts, chats, files, and vectors.
- `scripts/install-backup.sh` repeats the backup every night at 03:15, when the Mac is awake, and keeps fourteen archives.

## 0.1.2 - 2026-09-22

Documents can be asked about, and web search stays on this Mac.

- An attached file is embedded with `qwen3-embedding:4b` into Qdrant. A one-page PDF was asked for a code that exists only in that file, and the answer cited it.
- SearXNG runs beside the other containers, with no published port and no external API key.
- Search uses the short results, so a question does not download and embed every page.
- `scripts/check-web.sh` checks that a search returns links.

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

# Changelog

## 0.1.0 - 2026-09-22

Local chat on one Mac. Ollama runs natively. Open WebUI, Postgres, and Qdrant run in Docker.

- Accounts and chats live in Postgres and survive a container restart.
- Signup closes after the first admin account.
- Document vectors go to Qdrant. The embedding model is `qwen3-embedding:4b`.
- The default chat model is `qwen3:4b`, with context capped at 8192 tokens.
- `scripts/first-run.sh` installs Ollama if it is missing, downloads the two models, and starts the containers.
- Secrets and the `data/` directory stay out of git.
- No GitHub remote. Versioning is local, tagged `v0.1.0`.

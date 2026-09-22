# Earendel 0.1.2

Local chat on one Mac. The assistant is Arc. Ollama runs on the Mac, outside Docker, so it can use the GPU. Postgres, Qdrant, Open WebUI, and SearXNG run in Docker.

This copy runs on a MacBook Pro with an M2 Max and 64 GB of memory. What you keep when you move machines is `data/` and the Docker volume `earendel_qdrant`, not the inference runtime.

Versioning is local git. There is no GitHub remote. The current tag is `v0.1.2`.

## What 0.1.2 does

One admin can sign in, chat with `qwen3:4b`, and keep that history across a restart. A file attached in the chat is embedded with `qwen3-embedding:4b` into Qdrant. Web search runs through SearXNG on this Mac, with no external API key. The editor, backups, and remote access are not in this version.

## First start

Build the file you send:

```bash
./scripts/build-mac-app.sh
```

That writes `dist/Earendel-0.1.2.zip`. On the other Mac, open the zip and double-click Earendel. The first time, macOS may refuse an app that arrived by AirDrop or Messages: right-click Earendel, then Open. `ISTRUZIONI.txt` inside the zip says the same thing, in Italian.

The double-click installs Docker and Ollama if they are missing, downloads the two models, starts the chat, and opens the browser. macOS asks for the computer password once, because Docker needs an administrator. A new install asks for a name, then shows the email and password. That copy keeps its data in `~/Library/Application Support/Earendel`.

On this Mac, where the chat is already running, the same double-click only opens it.

From this folder, the same installer is:

```bash
./scripts/first-run.sh
```

Later starts are `docker compose up -d`. Stop with `docker compose down`.

Chat: [http://127.0.0.1:3000](http://127.0.0.1:3000)

The first account comes from `.env` (`WEBUI_ADMIN_EMAIL` / `WEBUI_ADMIN_PASSWORD`). Signup then closes. Add the second person from Admin, Users. `.env` is mode `600` and is not in git. A brand-new install also writes `primo-accesso.txt` beside it, and shows the same password in a window.

Postgres, Qdrant, and SearXNG have no published port. Open WebUI listens only on this Mac. In the chat, attach a file to ask about it. Turn on web search on the message to search the web.

## Where the data is

| Path | What |
|---|---|
| `data/postgres` | Accounts, chats, profiles |
| Docker volume `earendel_qdrant` | Document vectors. A Mac folder mount can corrupt Qdrant's files, so this stays inside Docker. |
| `data/open-webui` | Uploaded files and the WebUI secret |
| `~/.ollama` | Models, managed by Ollama |

## Memory

One chat model at a time, released after five quiet minutes, context capped at 8192 tokens. Without that cap, `qwen3:4b` loaded a 256k window and reserved about 42 GB on this Mac.

```bash
./scripts/install-ollama-limits.sh
```

Then quit Ollama and open it again, so the app picks up the new limits. The script also installs a login agent so the same limits return after a reboot.

Containers are capped too: Postgres 512 MB, Qdrant 1 GB, SearXNG 512 MB, Open WebUI 2 GB. The rest of the memory stays available for the model.

## Images

Pinned, not `latest`:

- `ghcr.io/open-webui/open-webui:v0.11.4`
- `postgres:16.15-alpine`
- `qdrant/qdrant:v1.19.1`
- `searxng/searxng:2026.9.21-df67eb6c2`

To update: copy `data/`, change the tag, then `docker compose up -d`.

## Not in this version

Jev (TypeSafe, September 2026) is a cloud classifier. Revisit it only if a short piece of text is allowed to leave the machine.

Continue, backups, and remote access come in later versions, each one shippable on its own.

A native Mac app, where the window is the chat, comes after this. This version still opens the browser. Ollama stays on the Mac either way.

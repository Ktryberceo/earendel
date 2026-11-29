# The chat

The chat is Open WebUI, shipped inside the app and started and supervised by `earendel-host`. It
needs no Docker. Open WebUI's own defaults hold its data: SQLite (`DATABASE_URL`) and embedded
Chroma (`VECTOR_DB`). Releases before 0.3.1 ran it in Docker with Postgres, Qdrant and SearXNG.
That path left the repository on 2026-11-29; see [The one-time upgrade](#the-one-time-upgrade-from-the-chat-in-docker) for installs that still have it.

## How it runs

```
Earendel.app → mac-setup.sh → earendel-host :47321
                                └─ supervises: python3 -I -B Resources/open-webui/serve.py
                                     Open WebUI 0.11.4 on 127.0.0.1:47322
                                     ~/Library/Application Support/Earendel/open-webui/
                                       webui.db (SQLite), vector_db/ (Chroma), uploads/, static/, cache/
                                     log: ~/Library/Application Support/Earendel/open-webui.log
```

| Piece | Where |
|---|---|
| Pinned dependency set (every wheel by SHA-256) | `packaging/open-webui/requirements.txt` |
| Bundle builder (install with `--require-hashes`, Earendel files over the frontend's `static/`, bytecode, signing, manifest) | `scripts/bundle-open-webui.sh`, called by `scripts/build-mac-app.sh` |
| Launcher (127.0.0.1 only, bounded graceful stop, stops when its host is gone) | `scripts/open_webui_serve.py` → `Resources/open-webui/serve.py` |
| Supervisor (restart with backoff, log, stop with the host, leftover from a pid file) | `host/crates/host/src/chat_server.rs` |
| Start | `scripts/mac-setup.sh` `chat_mode` and `ensure_task_loop` |
| Settings written outside the API (memory, full file context, retired model) | `earendel-setup pin-chat-models`, into `webui.db` (`EARENDEL_CHAT_DB`) |

- **Choice.** There is one chat. `EARENDEL_CHAT` accepts only `native` (the default); an explicit
  `docker` stops setup with one sentence saying the chat now runs inside the app.
- **Environment.** `chat_server::Config::child_env`: `OFFLINE_MODE=true` (no Hugging Face or plug-in
  downloads, no update check), telemetry off, paths in Application Support. Only `WEBUI_SECRET_KEY`
  and the admin account come from `.env`. Nothing else is inherited from the host's environment but
  HOME, USER, LOGNAME, TMPDIR, LANG, LC_ALL.
- **Models.** Chat and embedding go to the local engine (`EARENDEL_OLLAMA_URL`, default the engine's
  address). Documents are answered from their full text, placed in the system message
  (`RAG_SYSTEM_CONTEXT=true`), so each turn's prompt starts with the previous one and the engine
  reuses its cache.
- **Web search.** The built-in search of the host is the default: Open WebUI's "external" engine
  posts `{query, count}` to `http://127.0.0.1:47321/earendel/web/search` with the key the host makes
  at startup (`web_search::prepare`, before the chat starts; `Search::built_in`). The host asks
  DuckDuckGo without a key, or the providers the person configured (`host/crates/web`, including
  a SearXNG they run). `EARENDEL_WEB_SEARCH_URL` with `EARENDEL_WEB_SEARCH_KEY` point the chat at
  another external endpoint; `EARENDEL_SEARXNG_QUERY_URL` points it straight at a SearXNG the person
  runs. Nothing in Earendel sets either. These are Open WebUI persistent settings: the environment
  counts until an admin saves them in the interface.
- **Supervision.** A child that exits is started again after 1 s, doubling to 30 s, back to 1 s
  after a minute of running. Before each start the supervisor waits for the port to be free and
  never starts onto a port another program holds; the window then names that program. SIGTERM,
  SIGINT or SIGHUP to the host stop the child's process group; a host killed outright is noticed by
  the child's parent watchdog; a leftover child is stopped through the pid file, only if its command
  line is the bundled launcher.
- **Static files and branding.** Open WebUI copies its frontend's `static/` into `STATIC_DIR` at every
  start, so the signed bundle is never written: `STATIC_DIR` is in Application Support. Earendel's
  files (loader.js, chat.css as custom.css, icons, splash) are placed in the bundled frontend's
  `static/` at build time.

## The one-time upgrade from the chat in Docker

An install from before 0.3.1 kept its conversations in Postgres files under
`Application Support/Earendel/data/postgres`, which only Postgres reads. `earendel-setup docker-chats`
(`host/crates/setup/src/docker_chats.rs`), run by `mac-setup.sh` once the chat is signed in:

1. Docker not on this Mac or not running: nothing changes; the window says where the conversations
   are and offers to bring them over once Docker is open.
2. Docker running: reads every conversation from the running `earendel-postgres` with a read-only
   query and gives them to the chat's own import, as the account in `.env`.
   `docker-chats-imported.json` remembers each one brought over, so an interrupted start goes on
   where it was and none comes twice.
3. Only after every conversation came over: `docker update --restart=no earendel-open-webui`, then
   `docker stop earendel-open-webui`, so the old chat no longer takes port 47322. A refused step is
   tried again at the next start, before the chat waits for its port (`docker-chats retire`).

Known limit: at the first start after the upgrade with Docker Desktop open, the old container
usually holds 47322 before any conversation came over, so the chat cannot start and the window names
the program on the port. The person stops `earendel-open-webui` once and opens Earendel again; the
import and the turn-off then run. Earendel does not stop that container before the import (only
after it, as approved).

Postgres is only read: never started, stopped, recreated or removed. If it is not running, setup
says so in one sentence. The Postgres, Qdrant and SearXNG containers and every volume are never
named. Attached files and document vectors stay in the old install's folder.

## License

Open WebUI after v0.6.5 is under the Open WebUI License (BSD-3-Clause plus a branding clause,
`site-packages/open_webui-0.11.4.dist-info/licenses/`). Redistribution is allowed. The "Open WebUI"
branding must not be altered, removed or obscured, except for deployments with at most 50 users in
30 days, with permission, or with an enterprise license. What stays visible here:

- the name: the host shows **"Earendel · Open WebUI"** as the name (`/api/config`) and the page
  title (`task_loop::view::shown_name_for`, `shown_title`), and the child runs with
  `WEBUI_NAME=Earendel` ("Earendel (Open WebUI)" in the manifest and mails);
- the license files, the CLI version string and the frontend's `BRANDING.md` stay in the bundle.

The icons and splash images are Earendel's. **Before Earendel is distributed to more than 50
people**, the bundled frontend's Open WebUI logo and favicon must stay as shipped (drop the icon
overlay in `bundle-open-webui.sh`) unless written permission is obtained.

Open WebUI runs as a separate program next to Earendel (AGPL-3.0): an aggregate, not a combined
work. `Resources/open-webui/MANIFEST.tsv` lists every distribution with version, license and size.
Besides permissive licenses it includes LGPL-3.0 (ldap3, psycopg, psycopg-binary, pyxlsb) and MPL-2.0
(bidict, certifi, orjson, pathspec, tqdm) packages, used unmodified with their license files.

The measurements and live tests of the 2026-10-29 switch are in this file's git history and in
`docs/PROGRESS.md`.

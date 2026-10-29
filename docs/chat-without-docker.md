# The chat without Docker

Since this branch the chat (Open WebUI) can run from the app bundle, started and supervised by
`earendel-host`; Docker is no longer needed for it. Postgres and Qdrant were Earendel's choices,
not Open WebUI's: its defaults are SQLite (`env.py`, `DATABASE_URL`) and embedded Chroma
(`config.py`, `VECTOR_DB`), which is what the bundled chat uses.

## Pieces

| Piece | Where |
|---|---|
| Pinned dependency set (241 distributions, every wheel by SHA-256) | `packaging/open-webui/requirements.txt` |
| Bundle builder (install with `--require-hashes`, Earendel files over the frontend's `static/`, bytecode, signing, manifest) | `scripts/bundle-open-webui.sh`, called by `scripts/build-mac-app.sh` |
| Launcher (127.0.0.1 only, bounded graceful stop, stops when its host is gone) | `scripts/open_webui_serve.py` → `Resources/open-webui/serve.py` |
| Supervisor (restart with backoff, log, stop with the host, leftover from a pid file) | `host/crates/host/src/chat_server.rs` |
| Mode choice and start | `scripts/mac-setup.sh` `chat_mode`, `ensure_task_loop`, the native block before `ensure_docker` |
| Settings written outside the API (memory, full file context, retired model) | `scripts/pin-chat-models.py` `run_sql`: SQLite when `EARENDEL_CHAT_DB` is set, `docker exec psql` otherwise |

## How it runs

```
Earendel.app → mac-setup.sh (CHAT_MODE=native) → earendel-host :47321
                                                    └─ supervises: python3 -I -B Resources/open-webui/serve.py
                                                         Open WebUI 0.11.4 :47322 (127.0.0.1)
                                                         ~/Library/Application Support/Earendel/open-webui/
                                                           webui.db (SQLite), vector_db/ (Chroma), uploads/, static/, cache/
                                                         log: ~/Library/Application Support/Earendel/open-webui.log
```

- **Mode.** `EARENDEL_CHAT=native|docker`. Default: native when `Resources/open-webui/serve.py`
  exists, the host is Rust, and Docker's `earendel-open-webui` container is not running (a running
  Docker stack keeps serving its own data). `EARENDEL_HOST=python` (the rollback) means Docker.
  The mode is written to `~/Library/Application Support/Earendel/chat-mode`; a different mode
  restarts the host, and the window reads the account from Application Support when it says native.
- **Environment.** `chat_server::Config::child_env`: the Docker service's settings
  (`docker-compose.yml`) without Postgres and Qdrant, plus `OFFLINE_MODE=true` (no Hugging Face or
  plug-in downloads, no update check), the Docker image's telemetry switches, and paths in
  Application Support. Only `WEBUI_SECRET_KEY` and the admin account come from `.env`. Nothing else
  is inherited from the host's environment but HOME, USER, LOGNAME, TMPDIR, LANG, LC_ALL.
- **Models.** Chat and embedding go to `EARENDEL_OLLAMA_URL` (default `http://127.0.0.1:11434`),
  the local engine. Documents are answered from their full text (`RAG_FULL_CONTEXT`,
  `BYPASS_EMBEDDING_AND_RETRIEVAL`, set by pin-chat-models), so the embedding model is configured
  but not on the document path.
- **Web search.** `chat_server::Search`: with `EARENDEL_WEB_SEARCH_URL` and `EARENDEL_WEB_SEARCH_KEY`
  Open WebUI uses its "external" engine (`WEB_SEARCH_ENGINE=external`, `EXTERNAL_WEB_SEARCH_URL`,
  `EXTERNAL_WEB_SEARCH_API_KEY`; POST `{query, count}` with a Bearer key, answered by
  `[{link, title, snippet}]`, `retrieval/web/external.py`). The built-in search (session web-search,
  agreed with the coordinator) will serve `POST http://127.0.0.1:47321/earendel/web/search` with a
  host-provisioned key. Otherwise `EARENDEL_SEARXNG_QUERY_URL` (SearXNG JSON); with neither, web
  search is off. These are Open WebUI persistent settings: the environment counts until an admin
  saves them in the interface.
- **Supervision.** A child that exits is started again after 1 s, doubling to 30 s, back to 1 s
  after a minute of running. Before each start the supervisor waits up to 30 s for the port to be
  free. SIGTERM, SIGINT or SIGHUP to the host send SIGTERM to the child's process group and end the
  host at once (it must release 47321 for the next host). The child stops gracefully within 10 s;
  a host killed outright is noticed by the child's parent watchdog; a child still alive at the
  next start is stopped through the pid file, only if its command line is the bundled launcher.
- **Static files and branding.** Open WebUI copies its frontend's `static/` into `STATIC_DIR` at
  every start, so the signed bundle is never written: `STATIC_DIR` is in Application Support. The
  Earendel files the Docker service mounted over `static/` (loader.js, chat.css as custom.css,
  icons, splash) are placed in the bundled frontend's `static/` at build time, the same result.

## License

Open WebUI after v0.6.5 is under the Open WebUI License (BSD-3-Clause plus a branding clause,
`site-packages/open_webui-0.11.4.dist-info/licenses/`): redistribution is allowed; the "Open
WebUI" branding must not be altered, removed or obscured, except for deployments with at most 50
users in 30 days, with permission, or with an enterprise license. What stays visible here:

- the name: `WEBUI_NAME=earendel` becomes "earendel (Open WebUI)" (Open WebUI appends it to any
  other name), shown as the page title and in the interface;
- the license files, the CLI version string and the frontend's `BRANDING.md` stay in the bundle.

The icons and splash images are Earendel's, as they have been in the Docker deployment. That is
within exception (i) for the founder's own Mac (one person). **Before Earendel is distributed to
more than 50 people**, the bundled frontend's Open WebUI logo and favicon must stay as shipped
(drop the icon overlay in `bundle-open-webui.sh`) unless written permission is obtained.

Open WebUI runs as a separate program next to Earendel (AGPL-3.0): an aggregate, not a
combined work. `Resources/open-webui/MANIFEST.tsv` lists every distribution with version, license
and size. Besides permissive licenses (MIT, BSD, Apache-2.0, PSF, ISC) the build of 2026-10-29
lists LGPL-3.0 (ldap3, psycopg, psycopg-binary, pyxlsb) and MPL-2.0 (bidict, certifi, orjson,
pathspec, tqdm), used unmodified as separate Python packages with their license files; aiocache
(BSD, in its LICENSE file) and docx2txt (MIT, LICENSE.txt) declare none in their metadata;
sentencepiece 0.2.1 ships no license file in its wheel (upstream: Apache-2.0) — add its text to
`Resources/licenses/` before a public release.

## Branding: an open decision

The task module (both hosts: `task_loop/view.rs` and `handle.rs`, `scripts/task_loop.py`) has
always rewritten `/api/config`'s name and the page title from "earendel (Open WebUI)" to
"earendel", in the Docker deployment too. Open WebUI itself serves "earendel (Open WebUI)"
(measured on the bundled chat and on Docker's). That is allowed for one person (exception (i)) but
does not keep the name visible. Not changed here: it is the coordinator's and founder's call, and it
touches the frozen Python host. Removing the rewrite is two lines per host plus their parity tests.

`scripts/check.sh` green on `4a424c66` (1482 + 33 Python, Node, Rust SDK, 623 host tests, differentials).

## Measured (2026-10-29, M2 Max 64 GB, load average 20-40 from other sessions' builds)

| What | Result |
|---|---|
| Bundle on disk (`Resources/open-webui`, with bytecode) | 2.3 GB (2,271,562,746 bytes of site-packages; 1.8 GB before bytecode; torch alone 566 MB) |
| Distributions / signed Mach-O files | 241 / 617 |
| Bundle zipped (`ditto -c -k`, as the release zip) | 749 MB (748,669,112 bytes); the 0.3.0 app zip was about 32 MB |
| First start, empty data folder (migrations), launcher alone | 11.6 s to `/health` (26.2 s without shipped bytecode) |
| Start through `earendel-host`, empty data folder | 15.6 s until the task module proxies the chat (`GET /` 200) |
| Warm start through `earendel-host` (data kept) | 8.1 s |
| Child killed with SIGKILL | started again after 1 s, chat back in 10.4 s |
| SIGTERM to the host | child gone 0.21 s later |
| SIGKILL to the host | child gone 0.9 s later (parent watchdog) |
| Memory | 750-790 MB RSS, one process. Docker today: 730 + 46 + 291 + 89 MiB in four containers plus Docker's VM |
| Provisioning (`pin-chat-models.py` through the host, SQLite) | exit 0: tools `write_file`, functions `see_image`, `context_budget` (active, global), models Arc Light/Medium/Heavy active, memory and full file context on, compaction settings and `num_ctx` written; same ids as Docker's Postgres |

Not measured yet (needs the coordinator's GPU and screen slot, Docker Desktop quit): the built app,
a chat answer, a document answered from its content, quit and reopen with history, a project
request; the size of the built app's zip.

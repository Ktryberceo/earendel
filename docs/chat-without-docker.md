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
- **Follow-up questions.** The document goes into the system message (`RAG_SYSTEM_CONTEXT=true`),
  the engine keeps earlier reasoning (`preserve_thinking`), and Open WebUI's background tasks run on
  Light (`TASK_MODEL`, written by pin-chat-models): each turn's prompt starts with the previous one,
  so llama-server reuses its cache (docs/LEARNINGS.md, 2026-10-30).
- **Web search.** `chat_server::Search`: with `EARENDEL_WEB_SEARCH_URL` and `EARENDEL_WEB_SEARCH_KEY`
  Open WebUI uses its "external" engine (`WEB_SEARCH_ENGINE=external`, `EXTERNAL_WEB_SEARCH_URL`,
  `EXTERNAL_WEB_SEARCH_API_KEY`; POST `{query, count}` with a Bearer key, answered by
  `[{link, title, snippet}]`, `retrieval/web/external.py`). The built-in search (session web-search,
  agreed with the coordinator) will serve `POST http://127.0.0.1:47321/earendel/web/search` with a
  host-provisioned key (ready on branch ai/web-search, 8b380add). With neither variable set, the
  host uses that endpoint when its key file `~/Library/Application Support/Earendel/web-search-key`
  exists (`Search::built_in`). ai/web-search (fdfbd29b) creates that file at host start
  (`web_search::prepare()` before `serve()`). Since its 2089063a `prepare()` is the first
  statement of `main_with`, so it always precedes `chat_server::start_from_env()` after the merge. Otherwise `EARENDEL_SEARXNG_QUERY_URL` (SearXNG JSON); with neither, web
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

## Branding

Open WebUI itself serves "<name> (Open WebUI)". On the chat without Docker (coordinator's
decision 2026-10-29) the host shows **"Earendel · Open WebUI"** as the name (`/api/config`) and the
page title (`task_loop::view::shown_name_for`, `shown_title`, chosen by `chat_server::native()`),
and the child runs with `WEBUI_NAME=Earendel` (manifest, mails: "Earendel (Open WebUI)").

The Docker path keeps its rewrite to "earendel" for now (a separate decision). It happens in:
- Rust host: `host/crates/host/src/task_loop/view.rs` `shown_name` and the `<title>` replacement
  in `view::shown_title(.., false)`, called from `task_loop/handle.rs` (proxy of GET responses);
- Python host (frozen rollback): `scripts/task_loop.py` `shown_name` (line 318) and the title
  replacement at line 1914.

`scripts/check.sh` green on `4a424c66` and again on `8af514c3` (625 host tests) (1482 + 33 Python, Node, Rust SDK, 623 host tests, differentials).

## Measured (2026-10-29, M2 Max 64 GB, load average 20-40 from other sessions' builds)

| What | Result |
|---|---|
| Bundle on disk (`Resources/open-webui`, with bytecode) | 2.3 GB (2,271,562,746 bytes of site-packages; 1.8 GB before bytecode; torch alone 566 MB) |
| Distributions / signed Mach-O files | 241 / 617 |
| Signed app built from `8af514c3` (scratch dist, Developer ID, not notarized) | 2.4 GB app, 806 MB zip (805,713,738 bytes), built in 186 s with uv's cache; `codesign --verify --deep --strict` passes before and after a chat start; chat from the built app ready in 12.4 s, chromadb/onnxruntime/torch/cv2/pyarrow load under the hardened runtime |
| Bundle zipped (`ditto -c -k`, as the release zip) | 749 MB (748,669,112 bytes); the 0.3.0 app zip was about 32 MB |
| First start, empty data folder (migrations), launcher alone | 11.6 s to `/health` (26.2 s without shipped bytecode) |
| Start through `earendel-host`, empty data folder | 15.6 s until the task module proxies the chat (`GET /` 200) |
| Warm start through `earendel-host` (data kept) | 8.1 s |
| Child killed with SIGKILL | started again after 1 s, chat back in 10.4 s |
| SIGTERM to the host | child gone 0.21 s later |
| SIGKILL to the host | child gone 0.9 s later (parent watchdog) |
| Memory | 750-790 MB RSS, one process. Docker today: 730 + 46 + 291 + 89 MiB in four containers plus Docker's VM |
| Provisioning (`pin-chat-models.py` through the host, SQLite) | exit 0: tools `write_file`, functions `see_image`, `context_budget` (active, global), models Arc Light/Medium/Heavy active, memory and full file context on, compaction settings and `num_ctx` written; same ids as Docker's Postgres |

Not measured yet (needs the coordinator's GPU and screen slot and Giuseppe's OK to quit Docker Desktop): the built app,
a chat answer, a document answered from its content, quit and reopen with history, a project
request.

## App run plan (waits for the coordinator)

Preconditions: Giuseppe's OK to quit Docker Desktop (it also stops other projects' containers:
another project's Postgres, a Kubernetes cluster); the rc1 real-app test finished; no other inference
(`/api/ps` empty, no bench process) and the build lock free.

1. Build: `EARENDEL_DIST_DIR=<scratch dist> bash scripts/build-mac-app.sh` under the build lock
   (signed; not notarized, not installed into /Applications). Record app size and zip size.
2. Quit Docker Desktop. Check: `docker ps` fails, nothing listens on 47322.
3. Open `<scratch dist>/Earendel.app`. Setup picks the native chat (`chat-mode` = native), replaces
   the running host and starts Open WebUI. Measure: launch → "Earendel è pronto." (setup phases),
   host start → `[earendel-host] started the chat` → first `GET /` 200 (`open-webui.log`).
   Fresh chats: a new `open-webui/webui.db` in Application Support; nothing from Docker is moved.
   The account is the one already in `~/Library/Application Support/Earendel/.env` (it exists on
   this Mac), created anew in the fresh database at the first start; the window signs in with it.
4. As a person, in the window (computer use):
   a. chat: a short question in Italian, answered by Arc Light, with visible progress;
   b. document: attach a small text file with one invented fact ("Il codice del magazzino è
      ZEFIRO-4471") and ask for it; the answer must contain the code;
   c. quit Earendel (Cmd-Q) and reopen: both chats listed and readable; then also stop
      `earendel-host` (SIGTERM, as setup does) and reopen: history still there;
   d. project: "Scrivimi un programma Python che conta le parole di un file di testo"; the
      developer job runs and delivers as with Docker.
   e. the name "Earendel · Open WebUI" is visible in the page title.
   f. the seven rc1 failures (output/S4-registro.md rows 33, 38, 39, 42, 43, 44, 45), on a build
      that includes ai/031-rc1-fixes (commit from the coordinator), with new wordings. The chat is
      fresh, so the projects and chats they continue are made again first. Files, with answers
      computed when they were written (session scratchpad `run-files/`):
      - `passeggiate_novembre.csv` (separator `;`, decimal comma): most km 11/11/2026, 9,4 km;
        total 36,7 km; minutes per km 12,34 (total over total; 12,35 as the mean of the six ratios);
      - `registro-assemblee.txt` (210 KB, about 70K tokens): administrator since 1 March 2024 the
        geometra Ettore Bassani, 3.150 euro a year (before: ragioniera Lidia Ferraro); roof:
        Coperture Lariane srl, 41.800 euro plus VAT; "Falegnameria Brenna & Figli" 37 times.
      | rc1 row | New wording (after the preparation shown) |
      |---|---|
      | 33 | attach the CSV: "Dal file allegato: quale giorno ho fatto più strada e quanti chilometri in tutto?" |
      | 38 | after a project "programma Python che rinomina le foto di una cartella mettendo la data davanti al nome", in a new chat: "Per il progetto <id>: prima di cambiare i nomi mostrami la lista dei cambiamenti e aspetta un sì o un no." |
      | 39 | after a project "programma Python che legge un file con un voto per riga e stampa la media", in its chat: "Con un file senza voti il programma non deve fermarsi con un errore: deve dire che non ci sono voti." |
      | 42 | quit, reopen, the CSV chat: "In media quanti minuti mi servono per un chilometro?" |
      | 43 | quit, reopen, the grades chat: "Se gli passo un file con 5, 6, 10 e 7, che cosa stampa?" (expected the program's output for mean 7) |
      | 44 | attach `registro-assemblee.txt`: "Chi amministra il condominio adesso, da quando e quanto prende? E a chi è andato il tetto, per quanto?" |
      | 45 | same chat: "Quante volte compare la Falegnameria Brenna & Figli nel registro?" |
5. Measure memory (`ps -o rss` and `footprint` of the host and its chat child) and record
   everything in this file, ROADMAP E1 and PROGRESS.
6. Leave Docker Desktop for Giuseppe to start again; delete nothing.

## Live test in the app (2026-10-29 23:17-23:55, build dist-e1 = a16b040e, embedded engine, Heavy)

Docker and Ollama closed at launch; Giuseppe started Docker Desktop again at about 23:33, so times
from then on were taken **under load (Docker active)**. Time = the host's `first_content` event.

| Request | Path | First word | Result |
|---|---|---|---|
| First start | setup | – | FAIL in 3.6 s: "llama-server: Connection refused" (setup asked before the router listened; engine fix 6ce7b913, merged after the test). After Riprova: chat ready in 40 s, 85 s from launch; Heavy + Light resident at 262144 |
| (a) short question | chat | 13.1 s | PASS |
| (b) attached note, code | chat | 7.6 s | PASS (ZEFIRO-4471) |
| (d) grades program | develop | 6:40 total | PASS, "Progetto verificato"; run by hand: 5, 6, 10, 7 → 7.0 |
| rc1 33, CSV with `;` | chat | 34.3 s | FAIL: 9 km and 34 km (decimal comma read as an integer; truth 9,4 and 36,7) |
| rc1 39, empty-file correction | develop | 6:44 total | PASS (run by hand: "Non ci sono voti nel file") |
| (c) quit and reopen | – | – | PASS, all chats kept; also after the host restarted |
| rc1 43, "what does it print" | chat | 39.8 s (load) | PARTIAL: 7.0 right, computed rather than run, then a write_file/search_memories loop until stopped |
| rc1 42, minutes per km after reopening | command | – | FAIL: blind `csv.DictReader` → `KeyError: 'km'` (the rc1 preview fix only covers a message that carries the file) |
| rc1 44, 205 KB register | chat | 264 s (load) | PASS (Bassani, 1 March 2024, 3.150 €; Coperture Lariane, 41.800 € + IVA) |
| rc1 45, count | chat | 386 s (load) | PASS (37) |
| rc1 38 | – | – | not run (30-minute limit) |
| Images | – | – | skipped: qwen3-vl not usable without a download (known limit) |

- No connection from the host or the chat to Docker's ports (lsof at 23:34).
- **Bug found and fixed (e804f5de):** after Docker Desktop restarted, `earendel-open-webui` was Up
  without a published port (the native chat held 47322); `docker_chat_running` said yes, setup chose
  docker mode, restarted the host without the native chat and sign-in failed. Now Docker's chat
  counts only when `docker port earendel-open-webui 8080/tcp` answers. Relaunching with
  `EARENDEL_CHAT=native` brought the chat back in 23 s, data intact.
- Memory during the test: Heavy 20.8 GB and Light 10.1 GB resident in llama-server, host 25 MB,
  chat 0.1-0.8 GB, 16.5 GB of swap in use.

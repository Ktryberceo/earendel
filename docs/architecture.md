# Architecture

A map for orientation. When this file and the code disagree, the code wins: fix this file.

## Runtime components

```
Earendel.app (Swift: packaging/EarendelWindow.swift, Workspace*.swift, DeveloperWindow.swift, Setup*.swift)
  └─ WKWebView ──► task module  127.0.0.1:47321   scripts/task_loop.py   (bundled Python)
                     ├─ proxies the chat UI ──► Open WebUI 127.0.0.1:47322 (Docker) ──► Ollama
                     ├─ intercepts /api/chat/completions: routing (reasoning.py), file
                     │  actions (file_contract.py), developer and REA jobs
                     └─ /earendel/* endpoints: projects, Heavy model, diagnostics, verification
Ollama  127.0.0.1:11434  native (GPU)   models prepared by scripts/prepare_models.py
Docker: Open WebUI, Postgres, Qdrant, SearXNG   (docker-compose.yml; real user data)
```

Without Docker (default when Docker's chat container is not running, docs/chat-without-docker.md):
`earendel-host` supervises the bundled Open WebUI (`Resources/open-webui`, `chat_server.rs`) on
47322 with SQLite and Chroma in `~/Library/Application Support/Earendel/open-webui/`.
- **Embedded engine** (opt-in, `model-engine.json` `{"engine": "embedded"}`; Ollama is the default):
  `Resources/earendel-engine` (`host/crates/engine`) takes Ollama's place on 11434 with the same API
  and supervises the bundled llama.cpp `llama-server` (router mode, loopback 47323). Models are the
  Ollama blobs mapped by digest, read-only, or Earendel's own `models/` store. See
  [research/embedded-engine.md](research/embedded-engine.md).
- `scripts/mac-setup.sh` prepares and starts everything; `scripts/prepare_models.py` downloads
  and warms models at every start (GGUF sources for Light/Medium, see LEARNINGS);
  `scripts/resident_model.py` keeps the chosen chat model loaded.
- `scripts/build-mac-app.sh` assembles and signs `Earendel.app` with bundled Python and the
  scripts; `scripts/notarize-mac-app.sh` notarizes, staples and zips it.

**Session search** (Rust host, `host/crates/host/src/session_search.rs`, 2026-11-01): an FTS5 index
(BM25, `unicode61 remove_diacritics 2`) of the person's chats and job journals in
`~/Library/Application Support/Earendel/session-index.sqlite3` (0600, rebuilt from the sources when
missing or of another schema). Sources, only read: `webui.db` (read-only connection; a chat is read
again when its `updated_at` changes) and `Projects/<account>/progetto-*/.earendel/journal/*.jsonl` (when
size or mtime changes), with the receipts naming each project's chat and the routines' runs marking
routine chats. Every search first brings the asker's rows up to date; nothing unchanged is reread.

| Endpoint | For | Contract |
|---|---|---|
| `POST /earendel/mcp/sessions` | Open WebUI's chat (`TOOL_SERVER_CONNECTIONS` entry `earendel-sessioni`; every Arc model lists `server:mcp:earendel-sessioni` in its `toolIds`) | MCP, JSON answers; `Authorization: Bearer <session-search-key>` (0600 file in the support folder, else 401); `X-Earendel-User: {{USER_ID}}` and `X-Earendel-Chat: {{CHAT_ID}}`. One tool, `cerca_sessioni {query?, sessione?, limite?}`: up to 3 (max 5) sessions with two snippets of 300 characters, routines last, the asking chat left out; with `sessione` one session whole, messages cut at 2000 characters, 12000 in all. |
| `GET /earendel/sessions/search?q=…` | the native sidebar | the app's Bearer login, no browser origin (else 403); `{"results": [{"chat_id", "kind", "title", "snippet", "routine"}]}`, up to 50 chats, every word in one message; a job counts for its project's chat. |

**Web search** (Rust host, `host/crates/web`, 2026-10-29): `earendel-web` asks DuckDuckGo (html,
then lite) without a key, SearXNG when configured, Brave/Tavily only with the person's key, falling
back on any failure; reads pages as bounded text with their source; caches both in
`web-cache.sqlite3` under the support folder. The app's developer jobs get `web_search` and
`read_web_page`. Details: `docs/research/web-search/`. Endpoints of the task module (`host/src/web_search.rs`):

| Endpoint | For | Contract |
|---|---|---|
| `POST /earendel/web/search` | Open WebUI's chat (`WEB_SEARCH_ENGINE=external`, `EXTERNAL_WEB_SEARCH_URL=http://127.0.0.1:47321/earendel/web/search`) | Open WebUI's "external" engine (`retrieval/web/external.py`): body `{"query": str, "count": int}`, `Authorization: Bearer <key>`; answers a JSON list of `{"link", "title", "snippet"}`. When no provider answers (no network, every provider failed) the list is empty, as Open WebUI treats errors as no results; the reason goes to the host's stderr log as `[earendel-host] web search (chat): status=… [provider=outcome ms, …]`, never the query text. Wrong or missing key: 401. |
| `GET /earendel/web/search?q=…&limit=N` | other local programs | SearXNG's JSON shape plus an `earendel` object (provider, cache state, attempts, message) |
| `GET /earendel/web/page?url=…&from=N&chars=N` | other local programs | readable text with the source URL, bounded |

The key is made by the host: `web_search::local_key()` returns `EARENDEL_WEB_SEARCH_KEY` when set,
else reads `~/Library/Application Support/Earendel/web-search-key` (64 hex characters, mode 0600).
The host creates that file first thing at startup, before any service and before it listens on 47321 (`web_search::prepare`, test
`host/crates/verify/tests/web_key_at_startup.rs` from an empty home), so on a fresh Mac it exists
before the chat server starts; with `EARENDEL_WEB=off` no key is made. The chat server, in the same
process, passes it to Open WebUI as `EXTERNAL_WEB_SEARCH_API_KEY`. All three endpoints also require a `Host` header naming this Mac
(127.0.0.1, localhost, [::1], host.docker.internal) and refuse requests with a browser `Origin` or a
`Sec-Fetch-Site` other than `none`. `EARENDEL_WEB=off` turns the web off (the POST then answers `[]`).
## Models in memory: two or one (`memory_mode`)

`model-engine.json` › `memory_mode` decides how many chat models stay loaded (engine `plan::MemoryMode`):

- `two` (default): Light (the classifier) stays beside the level that works; on 64 GB each in Q4, and
  «Usa per» gives a level the budget less Light's 11.1 GB.
- `one`: only the working level stays loaded and has the whole budget (41.2 GB on 64 GB), so a lighter
  compression fits at 256K (Inkling 2 Mini Q8_0: 38.8 GB). Light is never resident: its requests,
  the classifier's among them, go to the loaded level (`policy::Policy::with_mode`). The engine says
  `"memory_mode": "one"` in `/api/ps`; the host then keeps the classifier's quick choice (the fixed
  rules first, then the loaded level without thinking) and never asks again with thinking
  (`chat_agent::one_model_in_ps`). Every route is logged with its time (`route … in … ms`).
- `auto`: `one` when Light does not fit beside the largest level, `two` otherwise.

Measurements behind the choice: `output/memoria-modelli/` (one-shot Arc Bench, memory, reading speed).

## Workspace panels (native app)

### Capacità page

The sidebar row "Capacità" (under "Nuova conversazione") draws `packaging/CapabilitiesPage.swift`
over the chat. Its data is `GET /earendel/capabilities` (native app only: local Host, no `Origin`
or cross-site `Sec-Fetch-Site`, a `Bearer` login that Open WebUI accepts): `{"groups": [{"title", "tools": [{"id", "title", "description", "where": chat|projects|both,
"internet", "state": active|off|unavailable, "reason", "switch", "tools"}]}], "models": [{"name",
"context"}] | null}`. The rows live in `host/crates/host/src/capabilities.rs`, next to the tool
names the chat (`chat_agent::payload`) and the developer job (`developer_tools`,
`developer_subagent`) register; a test fails when a registered tool is missing from the page. State
is measured: programs where the sandbox looks for them, Ollama's model list, dictation as
`chat_server::voice_sides` finds it (the speech servers in `Resources/voice`, served by the engine as `/v1/audio/*`). `POST /earendel/capabilities/{id}` with `{"on": bool}`
changes only rows with `"switch": true`, today `skill_learning` (developer-settings.json). Web
search has no switch.

Memoria (`host/crates/host/src/personal_memory.rs`) is a short profile of who the person is and how
they work, one file per Open WebUI user in `~/Library/Application Support/Earendel/memory/<key>.json`
(0600; the key is the one of the user's Projects folder, and only a login Open WebUI accepts reads or
writes it). It is written only
from the person's words: a chat message that names the memory ("salva in memoria che …") or the
Memoria page adds a confirmed entry; a plain "ricorda che …" or a model's suggestion is only proposed
(`pending`) until the person confirms it. Confirmed entries are capped at 1,500 characters (300 each).
The chat's filter (`scripts/context_budget.py`, file named by `EARENDEL_PERSONAL_MEMORY`) adds the saved
`prompt` of the request's user to the system message after today's date, for a model on this Mac or
with `cloud` on; the app's jobs get their owner's `<person>` line after their `<today>` line. Routes,
with the Capacità rules: `GET /earendel/memory` → `{"entries": [{"id", "text", "source", "added_at"}],
"pending": [...], "used", "limit", "entry_limit", "cloud"}`; `POST /earendel/memory/entries` `{"text"}`;
`POST /earendel/memory/entries/{id}` `{"text"}` (edit); `DELETE /earendel/memory/entries/{id}`;
`POST /earendel/memory/entries/{id}/confirm`; `POST /earendel/memory/pending` `{"text"}`;
`POST /earendel/memory/cloud` `{"on"}`. Each change answers the new view; errors are
`{"reason": empty|too_long|full|too_many_pending|not_found|text_required|on_required|unreadable|write_failed}`
with 400, 404, 409 or 500.

"@path" in a chat message (the composer's "@" picker) names a file of the project this chat's job
delivered (`host/crates/host/src/at_references.rs`; the folder comes from the host's receipt, so a
chat without a delivered project has no project files). The file is read as an attachment is: opened
from `/` component by component without following a link, a regular file with one link, no hidden
file or folder, at most 1 MB, UTF-8 text or a document read by earendel-documents. A chat answer gets
the text in the person's message (24,000 characters a file, 60,000 in all, at most 8 files); a
project job copies the files into build/in/ as inputs. What was not read is named with its reason,
to the person in the chat or as a progress line of the job. The picker lists the files from
`GET /earendel/chat-files?chat=<id>` (native app only, as Capacità): `{"project": slug or null,
"files": [relative paths], "truncated"}`, the project found by the same rule as the turn
(`completion::delivered_root`, from the chat's current message) and only files the reader accepts
(no hidden entry or link, one link, at most 1 MB, not under node_modules, target, __pycache__, venv,
dist or build; at most 2,000).

Design: `docs/design/journal-and-workspace-ui.md` §3 (branch `ai/journal-ui-design`). The chat
stays Open WebUI in a WKWebView; the app draws native panels around it
(`packaging/WorkspaceViews.swift`, pure logic in `packaging/Workspace.swift`):

```
 ● ● ●  [⊟]      ● Spese  ○ Nuova sessione  +                                       [⊟]
┌ Sessioni ⇔ ───┬──────────── chat (WKWebView) ────────────┬⇔ PROGETTO-…  ⌂ ↻ ┐  both views,
│ Cerca… [≡]    │  … answer with folded steps …            │ ▸ src             │  closed until
│ dots by state │  [status stack, only while working]      ├ TERMINALE Arc zsh 1 + Stop
│               │  [composer]                               │ $ _               │
└ Arc pronto · Heavy   [cartella] progetto-…          Scarico Heavy · 42%  ·  In corso da 1:05 ┘
```

- **Title bar** (2026-11-01): the sidebar toggle, the open sessions as tabs above the chat (a tab
  follows the page's address: a sidebar row, a notification or Open WebUI's own link opens or
  brings forward its tab; `+`/⌘N a new session, ⌘W closes, ⌃⇥ cycles; at most 10, the oldest not
  shown closes) and, at the right end, the project panel's toggle (⌥⌘B). Logic: `SessionTabs` in
  `Workspace.swift`; drawing: `SessionTabsBar` in `WorkspaceViews.swift`.
- **Column edges** drag (8 pt over each border, double click = default) and are saved in
  UserDefaults (`EarendelSidebarWidth` 200–420, default 260; `EarendelPanelWidth` 240–760, default
  280); in a narrow window the panel gives way first, then the sidebar, so the chat keeps 380 pt
  (`PaneWidths`). The sidebar still collapses with its toggle (⌃⌘S).
- **Sessions filter** (the button right of Cerca…): Raggruppa (per data, per progetto), Ordina
  (ultima attività, titolo), Stato (tutte, in corso, da leggere, da guardare, concluse), Mostra le
  archiviate (Open WebUI's `GET /api/v1/chats/archived`), Comprimi/Espandi tutto (a section header
  click folds one), Segna tutte come lette (`/seen` per unread chat). Saved except folding. Right
  click on a row: Apri, Fissa/Togli, Archivia/Ripristina (`POST /api/v1/chats/{id}/pin|archive`).
- **Project panel** (`ProjectPanel.swift`): the session's project folder
  (`Projects/<account>/<project>` from `/earendel/chat-files`, never outside the account's folder)
  as a read-only tree (no `.earendel`, `.git`; links shown, not followed; Spazio/double click =
  Quick Look, right click = Apri, Mostra nel Finder, Copia il percorso), refreshed every 10 s while
  open. Below, the terminals: «Comandi di Arc» (the Attività view narrowed to the session's
  project: its jobs in plain words, Ferma) and, only when the person presses `+` (never by itself:
  the folder is Arc's), their login shell in a pseudo-terminal in the project folder
  (`ShellTerminal.swift`, `forkpty`; the screen is `TerminalScreen.swift`, an xterm subset); Stop =
  Ctrl-C, closing a tab hangs the shell up. «Apri» refuses programs, scripts and apps (Finder only).
- **Attività di Arc** (sidebar, `TerminalPage.swift`, formerly «Terminale»): every session's jobs
  from the journals, grouped by project with the session's title, newest first; per job the
  request, state (in corso, finito, fermato, non riuscito), date, duration, helpers, «Apri la chat»,
  and steps in plain words ("Ha eseguito i test: 22 passati", "Ha scritto 3 file"; raw command and
  output under «comando»); the work in progress on top with Ferma; filters by state and project.

- **Modes** (menu Vista, UserDefaults `EarendelViewMode`): Semplice (sidebar, stack with goal,
  requirements and step, status bar) and Avanzata (plus the project under each row, the stack's
  detail line and check counts, the timer in the bar). Nothing in the host
  depends on the mode. Appearance (Sistema, Chiaro, Scuro; dark by default) sets the window's
  appearance and Open WebUI follows it (`theme = system`). Open WebUI's own sidebar is hidden by
  injected CSS (`#sidebar`) while the native one shows; "Usa la barra laterale di Open WebUI"
  brings it back.
- **The host decides every state** (`host/crates/host/src/task_loop/workspace.rs`), bearer token of
  the local account, Rust host only (the Python rollback answers 404 and the panels say so):

| Endpoint | Answer | Source |
|---|---|---|
| `GET /earendel/status` | `{ollama:{reachable}, resident:[{model, role, chat}], tone, line, activity, busy:[{chat_id, model, elapsed_ms}]}`; `line` is "Arc pronto · Heavy", "Arc · modello non caricato" or "Motore non raggiungibile"; `activity` is non-empty only while a model loads (a live turn's model not in `/api/ps`) or Heavy downloads | Ollama `/api/ps`, `heavy_model.status`, live turns |
| `GET /earendel/sessions` | `{sessions:[{chat_id, title, updated_at, pinned, project, state, state_text}]}`, `state` ∈ `working`, `needs_input`, `failed`, `unread`, `done`, `idle` | Open WebUI chat list and pinned list, live and routing turns, newest job receipt per chat (`Projects/<account>/.earendel-jobs`), seen marks |
| `POST /earendel/sessions/{chat_id}/seen` | `{seen}`; the app posts it for the chat on screen | `Projects/<account>/.earendel-sessions.json` (`baseline` = first listing, so old chats start read) |
| `GET /earendel/sessions/{chat_id}/stack` | `{active:false}`, or `{active:true, goal, requirements:[{n, text, state}], plan:[{step, status}], step, detail, checks:{passed, failed}, elapsed_ms}`; requirement `state` ∈ `pending`, `ok`, `failed` (the acceptance contract's checks, ticked by the checker's last verdict) or `none` (brief requirements when there is no contract) | the running job's `ToolState` (`brief`, `plan`, `acceptance_contract`, `checker_verdict`) and its progress |

Ownership: `stack` answers 404 unless Open WebUI shows that chat to the caller (`GET /api/v1/chats/{id}` with the caller's token), and `busy` lists only turns sent with the caller's token.

- **Status stack**: drawn by `packaging/loader.js` right above `#message-input-container`, in the
  page flow, polled every second; a ridge folds it per chat (`localStorage`). The same file bounds
  open reasoning and step blocks (`button[aria-expanded=true] + div`) so they scroll (S4 defect 4).
- **Status bar** replaces the Heavy mark beside the model selector (S4 defect 3);
  `heavy-discovery.js` keeps only the guard against a stale link to a missing Heavy.

### Review: the interface expected from the journal (not wired yet)

The project panel reads the files and runs the terminals itself; a Review (what the last job
changed, restore) waits for the action journal (J1, branch `ai/j1-journal-undo`,
`host/crates/job/src/journal.rs`) to be exposed. The app will ask per chat on screen, under the
same auth, so it never needs a project id of its own:

| Endpoint (expected) | Answer | Built from |
|---|---|---|
| `GET /earendel/sessions/{chat_id}/files` | `{project, files:[{path, bytes}]}`, host-owned folders (`.earendel/`) excluded, paths relative | the chat's project (newest receipt's `workspace_slug`) |
| `GET /earendel/sessions/{chat_id}/review` | `journal::review(root)` as it is: `{job_id, started, ended, outcome, request, files:[{path, op, before_sha256, after_sha256, current_sha256, changed_outside, plus, minus, diff, diff_truncated}], changed_outside, open_intents, restorable}` | journal `file` records and blobs |
| `POST /earendel/sessions/{chat_id}/restore` `{job_id}` | `journal::restore`'s result or its refusal reason | journal |
| `GET /earendel/sessions/{chat_id}/commands` | `[{stream, call_id, line, cwd, backend, started, ended, exit_code, timed_out}]` for the last job | journal `command` records |
| `GET /earendel/sessions/{chat_id}/streams/{n}?from=<offset>` | `{bytes, next, done}` | the job's stream files (polled every 500 ms while a tab is open) |

Routes go in `workspace.rs` beside the ones above; `handle.rs` already sends every
`/earendel/sessions/*` there.

## The developer job (request → verified program)

1. **Intent** — `developer_intent.py` decides whether a chat message is a development request
   and builds the contract: runtime (`rust`/`python`/`node`), graphical (`needs_launch`),
   build, Desktop export, limits (`DEVELOPER_LIMIT_S`).
2. **Runtime** — `developer_runtime.py` owns the turn: workspace, progress events, publication
   of the result card, Desktop copy (`desktop_copy`), receipts.
3. **Brief** (M1.8) — `developer_brief.py`: before any code the tool loop asks the job model for a
   structured brief (goal, requirements, interfaces, constraints, acceptance, open questions);
   the chat shows "Ecco cosa preparo: …". A question that changes the result stops the job and is
   asked; the answer continues from the original request by host receipt. The original request
   stays authoritative next to the brief for the developer and reviewer v2.
4. **Job** — by default (M1.3) `developer_tools.py` `ToolLoopJob` with reviewer v2
   (`developer_review_v2.py`, Arc Heavy reviewing when installed): the model works in small
   tool calls (list/read/write/edit files, `run_check`, `run_command`, `check_web`, `finish`). At
   `finish` the host only observes facts (founder decision 2026-11-25: the host does not judge
   whether the work is right): the mandatory build or syntax check, the project's own tests, the page
   in the browser and the tests the project already had. A real error message there sends the work
   back once; then it is delivered at once. There is no acceptance contract, checker, model review
   or «verificato / con riserve» label any more. The chat lists what ran — the host's checks and
   the model's last run per file, with exit code and an output excerpt — or says «Non l'ho
   eseguito»; checks that only guess a form (ASCII-only words, an unused helper, a window not
   observed…) are notes «Da guardare quando lo provi». The person tries it and iterates in the chat;
   a follow-up continues the same project, and a file it already had is changed with `apply_edit`,
   not rewritten. A job that stops before delivery ships `progetto.zip` and says why and what ran. `read_file` also returns the person's attached
   documents in `build/in/` as text by page (PDF, .docx, .xlsx, .pptx, .ipynb; 12,000 characters per
   read), parsed offline by `host/crates/documents` in the helper process `earendel-documents`
   (beside `earendel-host`, CPU-limited, killed at 30 s); Rust host only. The previous engine, `developer_jobs.py`
   `DeveloperJob.run()` (one constrained JSON plan per round, review v1), stays behind the menu
   item "Usa il motore di sviluppo precedente" and always runs migrations and read-only
   verification (`developer_runtime.developer_job_class`).
5. **Workspace** — `host/crates/sandbox` (`Workspace`): per-project directory, sandboxed execution
   (`sandbox-exec` policies, no paths outside the project, no network except, in a job's protected terminal, pip, npm and cargo reaching the official package registries through the host's allow-listing proxy on loopback, `registry_proxy.rs`), check profiles
   (`rust_build`, `rust_test`, `python_test`, `node_test`, …), `package_app` (ad-hoc signed
   `.app`), `export_zip`, `copy_app_to`.
   `run_command` runs one allowlisted program (python3, node, rustc, ffmpeg, ffprobe) writing only
   `build/`; in project jobs anything else goes to `run_shell`: zsh in sh emulation (`SHELL_COMMAND`;
   macOS `/bin/sh` writes here-documents to `/tmp`) in the same sandbox,
   with a private PATH of those programs plus `SHELL_TOOLS` (ls, cat, grep, sed, …; never pbcopy,
   osascript, open) and exec allowed only for them. Test profiles may start children, and
   sandboxed leftovers are swept after each run.
   **Diagnostics after a write** (Rust host, 2026-10-29) — after every successful `write_file` or
   `apply_edit` of a `.rs`, `.py`, `.c`/`.h`, `.cpp`/`.cc`/`.hpp` or `.swift` file the tool loop runs
   the sandbox profile `diagnose` on it (`host/crates/job/src/write_diagnostics.rs`) and adds
   `diagnostics` to the write result: the checker, its seconds, the error count and at most 6
   located error lines (written file first), or `skipped` with the reason (`over_budget` past 15 s,
   then `over_budget_earlier` after two in a row for that language). Checkers are the compilers on
   the Mac, run once, no language server: `rustc --test --emit=metadata` through `main.rs`,
   `compile()` (syntax only), `clang -fsyntax-only`, `swiftc -typecheck` of all Swift files. The
   profile writes only its private folder and the Swift module cache in `$TMPDIR`. Off with
   `EARENDEL_WRITE_DIAGNOSTICS=off`; the Python host has no such profile and adds nothing.
   **Toolchain pack** (M2, 2026-10-29) — node, rustc, cargo, ffmpeg and ffprobe come first from
   `~/Library/Application Support/Earendel/toolchains/manifest.json` (`host/crates/sandbox/src/toolchains.rs`,
   prepared by `scripts/prepare_toolchains.py` from pinned archives, or filled by the engine on a Mac
   without Node or Rust: the pinned nodejs.org and static.rust-lang.org builds, `engine/src/mirror.rs`),
   then from `PATH` (Homebrew, rustup); clang, the SDK and swiftc always come from Apple's tools, which
   only the person can install (`xcode-select --install`). Inventory: `docs/offline/dependencies.md`.
   **Offline libraries** (2026-11-25) — `<support>/offline-packages` (or `EARENDEL_OFFLINE_PACKAGES`),
   filled by `scripts/offline-packages.sh`, is read-only in every policy (`policy::read_additions`).
   Cargo replaces crates-io with its vendor folder; pip gets `PIP_NO_INDEX` and `PIP_FIND_LINKS` (the
   interpreter's wheelhouse) and installs into `build/venv`; npm runs `--offline` on a clone of the cache
   in `build/.npm-cache` and installs into `build/node_modules` (`NODE_PATH`). Both `bin` folders come first
   on run_shell's PATH, and npm/npx are shell programs. `install_package` (`Workspace::install_offline`,
   `host/crates/sandbox/src/offline.rs`) runs the same commands in the job's sandbox. Details: `docs/offline/packages.md`.
   **Docker backend** (2026-10-26, off by default) — `developer_docker.py`: when
   `developer-settings.json` has `"docker": {"enabled": true}` (or bench `--docker`) and the job's
   runtime is listed (default python, node) or the contract sets `needs_linux`, `run_command`/`run_shell`
   lines run in a fresh Linux container from the local `earendel-toolchain:1` image, pinned by image ID,
   `--pull never`, `--network none`, sources read-only at `/work`, only `build/` writable, no
   capabilities, CPU/memory/process limits; same result shape plus `backend: docker`. `build/app`
   (a macOS binary from the host's `rust_build`) and `run_check` stay in the sandbox. One-time setup:
   `scripts/setup-docker-toolchain.sh` (Debian 13: Python 3.13, Node 20, GCC 14, make, binutils).
   **Subagents** (2026-10-26; on by default in the Rust host's developer jobs since 2026-10-30, off in
   the bench and the Python host) — `developer_subagent.py` / `.rs`: with `delegate` on (bench `--delegate`;
   the app: Capacità → Sotto-agenti, `"delegate": false` in developer-settings.json turns it off) Arc may call `delegate(task, kind)`; a subagent on the same model gets a fresh short
   context (its own instruction, the task, the file list), a restricted tool set (explore: read only;
   diagnose: plus checks and commands; experiment: plus writes, every changed source restored
   afterwards), 10 turns by default (Settings › Models › Helpers, 4-40), a conversation of 64 KiB on a
   model served at 64K that grows with the served context as Arc's view does, no wall clock (founder,
   2026-11-29: no time cap cuts a slow model), and returns at most 8,000 characters.
   It cannot finish, ask or delegate; at most 6 delegations per job.
6. **Review** — only the previous engine (`DeveloperJob`: migrations, read-only verification) still
   reads its code once with `developer_review_v2`; its concerns are written as a note, never a label.
   The tool-loop job has no review since 2026-11-25.
7. **Learned skills** (M1.24) — `developer_skill_learning.py`: after a native-chat tool-loop job,
   `developer_runtime.learn_after_job` records the skills it read and the host's verdict
   (`skill_usage.py`) and queues it when the host verified it (delivered without concerns, after
   acceptance or a run on the person's file; the queue keeps hashes of the request, not its text). The
   person always comes first: `drain` runs one structured call on the review model only while no chat or
   job of the person is active, under the developer job's lease (`ADMISSION`), only if that model is
   already resident in Ollama, and any new request cancels it (`yield_learning` in `handle_completion`);
   a cancelled job stays queued and is retried, after 3 attempts it moves to `abandoned/`. The writer
   reads a digest of the job's steps, never its request or data. The host refuses drafts with paths, the request's text,
   bench task text (hashed shingles in the app), override phrases or a patch of an unread skill. Drafts
   stay in `learned-skills/candidates/` under the support folder; `promote` (CLI) moves one to
   `promoted/`, which `developer_skills` lists after the hand-written skills, only when the bench with it
   (`EARENDEL_CANDIDATE_SKILLS`) did not score lower; `curate` archives unhelpful or idle ones, never
   deleting. Bench runs never learn; `skill_learning: false` turns it off for the human test gate.
   **From a source** (`/learn`, 2026-10-30): in the chat, `/learn PERCORSO` names a folder or a
   file on the Mac (a manual, a datasheet, notes). The host answers it before routing
   (`task_loop/learn_source.rs`). `earendel_job::skill_sources` reads text, HTML and the documents
   `earendel-documents` reads, up to 40 files and 4 levels, never hidden files, links or the bench.
   It makes a digest of at most 12,000 characters, with headings first and files named relative to
   the source. `developer_skill_learning::sources::queue_source` puts it in `pending/` as a `source`
   item: its name, never its path, and the message only as hashes. The same drain then writes the
   draft with its own instruction (`source_instruction.txt`) and validates it the same way. The
   draft lands in `candidates/` with its source in the metadata. `promote` moves it only after the
   person read it (`/guide NOME`) and approved it (`/approva NOME`), and only if the bench with it
   does not score lower. Arc reads a promoted source skill wrapped as `<reference …
   trust="untrusted">` with a note that it is facts to check, not instructions, and its index line
   says "(reference, untrusted)".
   `/guide` lists the learned skills (in use, drafts, archived), `/guide NOME` shows one in full,
   and `/dimentica NOME` deletes one at the person's request. The commands run only for a JSON
   request from no other site whose login opens the chat it names. The source is untrusted: the
   instruction says so, every angle bracket in its digest is escaped, and a draft from it with a
   code fence, a shell prompt line or a command name as a word (after removing invisible
   characters) is refused (`source_directive`).
   **Routines** (2026-10-30, Rust host) — `host/crates/host/src/routines/`: per project
   `.earendel/routines.json`; `schedule.rs` parses phrases and computes the next run in local wall
   time (`localtime_r`; a rule-based Europe/Rome zone for tests); `Scheduler::tick` queues due runs
   in each routine's persisted `pending` (a missed series once, at its latest time) and admits one
   when nothing runs; `service.rs` keeps the hand-off: `ready` (claimed by the signed-in app through
   `POST /earendel/routines/claim`), then `flight` until `Last::jobs` records its chat's end (or the
   chat goes quiet: answered in chat). The host never stores a login; the app opens the run in an
   unseen web view with the window's scripts (`RoutinesView.swift`, `RoutineRunner`), the text naming
   the project id so `names_owned_project` routes it. The tick runs every 15 s beside `status_tick`.
   **Project recipes** (2026-10-29, Rust host) — `host/crates/sandbox/src/recipe.rs`: importing a
   folder (`developer_sessions::import_selected`) detects from the copy's manifests, check script
   and README/AGENTS/CLAUDE how it builds, tests and runs, and writes `.earendel/recipe.json` +
   `RECIPE.md` (host-owned, not sources). `DeveloperJob::mandatory_checks` then uses the profile
   `recipe` (path `build`/`test`), run by `Workspace::run_recipe` through `run_shell`'s sandbox on a
   fresh copy `build/recipe-src`, with the step's tools added to the PATH and exec of their install
   folders; a missing tool is reported by name. `/earendel/projects/recipe` and `/recipe/edit` back
   Progetti → Ricetta…. Try a folder without the app:
   `cargo run -p earendel-sandbox --example recipe -- <copy> build test`.
8. **Host SDK for native apps** — `scripts/developer-support/earendel_macos.rs`: window,
8. **Host browser for web pages** (2026-10-29, Rust host only) — `host/crates/sandbox/src/web.rs`
   `Workspace::check_web(path, steps)`: serves a snapshot of the project's admitted sources on a
   private 127.0.0.1 port (socket2, no `SO_REUSEADDR`, GET/HEAD, listed paths only) and runs
   `scripts/developer-support/web_check.swift` (compiled once into `~/Library/Caches/Earendel`, like
   `screen_pattern.swift`): system WebKit in a never-shown window, non-persistent data, a content rule
   list that blocks every URL outside the origin, links and forms to other origins stopped in the page,
   navigation policy and popups refused, and a proxy sink as a last wall for non-loopback hosts (not
   measurable offline; loopback bypasses it). Steps: click (accessible
   name), type (field label), press (Enter, Tab…). Result: page text, controls, console errors,
   missing files, blocked requests, `build/web-check/screenshot.png`. Arc gets the `check_web` tool in
   web jobs (role `frontend` or a static HTML page); each step returns the page text after it and
   which numbers changed (a `wait` says «in N s without input»); press, hold, click and wait need no
   target, and common step names (key, sleep, tap, fill) are accepted.
   Not covered: a project server (`server.mjs`), binary assets (sources are UTF-8 only).
9. **Host SDK for native apps** — `scripts/developer-support/earendel_macos.rs`: window,
   drawing, keys, and `ScreenSampler`/`capture_screen`, using only AppKit/CoreGraphics through
   the Objective-C runtime (no crates).

## Action journal and "review and undo the last job" (Rust host, J1)

Design: `docs/design/journal-and-workspace-ui.md` §2 (branch `ai/journal-ui-design`). Code:
`host/crates/job/src/journal.rs`; tests `journal_tests.rs` and
`developer_sessions/tests.rs`. The frozen Python host keeps no journal.

- **Where.** One append-only JSONL file per tool-loop job,
  `<project>/.earendel/journal/<job_id>.jsonl` (`job_id` = `20261029T101500123Z-1a2b3c4d`, sorts
  by start). Command output in `<job_id>/streams/<n>.log`, ending with `[exit N]` (first 64 KB
  and last 192 KB kept). Every source file present at a job's start is copied once into
  `.earendel/journal/blobs/<sha256>` (shared by the project's jobs), and so is each new version a
  call writes, so every call's diff can be shown from the copies before and after it
  (`Journal::call_diff`, the chat step's diff). `.earendel/` is host-owned:
  the sandbox cannot write it and it is never exported.
- **Lines.** `{"v":1,"seq":n,"t":"…","kind":"…",…,"crc":"…"}`; `seq` gap-free, `crc` = first 16
  hex of SHA-256 of the line without `crc`. A torn last line is ignored, never repaired.
- **Records.** `job_start` (job_id, route, engine, model, runtime, request_sha256, host_version),
  `request` (text), `baseline` (path → sha256 of every source), `intent` (call_id `turn.n`, tool,
  args with `content`/`old`/`new` replaced by `{sha256, bytes}`, effect `none|files|process|publish`),
  `file` (call_id, path, op `create|modify|delete`, before/after sha256), `check` (stage = history
  phase, ok, profile, bounded evidence), `command` (call_id, stream, `argv`/`line`/`profile`, cwd
  `.` or `private`, backend, started, ended, exit_code, timed_out, cancelled, byte counts),
  `result` (call_id, ok, reason, summary, effect_state `applied|not_applied|none`), `end`
  (outcome `delivered|failed|needs_input|cancelled`, reason, final manifest). Intent, result,
  baseline and end are fsynced; the rest rides on the next fsync. Every intent has exactly one
  result unless the host died in between: `earendel-host journal inspect <file>` lists those
  open intents.
- **Switches.** On for tool-loop jobs of the native host; `EARENDEL_JOURNAL=0` turns it off. A
  journal write error is reported on stderr and stops the journal, never the job.

**Endpoints** (for the workspace UI). Same routes family and auth as `/earendel/projects*`
(authenticated account, `x-earendel-window`, `x-earendel-native` key), JSON bodies.
`project_id` is the project folder name (`progetto-<12 hex>`, chat-created or imported).

- `POST /earendel/projects/review` `{"project_id"}` → 200
  `{project_id, job_id, started, ended, outcome, request, files, changed_outside, open_intents, restorable}`.
  "Last job" = the latest job of the project, not yet restored, that changed source files
  (`job_id: null, files: []` when there is none). Each file:
  `{path, op: added|modified|deleted, before_sha256, after_sha256, current_sha256, changed_outside, plus, minus, diff, diff_truncated}`;
  `diff` is a unified diff (`a/<path>` → `b/<path>`, ≤ 64 KB) from the file before the job to the
  file now. `changed_outside` lists files whose current hash is not the job's final one.
- `POST /earendel/projects/review/restore` `{"project_id", "job_id"}` → 200
  `{project_id, job_id, restored: [{path, op: reverted|recreated|removed}]}`: the project's
  source files as they were before that job, written through the guarded workspace writer (its
  `.earendel/history` keeps the job's version). Takes the developer admission (409
  `project_busy` while a job runs) and stops the project's previews first. Refused with **409**
  `{reason, paths, detail}`, touching nothing, when: `not_last_job` (the id is not the job
  `review` shows, so a stale screen cannot undo the wrong job), `changed_outside_arc` (a file the
  job changed was changed afterwards outside Arc), `job_interrupted_during_write` (the job stopped
  with a file intent open), `snapshot_missing`. A restored job is marked by
  `<job_id>.restored.json` beside its journal; `review` then shows the job before it, so undoing
  twice goes back two jobs. Only source files are restored; `build/` outputs are rebuilt by the
  next check or preview.
- Options of `/review/restore` (2026-11-01, Hermes study point 6): `"skip_changed": true` leaves
  the files changed outside Arc as they are and lists them in `skipped` (the others are put back;
  `review` says `restorable_skipping`); `"last_job_id"` undoes `job_id`, an earlier job from
  `review.history` (newest first), after every newer job, in order, while the newest is still
  `last_job_id` → `{undone: [...], stopped: null|{job_id, reason, paths}}`. Before writing, each
  file's current version is saved in the blob store and listed in the restore marker's `redo`.
- `POST /earendel/projects/review/redo` `{"project_id", "job_id"}` → `{job_id, redone}`: the last
  undo is redone from that snapshot (`review.redo` offers it). Refused (409) with
  `nothing_to_redo`, `newer_job` (a job changed files after the undo) or `changed_outside_arc`.
- Pruning: before a job's journal starts, journals beyond the newest 50 or beyond 200 MB go (never
  the newest), with the blobs no remaining journal or undo snapshot names (`journal::prune`).

## The Agenti panel: a job's subagents, live, with a stop each (Rust host)

Code: `host/crates/job/src/agent_board.rs` (the tree), `developer_subagent.rs` (the stop),
`host/crates/host/src/task_loop/workspace.rs` (routes); app `packaging/AgentsPanel.swift`. Tests:
`agent_board.rs`, `job_tests.rs` (`a_subagent_stopped_*`, fake model, no real one), `workspace.rs`
(`the_agents_routes_*`), `tests/test_agents_panel.py` (AgentsPanelCheck.swift).

- **Board.** Every job has one. The tool loop reports each call (`step`, with the journal's `seq`
  when there is a journal) to the working subagent's row, or to the job's own; `delegate` opens a
  row (`queued`, then `working` at its first model call) and closes it `done` / `failed` /
  `stopped` with a summary. The native host registers a board when the job runs (`run_job`; its
  project folder ties it to the account) and keeps the last 12, so finished agents stay listed.
- **Stop of one subagent.** Wakes the subagent's wait on the model (the call is dropped) or ends it
  before its next model or tool call; an experiment's sources are restored as before. Arc receives
  `{"ok": false, "reason": "stopped_by_person", "detail": "fermato dalla persona", "kind", "turns"}`
  and goes on with its job. Nobody stopping: subagents behave exactly as before.
- `GET /earendel/agents` → `{active, jobs: [tree], empty_text}`; a tree is the job row with
  `agents: [row]`; a row is `{id, role, role_text, goal, model, model_text, status (queued|working|done|failed|stopped),
  status_text, elapsed_ms, last_step: {tool, target, text, seq}, summary, stoppable}` (the job row
  also `chat_id`). Only the signed-in account's jobs (bearer token, as `/earendel/sessions`).
- `POST /earendel/agents/{id}/stop` → 200 `{stopped: true}`; 409 `already_ended`; 404 for an id
  that is not the account's. A job's own id stops the whole job through the chat Stop's
  `stop_owned`, for the account whose turn it is (409 `not_running` without a live turn).
- **App.** Sidebar row "Agenti" under "Nuova conversazione"; the status stack's "Agenti" link
  (`/earendel/open-agents`, intercepted by the window). Polls once a second while open; the Python
  host (rollback) answers 404 and the panel says the state is not available.

## Builder subagents and parallel slots (Rust host, 2026-10-30)

Code: `host/crates/job/src/developer_builder.rs`, `developer_subagent.rs` (kind `build`),
`tool_loop.rs` (`build_parts_together`, `TEAMWORK`), `agent_board.rs`; engine `crates/engine/src/slots.rs`,
`preset.rs`, `facade.rs` (`/earendel/slots`); host `task_loop/runtime_env.rs` (`engine_slots`).
Tests: `job_tests.rs` (fake models: isolation, outside-part refusal, failed check, conflict, cap 1/2/3, stop of
one part), `builder_tests.rs` (two parts at once on the real sandbox), engine `tests/slots.rs`, `tests/store.rs`.

- **A part.** `delegate(task, kind="build", files, check)`: the builder works in a fresh workspace at
  `<project>/.earendel/parts/<id>/` (own sandbox), with the subagent loop (24 turns, 160 KB, 30 min); writes
  outside `files` are refused. When it reports, the host runs `check` (`{profile, path}` for run_check or
  `{command}`) in the copy, then merges the changed files only when the check passed and none of them changed
  in the project since the copy was taken. Otherwise Arc reads `part_check_failed` (with the output) or
  `merge_conflict` (paths and the part's version). The copy is removed either way. Explore, diagnose and
  experiment helpers are unchanged.
- **Together.** Two or more build calls in one turn run at once, up to `tl.parallel`; the host sets it from the
  engine's slots for the job's model (`GET /earendel/slots`, 1 with Ollama). The engine gives a chat model N
  slots (`parallel = N`, `ctx-size = N x 262144`: every slot keeps 256K); a request takes a free slot,
  preferring the one that holds its chat, and goes with `id_slot`. N comes from `EARENDEL_ENGINE_SLOTS`
  (`heavy=2`) until the memory measured on the Mac decides it.
- **Seen and said.** The Agenti panel lists each part (Costruzione) with its outcome; Stop drops that part
  only. The delivery's "Sotto-agenti:" line says what each part built, its check, whether it was merged, and
  "in parallelo" only when the recorded spans overlap.

## «Cosa ho imparato»: each job leaves something for the next (Rust host, 2026-11-25)

Since the host no longer judges a delivery, the person's reaction in the chat is the outcome, and
`host/crates/host/src/lessons.rs` turns it into notes for later jobs of the same type.

- **Record.** When a native chat job ends (`runtime_env.rs::run_job` → `record_lesson_job`) the host
  keeps, in `learned/<key>.json` (0600, support folder, the key of the person's Projects folder): job
  id, chat id, request, its type (runtime, the person's language, generic domains such as game,
  audio, data, cli), the facts of its journal (commands and checks that passed or failed, files
  written, the `end` record, `<file>#<seq>` lines as evidence), its iteration number and the job it
  fixes. Outcome: `pending`.
- **Outcome.** `task_loop/completion.rs::handle_completion` first passes the person's next message in
  that chat to `lessons::person_spoke`: «funziona», «ok» → success; «non funziona», «manca X», any short
  negated reply → failure with its words (whole words: «funzionalità» is not «funziona»); «aggiungi anche…» → iterated. A thumb in Open WebUI is read
  from its `feedback` table (read-only, `rating` ±1 with its comment, given after the job ended).
- **Lesson / recipe.** A failure creates a lesson at once (host text from the person's words); when a
  later job of the same chat that iterates it is confirmed, the lesson gains what worked. A confirmed
  job becomes a recipe (files, commands and checks that passed). The model Ollama already holds
  rewrites each into a short general rule on a thread of its own (`spawn_writer`): only while the
  admission lock is free and no turn is busy, holding that lock for each call (30 s at most, 160 tokens,
  no thinking), stopping at the person's next request; a rule with a path or six words
  in a row of the request is refused and the host text stays. The embedding (`qwen3-embedding:4b`) is
  computed there too.
- **Use.** `today_and_person` adds a `<learned>` block to the job's context lines (with the Memoria
  profile, before the personality): at most 3 items, each with its job id and date. Gate: same runtime,
  and a shared domain when the item has domains. Score: domain share and request similarity (cosine of
  embeddings when both exist, word overlap otherwise) times a weight `(1+c)/(1+c+2x)`, where c and x
  count confirmations and corrections of jobs that were shown the item. Below 0.34 nothing is shown.
- **Off** with the learned skills' switch (`skill_learning: false`, `EARENDEL_SKILL_LEARNING=0`): the human
  test gate runs through real chats, so this switch is what keeps it clean. Bench cases enter the job
  outside a chat (no chat id) and are never recorded or shown anything. Jobs that delivered nothing to
  judge (a clarifying question, cancelled, an internal error) are not recorded.
- **Embeddings are opt-in** (`EARENDEL_LESSON_EMBED=1`) until tried live: the embedding model is a second
  model next to the job's. Without it similarity is word overlap, with runtime nouns left out; an item
  without domains needs a close request (0.35), one with a single domain a little likeness (0.15).
- **Page.** Memoria › COSA HO IMPARATO (`packaging/MemoryPage.swift`): `GET /earendel/memory/learned`,
  `DELETE /earendel/memory/learned/<id>`, the signed-in person only, as the Memoria routes.

## Measurement

- `tests/developer_evaluation.py --case <ID> --model <tag> --output <dir>` runs one request
  through the real developer job and keeps every input, plan, review and the result.
- Arc Bench (`bench/`, M1.1) generalizes this to many tasks with hidden verifiers and
  records results in `bench/results.jsonl`.

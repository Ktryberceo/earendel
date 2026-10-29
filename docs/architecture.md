# Architecture

A map for orientation. When this file and the code disagree, the code wins: fix this file.

## Runtime components

```
Earendel.app (Swift: packaging/EarendelWindow.swift, DeveloperWindow.swift, Setup*.swift)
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
   tool calls (list/read/write/edit files, `run_check`, `run_command`, `finish`); the host runs
   the mandatory checks and the review at `finish`. The previous engine, `developer_jobs.py`
   `DeveloperJob.run()` (one constrained JSON plan per round, review v1), stays behind the menu
   item "Usa il motore di sviluppo precedente" and always runs migrations and read-only
   verification (`developer_runtime.developer_job_class`).
5. **Workspace** — `developer_workspace.py`: per-project directory, sandboxed execution
   (`sandbox-exec` policies, no network, no paths outside the project), check profiles
   (`rust_build`, `rust_test`, `python_test`, `node_test`, …), `package_app` (ad-hoc signed
   `.app`), `export_zip`, `copy_app_to`.
   `run_command` runs one allowlisted program (python3, node, rustc, ffmpeg, ffprobe) writing only
   `build/`; in project jobs anything else goes to `run_shell`: zsh in sh emulation (`SHELL_COMMAND`;
   macOS `/bin/sh` writes here-documents to `/tmp`) in the same sandbox,
   with a private PATH of those programs plus `SHELL_TOOLS` (ls, cat, grep, sed, …; never pbcopy,
   osascript, open) and exec allowed only for them. Test profiles may start children, and
   sandboxed leftovers are swept after each run.
   **Docker backend** (2026-10-26, off by default) — `developer_docker.py`: when
   `developer-settings.json` has `"docker": {"enabled": true}` (or bench `--docker`) and the job's
   runtime is listed (default python, node) or the contract sets `needs_linux`, `run_command`/`run_shell`
   lines run in a fresh Linux container from the local `earendel-toolchain:1` image, pinned by image ID,
   `--pull never`, `--network none`, sources read-only at `/work`, only `build/` writable, no
   capabilities, CPU/memory/process limits; same result shape plus `backend: docker`. `build/app`
   (a macOS binary from the host's `rust_build`) and `run_check` stay in the sandbox. One-time setup:
   `scripts/setup-docker-toolchain.sh` (Debian 13: Python 3.13, Node 20, GCC 14, make, binutils).
   **Subagents** (2026-10-26, off by default) — `developer_subagent.py`: with `delegate` on (bench
   `--delegate`) Arc may call `delegate(task, kind)`; a subagent on the same model gets a fresh short
   context (its own instruction, the task, the file list), a restricted tool set (explore: read only;
   diagnose: plus checks and commands; experiment: plus writes, every changed source restored
   afterwards), at most 10 turns, a 64 KB context and 15 minutes, and returns at most 2000 characters.
   It cannot finish, ask or delegate; at most 6 delegations per job.
6. **Review** — `developer_review.py`: a separate model call reads the full source against the
   request; a missing explicit requirement is a defect. The host, not the model, decides PASS.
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
8. **Host SDK for native apps** — `scripts/developer-support/earendel_macos.rs`: window,
   drawing, keys, and `ScreenSampler`/`capture_screen`, using only AppKit/CoreGraphics through
   the Objective-C runtime (no crates).

## Measurement

- `tests/developer_evaluation.py --case <ID> --model <tag> --output <dir>` runs one request
  through the real developer job and keeps every input, plan, review and the result.
- Arc Bench (`bench/`, M1.1) generalizes this to many tasks with hidden verifiers and
  records results in `bench/results.jsonl`.

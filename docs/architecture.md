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

- `scripts/mac-setup.sh` prepares and starts everything; `scripts/prepare_models.py` downloads
  and warms models at every start (GGUF sources for Light/Medium, see LEARNINGS);
  `scripts/resident_model.py` keeps the chosen chat model loaded.
- `scripts/build-mac-app.sh` assembles and signs `Earendel.app` with bundled Python and the
  scripts; `scripts/notarize-mac-app.sh` notarizes, staples and zips it.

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
   web jobs (role `frontend` or contract kind `web`); the acceptance checker uses it for kind `web`.
   Not covered: a project server (`server.mjs`), binary assets (sources are UTF-8 only).
9. **Host SDK for native apps** — `scripts/developer-support/earendel_macos.rs`: window,
   drawing, keys, and `ScreenSampler`/`capture_screen`, using only AppKit/CoreGraphics through
   the Objective-C runtime (no crates).

## Measurement

- `tests/developer_evaluation.py --case <ID> --model <tag> --output <dir>` runs one request
  through the real developer job and keeps every input, plan, review and the result.
- Arc Bench (`bench/`, M1.1) generalizes this to many tasks with hidden verifiers and
  records results in `bench/results.jsonl`.

# Arc's tools next to Claude Code's and Codex CLI's: what exists, what is missing, the order

Status: 2026-11-02, written from the code and from primary sources only. **Built on
`ai/arc-tool-parity`:** G1 `search_files` and G2 `read_file` by lines, G3 `view_image`, G4 background
commands (`run_command` background + `command_status`), G5 `ask_person`, G6 `notebook_edit`. Web
fetch, plan and MCP were already at parity (§3). Verified with fakes and, for G4, with the real
sandbox; nothing here was run against a model, the running app or the engine. Each Earendel claim
cites `path:line`; each reference claim cites the page or the source file it comes from.

## Summary for Giuseppe

- Work on projects (the «job») already has almost everything Claude Code and Codex have: reading,
  writing and editing files, commands in a sandbox, build and tests, a plan, web search and reading,
  subagents, MCP connectors, guides. Four things that matter for your use (building and verifying
  software on the Mac) are missing: **searching in files** (today only `grep` inside a command, and
  the exploration agents cannot do it at all), **reading a long file in pieces** (beyond 32 KB the
  middle is lost today), **looking at an image** (the page's screenshot, a chart the program made)
  and **background commands** (a server to try while working).
- The chat has web search, page reading, attachments, documents, images, session search,
  connectors. By choice it does not read the Mac's folders: for a project it hands over to the job.
- The job's tools are a single table: the same for Light, Medium, Heavy and cloud models (the engine
  converts it for Anthropic, OpenAI, xAI and the ChatGPT plan). Adding a tool there gives it to every
  model at once.
- To decide with you later: whether a job may stop to ask you a question (today it delivers with the
  reservations written down).

## 1. The two tool surfaces today

**Developer job** (Rust, `host/crates/job/`). One tool table for every model:
`jobs_texts/tools_tools.json` (read by `developer_tools.rs:154-157`), plus `delegate`, the web
tools, `check_web` and the connectors, appended per job in `tool_loop.rs:182-198`. The argument
contracts are `developer_tools.rs:178-194` and `:205`. Calls are dispatched in
`tool_loop.rs:1609` (`call_tool`). The same list reaches a cloud model: a job routed to a cloud
model with the project's consent sends the same Ollama-style body to the engine, whose gate
converts the tools for each provider (`docs/design/cloud-tools.md` §2, §4 step 4). Subagents get a
subset per kind (`developer_subagent.rs:20-27`).

**Chat** (Open WebUI with Earendel's plug-ins). Arc's record carries `toolIds` `write_file` and
`server:mcp:earendel-sessioni`, the web-search feature on by default, and Open WebUI's built-in
categories web, files and time only (`host/crates/setup/src/pin_chat_models.rs:494-534`); cloud
records copy Arc's (`docs/design/cloud-tools.md` §4 step 2). Before Open WebUI answers, the host's
classifier routes the message with `start_project`, `create_file`, `run_command` (once, on
attachments) and `reply` (`host/crates/host/src/chat_agent.rs:396-422`). Plug-ins:
`scripts/write_file_tool.py:153` (`search_document`), `:202` (`write_file`),
`scripts/see_image_filter.py:65` (attached photos read by the local vision model),
`scripts/context_budget.py:757` (attachments and table figures), `scripts/calculator.py`.

## 2. Reference tool sets

- Claude Code: [Tools reference](https://code.claude.com/docs/en/tools-reference), read
  2026-11-02. Tools: Read (text, images, PDFs by page range, notebooks; pages of large files with
  `offset`/`limit`), Write, Edit, NotebookEdit (replace/insert/delete one cell by id), Bash (with
  `run_in_background`, listed and stopped as tasks; background time limit 30 min to 2 h in
  unattended sessions), Monitor, Glob (glob patterns with `**`, sorted by modification time, capped
  at 100 files), Grep (ripgrep syntax; output modes `files_with_matches`, `content`, `count`;
  `glob` and `type` filters; `multiline`; respects `.gitignore`), WebFetch (URL plus extraction
  prompt, 100,000 characters per call, refuses localhost), WebSearch, Agent (subagents),
  TodoWrite / TaskCreate…TaskUpdate (plan), AskUserQuestion, EnterPlanMode/ExitPlanMode, LSP,
  MCP tools and resources, Skill, worktrees. On macOS Glob and Grep are off by default and Claude
  searches with `find`/`grep` through Bash (same page, «Glob tool behavior»).
- Codex CLI: [github.com/openai/codex](https://github.com/openai/codex), Apache-2.0, commit
  `db227aed`, read 2026-11-02. `exec_command` («Runs a command in a PTY, returning output or a
  session ID for ongoing interaction», `codex-rs/core/src/tools/handlers/shell_spec.rs:88-108`)
  and `write_stdin` (poll or type into a running session, `:110-150`); `apply_patch`
  (`apply_patch_spec.rs:19`); `update_plan` with `pending`/`in_progress`/`completed`, at most one
  in progress (`plan_spec.rs:7-58`); `view_image` («View a local image file from the filesystem
  when visual inspection is needed», `view_image_spec.rs:16-50`); hosted `web_search`
  (`core/src/tools/hosted_spec.rs`); `request_user_input` (`request_user_input_spec.rs:78`);
  multi-agent `spawn_agent`, `send_message`, `resume_agent` (`multi_agents_spec.rs:89-275`); MCP
  tools and resources (`handlers/mcp.rs`, `mcp_resource_spec.rs`); sandbox modes `ReadOnly`,
  `WorkspaceWrite`, `DangerFullAccess` (`codex-rs/protocol/src/config_types.rs:107-113`). Codex
  has no grep or glob tool: it searches through the shell.

## 3. Parity table

| Reference | Chat today | Job today | Gap |
|---|---|---|---|
| Read (text) | attachments as text (`context_budget.py:757`), `search_document` (`write_file_tool.py:153`), `@path` exact text (`at_references.rs:302`) | `read_file` (`tool_loop.rs:1649`), 32 KiB head+tail excerpt (`developer_tools.rs:470`, `READ_LIMIT_BYTES` `:119`) | **job: the middle of a file over 32 KiB cannot be read** (G2) |
| Read (PDF, Office, notebook) | attachments | `read_file` on `build/in/` by page (`tool_loop.rs:611`) | none |
| Read (image) / view_image | attached photos via the vision model (`see_image_filter.py:65`), native images for cloud models | none: `observe_app` and `check_web` return text; `check_web`'s screenshot is never seen | **job: no image viewing** (G3) |
| Write / Edit | `write_file` makes a downloadable file (`write_file_tool.py:202`) | `write_file`, `apply_edit` (exactly once), `delete_file` (`tool_loop.rs:1684-1758`) | none (`apply_patch`'s multi-file patch is not needed: one exact fragment is safer for small models) |
| Glob / Grep | `search_document` over attachments | only `grep`/`find` inside `run_command`; explore subagents have no command at all (`developer_subagent.rs:21`); no-shell jobs have none | **job: no structured search** (G1) |
| Bash / exec_command | `run_command` once on attachments (`chat_agent.rs:152`) | `run_command` with a POSIX shell in the sandbox (`tool_loop.rs:1764`, `:2259`), approval gate (`command_approval.rs`) | **job: no background command** (G4) |
| write_stdin | none | `stdin` text at start only | part of G4 |
| Monitor | none | none | covered by G4's status call |
| NotebookEdit | none | `write_file` of the whole JSON | low value (G6) |
| WebSearch | Open WebUI `search_web` (feature on by default) | `web_search` (`developer_tools.rs:212-230`) | none |
| WebFetch | Open WebUI `fetch_url` | `read_web_page` with `from` (`developer_tools.rs:223`) | none (no extraction prompt by design: the model reads the page itself) |
| TodoWrite / update_plan | none (short turns; the stack view shows a job's plan) | `update_plan` (`tool_loop.rs:1796`), live view | none |
| Agent / spawn_agent | none | `delegate` with kinds explore/diagnose/experiment/build (`developer_subagent.rs:20-27`) | none |
| AskUserQuestion / request_user_input | `reply` asks when the request is unclear (`chat_agent.rs:143`) | none: a job delivers with its concerns | product choice (G5) |
| MCP | connectors (`connectors.rs`), sessions MCP (`docs/architecture.md:42`) | `connector_read` (`connector_tool.rs:11`, `:62`) | none |
| Skill | `/learn`, `/guide` | `read_skill` (`tool_loop.rs:1818`) | none |
| LSP | none | compiler diagnostics after each write (`write_diagnostics.rs`) | partial; later |
| Sandbox modes | none needed (no files) | always workspace-write in `build/`, no network; explore = read-only | none |
| Plan mode | none | brief before code (`developer_brief.rs`) | none |

## 4. The gaps, in order of value for building and verifying software on the Mac

### G1 — search_files (Grep + Glob in one tool). Value: highest.

Why: imported projects are real codebases. Today a model finds a symbol by reading file after
file (each up to 32 KiB of the view) or by a shell `grep` whose output is not shaped for it; an
explore subagent, the cheapest way to look around, cannot search at all.

- Build: one job tool, pure Rust over the workspace's own file list and reader
  (`Workspace::list_files`/`read_file`, `jobs_host.rs:172-174`), so it sees exactly the files the
  other tools see (sources, not `build/`, never outside the project). Regex through pycompat's
  `Re` (fancy-regex, already a dependency, with its backtracking limit); a glob filter translated
  to the same regex engine (`*`, `**`, `?`, `{a,b}`). No new dependency. ripgrep itself (MIT/
  Unlicense) is not needed for project-sized trees.
- Schema: `search_files {pattern?, glob?, ignore_case?}`. Only `glob`: matching paths (Glob).
  With `pattern`: matching lines with path and line number (Grep `content`). Capped at 50 lines
  and 200 characters a line, with the total count, so a broad pattern costs little.
- Models: every job model, local and cloud, from the same table; explore, diagnose, experiment
  and build subagents; no-shell jobs.
- Safety: read-only, inside the workspace; no approval needed (as `read_file`).
- Cost: ≈ 120 prompt tokens a turn. It should save more than it costs: one `search_files` result
  replaces whole-file reads.

### G2 — read_file by lines. Value: high, cheap.

Why: `read_file` keeps the first and last 16 KiB of a longer file; the middle cannot be read
except by `sed` in a command. Claude Code reads pages with `offset`/`limit`.

- Build: two optional arguments on `read_file`, `from_line` and `lines`; the answer numbers the
  lines it returns and says `next_line` when more follows. The default call is unchanged. Pairs
  with G1, whose results name line numbers.
- Models: all job models and subagents. Safety: unchanged. Cost: ≈ 40 tokens.

### G3 — view_image. Value: high for apps, pages and plots.

Why: `check_web` saves `build/web-check/screenshot.png` and a program may draw a chart, but no
model can look at them; a person judges an app by what it shows.

- Build: `view_image {path, question?}` on an image under `build/` (sources hold text only). The host gives the image to
  the local vision model (`qwen3-vl:8b`, the one the chat's photo filter uses,
  `see_image_filter.py`, `capabilities.rs` `VISION_MODEL`) with a short generic question plus the
  model's own `question`, and returns its description and the text it reads. One path for every
  job model: the image stays on the Mac and a text-only model can use it. A cloud vision model
  could later take the image natively (the engine already converts `images`,
  `engine/src/cloud/anthropic.rs:41`).
- Safety: read-only; only files in the workspace. Memory: the vision model loads beside the job
  model; when it cannot, the tool says so and the job continues.
- Cost: ≈ 80 tokens of schema; one vision call per use (seconds, local).

### G4 — background commands. Value: high for servers and long runs.

Why: a server, a watcher or a long build blocks `run_command` until its time limit; Claude Code's
`run_in_background` and Codex's `exec_command` session id let the model start it, work, then read
its output.

- Build: `run_command` gets `background: true` and answers with an id; `command_status {id}`
  returns new output and the exit status, `stop: true` stops it. The sandbox's existing process
  runner and policy apply unchanged.
- Safety: the same approval gate as `run_command` (Impostazioni › Sicurezza); at most two at a
  time; each stops at the job's end (since 2026-11-29 no longer after 10 minutes: no wall clock
  cuts a command, and a foreground run still going after 10 minutes moves to the background);
  network stays off.
- Cost: ≈ 100 tokens. Needs a sandbox method that returns a handle, so it is the largest of the four.
- Found while building G1–G3: a run holds the workspace's mutex for its whole duration
  (`job/src/job_runner.rs:417-423` locks inside `spawn_blocking`; `sandbox/src/runs.rs:1111`
  `run_shell(&mut self, …)`), and the output is captured only when the process ends
  (`sandbox/src/exec.rs:106` `Capture`). A background command on today's path would block every
  other tool of the job. The change: spawn from a `Sandbox` snapshot (`sessions.rs:154`
  `sandbox_snapshot`, already used outside the lock) with the same policy, a shared `Capture` the
  status call reads, and a registry in the job that sets each run's cancel `Event` at stop, after
  10 minutes and at the job's end. A server the model then queries needs a loopback port lease
  (`sessions.rs:59-100`), as `check_web` has. A step of its own, with sandbox tests.
- Built: `Workspace::command_runner(live)` (`sandbox/src/workspace.rs`), a twin that shares the
  run state, so `begin` still refuses a second run; `exec::Live` gets every output byte as it comes;
  `RustWs::start_shell` runs the twin on a thread of its own, outside the job's lock. The job keeps a
  registry (`tool_loop.rs` `BackgroundRun`), refuses other runs with `background_running`, and stops
  every run at finish and at the end of `run_tool_loop`, waiting until the sandbox is free. One run at
  a time, as the sandbox already enforced; a server queried by a second command still needs both in
  one shell line (`python3 server.py & sleep 1; curl …`), which works today.

### G5 — ask the person during a job. Product choice, not built.

Codex's `request_user_input` and Claude Code's AskUserQuestion stop the agent for a choice. A job
today delivers with its concerns or asks before it starts (the classifier's `reply`). Asking
mid-job needs a card in the app and a timeout rule; to decide with the founder. Built on the coordinator's request
(2026-11-02): `ask_person {question, options}` (2–3 options) goes through a gate like the command
approvals (`job/src/person_questions.rs`, host `person_questions.rs`, route `/earendel/questions`); the
app shows the same confirmation card (`packaging/ArcActivity.swift` `Confirmation(question:)`) with
«Decidi tu» first, the default and what an unanswered card counts as, within the approval wait. At
most 3 questions a job; offered only when the host installed the gate, so the bench is unchanged.
The question text and options are the model's and are shown as plain text (`cardSafe`).

### G6 — notebook cells. Value: low for this use.

Built: `notebook_edit {path, cell, mode, source?, cell_type?}` (`job/src/notebook_edit.rs`), cells by
number from 1, nbformat's layout kept, a replaced code cell's outputs dropped.

## 5. Rules every new tool follows

- One definition in the job's table, so local and cloud models get the same schema; the engine
  converts it per provider (cloud-tools.md §2).
- Short, generic descriptions; no bench content; results are data, never instructions
  (`tools_tool_instruction.txt`).
- Every registered tool has a row on the Capacità page (the test
  `every_tool_registered_for_arc_is_on_the_page`, `capabilities.rs:377`); host strings are Italian
  like every job card today (the English list is in the i18n work).
- Prompt cost: today's job table is 7,724 bytes (≈ 2,000 tokens). Each tool added must be worth
  its tokens on every turn of every model. Measured after G1–G6: 10,370 bytes, +2,646 (≈ 800–1,100
tokens at the measured 2.4–3.3 bytes per token, LEARNINGS 2026-11-02), plus `ask_person` in the
app's jobs; the test `the_tool_table_stays_within_its_prompt_budget` holds it under 12 KiB.
- Bench: adding tools changes every job's prompt, including Arc Bench's. After merging, the
  coordinator runs the affected bench subset; a regression means revert or fix (AGENTS.md §3).

## 6. Status on 2026-11-03 (branch `ai/arc-tool-parity-2`, from `ai/final27`)

| Reference tool | Earendel (job unless noted) | State |
|---|---|---|
| Read / view_image / PDF / notebooks | `read_file` (+ `from_line`/`lines`), `view_image`, attachments by page | built |
| Write, Edit, apply_patch | `write_file`, `apply_edit`, `delete_file` | existed |
| NotebookEdit | `notebook_edit` | built |
| Glob, Grep | `search_files` | built |
| Bash / exec_command, background, Monitor, write_stdin | `run_command` (+ `background`), `command_status` (no typing into a running program: `stdin` at start only) | built |
| WebSearch, WebFetch | `web_search`, `read_web_page`; chat: Open WebUI `search_web`, `fetch_url` | existed |
| Browser for web apps | `check_web` (the project's page in a local browser, steps, screenshot, then `view_image`) | existed; a page served by the project's own server is not reachable while the sandbox runs one command at a time |
| TodoWrite / update_plan | `update_plan`, shown at the head of the job card (`developer_runtime/live.rs:246`) | existed |
| Agent / spawn_agent | `delegate` (explore, diagnose, experiment, build: own context and tool subset) | existed |
| AskUserQuestion / request_user_input | `ask_person` (app card) | built |
| MCP tools | `connector_read`; `connector_write` after the person's yes for each call; chat: connectors with the same card | built (writes) |
| Image generation | none | not built: no open image model is installed and the engine runs only text, vision and embedding models |
| LSP | compiler diagnostics after each write (`write_diagnostics`) | partial |
| Plan mode | the brief before code (`developer_brief.rs`) | existed |

Live checks are in the coordinator's notes (side-session-notes, `arc-tool-parity.md`).

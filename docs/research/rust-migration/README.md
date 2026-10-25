# Rust migration of the Earendel host — analysis (2026-10-25)

## Sintesi per il founder (italiano)

_In compilazione: la sintesi viene scritta per ultima, quando tutte le sezioni e le misure sono
complete._

---

Status of this document: **work in progress** (progress notes at the end). Written by a Claude
session on branch `ai/rust-migration-analysis` from `main` `50c840d7`, without changing product
code and without running any model. Every claim about the code cites `file:line` at that commit;
every claim about a crate cites crates.io (queried 2026-10-25).

Decision this document serves (ROADMAP "Founder decisions", 2026-10-24): the whole host moves to
Rust once Earendel is completely stable; until then it stays in Python, because the host is 1–4 %
of a job's time (`docs/research/host-time-2026-10/`) and iteration speed on the loop matters more.
"Port the test suite first; it is the specification."

## 1. Inventory

### 1.1 What "the host" is

Counted with `git ls-files` at `50c840d7` (comments and blank lines included):

| Part | Files | Lines | Runs in |
|---|---:|---:|---|
| Python host, `scripts/*.py` (excluding `developer-support/`) | 55 | 24,287 | bundled CPython 3.12 (`Earendel.app/Contents/Resources/python`) and, for 9 of them, Open WebUI's own Python (§1.4) |
| Shell scripts, `scripts/*.sh` | 13 | 1,933 | `/bin/bash`, calling `python3` heredocs (e.g. `scripts/mac-setup.sh:131-139`) |
| Swift app, `packaging/*.swift` | 6 | 2,587 | `Earendel.app/Contents/MacOS/Earendel` |
| JavaScript injected into Open WebUI, `packaging/loader.js`, `heavy-discovery.js` | 2 | 566 | the chat page (WKWebView) |
| Helpers given to Arc's programs, `scripts/developer-support/` | 4 | 1,292 | Arc's programs (Rust SDK 615, `leggi_dati.py` 207, `leggi_dati.js` 412, `screen_pattern.swift` 58) |
| Skills given to Arc, `scripts/developer-skills/*.md` | 11 | 1,197 | the model's context |
| Python tests, `tests/*.py` | 74 | 27,085 | Homebrew Python ≥ 3.11 (`scripts/check.sh:8-18`) |
| Node tests `tests/*.cjs`, Rust SDK unit tests | 6 + 1 | — | Node ≥ 22, `rustc --test` (`scripts/check.sh:51-56`) |

The Python host uses **only the standard library**: an AST scan of every import
(`scratch inventory`, reproduced in Appendix A) finds no third-party module except
`open_webui` (imported by `scripts/write_file_tool.py`, which runs inside Open WebUI) and
`probe_live` (a test helper imported by `scripts/verify-delivery.py`). HTTP to Ollama and Open
WebUI is written by hand on `asyncio` streams (§2.2): there is no `aiohttp`, `httpx` or
`requests`.

### 1.2 Modules by layer

Lines are physical lines. "Ext." lists what the module touches outside its own process:
**O** Ollama HTTP (`127.0.0.1:11434`), **W** Open WebUI HTTP API (`127.0.0.1:47322`, `/api/v1/*`),
**S** `sandbox-exec` or a sandboxed child, **P** other subprocesses, **D** Docker, **F** files under
`~/Library/Application Support/Earendel` or a project folder, **C** `ctypes` into libSystem.
"Tests" names the main test files (definitions counted with `def test`).

**A. Edge: the HTTP front of the app (3,026 lines)**

| Module | Lines | Responsibility | Ext. | Main tests |
|---|---:|---|---|---|
| `task_loop.py` | 2,167 | The task module on `127.0.0.1:47321`: a hand-written HTTP/1.1 reverse proxy in front of Open WebUI (`read_head` `:311`, `read_chunked` `:402`, `forward_response` `:437`, WebSocket tunnel `:1749`), dispatch of `/earendel/*` routes (`handle` `:1774`), interception of `/api/chat/completions` into routing, file actions and developer jobs (`handle_completion` `:1366`, `complete_traced` `:1613`), turn state in process-global dicts (`ACTIVE`, `ROUTING` `:64-66`), polling of the saved chat for the end of a turn (`wait_message` `:646`) | W, O, F | `test_stability`, `test_first_launch`, `test_frontend_*`, `test_file_actions`, `test_developer_routing` |
| `literal_input.py` | 72 | Patches one minified Open WebUI 0.11.4 chunk, verified by SHA-256, so literal text input is lossless (`:9-10`, `patch_chunk` `:52`) | — | `test_literal_input`, `test_literal_input.cjs` |
| `runtime_diagnostics.py` | 347 | Bounded local event store, export ZIP for the native "export diagnostics" | F | `test_runtime_diagnostics` |
| `chat_context.py` | 107 | Context window and Docker/Ollama context settings | P, D | `test_first_launch` |
| `heavy_model.py` | 125 | Heavy availability, cross-process ownership of its pull | O, F | `test_heavy_discovery` |
| `resident_model.py` | 208 | Keeps the chosen chat model loaded; releases on quit | O, P, F | `test_model_preparation` |

**B. Chat routing and file actions (2,969 lines)**

| Module | Lines | Responsibility | Ext. | Main tests |
|---|---:|---|---|---|
| `chat_agent.py` | 348 | First action by Ollama tool calling (`start_project`, `create_file`, `run_command`, `reply`); route memo saved to `Projects/.earendel-routes.json` | O, F | `test_chat_agent` (23) |
| `chat_commands.py` | 426 | One allowlisted program on the chat's attachments in a per-chat Workspace; results uploaded as multipart (`:237-241`) | S, W, F | `test_chat_commands` |
| `developer_intent.py` | 468 | Pure intent and contract (runtime, graphical, Desktop): 59 regular expressions (`:19-61`) | — | `test_developer_intent` (31) |
| `reasoning.py` | 442 | Reasoning effort from the kind of request; progress lines | — | `test_reasoning` |
| `calculator.py` | 312 | Exact arithmetic: parses with Python's `ast`, evaluates with `Decimal` (`:9-130`) | — | `test_reasoning` |
| `file_contract.py` | 241 | File-action intent and verifiable receipts | — | `test_file_actions`, `test_text_export` |
| `frontend_prototype.py` | 275 | Bounded frontend prototypes (EAR-102) | — | `test_frontend_prototype` |
| `rea_intent.py` | 125 | Pure selection of the REA capability | — | `test_rea_intent` |
| `context_budget.py` | 332 | Request bounding; **an Open WebUI filter** (§1.4) | — | `test_reasoning`, `test_developer_large_context` |

**C. Project runtime (2,655 lines)**

| Module | Lines | Responsibility | Ext. | Main tests |
|---|---:|---|---|---|
| `developer_runtime.py` | 1,240 | Owns a developer turn: workspace, progress events, saved-branch context, result card, Desktop copy, receipts | W, F | `test_developer_runtime` (79, 27 `patch`) |
| `developer_sessions.py` | 379 | Native-authorized project copies, preview lifecycle, `/earendel/projects` controller | F | `test_developer_sessions`, `test_developer_data_sessions` |
| `developer_projects.py` | 338 | Bounded UTF-8 project snapshots, NFC/casefold collision checks | F, C | `test_developer_projects` |
| `developer_preview.py` | 362 | Host-only static preview server (threads) | S | `test_developer_preview` |
| `developer_api.py` | 308 | Bounded Node API execution over a retained listener | S | `test_developer_api` |
| `developer_settings.py` | 28 | Engine setting | F | `test_developer_engine_setting` |

**D. Developer job: loop, brief, acceptance, review (6,549 lines)**

| Module | Lines | Responsibility | Ext. | Main tests |
|---|---:|---|---|---|
| `developer_jobs.py` | 2,105 | `DeveloperJob` base (phases, progress, guarded writes, mandatory checks) **and** the previous single-JSON plan engine (`PLAN_SCHEMA` `:74`, `generate_plan` `:777`); strict streamed HTTP body reader `_read_http_body` `:612` | O | `test_developer_jobs` (79), `test_developer_transport` (20) |
| `developer_tools.py` | 1,815 | `ToolLoopJob`, the default engine: 80 turns of Ollama tool calls, streamed NDJSON (`chat_turn` `:416-545`), repeat breaker, real-input gate, finish/review | O, S | `test_developer_tools` (45), `test_developer_real_input` |
| `developer_review_v2.py` | 601 | Requirement-tracing reviewer: extract → trace → check → judge, each a schema-constrained call (`:142-170`), hand-written schema checker (`validator_for` `:198`) | O | `test_developer_review_v2`, `test_review_loop_breakers` |
| `developer_review.py` | 285 | Review v1 contract | — | `test_developer_review`, `test_developer_review_flow` |
| `developer_brief.py` | 196 | Spec-first brief (M1.8) | O | `test_developer_brief` |
| `developer_acceptance.py` | 224 | Runs the delivered program on the request's examples and an oracle | S | `test_acceptance_evidence` |
| `developer_variants.py` | 322 | Metamorphic input variants; uses `csv`, `difflib`, `unicodedata` | S | `test_developer_variants` |
| `developer_memory.py` | 186 | Project memory `.earendel/ARC.md`, preferences | F | `test_developer_memory` |
| `developer_context.py` | 185 | Pure context framing | — | `test_developer_context_codec`, `test_developer_context_feedback` |
| `developer_python_diagnostics.py` | 145 | Traceback projection | — | `test_developer_python_diagnostics` |
| `developer_skills.py` | 37 | Skill index and reader | F | `test_developer_skills` |
| `developer_agents.py` | 448 | Opt-in external agents (Codex, OpenCode, Goose) under an outer sandbox; prototype | O, S, P | `test_developer_agents` |

**E. Sandbox and copied data (2,648 lines)** — the security boundary

| Module | Lines | Responsibility | Ext. | Main tests |
|---|---:|---|---|---|
| `developer_workspace.py` | 1,907 | Per-project directory with no-follow, dir-fd file operations (`_parent` `:445`, `_bytes` `:489`, `_atomic` `:504`); SBPL policy generation (`_policy` `:733-791`); sandboxed execution with rlimits, new session, inherited fds, bounded output, cancellation (`_execute` `:973`); leftover sweep via `sandbox_check` and libproc through `ctypes` (`:61-100`, `_sweep` `:1652`); leased test ports with `getifaddrs` (`:159-283`); `.app` packaging and ad-hoc signing; deterministic ZIP export; tool discovery (`_tool` `:294`); **Arc's Python programs run on the host's own interpreter** (`'python': sys.executable`, `:353`) | S, P, C, F | `test_developer_workspace` (58, 111 private-attribute uses), `test_sandbox_test_ports`, `test_developer_check_identity`, `test_developer_admission` |
| `developer_data.py` | 741 | Host-owned copies of the person's SQLite databases, staged migrations (`sqlite3`) | F | `test_developer_data` (33), `test_developer_migration_*` |

**F. REA static-analysis lane (2,719 lines)** — experimental, scheduled "after M4" (ROADMAP
"Backlog mapping")

| Module | Lines | Responsibility | Ext. | Main tests |
|---|---:|---|---|---|
| `rea_job.py` | 1,073 | Bounded static REA jobs on the project lifecycle | O, W | `test_rea_job` (48, 32 `patch`), `test_rea_runtime` |
| `rea_contract.py` | 842 | Schemas, source references, inert report export | — | `test_rea_contract` (51) |
| `rea_adapter.py` | 630 | Pinned offline REA CLI (Node) under `sandbox-exec` | S, C | `test_rea_adapter` |
| `prepare-rea-tools.py` | 174 | Explicit, networked preparation of the REA tool (gpgv, npm) | P | — |

**G. Portable verification (841 lines)**

| Module | Lines | Responsibility | Ext. | Main tests |
|---|---:|---|---|---|
| `portable_verification.py` | 751 | EAR-003/004 synthetic acceptance runner; hand-written WebSocket + Socket.IO client (`LocalSocket` `:398-409`) | W, O | `test_portable_verification`, `test_extended_verification` |
| `verify-delivery.py` | 90 | Repeatable synthetic checks through the real chat service | W | — |

**H. Setup and operations (1,969 lines)**

| Module | Lines | Responsibility | Shipped in the app? |
|---|---:|---|---|
| `pin-chat-models.py` | 599 | Open WebUI admin configuration: model list, installs the filters and tools of §1.4 (`:196-305`) | yes |
| `prepare_models.py` | 187 | First-launch model pulls with machine-readable progress | yes |
| `setup-runner.py`, `setup_diagnostics.py`, `installer_io.py` | 336 | Setup orchestration, diagnostics, resumable downloads, DMG plists | yes |
| `backup-extract.py`, `backup-state.py`, `check-backup.py` | 404 | Backup and restore helpers | installed by `mac-setup.sh:587` |
| `check-model-library.py`, `measure-local.py`, `build-brand*.py` | 443 | Developer tools | no |

**I. Open WebUI plug-ins (911 lines)**: `write_file_tool.py` (532, an Open WebUI *Tool*,
imports `open_webui`), `see_image_filter.py` (379, an Open WebUI *Filter*).

### 1.3 Dependency graph

Edges are `import` statements between host modules (AST scan, Appendix A); numbers are module
pairs. Leaves used everywhere (`runtime_diagnostics`, `developer_workspace`, `developer_intent`)
make most layers depend on A, B and E.

```mermaid
flowchart LR
  A["A edge proxy<br/>3,026"] --> B["B chat routing<br/>2,969"]
  A --> C["C project runtime<br/>2,655"]
  A --> G["G verification<br/>841"]
  B -->|runtime_diagnostics| A
  B -->|chat_commands → Workspace| E["E sandbox + data<br/>2,648"]
  C --> A
  C --> B
  C --> D["D job loop + review<br/>6,549"]
  C --> E
  C <-->|rea_job ↔ developer_runtime| F["F REA lane<br/>2,719"]
  D --> A
  D --> B
  D --> E
  E -->|developer_memory| D
  F --> D
  G --> A
  G --> B
  H["H setup + ops<br/>1,969"] --> A
  I["I Open WebUI plug-ins<br/>911"] -.->|concatenated source| B
```

Two cycles matter for the order of a port: `developer_runtime` ↔ `rea_job` (F ↔ C), and
`developer_workspace` → `developer_memory` while the job layer imports the workspace (E ↔ D,
through one small leaf). Both are cut by moving the shared leaf down a layer.

### 1.4 Code that runs in two interpreters

`pin-chat-models.py` installs three Open WebUI plug-ins by concatenating host modules into one
source string (`file_tool_source` `:249-256`, `budget_source` `:259-276`):

- the **context budget filter** = `developer_intent` + `rea_intent` + `frontend_prototype` +
  `file_contract` + `calculator` + `reasoning` + `context_budget` (2,195 lines), with `import`
  lines stripped by string matching;
- the **file tool** = `developer_intent` + `frontend_prototype` + `file_contract` +
  `write_file_tool` (1,516 lines);
- the **see-image filter** = `see_image_filter` alone.

The same modules are also imported by the task module. So these 3,106 distinct lines
(B minus `chat_agent` and `chat_commands`, plus I) execute both in the bundled CPython **and** in
Open WebUI's Python inside Docker. As long as Open WebUI stays, they cannot simply move to Rust
(§3.2).

### 1.5 Runtime and process boundaries

```
Earendel.app (Swift)
  ├─ launches bundled python3 setup-runner.py mac-setup.sh   (EarendelWindow.swift:332-341)
  │     └─ mac-setup.sh starts python3 task_loop.py detached  (mac-setup.sh:131-139)
  │                    and python3 resident_model.py hold
  ├─ WKWebView ──HTTP──► task module 127.0.0.1:47321 ──HTTP/WS──► Open WebUI 47322 (Docker)
  ├─ URLRequest ─────► /earendel/projects, /earendel/models/heavy, /earendel/verification, /earendel/stop
  └─ launches python3 runtime_diagnostics.py export, portable_verification.py
task module ──HTTP NDJSON──► Ollama 11434 (native)
task module ──spawn──► /usr/bin/sandbox-exec -f policy … (python3 = the host's own interpreter, node, rustc, cargo, ffmpeg, clang)
```

Every boundary the Swift app and the chat page see is HTTP on `127.0.0.1:47321` or a process
launch with arguments. Nothing links Python into Swift. This is what makes a module-by-module
replacement possible (§4.3).

### 1.6 How it is tested today

`scripts/check.sh` runs all Python test modules in one `unittest` process from `tests/`, then
`tests.test_developer_data` from the root, six Node test files, and the Rust SDK's unit tests.
`EARENDEL_AGENT_OFF=1` keeps every test away from a live model (`scripts/check.sh:33`).

| Kind | How many | Examples |
|---|---|---|
| Pure tests: files with no mock, no private attribute, no real process or server | 212 of 1,238 test definitions (17 %) | `test_chat_agent` (23), `test_frontend_integration` (20), `test_file_actions`, `test_developer_context_codec`, `test_reasoning`; many more are pure except for a few private-attribute reads, e.g. `test_developer_intent` (2) |
| White-box tests with `unittest.mock.patch` | 150 `patch` calls in 23 files | `test_rea_job` (32), `test_developer_runtime` (27), `test_rea_runtime` (12) |
| Tests that read private attributes (`obj._name`) | 338 uses | `test_developer_workspace` (111), `test_developer_check_identity` (35), `test_developer_api` (30) |
| Real `sandbox-exec` and real processes | 25 files build a real `Workspace` | `test_sandbox_test_ports`, `test_developer_real_input` |
| Fake HTTP servers (Ollama, Open WebUI) | 11 files | `test_developer_transport`, `test_developer_tools` |
| Byte-exact pins | 112 SHA-256 literals in 8 files; byte budgets such as `CONTEXT_BYTES` | `test_developer_context_feedback.py:93,216` |

The last row is the hardest constraint on a port (§2.3).

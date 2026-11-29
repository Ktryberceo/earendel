# Rust migration of the Earendel host — analysis (2026-10-25)

## Summary for the founder

- **What migrates:** the host is 24,287 lines of Python in 55 modules, standard library only (HTTP,
  sandbox and Ollama streams written by hand). Swift stays; Open WebUI and its Python plug-ins stay.
- **Estimate:** 55–80 agent-days (medium-low confidence, ±35 %), plus 6–9 of preparation in Python
  that is useful anyway; ≈ 3–4 months with one agent at a time and 30–40 GPU hours for the bench
  comparisons.
- **Measured gains:** for a job < 0.1 % (the time is in the model). Startup costs 0.5 s of CPU because
  the app has no bytecode: one line in the build brings it to 0.07 s already in Python. Memory
  30–45 → 10–20 MiB.
- **Python does not disappear entirely:** Arc's Python programs, the checks and the migrations run on
  the host's interpreter; the app (69 MiB, 96 % Python) drops to ≈ 11–15 MiB only if that Python
  moves into M2's toolchain package.
- **Main risk:** behaviour drift (prompt and JSON bytes, regexes, characters against bytes, error
  codes) and the sandbox's boundaries. Measured example: a Rust socket has `SO_REUSEADDR` on, Python
  does not, and the test-port lease would open the port to the local network.
- **Order:** tests first (golden files, job replay), then strangler: pure core through PyO3, sandbox
  as a separate binary, job runner (where the bench compares like for like), finally the module on
  47321.
- **When:** not today (95 commits in a week on the scripts); the measurable criteria are in §6.2.

---

Status of this document: **complete** for the decision it serves (progress notes at the end). Written by a Claude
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
| Shell scripts, `scripts/*.sh` | 15 | 1,933 | `/bin/bash`, calling `python3` heredocs (e.g. `scripts/mac-setup.sh:131-139`) |
| Swift app, `packaging/*.swift` | 7 | 2,587 | `Earendel.app/Contents/MacOS/Earendel` |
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
| `developer_intent.py` | 468 | Pure intent and contract (runtime, graphical, Desktop): 54 literal regular expressions, the main ones at `:19-61` | — | `test_developer_intent` (31) |
| `reasoning.py` | 442 | Reasoning effort from the kind of request; progress lines | — | `test_reasoning` |
| `calculator.py` | 312 | Exact arithmetic: parses with Python's `ast`, evaluates with `Decimal` (`:9-130`) | — | `test_reasoning` |
| `file_contract.py` | 241 | File-action intent and verifiable receipts | — | `test_file_actions`, `test_text_export` |
| `frontend_prototype.py` | 275 | Bounded frontend prototypes (EAR-102) | — | `test_frontend_prototype` |
| `rea_intent.py` | 125 | Pure selection of the REA capability | — | `test_rea_intent` |
| `context_budget.py` | 332 | Request bounding; **an Open WebUI filter** (§1.4) | — | `test_reasoning`, `test_developer_large_context` |

**C. Project runtime (2,655 lines)**

| Module | Lines | Responsibility | Ext. | Main tests |
|---|---:|---|---|---|
| `developer_runtime.py` | 1,240 | Owns a developer turn: workspace, progress events, saved-branch context, result card, Desktop copy, receipts | W, F | `test_developer_runtime` (79, 129 `patch` calls) |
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
| `rea_job.py` | 1,073 | Bounded static REA jobs on the project lifecycle | O, W | `test_rea_job` (48, 50 `patch` calls), `test_rea_runtime` |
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
| `pin-chat-models.py` | 599 | Open WebUI admin configuration: model list, installs the filters and tools of §1.4 (`:181-306`) | yes |
| `prepare_models.py` | 187 | First-launch model pulls with machine-readable progress | yes |
| `setup-runner.py`, `setup_diagnostics.py`, `installer_io.py` | 336 | Setup orchestration, diagnostics, resumable downloads, DMG plists | yes |
| `backup-extract.py`, `backup-state.py`, `check-backup.py` | 404 | Backup and restore helpers | the first two installed by `mac-setup.sh:587`; `check-backup.py` run by `check-backup.sh:136` |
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
| Pure tests: files with no mock, no private attribute, no real process or server | 104 of 1,238 test definitions (8 %) in 12 files | `test_developer_context_codec` (14), `test_reasoning` (13), `test_developer_python_diagnostics` (13), `test_frontend_prototype` (11), `test_rea_intent` (10); many single tests elsewhere are pure too, but their files import mocks |
| White-box tests with `unittest.mock.patch` | 643 `patch` calls (513 `patch.object`, 102 `patch`, 28 `patch.dict`) in 41 files | `test_developer_runtime` (129), `test_text_export` (72), `test_rea_generation_options` (65), `test_rea_job` (50) |
| Tests that read private attributes (`obj._name`) | 338 uses | `test_developer_workspace` (111), `test_developer_check_identity` (35), `test_developer_api` (30) |
| Real `sandbox-exec` and real processes | 25 files build a real `Workspace` | `test_sandbox_test_ports`, `test_developer_real_input` |
| Fake HTTP servers (Ollama, Open WebUI) | 11 files | `test_developer_transport`, `test_developer_tools` |
| Byte-exact pins | 112 SHA-256 literals in 8 files; byte budgets such as `CONTEXT_BYTES` | `test_developer_context_feedback.py:93,216` |

The last row is the hardest constraint on a port (§2.3).

## 2. Rust equivalents, hard parts and effort per module

### 2.1 Crate stack

All crates below are compatible with AGPL-3.0: MIT, BSD, Unlicense, Zlib and Unicode-3.0 are
permissive; Apache-2.0-only crates (`similar`, `insta`, `command-fds`, `pyo3-async-runtimes`) are
compatible with GPLv3/AGPLv3 in that direction. Versions, licenses and dates are from the
crates.io API on 2026-10-25 ("released" is the date of the latest stable version).

| Need in the host | Crate | Version | License | Released | Maturity |
|---|---|---|---|---|---|
| async runtime, processes, timers | `tokio` (+ `tokio-util`) | 1.54.1 | MIT | 2026-10-21 | since 2016, 1.1 G downloads |
| HTTP/1.1 client and server, proxy | `hyper` 1.x + `hyper-util` + `http-body-util` | 1.12.0 / 0.1.21 / 0.1.5 | MIT | 2026-10-06 / 09-24 / 08-12 | since 2014 |
| HTTP routing for `/earendel/*` (optional) | `axum` | 0.8.9 | MIT | 2026-04-14 | since 2021 |
| HTTP client for setup and Open WebUI calls | `reqwest` | 0.13.5 | MIT OR Apache-2.0 | 2026-09-08 | since 2016 |
| WebSocket client (verification runner) | `tokio-tungstenite` | 0.30.0 | MIT | 2026-07-11 | since 2017 |
| JSON | `serde` + `serde_json` (`preserve_order`) | 1.0.229 / 1.0.154 | MIT OR Apache-2.0 | 2026-07-18 / 10-11 | since 2014 |
| JSON Schema checks (if typed structs are not enough) | `jsonschema` | 0.60.1 | MIT | 2026-10-23 | since 2020, pre-1.0 |
| regular expressions | `regex` | 1.13.1 | MIT OR Apache-2.0 | 2026-07-15 | since 2014 |
| lookaround and backreferences | `fancy-regex` | 0.20.0 | MIT | 2026-10-24 | since 2017, pre-1.0 |
| Unicode NFC/NFKD | `unicode-normalization` | 0.1.26 | (MIT OR Apache-2.0) AND Unicode-3.0 | 2026-10-16 | since 2015 |
| full case folding (`str.casefold`) | `caseless` | 0.2.2 | MIT | 2024-12-30 | small, slow-moving |
| Unicode categories | `unicode-properties` | 0.1.4 | MIT/Apache-2.0 | 2025-10-30 | since 2023 |
| POSIX: `openat`, no-follow, `fstat`, `renameat` | `rustix` | 1.1.5 | Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT | 2026-09-16 | since 2021, Bytecode Alliance |
| capability-style directories (alternative) | `cap-std` | 4.0.3 | same as rustix | 2026-08-20 | since 2020 |
| signals, `setsid`, `killpg`, rlimits | `nix` (+ `rlimit`) | 0.31.3 / 0.11.0 | MIT | 2026-05-11 / 02-01 | since 2014 |
| raw FFI (`sandbox_check`, `getifaddrs`) | `libc` | 0.2.191 | MIT OR Apache-2.0 | 2026-10-16 | since 2015 |
| per-process current directory | `libproc` | 0.14.11 | MIT | 2025-10-01 | since 2016, one maintainer |
| socket options (no `SO_REUSEADDR`) | `socket2` | 0.6.5 | MIT OR Apache-2.0 | 2026-07-13 | since 2017 |
| passing listener fds to a child | `command-fds` | 0.3.3 | Apache-2.0 | 2026-04-10 | Google, small |
| SQLite (person's data copies) | `rusqlite` (`bundled`) | 0.41.0 | MIT | 2026-10-24 | since 2014 |
| hashes, UUID, base64, HMAC | `sha2`, `uuid`, `base64`, `hmac` | 0.11.1, 1.29.0, 0.23.1, 0.13.0 | MIT OR Apache-2.0 | 2026 | RustCrypto et al. |
| ZIP, tar, gzip | `zip`, `tar`, `flate2` | 9.1.0, 0.4.46, 1.1.10 | MIT; MIT OR Apache-2.0 | 2026 | `zip` changes major versions often |
| plists (DMG, app bundle) | `plist` | 1.10.3 | MIT | 2026-10-21 | since 2015 |
| CSV | `csv` | 1.4.0 | Unlicense/MIT | 2025-10-17 | since 2014 (no `Sniffer`: §2.2) |
| diffs | `similar` | 3.2.1 | Apache-2.0 | 2026-10-24 | since 2021 (not `difflib`'s algorithm: §2.2) |
| Python's `difflib` port | `difflib` | 0.4.0 | MIT | **2018-07-22** | unmaintained |
| shell-word splitting and quoting | `shlex` | 2.0.1 | MIT OR Apache-2.0 | 2026-05-17 | since 2015 |
| decimals (calculator) | `rust_decimal` | 1.43.0 | MIT | 2026-09-02 | since 2016 (semantics differ from `decimal`: §2.2) |
| MIME types | `mime_guess` | 2.0.5 | MIT | 2024-06-29 | stable |
| errors, logging | `thiserror`, `anyhow`, `tracing` | 2.0.21, 1.0.104, 0.1.44 | MIT (OR Apache-2.0) | 2025–2026 | standard |
| test tooling | `insta`, `proptest`, `pretty_assertions`, `assert_cmd`, `wiremock`, `cargo-nextest` | 1.49.0, 1.12.0, 1.4.1, 2.2.2, 0.6.5, 0.9.149 | Apache-2.0; MIT OR Apache-2.0 | 2024–2026 | standard |
| Python bridge during the transition | `pyo3` + `maturin` (+ `pyo3-async-runtimes`) | 0.30.1, 1.15.0, 0.30.0 | MIT OR Apache-2.0 (async: Apache-2.0) | 2026-10 | since 2017 |

Deliberately **not** adopted: `ollama-rs` 0.3.6 (crates.io license field "non-standard", 0.56 M
downloads; the host needs ≈150 lines of streaming client whose error codes are specified by
tests, `scripts/developer_tools.py:416-545`), `rust_socketio` 0.6.0 (last release 2024-04-16; the
verification runner needs a few Engine.IO frames), and any crate wrapping SBPL (none is
maintained; the host keeps generating policy text and calling `/usr/bin/sandbox-exec`).

### 2.2 What is hard, with the code that makes it hard

**1. Hand-written HTTP with exact error semantics.** There is no HTTP library in the host. The
task module parses requests and responses itself (`scripts/task_loop.py:311-447`), always
answers `Connection: close`, rewrites HTML and one JavaScript chunk on the fly
(`:1880-1890`, `literal_input.py:52-61`), and tunnels WebSocket upgrades byte for byte
(`:1749-1771`). The developer jobs have a *second*, strict decoder for streamed bodies
(`scripts/developer_jobs.py:612-676`) whose outcomes are named error codes
(`local_model_truncated`, `invalid_upstream_response`, `model_output_too_large`) that
`tests/test_developer_transport.py` (20 tests) and the job receipts depend on. `hyper` gives a
correct HTTP/1.1 implementation, but its errors are not these codes: the port must map each
`hyper` failure class to the same code and prove it with the same fake-server cases. LEARNINGS
2026-10-24 ("A fake server must speak like the real one") shows why: the first raw reader did
not decode Ollama's chunked `/api/show` and every model looked like a reasoning model. The proxy
itself maps well: `hyper` server + `hyper-util` client, `tokio::io::copy_bidirectional` for the
upgrade tunnel.

**2. Streamed NDJSON from Ollama.** `chat_turn` (`scripts/developer_tools.py:416-545`) validates
every line (one JSON object, `done` must be a bool, the model name must match, an `error` frame
after HTTP 200 is a failure — LEARNINGS 2026-10-16), counts output and reasoning bytes against two
caps, aborts on a reasoning budget, feeds a live view through a `contextvars.ContextVar`
(`LIVE`, `:29`) and returns timing metrics. In Rust this is a `Stream` of body chunks split on
`\n` and `serde_json::from_slice` per line; the context variable becomes an explicit
`TurnContext` argument or `tokio::task_local!`. Straightforward, but every cap and error is
specified by tests and by job histories, so it is ported line by line, not rewritten.

**3. Processes and the sandbox.** `_execute` (`scripts/developer_workspace.py:973-1135`) spawns
`sandbox-exec -f <policy>` with `start_new_session=True`, a `preexec_fn` that sets four rlimits
(core, file size, open files, CPU), `pass_fds` for leased listener sockets, separate stdout and
stderr drains that keep head and tail within 32 KiB without splitting UTF-8, a poll of the direct
child instead of `Process.wait` (descendants can hold the pipes, `:1051-1055`), cancellation by
process group, and a sweep of sandboxed leftovers. Rust mapping: `tokio::process::Command` with
an `unsafe pre_exec` that calls `setsid` and `setrlimit` (only async-signal-safe calls),
`command-fds` (or clearing `FD_CLOEXEC` in `pre_exec`) for the inherited sockets,
`nix::sys::signal::killpg`, and `tokio`'s child reaping (no 20 ms polling). Three traps found
while writing this analysis:
- **`SO_REUSEADDR`.** Measured: a Rust `std::net::TcpListener` has `SO_REUSEADDR` set (value 4),
  a Python socket has it unset (0). The test-port lease (`_TestPorts`, `:204-283`) is safe
  *because* the host binds the wildcard addresses **without** `SO_REUSEADDR` (LEARNINGS
  2026-10-20). A port with `std` or `tokio` listeners would silently open the leased port to the
  LAN. The lease must use `socket2` and set options explicitly, and
  `tests/test_sandbox_test_ports.py` must be among the first tests ported.
- **`ctypes` calls.** `sandbox_check` (`:61-68`) and `proc_listpids`/`proc_pidinfo` with
  `PROC_PIDVNODEPATHINFO` (`:71-100`, struct offsets hard-coded) become `libc` FFI or the
  `libproc` crate; `getifaddrs` with hand-declared structures (`:159-202`) becomes `libc` or
  `nix::ifaddrs`. Safer in Rust (typed structures) but each needs a test on the real kernel.
- **The probe and migrations run Python.** The sandbox probe executes Python code
  (`:1164`), Python checks use the host interpreter (`'python': sys.executable`, `:353`,
  `:1237`, `:1246`), and SQLite migrations run `migration.argv(self._tools['python'])` (`:901`).
  A Rust host still needs a Python for Arc's programs (§3.3), and the probe and migration runner
  must be re-targeted (a tiny Rust helper binary, or the toolchain Python).

**4. No-follow filesystem operations.** Every file access walks from the workspace root with
`O_NOFOLLOW | O_DIRECTORY` directory descriptors (`_parent` `:445-462`), refuses non-regular
files and link counts ≠ 1 (`_bytes` `:489-502`), and writes atomically with
`O_EXCL | O_NOFOLLOW`, `fsync` and `os.replace` relative to the parent descriptor (`_atomic`
`:504-525`). `rustix::fs::{openat, mkdirat, renameat, unlinkat, fstat}` express exactly this;
`cap-std` would make it structural. This is a security boundary (LEARNINGS 2026-10-19 on links
in `out/`): port it with its tests first and have it security-reviewed on its own.

**5. Regular expressions.** 218 literal patterns in 28 modules (`re.compile`/`search`/`match`/
`sub`/…), 54 in `developer_intent.py` alone, plus 14 `bytes` patterns and 18 built at run time. 11 use lookaround and 2
use backreferences (`developer_intent.py` 6, `calculator.py` 2, `frontend_prototype.py`,
`rea_intent.py`, `setup_diagnostics.py`, `context_budget.py`), which the `regex` crate does not
support: they need `fancy-regex` or a rewrite. Python details that change meaning silently:
`\Z` (Rust `\z`), `re.I` on non-ASCII, `\w`/`\b` in `bytes` patterns (ASCII) versus `str`
patterns (Unicode; Rust's default). This code decides routing and intent, and LEARNINGS
2026-10-16 and 2026-10-18 record what a wrong match costs. Port with a differential test that
runs the Python and the Rust pattern on every request in `bench/routing/` and every test string.

**6. JSON that must be byte-identical.** 185 `json.dumps` calls; 32 with `sort_keys=True`, 51 with
`ensure_ascii=False`. Python's defaults differ from `serde_json`: separators `", "`/`": "`,
non-ASCII escaped as `\u00e8` and astral characters as surrogate pairs (`"\ud83d\ude00"`), floats
as `1e+16` and `1e-05` (measured; `serde_json`/Rust print `1e16`, `1e-5`), and insertion order
preserved. Where it matters: review fingerprints (`developer_review_v2.py:212-217` hashes
`json.dumps(..., sort_keys=True, separators=(',', ':'))`), byte budgets measured on
`json.dumps(messages, ensure_ascii=False)` (`CONTEXT_BYTES`, tests at
`tests/test_developer_context_feedback.py:93,216,238,304,307`), the 112 SHA-256 values pinned in
8 test files, and the schemas sent to Ollama as `format` (a different byte sequence is a
different prompt for the prompt cache). Needed: a small `pyjson` serializer (a custom
`serde_json::ser::Formatter` plus escaping) with golden tests, used wherever bytes are hashed,
counted or sent as a prompt.

**7. Unicode semantics.** Python `len(str)` counts code points; Rust `str::len` counts bytes.
Limits are written both ways in the host (`MAX_FILE_BYTES` in bytes, but `len(relative) > 240`
`developer_workspace.py:466`, `MAX_COMMAND_ARG_CHARS = 4096` `:58`, the 300-character memory note
of M1.16 in characters), and so are slices (`str(response['error'])[:300]`,
`developer_tools.py:451`). Each needs the right unit in Rust (`chars().count()`, `char_indices`).
`unicodedata.normalize('NFC', path).casefold()` decides path collisions in five modules
(`developer_context.py:65`, `developer_jobs.py:305`, `developer_projects.py:185`,
`developer_review.py:88`, `rea_adapter.py:252`); `casefold` is *full* case folding (`ß` → `ss`),
which `str::to_lowercase` is not: use `caseless` and check its Unicode version against
Python 3.12's. Measured: Python's `decode('utf-8', 'replace')` and Rust's `from_utf8_lossy`
produced the same output on 8 invalid sequences (truncated, surrogate, overlong, out of range),
so the output-excerpt code can keep its byte arithmetic.

**8. Python-library semantics without a Rust twin.**
- `calculator.py` parses expressions with Python's `ast` and evaluates in `Decimal`
  (`:9-130`). Rust needs its own parser for the accepted subset (precedence, unary signs, `//`,
  `%`, `**` if allowed) and `rust_decimal`, whose precision and rounding are not Python's default
  28-digit context: a property test against Python on random expressions is required.
- `csv.Sniffer` and `csv.reader` behaviour in `developer_variants.py` (and `leggi_dati.py`,
  which stays Python because it is given to Arc's programs). The `csv` crate has no sniffer. The
  JavaScript port of `leggi_dati` already reimplemented `Sniffer` and found a shared bug, held
  equal by a parity test and 16,300 fuzzed inputs per seed (LEARNINGS 2026-10-23): the same
  method applies.
- `difflib.SequenceMatcher.ratio()` decides whether an `apply_edit` failure shows the closest
  fragment (`developer_tools.py:379-383`, threshold 0.6) and `difflib.unified_diff` shapes the
  variant report the model reads (`developer_variants.py:320`). `similar` computes a different
  ratio (Myers, not Ratcliff/Obershelp with autojunk); the `difflib` crate is a port but was last
  released in 2018. Port `SequenceMatcher` itself (≈300 lines) with golden tests.
- `shlex.split` turns the model's command line into an argument vector, never a shell line
  (`chat_commands.py:183`, `developer_tools.py:1241`, `:1282`), and `shlex.join` shows it back
  (`:745`, `:819`). The `shlex` crate splits POSIX-style too, but quoting and escape edge cases must
  be compared on a table, because this is part of what keeps a model's text from becoming a
  command it was not allowed to run.
- `zipfile`, `tarfile`, `plistlib`, `mimetypes`, `sqlite3` map to `zip`, `tar`,
  `plist`, `mime_guess`, `rusqlite`. Watch `zip` timestamps and attributes where tests
  compare deterministic archives (`test_developer_workspace.py:97`), and that `rusqlite`
  `bundled` ships a different SQLite version than the bundled CPython does (migrations must
  produce the same database).

**9. Concurrency model.** One `asyncio` event loop owns everything; blocking work goes through 39
`asyncio.to_thread` calls; `developer_preview.py` and `developer_api.py` use threads; turn state
lives in module-level dicts mutated without locks (`task_loop.py:64-66`,
`developer_intent.py:239`, `developer_tools.py:392`), which is correct only because one thread
runs the loop. A first Rust version should keep that model — a `tokio` current-thread runtime
with `LocalSet` and `spawn_blocking` for file and process work — so the ordering assumptions stay
true; going multi-threaded is a later, separate change.

**10. Coupling to Open WebUI internals.** The task module patches the minified chunk
`/_app/immutable/chunks/BCYN5LlE.js` of Open WebUI 0.11.4 after checking its SHA-256
(`literal_input.py:9-61`), rewrites `<title>`, and installs plug-ins through the admin API
(`pin-chat-models.py:181-306`). About 30–40 distinct Open WebUI endpoints are called (the count depends on how templated paths are grouped) (`/api/v1/chats/*`,
`/api/v1/files/*`, `/api/tasks/*`, `/api/v1/auths/*`, …). None of this gets harder in Rust, but
none gets easier: the coupling is the same.

### 2.3 Per-module estimates

"Agent-day" = one focused session of a capable coding agent (≈ 6–8 hours of work), with the
Python implementation runnable as an oracle and the Python tests as the specification, including
porting those tests. Confidence: **H** ±20 %, **M** ±35 %, **L** ±50 % or more. Estimates assume
the prerequisites of §7 phase 0 (plan engine removed, REA decided, test suite classified).

| Group / module | Python lines | Rust shape | Maps directly | Hard | Agent-days | Conf. |
|---|---:|---|---|---|---:|---|
| **Test harness** (golden capture, differential runner, `cargo` workspace in `check.sh`, PyO3 build, signing of the extension) | — | `tools/`, `host/` workspace | `cargo test`, `insta` | capturing Python outputs for ≈ 1,000 cases without freezing bugs | 4–6 | M |
| **B** pure intent and routing: `developer_intent`, `reasoning`, `calculator`, `file_contract`, `frontend_prototype`, `rea_intent`, `context_budget` | 2,195 | `earendel-core` library | data tables, contracts | 54 + 11 non-`regex` patterns (lookaround, backreferences), Python `Decimal`, the Open WebUI copies (§3.2) | 5–8 | M |
| **D** pure parts: `developer_context`, `developer_python_diagnostics`, `developer_review` contract, `developer_variants`, `developer_skills`, `developer_memory` text | 1,160 | `earendel-core` | framing, validation | `csv.Sniffer`, `difflib`, byte budgets | 3–4 | M |
| **E** `developer_workspace` + `developer_data` | 2,648 | `earendel-sandbox` crate + helper binary | profiles, limits, ZIP export | no-follow I/O, SBPL text, rlimits/`setsid`/fds, sweep, port leases, SQLite migrations; security review | 8–11 | M |
| Ollama and Open WebUI transport; `chat_agent`, `chat_commands` | ≈ 1,100 | `earendel-ollama`, `earendel-webui` | request bodies | error-code mapping, NDJSON caps, multipart, route memo file | 3–4 | M |
| **D** job: `developer_tools` (1,815), `DeveloperJob` base after plan-engine removal (≈ 1,100 of 2,105), `developer_review_v2` (601), `developer_acceptance` (224), `developer_brief` (196), `developer_agents` (448, or drop) | ≈ 4,400 | `earendel-job` | the tool table, the loop | prompt bytes, repeat breaker, gates, review pipeline, byte-pinned compaction | 9–13 | L |
| **C** project runtime: `developer_runtime`, `developer_sessions`, `developer_projects`, `developer_preview`, `developer_api`, `developer_settings` | 2,655 | `earendel-host` modules | controllers | 129 `patch` calls in the runtime tests to rewrite; preview/API threads; Desktop copy | 5–7 | M |
| **A** edge: `task_loop`, `literal_input`, `runtime_diagnostics`, `chat_context`, `heavy_model`, `resident_model` | 3,026 | `earendel-host` binary | routes, health | turn lifecycle (`ACTIVE`, `ROUTING`, duplicate waits, cancellation), HTML/JS rewriting, chat polling | 6–8 | M |
| **G** verification runner | 841 | `earendel-verify` | case table | WebSocket + Engine.IO frames | 2–3 | M |
| **H** shipped setup code (`pin-chat-models`, `prepare_models`, `setup-runner`, `setup_diagnostics`, `installer_io`, backup helpers) + `python3` heredocs in `mac-setup.sh` | ≈ 1,530 + shell | `earendel-setup` binary | HTTP calls, progress lines | resumable downloads, DMG plists, the Open WebUI plug-in installation | 4–6 | M |
| Swift launch changes, build and notarization scripts, bundle tests | — | — | — | `tests/test_bundle_modules.py` equivalent for the binary | 1–2 | H |
| Integration: bench parity per phase, native-chat rounds, fixes they find | — | — | — | drift found only end to end | 5–8 | L |
| **Total without REA** | ≈ 19,600 shipped | | | | **55–80** | **M–L** |
| **F** REA lane, if kept | 2,719 | `earendel-rea` | contracts | 50 + 24 `patch` calls in its job and runtime tests, the Node tool adapter | 5–7 | M |
| Developer-only scripts (`measure-local`, `check-*`, `build-brand*`) | 443 | keep in Python (not shipped) | — | — | 0 | — |
| Open WebUI plug-ins (`write_file_tool`, `see_image_filter`) | 911 | stay Python while Open WebUI stays | — | — | 0 | — |

Scaling rule for re-estimating when the decision comes: ≈ 2.3–3.4 agent-days per 1,000 shipped
Python lines (the 46–66 days of the module rows over ≈ 19,600 lines), plus a fixed 10–14 days for
the harness and integration. The host grew by +4,517/−124 lines in the last week alone (`git diff --shortstat` on
`scripts/*.py`, last commit before 2026-10-18 → `50c840d7`), so the number at decision time will be higher than today's.

Calibration and why the range is wide: there is one in-repo data point of a parity port — the
JavaScript `leggi_dati` (207 Python lines, 412 JavaScript lines, parity test and fuzzing) was done
inside one session together with other work (LEARNINGS 2026-10-23). Pure modules port at
≈ 500–800 Python lines per agent-day with golden tests; I/O and protocol code at ≈ 300–500;
security-sensitive sandbox code at ≈ 250–300 plus review. The low end assumes the loop does not
change during the port; every behavioural change during the port is done twice.

## 3. The parts that are not Python

### 3.1 Swift app: keep it

`packaging/*.swift` (2,587 lines) is a thin native shell: the `WKWebView` window and its policy
(`ChatPolicy.swift`), the native file picker (LEARNINGS 2026-10-23), setup views, the developer
and verification windows, and process launches of the bundled Python (`EarendelWindow.swift:333`, `:1260`;
`VerificationWindow.swift:180`; `SetupPreview.swift:32`). It talks to the host only over HTTP
on `127.0.0.1:47321` and by launching processes, so a Rust host changes four launch sites (the
executable path and arguments) and nothing else.

Tauri 2 (`tauri` 2.12.5, `wry` 0.57.1, Apache-2.0 OR MIT, released 2026-10) would also render
the chat in `WKWebView` on macOS, but it would mean rewriting working native code (setup views,
the file-picker delegate, window identity, Screen Recording and Apple-Event-sensitive launches)
for no product gain, and re-learning the native traps that took several native rounds to find.
Recommendation: keep Swift. If one process is wanted later, the Rust host can be linked into the
app as a static library through a C ABI (`swift-bridge` 0.1.59, Apache-2.0/MIT, or `uniffi`
0.32.2, MPL-2.0 — MPL is file-level copyleft and compatible with AGPL), but the HTTP boundary is
also what the chat page uses, so keeping a separate host process is simpler.

### 3.2 Open WebUI and its Python plug-ins

Open WebUI 0.11.4 runs in Docker with Postgres, Qdrant and SearXNG (`docker-compose.yml`) and
holds the person's chats. It is a large Python and Svelte application of its own; replacing it is
a product decision (a chat UI, accounts, files, RAG, search) far larger than this migration, and
is not proposed here.

What the migration must handle is the code that runs **inside** it (§1.4): the context-budget
filter and the file tool are built from eight modules (2,727 distinct lines; with `see_image_filter`, 3,106). Three options:

1. **Keep a Python copy for the plug-ins, held equal by a parity test** (as `leggi_dati.py`/`.js`).
   Cost: every change to intent or file-contract code is made twice, for as long as Open WebUI
   runs it. Cheapest to start.
2. **Thin plug-ins that ask the host.** The filter and the tool call a small endpoint on the Rust
   host (`host.docker.internal:47321`, the same way Open WebUI already reaches Ollama on the host's
   loopback, `docker-compose.yml` `OLLAMA_BASE_URL`), and fail closed when the host is down. One
   implementation, one more runtime dependency.
3. **Find out whether the plug-ins still decide anything.** Since M1.0 the host's chat agent
   takes the first action before Open WebUI sees the request (`chat_agent.py`); the filter's
   routing branches may now be dead for app traffic and only guard direct use of the WebUI.
   Measuring this (diagnostic counters in the filter for one native round) is phase 0 work and may
   shrink the problem to the budget logic alone.

Recommendation: do 3 first; then 2 for whatever still decides, 1 only as a stopgap.
`see_image_filter.py` (379) and `write_file_tool.py` (532) stay Python in any case.

### 3.3 The bundled Python runtime: it cannot be removed entirely

Measured on the notarized 0.2.19 build (`output/dist-0.2.19/Earendel.app`): the app is
70,208 KiB on disk (`du -sk`), of which `Contents/Resources/python` is 67,328 KiB (96 %): CPython
3.12.14 from python-build-standalone 20260901 (`scripts/bundle-python.sh:6-8`), with
`libpython3.12.dylib` 17.1 MiB, `lib/python3.12` 21.7 MiB, Tcl/Tk 5.8 MiB, `bin` 17.2 MiB. The
Swift executable is 553 KiB. The distributed ZIP is 26,281,690 bytes.

The host is not its only user:
- **Arc's Python programs run on it.** The workspace uses `sys.executable` as the `python` tool
  (`developer_workspace.py:353`) for `python_check`, `python_test`, `run_command python3`, the
  sandbox probe and data migrations (§2.2 item 3). Removing it removes Python as a language Arc
  can deliver in, unless another Python is provided.
- `mac-setup.sh` and `setup-runner.py` drive setup with `python3` heredocs.

So the realistic end state is: **the host is a Rust binary; Python remains as a toolchain for the
programs Arc writes**, next to Node, rustc and ffmpeg. Where that Python lives is the M2 decision
("toolchains pack"): inside the app (no size gain, ≈ 66 MiB stays) or in the offline toolchain
pack under Application Support (app ≈ 2.8 MiB without Python + the Rust binary, estimated 8–12 MiB
from a measured 4.4 MiB probe with the main crates (§5), so ≈ 11–15 MiB in all; the 66 MiB move to
the pack). Tcl/Tk (5.8 MiB) could be dropped from the toolchain Python
in either case unless Arc's programs should be able to use `tkinter`.

### 3.4 Helpers and skills given to Arc's programs stay

`scripts/developer-support/leggi_dati.py` and `leggi_dati.js` (held identical by
`tests/test_leggi_dati_parity.py`), the Rust SDK `earendel_macos.rs` (615 lines, its own unit
tests in `check.sh`), `screen_pattern.swift`, and the skills in `scripts/developer-skills/` are
product features for the programs Arc writes, in those programs' languages. They are not part of
the host and do not move. The Rust host only copies them into projects
(`ToolLoopJob.seed_data_helper`, `developer_tools.py:1627`), so their paths and hashes become
inputs of the Rust build. Prompts and tool descriptions that the model reads
(`TOOL_INSTRUCTION`, `developer_tools.py:175`; the skills) move as text files embedded with
`include_str!`, byte-identical, with their hashes pinned as today.

## 4. The test suite: porting the specification first

Baseline on this branch (docs only, same code as `main` `50c840d7`): `scripts/check.sh` ran
1,199 suite tests + 33 root tests, 6 skipped, 6 Node files and the Rust SDK tests in 1,466 s
wall (488 s user CPU) at load average 300–500 from other work. One test failed:
`test_developer_api.APITests.test_startup_and_total_lifetime_are_bounded`, with
`api_startup_timeout` (`scripts/developer_api.py:194`); rerun alone it passed 12/12. It patches
the API lifetime to 0.5 s (`tests/test_developer_api.py:232-234`), which a sandboxed Node start
can exceed on a saturated Mac. Timing-bound tests like this one must become load-robust before
they can arbitrate a port (§6).

### 4.1 Three kinds of test, three treatments

Of 1,238 test definitions (`def test` in `tests/test_*.py`):

| Kind | Share (counted by file, `tests/test_*.py`) | Treatment |
|---|---|---|
| **Data in, data out**: pure functions, no process, no mock (intent, reasoning, file contract, calculator, context codec, Python diagnostics, variants, REA intent, frontend categories) | 138 tests (11 %) sit in files with no mock and ≤ 3 private reads | Turn into **golden tables**: one JSON file per module of `{input, expected}` cases, generated once by running the Python implementation and reviewed (a captured bug is still a bug). Both implementations read the same table: `unittest` for Python, a `cargo test` that iterates the table for Rust. The Python test files keep their names and docstrings as the index of behaviours. |
| **Behaviour at a real boundary**: fake Ollama / Open WebUI servers, real `sandbox-exec`, real processes and files | 83 tests (7 %) sit in files with real processes or servers and no mock | Keep as **black-box scenarios** that drive a process from outside: HTTP on the task-module port, or a JSON-in/JSON-out CLI of the sandbox helper. The driver stays Python `unittest` (test tooling may stay Python; only the shipped host changes language), and the same scenario runs against the Python and the Rust implementation until the Python one is removed. |
| **White-box orchestration**: `unittest.mock.patch` (643 calls), private attributes (338 uses), `ToolLoopJob` built on fakes | 1,017 tests (82 %) sit in files that use mocks or more than 3 private reads; many individual tests in them are pure, so this is an upper bound | **Rewrite** as Rust unit tests, one or more per Python test, with the same name. A traceability file (`tests/port-map.tsv`: Python test id → Rust test ids) is checked by a test: a module marked ported fails `check.sh` if any of its Python tests has no mapped Rust test. |

Counted by file the white-box share is large: most test files mix pure tests with a few patched
ones, so the real per-test split is known only after phase 0.5 classifies each test. If more than
half of the tests turn out to need rewriting, plan for the upper end of the §2.3 ranges: rewriting
tests, not porting code, then dominates the effort.

Pinned bytes (the 112 SHA-256 literals, prompt texts, `CONTEXT_BYTES` margins, schemas sent to
Ollama) become `insta` snapshots generated from the Python output, so a byte that changes is a
visible diff, never a silent drift.

### 4.2 Golden-file and property-test candidates

**Golden files** (exact expected bytes, captured from Python):
- system prompts and tool tables: `TOOL_INSTRUCTION` (`developer_tools.py:175`), `TOOLS`
  (`:70-138`), the brief, acceptance and reviewer v2 schemas (`developer_brief.py:23`,
  `developer_acceptance.py:40`, `developer_review_v2.py:142-170`);
- the SBPL policy text of every profile (`developer_workspace.py:733-791`), with the
  workspace path normalized: a security-relevant diff must be reviewed, never accepted silently;
- review fingerprints and source fingerprints (`developer_review_v2.py:212-217`);
- context compaction and elision results at the byte thresholds;
- the recorded review and acceptance fixtures that already exist (`tests/fixtures/review_loop/`,
  `tests/fixtures/false_accepts/`);
- **job replays**: a recorded job (every model request body and streamed response) replayed
  through a fake Ollama must produce the same sequence of host actions — tool results, gates,
  checks, review calls, final state. Today's `history.json` keeps tool names and metrics but not
  the full model messages (checked on `output/bench/2026-10-19/u05-python-mlp-circle-…/history.json`),
  so a recorder is needed first (phase 0). This is the strongest drift detector for the loop,
  because it tests the whole host against real model behaviour without a GPU.

**Property tests** (`proptest`, with the Python implementation as the oracle through a small
JSON-lines bridge process):
- workspace path validation `_parts` (`developer_workspace.py:464-478`): random relative paths
  with Unicode, `..`, NUL, backslashes, colons, secret names, hidden files;
- the calculator: random expressions inside and outside the accepted subset;
- `shlex.split` / `shlex.join` round trips on model-like command lines;
- chunked and NDJSON decoding with random chunk boundaries and injected malformed frames;
- head/tail output truncation with invalid UTF-8 at the cut points (`_execute`'s `drain`,
  `:1011-1047`);
- routing and intent regexes on the routing sets in `bench/routing/` plus random mutations
  (case, accents, punctuation, typos as in the founder's "permettoo");
- CSV sniffing and variants, reusing the 16,300-input fuzz generator of the `leggi_dati` parity
  work (LEARNINGS 2026-10-23).

### 4.3 Strangler or big bang

**Big bang** (a new Rust host written beside the Python one, switched over at the end) has the
smaller total: no bridges, no double maintenance of moved modules, no PyO3. I estimate it 10–15 %
cheaper in agent-days. But for its whole duration `scripts/check.sh` tests code that is about to
be deleted, the bench can measure the new host only at the end, and every drift — prompt bytes,
an error code, a regex, a sandbox rule — surfaces in the same few native rounds. It also needs a
long-lived branch while `main` changes weekly (§6), and AGENTS.md §3 lets a change reach `main`
only when `check.sh` is green and the bench does not regress: a big bang cannot satisfy that until
it is finished.

**Strangler** keeps the product shipping and measured at every step. The useful seams are not
HTTP routes — the one route that matters, `/api/chat/completions`, contains routing, jobs and
review — but four boundaries that already exist in the code:

| Seam | What moves to Rust | How Python uses it | What keeps `check.sh` green |
|---|---|---|---|
| S1 `earendel_core` (PyO3 extension, abi3 for 3.12+) | pure modules of B and D | the Python module becomes a re-export of the Rust functions with the same names | the unchanged Python tests now test the Rust code; golden tables added |
| S2 `earendel-sandbox` (helper binary) | path-safe file operations, SBPL generation, `_execute`, sweep, port leases, packaging, data migrations | `Workspace._execute` and the file methods call the helper with a JSON request | sandbox scenarios run against the helper; `test_developer_workspace` white-box parts rewritten in Rust |
| S3 `earendel-job` (job runner process) | `ToolLoopJob`, brief, acceptance, variants, memory, review v2, the Ollama client | `developer_runtime` starts the job with the contract and request and reads progress events as JSON lines | job replays; `bench/run.py` drives the same entry, so the bench measures the Rust job directly |
| S4 `earendel-host` (the task module) | edge proxy, routing, chat agent and commands, runtime, sessions, preview, API, verification, setup | Swift launches the Rust binary instead of `python3 task_loop.py` | HTTP scenarios against port 47321; native-chat rounds |

A route-level strangler fig (a Rust proxy on 47321 forwarding unported routes to Python on a
private port) would move only the edge (≈ 2 of 24 thousand lines) before hitting the same
completion route, so it is not recommended as the first step.

Recommendation: **strangler, in the order S1 → S2 → S3 → S4**. S1 is cheap and puts Rust code in
the real app early; S2 is the security boundary and benefits from being a small, separately
reviewed binary; S3 is where the bench can compare like with like; S4 removes the Python process.
The PyO3 bridge costs ≈ 2 agent-days (maturin build, signing the extension in the bundle,
`tests/test_bundle_modules.py` for it) and is deleted at S4.

## 5. Measured gains and costs

No model was run. Measured 2026-10-25 between 02:20 and 02:50 on the development Mac (M2 Max,
64 GB, macOS 27) while other projects saturated it: load average 270–500 (another project's iOS simulator,
`xcodebuild`, a geometry benchmark, a Heavy bench run in Ollama, three other `check.sh` runs) and
27 % free memory. Wall-clock times are therefore inflated and noisy; for each I report the minimum
and the median of repeated runs, and CPU time where it is load-independent. Scripts are in
[`tools/`](tools/); every Python measurement uses the interpreter of the notarized 0.2.19 build
(`output/dist-0.2.19/Earendel.app/Contents/Resources/python/bin/python3`, CPython 3.12.14) on this
branch's `scripts/`, with `HOME` pointed at a scratch folder so nothing of the founder's state was
read or written.

### 5.1 Numbers

| Metric | Python today (as shipped) | Python + bytecode cache | Rust | Source |
|---|---|---|---|---|
| Task module, process start → first `/earendel/task-loop` reply | 1,439 ms min, 1,776 ms median (n = 10) | 247 ms min, 393 ms median | std-only responder 8 ms min, 14 median; `sizeprobe` (tokio + hyper + crates below) 21 ms min, 30 median | `tools/inter.py`, interleaved runs under the same load |
| CPU time per task-module start (load-independent) | 0.47–0.56 s user | 0.06–0.07 s user | < 0.02 s (estimate from the probes) | `tools/phases.py` with `/usr/bin/time` |
| `import task_loop` alone | 0.33 s best (0.5–1.7 s under load) | 0.033–0.036 s | — | `tools/phases.py`, `-X importtime` |
| Resident memory of the task module | 43.9–45.1 MiB after start; the live 0.2.19 instance of another session: 31.6 MiB after 4 h 35 min (`ps`, read only); `resident_model.py hold`: 6.0 MiB | 34.5 MiB after start | std-only 1.8 MiB; `sizeprobe` 6.3 MiB; full host estimated 10–20 MiB | `ps -o rss` |
| Proxy overhead per request through the task module (fake upstream) | small JSON: +0.8 ms min (0.78 → 1.55 ms); 1 MiB body: +2.4 ms min (1.14 → 3.53 ms); medians under load +4 / +8 ms | same | estimated +0.1–0.3 ms; streaming instead of buffering (`exchange` reads whole responses, `task_loop.py:352-399`; only chunked bodies are capped, at 32 MiB, `:421`) | `tools/startup.py`, 100 requests each |
| One sandboxed command, `run_command(['python3', 'main.py'])` | 95 ms min, 124 ms median (n = 20) | same | estimated 65–75 ms: the sandboxed interpreter stays, host overhead drops | `tools/sandbox.py` |
| of which: sandboxed Python itself (`sandbox-exec -f policy python -I -c pass`) | 57 ms min, 77 median | | same (language-independent) | |
| of which: `sandbox-exec` alone (`(allow default)`, `/usr/bin/true`: 30.3 vs 6.4 ms) | +24 ms | | same | |
| of which: host overhead (sweep 9.1 ms min with a libproc scan of 1,436 processes, 20 ms exit-poll granularity `developer_workspace.py:1051-1055`, policy file with `fsync`, two source snapshots 0.2 ms each, port leases) | ≈ 38 ms | | estimated 10–15 ms | |
| `Workspace()` constructor (`xcrun` ×2, `node --help`, tool discovery) | 657 ms under load (0.09–0.17 s on a quiet Mac, `docs/research/host-time-2026-10/`) | same | same: these are subprocesses, not Python | |
| App bundle | 70,208 KiB; Python 67,328 KiB (96 %); ZIP 26,281,690 B | + ≈ 5 MiB of `.pyc` for the modules actually imported (the scratch cache was 4.9 MiB) | Rust binary measured 4.4 MiB for `sizeprobe`, estimated 8–12 MiB for the full host; app ≈ 11–15 MiB **if** the toolchain Python moves to the M2 pack, otherwise ≈ 77–81 MiB (Python stays as a toolchain and the binary is added) | `du -sk`, §3.3 |
| Build time | none (sources copied) | `compileall` ≈ seconds | `sizeprobe` clean release build 3 min 12 s (205 s CPU); after touching one file 39 s (thin LTO) | `cargo build --release` |
| Test suite | `check.sh` 1,466 s wall, 488 s user CPU, 1,232 tests | | not measurable yet | §4 |

### 5.2 What the numbers mean

- **Per job, the gain is a rounding error.** A developer job runs 8–19 sandboxed commands and
  checks and lasts 8–26 minutes, 95–99 % of it in the model (`docs/research/host-time-2026-10/`).
  Saving ≈ 25 ms of host overhead per command is 0.2–0.5 s per job, under 0.1 %. Rust does not
  make Arc faster in any way a person would notice.
- **Start-up is the visible gain, and most of it is available in Python today.** The shipped app
  has no bytecode at all (`python-build-standalone` "install_only_stripped" has no `__pycache__`,
  and every launch path sets `PYTHONDONTWRITEBYTECODE=1` or `-B`: `EarendelWindow.swift:334-340`,
  `mac-setup.sh:9`), so every start of the task module compiles the 25 host modules it imports at start (13,737 lines) plus the
  standard-library modules it imports: ≈ 0.5 s of CPU, 1.4–1.8 s of wall time on a loaded Mac.
  The same start with a bytecode cache costs 0.06–0.07 s of CPU. The same applies to the other
  Python processes of a launch (`setup-runner.py`, `prepare_models.py`, `pin-chat-models.py`,
  `resident_model.py`, the `python3` heredocs of `mac-setup.sh`). Shipping precompiled
  `unchecked-hash` bytecode is a one-line build change with a measurable effect (phase 0.1);
  Rust would then save a further ≈ 0.05 s per process.
- **Memory**: ≈ 30–45 MiB of Python against an estimated 10–20 MiB for Rust, next to a 15 GiB
  `llama-server` (`ps` during this measurement). Irrelevant for the product.
- **Bundle size** shrinks only if Python leaves the app entirely, which depends on M2 (§3.3).
- **Costs**: the build step (minutes clean, tens of seconds incremental with release settings)
  and a slower edit–try cycle for the experiments that drive the loop today; the effort of §2.3;
  the double maintenance of whatever stays in two languages (§3.2).

The real benefits are not in this table: types and a compiler checking a 24,000-line host edited
by one agent session after another, one static binary instead of an interpreter plus a file list
(LEARNINGS 2026-10-20, 2026-10-18), explicit concurrency, and a smaller security surface around
the sandbox.

## 6. Risks, and when Earendel is stable enough

### 6.1 Risks, most serious first

1. **Behaviour drift (main risk).** The host's value is thousands of small decisions tuned on real
   failures: which regex routes a request, which byte budget elides a message, which error code
   ends a turn, which gate refuses a finish. A port that is "equivalent" but not identical changes
   what the model sees and what the person gets, and most of it is invisible to unit tests. The
   concrete sources found here: JSON bytes (§2.2 item 6), regex dialect (item 5), code points
   versus bytes (item 7), error-code mapping (item 1), `difflib`, `Decimal` and `csv.Sniffer`
   semantics (item 8), and scheduling order under a different runtime (item 9). Mitigation: golden
   bytes and job replays before any module moves (§4.2), differential property tests while both
   implementations exist, bench parity at S3, native-chat rounds at S1, S3 and S4.
2. **Security boundaries.** The workspace is what stops model-written code from reading the
   person's files, opening the network or writing outside `build/`. Its guarantees live in details
   a rewrite can drop: no-follow directory descriptors and link-count checks (§2.2 item 4), the
   SBPL text, rlimits and new sessions applied before exec, inherited descriptors, the sweep's
   three-fact identification (LEARNINGS 2026-10-19), and the test-port lease, which a Rust
   listener would silently break because it sets `SO_REUSEADDR` (measured, §2.2 item 3). The chat
   sandbox's `out/` handling (`O_NOFOLLOW` through a directory handle, one link, `safe_name`
   before any multipart header; LEARNINGS 2026-10-19) is the same kind of code. Mitigation: S2 as
   its own small binary with `unsafe` confined to one module, SBPL goldens, the existing canary
   tests (`test_real_confinement_canaries_read_write_fork_network` and the port-lease tests) run
   against it, and an independent security review before S2 reaches `main`.
3. **Iteration speed while the loop still changes.** In the week 2026-10-18..25, 95 commits
   touched `scripts/*.py` (net +4,517/−124 lines; `git log`, merges included), 54 of them `developer_tools.py`. During a port every
   behavioural change is made twice (or queued), and Rust's edit-compile cycle and stricter types
   slow the kind of quick experiment that found most LEARNINGS entries. Starting early would tax
   exactly the work that improves the bench. Mitigation: the criteria of §6.2, and a "port window"
   per seam during which that seam's behaviour is frozen and changes are queued.
4. **Measured gains are small** (§5). The migration buys maintainability, compile-time checking of
   a codebase edited by one agent after another (the `ModuleNotFoundError` at finish of
   LEARNINGS 2026-10-20 and the wrong-Python failures of 2026-10-18 cannot happen in a single
   static binary), less memory, and a smaller app only if the toolchain Python moves out (§3.3) —
   not speed. If the decision is taken expecting faster jobs, it will disappoint: jobs are
   95–99 % model time.
5. **Two runtimes for the Open WebUI plug-ins** (§3.2) and the coupling to one minified Open WebUI
   build (`literal_input.py`) stay whatever the host's language.
6. **Platform.** `sandbox-exec` has been deprecated for years and is still the mechanism; this is
   the same risk for Python and Rust (Rust could call `sandbox_init` directly, but that is not a
   reason to change).
7. **Bridge complexity during the transition.** PyO3 and a second process add build steps,
   signing and failure modes (an extension that does not load inside the app is the
   2026-10-20 bundle lesson again). Mitigation: `tests/test_bundle_modules.py` extended to the
   extension and helper binaries from the first day.

### 6.2 "Stable enough to migrate": criteria

All of these, each with its measurement:

| # | Criterion | How it is measured | Today (2026-10-25) |
|---|---|---|---|
| C1 | The loop has stopped changing week to week: ≤ 3 behaviour-changing commits per week to `developer_tools.py`, `developer_review_v2.py`, `developer_runtime.py`, `developer_jobs.py`, `developer_workspace.py`, `chat_agent.py`, `task_loop.py` for 4 consecutive weeks, and no change to prompts or tool descriptions in the last 2 | `git log --since` on those files | 95 commits on `scripts/*.py` in the last week; 54 on `developer_tools.py` |
| C2 | The product works for the founder: the human test gate passed on a release; M1 exit criteria met | ROADMAP gate table, `bench/results.jsonl` | not yet: M1 active, gate not run |
| C3 | The bench can detect a regression: two consecutive quick-tier runs per model on the same code agree within ±1 task, 0 false PASS | `bench/results.jsonl` | quick-tier baseline still pending (M1.2) |
| C4 | Scope is fixed: plan engine removed, REA lane decided, Open WebUI plug-in usage measured (§3.2 option 3) | ROADMAP Now; code | plan engine still behind a menu item (M1.3 open) |
| C5 | The specification is reliable: `check.sh` green on `main` for 4 weeks with no flaky failure; timing-bound tests load-robust | `check.sh` logs | one load-related failure today (§4) |
| C6 | Phase 0 assets exist: test classification and `port-map.tsv`, golden capture, job recorder with ≥ 20 recorded jobs over Python, Node and Rust projects | files in `tests/`, `bench/` | none yet |
| C7 | The toolchain decision for Python is taken (inside the app or in the M2 pack) | ROADMAP M2 | open |

C1–C3 are the founder's "completely stable"; C4–C7 make the port measurable and bounded.

## 7. Phased plan

Each phase ends on `main` with `scripts/check.sh` green and, from phase 3 on, the bench not lower
than the last Python run for the same model (AGENTS.md §3). Estimates are the §2.3 numbers grouped
by phase.

| Phase | Content | Agent-days | Exit criterion (verifiable) |
|---|---|---:|---|
| **0 · Prepare** (in Python, during stabilization; useful even without a migration) | 0.1 ship a bytecode cache in the app (`compileall --invalidation-mode unchecked-hash` in `build-mac-app.sh`, keep `-B` so nothing is written at run time); 0.2 remove the plan engine after bench parity; 0.3 decide REA, measure the Open WebUI plug-ins; 0.4 job recorder and replay on the Python host; 0.5 classify the tests, `port-map.tsv`, golden capture tool, make timing tests load-robust | 6–9 (not in the migration total) | 0.1: task module start ≤ 0.1 s CPU measured on the built app; 0.4: 20 recorded jobs replay twice with identical host actions; 0.5: every test id classified, `check.sh` green 5 runs in a row on a loaded Mac; C1–C7 met |
| **1 · Core (S1)** | `host/` cargo workspace in `check.sh` (`cargo test`, `clippy -D warnings`); `earendel_core` PyO3 extension built, signed and bundled; port B pure and D pure modules; Python modules re-export them | 12–18 | all existing Python tests pass against the Rust core; golden tables equal for both implementations; `bench/routing/*` decisions identical (100 %) Python vs Rust; bundle test covers the extension; 5 unseen requests in the native chat take the right path |
| **2 · Sandbox (S2)** | `earendel-sandbox` helper: file operations, SBPL, `_execute`, sweep, port leases, packaging, export, data migrations | 9–12 | every workspace, sandbox, real-input, port-lease and data test green against the helper; SBPL goldens identical; confinement canaries pass; security review in `docs/research/` with no open high finding; per-command overhead measured ≤ Python's |
| **3 · Job (S3)** | `earendel-job`: Ollama client, tool loop, brief, acceptance, variants, memory, review v2 | 13–19 | 20 job replays give identical host actions; bench quick tier on Medium and Heavy not lower than the last Python run, 0 false PASS; review benchmark verdicts within the repeat variance of the Python reviewer; 5 native-chat project requests delivered and used by hand |
| **4 · Host (S4)** | `earendel-host` on 47321: edge proxy, routing, chat agent and commands, runtime, sessions, preview, API, verification runner, setup and `mac-setup.sh` heredocs; Swift launches the binary | 20–30 | HTTP scenarios green against the Rust host; no Python process started by the app except Arc's programs (checked with `ps`); fresh install on a clean account works offline after setup; human-test-gate checks re-run at their thresholds; notarized release |
| **5 · Remove** | delete the Python host modules and their Python-only tests once `port-map.tsv` maps every test; Python kept only as a toolchain (or moved per M2) | 1 | `check.sh` green; no `python3` in any launch path of the host; bundle size measured and recorded |
| **Total phases 1–5** | | **55–80** | |

**Phase 0.1 done 2026-10-25** (`scripts/bundle_bytecode.py`, `tests/test_bundle_bytecode.py`):
on a built and signed app a real launch of `task_loop.py` costs 0.068–0.100 s of user CPU and
86–94 ms to the first reply (`tools/launch.py`, n = 10, load 13–43), against 0.36–0.39 s and
389–402 ms on 0.2.19; app 70,208 → 83,228 KiB, ZIP 26.3 → 31.7 MB (pip's bytecode left out).

GPU time is the serial resource: phases 3 and 4 each need a quick-tier run per model (≈ 6 h per
model, ROADMAP M1.2) plus the review benchmark, about 30–40 GPU hours in all, and native-chat
rounds need the founder at the Mac for computer-use approval (ROADMAP "Human test gate"). With one
agent working ≈ one agent-day per calendar day the port takes ≈ 3–4 months; phases 1 and 2 can
run in parallel sessions (no shared files), shortening it by ≈ 2–3 weeks.

## Appendix A. How the numbers were produced

Everything in [`tools/`](tools/) runs without a model and without touching the founder's data
(`HOME` is a scratch folder in each measurement):

| Tool | What it produces | Used in |
|---|---|---|
| `inventory.py <repo> <out.json>` | per-module lines, internal/stdlib/third-party imports (AST), counts of regexes, subprocess calls, `sandbox-exec`, Docker, Ollama and Open WebUI endpoints, threads, `asyncio`, `ctypes` | §1.2, §1.3 |
| `groups.py` | lines per layer and the test files that import each module | §1.2, §2.3 |
| `regexscan.py <repo>` | literal patterns, lookaround, backreferences, flags | §2.2 item 5 |
| `crates.py <out.json> <crate>…` | latest stable version, license, release date, downloads from the crates.io API; results in `crates-2026-10-25.json` | §2.1 |
| `inter.py N <exe>…` | start-to-first-reply and RSS, interleaved so all variants share the same load | §5 |
| `phases.py <scripts>` | import, `serve()` and first-reply times inside one process | §5 |
| `launch.py <python> <resources> N` | user CPU and first-reply time of a real `python3 -B task_loop.py` launch of a built app, on a free port | §7 phase 0.1 |
| `startup.py <python> <scripts> <scratch> N` | start-up, RSS and proxy overhead against a fake upstream | §5 |
| `sandbox.py <scripts> <scratch> N` | `run_command`, sweep, libproc scan, raw `sandbox-exec` costs with a real `Workspace` | §5 |
| `floor.rs`, `sizeprobe-Cargo.toml` + `sizeprobe-main.rs` | std-only responder and a binary with the main crates of §2.1 | §5 |
| `reuse.rs`, `lossy.rs` | `SO_REUSEADDR` on a Rust listener; UTF-8 replacement and float formatting versus Python | §2.2 items 3, 6, 7 |

## Progress notes

- 2026-10-25 02:05 — start-of-session checks; a Heavy bench run (`sys-video-clips-python`) and
  three other `check.sh` runs active, so no inference and timing under load only.
- 02:20 — inventory, dependency graph, Open WebUI plug-in concatenation found (§1.4); committed.
- 02:35 — crates.io facts, measurements (start-up, RSS, proxy, sandbox); `SO_REUSEADDR` and
  bytecode findings.
- 02:45 — baseline `check.sh`: one load-related failure, passed on rerun (§4).
- 02:50 — `sizeprobe` built (4.4 MiB); sections 2–7, summary and appendix complete.
- 03:05 — an independent check of citations and counts found 18 problems; corrected: `patch` calls
  were undercounted (643 in 41 files, not 150), strictly pure tests are 8 % not 17 %, the start-up
  compiles 13,737 lines (25 modules) not ≈ 24,000, phase totals and the scaling rule made
  consistent, launch-site and line references fixed. Line references stay those of `50c840d7`.

# Rust migration — state (resume here)

Branch `rust/migration` only. Never merged into `main`; `main` is merged in at the start of every
working stretch. Plan and exit criteria: [docs/research/rust-migration/README.md](../research/rust-migration/README.md) §7.
The switch to the Rust host is the founder's decision.

## Current phase

Phases run in parallel (one agent per task):
- **Phase 1 · Core (S1)** — **exit criteria met** (merged `0001c9b8`, see `PHASE1.md`): one run of
  all 1,270 unchanged tests with every port active under 3.15.1 and 3.12.14; every test that passes
  on Python and not with the ports is a white-box test with a same-named Rust test (43) or the
  migration-runner location (19, 3.15 only, S4) or a named timing test; port map 990 shim /
  124 rust_test / 5 scenario / 24 plugin / 127 python_only, `port_map_check.py` OK; Rust step in
  `check.sh`; bench/routing decisions identical (283,690 cases); native-chat requests moved to S4.
- **Phase 2 · Sandbox (S2)** — exit criteria met: workspace/sandbox/real-input/port-lease/data tests
  green against Rust or ported by name (API/preview in-process); SBPL goldens identical to Python
  apart from the listed D10 lines; confinement canaries pass; security review: open high findings 0
  (`22c5f863`); per-command host overhead ≈4 ms vs 24 ms in Python.
- **Phase 3 · Job (S3)** — code complete and in sync with main 59f8271a, replay differential 0,
  native runner proven on 6 tasks against a fake Ollama (0 differences). GPU bench parity running
  in a clean scratch worktree at `93f345fa` (`tests/rust_port/bench/parity.sh`: per task, Python
  then Rust, only after 3 quiet minutes; log in `<worktree>/output/rust-migration/parity-*.log`):
  smoke task hw-cobs-rust first, then the other 14 on Heavy, then Medium. Results:
  `docs/rust-migration/bench/{python-baseline,rust-results}.jsonl` in that worktree (copy back).
- **Phase 4 · Host (S4)** — every module ported; `earendel-host` replaces `python3 task_loop.py`
  (`6a2d13dd`: 91 black-box scenarios 0 differences; start 28–107 ms vs 200–2,484 ms; RSS 9–11 vs
  44–46 MiB). Left: app integration (Swift launch sites, mac-setup heredocs, bundle build/sign,
  migrate exec in policy, probe retarget), native REA Env, 34 unproven task_loop tests (plug-in
  fixtures, verification backend) — proposed session `rust-app-integration` (card task_c27b928f) —
  then native-chat rounds and the human test gate with the founder.

## Layout

| Path | What |
|---|---|
| `host/` | cargo workspace (pinned versions in `Cargo.toml`, checksums in `Cargo.lock`) |
| `host/crates/pycompat` | Python semantics Rust lacks: `re` (translated patterns), later `json.dumps`, `str` helpers |
| `host/crates/core` | `earendel-core`: pure host logic; `bridge.rs` = JSON entry points for differential tests |
| `host/crates/bridge` | `earendel-core-bridge`: JSON lines on stdin/stdout, test tooling only |
| `tests/rust_port/` | Python tooling: bridge client, regex differential, shim that runs unchanged Python tests against Rust |
| `tests/port-map.tsv` | Python test id → Rust test / differential run (to come) |

## Team (founder request 2026-10-25: one agent per dedicated task)

The lead session integrates, reviews, commits and owns shared files (`bridge.rs`, `lib.rs`,
`modules.rs`, `shim.py`, `ported.py`, `check.sh`, STATE.md). Agents follow
[AGENT-BRIEF.md](AGENT-BRIEF.md): disjoint files, own cargo target dirs, no commits.

| Agent | Task | Files |
|---|---|---|
| calculator | `calculator` + Python `Decimal` parity (property test) | `core/calculator.rs`, `pycompat/decimal.rs` |
| pure-intent | `file_contract`, `frontend_prototype`, `rea_intent` | their `core/*.rs`, specs |
| job-core | `developer_context`, `developer_python_diagnostics`, `developer_review`, `developer_skills` | their `core/*.rs`, specs |
| variants | `pycompat` csv/difflib/shlex; `developer_variants`, `developer_memory` text | `pycompat/{csv,difflib,shlex}.rs`, their `core/*.rs` |
| test-map | phase 0.5: classify every test, `tests/port-map.tsv` + checker | `tests/rust_port/classify.py`, `port_map_check.py` |
| sandbox | S2 slice 1 done (`d2696006`); slice 2 running: `_execute`, sweep, probe | `host/crates/sandbox`, workspace `Cargo.toml` |
| unicode | done (`1a5eff2f`); follow-ups: `developer_variants::title`, `file_contract::repr_printable`, `developer_context` printable should use `text::*`; drop `caseless` | — |
| data | `developer_data` → crate `earendel-data`, migration runner binary | `host/crates/data` |
| workspace | S2 done (`8937315c`): whole `Workspace`, helper + `RustWorkspace`; 51 tests left (27 ported as Rust, 24 API/preview → preview agent) | — |
| secreview | done (`3979c232`): high 1, medium 2, low 5 → phase 2 not met until fixed | — |
| hardening | D10: fix H1, M1, M2, L2, L4, L5 with real-sandbox regression tests | sandbox, data staging, acceptance L4, chat L2 |
| preview | S4: developer_preview, developer_api on the in-process Rust Workspace | `host/src/developer_{preview,api}.rs` |
| rea | done (`31a3c29c`): 163 unchanged tests, differentials 0 | — |
| runtime | done (see log): 350/350 unchanged tests, differentials 0 | — |
| task-loop | S4: task_loop + `earendel-host` binary (drop-in for `python3 task_loop.py`) | `host/src/task_loop*`, `bin/earendel-host.rs` |
| main-sync | done for 59f8271a (`475d0248`); re-spawn after each merge with changes in ported modules | — |
| dataint | done (`see log`): Rust store behind the Workspace; e2e 99 cases 0 differences | — |
| transport | S3: `chat_turn`, `thinking_supported`, `_read_http_body`, plan-engine HTTP | `job/src/ollama.rs`, `core/src/ollama_stream.rs` |
| review | S3: review v2 functions, brief, acceptance | `job/src/developer_{review_v2,brief,acceptance}.rs` |
| tool-loop | done (`6235a87d`): 626/632 unchanged tests, 6 as Rust tests; replay 320 scripts 0 differences | — |
| bench-runner | S3 exit: `earendel-job-runner` + `tests/rust_port/bench/run_rust.py`, fake-Ollama parity on 5 tasks | `job/src/bin/`, `tests/rust_port/bench/` |
| host-leaves | S4 done (`9d0b1392`) | — |
| setup | S4: pin-chat-models, prepare_models, setup-runner/diagnostics/installer_io, backups, mac-setup heredocs → crate `earendel-setup` | `host/crates/setup` |
| verify | S4: portable_verification, verify-delivery → crate `earendel-verify` | `host/crates/verify` |
| sessions | S4/S3: developer_sessions (host), developer_agents (job) | `host/src/developer_sessions.rs`, `job/src/developer_agents.rs` |
| chat | S4 done (`f4d3f395`) | — |
| lead | integration; concurrent bridge + Rust objects (`core::objects`, `tests/rust_port/objects.py`); crates job, host; recorder; check.sh | shared files |

## Sessions (founder request 2026-10-25: start the sessions needed to continue)

Separate Claude sessions, each on its own branch cut from `rust/migration`; the lead reviews and
merges their branches (never into `main`).

| Session | Branch | Task | Merge when |
|---|---|---|---|
| rust-sync-brief (`local_edb411f4…`) | `rust-sync-brief` | done, merged `d3f36d08` | — |
| rust-phase1-closure (`local_52094ed8…`) | `rust-phase1-closure` | done, merged (fast-forward to `0001c9b8`) | — |
| rust-review-bench (`local_ca4b3b85…`) | `rust-review-bench` | done, merged (fast-forward to `4b4b2414`): harness `tests/rust_port/review_bench/`, fake-Ollama proof 0 differences, mid-stream callback regression 0 differences (15 chat_turn, 758 cancel-probe polls); GPU run still to schedule (`run.sh`) | — |
| rust-bugfixes (`local_664620d8…`) | `rust-bugfixes` | done: D13.1–D13.6 in 7 commits (`67181c8e`…`a41b214f`), tests green, differentials show only the listed D13 changes | **after** the GPU bench parity run |

Main session (2026-10-25 ~18:00): modules in flux on main are `developer_brief.py` (small),
then `developer_tools.py` and `developer_acceptance.py` after its current experiment — keep their
Rust syncs last. Its GPU job `bench/tools/earendel_bridge.py serve` (not bench/run.py) runs 3–6 h:
every wait pattern of ours includes it (`9913633e`). The hw-cobs-rust smoke (Python host) ran
18:17–19:18 (fail at the 60-min deadline; overlapped main's run 1 for 9 min, so timing invalid; the
recording and baseline path work). Its Rust half was stopped before starting; main runs run 1b and
run 2 from 19:18, done ≈ 20:xx. **Quick-tier parity on Heavy** at commit `66dbcf5e`, **paused 2026-10-25 23:07** at the request of
main's model-comparison session C (≈ 30 h queue on bench/run.py; it messages when done). Done so
far: hw-can-dbc-decode-node — Python `error` (local_model_failed, not comparable), Rust `fail`
(job finished, review accepted, hidden verifier FAIL); hw-cobs-rust — Python `fail` (turn_limit,
59.9 min), Rust run finishing after the pause. Resume with `parity.sh` on the remaining 13 tasks only after A (≈ 8 h, 8 runs), then B and C
(alternating one job at a time, ≈ 30 h+) have all messaged that their queues ended.
Started
(Python = main 93bab159) in the scratch worktree, 15 tasks × (Python, Rust), ≈ 16–24 h; main
informed and asked to message if it needs the GPU. The overlapped smoke result is kept apart as
`python-baseline-smoke-overlap-93f345fa.jsonl`. Main's b91da971 (review model breakdown → deliver
with a concern; 4 calls per turn) and its coming developer_acceptance.py fix are synced after
the parity run.

Founder decisions 2026-10-25 evening (via the main session): the Rust migration continues in
parallel; main starts three workstreams. A) environment fixes from the Claude-inside-Earendel
experiment in `developer_tools.py`, `developer_brief.py`, `developer_workspace.py`,
`developer_review_v2.py`, `developer_acceptance.py` — their Rust syncs come last, after they land
(one main-sync per merge, logged in SYNC.md). B) a permanent "Claude inside Earendel" bench runner
(`bench/tools/earendel_bridge.py`), measured next to Heavy and Medium. C) Medium tuned like Heavy;
stronger open-weight models evaluated; verified runs collected for a local fine-tune. GPU: B and C
need bursts; we yield between parity runs, and stop after the current run when one of main's
sessions asks. Main's sessions treat bench/run.py, record.py and earendel_bridge.py as inference.

In this session: the task-loop agent (task_loop + `earendel-host`), the GPU bench parity run
(scratch worktree at `93f345fa`), and integration. Main merged up to `93bab159` (`d2390a05`).

## Decisions (adaptations of the plan, with the reason)

- **D1 — no PyO3 in S1.** The analysis used PyO3 so Rust code would ship in the Python app early.
  This branch never reaches `main`, so the Python app is not ours to change; what S1 needs is only
  that the unchanged Python tests run against the Rust code. A JSON-lines bridge process does that
  with no extension build, signing or bundle test, and is deleted at S4 as PyO3 would have been.
- **D2 — product files on `main` stay untouched.** `scripts/*.py` change daily on `main`; editing
  them here would make every merge conflict. Differential runs inject Rust functions into the
  imported Python modules from outside (`tests/rust_port/`).
- **D3 — Python regex semantics by translation.** `pycompat::re` translates each Python pattern
  (`\w`/`\b` = Python's word set without combining marks, `\s` + U+001C–1F, `$` before a final
  newline, `\Z`, `\uXXXX`, `re.ASCII`) and runs it on `fancy-regex`; `finditer`/`sub`/`split`
  follow Python's empty-match rules. Verified: every literal pattern in `scripts/*.py` (189) on
  28,369 texts (all test literals, bench/routing, variants): 0 differences
  (`tests/rust_port/regex_diff.py`). 25 skipped: 18 built at run time, bytes patterns — covered
  by their modules' tests when ported.
- **D4 — lone surrogates.** Python strings can hold `\ud800`; Rust `&str` cannot, and
  `serde_json` refuses `"\ud800"`. Excluded from the regex corpus; the host's JSON input boundary
  must define the behaviour at S4 (record which tests send such input).
- **D5 — Open WebUI plug-ins stay Python** (analysis §3.2 option 1 as stopgap): their sources are
  the `scripts/` modules, kept as they are; parity between them and the Rust core is the
  differential run itself.

- **D6 — parity target is the interpreter the app ships, CPython 3.12.14**
  (`output/dist-<v>/Earendel.app/Contents/Resources/python/bin/python3`, run with `-B`), not the
  Homebrew 3.15 that `check.sh` uses. Measured: 3.12 and 3.15 differ in `csv` dialect validation
  and Sniffer, `json` error messages and recursion depth, and `pathlib` suffixes (`secrets.` is a
  restricted name on 3.15, allowed on 3.12). Every differential must give 0 differences under 3.12;
  the unchanged Python tests keep running under 3.15 too. Unicode tables: 3.12 is Unicode 15.0
  (unicode agent running).
- **D7 — `context_budget` stays Python.** It runs only inside Open WebUI as a filter (no host
  module imports it); D5 applies. Its tests are marked `plugin` in the port map.

- **D8 — the oracle's output is untrusted in Rust (stricter than Python).** A security review of
  the acceptance port flagged two Python behaviours: the host runs every case the oracle reports
  (the runner's 30-case cap and the spec's argument bounds hold only inside the oracle's sandbox,
  where model code can rewrite `build/oracle.json`), and it reads the report through a possibly
  symlinked `build/` or a hard link. Rust takes at most `MAX_CASES` cases within the spec's
  argument bounds and reads the report without following links (regular file, one link, 16 MiB).
  Same result on honest oracles; tests `d8_tests`. Reported to main in the shared notes.

- **D9 — host HTTP bodies are bounded while reading** (64 KiB steps; `read_limit` like
  `response.read(n)`, else 64 MiB, 1 MiB for error bodies). Python's `json.load(response)` reads
  without bound. Every host child spawns through `earendel_sandbox::ffi::spawn`, never
  `std::process::Command` (fd leaks, review L1).
- **D10 — security review fixes stricter than Python** (H1 stages readable after a rename, M1 sweep
  evasion, M2 preview/API leases unguarded on the LAN, L2, L4, L5): hardening agent running; each
  change listed in the review's "Fixes (D10)" section. The Python host on main has H1/M1/M2 too
  (shared notes).

- **D11 — external agents (opt-in prototype) hardened beyond Python**: the automated review of
  `331522a8` found symlink/TOCTOU reads and writes, an agent-writable SBPL profile, log re-reads by
  path and an ambiguous model pin in `developer_agents`; the sessions agent is fixing them with
  regression tests (section "Fixes (D11)" of the review).
- **D12 — JSON nesting near CPython's moving limit is not reproduced.** CPython 3.12's json
  scanner refuses deep nesting at a depth that depends on the call site (≈9,990–9,997); Rust
  refuses above a fixed 9,997. The `developer_context` differential's 9 cases at ~10,000 levels
  differ run to run in Python itself; no real context nests that deep.

- **D13 — attached documents are read in Rust only (2026-10-29, after the switch).** `read_file`
  gains an optional `page` and returns PDF/Office/notebook attachments as text
  (`host/crates/documents`); `tools_tools.json` and `tools_no_shell_tools.json` now differ from the
  frozen Python `TOOLS` in the read_file entry only, so `tests/rust_port/jobs/extract_texts.py --check`
  and `texts_diff.py` report that one difference, by design: the Python rollback cannot read
  documents and must not advertise it. Opening rows for documents, the reference-document exception
  to `real_input_required` and `max_document_bytes` are Rust-only too.

## Done

| Item | Commit |
|---|---|
| Workspace, `pycompat::re`, bridge, regex differential (0 differences) | `eb7e62d6` |
| `developer_intent` in Rust: 31/31 unchanged tests through the shim; `json`, `text`, `Decimal` in pycompat; modular bridge | `cd067dbf` |
| Port map (1,260 tests classified) | `96529004` |
| Sandbox slice 1 | `d2696006` |
| `calculator` | `3b957b0e` |
| developer_context, python_diagnostics, review v1, skills | `0fd91e26` |
| csv, difflib, shlex; developer_variants, developer_memory | `c60a805d` |
| file_contract, frontend_prototype, rea_intent | `f3291982` |
| 3.12 alignment: csv | `3f60be50` |
| 3.12 alignment: json.loads, pathlib | `daa6c9ff` |
| `reasoning` | `f3000cb0` |
| Sandbox slice 2 (execute, sweep, probe) | `16321153` |
| Callback bridge (Rust calls Python fakes) | `6abd1c40` |
| `earendel-job` crate | `36491623` |
| developer_data (earendel-data), SQLite 3.53.1 with the app's compile options | `a960f02c` |
| Job transport (chat_turn, generate_plan, thinking_supported); shim cancellation | `bab8d6d4` |
| Concurrent bridge, Rust objects with proxy classes | `908f92f9` |
| `earendel-host` crate | `8491ccfe` |
| Bridge reply race fixed; stress self-test | `2f747889` |
| review v2 functions, brief, acceptance | `acaf4753` |
| D8: oracle output untrusted (security review findings) | `5e70e9fb`, `8ccb4652` |
| Whole `Workspace` (S2 slice 3) | `8937315c` |
| chat_agent, chat_commands | `f4d3f395` |
| Host leaves (7 modules) | `9d0b1392` |
| D9: bounded HTTP bodies, fd-safe spawn in the host crate | `5c017bda` |
| Security review document | `3979c232` |
| Data store behind the Rust Workspace | `80ca95fa` |
| Unicode 15.0 tables | `1a5eff2f` |
| DeveloperJob, ToolLoopJob, plan engine | `6235a87d` |
| verify crate | `0cbbae61` |
| preview + API, LAN-guarded leases (M2) | `05353508` |
| setup crate (TLS: rustls) | `2857d880` |
| regex without backtracking limit | `eb52ca54` |
| developer_sessions, developer_agents | `331522a8` |
| D10 security fixes; review: open high findings 0 | `22c5f863` |
| Native job runner + bench wrapper | `62050cd6` |
| main merged (acceptance changes) | `59f8271a` |
| REA lane | `31a3c29c` |
| D11 external agents hardened (+ hard links) | `c73a5fda`, `c4a02dee` |
| developer_runtime | `7ffafe1f` |
| session key fails closed | `de9bb311` |
| Unicode follow-ups, caseless dropped | `a5eccb5d` |
| Sync with main 59f8271a | `475d0248` |
| Parity script, --marker | `93f345fa` |
| task_loop + earendel-host, test-isolation guards | `6a2d13dd` |
| Brief sync (main 93bab159) | `d3f36d08` |
| Phase 1 closure: run_all.py, port map statuses, check.sh Rust step, 3 bridge fixes | `0001c9b8` |

## Switch at 90 % (founder decision 2026-10-26, ROADMAP "Founder decisions" on main)

Founder decision 2026-10-26: Rust gets GPU priority; switch target about 2026-10-28 if S2, S3 and
S4 pass ("aspettiamo due giorni e acceleriamo verso la migrazione su Rust"). Order after E's last run:
S2 (15 Heavy pairs, about 30 h), then S3 (12.5–17 h), then the S4 founder flows. Main holds merges to
developer_tools, brief, acceptance, workspace and skill_learning for the whole of S2. No Python runs can
be reused (today's are at 43eb3289, before A's changes); the model stays resident within a pair, and
the quiet window drops to 1 minute (`PARITY_QUIET_MIN=1`, `ab945ce8`).

The switch happens when: S1 ≥ 90 %, S2 and S3 passed, S4 5/5, S5 100 %. The checklist was sent to
the main session, which tracks it in ROADMAP.

| Item | Measure | 2026-10-26 |
|---|---|---|
| S1 tests | Tests passing with Rust reached (`run_all.py`, 3.12.14), or rust_test/scenario rows whose named Rust proofs exist (`rust_proofs_check.py`) and pass (`cargo_tests.py`), out of main's suite minus the plug-in tests (D5); target 90 % | **Met, 2026-10-26 07:50 on `5f2d109b` (main 853d545d): 1,248 / 1,384 = 90.2 %** (target 1,246, margin 2). Python 1,401 pass; with all ports 1,356 pass. Strict count (green with Rust reached in this run only): 1,137 = 82.2 %; the gap is white-box and fault-injection tests proven natively. No `shim` row fails with ports. cargo_tests: 551 tests, 1 failing only because TMPDIR was 166 characters (gpg socket path limit; passes with the default TMPDIR). The real Application Support changed during the run: **corrected 2026-10-27**: not the installed app (its Python is 3.12.14). A process on Homebrew Python 3.15 with the real HOME recreated RuntimeDiagnostics/events.jsonl; see Open problems. Not this run either (3.12.14 with a scratch HOME) |
- Python passes 1,342; with all ports 1,098 pass and reach Rust.
- S1 rule (green with Rust reached, or a rust_test/scenario row not failing): **1,145 / 1,324 = 86.5 %**, 47 short of the target.
- Plus the 9 MCP tests proven by `mcp/run_tests.py`, which run_all does not route.
- 55 tests pass on Python and fail with ports:
  - about 15 patch private Workspace internals the Rust proxy lacks (`_policy`, `_probe`, `_sweep`);
  - about 20 inject faults through Python patches the native code never meets (ProjectSnapshots ×12, data, migration);
  - 2–3 are load timeouts (load ≈ 60);
  - a few may be real differences (`api_allocation_failed` vs `api_busy`, `KeyError 'tools'`, a stop in a migration returning ok);
  - 11 are subagent tests and 1 a docker test, not ported by design.
- Two agents (s1data, s1ws) are closing them.
- The real Application Support changed during the run: **corrected 2026-10-27**: not the installed app (its Python is 3.12.14). A process on Homebrew Python 3.15 with the real HOME recreated RuntimeDiagnostics/events.jsonl; see Open problems. Not this run either (3.12.14 with a scratch HOME). ≥ 1,075 proven green in one combined run (10-25); a new combined run is due after the current agents. Python-only: 170, of which docker 16 and subagent 11 are to port, and host_selection 4, supply_chain 3 and training_dataset 9 have no host to port |
| S2 Heavy bench | 15 developer tasks, Python then Rust on the same commit; Rust PASS count ≥ Python's; harness-error pairs re-run; replay differential 0 | **Passed, 2026-10-27 06:42**, on `ab945ce8` (`qwen3.6:35b-coding`, tool loop). First pass: Python 5, Rust 4; the 3 disputed pairs re-run twice each. Totals over 21 runs per host: Python 8, Rust 10; disputed 5/9 against 7/9 (details and the false-accept finding in docs/rust-migration/bench/README.md). CPU contention recorded per pair |
- R2's leak check, 08:55–10:15: its builds at nice 10 and 50+ fake-Ollama jobs at normal priority;
- the lead's own nice-19 cargo tests and http_diff after 10:30.

Pairs run before 10:15 are marked CPU-contended. The founder also shared the Mac with another project (iOS simulator and xcodebuild) from about 11:25 to 14:57 on 2026-10-26, per main: pairs 2–5 overlap it and are CPU-contended. Meanwhile the lead runs no cargo, no check.sh and no merges with builds. A pair whose timing-based outcome differs between the hosts (deadline stretch, timeout) is re-run. The fixes cherry-picked during S2 (R2's `82369d12` and b777f683, the /api/show cache `3ce4622b`) are on rust/migration only, not in parity-wt (`ab945ce8`). None changes the bench job path except `3ce4622b`, which is inert with one job per runner process |
| S3 review bench | 21 scored items; Rust agreement with the labels not lower than Python's, beyond Python's own repeat disagreement | **Passed, 2026-10-27 19:52.** D_rp 0.147 against D_pp 0.258; no consistent flip; score 31/42 on both hosts (repeats 1 + 2). Stage B was cut to u04-tools-medium by founder decision; 4 disputed items remain unresolved (docs/rust-migration/bench/review-plan.md) |
| S4 app flows | Signed build, earendel-host on 47321: chat, new project, attachment (file and image), correction, restart, each by 5 unseen chat requests | 0/5 model flows. Integration done (`35c47e0f`, see S4-integration.md): signed and notarized build in scratch `agents/appint/dist`, isolated non-model checks 10/10 (start 159–541 ms, ~10 MiB; health; restart keeps state; rollback and back). Fixed since: native verification backend (`24716120`, `3357dc42`; earendel-host is now a binary of earendel-verify: `-p earendel-verify --bin earendel-host`), exact exec of the bundled earendel-migrate (`4137dbca`), isolation guards in every crate (`fd87f0eb`, `2eb3d2af`, `75ab90be`). Also done:
- REA lane native (`d7a99832`): `rea/scenario_diff.py`, 12 scenarios × 3, 0 differences;
- the 502 on a failing stop (`de7d1068`);
- an end-to-end verification differential, `verify/e2e_diff.py`: 33 upstream requests, 0 differences (`a1246dcc`);
- the skill-turn `sample` identity race (`0a543658`);
- `http_diff` all same after F's `02e71d1e` and merge `0f09e3cb`.

What remains of S4 is the model flows in the app, which need a GPU block. The build for the S4 flows (script `S4-founder-flows.md`, `<app>`) is R1's rehearsal 0.3.0-rc1, notarized (id 396343a8), from merge 78385a4e (main e01cbad9 + rust/migration 0a8d196c):
`/Users/user/Repos/Formray/earendel/.claude/worktrees/agitated-germain-d061de/output/dist-0.3.0-rc1/Earendel.app`
(zip SHA-256 `6cac3670ab709071796f82d6222c3a3c5c3f82a8526cc30237f6af9a07c62628`). Its product code (scripts/, bench/, host) equals S2's `ab945ce8`. **This rc1 is not usable for S4**: R2 found that every verified developer job failed at delivery in earendel-host (the learned-skills hook converted the archive bytes; fix `82369d12`, cherry-picked from R2's 55da1e8d, with R2's harness `tests/rust_port/app/leak_check.py` in `6b840392`). Before the fix, Rust delivered 0/3 verified builds against Python's 3/3; after it, 3/3. **The S4 build is now 0.3.0-rc3** (R1):
`/Users/user/Repos/Formray/earendel/.claude/worktrees/agitated-germain-d061de/output/dist-0.3.0-rc3/Earendel.app`
- zip SHA-256 `307f9d197f71d1b77628ead0fb4c7a02e0ca1ef5013ff806d4695c896f703874`;
- merge `f96460b8` = main c3760dd7 + rust/migration 1967a261, which carries the b55c24ad port 03743a56 and the EPERM fix f76dbd58; rust-bugfixes excluded;
- notarized (f4e780b9).

Checks:
- isolated_check 10/10;
- leak_check 3/3 verified_build;
- example_value_check `--case regione` runs `build/app regione importo` once and verifies; rc2 doubled it;
- check.sh green on 3f0b7e69, with a scratch HOME and nice 19: rust-host 562/562 with 0 retried, rust-differentials PASS, Python 1,401 + 33, Node 6.

rc2 is superseded |
| S5 safety | Sandbox at least as strict, test isolation, rollback flag `EARENDEL_HOST=python` | review 100 %; rollback flag built and checked in isolation (`open --env EARENDEL_HOST=python`, tests/test_host_selection.py 4/4) |
| S6 Medium | 5 tasks, same rule as S2; after the switch | 0 % |

GPU plan from main: after A, then E's 4 h, then our Heavy pairs in blocks of 4 pairs (~8 h)
alternating with the others; then review, then Medium. Each block starts on main's "GPU yours".

## Next

S1 definition (main, 2026-10-27): for this switch S1 stays the whole suite minus the Open WebUI
plug-ins. The gap left after main's new tests (1,267 / 1,410, 2 short) is closed with native Rust
tests. **Correction 2026-10-29:** that 1,267 and the later 1,271 / 1,410 (702f4a12) counted port-map
statuses (shim + rust_test + scenario), not a run; at 27b0f200 the map gives 1,276 / 1,415 = 90.2 %.
R1's run on 27b0f200 under the rule above (run_all + native proofs) gives 1,261 / 1,415 = 89.1 %,
target 1,274: the 16 shim rows run_all does not route (test_earendel_mcp ×9, developer_tools ×2,
environment_gaps ×2, skill_learning ×3) need their own runners (mcp/, jobs/, runtime/run_tests.py)
with Rust reached before S1 counts as met. Closed the same day: the 9 MCP tests pass with
tests/rust_port/mcp/run_tests.py against `earendel-host mcp` (scenario rows); the other 7 check Python
source or constants, which no runner can route, so the same property is now proven in Rust by 6 native
tests (rust_test rows; NoLiveOllama stays shim). On R1's results.tsv with this map: **1,276 / 1,415 =
90.2 %** under the recorded rule (rust_test/scenario rows on their native proofs, as on 10-26, where the
gap to strict was the fault-injection tests proven natively); 1,244 = 87.9 % if rust_test rows that fail
with ports are excluded (the stricter snippet sent to R1); strict 1,150 = 81.3 %. Proposal recorded for the founder, from the next measurement on only: a host-only S1 that
excludes test modules importing no host module (measured: claude_actor, claude_matrix,
curriculum_tasks, leggi_dati, bundle_bytecode; to confirm: bench_runner, bench_tasks,
training_dataset, supply_chain). Both numbers are reported at the same commit.

After the switch (agreed with main and A, 2026-10-27): A's acceptance fixes F2–F6, written
Rust-first (plan: docs/research/false-accepts-s2/plan.md on main):
- F2: partial expectations in the spec;
- F3: no delivery past a stated-example failure;
- F4: hex stdin is also tried as bytes;
- F5: the entry point is run when there are no examples;
- F6: host-side oracle argument and placeholder errors.

Order: F2+F3, F4, F5, F6, each measured on the S2 task list on the Rust host. The Python host stays
frozen as the rollback, with today's acceptance.

Main-side work to mirror once it lands on `main` (main session, founder decisions 2026-10-26,
direction from docs/research/hermes-agent/README.md on main), one main-sync per merge in SYNC.md:
- session A: skills learned from host-verified jobs (new module + hook in `developer_tools.py`),
  usage tracking, archive instead of delete, `skill_learning` setting;
- session C: `prepare_models.py` readiness check (a short real answer, not only preload), model
  choice by machine memory (setup crate);
- session F: `delegate` tool (`scripts/developer_subagent.py` + hook in `developer_tools.py`) and an
  opt-in Docker execution backend (`scripts/developer_docker.py`); the Docker backend needs a
  sandbox review before porting (it must stay at least as strict as Python);
- session E: new files only (Hermes ecosystem prototypes); port only what the product imports.
- **session A, environment gaps** (branch `claude/nice-haibt-dd04b2`, about 1,200 lines, landing on
  main 2026-10-26). It changes all three frozen interfaces, announced by A:
  - tools the model sees: `delete_file`; `on: current|previous` on run_check and run_command; new
    descriptions; TOOL_INSTRUCTION and JUDGE_INSTRUCTION wording;
  - Ollama: a new `check_brief` call (format CHECK_SCHEMA, num_predict 1500, no think);
    `EARENDEL_ACTOR_NUM_CTX` sets num_ctx for every job call and scales TOOL_CONTEXT_BYTES;
  - result and history fields;
  - behaviour: SHELL_COMMAND zsh in sh mode without noglob; build/app rebuilt before use when the
    source changed; brief sanitize and check; program_argv keeps the fixed words (our report);
    Workspace delete_file, read_output, probe_lines; earendel_macos.rs capture probe lines.

  To be mirrored before any S2 GPU block, since both hosts must run the same commit.
- session F (on main in `0d15c29a`, before the freeze reached F; both features off by default):
  - `delegate`: `developer_subagent.py`, `fc150b21`; 5-line hook in developer_tools.py,
    `23329c4a`; bench `--delegate`, `fe74c692`;
  - Docker backend: `developer_docker.py`, `a5d0d972`; `run_argv` hook, `98f0bf98`; bundle,
    `d4a3c5be`, `be935e1d`, `95b72d96`.

  F's message of 2026-10-26 gives the exact tool schemas, results, history rows and subagent Ollama
  bodies. Default path: `backend_for` returns None unless docker.enabled, so default jobs are
  unchanged. The replay differential after the next sync must confirm it. Port order: delegate
  after S2 (bench-only today); Docker last, after a sandbox-strictness review. Neither is in the 90 %
  switch gate unless the product turns it on.
  **delegate ported 2026-10-29** (branch `rust/delegate-port` from `ai/031-merges` 3cfea6d9, main's
  go for Hermes feature parity): `host/crates/job/src/developer_subagent.rs`, still off by default
  (`ClassAttrs.delegate`, `bench/run.py --delegate` reaches the Rust runner as `spec.delegate`).
  Proof: the 12 DelegateTests pass through the Rust job (jobs/run_tests.py, and with Python's
  `developer_subagent.delegate` replaced by a raise, so the Python code never ran); two native tests
  on in-memory host objects without the bridge (experiment restores sources; off = unknown_tool);
  jobs/texts_diff.py now pins the subagent's instruction, tool, report, kinds and limits and runs in
  the fast differentials. The S2 replay differential needs no GPU (scripted model): on 88a9ed7e,
  jobs/replay_diff.py 0:300 gives 0 differences (300 jobs, 3,066 chat requests, Python 3.12.14);
  with its new delegate stream (own seed, 68 of 300 scripts offer delegate: 41 subagent runs, 23 ok,
  7 experiments restored, reasons empty_report/local_model_failed/timeout) still 0 differences
  over 3,531 chat requests and 37,044 workspace calls. Waits for the GPU: only `--delegate`
  measurements on either host.
GPU: A holds it ~5 h with quiet gaps; E and F wait for main's "GPU free". Our runs keep yielding
(parity.sh wait pattern) and start only after A, B and C report their queues ended.

2026-10-26 agreements with the main session:
- Our parity block goes right after A, before E. Estimate from the runs so far, about 2 h per task
  pair: Heavy 13 tasks plus the hw-cobs Rust half ≈ 27 h, review bench 12.5–17 h, Medium cut to 5 tasks
  ≈ 10 h. Total ≈ 50 h, interleavable task pair by task pair.
- Frozen until the switch (changed only with a message to us): the developer job's result dict and
  transcript shape, the tool names and schemas the model sees, and the Ollama request bodies.
- Every session merging into developer_tools/brief/workspace/review_v2/acceptance or chat_agent
  messages us the commits.
- Rust-ahead items wanted, reported to main: MCP inside the Rust binary, direct sysctl, and a
  footprint measurement.
- The skill_candidates bypass (shared notes item 9) is to be fixed in Python by session E; Rust
  switches the prepared fix on in the same sync.
- Disk: keep everything until all work is done; do not grow the scratchpad (one shared target dir).

Phase 1 remaining: Unicode 15 alignment; one combined shim run of every test module touching a
ported module, with all ports active; all differentials under 3.12; port-map statuses; check.sh
step for cargo test + differentials. Phase 2 continues in parallel (exec/sweep running, data running;
then Workspace skeleton → sources, artifacts/packaging, commands agents).

Older plan (kept for reference):

1. `pycompat`: `json.dumps` formatter (Python separators, `ensure_ascii`, float repr), `str` helpers
   (`split()`, `strip`, `casefold`, `isspace`).
2. Shim: run an unchanged Python test module with named functions replaced by bridge proxies.
3. Port `developer_intent` (31 tests) → differential green → `bench/routing` decisions identical.
4. Then `reasoning`, `calculator`, `file_contract`, `frontend_prototype`, `rea_intent`,
   `context_budget`; D pure: `developer_context`, `developer_python_diagnostics`,
   `developer_review`, `developer_variants`, `developer_skills`, `developer_memory`.

## Open problems

- **GPU overlap 2026-10-25 18:17–18:27:** the hw-cobs-rust smoke (Python host, Heavy) started
  while main's `earendel_bridge.py` run 1 (17:48–18:27) was still running; the wait pattern did not
  know that process yet (fixed `9913633e`). Both runs' timings in that window are invalid; the
  smoke is a path check only and is rerun in a quiet window before it counts. Main informed.
- **Incident 2026-10-25 (task-loop agent):** one harness run of scenario `developer-job-model-fails`
  let the *Python* developer job reach the live Ollama: `developer_tools.chat_turn` and
  `thinking_supported` hard-code 127.0.0.1:11434 and the launcher redirected only urllib. One
  qwen3.5:9b brief request stayed open ≤ 40 s until the harness killed the process; nothing else
  touched. Now blocked three ways: `tests/rust_port/task_loop/run_python.py` redirects
  `asyncio.open_connection`/`socket.create_connection` from 11434 to the fake (refuses with no fake),
  `resident_model::io::refuse_live_ollama()` in Rust under test isolation, `EARENDEL_TEST_ISOLATION=1`
  in the harness. Lesson (AGENT-BRIEF): redirect at the socket level, never per client library.

- Test isolation: Rust `ProjectSessions` (like Python's) defaults to the real
  `~/Library/Application Support/Earendel/native-project-access`; a runtime test run with the real
  HOME tried to open it (refused, file unchanged, dated Oct 16). Add a bridge-mode guard refusing
  real Application Support paths in every crate (host leaves already have one) — before S4 closes.

- S4: the migration policy must allow exec/read of the exact `earendel-migrate` path next to the
  host binary (measured: execvp EPERM today); parity runs used a copy of the app's Python home
  with the runner in `bin/`.
- Load-bound Rust tests (fail only in the full parallel `cargo test --workspace` at load ≈ 400–600,
  pass alone 2/2): host `test_a_stalled_answer_is_shown…`, `d10_m2_sandboxed_api_cannot_bind…`,
  `test_allocation_failure_cleanup…`; data `test_stop_during_sql_execution…`. Need deadlines that
  do not race the work, or serial execution for sandbox-spawning tests.
- `earendel-data` `test_trailing_sql_comments_preserve_complete_migration_and_reject_unfinished_statements`
  failed once in a full run (load ≈ 180), passed alone and in 2 further full runs: suspected
  timing-bound; investigate before it can arbitrate.

- Remaining for S4 after the running agents: `developer_runtime` and `task_loop` (wait for the
  tool loop), the host binary, Swift launch-site changes (4 sites, analysis §3.1), bundle build.
- TLS: `download_metadata` (heavy model) and setup downloads need HTTPS; a pinned TLS stack is
  being chosen by the setup agent.

- Job recorder (phase 0.4): `tests/rust_port/recorder/record.py` written (swaps the code of
  `chat_turn`/`thinking_supported`, so every captured default binding records; each run is also
  the Python bench baseline → `docs/rust-migration/bench/python-baseline.jsonl`; recordings in
  `output/rust-migration/recordings/`, not versioned). Not run yet: bench runs belong at the end of
  a phase, and the main session runs long benches. Run it when S3's tool loop is ported, in a GPU
  gap (check `pgrep -fl "^/opt/homebrew.*bench/run.py"` and `/api/ps`), quick tier on Heavy, then Medium.
- Phase 1 exit criterion "5 unseen requests in the native chat" cannot be met while the app does
  not use the core (D1): moved to S4, where the app launches the Rust host.

- 2026-10-26: the task_loop-tests agent sent one read-only `GET /api/ps` to the live Ollama
  (127.0.0.1:11434) at its start, against the brief. No generation and no model load happened.
  Recorded as a rule break, not as an incident with effect.

- **Rust host memory after a job.** http_diff, developer-job scenarios, 2026-10-26: RSS 9.7 MiB after
  start (Python 44 MiB) but 69–72 MiB at the end (Python 50 MiB). The job may retain memory (allocator,
  transcript, caches). To be measured over repeated jobs before the switch; a growth per job would be a
  leak.
- **Harness pitfall: TMPDIR.** The default TMPDIR (`/var/folders`, under the `/var` symlink) makes the
  Python host refuse its projects folder (`unsafe_project_directory`). Run `http_diff.py` and the other
  task_loop harnesses with `TMPDIR=<scratch>/tmp`.

- 2026-10-26 ~07:00: agent envjob timed test_developer_tools on plain Python without its socket
  guard. `test_a_model_that_refuses_every_turn_stops_the_job_quickly` reaches
  `DeveloperJob.wait_for_engine`, which sent a few `GET /api/version` to the live Ollama. No inference,
  no model load. Rule break recorded. The test is also why that module takes 546 s when 11434 is
  refused, against 3 s with Ollama up: wait_for_engine waits out its limit on every refused turn.
  Reported to main for a test-side fix.

- **Harness pitfall: TMPDIR length.** cargo_tests with TMPDIR under the scratchpad (166 characters)
  fails `backup::tests::self_check_passes`: gpg cannot create its socket past the 104-character limit.
  Use the default TMPDIR for cargo_tests and a short, symlink-free one for the task_loop harnesses.

- **Test gap closed late: no differential reached a successfully delivered job through earendel-host.**
  http_diff's developer-job scenarios end in model failure or replay, so the learned-skills hook
  breaking every verified delivery (2026-10-26) stayed invisible until R2's leak check scripted a full
  verified job. `tests/rust_port/app/leak_check.py` now covers it. A verified-delivery scenario
  belongs in http_diff too.

- **Verified delivery now covered** (`9cb36238`): http_diff has 4 delivery scenarios; HEAD gives 87
  scenarios with 0 differences, and the build from before `82369d12` shows the bug. Two lead decisions:
  - the stored receipts, evidence and usage.json are compared with sort_keys and measured times set
    to 0 (`*_ms`, usage `at`). Python iterates a set for the progress ages, so their order changes
    with the hash seed;
  - `3ce4622b` makes the `/api/show` cache process-wide like Python's `_THINKS`, which matters from
    the second job in one process. S2 is unaffected: it runs one job per runner process.
- **Open, Python side (shared notes item 10):** a chat request during the learned-skills writer gets
  409 in Python and is forwarded in Rust; both log `yielded`. It is probably a Python
  person-first bug: the cancelled drain still holds ADMISSION. Kept in http_diff's KNOWN list until
  A decides.

- **Isolation breach on main's side (2026-10-27).** The founder's real
  `RuntimeDiagnostics/events.jsonl` was recreated, losing its history, at least three times: 10-26
  04:05 and 07:51, 10-27 07:38. Each time the header's python_version was 3.15.x (Homebrew), never
  the installed app's 3.12.14. So a test process on Homebrew Python with the real HOME wrote it. The
  lead had wrongly attributed the first two to the installed app. Reported to main with fix
  suggestions: check.sh with a scratch HOME, and an isolation guard in runtime_diagnostics.

## Measured numbers

- Workspace differential (lead rerun, 3.12.14, real HOME so `~/.cargo` tools are found; with a
  scratch HOME `rust_build` cannot find rustc): ZIP 300, plist 200, receipts 187, file ops 700,
  runs 51, packaging 14 — 0 differences.
- developer_data (lead rerun, 3.12.14): 6,120 cases, exact database bytes, 0 differences; 49 Rust tests.
- Transport: 5,000 scripted fake-Ollama cases, 0 differences (3.12.14 and 3.15); 305 tests in 6 modules
  through the shim. Sandbox integration tests flake at load 470–530 in pure Python too.

- Tooling pitfall: the Write tool turns `\\uXXXX` text into the character; write non-ASCII literally.
- `developer_intent`: 377 tests in 14 unchanged test modules pass against Rust (13 min);
  differential `tests/rust_port/intent_diff.py` 28,369 texts × 10 variants = 283,690 cases, 0 differences.
- Sandbox slice 1 (lead rerun): 40,000 `_parts`, 6,000 policies, 3,929 file ops, 33 local addresses, 0 differences;
  84 SBPL goldens identical; 29 Rust tests. Findings: fds leak into children without CLOEXEC-default
  spawn (119/300), non-ASCII paths fail closed in SBPL (also on main; note in shared notes).
- `calculator` (lead rerun): 50,000 random expressions, 6,821 literals, extract/answer_matches on
  11,744 texts, 0 differences; 6 test modules through the shim. `test_reasoning`'s
  `test_cancel_stops_the_wait` (< 2 s) failed 1/9 at load 739: timing-bound, not parity.
- Test map: 1,260 tests — pure 521, boundary 160, white-box 579 (`docs/rust-migration/TEST-CLASSES.md`).
- Regex differential: 189 patterns × 28,369 texts, 0 differences, 43 s (release bridge).

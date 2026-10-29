# Phase 1 closure — every port active at once (2026-10-25)

Phase 1's last exit items: one combined run of the whole unchanged suite with every port active,
the port map's statuses, and a Rust step in `scripts/check.sh`. Branch `rust-phase1-closure`
(from `rust/migration` at `d2390a05`; `rust/migration` merged again at `49ea1d1f` for task_loop,
`earendel-host` and the brief sync with main 93bab159).

## The combined run

`tests/rust_port/run_all.py` runs every module `scripts/check.sh` runs (72 modules, 1,270 tests,
`tests.test_developer_data` from the repository root), unchanged, each in a fresh process twice:
plain Python, then with every port installed: all 32 shim specs plus `portable_verification`,
the job classes, `ProjectSessions` and the external agents, `ReaJob`/`ReaAdapter`,
`developer_runtime` with `LiveView`, `Workspace`/`FrontendPreview`/`OwnedAPI` with the Rust data
store, and pin-chat-models' plug-in builders. It uses the runners' own install hooks; it only
orders them. In both runs every Python connect to 127.0.0.1:11434 (Ollama), :47321 (task module)
and :47322 (Open WebUI) is refused at `socket.socket.connect` (`selftest/live_ports_blocked.py`),
and Rust code runs with `EARENDEL_TEST_ISOLATION=1`. task_loop runs in Rust only as a binary, so
its proof is the black-box `task_loop/http_diff.py` (84 scenarios, 0 differences under 3.12.14,
`--slow` included) and its Rust tests, recorded per test in `task_loop/mapping.tsv`. Per test it records the outcome and how many requests reached a Rust process
(`rust_calls`), so a test that passes without touching Rust is not counted as proof.

    python3 -B tests/rust_port/run_all.py --python <interpreter> --jobs 5 --out <dir>

Results (committed): [phase1/results-3.15.1.tsv](phase1/results-3.15.1.tsv),
[phase1/results-3.12.14.tsv](phase1/results-3.12.14.tsv), summaries next to them.

| | Homebrew 3.15.1 | app's 3.12.14 (D6) |
|---|---|---|
| plain Python | 1,264 pass, 6 skip, 0 fail | 1,263 pass, 6 skip, 1 fail (below) |
| all ports | 1,202 pass, 6 skip, 62 fail/error | 1,221 pass, 6 skip, 43 fail/error |
| … of which pass and reached Rust | 1,056 | 1,075 |
| wall time (5 modules at a time) | 874 s | 825 s |

Wall time is up from ≈ 220 s once the live ports are blocked: `test_developer_tools` takes ≈ 550 s
on both sides (see "Live Ollama" below). The one plain-Python failure under 3.12
(`test_developer_tools…test_shell_commands_through_the_tool_loop`) passed with the ports in the
same run and in every other run: load.

The 6 skips are the same in both: a live-model check (`EARENDEL_LIVE_AGENT`) and 5 REA adapter
tests that need the private REA tool prefix.

Every test that passes on Python and not with the ports is accounted for:

| Cause | 3.15.1 | 3.12.14 |
|---|---|---|
| White-box test (patches or reads Python internals the Rust code does not have: `_policy`, `_sweep`, `_probe`, `developer_data._publish`, …); a Rust test proves it (`rust_test`) | 43 | 43 |
| Migration runner outside the interpreter's home (S4 open problem, below) | 19 | 0 |

The two brief tests that failed before the merge pass with the ports since the brief sync.

## Interactions and bugs found, fixed with regression tests

1. **Callbacks lost from big-stack threads** (`510aac53`). `with_big_stack` runs the ollama
   transport, developer_context and developer_review on a fresh 1 GiB-stack thread; the bridge's
   request id was a thread-local of the request thread, so every Python callback from there went
   out untagged, was dropped, and the call hung (test_rea_job, test_rea_generation_options,
   test_developer_transport, test_developer_jobs, test_developer_tools under the ollama specs).
   The id now lives in `earendel_core::rpc` and is carried into the thread.
   Regression: `rpc::tests::big_stack_threads_keep_the_request_id`.
2. **Object table deadlock** (`642c337e`). `obj.drop` dropped the object while holding the table
   lock; `developer_agents`' `AgentObject` drops its inner job through the same table, so the lock
   was taken twice and every later object call hung. Order-dependent: it showed only under 3.12's
   collection timing (test_developer_agents). Regression:
   `objects::tests::dropping_an_object_that_drops_another_does_not_deadlock`.
3. **Finalizers that wait for the bridge** (`642c337e`). Proxy `__del__` methods made blocking
   bridge calls; under 3.12 a job proxy was collected on the event-loop thread while a Rust call
   waited for a callback on that loop (deadlock), and `LiveView` was finalized at exit, after the
   bridge's reader stopped (hang at exit). Finalizers now queue their calls (`bridge.drop_later`,
   the pattern `rea/glue.py` already used). Regressions: `selftest/finalizer_never_blocks.py`,
   `selftest/shutdown_drop.py`.

## Conflicts between the per-module runners, and how they are resolved

- **Two Rust Workspaces.** The sandbox runner's `RustWorkspace` used `earendel-workspace-helper`
  (Rust data store); the preview runner's `RustPreviewWorkspace` used `earendel-preview-helper`
  (previews and API sessions in process, Python data store). The preview helper now links the
  Rust store too (shared `host/crates/data/src/bin/support/store_ops.rs`), so one helper serves
  every Workspace.
- **Two bridges.** `portable_verification` was served only by `earendel-verify-bridge`;
  `earendel-core-bridge` now dispatches it as well.
- **REA glue loaded twice.** Both the REA runner and runtime's `--rea` import it; `run_all.py`
  loads it once, by path.
- **HOME.** Tests write diagnostics and project state under HOME, so no run uses the real one.
  Each run gets a scratch HOME with links to `~/.cargo` and `~/.rustup` (the sandboxed builds need
  rustc) and an empty `.ssh` the sandbox must refuse to read. With a bare scratch HOME 22 tests
  failed and 24 more skipped in plain Python.
- **Migration runner.** `RustWorkspace` defaulted to the runner next to the helper, which the
  migration policy refuses; `run_all.py` uses `<interpreter>/bin/earendel-migrate` when present.
  The 3.12 run uses a scratch copy of the app's Python home with the runner in its `bin/`.
- **Rust request counter.** The preview helper has its own `request()`; counting only the base
  class's missed every Workspace request (fixed before the final runs).

## Live Ollama

`DeveloperJob.wait_for_engine` (scripts/developer_jobs.py:1486) probes the live Ollama directly
with `GET /api/version` on 127.0.0.1:11434; `test_developer_tools…test_a_model_that_refuses_every_turn_stops_the_job_quickly`
reaches it. Every `check.sh` run on main sends these probes to the running Ollama, and so did
this session's runs before the block (the first combined runs and one full `check.sh`): version
probes only, no model request, no inference. With the port blocked each probe waits out its
180 s limit, and the test still passes. The test (main's) should give the job a fake engine
probe; not changed here (tests stay unchanged).

## Timing-bound tests (not parity)

Load during the session was 100–500 (another session's GPU bench). Each of these passes in plain
Python at the same load:

- `test_developer_review_flow…test_outer_owner_deadline_cancels_reviewer_ignoring_inner_timeout`:
  fails with ports every time, alone too. The test leaves 20 ms above the job's "no generation
  with ≤ 1 s left" rule (`deadline = now + 1.02`); Python reaches the review in 3 ms, the Rust job
  with its fake-workspace callbacks in 20–60 ms. Same-named Rust test passes.
- `test_developer_workspace…test_shell_leftovers_are_swept`, `…test_loopback_lease_revocation_stop_and_first_recovery`,
  `…test_host_leased_api_only_python_and_node_ipv4_ipv6`: passed and failed in alternate runs
  (combined and the sandbox runner alone) at load 360–500; the first lists the person's own
  shells in its failure.
- `test_developer_transport…test_host_failed_repair_sends_nonempty_schema…`: one
  `ConnectionResetError` under load; 5/5 alone with all ports, passes in the final runs.
- `test_extended_verification…test_idle_timeout_retains_samples_and_recovers` (3 s budget,
  0.1 s case timeout): failed once at load 500; 3/3 alone with all ports, passes in the final runs.
- `test_first_launch…test_cancel_setup_stops_its_child_processes`: failed once in plain Python
  at load 500; passes in the final runs.

## Port map

`tests/port-map.tsv` (1,270 rows, regenerated with `classify.py --verify`: 0 differences with
unittest discovery) gets its statuses from the two runs and the Rust test list
(`tests/rust_port/port_map_update.py`):

| Status | Tests | Meaning |
|---|---|---|
| `shim` | 990 | passes unchanged with every port active and reached Rust, in both runs (19 migration tests: 3.12.14 only, listed in `tests/rust_port/known_gaps.tsv`) |
| `rust_test` | 124 | a passing Rust test of the same name (or with a module prefix), or a row in `jobs/mapping.tsv` or `task_loop/mapping.tsv`; every proof passed in `cargo test --release --workspace` (461 tests) |
| `scenario` | 5 | task_loop tests proven by `task_loop/http_diff.py` scenarios |
| `plugin` | 24 | touches an Open WebUI plug-in (`context_budget`, `write_file_tool`, `see_image_filter`; D5, D7) and is not a task_loop test |
| `python_only` | 127 | 34 task_loop tests marked unproven and 10 partially proven in `task_loop/mapping.tsv` (mostly the skill flows over the Python plug-in fixtures), 59 tooling tests touching no host module, 5 bundle-bytecode tooling tests, 13 prompt/constant checks that read Python text and never reach Rust, 6 skipped in both runs |

Tests in `task_loop/mapping.tsv` are decided by their task_loop proof first: in a test process
task_loop is Python, so passing with the ports proves only the other modules.

`port_map_check.py` passes. Specs marked `'complete': True` (every touching test proven, every
public function or class ported): calculator, developer_acceptance, developer_agents,
developer_skills, developer_variants, heavy_model, literal_input, rea_contract, rea_intent,
rea_job, resident_model. Not complete: file_contract and frontend_prototype (their skill-flow
tests are unproven for task_loop), runtime_diagnostics (its `main` export CLI is not ported), and
modules with prompt checks or skipped tests still `python_only`.

## check.sh

New step after the existing ones (unchanged): `tests/rust_port/cargo_tests.py`, then
`tests/rust_port/fast_differentials.sh` under the app's 3.12 interpreter when a built app is found
(`output/dist-*` here or in the main checkout; `EARENDEL_APP_PYTHON` overrides), else `SKIP`.

`cargo_tests.py` runs `cargo test --release --workspace --no-fail-fast` in parallel as before; a
test that fails there runs again alone (its test binary, `--exact`, one thread, from its package
directory) and must pass, and every retried test is printed. Tests that spawn sandboxed processes
or hold sockets miss their bounds in the full parallel run at load 400–600 (lead: host
`test_a_stalled_answer_is_shown…`, `d10_m2_sandboxed_api_cannot_bind…`,
`test_allocation_failure_cleanup…`; data `test_stop_during_sql_execution…`). Nothing is skipped
or relaxed; a test that also fails alone fails the step. Measured after the merge, load ≈ 60:
461 tests, 459 passed in parallel, 2 retried and passed alone (data
`test_trailing_sql_comments_preserve_complete_migration_and_reject_unfinished_statements`, the
one STATE already lists as suspected timing-bound; job `rea_job::tests::model_identity_requires_a_listed_digest`), 83 s.

Fast differentials: 35 s (12 differentials, 0 differences), so the step adds about 2 minutes on a
built tree. Left out: developer_context (D12), developer_brief (0 differences since the sync, but
≈ 70 s for its fixed 28k-text corpus), developer_acceptance and developer_review_v2 (50 s and
100 s even at small sizes). The whole `check.sh` was green with the step (685 s, before the
retry wrapper; the wrapper itself was run on its own afterwards).

## Still open

- **Migration runner location (S4).** Under 3.15 the 19 migration tests fail with EPERM: the policy
  lets the sandbox execute only inside the interpreter's home. They pass on 3.15 with the Python
  store (`EARENDEL_DATA_STORE=python`, 8/8 migration jobs, 79/79 jobs) and on 3.12 with the
  runner in its home. Fix at S4: the policy allows the exact runner path, or the app ships the
  runner in its Python home.
- **task_loop.** 34 tests unproven and 10 partially proven (`task_loop/mapping.tsv`), mostly the
  file and frontend skill flows that run over the Python plug-in fixtures.
- **Diagnostics under the real HOME.** `check.sh` runs the suite with the person's HOME, and the
  suite writes runtime diagnostics under HOME: one scratch-HOME run left 383 events in
  `<scratch home>/Library/Application Support/Earendel/RuntimeDiagnostics/events.jsonl`. The
  person's own file holds 21-event bursts from Python 3.15.1 test requests (app_version 0.2.23)
  through the day, consistent with other sessions' `check.sh` runs; the store also prunes it.
  This session's runs did not write there (a fresh HOME showed nothing created under
  `Application Support`; later changes to the file came from the running Earendel app).
  `check.sh` should give the suite a scratch HOME as `run_all.py` does.

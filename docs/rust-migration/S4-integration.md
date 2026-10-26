# S4 · the app starts the Rust host (`earendel-host` on 47321)

Status 2026-10-26, branch `rust/migration`. Checklist items S4 (signed build, earendel-host on
47321, the app's main flows) and S5 (rollback flag `EARENDEL_HOST=python`). This file maps every
place where the app or setup starts, probes, stops or restarts the task module, and gives the
Rust equivalent of each.

## 1. Launch sites

The Swift app never starts the task module itself. It runs setup (`setup-runner.py mac-setup.sh`),
and `mac-setup.sh` `ensure_task_loop` is the only place that starts, replaces or restarts it.
No launchd plist starts it (the two LaunchAgents in `scripts/` are the backup timer and Ollama's
limits). Everything else only talks HTTP to 127.0.0.1:47321, which the Rust host serves with the
same routes (91 black-box scenarios, 0 differences, `tests/rust_port/task_loop/http_diff.py`).

| Site | What it does today | Rust host on this branch |
|---|---|---|
| `mac-setup.sh` `ensure_task_loop` | revision of 39 sources vs live `/earendel/task-loop`; kills a `*task_loop.py*` listener on 47321 (lsof, never another program); PYLAUNCH starts `python3 task_loop.py` detached (`start_new_session`), `EARENDEL_CHAT_UPSTREAM=http://127.0.0.1:47322`, log `task-loop.log`, pid `task-loop.pid` in Application Support; waits 10 s for `module_is_up` | **changed**: `task_host` picks `rust` (default when `Resources/earendel-host` exists) or `python` (`EARENDEL_HOST=python`, or no binary, i.e. repo runs). RUSTLAUNCH starts `earendel-host` the same way (same upstream, log, pid file, session) plus `EARENDEL_SCRIPTS_DIR` (the folder of the revision sources), `EARENDEL_PYTHON`/`EARENDEL_PYTHON_VERSION` (the bundled interpreter, Python's `sys.executable`). A listener with the right revision is kept unless it is the *other* host (`listener_host`), so a changed selection restarts. Both kinds are replaced; any other program on the port is never stopped. The Python launch is byte for byte today's. |
| `mac-setup.sh` callers of `ensure_task_loop` | `stack_ready` path, `start_existing` (twice), fresh install | unchanged: every path goes through the selection |
| `mac-setup.sh` `module_is_up`, `chat_is_up`, `stack_ready` | probes `/earendel/task-loop` (200/503, `upstream is True`) and `/` | unchanged; the Rust host answers the same body (`revision` checked by `tests/rust_port/app/isolated_check.py`) |
| `mac-setup.sh` `CHAT_URL` / lsof port | fixed 47321 | `TASK_PORT=${EARENDEL_TEST_TASK_LOOP_PORT:-47321}`: a test seam only, the same variable earendel-host reads; unset by the app |
| `mac-setup.sh` `install_support_scripts` | copies `task_loop.py` and the sources to `~/Library/Application Support/Earendel/scripts` (repo-stack and backup use) | unchanged; the binary is not copied (the app's `Resources/earendel-host` is what runs) |
| `mac-setup.sh` `ensure_resident` (PYRESIDENT), `prepare_models` (PYMONITOR, `prepare_models.py`), `pin_chat_models`, installer heredocs | other Python programs, not the task module | unchanged here; replacement lines in `S4-setup-plan.md` §2 (`earendel-setup …`) |
| `EarendelWindow.swift:330-345` `runPreparation` | `python3 -I -B setup-runner.py mac-setup.sh [--install-heavy]`, copies the app's environment | unchanged; `EARENDEL_HOST` reaches mac-setup through the copied environment. `earendel-setup setup-runner` is the later replacement (S4-setup-plan) |
| `EarendelWindow.swift:36` | on quit: `POST /earendel/stop` (X-Earendel-Window), 40 s | unchanged; the host stays running after quit (detached), as today |
| `EarendelWindow.swift:5, 461, 523, 683, 1028, 1072`, `ChatPolicy.swift:14`, `heavy-discovery.js:3` | chat window, Heavy state, sign-in, navigation policy on 127.0.0.1:47321 | unchanged (same port and routes) |
| `DeveloperWindow.swift:516, 594` | `/earendel/projects*` with Bearer, window, native key | unchanged; proven on the signed build (import, list, restart, rollback) |
| `VerificationWindow.swift:70` | `/earendel/verification*` | routes answer, but the Rust host's verification backend is `IdleVerification` (see §5) |
| `VerificationWindow.swift:179`, `EarendelWindow.swift:1259` | `python3 portable_verification.py export`, `python3 runtime_diagnostics.py export` | direct Python programs, not the task module; `earendel-verify export` exists for the first |
| `SetupPreview.swift:33` | preview build only | — |
| `scripts/build-mac-app.sh` | copies `task_loop.py` and its 38 sibling sources, `required` list, signs | **changed**: also `earendel-host` and `earendel-migrate` (the data runner the host finds beside itself) in `Contents/Resources`, each signed like the bundled Python (`--options runtime --timestamp`, Developer ID); both in `required`. Built by `cargo build --release --locked` (into `CARGO_TARGET_DIR` when set) or taken from `EARENDEL_HOST_BIN_DIR` (a release build of a pinned commit). The Python sources stay: the host hashes them for the revision, reads plug-in sources and `developer-support/`, and the rollback needs them. |

## 2. Selection and rollback

- Default on this branch: Rust. `EARENDEL_HOST=python` brings back `task_loop.py` unchanged on the
  same data (same HOME paths; both hosts read and write the same Application Support files).
- To roll back the app: quit Earendel, then `open --env EARENDEL_HOST=python <path>/Earendel.app`.
  Setup sees the Rust listener, stops it and starts Python. The next normal launch returns to
  Rust. The flag lives in the environment only; nothing persists it.
- `EARENDEL_HOST=rust` without the binary, or any other value, fails setup with a message and
  starts nothing.

## 3. Proof (no GPU, no model calls, no real data)

| Check | How | Result |
|---|---|---|
| Selection logic | `tests/test_host_selection.py` (in `check.sh`): the unchanged mac-setup functions against fake hosts on a free port with a scratch HOME — Rust by default, kept on same revision, rollback to Python, Python restart on new sources, back to Rust; no binary → Python; bad value → nothing; another program on the port → refused, not stopped | 4/4 |
| Signed build | `EARENDEL_DIST_DIR=<scratch>/dist EARENDEL_HOST_BIN_DIR=<release of 3090cfad> bash scripts/build-mac-app.sh`; `codesign --verify --deep --strict`; earendel-host `flags=0x10000(runtime)`, Developer ID, timestamped | OK |
| start, health, restart, rollback | `tests/rust_port/app/isolated_check.py <app> <scratch>`: the bundle's own `earendel-host` and, for rollback, the bundle's `task_loop.py` with its interpreter, on a free port, HOME in scratch, fake Open WebUI and fake Ollama, `EARENDEL_TEST_ISOLATION=1` | 10/10: start (first answer 159–541 ms, RSS ≈ 10 MiB, revision = mac-setup's), projects refused without login (403), list empty, import, list one, `/earendel/models/heavy`, `/earendel/stop`, restart keeps projects and access key, Python lists the same project, Rust again the same |

The app itself was not launched: its setup path warms Light/Medium on the live Ollama
(`prepare_models startup`), pins chat models in the real Open WebUI, uses the singleton Docker
stack, and the Swift code fixes 47321 in eleven places — there is no isolated profile for the
whole app, and the founder's installed Earendel was serving 47321 throughout. Launching this
build while that Python host runs would replace it (it matches `*task_loop.py*`).

## 4. Remaining for S4's model flows (GPU block, with the founder)

1. Quit the installed Earendel (its `task_loop.py` on 47321 would be replaced), then open the
   signed build; check `task-loop.log` shows `earendel-host` and `lsof -iTCP:47321` names it.
2. The five flows, each by 5 unseen chat requests: chat, new project, attachment (file and
   image), correction, restart (quit + reopen: the host must be kept, revision unchanged).
3. Rollback in the real app: `open --env EARENDEL_HOST=python …`, the same five quick checks on
   the same data, then a normal launch back to Rust.
4. Blockers to clear before those flows can pass on Rust:
   - **REA lane**: imported-project analyses are refused at admission ("not available in the
     Rust host yet", `runtime_env.rs:1088, 1215, 1219`); `rea_job.run_owned` needs a native Env.
   - **Verification backend**: `Extras::native` uses `IdleVerification`; the Verification window
     starts nothing on Rust. Wire `earendel-verify`'s backend (the crate depends on the host, so
     the binary must pass it in as an `Extras`, i.e. a change in `earendel-host.rs`'s `main`).
   - **Migration runner exec**: the bundle now ships `Resources/earendel-migrate` beside the
     host, but the sandbox policy must allow exec/read of that exact path (execvp EPERM measured,
     STATE "Open problems").
   - **34 unproven task_loop tests** (`tests/rust_port/task_loop/mapping.tsv`): 13
     `test_frontend_integration` + 18 `test_text_export` (skill flows over the Python plug-in
     fixtures: writer, filter, verifier — they exercise the attachment/file flows of step 2) and
     3 verification-backend tests (`test_extended_verification` ×2,
     `test_portable_verification` ×1), blocked by the item above.
   - Test isolation for real Application Support paths in every crate (STATE "Open problems");
     the check above used a scratch HOME, so it did not depend on it.

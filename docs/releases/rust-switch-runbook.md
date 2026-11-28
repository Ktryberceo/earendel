# Rust switch runbook (Python host → Rust host)

> **History (2026-10-30).** Earendel is Rust: the Python host is no longer shipped, and
> `EARENDEL_HOST=python` selects nothing. The rollback steps below describe 0.3.0 and cannot be
> applied to a current build. What Python is left in the app, and why:
> [docs/rust-migration/python-inventory.md](../rust-migration/python-inventory.md).

Status: rehearsed 2026-10-26 on branch `ai/rust-switch-rehearsal` (main `e01cbad9` + rust/migration
`0a8d196c`). Nothing here has been applied to `main`. Use this file on switch day, top to bottom.

The switch is allowed only when the ROADMAP "Rust switch checklist" says so: S1 ≥ 90 %, S2 and S3
passed, S4 5/5, S5 100 % (founder decision 2026-10-26). This runbook does not decide that; it makes
the mechanics take minutes once it is decided.

## 0. What the switch is

- `rust/migration` is merged into `main` with a merge commit (no squash: the branch's 184+
  commits are the evidence trail referenced by STATE.md, SYNC.md and LEARNINGS; a squash would
  break every `abcd1234` reference in them).
- Not part of the switch merge: branch `rust-bugfixes` (D13.1–D13.6, ending `a41b214f`); it merges
  only after bench parity, as its own step (Rust lead, 2026-10-26).
- While S2/S3 run on the GPU, every build, `check.sh`, cargo and notarization step runs under
  `nice -n 19` (S2 compares job timings on this Mac), and nothing here talks to Ollama (11434).
- The app's default task-module host becomes `Contents/Resources/earendel-host` (Rust).
  `mac-setup.sh` `task_host` picks it whenever the binary is in the bundle.
- The Python host stays in the bundle, unchanged, as the rollback: `EARENDEL_HOST=python`.
- Version: first release from the merged tree is `0.3.0` (rehearsal built `0.3.0-rc1`).

## 1. Switch-day sequence

Run from a fresh worktree branch cut from `main` (AGENTS.md §1), e.g. `ai/rust-switch`.
Times are from the rehearsal on a Mac at load ≈ 270–380 (other sessions' builds and differentials; every step here ran under `nice -n 19`).

| # | Step | Command | Pass when | Rehearsal |
|---|---|---|---|---|
| 1 | Nobody else holds the GPU or a check run; S2 merge hold lifted by the main session | `ps -axo pid,etime,command \| grep -E "bench/run\|developer_evaluation\|review_evaluation"`; `curl -s localhost:11434/api/ps` | no bench process; switch not mixed with inference | — |
| 2 | Re-measure S1 at the then-current `main` (the bar rises ≈ 5 tests/day). The Rust lead runs it, on a `rust/migration` that already has the newest `main` merged in (SYNC.md section for that merge) | `EARENDEL_BUILD=host/target/release <app python3> -B tests/rust_port/run_all.py --python <app python3> --jobs 5 --out <scratch>/s1`, then `rust_proofs_check.py` + `cargo_tests.py` (docs/rust-migration/PHASE1.md, STATE.md "Switch at 90 %") | ≥ 90 % of main's suite minus the plug-in tests, recorded in ROADMAP S1 with the main commit | not re-run (Rust team's measurement) |
| 3 | `rust/migration` contains the newest `main` | `git merge-base --is-ancestor main rust/migration && echo ok` | `ok`. If not: the Rust team syncs first (SYNC.md procedure), never this runbook | — |
| 4 | Merge | `git checkout -b ai/rust-switch main && git merge --no-ff rust/migration -m "feat: switch the task-module host to Rust (merge rust/migration)"` | no conflicts, or only those in §3 | 1 s, 0 conflicts (merge `78385a4e`) |
| 5 | Version | `echo 0.3.0 > VERSION && git commit -am "chore: version 0.3.0"` | — | rc used `0.3.0-rc1` |
| 6 | Check | `F=~/Library/Application\ Support/Earendel/RuntimeDiagnostics/events.jsonl`; record its line count, newest event (`timestamp`), SHA-256 and birth time; `nice -n 19 bash scripts/check.sh` (tee to `output/rust-switch/check.log`); record the four values again. Since main `6bf7bc4d` check.sh isolates HOME itself (prints `isolated HOME: …`; links `~/.cargo`, `~/.rustup`, an empty `.ssh`, `EARENDEL_TEST_ISOLATION=1`), so no manual recipe is needed; on a tree older than `6bf7bc4d` use the rc3 recipe in §5 | exit 0; the `rust-host` and `rust-differentials` lines both `PASS` (not `SKIP`); the real file's line count, newest event and SHA-256 unchanged (birth time changes every minute because a running host rewrites the file; it proves nothing) | green, 20 min 34 s at load ≈ 270–380 (Python 1,378 + 33, Node 6, rust-sdk, rust-host 551 with 2 retried alone, rust-differentials) |
| 7 | Build | `(cd host && nice -n 19 cargo build --release --locked -p earendel-verify --bin earendel-host -p earendel-data --bin earendel-migrate)` then `EARENDEL_DIST_DIR=output/dist-0.3.0 EARENDEL_HOST_BIN_DIR=$PWD/host/target/release nice -n 19 bash scripts/build-mac-app.sh` (or let the script run cargo itself) | prints `output/dist-0.3.0/Earendel-0.3.0.zip` | cargo release build 3 min 11 s, then build-mac-app.sh 57 s with `EARENDEL_HOST_BIN_DIR=host/target/release` |
| 8 | Notarize | `nice -n 19 bash scripts/notarize-mac-app.sh output/dist-0.3.0` | `status: Accepted`, staple validates, `spctl … accepted, source=Notarized Developer ID` | 1 min 8 s, Accepted (`396343a8-4b1f-4e5b-a7a1-93adaa8c1283`) |
| 9 | Bundle checks (no model) | see §2 | all OK | all OK |
| 10 | Merge to main | `git checkout main && git merge --ff-only ai/rust-switch` (from the primary checkout, AGENTS §7.6) | fast-forward | not done (rehearsal) |
| 11 | Founder copies the app (for the S4 flows before the switch: the rc1 path in §5) | the founder quits Earendel, opens `output/dist-0.3.0/Earendel-0.3.0.zip`, copies `Earendel.app` into /Applications replacing the old one, opens it. Sessions never install into /Applications | app opens, setup completes, chat window appears | founder step |
| 12 | Verify the live host (no model) | `lsof -nP -iTCP:47321 -sTCP:LISTEN` names `earendel-host`; `tail ~/Library/Application\ Support/Earendel/task-loop.log`; `curl -s 127.0.0.1:47321/earendel/task-loop` returns the revision | listener is `earendel-host`, revision matches the bundle | founder Mac only |
| 13 | S4 model flows / human gate | 5 unseen chat requests per flow (chat, new project, attachment file+image, correction, restart), AGENTS §4 | as ROADMAP S4 | GPU block |
| 14 | Records | ROADMAP Now + checklist, PROGRESS (Italian), LEARNINGS, CHANGELOG `0.3.0`, `docs/releases/release-0.3.0.md`, Formray registry | — | — |

If step 6 is red: read the failing module's log first (LEARNINGS 2026-10-16). Load-bound tests
(LEARNINGS 2026-10-25, STATE "Open problems") are re-run alone before blaming the merge; a real
failure goes to the Rust lead and the switch waits.

## 2. Checking a built bundle without touching the founder's app

The installed Earendel normally serves 47321 with `task_loop.py`; opening a second build would
replace that listener. So the rc and the release are checked like this, all without a model:

```bash
APP=output/dist-0.3.0/Earendel.app
codesign --verify --deep --strict --verbose=2 "$APP"
codesign -dvv "$APP/Contents/Resources/earendel-host" 2>&1 | grep -E "Authority=Developer ID Application|flags=|Timestamp"
codesign -dvv "$APP/Contents/Resources/earendel-migrate" 2>&1 | grep -E "Authority=Developer ID Application|flags="
xcrun stapler validate "$APP"
spctl --assess --type execute --verbose=2 "$APP"
plutil -extract CFBundleShortVersionString raw "$APP/Contents/Info.plist"
shasum -a 256 output/dist-0.3.0/Earendel-0.3.0.zip
# Readiness on a free port, scratch HOME, fake Ollama and Open WebUI (never 47321/47322/11434):
"$APP/Contents/Resources/python/bin/python3" -B tests/rust_port/app/isolated_check.py "$APP" <scratch>/iso
# A verified developer job delivered by the bundled host (fake Ollama scripts a whole job), plus memory per job:
"$APP/Contents/Resources/python/bin/python3" -B tests/rust_port/app/leak_check.py --host "$APP/Contents/Resources/earendel-host" \
  --scratch <scratch>/lk --csv <scratch>/lk.csv --jobs 3 --idle-every 100 --idle-seconds 0 \
  --python "$APP/Contents/Resources/python/bin/python3"
# Acceptance with an example value in the spec's command (main b55c24ad): one scripted Rust job, must run `build/app 7` once:
"$APP/Contents/Resources/python/bin/python3" -B tests/rust_port/app/example_value_check.py --host "$APP/Contents/Resources/earendel-host" \
  --scratch <scratch>/ev --python "$APP/Contents/Resources/python/bin/python3" --scripts "$APP/Contents/Resources"
```

`example_value_check.py` was validated before rc3 (2026-10-27): main's Python host at `68845415`
(with b55c24ad) PASS, `verified_build`, example ran once; the Python sources before the fix and
rc2's `earendel-host` FAIL, "the host ran `build/app 7 7`" (delivered with reservations).

Use a short, symlink-free `TMPDIR` for all three (e.g. `/private/tmp/<name>`): under `/var/folders` the
Python host refuses its projects folder (STATE "Open problems"). Pass when `isolated_check` says
10/10, `leak_check` says `3/3 jobs verified_build` and `example_value_check` says `PASS … ran once` (rc1 lacked `82369d12`: every verified job
failed at delivery, which `isolated_check` alone did not show).

`isolated_check.py` starts the bundle's own `earendel-host`, checks `/earendel/task-loop` reports
the revision `mac-setup.sh` expects, the project routes, restart, rollback to the bundle's
`task_loop.py` on the same data, and back to Rust (10 checks).

Only when the installed app is **not** running (`pgrep -fl Earendel.app` empty and
`lsof -iTCP:47321` empty) may a session `open "$APP"` from the dist folder for a launch check.
Its setup still warms Light/Medium on the live Ollama, so that is a GPU-block step, not a check.

## 3. Conflicts

### Rehearsal 2026-10-26

`git merge --no-ff rust/migration` from main `e01cbad9` (merge base `f39aa90f`, rust/migration 184
commits ahead, main 3 ahead): **0 conflicts**, 1 s. The two sides touched disjoint files: main changed
`ROADMAP.md`, `docs/research/fine-tuning/{GUIDA,tinker-plan}.md`, `training/build_dataset.py`,
`training/tinker_sft.py`, `tests/test_training_dataset.py`; rust/migration changed `.gitignore`,
`docs/LEARNINGS.md`, `scripts/{build-mac-app,check,mac-setup}.sh` and added 552 files. No
check.sh additions were needed: rust/migration's `check.sh` already runs `rust-host`
(`cargo_tests.py`) and `rust-differentials` (`fast_differentials.sh`). The hardening in §7 is a
proposal for the switch commit, not needed to pass.

### Re-run 2026-10-26 (end of the rehearsal, newest heads)

main `63e0a580` (one new commit: training curriculum batch 1) + rust/migration `7abbb938`
(190 commits ahead of that main): files touched by both sides since the merge base: none;
**0 conflicts**. `git merge --no-ff` alone took 1.3 s; with a fresh worktree checkout, 36 s.
check.sh and the build were not repeated for this re-run (merge-only, as the runbook's
step 4); on switch day steps 6–9 run on the real merge.

### Redoing it fast when `main` moves

- The rehearsal merge is cheap (seconds); what costs time is `check.sh` and the build. Redo:
  `git fetch . && git checkout ai/rust-switch-rehearsal && git reset --hard main && git merge --no-ff rust/migration`
  (only on this throwaway rehearsal branch, never on main or rust/migration).
- Conflicts can only arise in files both sides touched. List them before merging:
  `comm -12 <(git diff --name-only $(git merge-base main rust/migration) main | sort) <(git diff --name-only $(git merge-base main rust/migration) rust/migration | sort)`.
  Files `rust/migration` changes on top of main's versions: `.gitignore`, `docs/LEARNINGS.md`,
  `scripts/build-mac-app.sh`, `scripts/check.sh`, `scripts/mac-setup.sh` (everything else it adds
  is new: `host/`, `tests/rust_port/`, `tests/test_host_selection.py`, `docs/rust-migration/`).
- Resolution rules if they appear:
  - `docs/LEARNINGS.md`, `.gitignore`: keep both sides (union), newest entries first per section.
  - `scripts/check.sh`: main's Python/Node part + rust/migration's Rust block at the end.
  - `scripts/build-mac-app.sh`: main's file list (new modules main bundled) + rust/migration's
    host block and the two `required` entries `earendel-host`, `earendel-migrate`. Then
    `test_bundle_modules` must pass (LEARNINGS 2026-10-26: a new module must also be bundled).
  - `scripts/mac-setup.sh`: rust/migration's `task_host`/RUSTLAUNCH/`listener_host` +
    main's other changes. If main changed the revision source list (`for n in (…)`), the Rust host
    reads it from mac-setup.sh at run time through `EARENDEL_SCRIPTS_DIR`; `isolated_check.py`'s
    `start` check proves the two agree.
  - Any conflict in `ROADMAP.md`: main wins; the Rust branch should not carry ROADMAP edits.
  - Any conflict inside Python host modules (`scripts/*.py`) means main changed behaviour the Rust
    host mirrors: stop, the Rust lead resolves it with a SYNC.md section and differentials.

## 4. Rollback

Rollback needs no rebuild: the Python host ships inside every 0.3.x bundle.

1. Quit Earendel (menu Earendel → Esci). The host keeps running after quit; that is expected.
2. `open --env EARENDEL_HOST=python /Applications/Earendel.app`
   Setup sees the Rust listener, stops only it (never another program on the port), and starts
   `task_loop.py` on the same Application Support data.
3. Verify the rollback:
   - `lsof -nP -iTCP:47321 -sTCP:LISTEN` shows `python3…` (task_loop.py), not `earendel-host`;
   - `grep -i task_loop ~/Library/Application\ Support/Earendel/task-loop.log | tail -3`;
   - the chat answers "Quanto fa 17 × 23?" with 391 once; Progetti lists the same projects.
4. The flag lives only in that launch's environment. The next normal launch returns to Rust.
   To stay on Python across launches until a fix ships, the founder keeps the 0.2.23 zip
   (`output/dist-0.2.23/Earendel-0.2.23.zip`) and copies that app back: it has no Rust host and
   reads the same data.
5. Any other value of `EARENDEL_HOST`, or `rust` with no binary, makes setup fail with
   "EARENDEL_HOST può valere python o rust." and start nothing.

This is the tested path (`tests/test_host_selection.py`, 4/4 in check.sh; detail in
[docs/rust-migration/S4-integration.md](../rust-migration/S4-integration.md) §2), and
`isolated_check.py`'s rollback step passed on the rc bundle (§5).

## 5. Rehearsal record 2026-10-26

### rc3 (current; the `<app>` of the S4 founder flows)

| Item | Value |
|---|---|
| Branch | `ai/rust-switch-rc3` (same worktree), never pushed, never merged |
| Commits | merge `f96460b8` (main `c3760dd7`, with b55c24ad and the killpg EPERM fix 8f4cef51, + rust/migration `1967a261`, with 418b4eed and the mirror f76dbd58; `rust-bugfixes` excluded), version `3f0b7e69` |
| Conflicts | 0; no file touched by both sides; merge 1.15 s |
| rc3 bundle | `/Users/user/Repos/Formray/earendel/.claude/worktrees/agitated-germain-d061de/output/dist-0.3.0-rc3/Earendel.app` |
| rc3 zip | `output/dist-0.3.0-rc3/Earendel-0.3.0-rc3.zip`, SHA-256 `307f9d197f71d1b77628ead0fb4c7a02e0ca1ef5013ff806d4695c896f703874` |
| Notarization | Accepted, id `f4e780b9-cef0-4fd3-b1e2-e60d27fb65f7`; spctl Notarized Developer ID; both Rust binaries Developer ID, runtime, timestamped |
| isolated_check | [10/10](rust-switch-rehearsal/isolated-check-rc3.log): first answer 41 ms, RSS 11.5 MiB, rollback and back |
| leak_check, 3 jobs | [3/3 `verified_build`](rust-switch-rehearsal/leak-check-rc3.log) |
| example_value_check | `--case regione` (spec `cargo run -- regione`, example `regione importo`): PASS, ran once; `--case build-app` (`build/app 7`, example `7`): PASS ([logs](rust-switch-rehearsal/)). The same check fails on rc2 (`build/app regione regione importo`) |
| check.sh | **green** on `3f0b7e69` with a scratch HOME (`H=$(mktemp -d /private/tmp/earendel-check-XXXX); ln -s ~/.cargo $H/.cargo; ln -s ~/.rustup $H/.rustup; mkdir -m 700 $H/.ssh; HOME=$H CARGO_HOME=~/.cargo RUSTUP_HOME=~/.rustup PATH=~/.cargo/bin:$PATH nice -n 19 bash scripts/check.sh`; main `6bf7bc4d` built the same into check.sh), 9 min 35 s at nice 19: python-suites 1,401, python-root 33, 6 Node, rust-sdk, rust-host 562 (0 retried), rust-differentials ([log](rust-switch-rehearsal/check-rc3-2026-10-27.log)). Two earlier runs were not green because of the scratch HOME itself, not the code: a bare one hid `rustc` from the sandboxed builds (10 failures, "rustc: command not found"), and one without `.ssh` failed `test_agent_process_is_confined` ("No such file or directory" instead of "Operation not permitted"). A first run at 07:32 with the real HOME was stopped at 07:41 because a test writes into the founder's real `RuntimeDiagnostics/events.jsonl`; its newest event, 07:39:18, is from that run |
| Founder's `events.jsonl` | rewritten atomically every minute (new inode and birth, same content) by a running host, so birth time proves nothing. Line count, newest event and SHA-256 before/after each scratch-HOME run: 316 / 07:39:18 / `faeb0b39…` both times; the tests' events went to `<scratch>/Library/Application Support/Earendel/RuntimeDiagnostics/events.jsonl` ([record](rust-switch-rehearsal/events-jsonl-rc3.txt)) |

### rc2 (superseded by rc3)

| Item | Value |
|---|---|
| Branch | `ai/rust-switch-rc2` (same worktree), never pushed, never merged |
| Commits | merge `f6e89e29` (main `e0c5a2fb` + rust/migration `a4cbd7f8`, which includes `b7cec399`, the delivery fix `82369d12` and the leak fix `15261b1b`; `rust-bugfixes` excluded), version `f6c11fe5` |
| Conflicts | 0 in 3.8 s; `docs/LEARNINGS.md` touched by both sides, merged automatically (no markers) |
| rc2 bundle | `/Users/user/Repos/Formray/earendel/.claude/worktrees/agitated-germain-d061de/output/dist-0.3.0-rc2/Earendel.app` |
| rc2 zip | `output/dist-0.3.0-rc2/Earendel-0.3.0-rc2.zip`, SHA-256 `040bdb10bb2d56539fdc4999d899f1611a12ed33607384657397eb36d8967727` |
| Build, notarization | build-mac-app.sh 1 min 12 s, notarize 1 min 21 s at nice 19; Accepted, id `65766844-ff2f-4243-abf7-909b12a60df8`; spctl Notarized Developer ID; both Rust binaries Developer ID, runtime, timestamped |
| isolated_check | [10/10](rust-switch-rehearsal/isolated-check-rc2.log): first answer 65 ms, RSS 10.0 MiB, rollback and back |
| leak_check, 3 jobs | [3/3 `verified_build`](rust-switch-rehearsal/leak-check-rc2.log); footprint 61.4 → 65.5 → 68.6 MiB (3 jobs are warm-up, not a leak verdict), fds/threads/children/tmp flat |
| check.sh | first run stopped at 11:26 for another project's work; re-run 14:57–15:11 on `502e5dd0` (13 min 29 s, nice 19): [1 failure](rust-switch-rehearsal/check-rc2-2026-10-26.log) in main's Python test `test_developer_workspace.HostExecution.test_session_escape_does_not_survive_the_run` (an escaped `sleep 60` child still listed 0.5 s after the run, [trace](rust-switch-rehearsal/check-rc2-failure.txt)); it passed alone 3/3 and the whole module passed alone at nice 19. Cause (session A, fixed on main in `7c050184`): the test's pgrep marker was always `earendel-escape-project`, so concurrent check.sh runs in other worktrees matched each other's children; not a sandbox escape and not the merge (the host's sweep killed its child 30/30 under all-core load). My first reading, "load timing", was wrong. Everything else PASS: Python 1,384 (1 fail, 6 skipped), root 33, Node 6, rust-sdk, rust-host 555 (1 retried alone), rust-differentials. Any merge of main at or after `7c050184` carries the fix |

### rc1 (superseded by rc2; do not use for S4)

| Item | Value |
|---|---|
| Branch | `ai/rust-switch-rehearsal` (worktree `agitated-germain-d061de`), never pushed, never merged |
| Commits | merge `78385a4e` (main `e01cbad9` + rust/migration `0a8d196c`), version `ed5adca1` (`0.3.0-rc1`), runbook commit after it |
| Host binaries | `cargo build --release --locked -p earendel-verify --bin earendel-host -p earendel-data --bin earendel-migrate` at `78385a4e`, 3 min 11 s at nice 19 |
| check.sh | green on merge `78385a4e`, 20 min 34 s: python-suites 1,378, python-root 33, 6 Node suites, rust-sdk, rust-host 551 (549 in parallel, 2 retried alone, 0 failed), rust-differentials PASS (app interpreter from the main checkout's `output/dist-0.2.23`). Log: [rust-switch-rehearsal/check-2026-10-26.log](rust-switch-rehearsal/check-2026-10-26.log) |
| rc1 bundle | `output/dist-0.3.0-rc1/Earendel.app` in that worktree, i.e. `/Users/user/Repos/Formray/earendel/.claude/worktrees/agitated-germain-d061de/output/dist-0.3.0-rc1/Earendel.app`: superseded: lacks `82369d12`, so every verified developer job fails at delivery |
| rc1 zip | `output/dist-0.3.0-rc1/Earendel-0.3.0-rc1.zip`, SHA-256 `6cac3670ab709071796f82d6222c3a3c5c3f82a8526cc30237f6af9a07c62628` |
| Signing | `codesign --verify --deep --strict` OK; `earendel-host` and `earendel-migrate`: Developer ID Application: Giuseppe Albrizio (G82L8GHKMW), `flags=0x10000(runtime)`, timestamped |
| Notarization | Accepted, id `396343a8-4b1f-4e5b-a7a1-93adaa8c1283`; staple validated; `spctl`: accepted, source=Notarized Developer ID |
| Readiness (no model) | [`isolated_check.py`](rust-switch-rehearsal/isolated-check-rc1.log) 10/10: earendel-host first answer 39 ms, RSS 9.2 MiB, `/earendel/task-loop` 200 with mac-setup's revision; 403 without login; import + list; restart keeps projects and key; rollback to the bundle's `task_loop.py` on the same data; back to Rust |
| App launch | not done: the installed Earendel (pid 93463, `task_loop.py`) served 47321, and the app's setup would warm models on the live Ollama |
| Bundle | Python 3.12.14 runtime and all 52 Python sources kept (rollback); `CFBundleShortVersionString` 0.3.0-rc1 |

This rc is a rehearsal build. The real switch release is rebuilt from the commit where S2, S3 and
S4 pass (Rust lead, 2026-10-26).

## 6. After the switch: rules for every other session

- **Where host code lives.** The task module, developer job, tools, acceptance and review run in
  Rust under `host/` (cargo workspace; crates `core`, `data`, `host`, `sandbox`, `verify`, …).
  The app binary is `earendel-host` (`cargo build --release --locked -p earendel-verify --bin earendel-host`)
  plus `earendel-migrate` (`-p earendel-data --bin earendel-migrate`).
- **Python host files are frozen as rollback.** `scripts/task_loop.py` and the modules it imports
  (the 39 revision sources in `mac-setup.sh` `for n in (…)`, plus `developer_*.py`, `rea_*.py`,
  `chat_*.py`, …) change only for a security fix or to keep the rollback working, each with a
  message to the Rust lead. New behaviour goes into Rust. Python that is *not* the host keeps
  living in Python until ported: `bench/`, `training/`, setup helpers (`prepare_models.py`,
  `pin-chat-models.py` and the Open WebUI plug-ins it builds from seven modules, LEARNINGS
  2026-10-25), `portable_verification.py` / `runtime_diagnostics.py` exports.
- **How to run the host's tests.** `bash scripts/check.sh` runs everything, including
  `rust-host` (`tests/rust_port/cargo_tests.py`: `cargo test --workspace`, failures retried alone
  and named) and `rust-differentials` (needs a built app's interpreter; set `EARENDEL_APP_PYTHON`
  or have `output/dist-*/Earendel.app`). One crate: `cd host && cargo test -p <crate>`. Use the
  default TMPDIR for cargo tests (gpg socket path limit, STATE "Open problems").
- **Interface rule continues.** The three interfaces of the 2026-10-26 founder decision (job
  result/transcript shape, tool names/schemas, Ollama request bodies) now change in Rust, with a
  differential or golden updated in the same commit.
- **Bench.** `bench/run.py` drives the app's host; after the switch its results are Rust-host
  results. S6 (Medium, 5 tasks) runs after the switch under the S2 rule.

## 7. AGENTS.md changes the switch needs (patch, not applied)

Apply in the switch commit (step 4/5), after the merge:

Applies cleanly to the merged tree with `git apply` (checked 2026-10-26). The `check.sh` part
makes a missing `cargo` a failure instead of a silent skip, since after the switch the Rust host
is the product.

```diff
--- a/AGENTS.md
+++ b/AGENTS.md
@@ -1,10 +1,13 @@
 # Earendel — operating manual for any AI working on this project
 
 Earendel is a local, offline-first macOS workshop. Its assistant, **Arc**, runs open-weight
-models through Ollama on the founder's Mac. The one-year goal (by 2027-10) is a companion
-that completes software, systems/kernel, neural-network and hardware-interface tasks
-**offline**, with results verified by real builds, tests and simulators.
+models through Ollama on the founder's Mac. Since 0.3.0 its host (task module, developer job,
+tools, acceptance, review) is the Rust binary `earendel-host` built from `host/`; the Python host
+in `scripts/` is kept frozen as the rollback (`EARENDEL_HOST=python`).
 
+The one-year goal (by 2027-10) is a companion that completes software, systems/kernel,
+neural-network and hardware-interface tasks **offline**, with results verified by real builds, tests and simulators.
+
 This manual exists so that every session — by Claude, Codex or any other AI — leaves
 Earendel measurably better **without asking the founder to decide in between**. The
 founder states direction and judges outputs; ROADMAP.md, docs/LEARNINGS.md and the Arc
@@ -22,7 +25,8 @@
    and `curl -s localhost:11434/api/ps`. Another session's inference run means: do
    non-inference work, or wait for it in the background — never run two model jobs at once,
    because timings and memory become meaningless.
-5. Run `scripts/check.sh`. If it is red on `main`, making it green is your task.
+5. Run `scripts/check.sh` (Python, Node and the Rust host). If it is red on `main`, making it
+   green is your task.
 
 ## 2. Choosing what to do (never idle)
 
@@ -134,15 +138,19 @@
 | [docs/architecture.md](docs/architecture.md) | How Earendel works: components, ports, the developer job |
 | [docs/prompts/](docs/prompts/) | Session prompts: `continue.md` plus one per milestone |
 | [bench/](bench/) | Arc Bench: tasks, hidden verifiers, results |
-| `scripts/` | Product code (task module, developer jobs, setup) and build/release scripts |
+| `host/` | Rust host (cargo workspace): `earendel-host` serves 47321, `earendel-migrate` runs data migrations; tests via `cargo test --workspace` (in `check.sh`) |
+| `scripts/` | Setup, build/release scripts, and the **frozen** Python host (`task_loop.py` and its modules): rollback only, change only for security or rollback fixes, with a message to the Rust lead |
+| [docs/rust-migration/](docs/rust-migration/) | How the host was ported: state, syncs, test classes, parity evidence |
+| [docs/releases/rust-switch-runbook.md](docs/releases/rust-switch-runbook.md) | Switch and rollback procedure |
 | `packaging/` | Native macOS app (Swift) and web loader |
-| `tests/` | Test suite (`scripts/check.sh` runs all of it) |
+| `tests/` | Test suite (`scripts/check.sh` runs all of it); `tests/rust_port/` holds the differentials and shims that run the Python tests against Rust |
 | [docs/releases/](docs/releases/) | Release notes per version |
 | [docs/archive/](docs/archive/) | Superseded process and evidence, read-only history |
 
 ## 9. Runtime facts
 
-- Ollama is native at `127.0.0.1:11434`; task module `47321`; Open WebUI `47322` (Docker);
+- Ollama is native at `127.0.0.1:11434`; task module `47321` (`earendel-host`, Rust; `open --env
+  EARENDEL_HOST=python Earendel.app` brings back `task_loop.py` for one launch); Open WebUI `47322` (Docker);
   Postgres, Qdrant and SearXNG run in Docker and hold real user data.
 - Models: Light `qwen3.5:9b` and Medium `qwen3.8:27b` as GGUF q4_K_M (MLX builds of these
   crash or stall on M1/M2, see LEARNINGS); Heavy `qwen3.6:35b-coding` as GGUF q4_K_M from the
@@ -151,4 +159,9 @@
 - Development Mac: MacBook Pro M2 Max, 64 GB, macOS 27. Signing identity
   `Developer ID Application: Giuseppe Albrizio (G82L8GHKMW)`, notary profile `aegis-notary`.
 - Release: `bash scripts/build-mac-app.sh` then `bash scripts/notarize-mac-app.sh <dist-dir>`
-  (use `EARENDEL_DIST_DIR` for a fresh output directory).
+  (use `EARENDEL_DIST_DIR` for a fresh output directory). The build compiles the Rust host with
+  `cargo build --release --locked` (or takes it from `EARENDEL_HOST_BIN_DIR`) and signs
+  `earendel-host` and `earendel-migrate` with hardened runtime.
+- Checks need Rust (`cargo`), Python ≥ 3.11 and Node ≥ 22; `check.sh` fails if `cargo` is missing.
+  `rust-differentials` needs a built app's interpreter (`output/dist-*/Earendel.app` or
+  `EARENDEL_APP_PYTHON`); without it the line says SKIP, which is not a pass on switch or release day.
--- a/scripts/check.sh
+++ b/scripts/check.sh
@@ -60,9 +60,11 @@
 if command -v rustc >/dev/null 2>&1; then
   run rust-sdk "$LOG_DIR" bash -c "rustc --edition=2021 --test -o sdk-tests '$PWD/scripts/developer-support/earendel_macos.rs' && ./sdk-tests"
 fi
-# Rust host (branch rust/migration): the workspace's tests, then the fast differentials under the
-# interpreter the app ships (D6), when a built app is found. EARENDEL_APP_PYTHON overrides it.
-if [ -f host/Cargo.toml ] && command -v cargo >/dev/null 2>&1; then
+# Rust host (the app's task module since 0.3.0): the workspace's tests, then the fast differentials
+# under the interpreter the app ships (D6), when a built app is found. EARENDEL_APP_PYTHON overrides it.
+if [ -f host/Cargo.toml ] && ! command -v cargo >/dev/null 2>&1; then
+  echo "FAIL  rust-host  (cargo not found: the app's host cannot be tested)"; FAILED=1
+elif [ -f host/Cargo.toml ]; then
   # Failures of the parallel run are retried alone and named (tests/rust_port/cargo_tests.py).
   run rust-host . "$PYTHON" -B tests/rust_port/cargo_tests.py
   APP_PYTHON="${EARENDEL_APP_PYTHON:-}"
```

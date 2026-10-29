# Earendel 0.3.0 — the host runs in Rust (2026-10-29)

Status: 0.3.0 signed and notarized, `/Users/user/Repos/Formray/earendel/output/dist-0.3.0/Earendel-0.3.0.zip` SHA-256
`835101eb22000a4b284a8937874a4dc7bd5d80ad65a49a2e3ffdf12e17113ec1`. Applications is not replaced: the founder copies the app.

## What changed

Earendel's engine (the task module on 127.0.0.1:47321, the developer job, its tools, the
acceptance step and the review) is now `earendel-host`, a Rust program built from `host/`.
It serves the same routes on the same data as the Python host did. The app ships it signed
inside `Contents/Resources`, next to `earendel-migrate`, the data migration runner.

The Python host is still in the bundle, unchanged, as the rollback.

For the person nothing should look different, except a faster start (first answer in tens of
milliseconds, about 10 MiB of memory at rest against about 45 MiB).

## How the switch was decided

Founder decision 2026-10-26: switch when the Rust host does what the Python host does, measured on
the same commit; go given on 2026-10-29 ("Sì, procedi").

| Item | Result |
|---|---|
| S1 tests | rust/migration `dd79c4e4`: **1,276 of 1,415 = 90.2 %** under the rule recorded on 10-26 (rows proven by named native Rust tests count). The same run without credit for natively proven rows that fail with the Python ports: 1,244 = 87.9 %. Strict, green with Rust reached in one run: 1,150 = 81.3 %. Evidence: [rust-switch-rehearsal/s1-2026-10-29/](rust-switch-rehearsal/s1-2026-10-29/README.md) |
| S2 bench parity, Heavy | 15 tasks, both hosts on the same commit and model: Rust 10 PASS, Python 8; replay differential 0 |
| S3 review benchmark | Python–Rust disagreement 0.147, below Python's own repeat disagreement 0.258; same score |
| S4 native app | 25 chat rows on rc3/rc4 (`output/S4-registro.md`); every failure was repeated on the Python host and fails the same way, so none is caused by Rust (founder's rule) |
| S5 safety | sandbox at least as strict, no open high findings, test isolation, rollback flag |

The 46 tests that pass on Python and fail with the ports are white-box and fault-injection tests
that patch Python internals the Rust code never meets (proven by native Rust tests instead), plus the
12 subagent tests below.

## Not in Rust yet

- **Subagents** (`developer_subagent`, delegation to a fresh context): Python only; with the Rust
  host the job cannot delegate (`'Job' (Rust) cannot set attribute 'delegate'`). Off by default.
- **Docker backend** for project commands: Python only. Off by default.

## Rollback

1. Quit Earendel. The host keeps running after quit; that is expected.
2. `open --env EARENDEL_HOST=python /Applications/Earendel.app`
3. Check: `lsof -nP -iTCP:47321 -sTCP:LISTEN` names `python3` (task_loop.py), not `earendel-host`;
   the chat answers and Progetti lists the same projects.

The flag lasts for that launch only; the next normal launch returns to Rust. Tested by
`tests/test_host_selection.py` and by `tests/rust_port/app/isolated_check.py` on this build.
Full procedure: [rust-switch-runbook.md](rust-switch-runbook.md) §4.

## Build record

| Item | Value |
|---|---|
| Commits | merge `2d49fa64` (main `897c7f9e` + rust/migration `dd79c4e4`, rust-bugfixes and the 0.3.1 branches excluded), version and evidence up to the build commit `7c3bded5` |
| check.sh | green on `d552fd0f`, isolated HOME, 7 min 50 s at nice 19: Python 1,406 + 33, Node 6, rust-sdk, rust-host 578, rust-differentials ([log](rust-switch-rehearsal/switch-0.3.0/check.log)); the founder's `RuntimeDiagnostics/events.jsonl` unchanged (4,485 lines, same newest event and SHA-256) |
| App | `/Users/user/Repos/Formray/earendel/output/dist-0.3.0/Earendel.app` (zip `Earendel-0.3.0.zip`, SHA-256 `835101eb22000a4b284a8937874a4dc7bd5d80ad65a49a2e3ffdf12e17113ec1`) |
| Signing | `codesign --verify --deep --strict` valid; `earendel-host` and `earendel-migrate` Developer ID Application: Giuseppe Albrizio (G82L8GHKMW), hardened runtime, timestamped |
| Notarization | Accepted, id `706b5305-cf9d-4e6a-a57a-4689fdde7775`; stapled; spctl: accepted, source=Notarized Developer ID |
| Isolated checks (no model) | `isolated_check.py` 10/10 (first answer 28 ms, RSS 9.5 MiB, restart keeps data, rollback to Python and back); `leak_check.py` 3/3 verified jobs; `example_value_check.py` both cases ran once ([log](rust-switch-rehearsal/switch-0.3.0/build-checks.log)) |

## For sessions working on Earendel

Host code lives in `host/` (Rust). `scripts/task_loop.py` and the Python modules it imports are
frozen as the rollback: change them only for a security fix or to keep the rollback working, with a
message to the Rust lead. See AGENTS.md and the runbook §6.

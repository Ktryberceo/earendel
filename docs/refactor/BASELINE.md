# Baseline of the Rust host, 2026-11-26

Measured on `ai/fix-collaudo-f728` at `8f48d06b` (the build that goes to users on 2026-11-27), before
any refactoring. The plan that follows from it is [PLAN.md](PLAN.md). The counts are re-measured after R0
at the end of this file.

## How it was counted

- **Lines**: every `.rs` file under `host/crates`, newline count.
- **Test lines**: whole files that are tests (under `tests/`, named `tests.rs`, `*_tests.rs` or included only by
  `#[cfg(test)] mod x;`), plus the `#[cfg(test)]` and `#[test]` blocks inside other files. The brief's 37,800
  probably counted only `tests/` directories and `*_tests.rs` files. This count is 60,608.
- **Comment lines**: lines holding only a comment (`//`, `///`, `//!`, `/* */`).
- **fns**: `fn name` tokens; **Value**: the token `Value` in code; **structs/enums**: their definitions;
  **py**: calls into the compatibility layer (`py::`, `pyv::`, `pyobj::`, `pyre!`). Comments and string
  literals are blanked out first.
- **Branches** of a function: `if`, `while`, `for`, `loop`, `=>` (match arms), `&&`, `||` and `?` in its body.

The counter is [tools/count.py](tools/count.py): `python3 docs/refactor/tools/count.py host/crates --top 15`.
It blanks comments, strings and raw strings, then counts the tokens. [tools/nmscan.py](tools/nmscan.py)
reads a linker symbol list, and [tools/orphans.py](tools/orphans.py) lists pub items no other file names.

## Per crate, before

| crate | files | lines | test | comment | fns | Value | structs | enums | py |
|---|---|---|---|---|---|---|---|---|---|
| host | 125 | 65,875 | 20,785 | 6,183 | 4,135 | 4,045 | 322 | 47 | 951 |
| job | 43 | 34,073 | 9,193 | 2,943 | 1,999 | 3,252 | 141 | 15 | 1,872 |
| engine | 54 | 22,761 | 9,673 | 2,749 | 1,164 | 585 | 120 | 17 | 0 |
| sandbox | 44 | 21,102 | 8,423 | 1,898 | 897 | 304 | 80 | 22 | 11 |
| core | 27 | 17,266 | 2,950 | 1,333 | 1,006 | 1,198 | 43 | 18 | 387 |
| setup | 24 | 10,709 | 3,003 | 721 | 556 | 34 | 34 | 11 | 174 |
| verify | 22 | 9,225 | 1,102 | 532 | 583 | 69 | 37 | 2 | 10 |
| data | 18 | 5,224 | 2,017 | 389 | 315 | 92 | 23 | 6 | 6 |
| pycompat | 10 | 4,954 | 591 | 308 | 253 | 20 | 14 | 13 | 1 |
| web | 9 | 2,463 | 764 | 164 | 140 | 14 | 17 | 5 | 0 |
| tables | 4 | 2,453 | 714 | 135 | 105 | 53 | 11 | 2 | 0 |
| documents | 8 | 2,093 | 481 | 137 | 104 | 5 | 8 | 1 | 0 |
| i18n | 3 | 1,478 | 572 | 81 | 32 | 0 | 3 | 0 | 0 |
| media | 3 | 1,009 | 340 | 89 | 55 | 15 | 8 | 2 | 0 |
| bridge | 1 | 140 | 0 | 14 | 5 | 13 | 0 | 0 | 0 |
| **total** | 395 | 200,825 | 60,608 | 17,676 | 11,349 | 9,699 | 861 | 161 | 3,412 |

The brief's numbers were 9,720 `Value`, 852 structs and 3,444 pycompat calls. The small differences come
from blanking comments and strings here.

Other facts the plan relies on:
- `job/src/tool_loop.rs` builds 61 refusal results by hand (`("reason", s("…"))`). Across `job`, `host`,
  `sandbox` and `core` there are 138 distinct `"reason"` strings.
- The job contract is a `Value` read by string key at 105 or more sites. The most read keys are `skill_id` 14,
  `runtime` 12, `request` 9, `skill_error` 8, `needs_migration` 8, `needs_launch` 7 and `source_readonly` 6.
- Check profiles are bare strings: `"shell_test"` appears in 7 non-test places across `job` and `sandbox`.
  `developer_jobs::test_evidence` matches them with a `_ => None` arm.
- `Job::st()` hands out a `std::sync::MutexGuard`. It is called 110 times in `tool_loop.rs`, 53 in
  `developer_job.rs`, 21 in `plan_engine.rs` and 15 in `review_v2_job.rs`.
- There are four copies of Python truthiness: `job::jobs_py::truthy`, `core::py::truthy`,
  `core::rea_contract::truthy` and `core::skill_usage` `Py::truthy`. The most called pycompat helpers are
  `py::truthy` 429, `py::str_of` 276, `py::set` 140 and `py::eq` 104.

## Largest files and the functions with the most branches

| file | lines |
|---|---|
| job/src/tool_loop.rs | 5,049 |
| job/src/job_tests.rs | 3,709 |
| engine/src/facade.rs | 3,236 |
| core/src/rea_contract.rs | 2,672 |
| engine/tests/facade.rs | 2,596 |
| verify/src/html_entities.rs | 2,404 (a data table) |
| job/src/rea_job.rs | 2,310 |
| host/src/developer_runtime.rs | 2,160 |
| host/src/task_loop/tests.rs | 2,023 |
| host/src/chat_agent.rs | 2,020 |

| # | function | where | branches | lines |
|---|---|---|---|---|
| 1 | `route` | host/src/task_loop/handle.rs:591 | 310 | 579 |
| 2 | `admit` | host/src/developer_runtime/owned.rs:822 | 224 | 381 |
| 3 | `run_owned_body` | host/src/developer_runtime/owned.rs:321 | 179 | 267 |
| 4 | `execute` | verify/src/backend.rs:667 | 177 | 264 |
| 5 | `project` | core/src/rea_contract.rs:972 | 158 | 286 |
| 6 | `context` | job/src/plan_context.rs:82 | 155 | 436 |
| 7 | `dispatch` | job/src/jobs_bridge.rs:1019 | 141 | 181 (removed in R0) |
| 8 | `call_tool_for_helper` | job/src/tool_loop.rs:1938 | 130 | 335 |
| 9 | `review_steps` | job/src/developer_review_v2.rs:636 | 127 | 298 |
| 10 | `complete_local` | engine/src/facade.rs:1729 | 122 | 366 |

The next five are `replay` (owned.rs:1220, 121), `call` (earendel-sandbox-helper, 118, removed in R0),
`run_owned` (rea_job.rs:2027, 114), `run_turn` (chat_commands.rs:698, 113) and `run_turns`
(tool_loop.rs:4325, 107).

## Build and test time

The Mac was saturated by five other sessions: load average 170 to 250 during the builds, 71 falling
to 39 during the tests. Every build ran under `nice -n 15` with `-j 4`. Read these times as an upper
bound, and compare counts rather than seconds.

| what | time |
|---|---|
| clean `cargo build` (dev) of the six shipped binaries, new target folder | 6 min 10 s wall, 763 s user (load 170–250) |
| clean `cargo check --workspace --all-targets` (separate target folder) | 6 min 04 s |
| `cargo test --release --workspace` via `tests/rust_port/cargo_tests.py`, isolated HOME as in `check.sh`: release build | 12 min 47 s |
| the same: build plus run | 19 min 10 s, **1,862 passed, 0 failed, 16 ignored**, no test retried alone |

The first build timed only the shipped binaries, not the whole workspace.

## What is dead: proof

The shipped binaries are the ones `scripts/build-mac-app.sh` copies into the app: `earendel-host`
(built as a binary of `earendel-verify`), `earendel-migrate`, `earendel-engine`, `earendel-setup`,
`earendel-documents`, plus `earendel-tts`, which `bundle-voice.sh` ships.

1. **Linker map.** All six were built in debug, which means opt-level 0, no inlining and `-dead_strip`.
   `nm -U | c++filt` of all six gave 473,181 symbols. A module none of whose paths occur in any symbol is
   unreachable from `main`. This was a lead, not the proof: files that only hold `impl` blocks for types
   defined elsewhere show up under the type's path, so they were rechecked against
   `Type::method`. These modules had no symbol, test modules apart: `verify::bridge`, the three
   `bridge_impl` modules of `host`, `developer_sessions::bridge`, `developer_agents::bridge`,
   `rea_adapter::py`, `rea_job::py`, `core::{bridge, modules, objects, unicode_probe}`, `host::bridge`,
   `job::check_digits`, `verify::delivery`, `developer_agents::fs`, `developer_runtime::webui`,
   `host::language`, `data::{sqlite_build, hooks}` and `developer_acceptance`. The data tables
   `html_entities` and `mime_defaults` had none either, because constants leave no symbol.
2. **Deletion.** Each removal was made on a scratch worktree. `cargo check --workspace --all-targets`
   (tests included) had to stay green with no warning before the commit. Private items that became
   unused were removed until rustc reported none. Pub items that became unreferenced were found by
   name, removed, and the check rerun. Removing a module whose deletion broke the build was undone.
   The four that broke it: `developer_agents::fs` (73 errors), `developer_runtime::webui` (11),
   `host::language` (56) and `developer_acceptance` (5). They are used. `data::hooks` is test fault
   injection for living tests.
3. **Users of the removed binaries.** No shipped binary, no Rust test (`CARGO_BIN_EXE_*` names only
   documents, host, migrate, setup and tts) and nothing `check.sh` runs starts
   `earendel-core-bridge`, `earendel-verify-bridge`, `earendel-data-bridge`,
   `earendel-workspace-helper`, `earendel-sandbox-helper` or `earendel-preview-helper`. Only the Python
   differentials under `tests/rust_port/` used them. Those are history since 2026-10-30 and are not run by
   `check.sh`. `tests/test_fast_differentials.py`, which `check.sh` runs, tests the script's timeout with
   stand-in scripts and never starts a bridge.

### Not dead (the brief's list, checked)

| module | why it stays |
|---|---|
| `developer_review_v2.rs`, `review_v2_job.rs` | wired: the app's job is `Kind { tool_loop: true, review_v2: true }` (`host/src/developer_runtime/jobs.rs:42`). Removing them is a behaviour change (PLAN R7) |
| `developer_checker.rs` | writes the delivery headline and the facts lines (`developer_runtime.rs:666, 1001, 1060`) |
| `developer_acceptance.rs` | 13 lines of interpreters and suffixes other modules use |
| `plan_engine.rs` | the app runs it for migrations and read-only sources (`developer_runtime.rs:1959`, `job_choice`) |
| `developer_skill_learning.rs` | live: since 2026-11-25 the person's reaction queues a job (`lessons.rs:1054`). The brief's «queues only verified jobs» is out of date |
| `jobs_bridge.rs` | half live: `NativeChat`, `NativePlan`, `NativeTransport`, the error stash and the preferences file (R0 removed the other half) |
| `earendel-job-runner` | the bench runner (`tests/rust_port/bench/run_rust.py`). The bench is how milestones are measured |
| `earendel-tables-check` | started by `tests/test_big_tables_end_to_end.py`, which `check.sh` runs |
| `rea_*` | a feature. Founder decision (PLAN.md) |

### Dead-looking code left for later (needs reasoning, not only the compiler)

The Python-callback types are still referenced by live code. Their branches are never taken in the
app, but the compiler cannot prove that, so they belong to R5, not R0:
- `core::rpc` (`PyObject`, `PyErr`);
- `job::pyshared`'s handle-backed types;
- `developer_review_v2::PyValidator`;
- `resident_model::io`'s handle lookups;
- `pycompat::isolation::bridge_mode`.

`host/src/task_loop/rea_env.rs` has 21 of its 81 functions without a symbol.

## After R0 (same method, same commit base plus the R0 commits)

| crate | files | lines | test | comment | fns | Value | structs | enums | py |
|---|---|---|---|---|---|---|---|---|---|
| host | 118 | 63,454 | 20,759 | 6,030 | 3,927 | 3,572 | 305 | 46 | 913 |
| job | 40 | 31,445 | 8,966 | 2,815 | 1,762 | 2,767 | 121 | 15 | 1,727 |
| engine | 54 | 22,759 | 9,673 | 2,748 | 1,164 | 585 | 120 | 17 | 0 |
| sandbox | 43 | 19,916 | 8,294 | 1,817 | 853 | 221 | 76 | 22 | 11 |
| core | 23 | 15,840 | 2,879 | 1,268 | 910 | 985 | 40 | 18 | 360 |
| setup | 24 | 10,709 | 3,003 | 721 | 556 | 34 | 34 | 11 | 174 |
| verify | 19 | 8,152 | 1,085 | 462 | 474 | 17 | 26 | 2 | 7 |
| data | 16 | 5,061 | 2,017 | 379 | 307 | 92 | 23 | 6 | 6 |
| pycompat | 10 | 4,954 | 591 | 308 | 253 | 20 | 14 | 13 | 1 |
| web, tables, documents, i18n, media | 27 | 9,496 | 2,871 | 606 | 436 | 87 | 47 | 10 | 0 |
| **total** | 374 | 191,786 | 60,138 | 17,154 | 10,642 | 8,380 | 806 | 160 | 3,199 |

The deltas: **−9,039 lines** (git: 9,112 deleted, 30 added; the difference is the line counting),
−707 functions, −1,319 `Value` uses and −213 pycompat calls. Test lines went down by 470: the tests of
removed modules, and two bridge-only assertions.

Tests after R0, the same isolated `cargo test --release --workspace` as the baseline: **1,848 passed,
0 failed, none retried** (490 s at load 24, the build already warm). The six shipped binaries build.
The 14 tests that went are below. Thirteen tested only removed code. One was a mistake: it tested
code that stays, and was restored in `f53a24f3`, which makes 1,849.

| test | what it tested |
|---|---|
| `check_digits::tests::*` (3) | the removed `check_digits` |
| `delivery::tests::normalization` | the removed `verify::delivery` |
| `objects::tests::dropping_an_object_that_drops_another_does_not_deadlock` | the removed `core::objects` |
| `skill_candidates::tests::folded_description_is_one_line` | `parse_skill`, reachable only from the removed `import_skill` |
| `isolation_guards::developer_projects_import_destination` | a path guard that ran only inside the bridge |
| `copied_data_calls_refuse_busy_while_a_stage_holds_the_workspace` (3 copies: sandbox, workspace and data helpers) | the helper binary's own locking around a workspace |
| `jobs_bridge::attribute_tests::{review_attempt_set_from_python…, string_sets_arrive…, test_review_model_and_thinking…}` | the bridge's decoding of Python arguments |
| `jobs_bridge::attribute_tests::test_a_link_or_a_damaged_file_is_never_used` | **living** `read_preferences`/`write_preferences`: removed by mistake, restored in `f53a24f3` |


# Baseline of the Rust host, 2026-11-26

Measured on `ai/fix-collaudo-f728` at `8f48d06b` (the night's base for the build that goes to users on
2026-11-27), before any refactoring. The plan that follows from it is [PLAN.md](PLAN.md). R0 was then
rebased onto that branch's `6a5fa7a0`, which holds the night's fixes. The counts at the end of this
file compare `7d44c761` with the R0 tip rebased onto it; `6a5fa7a0` only adds one i18n commit on top.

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
- `job/src/tool_loop.rs` builds 58 refusal results by hand (`("reason", s("…"))`). Across `job`, `host`,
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
   Four deletions broke it:
   - `host::language` (56 errors): it re-exports `tr`/`trf!`, which leave no symbol of their own;
   - `developer_acceptance` (5): constants other modules use;
   - `developer_agents::fs` (73): used by `developer_agents`, the external-agents prototype;
   - `developer_runtime::webui` (11): referenced only by two of its own tests.

   `developer_agents` (Codex, OpenCode or Goose as the job's actor) has no symbol in the app apart
   from `proxy::py_int` and `SHELL_RULES`. Only the removed bridge started it. It is a feature, so
   it is listed for the founder (PLAN.md), not removed. `webui` was removed with its two tests.
   `data::sqlite_build` is checked by a living data test of the SQLite build flags, and `data::hooks`
   is test fault injection for living tests.
4. **The final series.** R0 is 63 commits, one module each, from `refactor(host): remove the Python-parity crate…`
   to `refactor(host): remove developer_runtime::webui…`.
   Every commit passed `cargo check --workspace --all-targets` with no warning when it was made on
   `8f48d06b`. After the rebase onto `7d44c761`, the R0 tip and the final tip passed again. No string
   literal changed: a tokenizer comparison of all 50 modified files, `7d44c761` against the R0 tip ([tools/litcheck.py](tools/litcheck.py)) found no new or changed literal.
   As a control, it does flag the literals of a restored test.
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
| `developer_agents` (with `fs`, `proxy`) | the external-agents prototype: unreachable in the app since the bridge went, about 2,260 lines. A feature, so it needs a founder decision (PLAN.md) |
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

`host/src/task_loop/rea_env.rs` has 21 of its 81 functions without a symbol. The per-function
section of the linker scan was read too. It lists modules with half their function names missing,
but those are mostly test functions, trait methods and inlined code, so it gives leads, not dead code.

## After R0, rebased onto `7d44c761`

R0 is measured against the branch it now sits on, so both tables below come from the same method on
clean exports of each commit.

Before (`7d44c761`, the night's fixes merged):

| crate | files | lines | test | comment | fns | value | structs | enums | py |
|---|---|---|---|---|---|---|---|---|---|
| host | 126 | 66,591 | 21,311 | 6,253 | 4,152 | 4,071 | 326 | 47 | 958 |
| job | 43 | 34,579 | 9,478 | 3,032 | 2,019 | 3,281 | 142 | 15 | 1,886 |
| engine | 54 | 23,281 | 9,993 | 2,852 | 1,191 | 587 | 120 | 17 | 0 |
| sandbox | 44 | 21,516 | 8,583 | 1,975 | 905 | 306 | 80 | 22 | 11 |
| core | 27 | 17,355 | 2,950 | 1,361 | 1,009 | 1,198 | 43 | 18 | 396 |
| setup | 24 | 10,926 | 3,096 | 749 | 572 | 34 | 34 | 11 | 174 |
| verify | 22 | 9,225 | 1,102 | 532 | 583 | 69 | 37 | 2 | 10 |
| data | 18 | 5,224 | 2,017 | 389 | 315 | 92 | 23 | 6 | 6 |
| pycompat | 10 | 4,954 | 591 | 308 | 253 | 20 | 14 | 13 | 1 |
| web | 9 | 2,463 | 764 | 164 | 140 | 14 | 17 | 5 | 0 |
| tables | 4 | 2,453 | 714 | 135 | 105 | 53 | 11 | 2 | 0 |
| documents | 8 | 2,093 | 481 | 137 | 104 | 5 | 8 | 1 | 0 |
| i18n | 3 | 1,568 | 607 | 87 | 32 | 0 | 3 | 0 | 0 |
| media | 3 | 1,009 | 340 | 89 | 55 | 15 | 8 | 2 | 0 |
| bridge | 1 | 140 | 0 | 14 | 5 | 13 | 0 | 0 | 0 |
| **total** | 396 | 203,377 | 62,027 | 18,077 | 11,440 | 9,758 | 866 | 161 | 3,442 |

After (the R0 tip, `refactor(host): remove developer_runtime::webui…`):

| crate | files | lines | test | comment | fns | value | structs | enums | py |
|---|---|---|---|---|---|---|---|---|---|
| host | 118 | 63,736 | 21,209 | 6,074 | 3,921 | 3,594 | 307 | 44 | 918 |
| job | 40 | 31,983 | 9,306 | 2,907 | 1,783 | 2,796 | 122 | 15 | 1,741 |
| engine | 54 | 23,279 | 9,993 | 2,851 | 1,191 | 587 | 120 | 17 | 0 |
| sandbox | 43 | 20,330 | 8,454 | 1,894 | 861 | 223 | 76 | 22 | 11 |
| core | 23 | 15,929 | 2,879 | 1,296 | 913 | 985 | 40 | 18 | 369 |
| setup | 24 | 10,926 | 3,096 | 749 | 572 | 34 | 34 | 11 | 174 |
| verify | 19 | 8,152 | 1,085 | 462 | 474 | 17 | 26 | 2 | 7 |
| data | 16 | 5,061 | 2,017 | 379 | 307 | 92 | 23 | 6 | 6 |
| pycompat | 10 | 4,954 | 591 | 308 | 253 | 20 | 14 | 13 | 1 |
| web | 9 | 2,463 | 764 | 164 | 140 | 14 | 17 | 5 | 0 |
| tables | 4 | 2,453 | 714 | 135 | 105 | 53 | 11 | 2 | 0 |
| documents | 8 | 2,093 | 481 | 137 | 104 | 5 | 8 | 1 | 0 |
| i18n | 3 | 1,568 | 607 | 87 | 32 | 0 | 3 | 0 | 0 |
| media | 3 | 1,009 | 340 | 89 | 55 | 15 | 8 | 2 | 0 |
| **total** | 374 | 193,936 | 61,536 | 17,532 | 10,711 | 8,435 | 809 | 158 | 3,227 |

The deltas are **−9,441 lines** (git: 9,515 deleted, 31 added), −729 functions, −1,323 `Value` uses
and −215 pycompat calls.

Tests after R0, the same isolated `cargo test --release --workspace` as the baseline, on the first
build of the series (on `8f48d06b`): **1,848 passed, 0 failed, none retried** (490 s at load 24, the
build already warm). The six shipped binaries build. The run on the rebased tip is in the session's
report. 14 tests disappeared from that run. Thirteen tested only removed code. One was a mistake, and
the final series keeps it.

| test | what it tested |
|---|---|
| `check_digits::tests::*` (3) | the removed `check_digits` |
| `delivery::tests::normalization` | the removed `verify::delivery` |
| `objects::tests::dropping_an_object_that_drops_another_does_not_deadlock` | the removed `core::objects` |
| `skill_candidates::tests::folded_description_is_one_line` | `parse_skill`, reachable only from the removed `import_skill` |
| `isolation_guards::developer_projects_import_destination` | a path guard that ran only inside the bridge |
| `copied_data_calls_refuse_busy_while_a_stage_holds_the_workspace` (3 copies: sandbox, workspace and data helpers) | the helper binary's own locking around a workspace |
| `jobs_bridge::attribute_tests::{review_attempt_set_from_python…, string_sets_arrive…, test_review_model_and_thinking…}` | the bridge's decoding of Python arguments |
| `jobs_bridge::attribute_tests::test_a_link_or_a_damaged_file_is_never_used` | **living** `read_preferences`/`write_preferences`: removed by mistake in the first build, **kept** in the final series (now `jobs_bridge::tests`) |

The `webui` removal, added later, takes two more tests with it:
`requests_are_encoded_as_the_task_loop_encodes_them` and `replies_are_read_sized_chunked_or_until_close`.

## Reader refusals — 2026-12-01

Checked against main at `b80ce6b3f`. The R0 integration is `104bae492`. Of the 23 paths
deleted under host/crates between `49a7cc812^` and `a9095855e`, 22 are absent. Five of the
six parity binaries are gone. The sixth, `earendel-sandbox-helper`, was kept explicitly in
`ac3a72c35`: the Rust integration tests in `ported_check_identity.rs` and `ported_workspace_a.rs`
invoke it through Cargo. The release script does not copy it. The original R0 measurement above
describes its own branch. R1's file/run commits `c7c628bc7` and `ee483e314` and the test commit
`cbbbd9cc5` also reached main.

The worktree changes the refusal **representation** in view_image, read_media and query_table.
The check conditions, details, retries, counters and success paths are preserved.

| Measurement | Main | Reader change |
| --- | ---: | ---: |
| Typed reason rows | 27 | 33 |
| Refusal sites using a literal in the three readers | 12 | 0 |
| Definitions of their ordered JSON shape | 3 | 1 |
| Lines in refusals.rs + tool_loop.rs, including inline tests | 7,614 | 7,585 |
| Lines including job_tests.rs | 15,944 | 15,924 |
| Value tokens / fn tokens / pycompat calls in those three files (tools/count.py) | 921 / 632 / 905 | 922 / 633 / 905 |

The reference bytes for one real call per reader were pinned on the old implementation.
Replacing the 12 typed calls mechanically with their original reason literals and restoring the
three identical builders reproduces tool_loop.rs byte for byte. The original table's stable names
and their order remain covered by its golden test.

R1 remains open: tool_loop.rs still has 33 direct string-literal reason pairs (28 distinct strings),
including job history entries. Propagated errors, conditional reasons and helper calls are outside
that count. Questions, connectors, plan/finish and the remaining run guards still need review,
along with tests for repetition bounds and actionable exits. No inference benchmark was run here.

Local evidence on this branch: the three reader tests (CSV card and totals, WAV transcript
with a local test endpoint, image tool with a test vision provider) and the two refusal tests
passed before and after. On the changed code, 468 of the 470 tests in
`cargo test --locked --offline --release -p earendel-job --lib -- --test-threads=1` passed
with an isolated home and target directory; two were marked ignored in the source. The six cases in `test_bundle_modules` passed.
The full `scripts/check.sh`, affected benchmark and live chat comparison remain integration gates.

## Person-question refusals — 2026-12-01

Baseline `701f7d43c`, golden test `d37570b52`. The table grows from 33 to 38 reasons.
The question limit and invalid question use typed reasons directly. Option validation supplies
the other three (type, count, length). The public options parser retains its string error API.
The existing unknown-tool result when the host has no question gate is outside this change.

The same job test serializes seven refusals against fixed JSON bytes on both revisions:
invalid option count, mixed option types, an 81-character option, an empty and a 501-character
question, then a valid and an empty question after the quota. It checks that only three cards
reach the simulated person, alongside the existing choice, free-text and delegated answers.

Verified on `6c9994fea`: seven byte comparisons passed, and the isolated job library suite finished with 468 passed, zero failed and two already ignored.

## Roadmap inventory — 2026-12-01 at 7e44de315

| Stage | Verified evidence and work remaining |
| --- | --- |
| R0 | Main contains the removal; one sandbox helper still serves the ported integration tests (see above). |
| R1 | 38 typed reasons before the connector family. Tool results, control signals in job history and errors originating in other components need separate treatment. Live comparison pending. |
| R2 | Ten offered check profiles, three sandbox-internal profiles, plus job-level web, file, recipe and migration checks. Recipes can carry new names. |
| R3 | At least 19 job/host source files read contract fields directly. Unknown keys and key order cross journals and HTTP. |
| R4 | 263 lines contain self.st() in job/src. There are also job.st() calls, tests and external consumers in runtime_env.rs. |
| R5 | The tool loop and the host runtime (top-level module and owned.rs) have respectively 751, 286 and 339 py::/pyv::/pyobj:: occurrences. Tagged values, floats and stringification require semantic tests. |
| R6 | Six job files exceed 1,500 lines, including job_tests.rs. tool_loop.rs has 7,416 lines, host handle.rs 1,524, owned.rs 1,733. Split after concurrent edits to those regions settle. |
| R7 | ToolLoop carries review_v2, yet finish builds facts then calls deliver directly. The plan engine can still call review(). Calls that read existing reports and checker facts cannot be deleted on the strength of the flag alone. Live journal comparison pending. |
| R8 | The engine facade has 5,048 lines. The plan makes a split conditional on a change needing it. The model-slot qualification owns the live engine. |

Estimate for the complete implementation and tests: 3–6 person-weeks, not a measured duration.
R3 and R5 dominate uncertainty. The main chat owns the live comparisons, single build and final merge.

### R7 journal baseline from the archived November 26 app trial

Five archived jobs of `output/collaudo-02b1e52a/out/n*/.earendel/journal/*.jsonl`
identify the engine as `ToolLoopJobReviewV2`. Counting the `role` on each row with
`kind == "model"` gives 286 actor calls and zero reviewer calls. Counts by job are
80 (n1-bash), 23 (n2-pandas), 70 (n3-express), 80 (n4-pyproj), and 33 (n5-rust).
The final journal row records failure for n1 and delivery for n2–n5. The other
requests in the series have no project journal at this location. This measures
recorded calls on the earlier build. It cannot certify a new build or the Plan
engine. The Plan engine still calls review when its checks reach that step.

### R1 connector and helper checkpoint

The baseline test in `878bf37d6` exercises both connector tools with a non-object
argument, a denied write, and the ten-write budget. The same test passed after
`fc200ff11`, together with the person-question golden, both refusal-table tests
and the shipping tool-loop finish test. It uses an in-memory connector. Service
errors are forwarded, including their original fields. There are 106 stable
codes in the table (38 before this group), including fixed history stop reasons.
The enumeration alone does not demonstrate the retry policy of each tool.

At `6707acd51`, relative to `7e44de315`, the tool loop contains 29 calls to
`py::set` (154 before), 149 literal `dict(vec![` constructors (234 before),
and zero `s(&format!(` calls (36 before). These are source counts, not a latency
measurement. The full workspace and the same-model live series still gate integration.

### Local integration checkpoint after the connector work

The integration branch is `ai/r1-tool-tables`. The app qualification branch
`ai/delivery-final` at `d3b67b678` already contains the person-question commit
and its seven byte comparisons (`7e44de315` is the common ancestor). On December 1
the machine ran the app's model and multiple qualification builds simultaneously.
The additional private, single-job release builds and full check were stopped
when load average exceeded 600. Their incomplete runs provide no pass result.

| Stage | Branch evidence | Still open |
| --- | --- | --- |
| R1 | Five focused tests after the connector change passed; the job library passed 468 with 2 ignored. Actual quota progression and the default read-only refusal have additional tests in `8e08523e3`. | Run the additional tests on the combined head; other tool families still need per-refusal byte and recovery checks. |
| R2 | `522c8fc31`, `913c9b4c2`: fixed profiles, sandbox dispatch, runner evidence and opening instructions. Ten offered names retain their order across five schemas/fixtures. | Combined build and tests. Two host checks still compare profile names when composing delivery text. |
| R3 | `53e225e17`, `cca862082`: immutable contract inputs and preserved wire object. Preliminary comparison matched 130 reconstructed contracts; the archives lack full original wire objects. | Final comparison after the field-construction change, bench fixtures and workspace suite. |
| R4 | `467519bdb`, `a5effe460`: reproduced nested-state deadlock, 5.01 s. No remaining guard accessor in job/src. | Pass the regression and the job suite on the combined branch. |
| R5 | Direct writes on known objects, flat JSON constructors, owned formatted strings, in-place scalar normalization. | Dynamic and tagged values in the tool loop and the two host runtime modules. |
| R6 | Journal, runner, tool tests and job tests were split. Four of six job files originally above 1,500 lines are below the limit. | tool_loop.rs overlaps the live qualification. rea_job.rs contributes its own source hash to receipts. HTTP routing and admission are held for the coordinator. |
| R7 | 286 archived actor calls, zero recorded reviewer calls; the shipping tool-loop fixture delivers facts without calling either reviewer. | Live before/after texts; the supported Plan path can invoke a reviewer. |
| R8 | The roadmap makes this split conditional on a necessary engine change. | The engine is being qualified by the main chat; this branch leaves the facade in place. |

A non-mutating merge simulation against that qualification revision flags developer_job.rs,
static_delivery.rs, tool_loop.rs and job_tests.rs. The tests from the last file moved to
feature files in `1e357dfdb`. Reconcile the live fixes and their assertions when the
coordinator builds the combined candidate. Tests, the affected bench, live series and
the final merge are still required. No result has been appended to bench/results.jsonl.

### Private integration on the frozen December 1 candidate

Local merge `2cdd1ac75` combines candidate `8f9c89112` and refactor `d9cc6b5c3`.
Both sides' product tests survived the move into feature files (268 distinct
job fixture tests, including the three additions from qualification). The native
host is Rust. Open WebUI and its plug-ins remain Python, the Mac app remains
Swift, and Python in developer tools and the test harness is inventoried separately.

| Stage | Reproducible result and limits |
| --- | --- |
| R0 | Already on main at `104bae492`. |
| R1 | Exercised both choices on the tenth real connector write and the refusal on the eleventh. A malformed call consumes no write. Fourteen byte and recovery fixtures passed on `b80ce6b3f` and the refactored job. Four more fixtures passed on that baseline for pending questions, web status, prerequisite and failed restore. The reason table has 106 codes, including history events. |
| R2 | Profile dispatch and delivery checks share an enum. The integration keeps the candidate's ffprobe check as a synthetic profile, outside the offered tool list. |
| R3 | 130 contracts reconstructed from archived requests matched before/after byte for byte; SHA-256 `ea7ad02a56cbdd545479e35d4b09c5d4747b03b83dbc85778ae07491715d2ae0`. The original archives contain requests rather than full wire contracts. |
| R4 | A nested acquisition previously hung until the 5.01 s timeout. The regression detects both call sites in 0.05 s. The job no longer exposes the guard. |
| R5 | On input validation for a history of 1,000 messages each containing 1,024 bytes, the allocator recorded 1,615,713 bytes before and 15 after. Parity held on 2,640 input/error cases. For the tool loop and its extracted children, the count of explicitly qualified py/pyv/pyobj/jp calls fell from 751 to 514. The top-level host runtime has 285 (292 before); owned admission and children have 333 (342 before). These are lexical counts, including tests and excluding unqualified imports. Dynamic coercions remain. |
| R6 | HTTP route 320 to 28 branch tokens; 607 to 61 lines. Admission 386 to 56 body lines. The integrated tool loop is 1,456 lines. The remaining job file above 1,500 lines is `rea_job.rs` (2,370), explicitly outside the refactor in the plan and part of the receipt's source hash. |
| R7 | Removed three callback slots, two flags and nine unused fields. The supported Plan review and the user-visible facts remain. The archived ToolLoop evidence above covers five jobs. The central live series is still required. |
| R8 | Conditional split. The cloud-label change from the candidate affects the facade and is retained; the fix adds no dependency on a structural split. |

The combined workspace check, affected benchmark subset and live before/after
delivery comparison belong to the integration session. No bench outcome is
inferred from the deterministic job tests.

### Follow-up after private integration

The frozen integration received 816 passing Rust tests across the job library,
developer runtime, task loop, cloud gate, two simulated cloud engine cases and
the core contract. The job and runtime suites retain respectively two and one
previously ignored tests. The candidate uses the workspace gate and live series
owned by the central session.

The separate follow-up is based on `aad2d3972`. [R1 coverage](R1-COVERAGE.md)
maps 94 stable codes to ordered JSON, eleven to stateful or dynamic outcomes
and one to a defensive fallback without a normal producer. On `b80ce6b3f`,
31 strengthened entry point and state-transition tests passed after correcting
one mistaken fixture. Both revisions had emitted the same network-specific
`command_denied` response.

R5 measurements below count cumulative allocated bytes in isolated routines.
They do not measure app RSS or end-to-end inference time.

| Input | Before | After | Output comparison |
| --- | ---: | ---: | --- |
| Select six bytes beside four 256 KiB attachments | 1,051,378 | 6 | Same selected bytes; 30 legacy/native shapes also exercised |
| Encode 1,000 chat messages | 5,774,537 | 4,234,392 | 1,051,927 identical wire bytes; 220 cases covered tagged and malformed input |
| Build full and shortened assistant history for a 1 MiB write | 5,279,677 | 3,155,110 | 1,061,283 identical wire bytes; 72 combinations including malformed calls |
| Read a named boolean on a runtime object 10,000 times | 40,000 | 0 | 220 native/dynamic access comparisons |

[Runtime value contracts and remaining boundaries](host-runtime-values.md).

### R0–R8 status at the end of the follow-up

Scope frozen for qualification. The second batch on `ai/r6-followup` has common
base `aad2d3972` with the qualified candidate. Its last production commit is
`965d2383c`. Further integration and any change to the Mac trial package are
owned by the central session.

| Milestone | Implementation and outstanding evidence |
| --- | --- |
| R0 — finished on main | The historical cleanup is integrated at `104bae492`. |
| R1 — fixed replies covered, exit open | Ten writes followed by the first over-limit call are exercised for yes and no. All 106 registry rows are classified. Eleven stateful outcomes have field or transition checks and one fallback has no normal producer. The plan's universal per-row retry and byte criteria and its live comparison remain open. |
| R2 — implemented, integration gate open | One enum names 18 profiles, including the candidate's synthetic media check. Ten public tool names retain their order. The runner, evidence, brief and sandbox dispatch use the typed names. |
| R3 — ordered contract implemented, full migration open | Runtime and three immutable flags decode at construction. Other fields still read through the ordered wire representation and typed keys. Historical parity uses 130 regenerated contracts and 34 public bench request fixtures; the original wire objects were not archived. |
| R4 — implemented and locally verified | Zero `self.st()` in the job crate. The nested acquisition diagnostic names both locations, and the complete job library exercises the scoped access. |
| R5 — open | Explicit py/pyv/pyobj/jp prefixes in the tool loop and its children fell from 751 to 470; runtime 292 to 284; owned plus admission 342 to 321. These lexical counts include test code. Typed object identity, dynamic callback/error and tagged payload handling, especially HTTP uploads/replay, still require coordinated producer-and-consumer changes. |
| R6 — named extractions finished, literal exit open | Route 28 branch tokens, admission 56 body lines, tool families split. The single remaining job file above 1,500 lines is the 2,370-line reverse-engineering job. The plan explicitly excludes it; it hashes its own source into receipts. The live comparison is pending. |
| R7 — unused wiring removed, live gate open | Five archived ToolLoop journals have 286 actor and zero reviewer calls. The Plan engine still uses review. The requested before/after delivery-text comparison on live jobs remains with the central session. |
| R8 — conditional, inactive | No change in this batch needs a facade split. The candidate's cloud-label change has separate engine and loader tests. |

Remaining engineering effort is estimated at one to three person-weeks, excluding
model time. R5's dynamic producers and consumers account for most of the
uncertainty. The estimate assumes continued support for existing tagged inputs,
error ordering, and object identity; source counts alone cannot determine it.
The next integration gate is the full workspace check, affected bench and the
same-model/slot n1–n8 series after the coordinator reopens integration.

Final deterministic checks on production code `965d2383c` passed: all 510
active job tests, 138 runtime tests, all three runtime-object integration
tests and eight table end-to-end cases through the private Rust HTTP helper.
Two job tests and one runtime test retain their original ignored status.
The test-only baseline patch, allocator harnesses and logs are preserved locally
in `output/refactor-private-2026-12-01/`. The tested source makes no package,
model, dependency or schema changes beyond the private integration described above.

## 2026-12-02 — attachment preparation on the combined candidate

Private merge `5e2913301` contains both the frozen refactor and the alpha base
`a3e8dad10`. The two production changes to the attachment path are `1e44e6e3d`
(borrow input pairs) and `3891b4446` (use the shared encoder from `3b0ee1d0a`).
The host and job produced identical serialized tagged byte values for 258 inputs.
Twenty-eight comparisons preserved write order, errors and job state.

| Workload | Before | After |
| --- | ---: | ---: |
| Compiled Job::add_inputs with four 128 KiB attachments, median of 21 alternating pairs | 1,524 µs | 1,489 µs |
| Allocated bytes per call in the isolated preparation routine | 4,742,122 | 2,638,452 |
| Allocation requests to encode 1 MiB in the job | 1,048,599 | 6 |

Fifteen of the 21 Job pairs were faster. The separate harness that also copied
each workspace write measured 1,660 and 1,670 µs respectively. These experiments
exclude inference and UI latency. The component has direct tests for malformed
and surplus inputs as well as serialized results. Local measurements, machine
load, raw pairs and harnesses are in `output/refactor-night-2026-12-02/`.

### Refusal and contract gates on the overnight branch

Five more refusal or history examples have complete deterministic wire fixtures.
The two builder cases check recovery on the same workspace after a failed check
or a concurrent edit. The three history cases cover a timeout, an early refusal
to rewrite and delivery of unchanged sources. The two sets contain 1,593 bytes
including line feeds. Their pre-refactor and post-refactor builders produced the
same bytes. The thinking-budget test separately checks the actual monotonic
duration, the order of the fields and recovery on the following turn.
[Full reason inventory](R1-COVERAGE.md).

Seven immutable contract flags are decoded at construction. Comparing 130
regenerated contracts gave 81,598 identical bytes, including member order.
In ten alternating microbenchmark pairs the median time for four flag reads
plus the request changed from 583 to 58 ns. Constructing the struct from an
existing value changed from 578 to 942 ns and its size from 80 to 88 bytes.
At least eight production sites still read literal field names, including
the job runner's result projection, MCP admission, delivery metadata and
project admission. Treating every tagged input as a plain map would change
existing behavior.

On the combined tree the job crate has zero direct `self.st()` calls. The
route has 28 branch tokens and admission has 24. The 2,370-line reverse
engineering job is the only file in the job crate over 1,500 lines and is
explicitly excluded by the plan.

### Frozen qualification of 6baf97930

On the frozen code revision the default full check passed with one Cargo worker
and one test thread at low priority. Python reported 908 tests with 30 skipped.
All 38 Node groups, 14 Rust SDK tests and 2,842 workspace Rust tests passed.
No Rust test needed a retry. The six release binaries have verified SHA-256
manifests. The production Swift sources passed a headless type-check. The
document helper returned the expected contents for real PDF, Word, Excel,
PowerPoint and notebook fixtures. The five serialized replies match the
recorded pre-qualification helper results. The signed-app and same-model
bench gates remain with the coordinator.

| Milestone | What this gate establishes |
| --- | --- |
| R0 | Historical cleanup is integrated on main. The complete candidate builds all six shipping Rust tools. |
| R1 | 101 reasons have fixed ordered examples. Four clock-dependent outcomes have field and transition checks. One defensive fallback has no normal producer. The live comparison and universal per-row retry criterion remain open. |
| R2 | Implemented and passed the full local gate. A disposable nineteenth variant produced six E0004 diagnostics across the sandbox, job dispatch, evidence and opening tool instructions. The sole production spelling of `"shell_test"` in Rust is its declaration; independent tests still pin the exact spelling. |
| R3 | Seven immutable flags and the ordered wire representation passed. At least eight literal production reads remain on this candidate. Archived requests were regenerated; the original wire objects were not all preserved. |
| R4 | Zero direct `self.st()` calls, nested acquisition diagnostics covered and the workspace green. |
| R5 | Explicit production calls to py/pyv/pyobj/jp across the tool loop, runtime and their children dropped from 1,441 to 1,122 versus `b80ce6b3f`. Unqualified imported helpers and direct pycompat calls are outside that count. Dynamic callbacks and persisted replay receipts remain open. |
| R6 | Named extractions passed. Router has 28 branch tokens. The excluded 2,370-line reverse engineering module is the only job file above 1,500 lines. Live comparison pending. |
| R7 | Removed unused reviewer wiring. Archived journals contain 286 actor and zero reviewer calls in five jobs. The Plan review is still used. Same-model live delivery comparisons remain open. |
| R8 | Conditional facade split remains inactive. Catalog and transport changes passed their integration tests. |

Separate follow-up commits `cc0818648` and `bb330ded3` address two R3
sites (runner projection and MCP refusal). They have their own 179-case
comparison. They are outside the source and build qualified above.

### Post-RC contract projection and feedback on 71b0638ee

The runner projects four result fields from the job's immutable contract. The
MCP selection error retains its original wire type. The 179 pre/post examples
have identical output (25,185 bytes). Of eight verified production sites with
literal keys, six remain in admission, reopening and delivery metadata. A probe
over 130 already parsed contracts measured 328,763 bytes in 3,454 allocator
requests for the single deep copy removed from runner initialization. This
excludes parsing, later result construction and inference.

The feedback renderer now reads the success flag once and keeps legacy
truthiness for non-booleans. Its 20 paired cases preserved 3,207 serialized
bytes. On the combined source, 6 core, 8 host and 15 job tests passed. The
full integration check and native qualification remain separate. The frozen
release candidate remains on its original branch.

### Post-RC admission, reopening and delivery on 86a831a0e

All six sites from the previous audit now use the shared field names.
Admission still reads the current slug at its three original positions. A
replaced project_request can return a live reference. Its getter can change
value or raise after intervening reads or writes. The delivery bridge likewise
reads runtime, needs_launch, role and window_app in order and propagates the
first error. Reopening reads request and updates the raw ordered JSON object,
including extension fields and objects carrying bridge tags.

A resumed job can move its rebuilt contract. The initial admission still
needs its original for developer_request_contract. Across 17 inputs and eight
filesystem layouts (136 cases), serialized reopened contracts matched all
1,055,278 bytes. Aggregate allocator calls including reallocation fell from
1,618 to 906, and bytes requested from 1,150,821 to 50,581, when the caller
ceded ownership. With a retained original, every case had the original cost.
The corpus includes a 128 KiB request. The measurement covers the function
and the necessary caller copy, excluding input setup and output serialization.

The compiled host delivery bridge produced identical output and callback traces
for 2,688 Italian/English cases (724,868 bytes, SHA-256
`3952b277e2fe7fff6b5944c121f60c06759c09ee1f72824f2dd8c6169b2be284`).
Five paired admissions with a scripted environment matched 5,084 serialized
bytes of results, errors and turn mutations. These exercise changing slug
reads, an unfinished receipt, the REA path, an invalid slug and an error in the
last read after the turn was partly updated. Ten targeted host tests passed
before and after, plus a new wire-order regression on the candidate. Local
drivers, logs and transcripts are in `output/r3-reopen/`. Full workspace,
affected same-model bench and native app qualification belong to integration.

### Post-RC R5 file listing in the job opening on 8c67d6d01

The job accepts plain JSON file listings. For 256 entries or fewer the mask
keeps every row and never needs the path depth. Beyond 256 it counts slashes
once per path and selects the 256 smallest (depth, input position) pairs.
Rendering still walks the original rows in order and includes read-only host
support. A non-string path in an oversized listing still uses the legacy
string conversion. The shared mask also serves existing file-list callers.

The paired listing probe exercised 56 inputs up to 4,096 entries, including
17 error outcomes. The masks, rendered file blocks and errors matched byte for
byte (457,994 bytes). Across these fixtures allocating the mask took 47,586
allocator calls before and 21,099 after. For 1,024 ordinary paths the count
fell from 1,029 to two, with requested bytes falling from 68,512 to 17,408.
These figures cover allocations and reallocations during selection. They do
not measure model latency. Raw outputs and per-case counts are in
`output/r5-listing/`. Dynamic callbacks and persisted receipt replay remain
open R5 work.

Seven complete Job::opening responses from separately compiled old and new
libraries matched all 134,751 bytes (SHA-256
`4205996a483f5bb5f94eb497a8a36643177f9512269656b46b92e6ff32dc355f`).
Fixtures covered 0, 1, 255, 256, 257, 301 and 1,024 files. Seven targeted
release tests passed on each revision. The integration branch includes
the production commit by ancestry through `9e9d1f9a2`; its full gate
is tracked by the central session.

### Reconciliation against 730a4c650 and bounded line previews

At this snapshot `d04d134f2` (main) is an ancestor, 32 commits behind the
candidate. The five previously pending product commits (`cf109725b`,
`5612c6d7f`, `71b0638ee`, `86a831a0e`, `8c67d6d01`) and their final
report `a3dd853e4` are all ancestors of `730a4c650`. The last full local
refactor gate reported above ran on `6baf97930`.

| Stage | Status on the candidate and outstanding work |
| --- | --- |
| R0 | Integrated on main at `104bae492`. |
| R1 | 101 fixed JSON outcomes, four field/transition checks, one defensive fallback. Universal per-row retry and live comparison remain open. |
| R2 | Typed dispatch implemented. The candidate adds ScriptSyntax, bringing the enum to 19 profiles. The historical compile-negative check used the earlier 18-profile enum. |
| R3 | All eight literal-key sites from the audit are covered. Complete original wire objects remain unavailable for part of the archive. |
| R4 | Zero direct `self.st()` calls in the job crate. |
| R5 | On the candidate, the production lexical count is 1,114 qualified py/pyv/pyobj/jp calls across the audited modules versus 1,441 at baseline. Dynamic callbacks and persisted receipt replay remain open. |
| R6 | Router at 28 branch tokens. Two in-scope job files exceed 1,500 lines again, developer_job.rs (1,511) and developer_tools.rs (1,529). The plan excludes rea_job.rs (2,370). Live series pending. |
| R7 | Unused reviewer wiring removed. Five historical journals contain 286 actor and zero reviewer calls. Matched live deliveries remain pending. |
| R8 | The engine facade split remains conditional. |

Independent follow-up `57803ed7f` (parent `730a4c650`) shares one lazy
line iterator across three formerly separate scanners. The first lines of a
text attachment, a document and a command's variant excerpt can be read
without walking the remaining lines. The REA source is included in receipt
hashes and retains its exact bytes. Existing collecting APIs retain their
return types.

A standalone replay on 5,375 strings compared 69,875 outputs. Both source
versions and the Python oracle gave the same 1,015,397 serialized bytes,
SHA-256 `7db53667a4b8189ce5b06c30f116b3150dd5c514db8bca6712107519be629731`.
On a 1,310,720-byte UTF-8 input, the attachment prefix went from 32 allocator
requests to six (4,195,089 to 877 requested bytes). The document prefix used
734 bytes and the command prefix 103. Full scans retained their previous
allocation cost. On a 10 KiB fixture the three full scans had slightly higher
median timings under heavy system load. A long first line still requires
scanning to its end. These measurements cover the line operations in isolation.
Paired sources, inputs, outputs and raw costs are in `output/r5-lines/`.

Twelve targeted release tests passed (6 core, 5 job and 1 pycompat).
Commit `80ac61d9f` brought the code into the central integration; verified
by ancestry through `fc8da52c2`. This gate covers the isolated code batch.

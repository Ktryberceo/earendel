# Refactoring plan for the Rust host (R0…R8)

Started 2026-11-26, from [BASELINE.md](BASELINE.md). The host was ported from Python in October 2026
and still reads like it: values are `serde_json::Value` read by string key, results are dictionaries
built by hand, check profiles and refusal reasons are bare strings, and a Python-compatibility layer
(`pycompat`, `py::`, `pyv::`, `pyobj::`) stands between the code and the language.

Today's live test found 16 host defects in 9 requests (`output/collaudo-f72833bb/RISULTATI.md`,
`output/collaudo-02b1e52a/RISULTATI.md`). None was the model failing to write the program. They fall
into a few classes, and the plan orders milestones by how many live defects each one makes impossible
or visible, not by taste:

| class of defect (today's evidence) | what would have stopped it | milestone |
|---|---|---|
| a refusal the model cannot act on repeats until the turn limit: 12 `edit_required` in a row (e1), 20 failed `run_check` after the tests had passed (n1) | one table of refusals, each with its bound and its way out, tested once | R1 |
| a check that does not know a runtime: `shell_test` had no arm in `test_evidence` (`_ => None`), so every passing run was `no_test_summary` (n1); `node_test` only knows `node --test` (n3, jest) | check profiles as an enum; every `match` exhaustive, so a new profile does not compile until each place handles it | R2 |
| a contract field read from the wrong place (it compiles because every field is `get(&contract, "...")` on a `Value`) | the contract as a struct, parsed once | R3 |
| a deadlock: two guards of one `Mutex` in one statement (`f(&self.st().a, self.st().b)`) | state access that cannot take the lock twice on one thread | R4 |
| texts and briefs that drifted from the tools (pytest «not installed», «no npm install») | not a refactoring: content; the R1 table and the R2 enum give them one place to be checked | — |

## Rules for every milestone

- No behaviour change in a refactoring commit. A defect found on the way gets a failing test and a
  report; it is fixed in its own `fix:` commit, never inside a refactoring one.
- Each milestone lands in one or two days, one module or one family of sites per commit, the
  workspace building and the touched crates' tests green after every commit.
- What the model reads (tool results, refusals, briefs) must stay byte-identical, key order included
  (`serde_json` has `preserve_order`). Every milestone that retypes a model-visible value first adds a
  golden test of the serialized bytes, and that test is unchanged at the end.
- Milestones that touch the job loop (R1–R6) also need the live series of
  `output/collaudo-02b1e52a/req/` (n1–n8) on the same model and slot: not slower in total, and no
  request worse as judged by use. The coordinator holds the model slot and runs it; a refactoring
  branch is not merged before that run.
- Timings on this Mac are taken with other sessions building; repeat them with the load average next
  to them, or compare counts, not seconds.

## R0 — remove what is not reachable (tonight)

(a) Remove the Python-parity tooling and what only it reaches: the `earendel-core-bridge` crate, the
helper binaries `earendel-verify-bridge`, `earendel-data-bridge`, `earendel-workspace-helper`,
`earendel-sandbox-helper`, `earendel-preview-helper`, the per-module `bridge(function, params, state)`
dispatchers, and modules the compiler then finds unused. They exist only for the Python-vs-Rust
differentials in `tests/rust_port/`, which are history since 2026-10-30 and are not run by
`check.sh`. Proof of deadness: the linker map of the six shipped binaries and, for every item,
deletion with `cargo check --workspace --all-targets` green (BASELINE.md, «What is dead»).

(b) Exit: `cargo check --workspace --all-targets --locked` green; `cargo test --release --workspace`
(through `tests/rust_port/cargo_tests.py`, isolated HOME) with no test failing that passed in the
baseline, and every test that disappears listed with what it tested; the six shipped binaries build; lines removed stated per commit. No living test deleted.

Done on `claude/refactor-tappa-0-fece5d` on 2026-11-26, rebased onto `ai/fix-collaudo-f728` at
`6a5fa7a0` (counted at `7d44c761`, one i18n commit earlier), in 63 commits, one module each. Lines 203,377 → 193,936 (git: 9,515 deleted, 31 added);
`Value` 9,758 → 8,435; pycompat calls 3,442 → 3,227. The numbers are in BASELINE.md, «After R0».

(c) Risk: a Python script under `tests/rust_port/` or `bench/` stops working. Contained: none is
in `check.sh`; each removed binary's users are listed in BASELINE.md; the Python history stays in
place (its removal is a founder decision, below). One module per commit, so a revert is one commit.

## R1 — one table of refusals, typed tool results (job loop)

(a) A new `job/src/refusals.rs`: `enum Reason` (the strings `tool_loop.rs` puts in `"reason"` today:
`run_only`, `repeated_call`, `file_missing`, `edit_required`, `placeholder_content`, `no_change`,
`edit_file_missing`, `background_running`, `not_a_notebook`, …) with `as_str()` returning exactly
today's string, and `struct Refusal { reason, detail, extra }` with one `to_value()` that builds
today's dictionary in today's key order. Next to each reason, its bound: `EDIT_REQUIRED_LINES`,
`LONG_REWRITE_BYTES`, `LONG_REWRITE_REFUSALS`, `SHORT_REWRITE_REFUSALS`, the repeated-call rule, and
what ends the repetition. Then convert `tool_loop.rs` family by family (file tools, run tools, plan,
finish), one family per commit.

(b) Exit: in `job/src/tool_loop.rs`, `("reason", s(` from 58 sites to 0; every refusal has a row in
the table with its bound, and a test per row that the repetition ends; golden test of the bytes of
every refusal unchanged; job crate tests green; live series not worse.

2026-12-01: R0 and the first R1 slice reached main in `104bae492`. The [reader slice](BASELINE.md#reader-refusals--2026-12-01) records the current counts and integration gates.

Started 2026-11-26: `job/src/refusals.rs` holds 27 reasons (the file tools and the run tools), with
41 sites converted. `("reason", s(` in `tool_loop.rs` went from 59 to 18 on `7d44c761` (tonight's fixes added one). Left: finish, plan, delegate,
web, connector, skills and variants, plus the `refuse(...)` helper sites. The bound tests per row
are still to write.

(c) Risk: a refusal's text or key order changes and the model reads something new. Contained: the
golden test is written first, against today's code; families convert one at a time; five sessions
edit `tool_loop.rs` tonight, so R1 lands only after tomorrow's build is cut and is rebased per family.

## R2 — check profiles as an enum

(a) `enum Profile { NodeCheck, NodeTest, PythonCheck, PythonTest, RustBuild, RustTest, CargoBuild,
CargoTest, ShellCheck, ShellTest, WebCheck, … }` in one place (the sandbox crate, which runs them),
with serde to today's strings. `developer_tools::TOOL_PROFILES`, `developer_jobs::test_evidence`,
`sandbox::runs` and the job's mandatory checks match on it with no `_` arm.

(b) Exit: no string literal of a profile name outside the enum's serde names (`rg '"shell_test"'`
finds one line); a test that adds a variant fails to compile until `test_evidence`, the runner and
the brief handle it; sandbox and job tests green.

(c) Risk: the sandbox is security-critical. Contained: only the profile name changes type; the
run code, its arguments and its limits do not move; the sandbox's 8,400 lines of tests stay as they are.

## R3 — the job contract as a struct

(a) `struct Contract` (serde, `#[serde(flatten)] rest: Map` so unknown fields round-trip unchanged)
built once where the contract is made (`developer_intent`) and passed to the job and the host.
Replace the string reads (at least 105 `get(&contract, "...")`/`contract["..."]` sites:
`skill_id`, `runtime`, `request`, `skill_error`, `needs_migration`, `needs_launch`,
`source_readonly`, `static_format`, `checks`, …) with fields; `runtime` becomes an enum.

(b) Exit: zero string reads of the contract in `job/src` and `host/src`; a round-trip test that every
contract in today's journals and the bench serializes back byte-identical; workspace tests green.

(c) Risk: the contract crosses the HTTP API and the journal. Contained: the struct serializes to the
same bytes (round-trip test on real journals from `output/collaudo-*`); one crate per commit.

## R4 — job state that cannot deadlock

(a) `Job::st()` returns a `std::sync::MutexGuard`; taking it twice on one thread hangs the job for
ever. Replace with access that cannot nest on one thread: methods that take the guard once
(`self.with_st(|st| …)`) for the 200 call sites (`tool_loop.rs` 110, `developer_job.rs` 53,
`plan_engine.rs` 21, `review_v2_job.rs` 15), plus a thread-local check that turns a nested lock into a
panic naming both call sites instead of a hang (this part is a fix and goes in its own commit with a
failing test).

(b) Exit: `rg 'self\.st\(\)'` in `job/src` = 0; a test that a nested access panics with both
locations; job tests green.

(c) Risk: a guard held across an `.await` today that the closure form forbids. Contained: the
compiler rejects that; each such site is a finding with its own test.

## R5 — the compatibility layer out of the live paths

(a) Module by module, replace `py::truthy`, `py::str_of`, `py::set`, `py::eq`, `py::dget`, `dict()`,
`get()`, `s()` with Rust (there are four copies of `truthy`: `job::jobs_py`, `core::py`,
`core::rea_contract`, `core::skill_usage`). Start where R1–R3 left typed values: `tool_loop.rs` (613
calls), `developer_runtime.rs` (274), `developer_runtime/owned.rs` (321).

(b) Exit per module: pycompat calls in the named module to 0; `pycompat` itself keeps only what has a
real use (`re`, `json` dumps with Python's separators where the bytes reach the model, `shlex`).

(c) Risk: Python semantics that the live code relies on (truthiness of `"0"`, `[]`, `{}`; Unicode
case folding). Contained: each replacement keeps the exact predicate, written out, with a test on
the edge values.

## R6 — split the large files (only after R1–R5 typed them)

(a) `job/src/tool_loop.rs` (5,049 lines) into the loop and one file per tool family;
`host/src/task_loop/handle.rs::route` (310 branches, 579 lines) into a table of routes;
`host/src/developer_runtime/owned.rs::admit` (224 branches) into named steps.

(b) Exit: no file in `job/src` over 1,500 lines; `route` under 60 branches; tests green; live series
not worse.

(c) Risk: moves conflict with every other session's work. Contained: pure moves, one per commit,
done when no other session has `tool_loop.rs` open.

## R7 — the switched-off judge

The founder decided on 2026-11-25 that the host no longer judges a delivery. The code is still wired:
`JobChoice::ToolLoop` builds `Kind { tool_loop: true, review_v2: true }`
(`host/src/developer_runtime/jobs.rs:42`), so `developer_review_v2.rs` (1,547 lines) and
`review_v2_job.rs` (441) are reachable, and `developer_checker.rs` (364) still writes the headline
and the facts lines. Removing them is a behaviour change, not dead-code removal.

(a) Trace what the review path still does on a live job (journal rows, model calls, texts), keep what
the person sees (the facts), remove the rest.
(b) Exit: no review model call in the journals of the live series; lines removed; facts in the
delivery unchanged.
(c) Risk: a text the person reads disappears. Contained: compare the delivery texts of the live series
before and after.

## R8 — the engine facade

`engine/src/facade.rs` (3,236 lines, `complete_local` 122 branches) has no pycompat and 2,596 lines of
tests; split it only when a change there needs it.

## What should not be refactored

- `sandbox` (21,100 lines, 8,400 of tests, 11 pycompat calls): security boundary, tested, works.
  Only R2's profile type touches it.
- `engine` beyond R8, `i18n`, `tables`, `documents`, `media`, `web`, `data` (migrations): no pycompat
  or almost none, tested, rarely touched.
- `verify/src/html_entities.rs` (2,404 lines): a data table.
- `setup` tonight: it is being fixed for tomorrow's first launch (`primo-avvio`); after that, only its
  174 pycompat calls (R5).
- The reverse-engineering job (`rea_*`): a feature; its size is a founder decision (below).

## Founder decisions (not taken by this plan)

| what | size | cost of keeping | cost of removing |
|---|---|---|---|
| reverse-engineering job (`core/rea_contract.rs`, `core/rea_intent.rs`, `job/rea_job.rs`, `host/rea_adapter.rs`, `host/task_loop/rea_env.rs`) | about 5,700 lines | it builds and is tested; every R1–R5 change has to carry it | a feature is gone |
| learned skills (`core/developer_skill_learning.rs` 1,815 lines, `host/lessons.rs`, `host/task_loop/learn_source.rs`, `job/skill_sources.rs`) | about 3,000 lines | **live, not dead**: since 2026-11-25 a job is queued by the person's next message or thumb (`person_outcome`, `lessons.rs:1054`), not by a «verified» label; it costs one review-model call per queued job | the feature is gone; a decision on the feature, not a cleanup |
| frozen Python host (`scripts/task_loop.py` and its modules) and the Python differentials (`tests/rust_port/`) | history | none at run time; they confuse readers | history moves to `docs/archive/` or git only; after R0 the differentials cannot run anyway (their Rust helpers are gone) |
| `earendel-verify` (export CLI) and `earendel-job-runner` (bench runner) binaries | 1 file each | small | the bench runner is how the Rust job is benchmarked; keep unless the bench moves into the app |

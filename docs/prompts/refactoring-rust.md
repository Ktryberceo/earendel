# Refactoring of the Rust host: how to resume (written 2026-11-27)

**2026-12-01 update.** Steps 1 and the original 27-reason portion of step 2 already landed on main
in `104bae492`. Resume R1 from the [reader refusal measurements](../refactor/BASELINE.md#reader-refusals--2026-12-01)
and ROADMAP Now. The branch and line counts below describe the November handoff.

<context>
Earendel's host is a Rust cargo workspace in `host/` (crates `host`, `job`, `core`, `sandbox`, `engine`, `setup`,
`i18n`, `documents`, `media`, `verify`, `data`, `web`, `pycompat`, `bridge`, `tables`). It was ported from Python
line by line in October 2026 and still carries that shape: about 200,000 lines, most values as `serde_json::Value`
(about 9,700 uses against about 850 structs), thousands of Python-compatibility calls. The founder wants it made
smaller and clearer, in stages with measured results, as soon as possible. The first alpha is out
(build `dist-livelli-c9e551de`, 2026-11-27): the refactoring must not change what the app does.

A first session worked on 2026-11-26 on branch `claude/refactor-tappa-0-fece5d` (worktree
`.claude/worktrees/refactor-tappa-0-fece5d`, also on GitHub, private `formray/earendel`). It is **not merged**.
- `docs/refactor/BASELINE.md` and `docs/refactor/PLAN.md` on that branch: the measured baseline and the plan
  R0…R8. `docs/refactor/tools/` holds the scripts that count lines and find unreachable code.
- **R0, done**: everything no shipped binary reaches (six Python-parity helper binaries, every `bridge()` and
  `register()` dispatcher and the modules only they reached, 25 orphaned public items): 63 commits, one module
  each, ending with «refactor(host): remove developer_runtime::webui, reached only by its own tests» (a9095855 on
  that branch). 203,377 → 193,936 lines. Proof of each deletion: a linker map of the shipped binaries, then
  `cargo check --workspace --all-targets` with no warning; no string literal changed. Tests then: 1,848 passed.
- **R1, started**: `job/src/refusals.rs`, one table for the refusal reasons of the job's tools (27 reasons, file
  tools and run tools), three commits after R0.
- Found and not fixed: `jobs_bridge::stash` never removes stashed errors; the judge is still wired
  (`Kind { review_v2: true }` in `developer_runtime/jobs.rs`), removing it is PLAN R7.
- Needs the founder before removal: the reverse-engineering job (about 5,700 lines), the external-agents
  prototype `developer_agents` (about 2,260 lines), the frozen Python history in `scripts/` and `tests/rust_port/`.

Since that branch was cut, main moved by 74 commits (2026-11-26 evening and 2026-11-27): routing, contract, the job
loop (`host/crates/job/src/tool_loop.rs` gained several new refusals and the repeated-call rules), the sandbox and
the terminal levels (Protected, Ask, Open). History was rewritten on 2026-11-27, so hashes in older notes do not
match; find commits by their subject.
</context>

<read_first>
`AGENTS.md` (operating manual: start-of-session steps, verification rules, what needs the founder);
`ROADMAP.md` section Now; `docs/LEARNINGS.md` entries of 2026-11-26 and 2026-11-27; on the refactoring branch
`docs/refactor/PLAN.md` and `docs/refactor/BASELINE.md`. Read the code before stating anything about it.
</read_first>

<task>
1. **Bring R0 onto today's main and merge it.** Work on a new short branch from main. Take the 63 R0 commits (up
   to and including the `developer_runtime::webui` removal), in order; seven files were changed on both sides
   (`chat_agent.rs`, `developer_runtime.rs`, `developer_runtime/tests.rs`, `heavy_model.rs`,
   `task_loop/runtime_env.rs`, `developer_brief.rs`, `developer_tools.rs`): resolve by keeping main's behaviour
   and R0's deletions. Prove again, on the result, that what was removed is unreachable (the tools in
   `docs/refactor/tools/`), that no string literal changed, and that the tests pass.
2. **Redo R1 on today's `tool_loop.rs`** rather than rebasing its three commits: the refusals changed on main
   (new reasons such as `use_install_package`, `person_wrote`, the `way_out` of missed edits, the terminal levels).
   Keep the idea (one table: reason, trigger, bound, way out; tests pin every string byte for byte) and cover all
   the reasons that exist now.
3. **Go on with the plan** (R2: check profiles as an enum; then the stages of `PLAN.md`), one stage at a time,
   re-measuring the baseline after each. Update `PLAN.md` where main has changed its assumptions.
</task>

<how_to_work>
- One stage per branch, small commits, one module per commit where code is removed. Each stage ends with a
  measured result written in `docs/refactor/BASELINE.md` (lines, `Value` uses, pycompat calls, functions, tests).
- Behaviour must not change: the texts the model and the person read stay byte-identical unless a stage says
  otherwise and has a test for it. Never weaken or delete a test to make something pass; a test goes only with the
  code it tested, and the list of removed tests is written down.
- Tests: targeted (`cargo test -p <crate> <name>`) while working, the whole Rust workspace before each merge, one
  `scripts/check.sh` on the final commit of a stage. Use your own build folder
  (`CARGO_TARGET_DIR="/Volumes/M2 990 PRO/Earendel-builds/target-refactor"` exists from the first session). On
  this Mac the installed app's downloaded libraries make a few tests read the live mirror: run those with
  `EARENDEL_OFFLINE_PACKAGES=/nonexistent` (LEARNINGS says which).
- A stage that touches the job loop, the sandbox or routing is also tried live once before its merge: build the
  app, run it from a folder of your own beside the alpha (never replace `dist-livelli-c9e551de`), and send three
  requests never used before through the real chat on Medium (Gemma 4 26B-A4B Q8); use what is delivered. One
  model job at a time on this Mac: check the running processes and `curl -s localhost:11434/api/ps` first. The
  founder may be using the app: if he is, wait and do work that needs no app.
- To stop tracking files that must stay on disk, never do it through a merge into the checkout that holds them
  (LEARNINGS 2026-11-27). A wait loop watches a line in an output file, never `pgrep -f` on a name that is in its
  own command line.
- Write to the founder in Italian, short, no jargon, wrong results first.
</how_to_work>

<stop_and_ask>
Before removing the reverse-engineering job, `developer_agents`, or the frozen Python history; before pushing or
publishing; before installing into /Applications; before deleting or moving anything the session did not create
(list exact paths and ask item by item; never empty the Trash); before touching another project's files or
`bench/gate/`.
</stop_and_ask>

<done_when>
For each stage: merged into main with `scripts/check.sh` green, the numbers before and after in `BASELINE.md`,
ROADMAP Now, `docs/PROGRESS.md` (English, at most ten lines), `docs/LEARNINGS.md` and `CHANGELOG.md` updated, and
a short report. The first report is due when R0 is on main.
</done_when>

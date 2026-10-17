# M1 — Agent core and Arc Bench v1

Use with [continue.md](continue.md). Tasks M1.1–M1.5 in ROADMAP.md. Target 2026-11-30.

<context>
M0.1 compared three developer loops on U04/U05: the original single-JSON plan loop, the new
tool loop (small read/write/edit/run steps) and Goose. The tool loop delivered correct code
on both Medium (qwen3.8:27b GGUF, ≈ 8–10 tok/s) and Heavy (qwen3.6:35b-coding, ≈ 80 tok/s);
read the M0.1 final table in ROADMAP/PROGRESS before deciding anything. Arc Bench v0 has three
`audited` tasks; it cannot yet measure the four domains. Without a broad, hidden-verifier bench,
every later milestone is guesswork.
</context>

<objective>
By the end of M1: the app's default developer path is the best measured loop; Arc Bench v1
(30 tasks, ≥ 6 per domain, levels 1–4, real-world verifiers, quick and full tiers) runs
with one command; Medium ≥ 60 % and Heavy ≥ 70 %; pass rate and frontier per domain; zero false PASS on the review benchmark; release 0.2.0 notarized.
</objective>

<read_first>
AGENTS.md · ROADMAP.md (Now, M1 row) · docs/LEARNINGS.md · bench/README.md ·
docs/architecture.md · tests/developer_evaluation.py · the tool-loop and review modules
merged in M0.2 (developer_tools / review_evaluation, see their docs/planning notes).
</read_first>

<tasks>
**M1.1 Bench runner.** `bench/run.py --task <id|all> --model <tag> --loop <name> [--offline]`:
for each task, create a fresh workspace, send `request.txt` through the real developer job
(the same code path the app uses), then run the hidden verifier against the project
directory, outside the model's view. Append one line per run to `bench/results.jsonl`
(schema in bench/README.md) and keep full evidence in `output/bench/<date>/<task>-<model>-<loop>/`.
`bench/report.py` prints pass rate per domain × model × loop, and false PASS count, from
the JSONL. Runs are serial; refuse to start if another inference run is active.

**M1.2 Bench v1 content.** Write 30 tasks, at least 6 per domain, weighted towards levels
3–4 (few level 1–2: they saturate); prefer `real` (L3) verifiers; mark ≈ 15 as `quick`. Each request states
a machine-checkable interface; each verifier is proven against a reference solution (pass)
and a deliberately broken one (fail) — keep both under `reference/`. Spread:
- software: a Rust CLI with exact stdin/stdout format; a Python data converter with a file
  format spec; a Node HTTP service with defined endpoints (verifier calls them on localhost);
  a native window app with a pure-logic function the verifier can call;
- ML: k-means or logistic regression from scratch with an accuracy threshold on a hidden
  dataset; a training loop whose loss must fall below a bound; numerical gradient checks;
- systems: a C library behind a given header (verifier compiles its own test harness);
  a multithreaded Rust tool with deterministic output; an ffmpeg-based media script (after
  M1.4) checked with ffprobe;
- hardware interfaces: a framed binary sensor protocol with checksums (verifier streams
  byte sequences, including corrupt ones); a driver CLI that talks to a simulated serial
  device on a pseudo-terminal; a Modbus RTU frame builder/parser; a register-map driver
  against a mock I2C bus header.
Never derive task wording from what current models happen to do well.

**M1.3 Default loop.** Make the M0.1 winner the app's developer path; keep the old loop behind
a flag until the bench shows parity or better. Verify in the native app: U04 from the chat
reaches the Desktop and runs (screenshot as evidence).

**M1.4 Sandbox tools.** Give the agent an allowlisted command tool inside the existing
sandbox (no network, project directory only): build tools, interpreters, `ffmpeg`/`ffprobe`
when installed, package installation from a local mirror (stub that fails clearly until M2).
Detect missing prerequisites and report them honestly.

**M1.5 Release 0.2.0.** Run the full bench for Medium and Heavy, write
`docs/releases/release-0.2.0.md` with the numbers, build, notarize, copy the ZIP and SHA to
`~/Downloads`.
</tasks>

<how_to_work>
Do M1.1 first: everything else is measured with it. Run the baseline before M1.3 and after.
When a task fails, read the job evidence, classify the cause (harness, model, task wording,
verifier), and fix the harness or record the model limit — never edit a task that has results.
</how_to_work>

<done_criteria>
- `python3 bench/report.py` shows v1 with 30 tasks, pass rate and frontier per domain and model,
  Medium ≥ 60 %, Heavy ≥ 70 %, 0 false PASS.
- `scripts/check.sh` green; bench verifiers proven on reference and broken solutions.
- Native U04 run from the app reaches the Desktop (screenshot path recorded).
- 0.2.0 notarized; ROADMAP M1 done, M2 active; PROGRESS, LEARNINGS, CHANGELOG updated.
If a target is missed after honest work, record the measured numbers, the largest failure
clusters and the plan to close them as the first M2 tasks — then move on. Do not stall on a
number.
</done_criteria>

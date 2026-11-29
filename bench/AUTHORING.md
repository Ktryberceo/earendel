# Writing an Arc Bench task

A task measures whether Arc turns a request into working software. It is worth having only if
its verifier can tell correct software from plausible-looking software, on behaviour a person
would notice. Read [README.md](README.md) (rules, verification levels) first.

## What the model under test can use (v1, until M2)

- **Rust**: plain `rustc --edition=2021` on `main.rs` (other files through `mod`), no Cargo, no
  crates. **Python**: standard library only (the verifier runs it with `-E -s -S`).
  **Node**: built-in modules only, Node ≥ 22. No C, no network.
- **Installed programs** (M1.4): the job's `run_command` and the code's own child processes may
  use `ffmpeg` and `ffprobe` when installed. A task that needs one lists it in `requires`
  (`["ffmpeg", "ffprobe"]`); its verifier exits 3 with `ERROR:` when it is missing and lets the
  program exec it through `exec_allow` with its directory on `PATH`
  ([tasks/sys-video-clips-python](tasks/sys-video-clips-python)).
- The job's own checks run its build and its tests in a sandbox; the verifier rebuilds and
  reruns everything itself from the delivered sources.

## The request (`request.txt`)

- Written as a person would write it: Italian for most tasks, English for about a third.
- Names exactly one runtime word (`Rust`, `Python`, `Node.js`/`JavaScript`) and never two.
- No absolute paths (`/tmp`, `/Users`, …): the job rejects them.
- States a **machine-checkable interface**: file names (`main.rs`; `nome.py`; `server.js`),
  command-line arguments, stdin/stdout formats with an example, exit codes, HTTP endpoints and
  status codes, a module's exported function signatures, file formats. A verifier can only
  test what the request fixes.
- Explains *why* where a technique is required ("a neural network, because…"); forcing a
  technique without a reason makes models fake it (LEARNINGS 2026-10-16).
- A Rust command-line program says "da riga di comando"/"command-line": otherwise words like
  "mostra"/"display" make it a native window app.
- Never contains the verifier's cases, thresholds beyond what a user would state, or the
  word "verify"; never describes how the checks work. Never write task content into prompts.

## `task.json`

```json
{"id": "sys-hexdump-rust", "domain": "systems", "language": "rust", "kind": "real",
 "difficulty": 1, "quick": true, "requirements": ["..."], "added": "2026-10-18",
 "verifier": "verify.py", "level": "L3", "notes": "what the truth is and where it comes from"}
```

`id` = `<sw|ml|sys|hw>-<slug>-<rust|python|node>`, equal to the directory name. `requires`: installed
programs the task needs beyond the runtime (proofs are skipped where they are missing). `kind`: `real`
when the verifier runs the artifact as a person would (L3), `hidden` for library-style
checks of a declared API (L2). `graphical: true` only for native window apps;
`needs_screen: true` only when the verifier takes over the display (proven by hand);
`timing_sensitive: true` when it measures parallelism or delays (proven alone, after the
parallel batch in `check.sh`, as the serial bench runs it).
Once a task has results it is never edited: a change is a new id, the old one gets `retired`.

## The verifier (`verify.py` or `verify_real.py`)

Use [tools/verify_lib.py](tools/verify_lib.py); [tasks/sys-hexdump-rust](tasks/sys-hexdump-rust)
is the smallest complete example, [tasks/u05-python-mlp-circle](tasks/u05-python-mlp-circle)
a Python one.

- Copy the project (`copy_project`), build and run **only** through `verify_lib.run`/`popen`/
  `build_rust` (sandbox: no network unless `loopback=<port>` for a local service — that one port,
  never all of localhost, where Ollama and databases with user data listen — writes only in
  the work directory, exec limited to the artifact and the interpreter unless the task needs
  more, CPU and file limits). Never write into the project directory.
- Everything under the work directory is untrusted once model code has run: never execute a
  file from there outside the jail (build helper tools such as `screen_truth` in a separate
  directory), and parse its outputs as data only.
- Truth comes from outside the model's code: a real system tool (`xxd`, `tar`, `patch`,
  `otool`), the verifier's own independent implementation, data generated with a fixed seed
  and scored on a held-out part, a simulated device. Generate hidden cases in the verifier
  (fixed seeds) instead of storing them where they could leak.
- Cover edge cases a careful engineer would: empty input, boundaries, malformed input and its
  error behaviour, sizes beyond a toy example, state that must persist or recover.
- Every `FAIL:` line says what a user would have seen ("printed 3 groups for a file with 4";
  "GET after PUT returned 404"), because that message becomes the next task.
- Finish within about 60 seconds on the M2 Max for a correct program; time limits on model
  code generous enough for a straightforward correct solution (no tuning to one solution).
- Contract: `PASS: <summary>` and exit 0, or `FAIL: …` lines and exit 1 (`Verdict.finish`).
  Crashes and timeouts of the verifier itself are errors, never verdicts.

## The references (`reference/good/`, `reference/broken/`)

- `good`: a correct, idiomatic solution a competent engineer would write in the requested
  language, honouring every requirement, including the tests the request asks for.
- `broken`: the same solution with **one realistic defect** of the kind models make (an
  off-by-one at a boundary, a wrong CRC initial value, a missing escape, a race, a state not
  persisted, an accuracy just below the bar) — not a crash or an empty file. A comment on its
  first line names the defect.
- More defects worth rejecting go in `reference/broken-<defect>/`, each with the same first-line
  comment; every one is proven to FAIL like `broken`.
- Prove both: `python3 -B <verifier> reference/good` → `PASS`, exit 0;
  `python3 -B <verifier> reference/broken` → `FAIL`, exit 1. `tests/test_bench_tasks.py`
  re-proves every task in `scripts/check.sh`.

## Chat-side tasks (`kind: "chat"`, M1.4)

Some requests are not projects: "convert this video", "count the rows of this CSV". The chat
agent answers them with `run_command` in a per-chat sandbox (`host/crates/host/src/chat_commands.rs`), and a
chat task measures that path end to end: first action, command, output files.

- `task.json`: `"kind": "chat"`, `"language": "command"`, `"attachments": ["name.ext", ...]`,
  `requires` for installed programs, `verifier`, `"level": "L3"`.
- `request.txt` is what the person types with the files attached. It never names sandbox paths
  (`in/`, `out/`): the app tells the agent where the attachments are.
- The verifier has two modes: `verify.py --inputs <dir>` writes the attachments (generated, fixed
  seed: the truth stays with the verifier), and `verify.py <out-dir>` judges the files the command
  left in `out/` (probe them jailed: they are untrusted data).
- References are commands: `reference/good/command.txt` and `reference/broken/command.txt` (plus a
  `DEFECT.txt` naming the defect). `tests/test_bench_tasks.py` runs each one in the real chat
  sandbox and proves the verifier on its outputs.
- `bench/run.py` runs a chat task through the agent's first action with the attachments; any first
  action other than `run_command` is recorded as the model's failure.

## Composition of v1 (ROADMAP M1.2)

30 tasks with verifiers, at least 6 per domain, levels 1–4 weighted towards 3–4 (at most 8 at
levels 1–2), about 15 marked `quick` covering every domain.

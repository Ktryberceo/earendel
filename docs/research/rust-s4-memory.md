# S4 · memory of the Rust host across many developer jobs

2026-10-26, branch `ai/s4-memory-leak-check` (cut from `rust/migration` at 0a8d196c). No GPU, no
model, never 11434/47321/47322.

**Verdict: the Rust host leaked about 0.5 MiB per developer job. Fixed (b777f683). After the fix
memory levels off.** On the way, the check found that every verified job failed at delivery on
Rust. That is fixed too (55da1e8d).

## Method

`tests/rust_port/app/leak_check.py` runs **one** `earendel-host` process the way the app starts
it (mac-setup's RUSTLAUNCH environment, bundled Python 3.12.14, `EARENDEL_TEST_ISOLATION=1`, HOME,
projects, sandboxes and TMPDIR in a scratch folder) on a free port. It talks to two fakes:

- the task-module differential's fake Open WebUI (`tests/rust_port/task_loop/fakes.py`), plus
  the file upload and read-back that delivery needs;
- a fake Ollama that scripts a whole successful job: brief, acceptance spec (one example that the
  host runs), actor turns (`write_file main.py`, `run_check python_check`, `run_command python3
  main.py`, `finish`) and the review v2 steps. The actor's turn number comes from the request's
  own messages, so nothing is shared between jobs.

Each job is a new chat with a new request (`costruiscimi un programma python che stampa la
tabellina del N`), sent through `/api/chat/completions` with login and window, as the native app
sends it. Every job reached `verified_build`: 60/60, 60/60, 150/150, and Python 60/60. After each
job, and after each 60 s idle period, the harness writes one CSV row: physical footprint (`footprint
-p`), RSS, open descriptors, threads, child processes, entries under TMPDIR.

**Read the footprint, not RSS.** macOS compresses idle pages, so RSS falls during idle periods even
when the memory is still allocated. Before the fix, RSS was flat (−112 KiB/job) while the
footprint grew without stopping. The 9.7 / 69–72 MiB in the checklist are RSS figures from
`http_diff.py` (one job, `ps -o rss`).

```bash
python3 -B tests/rust_port/app/leak_check.py --host <earendel-host> --scratch <dir> --csv <out.csv> --jobs 60
```

## Numbers

CSV files are in [rust-s4-memory/](rust-s4-memory/). Footprint is in MiB, sampled after each idle
period. The slope is a least-squares fit over the second half of the jobs.

| Run | Jobs | After job 1 | Idle footprint every 10 (30) jobs | Slope, 2nd half |
|---|---|---|---|---|
| Rust before ([rust-before-60.csv](rust-s4-memory/rust-before-60.csv)) | 60 | 59 | 71, 80, 82, 88, 96, 99 | **+637 KiB/job**, still rising |
| Rust after ([rust-after-60.csv](rust-s4-memory/rust-after-60.csv)) | 60 | 58 | 63, 69, 74, 76, 77, 76 | +3 KiB/job |
| Rust after, long ([rust-after-150.csv](rust-s4-memory/rust-after-150.csv)) | 150 | 60 | (64, 70, 75, 73, 73) | +53 KiB/job; peak 89 |
| Python host ([python-60.csv](rust-s4-memory/python-60.csv)) | 60 | 29 | 28, 29, 30, 31, 32, 33 | +96 KiB/job |

Descriptors (10 idle, 14 during a job), child processes (0) and TMPDIR entries (0) were flat in
every run. Rust threads were 1–4. Python's threads grew from 4 to 12, which is outside this task.

`leaks` (macOS) reported 0 leaked bytes every time. The memory was not unreachable: it was still
referenced. With `MallocStackLogging=1` and `malloc_history -allBySize`, before the fix the live
heap grew by ≈ 1,500 blocks / 330 KiB per job. All of it came from the job and its turn:
`construct_job` (twice per job), the turn state written by `set_item`, the transcript clones of
`run_turns`, the review v2 values, and one 144 KiB `read_file` buffer per job from
`source_snapshot`.

## Causes and fixes

1. **Object table never released (the leak).** `NativeEnv` (`task_loop/runtime_env.rs`) gives
   every object the runtime holds a reference: turn, task, trace, job, workspace, writer,
   closure, dict. Those references live in one `HashMap<u64, Arc<Obj>>`, and the code only ever
   inserted into it. Python frees these objects when the turn ends. Fix: a busy count covers
   every runtime coroutine (`dispatch`, `pending_clarification`, `stop_owned`, `create_task`) and
   every finish callback, taken before the coroutine makes its first reference. When the count
   falls to zero and no turn is in ACTIVE, the table drops back to its fixed entries. Ids are never
   reused, so a stale reference fails with an AttributeError and never reaches another object.
   Regression test: `host/crates/host/tests/runtime_objects.rs`. It failed first (88 objects
   instead of 8 after 20 coroutines) and passes after the fix. The test also checks that an
   active turn keeps its objects.
2. **Verified jobs failed at delivery.** `developer_runtime/learn.rs` (`native::after_job`)
   converted the whole job result, archive bytes (`payload`) included, into the learning
   record's value type, which has no bytes. Every verified job ended with
   `internal_error:RuntimeError` ("a bytes value cannot be handled here") before upload. Python's
   `after_job` accepts any dict and reads only `ok` and `review_concerns`. Before the fix: 0/3
   jobs verified on Rust, 3/3 on Python. After: every later Rust job verified (405 of 405, all runs and probes). `http_diff.py` never reached a
   successful job, so it could not see this. Regression test:
   `a_result_with_the_archive_bytes_reaches_the_learning_record`.

**No behaviour change.** `cargo test -p earendel-host` is green (153 tests, 2 of them new). The
black-box differential `tests/rust_port/task_loop/http_diff.py --slow`, run with the fixed binary
against the Python module, gave 84 scenarios with 0 differences. Its end-of-run Rust RSS is now
9.4 MiB, against the 69–72 MiB recorded in the checklist.

## What remains (not leaks)

- **First-job cost.** About 50 MiB of the ≈ 58 MiB that the first job adds is compiled regular
  expressions (`pycompat::re`: one `LazyLock` per call site, compiled once). The rest is
  `regex_automata` search caches, kept in at most 8 pool stacks keyed by thread id. They fill in
  steps because the runtime starts a new thread per coroutine. That growth is bounded: between
  probes the live heap moved +0.1 MB, then +6.2 MB, then +0.07 MB. It explains the steps in the
  150-job run. Rust settles at ≈ 75 MiB of footprint against Python's ≈ 30 MiB. Smaller regex
  DFAs, or reusing coroutine threads, would lower that.
- **Not exercised here:** failed and cancelled jobs, clarification questions, attachments, the
  REA lane, Verification, the learning drain with a resident model, and several overlapping
  turns. The sweep runs only when no turn is active, so a turn stuck in ACTIVE would hold the
  table until it ends.
- **For the founder flows (S4, GPU block):** keep the signed app open through the five flows and
  read the footprint of `earendel-host` before and after (`footprint -p <pid>`, or Activity
  Monitor's Memory column). Expect ≈ 60 MiB after the first job and no steady rise after that.

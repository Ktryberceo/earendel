# Why the host accepted wrong programs in the S2 parity runs (2026-10-27)

## Question

S2 (Heavy, `qwen3.6:35b-coding`, commit `ab945ce8`, both hosts) delivered programs the hidden verifier
fails. The parity report counted 11 of 30 first-pass runs; counting the re-runs too, it is **14 runs**:
6 on the Rust host and 8 on the Python host. Why did acceptance, the checks and the review let each one
through? Which fixes would have caught how many?

Evidence: Rust `output/rust-migration/bench-rust/2026-10-2{6,7}/`, Python in the Rust session's parity
worktree `…/parity-wt/output/rust-migration/bench/2026-10-2{6,7}/` (history, job, verifier, project). Only
verifier verdicts and logs were read, never the verifiers' code. The two hosts reach the same verdict
for the same model replies (replay differential), so every cause below belongs to the product and
applies to both.

## The 14 runs

| Host | Task | Delivered because | Defect the verifier found | Could the request's examples show it? |
|---|---|---|---|---|
| Rust | hw-can-dbc-decode-node | stated example failed 4 times (real defect), then the acceptance cap delivered | wrong signal offset | **yes: the example itself failed** |
| Rust | hw-cobs-rust | 7 examples passed; oracle rejected (reason not recorded) | boundary (254 bytes, trailing zero), error exit codes | no |
| Rust | sw-csv-group-report-rust | example "failed" only because the host ran `build/app regione regione importo`; cap delivered | UTF-8 printed as Latin-1 | no (ASCII example) |
| Rust | sys-page-replacement-rust | host ran `build/app 3 3 --trace`, spec invented a full output from a partial example; cap delivered | totals printed after each trace | **yes: "the three final lines are…"** |
| Rust | sys-wordfreq-threads-rust | no runnable example (`<cartella>`), oracle rejected: nothing ran | panic on large input | no (needs a folder) |
| Rust | u05-python-mlp-circle | no examples; review traced 22 requirements and missed one | loss also printed at epoch 1 | a run would show it |
| Python | hw-cobs-rust | as Rust cobs | boundaries | no |
| Python | hw-modbus-rtu-rust | 1 example passed; oracle rejected | out-of-range register exit code; long response | no |
| Python | sw-kv-http-node | no acceptance (server); review blocked twice, then the review cap delivered | empty key gives 404, not 400 | no |
| Python | sys-page-replacement-rust | as Rust page-replacement | layout | **yes** |
| Python | sys-ustar-writer-rust | host ran `build/app main.rs test_folder output.tar` on a folder that did not exist; cap delivered | file modes | no |
| Python | ml-kmeans-python (re-run 2) | host ran `python3 kmeans.py kmeans.py …`; cap delivered | centroid not the mean (overlapping data only) | no (example passes up to label order) |
| Python | sys-wordfreq-threads-rust (re-run 2) | as Rust wordfreq | totals wrong at scale | no |
| Python | u05-python-mlp-circle (re-run 2) | no examples; review passed | no script with `__main__` to run | a run would show it |

## Causes, grouped

1. **The acceptance cap delivered after refusals (7 runs).** `ACCEPTANCE_BLOCKS_PER_JOB = 3`, then delivery.
   Across all recorded runs (`output/bench`, `bench-rust`, 2026-10-25..27), 10 jobs were delivered this way:
   6 the verifier passes, 4 it fails. **All 6 correct ones had been refused because of host bugs**: the
   doubled argument (k-means ×4) and hex text sent to a program reading binary standard input (sensor
   frames ×2). Of the 4 wrong ones, can-dbc failed a correct check; the others were masked by the same bugs.
2. **A host bug ran the program with a doubled argument (5 runs).** The acceptance spec model writes
   example values into `command` (`['cargo','run','--','regione']`, `['cargo','run','--','3']`,
   `['rustc','main.rs']`), and `program_argv` (my "fixed words" change, on main since `613fd807`) kept every
   word after the program. **Fixed in `b55c24ad`.**
3. **The spec turned a partial example into an invented full output (page-replacement ×2).** The request
   gives the 1st and 4th trace lines and the three final lines; the spec wrote a complete expected output,
   which even a correct program fails.
4. **The oracle was rejected, so no case beyond the stated examples ran (cobs ×2, modbus, wordfreq ×2,
   k-means-2: 6 runs).** The rejection reason was not recorded (now it is, `b55c24ad`).
5. **Nothing executable ran (wordfreq ×2: placeholder folder; u05 ×2, kv-http: no examples).**
6. **The static review missed a stated requirement (u05 ×2, ustar, kv-http).**

## Fixes, by runs they would have caught

| # | Fix | Caught here | Certainty | Where |
|---|---|---|---|---|
| F1 | Doubled-argument bug (`program_argv`) | enables F2/F3; stops 6 false refusals of correct programs | done, `b55c24ad` | `developer_acceptance.py`; Rust port |
| F2 | **Partial expectations**: the spec states only what the request states (`exact`, or `lines` that must appear, `last_lines`, `first_line`), never an invented full output | page-replacement ×2 | certain (checked on the retained program with the right command: its last three lines are not the stated ones) | spec schema + `check` |
| F3 | **No delivery past a stated-example failure** once F1, F2 and F4 remove false refusals: the cap then applies only to oracle disagreements; a stated example still failing at the cap ends the job as failed, sources kept | can-dbc, and page-replacement ×2 with F2 | certain for can-dbc; would have lost no correct program among the 6 (all were host bugs) | `developer_tools.acceptance` |
| F4 | **Binary standard input**: an example whose input is hex text for a program that reads bytes is also run with the decoded bytes; either matching passes | 0 here, removes 2 false refusals (sensor frames) | certain for the refusals | `run_program` |
| F5 | **Execute what the person will run when there is no example**: the host runs the delivered entry point once (script with `__main__`, `build/app` without arguments, a server on a leased port with one request) and refuses when nothing can run; the review gets the observed output | u05 ×2 (one certain: no `__main__`), kv-http possible | 1 certain, 2 probable | `developer_tools.finish`, review context |
| F6 | **The oracle judged fairly**: same argument shape and named file as the program, placeholder examples left out of its validation, one regeneration when rejected. Replaying the recorded oracles: k-means-2 and wordfreq were rejected for host reasons, cobs, modbus, page-replacement and ustar for the oracle's own bugs | k-means-2, wordfreq ×2 reach the oracle's cases; the rest depend on a better oracle | uncertain | `run_oracle`, `check` |
| F7 | **Materialise a folder placeholder** (`<cartella>`) with generated text files, then require exit 0 and output (crash check, like the run on the person's file) | wordfreq ×2 possible | uncertain (scale) | `run_program` |
| F8 | **Non-ASCII variant of the stated example** when output echoes input values (same values with accents and CJK; same output) | csv-report | probable | reuse `developer_variants` substitution |

Order of work: F1 (done), F2+F3 together (they are safe only together), F4, F5, then measure before F6–F8.
No bench task content goes into any prompt: the fixes change how examples are stated, run and compared.

Design and failing tests for F2–F6 (to be written in the Rust host after the switch): [plan.md](plan.md).

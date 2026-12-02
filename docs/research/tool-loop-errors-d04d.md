# Error repetition and Stop on RC d04d134f2ead

## Observed behavior

* In Firefly job `20261202T111403779Z-f95c688b`, journal rows 329 and 354 reported `file_too_large`. Rows 345–346 show the build/export error and nine passing tests. The final row (405) records cancellation after request 79. This trace also contains different commands and edits. Counting all 79 turns as repeated errors would be incorrect. The Cargo/export and launcher repair belongs to `aabdde85d`. The project ZIP requested after Stop and the Lua CLI runtime selection belong to separate delivery and admission changes.
* Rows 239–241 and 317–319 of the same journal show explicit stops of background commands 5 and 6. Each process ended with exit −9 and cancelled=true. Each successful status call recorded ok=true. The RC live row uses the status call's ok and reads stdout/stderr, although command_status supplies output/tail. A scripted unexpected exit 2 with a diagnostic produced a green row and empty output. A requested stop must still read as successful and report the process exit.
* A run-only job completed python_check on main.py before Stop. Its job facts contained the check and exit 0. With an unread correction queued, facts_at_stop returned empty facts and notes. The file stayed intact. The early return is in host/crates/job/src/tool_loop/finish.rs. The no-file early return in host/crates/host/src/developer_runtime/owned.rs also skips notes. Collect recorded facts and unread corrections on those paths, without rerunning the command, and render them when there is no new file. Regression-only commit `d563a6f29` covers the run-only job and the live row.
* The RC's existing guard warns two turns before eight turns with only refusals or repeats and unchanged files. The finish-limit test delivers the available files. The repeat-cache exemption for command_status lets new output arrive. A slow foreground command can move to the background and continue. All three are useful controls against a wall-clock limit.

## Correction in this branch

When an explicitly launched background command ended naturally and command_status had already read its failure, the RC still omitted it from the job facts. A scripted process printed “invalid input at row 7” and returned 2. At Stop the job had no fact for that command, although the status call had reported 2. The correction records that completed run through the same fact collector as a foreground command. An active poll records no result. Output paging reuses the recorded fact. A requested service shutdown keeps its existing treatment. The command's duration, the model's retry policy and the job deadline are outside this change.

## Decision on stopping

Keep the existing no-progress policy. In the 61-journal replay at `fefb33cee`, a second refused check would cut two jobs that later delivered media. In the cancelled game's trace, turns after the proposed stop at 19 also contained three successful new probes. A job that alternates file versions can benefit from stating which observation is cached, as implemented separately at `4e6744b6f`. A nominal saving from dropping the recorded suffix does not measure a speedup or a better delivery.

## Headless checks

The replay's ten deterministic controls ran without inference. Rust fixtures exercise the real job dispatch, background status, fact collection and live row formatting with a scripted process. This audit does not qualify a native build, model behavior after a warning, or a full release.

The completed-background Stop regression failed before the change at “observed command retained at Stop” and passed afterwards. Seventeen targeted Rust job tests passed on the corrected source, including the long-running and repeated-refusal controls. For the targeted binary, rustc 1.97.1 compiled the job crate against cached RC-qualification dependencies. The full workspace build and the native app were outside this verification. To repeat the new test through Cargo, run the following from host/:

    cargo test --locked -p earendel-job --lib stop_keeps_the_observed_failure

## Follow-up on the integrated 0.4.0 sources

The starting point was `f43660e0e`, including Lua/runtime, Cargo, ZIP-after-Stop and R3/R5. Its live-row, Stop fact collection and Stop message functions matched the code on which the two `d563a6f29` regressions failed.

The live row now reports the process exit, the diagnostic tail and whether a requested stop completed. The status tool still reports whether the poll itself worked. The Stop message carries recorded runs and pending corrections even when the job only ran commands or had no source to check. The captured diagnostic is redacted for display.

The headless workspace case runs two actual shell processes. The first prints a diagnostic containing an absolute path and exits 2. The second runs sleep and is stopped on request. The regression checks the live rows and the run-only Stop facts after both. The host regression checks the rendered message with a recorded failure, a private path and an unread correction.

Twelve targeted Rust tests passed (seven job and five host), including the saved-file download after Stop. All 28 localization checks passed. The real-process test inspected the rows emitted to the job's live sink. These were headless checks; the coordinator owns the native qualification and final merge.

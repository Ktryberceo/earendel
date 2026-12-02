# Python process results at Stop on 730a4c650

The job crate launched real Python processes in a temporary project. The probe waited for the process handle to report termination or, for a requested stop, for the Python script to write a readiness marker. It collected the subprocess report, the job's emitted live row and the Stop facts. The host then rendered the terminal chat message from those facts using a local chat transport fixture. No app, model or external service was used.

Two event orderings lose a completed Python failure from the Stop message:

| Event order | Observed process | Live status | Exit codes retained at Stop |
|---|---|---|---|
| Poll after successful completion | 0, stdout total=42 | Success, exit 0 | 0 |
| Poll after an unhandled ValueError | 1, traceback | Failure, exit 1 | 1 |
| Python terminates itself with SIGTERM | −15, cancelled=false | Failure, exit −15 | −15 |
| Request stop while Python is running | −9, cancelled=true | Requested stop succeeded, exit −9 | None |
| Request stop after Python already failed | 1, cancelled=false | Failure, exit 1 | **None** |
| Stop the job after Python failed, before the first status poll | 1, cancelled=false | No status poll | **None** |
| Run the corrected invocation of the same script after failure | 1, then 0 with total=42 | First poll shows the failure | 0 for the latest run |

In the two failure orderings with missing facts, the final chat message says that no runs were recorded before Stop. The source file remained present. The running-service stop has different evidence: its cancellation was actually requested and confirmed. The retry case retains the latest result for the script as designed.

In the late-stop case, command_status in host/crates/job/src/tool_loop/commands.rs excludes explicit background commands when the caller supplied stop=true, even though the completed report says cancelled=false. With no poll, run_tool_loop_inner calls stop_background, which takes all handles and disposes of their results. facts_at_stop can then only render what was recorded. Both functions are identical to the ones at b6330123e. This audit establishes defects present on the candidate and does not attribute them to its last commit.

The two Rust regression tests on this audit branch can be run from host/ with:

    cargo test --release --locked -p earendel-job --lib stop_keeps_finished_python

They expect the completed run and its true exit code to survive Stop. Commit `05126902b` contains the failing tests and the original measurements. The native GUI, signed archive and full release suite were not exercised.

[Captured process fields, emitted rows and complete rendered chat messages](results.json). All seven messages retained the unread user correction. The diagnostic path was redacted. A separate display blemish is visible in the ordinary failure excerpt: truncation and redaction leave the closing quotation mark missing.

Two runs of the seven-case probe agreed on exit codes, cancellation flags, live success flags and the retained exit codes. The two dedicated regression tests both failed at the final assertion on the empty Stop facts after checking the real process exit and stderr.

## Follow-up correction

The job records a background process's terminal report before dropping its handle. A late Stop leaves a completed process alone. An actual cancellation still appears as a requested stop in the live row and stays out of the list of natural exits. Recording a result leaves unread output available for paging. Before a new command starts, any earlier completed background result is recorded so a late poll cannot replace the retry's newer result.

The two Python regressions now assert a single matching fact with exit 1, failure status and the original diagnostic. A separate retry regression polls a successful second invocation before the failed first invocation and checks that only the successful result remains.

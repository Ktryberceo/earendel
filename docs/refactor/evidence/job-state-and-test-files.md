# Job state and test files, 2026-12-01

## R4 state access

On `7e44de315`, a call to `Job::st()` returned a mutex guard. A worker thread
entered a job, entered a second job, then re-entered the first job. With a plain
mutex the bounded regression failed after 5.01 seconds with
`nested job state access hung or failed: Timeout`.

`8189555e2` introduces a scoped accessor that records the job and caller on the
current thread. `0f69bc500` migrates the callers and makes the guard private.
There are zero `.st()` references in job/src after the conversion. The regression
checks both reported source locations and can acquire the same job after unwinding.

The isolated full job-library run on the changed code was stopped during
compilation to leave the machine available for the live qualification. The
coordinated integration build must run this regression and the suite.

## R6 file moves on 913c9b4c2

The workspace tracing adapter and its implementation were moved without editing
their bodies; the original public import path is re-exported. The runner is now
1,468 lines (formerly 1,677), and its tracing module is 219 lines. Restoring the
adapter at its original position and removing the module declaration and re-export
reproduced the exact runner source (SHA-256
`41db23798a685e5ba5668e04465a37293c6c6c7bad7004a19c3984c900eed650`).

The job test entry is now 559 lines (formerly 8,383). Twelve files group its
cases by feature, the largest at 1,045 lines. They are included in the original
module so the harness still registers its 245 test names under `job_tests::`.
The runner retains its 11 tests under `job_runner::tests::`. These counts were
verified on source, not a new binary. Joining the included files in order,
restoring the blank separators and the original relative paths for two fixtures
reproduced the exact original job_tests.rs (SHA-256
`5ca1724c392a23cd7ae009dc1ed98fa8fa7393cdffa4ea2d65a733b040cffc19`).
Both adjusted fixture references resolve to the original files.

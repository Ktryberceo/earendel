# Portable backend verification

Open verification from the app's Diagnostics settings. Choose Quick or Extended and start the run. The native panel shows progress, can request cancellation and can export a saved report to a chosen destination. The Rust runner exercises synthetic cases through the local backend. [Native panel](../packaging/VerificationWindow.swift) · [Runner](../host/crates/verify/src/runner.rs) · [Native backend](../host/crates/verify/src/native/)

| Profile | Schedule | What it exercises |
| --- | --- | --- |
| [Quick](../scripts/verification-fixtures/quick-v1.json) | 15 cases, 600-second dispatch budget | Arithmetic, structured extraction, context recall, short and long inputs, text/PDF/CSV artifacts, image input, model switching, cancellation, recovery and idle observation |
| [Extended](../scripts/verification-fixtures/extended-v1.json) | 48 cases, three cycles, 3,600-second dispatch budget | Repeats the quick operations with longer idle observation and additional recovery cases |

The fixture deadlines apply to this test suite. They are separate from the normal developer job. The runner uses a dedicated verification workspace. Admission and cancellation checks can stop a run or leave individual cases skipped. The backend checks actual content, structured results or retrieved artifacts against known expectations. The report distinguishes passed, failed, skipped, cancelled, timed-out and unobservable cases. A run can finish with failures.

## Reading and exporting the report

The [report format](../host/crates/verify/src/report.rs) records case outcomes and bounded measurements. The [exporter](../host/crates/verify/src/export.rs) creates the report archive. Partial results can be inspected, and missing observations stay visible. Runtime evidence associated with the verification run is described in [runtime diagnostics](runtime-diagnostics.md).

Results establish behavior of the prepared backend on the machine tested. Native rendering, attachment dialogs, fresh installation, restart, sleep/wake and another Mac require separate checks. Earlier package runs are recorded for [0.1.18](releases/release-0.1.18.md), [0.1.19](releases/release-0.1.19.md) and [0.1.20](releases/release-0.1.20.md).

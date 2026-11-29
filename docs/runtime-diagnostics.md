# Runtime diagnostics

In Settings → Diagnostics, choose the runtime archive and a destination. The native save dialog invokes the bundled Rust host's diagnostics exporter after confirmation. It reports success when the exporter exits successfully. The export works independently of the host's HTTP listener. [Window and exporter invocation](../packaging/EarendelWindow.swift)

## Storage and contents

The [diagnostics store](../host/crates/host/src/runtime_diagnostics.rs) keeps structured events in `RuntimeDiagnostics/events.jsonl` in the support folder. The retention window is 24 hours and the event-file cap is 4 MiB. Rotation can leave a request partially observed. The store and exporter allowlist fields, including generated correlation identifiers, event and outcome categories, bounded counts, resource observations and timings.

The ZIP contains `events.json`, `requests.json`, `summary.json`, `events.csv` and a readable summary. Chat transcripts, attachments, raw exception messages and project journals are outside this archive. The person chooses whether to share the exported file. [Archive writer and tests](../host/crates/host/src/runtime_diagnostics/zip.rs)

## Reading observations

A request can finish, fail, time out, be cancelled or remain partial or unobservable. A first-content event reflects an observation by the backend. A resident-model sample reports a loaded model at the time of sampling. Neither measures the instant a person saw text on screen. Counts of checks and reported outcomes describe the observed job. They cannot establish that the delivered work satisfies the request.

[Portable verification](portable-verification.md) uses synthetic cases and can include filtered diagnostics for one verification run.

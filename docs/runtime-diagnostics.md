# Local runtime diagnostics (EAR-002)

The native Earendel menu exports the last 24 hours to an explicitly chosen ZIP. The exporter uses bundled Python directly, independently of the HTTP listener, and performs no network requests. Cancelling the save panel does not invoke export. Writes use a private temporary sibling and atomic replacement: a failed export preserves the previous destination. Symlink destinations are refused. The UI reports success only after the exporter exits successfully.

## Stored data and privacy

`runtime_diagnostics.py` accepts fixed event/operation/model/tool/outcome enums, bounded numbers, internal version/build identifiers and generated random correlation IDs. It rejects other keys and values at ingestion and again at export. Unknown model/tool names are `other`. It never serializes the inbound request, raw service payloads, tools' arguments/results, chat/message/file/account IDs, paths, exception messages, environment or conversation/document content. The diagnostic request/session IDs are independent of account and chat IDs. Runtime step logging also drops the legacy identifying strings; old setup/runtime logs are preserved but never imported into this archive.

The private local `RuntimeDiagnostics` directory under Earendel Application Support holds `events.jsonl` (0600) and a lock; the directory is 0700. Events expire after 24 hours, with a hard 4 MiB event-file ceiling. Age cleanup occurs at write/export/startup and every minute while the runtime runs; when the app is closed no background deletion service is installed. Rotation can omit a request's beginning or terminal event. Exports are user-owned files and are not automatically deleted. A size-truncated or interrupted request remains partial; absence of events is not a passed check.

Concurrent exporter/runtime processes serialize reads and rotation using a file lock. Corrupt/unknown records are discarded or sanitized, counted in the export, and rewritten. Storage failures do not fail chat; the health payload exposes the current runtime's `diagnostics_storage_errors`. If storage cannot be read, export fails rather than producing a misleading empty report. There is no automatic remote transmission.

## Observation boundaries

Each completion receives a random request ID before context preparation. It records the operation classification, forwarding acknowledgement/status, changing lifecycle phases, first backend content observation, structured tool statuses, artifact verification, stop acknowledgement and exactly one terminal outcome. Duplicate submissions/replays have their own IDs and a replay outcome; they do not represent a second verified generation. Pending forwards, partial sessions and cancelled requests remain exportable. A request whose watcher is unavailable is `unobservable`, not succeeded.

`elapsed_ms` uses the monotonic clock from receipt by the task module; wall-clock UTC epoch timestamps select the 24-hour window. `first_content` is the first non-reasoning prose observed in the backend's saved-message polling (normally 0.4–2 seconds between polls), not a token's generation or native rendering time. Tool times reflect observed transitions, not unobserved tool-internal execution boundaries.

A read-only loopback sample per request independently queries Ollama's version endpoint (`service_available`), model list (`model_downloaded`) and `api/ps` (`model_resident`, observed model allocation/context when supplied). Failure to query a model state is null, not false. HTTP status from the chat service is a separate forward event. No sample triggers inference/preload. Configured context is identified separately from Ollama's observed context. Resource samples are peak RSS and cumulative CPU seconds for the backend sampling process plus free disk bytes; they are not total system utilization. Sampling failures do not fail the request.

`response_verified` means the existing response policy accepted a completed response, including the exact-calculation check or real file metadata/bytes when applicable. It is not a general semantic correctness guarantee. `completed` tool status and `verified` downloadable artifact are distinct observations. Native rendered-content timing, token/reasoning counts, throughput and general answer correctness remain unavailable; no estimate fills these gaps.

From 0.1.16, an accepted ordinary response is also saved and published with deterministic final text-block identities after provider shutdown. This remounts empty streamed blocks observed in the native Open WebUI 0.11.4 view, preserving the structured result. Failed publication is a failed request. Event acknowledgement still does not measure or certify native rendering; native acceptance is checked separately during release validation.

## Developer progress — R01 source increment, qualification open

The additive `step` fields `job_phase`, round/limit, received output/thinking bytes, cumulative started/completed/passed/failed checks and event/fragment ages contain only closed enums and bounded integers. Stream updates are throttled to at most one per second, with phase/check/final updates also recorded. Bytes count received UTF-8 fragments, never stored text; they do not measure useful work, tokens or semantic correctness. A silent stream advances ages without incrementing work counters. Fragment age is null until any fragment has arrived and is cumulative across job rounds.

The existing task-loop progress endpoint exposes the same snapshot plus phase elapsed time. The UI prioritizes outer terminal outcomes over the last active job phase; delayed polls cannot restore an older active state. Its changing elapsed-time line has no per-second live announcement. Stop/terminal private receipts preserve a compact sanitized snapshot; no model prose, source paths, chat IDs or credentials are added by this increment. Existing private source/evidence retention remains separate.

This source change does not retroactively recover missing metrics from the0.1.23 pilot. Its ordinary greeting timeout remains unexplained. Software checks do not qualify native display, ordinary recovery or model efficacy. Tests must set `EARENDEL_DIAGNOSTICS_DIR` before importing runtime modules, even when individual fixtures also supply an explicit temporary Store; synthetic events are never native pilot evidence.

## Archive and validation scope

- `events.json` and `events.csv`: allowlisted events for the window.
- `requests.json`: correlated terminal/partial outcomes, whether the start was retained, observed duration where available.
- `summary.json`: configuration, event/request/sample counts, outcome counts, invalid-record count and measurement limits.
- `LEGGIMI.txt`: readable explanation and counts.

Export does not run tests and cannot label unexecuted tests as passed/skipped. A caller may provide a generated `validation_run_id` to a Trace and filter `export --validation-run-id` to that exact ID; the optional hook is covered with isolated fixtures. No validation runner/UI or EAR-003 behavior is implemented. `EARENDEL_DIAGNOSTICS_DIR` isolates development/test stores; normal native use uses the private default directory.

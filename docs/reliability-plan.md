# Earendel — reliability technical specification

Recorded 2026-09-24. Supporting specification, not an ordered roadmap or a claim that these features have shipped. **Priority, status, ownership and the next task live only in [ROADMAP.md](../ROADMAP.md).** The sections below describe requirements, not execution order. Current distributed version: 0.1.13. The user reports that installation and the first answer succeeded on the receiving Mac; subsequent PDF creation required repeated requests. No remote device logs have been inspected.

## Product decision

Combine passive local runtime diagnostics with an explicit, portable, repeatable validation run. A 24-hour window is a retention/export filter, not an acceptance test. Keep updates manual via signed/notarized ZIP replacement in Applications for now. Defer a centralized updater (Sparkle or equivalent) to a separate task. Prioritize application correctness and tool execution before model training.

The target is to automate most reproducible validation, aiming for roughly 90% of execution and evidence collection. This is a design target, not a measured automation percentage or a promise to eliminate human UX assessment. The recipient should only replace the app, start a validation run when the Mac is available, and return its report.

## Runtime diagnostics (EAR-002)

- Extend existing setup diagnostics and task logs into bounded structured runtime events with a per-request correlation ID. Avoid raw prompts, responses, document content, file paths, account identifiers and credentials in real-user telemetry.
- Record app/build/runtime/model identifiers, configured context, requested operation, lifecycle states, terminal outcome, timings, tool outcomes and resource samples. Distinguish downloaded, resident, service available and response verified.
- Label first-content timing at its actual observation boundary; backend first content is not native rendered-content timing. Leave unsupported token/reasoning measurements unavailable rather than estimating them.
- Rotate storage by age and size. Expose export of the last 24 hours at any time, including partial sessions, and a report tied specifically to each validation run. No automatic remote transmission.
- Report what was tested, failed, skipped, cancelled, timed out and unobservable. A cancelled run still yields a partial archive. Package redacted JSON/CSV and a readable summary with configuration and sample counts.
- Close with tests for retention, privacy, failure/export paths and packaging, plus an exported report from the actual bundled runtime.

## Portable verification (EAR-003 and EAR-004)

User-facing entry point: “Verifica Earendel”, with progress, active case, elapsed time, Stop and final Show report. Proposed profiles: quick (about 10 minutes) and extended (60-minute budget, repeated operations plus idle/recovery periods). Budget is a maximum target, not a promise that every slow case fits; every case has a timeout and unfinished cases are reported.

- Use known synthetic documents, images and expected outputs. Create a clearly identified test session/work area; never use or delete personal chats/documents. Keep generated artifacts inside that area.
- Traverse the same Earendel application/module/tool path used by chat. Distinguish API integration coverage from UI rendering/download-dialog/native-window checks. Local developer UI automation supplements the portable runner; a backend reply does not prove a rendered attachment or an accepted save dialog.
- Cover exact arithmetic, extraction, follow-up context, short/long inputs within budget, a harmless tool, PDF/CSV creation and retrieval, image fixture, Light/Medium switching, cancellation followed by recovery, and idle/residency observations.
- Compare actual artifacts and structured results against expected results. No model-only judge. Parse PDFs and inspect expected content; an HTTP 200, a tool completion flag or a claimed filename is insufficient evidence of success.
- One inference at a time. Check running user tasks and memory pressure; refuse to start while busy, stop dispatching on user activity, and avoid terminating shared services. Never auto-download Heavy for a test. Report unavailable capability cases as skipped, never passed.
- Stop cancels only runner-owned work; terminal paths release locks and leave the app usable. Exclude automated system restart, login and sleep/wake claims unless independently performed. Do not ask the recipient to grant Accessibility just to run the portable backend checks.
- Acceptance: all required correctness cases pass, no false success or duplicate artifacts, cancellation/recovery succeeds, and an export exists even on failure. Report latency median and spread with sample counts; do not turn one host's timings into universal thresholds.
- Run the extended profile here after implementation. Use the same versioned suite on the receiving Mac to compare environments. An hour without failures proves only the covered cases/configuration.

## File actions — EAR-001; Heavy discovery — EAR-005

### File action regression

Screenshot evidence: two visible claims/instructions about a PDF precede the first visible write_file result/attachment. Current FILE_SYSTEM already instructs the model to call write_file. Current generic completion policy can accept visible prose without requiring the requested artifact. This is an identified code gap consistent with the screenshot, not a full root-cause determination from receiving-Mac logs.

- Carry an explicit requested-operation contract through each turn. Resolve follow-up requests from the conversation, while distinguishing “create a PDF” from “explain how to create one”.
- Before displaying a successful file-creation conclusion, require a successful structured tool result, an authorized retrievable artifact and consistent attachment metadata. Validate the artifact itself in automated tests.
- Do not stream unsupported success claims as final user-visible results while verification is pending. Show real task progress. Use bounded recovery for a missing/failed tool; otherwise show a truthful failure. Preserve idempotency so retries cannot duplicate the file.
- Keep Desktop saving explicit: current native Scarica opens a destination chooser. State “created in chat” versus “saved on this Mac” only when the respective event has actually succeeded. No invented operating-system/download instructions.
- Turn the screenshot scenario into a multi-turn regression: synthetic prior procedure, “generami un pdf con il procedimento ... desktop”, real downloadable PDF on the first action turn without user repetition. Verify final content and native save-dialog behavior separately.
- Extend with paraphrases, negated requests, a pre-existing attachment and ambiguous inputs so the solution does not merely match the screenshot wording.

### Heavy discovery

Always show Arc Heavy in the model area, with an explicit availability state: To download → Downloading → Installed → Loading/Ready as observed. Before installation, its action opens the existing optional download flow; it must not send an inference to a missing model. Show size/disk requirement, progress, cancellation/retry and an installed-state refresh. Keep Light/Medium usable; never auto-load Heavy after download. Verify missing/partial/installed cases without deleting personal model data.

## Model behavior evaluation (EAR-006)

Start with a versioned set of roughly 30–50 representative, verifiable cases derived from product actions and synthetic fixtures. Reserve unseen variants for regression evaluation. Compare one change at a time, same model artifact and parameters, across repeated runs. Record failures as new tests; do not automatically promote self-generated prompts or patches into a release.

Order: application/tool contracts → concise role instructions and examples → task-specific generation parameters/model routing → retrieval improvements for document collections when needed. Keep ordinary small attachments on the existing full-context path until a measured retrieval improvement is available. A Modelfile configures behavior and parameters; it does not train weights or repair service/cancellation faults.

Fine-tuning LoRA/QLoRA remains a later bounded experiment only for recurring, measurable behavior gaps that survive the previous layers. It requires curated training examples, separate validation/test data, resource measurements, conversion/import compatibility and regression tests of the deployed quantized artifact. No automatic training on private conversations. No complete-model training or runtime migration in this stage.

## Deferred distribution task

Manual ZIP replacement remains supported and tested with existing data/models. Later evaluate Sparkle with HTTPS hosting, signed/notarized archives, separate update-signing keys, appcast/release notes and an end-to-end upgrade test. Include service/version coordination and compatible data migrations; never assume replacing the app updates every running dependency. An updater-enabled baseline must first be installed manually. The updater is deferred under EAR-130; it is excluded from EAR-001 through EAR-006.

## Delivery gates and ownership

Use the session and release gates in ROADMAP.md. Implement only the selected task, run targeted tests and existing regressions, and use the portable suite once EAR-003/EAR-004 are implemented. Run native smoke checks from the extracted signed bundle for app delivery. Stop and fix a failing required gate before calling a release ready. Preserve raw evidence and compare against the previous run. Deliver one manual-update ZIP after the release gates, with a short summary and receiving-Mac validation instructions.

User effort: one installation/replacement, one start action for the automated check, one export handoff, and occasional feedback on usefulness/readability. Development, fixtures, repeated runs, regression analysis, packaging and report production are handled by the agent. Receiving-Mac UI acceptance and subjective answer quality still need observation.

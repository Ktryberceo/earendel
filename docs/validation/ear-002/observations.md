# EAR-002 validation — 2026-09-25

**Not delivered.** Implementation and diagnostic export gates passed, but the required native ordinary-chat/recovery gate failed. The distributed baseline remains **0.1.14**. EAR-002 remains the only next task. No EAR-003 or other feature was implemented.

## Scope and preservation

Started from `codex/ear-001-first-request-pdf`; inspected AGENTS/ROADMAP/specification, Git and running services before edits. Existing modifications to creative/reliability/video specifications, untracked AGENTS/planning/skill documents and output folders were preserved. Claimed EAR-002 on `codex/ear-002-runtime-diagnostics`. Implementation commit: `c8268e955c75645a455bb0893003af47e19fca0c`.

The idle extracted 0.1.14 window was closed normally. The app's existing setup mechanism switched only Earendel's task listener while idle when launching candidate/baseline. Docker and Ollama were not restarted; models were not removed. The original `/Applications/Earendel.app` and old release ZIPs were preserved. At closure the preserved 0.1.14 window and its matching task module are running, with no active requests. Baseline ZIP hash was rechecked unchanged.

## Automated and packaging evidence

- `tests-host.log`: 69 tests passed. New cases cover field/value allowlisting, actual archive membership, partial/cancelled outcomes, age/size/idle rotation, corrupt/oversized records, export resanitization, storage errors, atomic failure preservation, symlink destinations/store files, empty/run-filtered exports, single terminal event, first-content timing boundary, distinct service/model states, timeout/retry, cancellation and concurrent deduplication.
- Additional task module self-check passed. Its first attempt caught an exact expected-health-payload assertion missing the newly added storage-error counter; the assertion was updated and rerun successfully before the final build.
- `tests-bundled.log`: the same 69 tests passed with **bundled CPython 3.12.14**, run outside the repository at `~/Library/Application Support/Earendel/validation-runtime-final-0.1.15/suite`. Tests were copied there; `suite/scripts` points to the extracted app's real Resources. Both `PYTHONDONTWRITEBYTECODE=1` and interpreter `-B` were set; child processes inherited the environment. Fixture telemetry was isolated from real native telemetry.
- The initial host test store, created before explicitly isolating the test environment, was moved intact to `output/ear-002/initial-host-test-store` before native validation. The exported native archives therefore contain this candidate's actual runtime observations, not those fixture requests.
- `export-error.json`: the bundled CLI returned exit 1 and a fixed safe error for a nonexistent destination; no archive was produced. Automated fault injection additionally proves failed ZIP writes preserve an existing target and clean the temporary file.
- `notarization.log`: Apple Accepted submission `2ed63390-103e-4590-8138-ea45560088de`; stapling and validation passed.
- Final candidate: `dist/ear-002-final/Earendel-0.1.15.zip`, SHA-256 `219c0b9ae66be9b012317845d1d836c0df3aad26d55182c5224427cf444ce4b2`. The early `dist/ear-002` build is not the final candidate.
- Final ZIP extracted to `~/Library/Application Support/Earendel/validation-runtime-final-0.1.15/Earendel-0.1.15/Earendel.app`. `artifact.json` verifies relevant bundled files exactly match implementation source. `signature-after-use.json`: strict deep signature, stapled ticket and Gatekeeper **all passed after native use**, without modifying/re-signing the extraction.

## Real native export and PDF checks

- Background native launch initially showed a blank window after setup, as also observed in earlier release evidence. Activating the menu/returning to the app revealed the chat; a clean reopen was also exercised. This is an observation, not a diagnosed root cause.
- The new menu item **Esporta diagnostica runtime (24 ore)…** opens NSSavePanel with local-only explanation. Named an export `EAR002-cancel-export.zip` then cancelled; no such Desktop file was created.
- In native chat `27ceff59-d696-40f8-9a0b-ebc427e3185b`, the very first request created exactly one `EAR002-prova.pdf` card with Scarica and the canonical file confirmation. Opening the card/filename rendered the one-page PDF with the requested text: 200 ml, three minutes and DIAG-572. The WebUI Content tab had “No content”; the actual native PDF renderer showed the text.
- Cancelled the first native download: no file appeared in Downloads. Retried and saved `native-procedure.pdf` into this evidence folder. Its 692 bytes equal the authenticated download exactly, SHA-256 `0888eb067081b5cf1ac50da7182f145910e6fe4f9cf49cfeb8e800a40a8e50e6`. `native-download.json`.
- `native-runtime-first.zip`: created via the **packaged native menu**, followed by its “Diagnostica esportata” success alert. Inspected all five members; it includes the first real request, model/resource sample, structured tool statuses, byte-verified artifact and terminal event. The request had already finished by the time that export was saved; it is not claimed as partial.
- A subsequent native calculation displayed **391** for 17 × 23.
- Started a long PDF request, then exported **while it was still running** via the same menu. `native-runtime-partial.zip` contains two succeeded backend requests and **one partial** request. Then clicked native Stop; the request became cancelled in telemetry and produced no artifact. The transient native notice “Richiesta annullata.” was observed.
- `native-runtime-final.zip`: another genuine native menu export, inspected after the tests. 78 events, 7 requests, 7 samples: six backend-policy successes and one cancellation. Exactly one terminal event per request. These are **backend observations**, not seven passed UI tests. The native failure below is kept separate, consistent with the archive's explicit unobservable-rendering boundary.
- `archive-inspection.json`: checked all member contents against the actual local authorization token (without saving it), home directory, chat/message/file IDs and synthetic prompt/response markers; all absent. JSON/CSV contain no raw conversation/document data. Unknown fields/strings are excluded by schema. No archive is uploaded remotely.
- `live-replay.json`: replay of the completed first PDF request through the live packaged module returned no provider task, preserved the exact same attachment and left total authorized file count unchanged. This API check proves duplicate handling, not UI rendering.

## Failed native gate and controlled baseline comparison

After Stop, the native request “Rispondi soltanto con RIPRESA-572.” completed in backend history with the expected output, but the assistant message in the window was blank. The notification carried the response. Another ordinary request (PRONTO), a new conversation (RIPARTITO) and a clean candidate reopen with no PDF preview (PRONTO-TEST) reproduced the blank assistant-message shape. PDF canonical completion and exact arithmetic had displayed correctly. `native-regressions.json` retains only this synthetic test chat's history; no unrelated user chat was collected.

To avoid attributing this to telemetry without evidence, closed the candidate normally and launched the preserved final **0.1.14** app. Its existing setup restored the previous module revision (`2026-09-24.7`) while idle. A new native request for BASELINE-TEST again left a blank assistant message with action buttons; the notification showed BASELINE-TEST, and backend history contained that exact completed output. `baseline-comparison.json` records this control.

**Conclusion:** ordinary response rendering currently fails the required native gate on both candidate and baseline. Root cause is not established. No claim that EAR-002 caused it, that Stop recovery passed natively, or that it is fixed. The archived `response_verified` fields only attest to the existing backend response policy, never native rendering or universal answer correctness. Shipping the candidate would bypass an explicit user/roadmap gate, so it remains unshipped.

## Handoff

Resume EAR-002: isolate the blank-response UI/backend event-delivery issue sufficiently to satisfy the native chat/Stop/recovery gate, preserving the existing scope and services. If a repair genuinely requires new consequential product scope, record that dependency before implementation; no speculative frontend feature was added here. Then rerun the failed native gates and any checks affected by a source change; rebuild/notarize/re-extract only if the candidate changes. Update ROADMAP with delivery only after all required gates pass. No receiving-Mac verification was performed or inferred.

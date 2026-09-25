# EAR-003 quick portable verification — local evidence, 2026-09-25

Owner Codex, branch `codex/ear-003-quick-verification`. Only EAR-003 quick profile. Original dirty documentation/untracked assets, personal data, model files, installed Applications copy and old release ZIPs preserved. Docker and Ollama PIDs remained the same throughout; neither service was restarted. Receiving-Mac acceptance is separate.

## Implementation and negative-path evidence

- Versioned 15-case synthetic suite, private run workspace, dedicated archived backend chat, real application completion/tool/context/artifact/recall path and native start/progress/elapsed/Stop/report controls. No Accessibility requirement for the recipient's backend checks; developer native observations used CUA separately.
- EAR-002 traces are correlated by run. Reports never contain model prose, prompts, artifact bytes, personal paths/accounts or credentials. Native save-panel exports are atomic and remain available for partial/error runs.
- Host tests cover refusal when busy or memory/tasks are unavailable, concurrent starts, timeout/error/skip results, Stop and a later successful request, partial export, failed export preserving an existing destination, privacy allowlists, malformed PDF structures, absent dispersion for one sample and run-budget exhaustion.
- 83 host/bundled checks on the first release candidate; 87 host and final-bundled checks after the cancellation repair, including no recovery dispatch after an unacknowledged stop, no residency adjustment while unsafe, preserving timed-out outcome, and serialized cancellation after an observable response. Logs distinguish these builds.
- A real second start during a native run returned HTTP 409 `runtime_busy` (`busy-real.json`). Unit checks also cover an unrelated occupied backend and unknown provider-task inventory.

## Development findings retained

1. The installed Open WebUI transport is websocket-only. Initial polling admission failed and produced 15 unobservable cases with a saved error report. The runner now uses the same bounded Socket.IO/WebSocket handshake as the application's delivery probe.
2. A development run passed 11 cases but skipped the remaining cases under observed macOS memory pressure after Medium. A later development run passed all 15. These are development observations, not final-ZIP gates.
3. The installed Ollama adapter reapplies saved model `keep_alive`, overriding request parameters. The runner therefore uses Earendel's existing empty-request residency operation after owned tasks stop, checks for other provider work and verifies a short expiry. It never forces immediate model eviction or stops a shared service. Earlier development Medium leases were shortened only after both registries were checked idle; no model file was removed. `resource-lease-real.json` verifies the real operation.

## First final candidate — failed, not delivered

Source `74e4482`, artifact `dist/ear-003-final/Earendel-0.1.17.zip`, SHA-256 `3da8db82b43c7a68436e076f414ed1976dc2a4823c2195b62e77015d561fd16e`; Apple Accepted `04ed907b-6f8e-458c-ba0c-d130c9a299ca`. Extracted outside the repository at `~/Library/Application Support/Earendel/validation-ear-003-final`; all 83 bundled tests passed with `PYTHONDONTWRITEBYTECODE=1` and `-B`.

- Native run `3896e8e7698d481381d4b10e0ebd5995`: exported while running via NSSavePanel. Actual `native-partial.zip` has 7 passed / 8 unobservable cases, 73 correlated events and 9 diagnostic requests. The pending case is not a pass. Stop was then clicked during Medium: 10 passed / 5 cancelled, about 29 seconds. “Mostra report” opened the actual cancelled readable report in TextEdit. No new inference was used to open/export it.
- Following run `8d33365c61944adfa250252ccc57175d`: 12 passed / 1 failed / 2 cancelled. The automatic cancellation case issued Stop immediately after task-ID acknowledgement; stop was not acknowledged within the observation deadline. The implementation then attempted recovery, which timed out. This is a failed release gate, not an accepted run.
- Global task inventory was empty while the owned chat inventory still contained one task. A scoped stop retry acknowledged the request but did not immediately clear that index. At `2026-09-25T12:52:00Z`, both inventories were observed empty without any service restart (`stop-gate-observation.json`). A later scoped cleanup retry returned HTTP 200/stopped true (`delayed-cleanup-retry.json`). This does not reclassify the original failure or establish the upstream internal root cause.
- The actual error report remained exportable with the extracted bundled exporter: `candidate-error.zip`, 140 events / 17 requests. Both archives passed correlation, terminal-count and privacy checks. `signature-after-use.json` confirms codesign, stapling and Gatekeeper accepted, 1,707 bundle members unchanged, no added files and the preserved 0.1.16 ZIP hash unchanged. Signing success did not override the failed functional gate.

## Bounded correction

Source `51c5d5f` serializes Stop and residency adjustment, gives a newly acknowledged provider task up to five seconds to become observable before cancellation, requires an actually cancelled turn for the cancellation case, and blocks every later send after an uncertain stop. The native panel retains refusal messages and exposes retry-Stop while cleanup remains pending. It adds no runtime migration or shared-service restart. The first failed ZIP remains preserved.

## New final candidate

Source `51c5d5f`; Apple Accepted `4ed2de8f-8d4e-4afe-8b4c-d94a1ae1547c`; ZIP `dist/ear-003-final-verified/Earendel-0.1.17.zip`. Extracted outside the repository at `~/Library/Application Support/Earendel/validation-ear-003-verified`. All 87 tests passed from that external directory using its bundled CPython, `PYTHONDONTWRITEBYTECODE=1` and `-B` (`tests-bundled-verified.log`). Native gates and delivery evidence follow. This is the delivered candidate; the earlier failed ZIP is not delivered.

## Final native gates and delivery

- Full native quick run `7775e35b8755498e9a7da0fa998f71a4`: **15/15 passed**, 74,412.963 ms elapsed, cleanup released. Native active-case/progress/elapsed controls observed. Automatic owned cancellation acknowledged in 5,146.801 ms; subsequent recovery matched in 1,300.8 ms. The idle case has two samples three seconds apart, not a long-residency claim.
- Native final save-panel export `native-verified-final.zip`: 144 correlated events / 17 diagnostic requests. Actual archive inspected: privacy allowlists/correlation/one terminal per request passed. Case durations n=15, median 3,070.018 ms, range 545.152–25,763.37 ms, sample standard deviation 6,453.674 ms. These heterogeneous case times are not a model benchmark; individual case n=1 has no dispersion estimate.
- A separate native Start → Stop run `407e6ca09beb4e67bdce0e3885b64878` stopped at about six seconds, 2 passed / 13 cancelled, and re-enabled Start. Native partial/cancelled export `native-verified-stop.zip`: 25 events / 3 requests, inspected successfully. A new ordinary chat then visibly answered `RIPRESA-817` once.
- While a separate synthetic ordinary chat was actively generating, native Avvia verifica displayed “Verifica non avviata: il runtime è occupato.” No runner request was dispatched. The ordinary chat was stopped through its own native Stop.
- Typing a single `x` without submitting cancelled run `12966275192b48429828ac1307fa5a88`: 6 passed / 9 cancelled, later cases marked `user_activity`, cleanup released. `native-typing.zip` was exported with the local exporter and inspected (61 correlated events / 7 requests). Subsequent native request visibly returned `DIGITAZIONE-817`. An earlier submission-interruption check also returned `INTERVENTO-817` visibly. CUA paste alone did not establish an input-event observation; actual keyboard input did.
- First-action native PDF request created exactly one 922-byte attachment. Preview rendered expected `200 ml`, `tre minuti`, `NATIVO-817`. The preview initially remained visually blank and became visible after window resize; no fix for this existing layout limitation is claimed. Native Scarica → Annulla created no file; repeated Scarica → Salva produced the actual file. Authorized backend bytes exactly match the native download, SHA-256 `a40c0c3c4e7dd7c937881a7063bb2bcce0211e8c35dd8b9ef8c91b4fd28a5eb6`; PDF structure and expected text validated (`native-pdf-download.json`). The full runner separately verified production replay did not create duplicates.
- Post-use `signature-verified-after-use.json`: codesign strict/deep, stapler and Gatekeeper all accepted; 1,707 bundle files match the ZIP, no extra files/bytecode. Shared Docker PID 1301 and Ollama PID 49368 unchanged. Preserved 0.1.16 ZIP hash still matches its original record.
- **Delivered 0.1.17:** `dist/ear-003-final-verified/Earendel-0.1.17.zip`, SHA-256 `62a8b938b55ffd5a52e665d0682f520afaf1c25fa42435d864ba82f5b0417ef2`, source `51c5d5f`. Applications copy was not replaced. Manual ZIP installation policy remains. Receiving-Mac acceptance remains pending.

## Explicit limits

A backend result is not evidence of native rendering or a successful save dialog. Receiving-Mac checks remain unperformed. The occasionally blank window during background launch, noted at EAR-002 closure and seen before this task's edits, remains undiagnosed; this task does not claim a startup-layout fix. No fresh/offline-install, system sleep/restart/login, extended profile, Heavy UI, runtime migration or updater claim is made.

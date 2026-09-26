# EAR-005 validation — 2026-09-26

Owner Codex; branch `codex/ear-005-heavy-discovery`; final app source `0351b67`. 0.1.19 delivered after the conclusive gates below; 0.1.18 was preserved throughout validation. Pre-existing documentation edits and untracked assets preserved. Applications untouched.

## Inspection and automatic checks

Installed Open WebUI v0.11.4 provides `model-selector-…-button`; the native companion adds a separate availability action beside it. Existing optional setup runner, pull stream, diagnostics and native panel are reused. The backend rejects missing/unobservable Heavy before tools, residency or completion dispatch. No runner/memory policy was changed. Both portable profiles are nevertheless required because admission changed.

101 host tests passed, including a real local HTTP fixture and child-process interruption/retry, cross-process duplicate refusal, manifest bytes, disk refusal, absent/partial/error/installed/resident/inventory-loss states and rejection before dispatch. Synthetic fixture bytes do not prove a real Heavy download. Swift typecheck and candidate build passed.

## Real inventory and isolated pull plan

`inventory-before.json`: shared Ollama already has Heavy, 22,621,314,381 bytes, digest `6f7983cafbe272cbdd2d3e88a55bc1ff2e7677cd304e4cecbdb05584d7a69649`; only Light resident. Roughly 261 GB free after preparation. No shared model removed, edited or downloaded again.

A separate daemon on 11435 uses APFS copy-on-write copies of existing blobs/manifests. Only the copied Heavy manifest was moved aside within the isolated evidence directory. This enables actual native optional pull against a real Ollama daemon while reusing cached weights; it does not represent downloading all weights over the network. Shared daemon 11434 and Docker remain running. Native and terminal outcomes to be recorded below.

## Initial checkpoint — release gates were pending

Notarization, external final extraction/bundled tests, native Heavy and regressions, quick/extended terminal reports, post-use signature/Gatekeeper and artifact hashes are not established by the source tests. Known blank window/preview until resize is unchanged. Receiving-Mac verification remains separate.

## First candidate native results (superseded UI source)

External signed/notarized candidate passed 101 bundled tests, no bytecode writes. Native absent Heavy action opened the existing panel with 22.62 GB manifest size / 27.62 GB including reserve. Real backend absent completion returned 409 and provider tasks stayed empty (`native-isolated-absent.json`).

Native Scarica showed real per-part progress 0.00 → 0.01 / 21.72 GB; native Interrompi resulted in Download interrotto / Riprova. The isolated daemon had pruned unreferenced cloned Heavy blobs on its startup (originals unaffected), so this first interrupted pull transferred a small real partial layer. Restoring only the isolated APFS copies then allowed native retry to finish from cache. Actual `/api/tags` on 11435 established Heavy installed; `/api/ps` on both daemons established Heavy not resident (`candidate-heavy-after.json`). No full weight download from the network is claimed.

During native review, periodic refresh was found to sign in repeatedly. Source `58502d1` is superseded by the correction to reuse the native session. The candidate is preserved but not delivered; definitive extraction/tests/native checks follow.

For definitive cancellation, the copied manifest and copied largest blob were moved aside in the isolated evidence directory; the real partial remains for a resumed pull. Only isolated copies are moved; the personal manifest/blobs stay unchanged. After native interruption the cached copied blob will be restored, avoiding a full duplicate transfer.

## Intermediate verified package (`117dfe1`)

101 host and external bundled tests passed. Signed/notarized source `117dfe1`, ticket `312c1c2a-3574-440c-beb3-9b82da1e4499`; ZIP SHA-256 `bc5376317a65792cc169cdc7bd17b90ce14a2247e38e34fcdc76022f1ac099fc`. The old sign-in loop caused a real HTTP 429; Open WebUI code confirms 15 attempts per rolling three-minute window. No rate limiter was disabled or reset: after its natural expiry, Retry succeeded. New native polling reuses the existing session.

Native final-source-at-that-time Heavy: real progress 0.01 → 0.05 / 21.72 GB on isolated partial layer, concurrent second process refused before pull, native Interrompi, lock released, 23 partial files retained, then cached copied blob restored and native retry → Installed. Actual inventories and residency in `verified-heavy-progress.json`, `verified-heavy-stop.json`, `verified-heavy-installed.json`. Native Apri chat Heavy selected Heavy explicitly without a provider task or Heavy residency; returned to Light.

Native-started extended run `7210110c8ab84f4b8a6ebc8955054f31` was deliberately stopped for the Stop gate: 11 passed / 37 cancelled, 51.800 s, cleanup released, three actual artifact checks. Subsequent native chat visibly replied RIPRESA-HEAVY-819. This is not a completed extended suite.

Final small correction: an already-installed no-op pull now records installed persistently; later inventory removal shows absent instead of a false interruption. Setup's terminal message now describes automatic availability refresh. Source `2601790` supersedes intermediate packages; final delivery gates will be repeated on its ZIP.

The `2601790` package also passed 101 external bundled tests, but a final native-only error-recovery refinement retains Completa configurazione when installed files exist and the setup/configuration exit is nonzero. These intermediate archives remain preserved; only the final release archive will be considered for delivery.

## Conclusive release archive (`0351b67`)

Signed/notarized ZIP `dist/ear-005-release/Earendel-0.1.19.zip`, SHA-256 `467ea8b2887518b4789633a0d109999da2ce876d6afeff9d077f13d62172e6bd`; Apple Accepted `e16ab65d-140c-4573-8d99-5741c8365e4a`. Extracted outside repository at `~/Library/Application Support/Earendel/validation-ear-005-release`. All 101 bundled tests passed there with bundled CPython, `PYTHONDONTWRITEBYTECODE=1` and `-B`; pre-use manifest has 1,710 files. Host tests and native Swift typecheck passed independently.

### Native Heavy and actual inventory

From this exact extraction: visible Arc Heavy · Da scaricare beside the model selector, explicit panel with 22.62 GB manifest size / 27.62 GB including Earendel reserve. Actual missing-model completion returned 409, provider tasks unchanged (`release-heavy-absent.json`). Clicking the native model-area action did not select Heavy or send inference.

Native Scarica resumed the real isolated partial from 0.05 GB; per-part progression reached 0.10 / 21.72 GB. A concurrent process using the bundled preparation code was refused before another pull (`release-heavy-progress.json`). Native Interrompi closed the owned stream; actual status became interrupted, lock free, Heavy absent, 23 partial files retained (`release-heavy-stop.json`). Restored the isolated cached full weight copy, then native Riprova completed installation without a full duplicate network transfer. `/api/tags` on the real isolated daemon proves final installation; `/api/ps` on both real daemons proves no Heavy residency (`release-heavy-installed.json`). The native panel refreshed to Installato / Apri chat Heavy, while the main chat stayed Selected model: Arc Light.

These are actual native/setup/pull/backend observations with isolated inventory and partial files; they are not a claim of a complete 22.62 GB network transfer. Shared personal Heavy was already installed and never removed or redownloaded in its own inventory. The separate daemon was stopped after this test; final ordinary-runtime regression uses shared 11434. Shared Ollama PID 49368 and Open WebUI start time 2026-09-24T09:10:12Z were preserved.

### Portable profiles and native regressions

The complete extended profile was started natively from the final extraction, run `c03584641b24482da5325d8c814067dc`. Native partial report saved and inspected (`release-native-partial.zip`). Terminal results and remaining native checks follow; no PASS is inferred from start/progress alone.

Conclusive native-started extended run `c03584641b24482da5325d8c814067dc`: **48/48 passed**, 509,548.997 ms, cleanup released. Actual export/inspection: 561 correlated events, 54 terminal requests, 153 resource samples and nine verified artifacts (`release-extended.zip`, `release-extended-inspection.json`). All three repetitions passed, including Light/Medium/Light, PDF/CSV/file replay, cancellation/recovery and 30/90/180-second idle observations/recovery. Native panel separately showed finished / 48/48. Partial native export has 14 passed / 34 unobservable, 48 CSV rows and 157 events from this run only.

Conclusive native-started quick run `d9fc5bc85a86438692745ba249c41f9c`: **15/15 passed**, 68,988.467 ms, cleanup released. Export inspection has 158 events, 17 terminal requests, 30 samples and three verified artifacts (`release-quick.zip`, `release-quick-inspection.json`). Backend evidence remains distinct from the native chat/PDF checks below.

### Conclusive native chat/PDF/Stop

Native Medium selection visibly replied MEDIUM-819. New Light chat's first user message requested EAR005-nativo.pdf; one real attachment appeared on that first action. The actual native PDF page exposed “Istruzioni per l’uso”, “Versa 200 ml di acqua”, “Attendi tre minuti” and NATIVO-819. Native Scarica → Annulla left no EAR005-nativo.pdf in Downloads; repeated Scarica → Salva produced EAR005-native-download.pdf. Actual download is 743 bytes, SHA-256 `214d5503821094986c2e8bee800dcdf3aa281c886ed68de37fe1943fb4e6b7d5`, identical to authenticated backend bytes and receipt. Structure/text checked; exactly one receipt/attachment (`native-pdf-download.json`).

A subsequent native long-story request was stopped while generating. UI showed Richiesta annullata and provider task inventory was empty. The next ordinary request visibly replied RIPRESA-FINALE-819 once. No Heavy inference was needed. Backend replay/no-duplicate checks also passed in both complete profiles.

### Post-use integrity and closure

At 2026-09-26 17:48:59 UTC, strict/deep codesign, stapled ticket validation and Gatekeeper all passed (`signature-after-use.json`); Gatekeeper reports Notarized Developer ID. All 1,710 files exactly match the pre-use manifest, with no added/changed bytecode. Final ZIP hash and old 0.1.18 ZIP hash are unchanged. `preservation.json` confirms the five personal model names/sizes/digests unchanged, shared Ollama still PID 49368, Open WebUI still started 2026-09-24, and no listener remaining on isolated 11435. Applications unchanged.

EAR-005 is delivered as 0.1.19. Native cached/partial pull, a full network transfer, automatic fixtures, portable backend profiles and another-Mac acceptance are distinct. The known blank-window/preview-until-resize observation remains unrepaired; no receiving-Mac, fresh offline setup, OS restart/login/sleep-wake guarantee. Only EAR-006 is next, not started. ROADMAP.md is the authoritative closure/handoff.

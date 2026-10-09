# EAR-101 persistent release repair loop — 2026-10-09

Owner: Codex session `01a12011-fb9b-7a62-866e-a9a448689317`, branch `codex/ear-101-document-scope`. All final gates passed and 0.1.21 was delivered on 2026-10-09; prior baseline 0.1.20 and failed candidates remain preserved.

The user explicitly authorized diagnosis/correction/verification until closure. Their EAR-001 reference is interpreted as the active EAR-101; EAR-001 was already delivered. Preserve earlier failed candidates and all original fixture byte oracles.

## Preserved failure and repairs

r4 first native F01 terminated without an artifact after 90.842 s. Its diagnostic artifact-failed event proves absence of a verified result, not execution/failure of storage. Raw synthetic state is preserved in `output/ear-101/release-resume-2026-10-09/`. A subsequent diagnostic run recorded both a direct F01 receipt and an empty initial completion followed by a valid corrective receipt. No evidence establishes why the model omitted its first call.

A deterministic lifecycle defect was reproduced: an identical second empty completion was rejected solely because its snapshot matched the first, so the bounded recovery waited until deadline. The repair correlates initial and corrective attempts with their own task IDs, waits for authenticated task-registry completion, then rereads persisted output. Unobservable status cannot certify completion. One recovery and the original deadline/verification/permissions remain unchanged. Three added regression tests bring host coverage to 133 passing tests.

Scarica used a 30-second cache, including empty results, despite a five-second refresh. The cache is now shorter than one refresh interval. A regression reproduces a verified attachment arriving after an empty cached fetch. Same-name/message/branch identity remains enforced.

No model parameters, byte oracles or dependency/model installations changed. Arc Heavy layout and prior setup-copy fixes are included in r5. Evidence/source manifests/build/test logs: `output/ear-101/repair-loop-2026-10-09/`.

## Qualification

Final r8 extracted-bundle/native/regression/offline/post-use qualification passed; see final closure below. Because flow source changed, candidate-8 N07 remains historical and the isolated prepared offline gate is repeated. The new fixture is a copied synthetic database on an internal Docker network with only an allowlisted relay to the already-running host Ollama; it does not disconnect host networking or restart shared services. Receiving-Mac verification remains pending.

## r5 failure and r6 schema correction

The final extracted r5 F01 called the writer with explicit mismatching input. Native error rendered truthfully with no attachment; diagnostics recorded input_mismatch and confirmed cleanup at 13.674 s. The lifecycle correction avoided the earlier 90 s wait but did not solve model argument substitution. Failure/raw synthetic state preserved in native-F01-r5-failure.json.

The pinned Open WebUI 0.11.4 request-filter hook runs after resolving native tools. For the selected skill only, r6 narrows that resolved write_file schema to zero properties and no additional properties, with its bound-input instruction. It checks the original trusted contract, IDs and sole resolved writer. Generic exports keep path/content. Runtime writer substitution/ownership guards are unchanged. Host coverage: 134 tests passing, including schema narrowing, generic preservation and fail-closed tool/contract mismatch.

No model parameter change, retry increase or oracle relaxation. r6 qualification uses the copied isolated stack; original fixture and shared services are preserved.

## r6 native bytes and r7 text-card viewer

r6 backend 42/42 passed, cleanup released; 134 host and final external bundled tests passed. Native F01/Cancel/Save and next F02/Save in the same process produced exact 38/45 bytes without restart or resize. F01 Scarica appeared between 11.195 and 11.270 s after submit; final processing time is correlated separately. Its composer Heavy status is aligned beside the selector.

The upstream TXT modal displayed No content because it reads indexed content, absent for a writer attachment. r7 binds only an authenticated chat-owned TXT card to Earendel's existing byte-reading local viewer, using the same message/file identity as Scarica. It renders inert text through textContent; generic PDF preview remains unchanged. The JavaScript regression proves the second same-name card reads its own ID and preserves Unicode/literal HTML safely. r6 failure to preview remains preserved; native viewer qualification is repeated on r7. Backend/writer/filter sources are unchanged from r6's 42-case campaign.

The text-viewer audit also reproduced an existing out-of-order fetch race: A's late response could replace B's preview. r8 ties every response/error to the active preview generation and element. Its test resolves B before A and verifies both late text and late errors cannot replace B. No backend, writer, filter, input or model source changed from r6.

## r8 final-bundle observations

The final candidate is extracted outside the repository; native app PID 41829 and bundled task listener PID 41828 use isolated HOME/data and unchanged local Ollama. Source: frozen `source-r8.json` plus HEAD `d9a92db06a1247259ce7e9cfbd0237b0eedc0ada`, not a clean commit. Bundled Python runs with `-B` and `PYTHONDONTWRITEBYTECODE=1`: 134 tests pass, plus loader identity/cache/viewer/race and literal-input JavaScript checks. `r6-campaign-source-equivalence-r8.json` confirms all twenty backend resources are identical to the fresh 42/42 r6 campaign; r7/r8 only change the TXT viewer.

Final native F01/F02/F03 in one Light chat save exact 38/45/27 bytes, with distinct correct IDs despite the same `nota.txt` name. Cancel creates no destination. TXT cards display real local bytes; the saved Unicode and whitespace files were opened in TextEdit. Medium Stop renders cancellation, has no card, empties provider/turn registries, and its first subsequent F01 creates/saves the exact 38 bytes. Reversible removal of that owned fixture file yields the native `Download non riuscito` alert, no save panel; restore/retry saves the same ID/bytes. Empty input renders the useful validation error before dispatch (diagnostic request ID `3a7dc5092d344d669b9b377417a7dfba`); the first corrected request succeeds. Reopening the original chat retains all three IDs and repeats exact F01 download without regeneration. Ordinary native Light `LIGHT-307`, Medium arithmetic `391`, and first visible `RECUPERO-307` after typing interruption pass. Evidence: `native-r8/{txt-native-results,stop-result,recovery-save,download-error,pdf-and-reopen,invalid-input,negative-and-ordinary,typing-interruption}.json`.

PDF preview/Cancel/Save also pass: 771 saved bytes equal authenticated content, SHA-256 `7ba42ac915a2ce5fe8ace76ceb06b1cb3951fc9cf3e89050a31e0dfea686e512`. The old compositing limitation was reproduced: native AX had the panel/content while the screenshot did not; actual window resizing from 2112 to 4112 pixels made the PDF visible. This is a retained historical layout limitation, not a new fix or an unqualified no-resize claim. TXT byte checks and app control after each Save continued in the same process.

Native-started quick run `954df8f632ac433881afb48d3e705b0a` passes 15/15 in 74.619 s, cleanup released. The separate typing-interrupted run remains cancelled, never counted as a complete pass. Native-started extended run `cd60db25c08e424e91d27e6fca0b3da7` finished **48/48 passed** in 526.164 s, cleanup released; its raw final report is `native-r8/extended-final.json`.

### Scarica timing: processing and UI are distinct

Observer metadata samples every 250 ms and native AX samples bound each appearance. F01: native Scarica appears in (7.449, 8.334] s after submit; backend done/file first seen at 6.369 s, proving at least 1.080 s additional UI wait. F02: (7.992, 8.123] s; done/file at 4.618 s, at least 3.374 s additional UI wait. F03: (13.596, 13.693] s; done/file at 4.363 s, at least 9.233 s additional UI wait. Backend observations are sampling upper bounds, not exact execution duration; native calls can themselves take time. The residual post-completion delay is demonstrable and cannot all be called model processing. The 30 s stale-cache defect was removed, but this does not claim zero UI latency or establish every residual cause. Raw evidence: `native-r8/native-timing-backend.jsonl` and `txt-native-results.json`.

### Repeated prepared-offline N07

The flow changed, so candidate-8 N07 is preserved as historical evidence and this gate is repeated. Final Light F01 actual Mac save and Medium Stop/first recovery/actual Mac save occur while the isolated WebUI storage/provider fixture has no external route. An internal Docker network and allowlisted relay preserve only access to the existing local Ollama; no pulls/installations or shared restarts. Concurrent `offline-connectivity-r8.jsonl` samples deny both external IP probes while local chat and Ollama return 200. Host networking remains available; this proves the prepared isolated workflow, not a whole-Mac outage, fresh offline installation or receiving-Mac behavior. Exact identities/topology: `offline-environment.json`, `runtime-r8.json`, `identity-r8.json`, frozen source, served assets and r6 configuration.

## Final closure and delivery

All applicable deterministic/native/distribution gates pass. A fresh native Light chat `a3102e55-5fe5-4812-9587-320489c770d2` repeated F01/F02/F03 after the extended run. Direct screenshot review confirms real final text, all three cards and Scarica with no resize/reopen during the sequence; authenticated expected bytes match 38/45/27. This augments the earlier actual Mac-save and local-viewer proof. Records: `native-r8/visual-final.json`, `visual-F01.png`, `visual-F02-initial.png`, `visual-F03.png`, `visual-F03.ax.txt`.

Final runtime writer/filter and served loader/official brand assets match the extracted bundle (`runtime-source-final-r8.json`). The hand-built offline fixture initially omitted the production custom.css mapping (`docker-compose.yml:99`), leaving its black official marks uninverted on dark backgrounds. Its empty CSS was preserved and restored from unchanged final bundled brand/chat.css; no product-source change or backend flow change. During this additional inspection Command-R activated a synthetic F03 regeneration rather than reloading; it completed before Stop could act, and exact 27-byte output/idle state is recorded separately in `native-r8/additional-ui-observation.json`. It is not counted as a Stop gate, nor as the fresh no-reopen sequence. The proper earlier Stop/first-recovery gate remains independently evidenced.

After all use, strict/deep codesign passes, stapled ticket validates, Gatekeeper accepts as Notarized Developer ID, and all **1,711 file hashes/bytecode remain identical**. Original 28 ZIP hashes and frozen source hashes are unchanged. `post-use-r8.json`, `bundle-after-r8.json`, `delivery.json` preserve these results. The signed/notarized final ZIP was copied byte-for-byte to `dist/ear-101-release/Earendel-0.1.21.zip`, SHA-256 `0100a96584a63fe39799cafb049b9584d4c8481b4f3fb2208e3fc5b56060ef24`.

Owned validation app/listener 41829/41828 and copied offline containers/probes stopped after idle; fixture database/files and all candidate ZIPs retained. Original fixture listener 54594 and shared native Ollama 80798 remain alive. No personal app replacement, dependency/model install or shared-service restart. Earlier r4 automatic background launch caused by a vanished validation process is bounded in the preserved resumption evidence; it was stopped by exact owned PID, and is not represented as an isolated launch. The final r8 run used the held isolated HOME/source throughout.

EAR-101 is **delivered 2026-10-09** in the same change set as ROADMAP/CHANGELOG/README/[release record](../../release-0.1.21.md). Closure owner Codex/session/branch as above; active ownership cleared. Exactly one next task: EAR-102 scoping only. Remaining limits are the measured residual UI wait, historical PDF compositing, fresh offline installation and receiving-Mac verification pending; none is represented as fixed or tested beyond the evidence.

# Earendel 0.1.21 — delivered 2026-10-09

EAR-101 is delivered: `document.text.export@1.0.0` turns one explicit literal block into one verified UTF-8 TXT attachment, with native preview and chosen-destination save. The user-requested Arc Heavy composer alignment is included. Applications was not replaced; update remains manual.

- ZIP: `dist/ear-101-release/Earendel-0.1.21.zip`.
- SHA-256: `0100a96584a63fe39799cafb049b9584d4c8481b4f3fb2208e3fc5b56060ef24`.
- Source: branch `codex/ear-101-document-scope`, HEAD `d9a92db06a1247259ce7e9cfbd0237b0eedc0ada` plus frozen dirty-source manifest `output/ear-101/repair-loop-2026-10-09/source-r8.json`. Existing work was preserved; this is not identified as a clean new commit.
- Closure owner: Codex, session `01a12011-fb9b-7a62-866e-a9a448689317`.
- Prior baseline 0.1.20: preserved SHA-256 `de4286e78a4bc46a577d2841d88fc94ad6208a33e288b9dc2e1c2275331e7fa6`.

## Required gates

| Gate | Final evidence |
|---|---|
| Frozen contract/oracle and automated regressions | 134 host and 134 extracted-bundle tests pass; `-B`, `PYTHONDONTWRITEBYTECODE=1`, outside-repository harness. Loader identity/cache/viewer/race and literal-input JavaScript checks pass |
| Real TXT backend | Fresh r6 42/42 F01–F07 × three repetitions × Light/Medium; all twenty backend resources byte-identical in final r8, explicit source-equivalence record. No oracle, model parameter, deadline or retry increase |
| Native affected flow | Final extracted r8: exact F01/F02/F03 Mac saves (38/45/27 bytes), Cancel leaves no destination, TXT byte viewer and TextEdit inspection, same-name identity, Stop/no card/first recovery and exact save, invalid input, reversible download failure/retry, chat reopen/repeat same-ID save. Additional fresh visual F01/F02/F03 sequence renders final text/cards/Scarica without resize/reopen |
| Native regressions | PDF preview/Cancel/Save with 771 bytes equal authenticated content; ordinary Light/Medium replies; actual typing interruption and first visible reply recovery. Quick 15/15 in 74.619 s; extended 48/48 in 526.164 s, all passed, both native-started with cleanup released |
| N07 prepared isolated offline | Repeated on changed flow: native Light F01 save and Medium Stop/first recovery/save while external probes are denied in the isolated backend, with local chat/Ollama accessible. Host internet remains available |
| Native Heavy layout | Sidebar open/closed alignment and optional panel open/close on final r8; no Heavy inference/download |
| Signing/notarization | Developer ID signature; Apple Accepted submission `37007a42-8620-445f-8160-fcefa6150710`, ticket stapled |
| After use | Strict/deep codesign, ticket validation, Gatekeeper `accepted`, `source=Notarized Developer ID`; all 1,711 files identical, no added/changed bytecode, final ZIP hash unchanged |
| Preservation | Original 28 ZIP hashes unchanged; failed r3–r7 candidates retained. Personal data/models/app and shared services preserved; only owned validation resources stopped |

## Measured waits and limits

Native Scarica appearance after submit is bounded by observations: F01 (7.449, 8.334] s, F02 (7.992, 8.123] s, F03 (13.596, 13.693] s. Backend done/file was first observed at 6.369/4.618/4.363 s respectively, proving additional UI waits of **at least 1.080/3.374/9.233 s**. These are sampled observations, not exact execution durations. The old 30-second stale cache is corrected; residual UI latency and its full cause are not claimed eliminated.

The historical PDF compositing limitation was reproduced: AX content existed before visible pixels; actual window resizing made the preview visible. It remains a disclosed existing N06 limitation. The additional fresh TXT visual sequence passed without a resize/reopen during the sequence; that does not prove every startup/window state is fixed.

**Another Mac: pending for 0.1.21.** Local distribution gates do not establish receiving-Mac installation, update, sleep/wake, reboot or all lifecycle behavior. Fresh offline installation with missing resources is unverified. N07 proves the prepared isolated local workflow, not a whole-Mac network outage. No dependency/model installation, shared-service restart, runtime migration, cloud fallback or automatic updater was introduced.

## Evidence and handoff

Detailed repairs, preserved failures, byte oracles, native observations and timing: [final qualification](validation/ear-101/repair-loop-2026-10-09.md). The earlier [failed distribution attempt](validation/ear-101/distribution-2026-10-09.md) and [candidate-8 N07](validation/ear-101/n07-candidate8-2026-10-09.md) remain historical records, not final gate substitutes.

Raw root: `output/ear-101/repair-loop-2026-10-09/`. Key records: `identity-r8.json`, `source-r8.json`, `r6-campaign-source-equivalence-r8.json`, `r6-full/report.json`, `bundled-tests-r8.log`, `bundled-ui-r8.log`, `native-r8/*.json`, `native-r8/visual-F0*.png`, `offline-connectivity-r8.jsonl`, `runtime-source-final-r8.json`, `notarization-r8.log`, `post-use-r8.json`, `bundle-before-r8.json`, `bundle-after-r8.json`, `delivery.json`, `owned-cleanup-r8.json`. Authentication material is private fixture state and must not be distributed or committed.

[ROADMAP](../ROADMAP.md) closes EAR-101 on 2026-10-09, records the actually delivered baseline and exactly one next task: **EAR-102 scoping only**. No next runtime task was started.

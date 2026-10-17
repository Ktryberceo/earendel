# Earendel 0.1.18 — EAR-004 delivery, 2026-09-26

Native **Verifica Earendel** now selects Rapido or Esteso. The extended versioned suite runs 48 cases across three cycles, observes 30/90/180-second idle periods and real recovery, with a maximum 3,600-second dispatch budget. No artificial hour-filling delay. Reports retain real results, raw case/model/repetition timings, resource observations and homogeneous statistics; unavailable cases are skipped. Scoped Stop, uncertain-stop quarantine and EAR-002 privacy remain in force. Backend checks need no Accessibility permission and never transmit reports automatically.

## Delivered artifact

- ZIP: `dist/ear-004-final/Earendel-0.1.18.zip`.
- SHA-256: `390f16dcfc412b21a1729b8031295bf39d95a1c889c7a715481727b387411eff`.
- App source `9bdb82b`; recipient instructions `4afd3d0`; branch `codex/ear-004-extended-verification`.
- Apple notarization Accepted: `e370b83c-76db-4e2a-97b0-203aa1ef3ecd`. Definitive ZIP repackages the exact notarized app with refreshed outer instructions.
- Manual replacement policy; the existing Applications copy was not replaced. 0.1.17 and all earlier ZIPs remain preserved.

## Gates and evidence

[Detailed observations](validation/ear-004/observations.md) distinguish development, earlier candidate and definitive package.

| Gate | Definitive-package observation |
|---|---|
| External extraction / bundled runtime | All 94 tests passed outside repository using bundled CPython 3.12.14, `PYTHONDONTWRITEBYTECODE=1` and `-B` |
| Native extended entry and real execution | Run `b446bac516324f3bb4bf5a71f498f46e`, 48/48 passed, 482.750 s, cleanup released |
| Raw results / resource / artifact inspection | 561 correlated events, 54 terminal requests, 153 samples, nine byte/hash/content artifact checks; actual native partial/final exports inspected |
| Quick regression | Native run `67dcd8a891a84115993b65879e4b8146`, 15/15 passed, 61.849 s |
| Stop / activity / recovery | Native Stop and keyboard interruption, released cleanup, actual cancelled exports, subsequent visible ordinary replies |
| Native PDF / download | One real PDF on first request; actual preview, Cancel and Save; exact 1,131-byte download/hash/PDF structure/text, one attachment |
| Integrity after use | Strict/deep codesign, ticket validation and Gatekeeper accepted; 1,708 files unchanged, no added bytecode; final ZIP hash unchanged |

The first bundled test invocation missed a fixture process-start deadline; its failing log is retained separately. Subsequent external bundled checks passed; no unsupported root cause is claimed.

## Limits and recipient check

The known occasionally blank window/preview until resizing was reproduced and is **not fixed**. Portable backend results do not certify native rendering/download dialogs. Another-Mac verification remains separate; neither sleep/wake, restart/login nor fresh offline installation was simulated or certified. Timings describe this Mac/configuration only. No Heavy/UI, runtime migration or updater work is included.

After manual installation, use Earendel → Verifica Earendel… → Esteso → Avvia verifica; export the report to compare the same suite/configuration and individual case/model statistics. Receiving-Mac native chat, preview/download and Stop/recovery observations should accompany that report separately. Do not run another inference client concurrently.

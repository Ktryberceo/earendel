# Earendel 0.1.15 — delivered with known native rendering limitation

Adds bounded private runtime events and native local export of the last 24 hours. See [runtime diagnostics](runtime-diagnostics.md).

69 host and 69 final-bundled tests, native diagnostic archives, PDF creation/open/download, byte matching, replay/idempotency, notarization and after-use signature/Gatekeeper checks passed. **The native ordinary-chat/Stop-recovery gate did not pass**: responses were present in backend history and notifications but absent from the assistant bubble. A controlled run also reproduced this on preserved 0.1.14; root cause remains unestablished.

**Delivered on 2026-09-25 at the user’s explicit request after disclosure of the failed native gate.** This delivery exception does not mark the gate passed or EAR-002 complete. The previous 0.1.14 ZIP is preserved for rollback. Evidence, archive hashes, limitations and remaining work: [EAR-002 validation](validation/ear-002/observations.md). No other Mac was tested. EAR-003 remains unstarted.

Artifact: `dist/ear-002-final/Earendel-0.1.15.zip`; SHA-256 `219c0b9ae66be9b012317845d1d836c0df3aad26d55182c5224427cf444ce4b2`; implementation source `c8268e955c75645a455bb0893003af47e19fca0c`. Hash, strict signature and Gatekeeper were rechecked at delivery. Quit Earendel and manually replace the app in Applications; preserve Application Support and installed models. No local app replacement was performed by this delivery.

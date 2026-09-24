# Earendel 0.1.15 — EAR-002 candidate, not distributed

Adds bounded private runtime events and native local export of the last 24 hours. See [runtime diagnostics](runtime-diagnostics.md).

69 host and 69 final-bundled tests, native diagnostic archives, PDF creation/open/download, byte matching, replay/idempotency, notarization and after-use signature/Gatekeeper checks passed. **The native ordinary-chat/Stop-recovery gate did not pass**: responses were present in backend history and notifications but absent from the assistant bubble. A controlled run also reproduced this on preserved 0.1.14; root cause remains unestablished.

**Do not distribute this candidate.** Baseline remains 0.1.14. Candidate evidence, archive hashes, limitations and remaining work: [EAR-002 validation](validation/ear-002/observations.md). No other Mac was tested. EAR-003 remains unstarted.

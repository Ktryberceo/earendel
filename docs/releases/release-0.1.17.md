# Earendel 0.1.17 — EAR-003 quick verification

Delivered 2026-09-25. Source `51c5d5f`, branch `codex/ear-003-quick-verification`, closure owner Codex. Only the quick profile was implemented. EAR-004 is the next task and has not started.

Artifact: `dist/ear-003-final-verified/Earendel-0.1.17.zip`

SHA-256: `62a8b938b55ffd5a52e665d0682f520afaf1c25fa42435d864ba82f5b0417ef2`

Apple notarization: Accepted `4ed2de8f-8d4e-4afe-8b4c-d94a1ae1547c`.

Choose **Earendel → Verifica Earendel…** for native Start, active case/progress/elapsed time, scoped Stop, readable report and local ZIP export. A versioned synthetic suite exercises the actual app backend and EAR-002 diagnostics, with deterministic structured data/artifact checks, bounded execution and explicit unavailable/incomplete outcomes. [Usage and limitations](portable-verification.md).

## Release gates

- Final ZIP extracted outside the repository at `~/Library/Application Support/Earendel/validation-ear-003-verified`.
- 87/87 host and extracted-bundle tests, with bundled CPython, `PYTHONDONTWRITEBYTECODE=1` and `-B`; timeout/error, refusal, partial export, privacy, cancellation quarantine and recovery coverage.
- Native full run: 15/15 passed in 74.413 seconds, actual final report inspected. Native Stop and partial export, busy refusal, keyboard-activity cancellation and subsequent visible replies verified.
- First-action PDF, actual preview, native save/cancel, exact downloaded bytes and replay without duplicates verified. Preview needed a window resize: the known layout limitation remains.
- Post-use codesign, stapling and Gatekeeper accepted; all 1,707 bundled files unchanged and no additional bytecode. Previous 0.1.16 ZIP preserved unchanged. No shared Docker/Ollama restart or Heavy download.

[Detailed evidence and failed-candidate history](validation/ear-003/observations.md). The first final candidate failed early cancellation and was not delivered; its evidence is retained separately. The delivered source serializes Stop, waits for observable provider admission and prevents later dispatch after an uncertain stop.

## Boundaries

The runner verifies backend behavior without recipient Accessibility access. Native rendering and save dialogs were observed separately on this Mac. Receiving-Mac validation is pending. The occasionally blank background-started window/preview remains undiagnosed and is not claimed fixed. No extended-profile, fresh/offline-install, sleep/wake, system-restart/login, runtime migration or updater claim is made. Update by manual ZIP replacement; the installed Applications copy was not changed during validation.

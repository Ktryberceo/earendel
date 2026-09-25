# EAR-004 extended verification — 2026-09-26

Owner Codex; branch `codex/ear-004-extended-verification`. Only EAR-004. Baseline remains delivered 0.1.17 until release gates pass. Existing documentation changes/untracked assets, old ZIPs, model files, personal data and installed Applications copy are preserved. No shared Docker/Ollama restart or Heavy download.

## Implementation

Native quick/extended selection; 48 sequential cases across three cycles, 30/90/180-second observed idle periods with a subsequent exact reply. 3,600-second dispatch budget, sum of case timeout caps 2,550 seconds. All production completion/context/tool/file/replay/cancellation paths and EAR-002 privacy/export boundaries are reused. Explicit suite hash/configuration, individual repetitions, raw resource samples and grouped statistics; different operations/models/outcomes/idle durations never share a timing aggregate. Stop quarantine from EAR-003 is retained.

## Automated checks

94 host tests pass (`tests-host.log`), including real HTTP profile-body parsing, invalid profile rejection, all 48 scheduled repetitions, quick after extended, partial 48-case export, idle Stop/user activity, idle timeout/resources, budget/order, grouped statistics/privacy; existing busy/memory/timeout/uncertain-stop/no-recovery guards remain green. This is harness evidence only.

## Development evidence

Development build `dist/ear-004-dev`, still labeled 0.1.17, is not a delivery artifact. Run `bad10ca3715849bbba7517851662b3d7` started via the authenticated app control endpoint; native panel separately observed active case/repetition/progress/Stop/report. Backend inference uses production task module, not a substitute endpoint. Final result pending. `dev-partial.zip` captures 14 passed / 34 unobservable while in the first idle period. Later source refinements split differing idle durations into separate timing groups, align the selector with an externally started active profile and add post-response resource samples; final-package evidence must use that source.

## Release gates

Pending: completed development run, final signed/notarized ZIP extraction outside repository, bundled tests, native-started full extended and quick runs, Stop/user intervention/report/download/chat/PDF regressions, actual exports and post-use integrity/Gatekeeper. Receiving-Mac verification is separate.

Known blank-window/preview-until-resize behavior remains undiagnosed and is not claimed fixed. Backend cases do not establish native rendering, accepted/cancelled save dialogs, another Mac, fresh offline installation, system restart, login or sleep/wake.

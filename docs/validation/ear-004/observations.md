# EAR-004 extended verification — 2026-09-26

Owner Codex; branch `codex/ear-004-extended-verification`. Only EAR-004. 0.1.17 was retained throughout validation; 0.1.18 is delivered only after the final gates recorded below. Existing documentation changes/untracked assets, old ZIPs, model files, personal data and installed Applications copy are preserved. No shared Docker/Ollama restart or Heavy download.

## Implementation

Native quick/extended selection; 48 sequential cases across three cycles, 30/90/180-second observed idle periods with a subsequent exact reply. 3,600-second dispatch budget, sum of case timeout caps 2,550 seconds. All production completion/context/tool/file/replay/cancellation paths and EAR-002 privacy/export boundaries are reused. Explicit suite hash/configuration, individual repetitions, raw resource samples and grouped statistics; different operations/models/outcomes/idle durations never share a timing aggregate. Stop quarantine from EAR-003 is retained.

## Automated checks

94 host tests pass (`tests-host.log`), including real HTTP profile-body parsing, invalid profile rejection, all 48 scheduled repetitions, quick after extended, partial 48-case export, idle Stop/user activity, idle timeout/resources, budget/order, grouped statistics/privacy; existing busy/memory/timeout/uncertain-stop/no-recovery guards remain green. This is harness evidence only.

## Development evidence

Development build `dist/ear-004-dev`, still labeled 0.1.17, is not a delivery artifact. Run `bad10ca3715849bbba7517851662b3d7` started via the authenticated app control endpoint; native panel separately observed active case/repetition/progress/Stop/report. Backend inference uses production task module, not a substitute endpoint. Completed 48/48 passed in 640.732 seconds; cleanup released. Actual export inspected: 516 correlated events, 54 terminal requests, 108 raw resource samples and all nine artifacts verified against bytes/hash/PDF structure/text/CSV rows (`dev-complete.zip`, `dev-complete-inspection.json`). `dev-partial.zip` captures 14 passed / 34 unobservable while in the first idle period. Later source refinements split differing idle durations into separate timing groups, align the selector with an externally started active profile and add post-response resource samples; final-package evidence must use that source.

## Release gates

Source `9bdb82b`; candidate ZIP `dist/ear-004-candidate/Earendel-0.1.18.zip`, SHA-256 `317182efcf4373ee5d8364097c24a802f0aa3622deba874ea08cc3cf70e5cd2e`; Apple Accepted `e370b83c-76db-4e2a-97b0-203aa1ef3ecd`. Extracted outside repository at `~/Library/Application Support/Earendel/validation-ear-004-final`. All 94 tests passed there with bundled CPython, `PYTHONDONTWRITEBYTECODE=1` and `-B` (`tests-bundled-external.log`); 1,708 files unchanged, no added bytecode (`package-before-use.json`). The first bundled test invocation from repository cwd missed a fixture child PID startup deadline (`tests-bundled.log`); its log is retained, and no root cause is established by the subsequent pass.

Native run `2d31184b3d0147e68273ac33c09a4969` was used for the Stop gate: native Stop during second-cycle Medium left 26 passed / 22 cancelled at 135.619 seconds, cleanup released and Start enabled; Mostra report opened the actual cancelled LEGGIMI in TextEdit. `final-stop.zip` was inspected (298 events, 32 terminal requests, six verified artifacts). Native partial export `final-native-partial.zip` inspected: 14 passed / 34 unobservable, actual archive correlates only that run. Concurrent second start refused HTTP 409 `runtime_busy` (`final-busy.json`). These candidate observations are separate from the definitive-package acceptance below. Receiving-Mac verification is separate.

Known blank-window/preview-until-resize behavior remains undiagnosed and is not claimed fixed. Backend cases do not establish native rendering, accepted/cancelled save dialogs, another Mac, fresh offline installation, system restart, login or sleep/wake.

## Definitive archive and extraction

Recipient `ISTRUZIONI.txt` still carried a 0.1.13 heading; it was updated for 0.1.18 profiles, native/backend boundaries, privacy, manual updates and the known layout limitation. The exact notarized app was repackaged without modifying any of its 1,708 files. Definitive ZIP `dist/ear-004-final/Earendel-0.1.18.zip`, SHA-256 `390f16dcfc412b21a1729b8031295bf39d95a1c889c7a715481727b387411eff`, extracted again outside the repo at `~/Library/Application Support/Earendel/validation-ear-004-verified`. All 94 bundled tests passed from that directory with bytecode disabled (`tests-bundled-verified.log`).

The earlier candidate app was closed normally. After both task inventories/cleanup were idle, only this session's earlier extracted task-module process was terminated so the final app starts its own bundled runtime; Docker/Ollama were not restarted. The new listener's executable/resources path was verified to be the definitive extraction. Native selector confirmed Esteso and native Avvia started full run `b446bac516324f3bb4bf5a71f498f46e`. CUA returned to the main window after dropdown selection; reopening the panel showed the retained selection. No unrelated window/focus fix is claimed. The completed result follows.


## Definitive-package results and inspected exports

Native-started extended run `b446bac516324f3bb4bf5a71f498f46e`: **48 passed / 48**, 482,749.801 ms, cleanup released. `verified-extended.zip` and `verified-extended-inspection.json` contain 561 correlated events, 54 terminal requests, 153 raw resource samples and nine verified artifact checks. All repetitions passed; homogeneous case/model/outcome groups have n=3 with median/min/max/sample standard deviation. Idle durations remain distinct groups with n=1: 30/90/180 seconds, respectively 7/19/37 resource observations. Residency was observed changing from loaded to unloaded; actual recovery replies passed. These are idle observations, not sleep/wake evidence.

`verified-native-partial.zip` was saved through the native dialog while running (30 passed, 18 unobservable); `verified-native-final.zip` was saved through that dialog after completion (48 passed, cleanup released). Both actual archives were opened and inspected. They identify the same run; the final has 18 separate timing groups. No synthetic artifact content is included in exported diagnostics.

After selecting Rapido natively, run `67dcd8a891a84115993b65879e4b8146` completed **15 passed / 15**, 61,848.583 ms, cleanup released. `verified-quick.zip` and inspection contain 158 events, 17 terminal requests, 30 resource samples and three artifact checks.

## Definitive native regressions

- Native early Stop, run `0bd181bd33d64575b4845ca2e6bceb03`: 15 cancelled, 3,713.405 ms, cleanup released, no pending cleanup. Actual native save `verified-native-stop.zip`; inspected `verified-early-stop.zip` has seven events, one terminal request and one resource sample. A subsequent ordinary native chat visibly answered `RIPRESA-818` once.
- After a long session pause the dev app was found running; it was closed normally while idle, and the definitive extraction reopened. Its task-module resources path and exact bundle manifest were rechecked before continuing native acceptance. No claim about why the app changed is made.
- Native-started quick run `6f5d901934e240eca6d358ce4700fac8` was interrupted by pressing `x` in the ordinary composer: six passed, nine cancelled with reason `user_activity`, 26,812.848 ms, cleanup released. `verified-user-activity.zip` was inspected: 70 events, seven terminal requests, 13 samples. Remaining cases were not dispatched. Submitting the subsequent ordinary prompt visibly produced `DIGITAZIONE-818` once.
- New native chat's **first request** created one `EAR004-nativo.pdf` attachment. Preview showed the actual procedure after resizing; the known initial empty preview remains. Native Scarica → Annulla created no download; Scarica → Salva saved the file. Download is exactly 1,131 bytes, SHA-256 `6bade893876ec8ac5fb263550ce1bff70c76663903cc5b554c74ed9d3ab4e3c1`, identical to the authorized backend bytes/receipt. PDF structure and text `200 ml`, `tre minuti`, `NATIVO-818` verified. One receipt/attachment, no duplicate from preview/cancel/save (`native-pdf-download.json`, `native-observations.json`). Production replay/idempotency also passed in each complete suite.

## Post-use integrity and delivery

`signature-after-use.json`, 2026-09-26 16:30 UTC: codesign strict/deep, stapled ticket validation and Gatekeeper all exit 0; Gatekeeper reports Notarized Developer ID. All 1,708 bundle file hashes exactly match the pre-use manifest. The bundled CPython encodings cache already present in the signed source is unchanged; no added bytecode or altered files. Definitive ZIP hash remains `390f16dcfc412b21a1729b8031295bf39d95a1c889c7a715481727b387411eff`. Preserved 0.1.17 hash remains `62a8b938b55ffd5a52e665d0682f520afaf1c25fa42435d864ba82f5b0417ef2`. Shared Docker PID 1301 and Ollama PID 49368 remain running; no shared-service restart, model removal/download or Applications replacement.

0.1.18 is delivered after these local gates. Another Mac remains untested. No claim of repaired blank-window/preview layout, fresh offline setup, OS restart/login/sleep-wake, or universal benchmark performance. ROADMAP.md records closure/ownership and the single next task; no EAR-005 implementation was started.

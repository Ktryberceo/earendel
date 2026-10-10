# EAR-102-D03 — Reconsider DEV qualification failed, preserved

2026-10-10; source `f3f46439e20217d9b571ffae6fcffbd9643c6bee`. This is a failed local DEV qualification, not a release or native acceptance.

HOST: 667/667 passed in 108.831 seconds. Full external bundled suite: 667 cases, one failure in 120.605 seconds. The frozen-source plus meaningful-test context margin was 115 bytes against the unchanged required 128; HOST margin was 133. The actual bundled executable path added 18 bytes to actor prerequisites. Full source, request and context limits were retained; the guard was not relaxed.

All five Swift files compiled, pre-test signature passed and the failed app retains exactly 1,738 sealed files with deep-strict signature exit 0. All 18 prior app manifests remain unchanged, including the earlier failed Selector. The failed Reconsider copy is preserved separately and was never opened or used for inference; the Context DEV remains the last qualified copy. No listener switch, new model request, data promotion or release occurred.

Next correction: only at the final actor context fallback, project host-selected executable paths to tool availability while retaining the complete path snapshot in host generation provenance. Preserve all other prerequisites, sources, negative feedback, history and runtime tool selection. Qualify a fresh Review Tools DEV after source checks; retain both failed copies.

[Raw failure and preservation record](../../../../output/ear-102/reconsider-dev-failed-2026-10-10/failed-qualification.json), [HOST log](../../../../output/ear-102/reconsider-dev-failed-2026-10-10/tests-host.log), [bundled log](../../../../output/ear-102/reconsider-dev-failed-2026-10-10/tests-bundled.log).

Overall D03/B03, D02 and D01 acceptance remains open. Distributed baseline remains 0.1.21.

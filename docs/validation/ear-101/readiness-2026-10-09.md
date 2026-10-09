# EAR-101 — bounded N07 readiness check, 2026-10-09

The user authorized proceeding if the work takes only a few minutes. This check did not execute N07 or change its acceptance criteria. No implementation completion or release is claimed.

## Current observations

- Branch: `codex/ear-101-document-scope`; the existing modified/untracked work remains present. Repository source files covered by the candidate-7 manifest still match their recorded hashes.
- The owned native fixture app is present but not running. Its listener and WebUI ports, 47421 and 47422, are closed; `earendel-ear101-fixture` is stopped (`Exited (143)`).
- Shared Open WebUI is healthy on 47322; native Ollama responds on 11434. The original app listener on 47321 is not running. Shared services were only inspected.
- Ollama now reports **0.35.1**. The prior complete skill campaign recorded **0.34.4** in `output/ear-101/current-full-2/configuration.json`. Historical passing results remain evidence for that recorded environment; no regression or compatibility failure on 0.35.1 was inferred or tested here.
- The owned internal Docker network exists, is internal, and has zero attached containers. No working offline environment preserving native Ollama access was established. The earlier probes that denied both internet and the provider remain unchanged evidence, not a fresh test or N07 result.

## Outcome and boundary

The complete native offline check is not ready to run immediately. Re-establishing the fixture and a proven local-only path still requires preparation; its completion within the user's short time window could not be established. No services were started, stopped or reconfigured, no network connection was interrupted, and no dependencies, models or releases were installed or produced. Changes in this check are limited to this record and ROADMAP.

N07 remains unverified. The same next task is to prepare and execute N07, capturing the actual current environment and preserving local provider/storage access while external networking is unavailable. A later coordinated host disconnection, if used, needs the local test procedure prepared beforehand; this check did not exercise that option. The distributed baseline remains **Earendel 0.1.20**.

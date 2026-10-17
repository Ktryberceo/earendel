# Earendel 0.1.19 — EAR-005 delivery, 2026-09-26

Arc Heavy is always discoverable beside the native chat's model selector. Its availability comes from actual Ollama inventory; installed and resident are distinct. The same optional download panel shows manifest-derived size, an explicit 5 GB disk reserve, actual per-part progress and interruption/retry. Cross-process ownership prevents duplicate Earendel pulls. Missing/unobservable Heavy is rejected before inference; installation never selects or preloads it. Light/Medium retain their existing paths and memory protections.

## Delivered artifact

- ZIP: `dist/ear-005-release/Earendel-0.1.19.zip`.
- SHA-256: `467ea8b2887518b4789633a0d109999da2ce876d6afeff9d077f13d62172e6bd`.
- App source: `0351b67`, branch `codex/ear-005-heavy-discovery`.
- Apple notarization Accepted: `e16ab65d-140c-4573-8d99-5741c8365e4a`; ticket stapled/validated.
- External extraction: `~/Library/Application Support/Earendel/validation-ear-005-release`.
- 0.1.18 ZIP preserved with unchanged SHA-256 `390f16dcfc412b21a1729b8031295bf39d95a1c889c7a715481727b387411eff`. All intermediate/older artifacts retained. Applications copy not replaced.

## Final-package gates

| Gate | Verified evidence |
|---|---|
| Automatic checks | 101 host and external bundled tests; bundled CPython 3.12.14, `PYTHONDONTWRITEBYTECODE=1` and `-B`; native Swift typecheck/build |
| Native Heavy | Absent action opens panel; actual manifest size/disk reserve; real isolated partial progress, duplicate refusal, native Stop/retry; actual final inventory, no Heavy residency, Light selection retained |
| Missing-model admission | HTTP 409 before provider dispatch; provider tasks unchanged |
| Extended | Native-started `c03584641b24482da5325d8c814067dc`, 48/48 passed, 509.549 s; cleanup released; nine actual artifact checks |
| Quick | Native-started `d9fc5bc85a86438692745ba249c41f9c`, 15/15 passed, 68.988 s; cleanup released; three artifact checks |
| Native regressions | Visible Medium response, Light first-request PDF, actual preview, Cancel/Save and exact download bytes; active chat Stop → Richiesta annullata → visible subsequent response |
| Post-use integrity | All 1,710 bundle files unchanged; no added bytecode; codesign strict/deep, stapled ticket and Gatekeeper accepted; ZIP hashes unchanged |

[Detailed observations](validation/ear-005/observations.md) separate synthetic tests, intermediate candidates, actual backend/native observations and conclusive package results. [Technical behavior](heavy-discovery.md) documents state, disk and coordination boundaries.

## Limits and manual installation

Personal Heavy was already installed. The native download test used a separate real Ollama daemon with isolated APFS copies, an incomplete inventory and real retained partial files; cached weights were restored before completion to avoid a full duplicate transfer. This proves the native real-pull/cancel/retry/inventory path, **not** a complete 22.62 GB network download. Personal models and shared services were preserved; the test daemon was closed.

The known occasionally blank window/preview until resizing remains undiagnosed and unfixed. Backend results do not prove native rendering on another Mac. Receiving-Mac verification remains pending; no fresh offline installation, login/restart/sleep-wake or universal performance claim. No EAR-006, runtime migration or updater implementation.

Install by explicitly replacing the application from the ZIP in Applications after quitting the running copy; keep data/models. This session did not replace it automatically. On another Mac, check Heavy's actual availability and native chat/PDF/Stop behavior, then run/export Verifica Earendel separately. An already-installed Heavy must not be downloaded again just to reproduce an absent case.

# Earendel 0.1.20 — EAR-006 delivery, 2026-09-28

A file request keeps its requested format when document content mentions other formats. Markdown and unregistered extensions now store the same fallback MIME type as their receipt, allowing the existing byte/hash/metadata verifier to accept correct attachments. No weaker file verification, model changes, extra generation, runtime migration, RAG or updater.

## Artifact identity

- App source: `8bb38c5`, branch `codex/ear-006-measured-behavior`.
- Delivered ZIP: `dist/ear-006-release/Earendel-0.1.20.zip` (byte-identical to the verified candidate).
- SHA-256: `de4286e78a4bc46a577d2841d88fc94ad6208a33e288b9dc2e1c2275331e7fa6`.
- Apple notarization Accepted: `c0171175-2b23-4bca-95a1-5c9c9be3a559`; ticket stapled/validated.
- External final-ZIP extraction: `~/Library/Application Support/Earendel/validation-ear-006-final`.
- 0.1.19 and 0.1.18 ZIPs preserved with unchanged hashes; Applications copy not replaced.

## Observed gates

| Gate | Evidence |
|---|---|
| Comparative development | Fresh v2 baseline 81/90 → candidate 90/90; PDF/TXT format family 0/6 → 6/6; Markdown 0/3 → 3/3; no regression |
| Reserved variants | Fresh baseline 18/30 → same frozen candidate 30/30; no reserved-driven repair; model/digest/parameter/fixture/driver constants matched |
| Host/final-bundle tests | 103/103 in each environment; bundled Python 3.12.14 outside repo, bytecode generation disabled |
| Native file output | First-action technical PDF, visible preview without resizing, native Cancel/Save, exact downloaded bytes; actual Markdown with exact multiline content and matching metadata |
| Native lifecycle | Visible Medium reply, Light active Stop → provider idle → successful visible response; truthful Heavy inventory, no Heavy residency; isolated absent/unobservable rejection regression |
| Verification Stop/export | Native Stop: 4 passed / 11 cancelled, resources released; real native partial ZIP export validated |
| Quick | Native-started final bundle 15/15, 71.049 s, cleanup released, three actual artifact/replay checks |
| Extended | Native-started final bundle 48/48, 533.086 s, cleanup released; nine actual artifact/replay checks and actual native final ZIP export |
| User activity | Native typing stopped a separate run with user_activity, cleanup released; subsequent visible INTERVENTO-006 reply |
| Post-use integrity | All 1,710 bundle files unchanged; no added/changed bytecode; strict/deep codesign, stapled ticket and Gatekeeper accepted after use |

[Detailed v2 observations](validation/ear-006/observations-v2.md) retain the separate backend/native/package boundaries. [V1 failed attempts](validation/ear-006/observations.md) remain unchanged. A prospective v2 corpus clarified punctuation/newlines with unchanged expected content; failed v1 responses were not relabelled. The earlier transient resource-release failure has not recurred in v2 completed campaigns; no root cause or universal elimination is claimed.

## Limits and manual installation

These are observations on this Mac. Receiving-Mac checks, fresh offline installation, login/restart/sleep-wake and universal semantic correctness remain unverified. The earlier intermittent blank-window/preview-until-resize observation remains historically undiagnosed; current native startup and PDF preview worked without resizing, and no layout fix is claimed.

Quit the running copy, extract the ZIP and manually replace Earendel.app in Applications. Keep data/models. On a receiving Mac, separately check native chat/PDF/Stop and run/export Verifica Earendel. This session does not replace Applications automatically or download Heavy again.

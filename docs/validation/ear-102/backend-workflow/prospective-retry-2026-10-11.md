# EAR-102-D03 — prospective retry after resumed native Save

11 October 2026, Europe/Rome. The task remains in progress; stable 0.1.21 is unchanged. This records a real failed request, not a completed backend acceptance.

## Campaign and observed result

The unchanged qualified Review Context DEV app (source `6a1e8d216f94ba82da56a4672b60fdbd9d0bccfe`) completed the previously pending native Save of the earlier successful 6,814-byte ZIP. A new prospective cycle then used native Rollback Cancel (all 58 project files unchanged) and confirmed Rollback: copied SQLite v1, generation 5, three original rows, prior v2 retained. Seven sources totaling 20,098 bytes and independent oracles were frozen before dispatch.

The same 641-byte current-user request, SHA-256 `973b52218b528a4bd53967e39fe8666a846814e5d2314328305940882e76a8fe`, was submitted through the native Medium chat. Actual chat `cc73e7eb-53bc-423a-a1cc-f33d046efd18`, assistant `cafdc7d2-6a10-4787-868e-1dfff99dde30`, model `qwen3.8:27b`; no model/settings/context/deadline changes.

The actual request terminated with `failed / local_model_timeout`: elapsed 420.006 seconds, first content 130.195 seconds, last content 419.504 seconds, 6,171 partial output bytes. No complete plan was admitted, no checks ran and no SQLite promotion occurred. All seven source files remained byte-identical; selected data stayed v1/generation 5. This does not satisfy first-successful-retry acceptance.

Observer session 94600 terminated with exit 0. The terminal-only freezer ran once after actual completion. All 1,740 sealed files remained unchanged and strict signature verification returned 0. The prepared positive physical verifier was **not executed** against this failed job; its existence supplies no positive evidence.

Redacted synthetic records: [terminal observation](../../../../output/ear-102/review-context-dev-2026-10-10/prospective-retry-2026-10-11/terminal-freeze/terminal-observation.json), [history](../../../../output/ear-102/review-context-dev-2026-10-10/prospective-retry-2026-10-11/terminal-freeze/history.json), [receipt](../../../../output/ear-102/review-context-dev-2026-10-10/prospective-retry-2026-10-11/terminal-freeze/receipt.json). No credentials or database binaries were copied into this evidence set.

## Native behavior and diagnosis limits

The native chat displayed the truthful timeout, a usable composer and an explicitly incomplete source ZIP: 7,531 bytes, SHA-256 `e5a8d7f22d6c59c8d47d6ad221294b5c624425c66c9cb987269eed8e25c1a94f`, file ID `efa6e2dd-fa0f-47e2-ba33-03e722bdb277`. Native Save of this new failed ZIP has not been verified. The previous successful 6,814-byte ZIP Save is a separate observed result.

**Subsequent native Save, 01:20 CEST:** Scarica opened the actual Save panel; a new filename and isolated destination were selected and Salva invoked. The resulting physical file is byte-exact with the authenticated 7,531-byte terminal ZIP. CUA timed out after Save and on follow-up AX/screenshot/rebind; return to the chat was not observed and is not a PASS. The idle app subsequently exited through ordinary Cmd-Q, with its native process absent; no forced termination. Listener2499 and shared services remained untouched. Post-save all1,740sealedfiles/deepstrict0 remained exact. [Physical Save proof](../../../../output/ear-102/review-context-dev-2026-10-10/prospective-retry-2026-10-11/native-save/proof.json), [ordinary Quit](../../../../output/ear-102/review-context-dev-2026-10-10/prospective-retry-2026-10-11/native-save/ordinary-quit-proof.json).

A post-timeout OS sample showed 64 GiB RAM, about 14.45 GB swap used, load averages 204.06/121.07/62.19 and 0.16% idle CPU. Shared compilation work was present. This is a measurement after failure, not a continuous inference trace or proven cause. Shared processes, models and services were preserved.

The initial resumed app returned empty accessibility text until the Projects panel was opened and closed. No screenshot was captured before that action, so this alone does not establish a visibly blank chat or an app rendering cause. The fixture reads a private session token whereas the production startup obtains a fresh authenticated session; token expiry in the fixture is not proof of a production login defect.

## Current correction and remaining gates

A bounded source correction is in progress: derive authority only from the current request when it explicitly requires preservation of all existing sources and execution of existing checks/migration. Request only a check plan, and reject source writes independently at the host boundary. Keep ordinary creation/repair, Rust and custom schemas conservative; do not reduce source context, bypass real checks/review/promotion or relax time limits and oracles.

No new native efficacy is claimed for this unqualified correction. Next: review targeted tests, qualify a fresh DEV app and repeat the actual native migration/recovery campaign. Generation Stop and the first subsequent successful request remain distinct from historical preview Stop proof. Full D03, D02, D01/Rust/Snake and prepared offline acceptance remain open. [Historical proof reuse limits](d03-evidence-reuse-2026-10-11.md).

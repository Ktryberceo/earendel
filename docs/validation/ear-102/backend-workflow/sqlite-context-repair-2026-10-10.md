# EAR-102-D03 — model SQL works on copied data; correction context repair

2026-10-10. D03 remains in progress. This checkpoint records usable generated SQL, independent physical-data proof and a failed native job. It does not close full backend/frontend acceptance or deliver a release. Stable 0.1.21 remains the distributed baseline.

## Actual native result and recovered output

Native unchanged-Medium retry `4649aef9-3eaa-44ee-ab7d-fafad59b3fcb`, assistant `bc3c6a9c-677d-433a-8cb5-1be2e47e6ef0`, ends **failed / project_context_too_large**. The selected model remains `qwen3.8:27b`, temperature0/thinkfalse/context32768, with the existing420s generation and900s total limits. No weights, inference settings, source fixture or acceptance oracle changed.

The first generation produced an actual399-byte `migration.sql`, SHA `3197146363ad278e700a06690a7286f20900b1a1e2c2c93da1691f6b12ef65c5`. The five existing application/test sources remain byte-identical. All existing nine Node tests and three syntax checks passed; a physical host migration stage also passed, producing v2 candidate SHA `5182e98d23716d974ae7bfa70c44e7983ef9b342130cba6be9a768a26d83b0c5`. No new migration tests were generated.

Static model review returned `finish:false`. Its long summary includes claims it later retracts, then raises the unchanged in-memory API and lack of migration-aware tests. The next actor correction could not be built because its context exceeded the existing guard. The review concern is retained; the external SQL proof does not substitute for a completed model review or requested tests. There was no final native promotion.

Actual native **Stato dati** refreshed after failure shows version1/generation1/contacts3. **Scarica → Annulla**, then **Scarica → Salva** were exercised. The saved5,833-byte ZIP equals an independent authenticated HTTP200 retrieval, SHA `8013619d2746706c04e2e8da66b72003593a6ed2a9979872864209c89a90fc97`. Its six source entries equal the frozen terminal files, plus one host report. No copied database, private or build output is present. Usable source recovery is verified despite the failed job.

## Independent physical-data result

The prospectively pinned production driver ran the exact terminal model SQL on a separate copy of the original synthetic physical SQLite database and **passed its SQL subset**. It first appended a deliberate fault only in a separate test workspace: the migration failed with the controlled actual `sqlite_error / 1 / SQLITE_ERROR`, with no promotion and unchanged v1 receipt, bytes and rows. The first retry using the exact original model SQL succeeded; staging alone did not promote, then the driver explicitly promoted its separate copy.

The resulting physical v2 preserves IDs1/3/9, names, original email bytes and all three rows; backfills SQLite `lower(trim(email))`; adds `canonical_email TEXT NOT NULL` without a default and a UNIQUE index. The old reader remains compatible. The old three-column INSERT, explicit NULL and duplicate canonical email fail with the expected NOT NULL/UNIQUE constraints. Mutating checks run on another verification copy and roll back. Repeating the same final promotion is idempotent.

This is an external copy, not the native selected project's current database. Native promotion, rollback and first native retry remain open. The driver measured zero API/native calls, zero remaining sessions/stages/locks/policies and unchanged original/model SQL; all1,738 sealed DEV files matched after use. Independent system PID reaping was not measured. Execution took0.785379s and exited0; full B03 remains OPEN.

## Host repair and verification

The failed DEV notice displayed an earlier static-review concern instead of the actual terminal context failure. Source now preserves distinct context-too-large, generation-timeout and total-deadline notices even when a prior concern exists; review and failure receipts remain intact. The existing runtime lifecycle suite passes69/69 in0.842s using configured HOST Python and bytecode-disabled discovery.

The baseline notice regression had four failures. An initial named-module invocation had27 test-harness import errors because the tests directory was absent from the import path; the correct existing discovery invocation passed without changing the harness. Both failed logs are retained.

The context overflow is reproduced with the actual six-source project and real Workspace prerequisites: the smallest existing fallback is29,124 bytes against the unchanged27,648-byte guard. The specialist owns an actor-only fallback for redundant successful-check metadata; its implementation/tests are still in progress and excluded from this root checkpoint. Complete request/source/API/schema bytes, failed checks and full history must be retained. No context-repair PASS is claimed. Native effectiveness requires a newly qualified DEV; the currently used sealedf9e9950 DEV and earlier qualified/failed apps are preserved.

## Continuation

Resume only EAR-102-D03: integrate and verify the bounded context repair, qualify a fresh sealed DEV, then let the actual unchanged Medium correct the retained project before observing review/final promotion/native rollback/first retry. D02 and D01/Snake remain open with every accepted requirement retained. No Applications replacement or release.

[Evidence](../../../../output/ear-102/sqlite-context-repair-2026-10-10/manifest.json), [actual terminal history](../../../../output/ear-102/sqlite-context-repair-2026-10-10/terminal-history-summary-1.json), [native recovered ZIP proof](../../../../output/ear-102/sqlite-context-repair-2026-10-10/native-terminal-save-1.json), [physical SQL subset](../../../../output/ear-102/sqlite-context-repair-2026-10-10/external-report-1.json).

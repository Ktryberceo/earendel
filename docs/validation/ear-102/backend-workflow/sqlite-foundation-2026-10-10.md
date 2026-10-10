# EAR-102 — copied SQLite foundation, 2026-10-10

A real closed SQLite file can be copied into the host-owned project data store, migrated in a physical sandbox stage, verified repeatedly without promotion, and promoted once through an atomic receipt pointer. Originals and immutable previous versions are retained. This qualifies the host foundation only: no native database selection or model-produced migration was exercised, and full B03/D03/EAR-102 acceptance remains open in ROADMAP.md.

## Implementation and data boundary

`developer_data.py` owns import identities/hashes, receipts, schema/count metadata, immutable versions, exclusive migration admission, transactional SQL execution, promotion recovery and pointer rollback. Binary data lives in `.earendel/data`; physical stages live in `.earendel-tmp/data-stages`. Both are excluded from source listings and both ZIP exporters. Ordinary generated Python/Node project code cannot read copied data or retained stages.

`Workspace.import_copied_data` and `rollback_copied_data` refuse active execution/API sessions. `stage_migration(data_id, expected_version, path='migration.sql', ...)` binds the host receipt version, SQL hash and complete source snapshot. It reuses the actual sandbox executor/process groups and limits the entire stage operation to at most 30 seconds. The stage-specific probe exercises canonical/other-stage read denial and source/SQL write denial before the runner starts. The immutable Python runner permits writes only inside its physical stage; the frozen SQL remains read-only. Promotion is separate from checks, source-bound, replayable once and recoverable after receipt publication interruption.

Host BEGIN/COMMIT and user_version increment remain outside model SQL. Limits: 8 MiB database, 128 KiB SQL, 64 statements, 30 seconds. ATTACH/DETACH, SQL transaction/savepoint control, PRAGMA, extension loading, triggers, virtual tables and temporary schema objects are rejected. These are explicit supported-format boundaries.

## Observed checks

- Final HOST full suite: **585/585 PASS**, 83.076 seconds.
- External source copy with the existing sealed app's bundled Python interpreter: **90/90 PASS**, 39.556 seconds (27 data +15 data/workspace sandbox +48 existing workspace tests). All 122 copied files matched the current source snapshot. This is interpreter/source qualification, not a newly built bundle or native affected-flow qualification.
- Final targeted HOST data/workspace sandbox: **15/15 PASS**, 5.467 seconds.
- Real SQLite v1 fixture: contacts IDs 1/3/9 and all original names/email bytes retained. V2 backfills lower(trim(email)) into NOT NULL canonical_email with UNIQUE index. The old three-column reader remains compatible; the old writer has an explicitly declared version boundary. Original SHA, prior versions and all three rows remain verified.
- Deliberate SQL failure rolls back the stage and preserves the current copy; first corrected retry succeeds. Stop during a real spawned runner leaves the current copy unchanged, reaps its PID and process group, and the first retry succeeds. Pre-cancel, total-stage timeout, stale SQL, copied capabilities and interrupted pointer publication have separate recovery checks.
- Repeated checks never promote; final promotion replay does not increment twice. A copied wrapper cannot discard the original capability or strand its admission lock. Binary data/receipts remain absent from actual exported ZIPs. No active leases, policies or test processes remain.

The timeout regression intentionally cancels during process startup; asyncio reports transport kill for HOST PID64213 and external PID63783. Both PID and PGID were subsequently absent. The mid-SQL Stop test captures the actual runner PID and asserts both absent before the first retry; its numeric PID is not persisted and is not invented here.

## Retained failed observations

The first specialist integration run passed 8/9; its precancel assertion incorrectly required no empty namespace rather than no physical candidate. The corrected gate still requires no candidate or data mutation. A subsequent run passed 1/10: the policy probe and SQL runner reused the same private environment directory, causing process_unavailable before runner spawn. Root corrected the probe to its own fresh child directory. These tool-history observations and their counts remain recorded in the earlier qualification report. A later root review added the discard-wrapper identity regression and retained the preceding successful 584/89 qualification as superseded evidence.

## Evidence and preservation

Final reports/logs/source hashes: [qualification-final.json](../../../../output/ear-102/sqlite-foundation-2026-10-10/qualification-final.json), [HOST log](../../../../output/ear-102/sqlite-foundation-2026-10-10/host-full-final.log), [external log](../../../../output/ear-102/sqlite-foundation-2026-10-10/external-foundation-final.log), [preservation](../../../../output/ear-102/sqlite-foundation-2026-10-10/preservation-proof-final.json). Build/setup/runtime fingerprint mappings include the new module for the next candidate; no installation was performed.

Existing native Partial Sources DEV remains 1,737 identical files with valid deep/strict signature. Its native code remains the prior 8ccd revision; none of these source changes were hot-patched into it. Stable 0.1.21 SHA remains 0100a96584a63fe39799cafb049b9584d4c8481b4f3fb2208e3fc5b56060ef24. Applications, personal data/models, shared Ollama/Docker and previous releases remain preserved. No new inference, model setting/weight change, app build or release occurred.

Native account/project-selected closed database binding, job metadata/check integration, final review-controlled promotion, actual model SQL, native rollback/first retry and the next candidate's affected-flow qualification are still required. The sole next action is maintained in ROADMAP.md.

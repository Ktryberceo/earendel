# EAR-102 — native-selected SQLite/job integration, 2026-10-10

Authenticated native project selection now binds a closed SQLite copy to an explicitly requested developer migration. The job executes generated migration.sql on a physical sandbox stage and promotes the selected copy once, only after current static review and authenticated archive upload/retrieval. Native copy/status/confirmed rollback controls compile. This is implementation/source qualification; a newly built app, actual native controls and model-produced SQL remain unverified. B03/D03/EAR-102 stay open in ROADMAP.md.

## Boundaries and outcome

The native controller resolves the selected data from a protected account/project reference; caller metadata and model plans cannot supply another data identity, version or path. Import requires explicit confirmation that the source file is closed in all applications. Data mutations retain global admission even if their native request is cancelled. Active developer work blocks new import/rollback.

Only a current explicit SQLite migration action activates the copied-data job. Discussion, negation, a project named migra-sqlite and a bare follow-up procedi do not authorize a durable migration. The ordinary transport schema/diagnostics omit sqlite_migrate; the host-enabled migration schema includes it. The host validates this permission again before any plan writes. Model and static reviewer receive actual schema/count metadata without row values or private paths. Review fingerprints include the selected generation/data/schema/hash and immutable host migration contract.

Node/Python/Rust checks remain ordinary sandbox checks. One mandatory SQLite stage runs last on the final source snapshot, even if the model omits it. Its capability stays host-only; inert proof metadata may enter feedback/history. Review failure, unchanged review cycles, cancellation and source changes discard the stage admission while retaining physical failure evidence. A successful job keeps the stage for final authenticated source upload; the binary database never enters the source ZIP.

Final promotion checks the source/review and selected-data binding again. Publication recovery never reruns SQL or advances twice. If a later Stop, final chat ACK, deadline or receipt write fails after pointer promotion, the receipt and user message retain the observed migration; rollback is available on the host. An unrecovered publication error reports that persistence is unconfirmed. Archive replay reads identical bytes, uses the owning turn guard and bounded Stop-aware publication, and never reruns SQL. Stop after an ACK is reported as cancelled, with committed data explicitly retained.

The Swift interface adds Copia database…, Stato dati and Ripristina versione precedente. The picker chooses one .sqlite/.sqlite3/.db file; import and rollback use explicit confirmation sheets. Cancel/Stop invalidates late dialog callbacks. The optional response binding matches the host's exact four fields; the interface displays only version/generation/table counts. The controls have not yet been exercised in a new native bundle.

## Observed qualification

Final HOST **640/640 PASS** (105.38s), external copied source with bundled Python **234/234 PASS** (64.289s), full five-file arm64/macOS13 Swift typecheck **PASS**. All 148 copied files and current source bytes still match their frozen hashes. Existing native DEV's 1,737 files remain identical and deep/strict verification passes; no new bundle/native flow is implied. Counts and immutable-source comparison are recorded in qualification-final.json and the linked logs below. Deterministic actor/reviewer fixtures qualify job lifecycle and actual Node/SQLite execution; they do not qualify local-model efficacy or native user behavior. Actual model/native B03 remains the next task.

## Retained failed observations

The first real-job fixture run passed 4/6, with one failure and one error in the test oracle: its row-value sentinel accidentally also appeared in literal test source, and a trailing SQL comment left an incomplete statement on a retry fixture. The database sentinel was made distinct and the retry supplies complete SQL. Original failure counts remain recorded here; no generated/model sources or acceptance oracle were patched.

The first full HOST run passed 621/622: unsupported-profile diagnostics newly advertised sqlite_migrate to ordinary requests. The host/transport validator now defaults to ordinary profiles and enables migration only from the host-bound schema/job. The existing exact transport diagnostic regression passes unchanged. The subsequent HOST639/640 and external233/234 runs retained one test-oracle mismatch: the read-only review fixture expected review_actions_forbidden for a SQL check, whereas the tighter ordinary validator correctly rejected that unauthorized profile earlier as invalid_plan. The fixture now separately requires exact rejection of ordinary actions and unauthorized SQL actions, without granting either. A separate review found replay/final ACK Stop guards absent; deterministic cancellation and timeout regressions reproduce and qualify the correction. No native failure is inferred from this code finding.

The runtime specialist's initial helper import failure and one assertion wording mismatch were test-fixture issues, corrected before its 14/14 qualification. All prior foundation, native backend and failed model campaigns remain preserved.

## Evidence and preservation

Evidence directory: [qualification-final.json](../../../../output/ear-102/sqlite-job-integration-2026-10-10/qualification-final.json), [HOST final log](../../../../output/ear-102/sqlite-job-integration-2026-10-10/host-full-final.log), [external final log](../../../../output/ear-102/sqlite-job-integration-2026-10-10/external-final.log), [source manifest](../../../../output/ear-102/sqlite-job-integration-2026-10-10/source-manifest-final.json), [preservation checkpoint](../../../../output/ear-102/sqlite-job-integration-2026-10-10/preservation-checkpoint.json).

Stable 0.1.21, previous ZIPs, Applications, personal models/data and shared services remain protected. The old 1,737-file native DEV is still the prior frozen source; it was not hot-patched. No new model inference/settings/weights, dependency installation, native app build or release occurred in this increment.

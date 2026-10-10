# D03 evidence reuse after Review Context repair

Read-only specialist audit and root integration, 2026-10-11. This records the scope of existing evidence; ROADMAP.md remains the sole authority for task state. Full D03 completion is not claimed.

| Requirement | Observable evidence | Scope and reuse condition |
|---|---|---|
| B01 actual endpoints | `output/ear-102/backend-workflow/first-native/recovery-1/terminal-result.json`:17/17 actual HTTP cases,9/9 Node tests, complete cleanup and first restart200[] | Historical produced-source proof, not17 new requests on current host. Server3651B SHAabd5b655 and tests4035B SHA fbdcd7d5 match the actual gen4 snapshot; check identity again after the new request. Includes validation/error nonmutation, sequential IDs and concurrent duplicate201/409. |
| B02 seeded defect | `tests/behavior-fixtures/backend-project-v1/red-proof.json`:seed0/1 and external2/3 before inference; same final terminal-result external3/3, seed assertion preserved | Actual RED→GREEN generated repair; retain failed model job `review_no_progress`. Driver `terminal_accepted` accepts its source snapshot and does not alter that job receipt. |
| B04 frontend/API | `output/ear-102/unchanged-context-dev-2026-10-10/native-retry/native-api-integration/`:baseline GET200[], native-success/error/recovery and Stop preservation | Actual native source/API integration; error503 is a separate probe, not captured native POST. Intermediate AX error prevents strict-first-retry claim. Current API/workspace/projects/sessions/preview/data Resources are identical between c868 and6a; only jobs/review and tests changed. |
| Preview lifecycle | `output/ear-102/backend-workflow/first-native/native-b04-stop.json` and `native-b04-first-restart.json` | Actual old PID/PGID cleanup, both IP families closed, first native restart200[]. This is preview Stop, not developer-generation cancellation. |
| SQLite process cancellation | `tests/test_developer_data_workspace.py:294`, qualified HOST/bundled728 suites | Real midSQL subprocess cancellation/reap and first retry for unchanged data/workspace. Does not prove a native Stop during SQL. |
| Current developer Stop/recovery | New native job cancellation and first subsequent valid native job required | Snapshot source/data/card/identity; cancellation terminal, idle queue, no success attachment or promotion; first new valid request terminal success and native result. Native inference Stop does not establish midSQL cancellation. |

The five existing API/client files have hashes `abd5b655`, `fbdcd7d5`, `2acd0a37`, `8cb3371d`, `0677de9e`; full hashes are in the actual gen4 manifest. Older HTTP host revision41e994e1 used API51100358/projects93218fc1 identical to source6a; workspace later changed, so preserve the historical scope. Current c868→6a preview components are byte-identical in their recorded resource matrices.

The generated Node server has process-local `contacts=[]` and `nextId=1`, without SQLite access. HTTP API behavior is in memory. B03 migration operates on a distinct host-selected physical SQLite copy. These proofs do not attest an HTTP backend persisted in SQLite. Native startup/loading/status and full D02/D01/offline requirements remain separate.

No generation, inference, source repair, installation or service mutation was performed by the audit. Root may reuse the above only after checking actual produced-source identity and unchanged relevant host paths; source changes require the affected HTTP/native checks again.

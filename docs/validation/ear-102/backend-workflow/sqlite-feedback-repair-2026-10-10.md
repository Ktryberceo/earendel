# EAR-102-D03 — failed SQLite campaign and useful error feedback

2026-10-10. D03 remains in progress. This checkpoint records a failed actual Medium campaign and tested host repairs; it does not close backend/model acceptance or deliver a release.

## Actual model result

Native chat `67c2759c-34e9-4452-b876-365e33bdc141`, assistant `d18192e7-6c55-4a63-93cd-5c89397a7cd2`, ended **failed / developer_deadline** at the existing 900-second job limit. The first two SQLite checks failed and returned only `migration_failed`; five subsequent rounds attempted unchanged source and received `source_change_required`. Node's existing nine tests passed, but no meaningful migration test was added. The actual SQL added `NOT NULL DEFAULT lower(trim(email))`, which is invalid SQLite syntax and also violates the requested absence of a default. No static review/verify or final promotion was reached.

The exact 228-byte SQL is frozen with SHA `f62f7fa2b7f6e3cc9766953a4f1af816a6d559e5706b7db51fc5c2d3ab75ccac`. The frozen external production driver failed its first exact-SQL retry (`first_retry_stage_failed`); neither successful migration nor isolated appended-fault success is claimed. Its separate fixture/source/bundle remained unchanged; all 1,738 sealed app files matched afterward, with no workspace stages, locks, policies or running admission. Independent PID reaping was not measured by that driver.

Actual native **Stato dati** after failure still showed v1/generation1/contacts3. The chat retained an explicit failure notice, explaining preserved sources and absence of a verified executable, and attached `sorgenti-incompleti.zip`. Native **Scarica → Annulla**, then **Scarica → Salva** were exercised. The saved 5,767-byte ZIP equals an independent authenticated HTTP200 retrieval and host SHA `12026d60c1e45b038c7c47ff4bd9a1e8313a050cc8557bcf7445dc73e2148a67`; all six source entries match their manifest. Copied database/private/build output is absent. This proves usable failed-source delivery, not a successful migration.

The retained `terminal-observation-1.json` has an incorrectly recorded `receipt_sha256` (last source hash). The separate artifact proof corrects it to `5c26a15bbec8ee1c61234e7a476caab2ce641635533a83f1da76a72895c96701`; the original evidence and receipt/source bodies are preserved.

## Repairs and checks

- SQLite failures now include a closed error category and validated actual engine code/name. Raw messages, table identifiers, SQL excerpts, row values and paths are never returned. Cancellation/timeout behavior is unchanged. Actual syntax, required-column/default, UNIQUE, NOT NULL, forbidden operation and arbitrary-text privacy tests pass on physical copies.
- The actor contract explains the general SQLite table-rebuild requirement when adding a required column to populated rows while forbidding a default. No specific generated migration is patched, and model weights/settings/deadlines are unchanged.
- Host-granted migration tools remain available during final actor verification; ordinary requests and independent reviewers do not receive them. Complete statements followed by line/closed-block comments are accepted; incomplete SQL/open-block tails still fail.
- Native busy-project wording now covers copied-data changes. Its actual refusal during the old DEV job was observed; the clarified wording is source/typechecked only until a fresh DEV is compiled.

The two protocol regressions were reproduced before repair (four assertions failed across two tests), then 42/42 passed. Integrated data, actual macOS sandbox, migration contract and job tests pass **71/71 in 14.766s on configured HOST Python**; a separate Homebrew run also passed71 in20.212s. The actual sandbox test rolls back the illegal-default SQL, returns safe syntax diagnosis, then stages/promotes a corrected fixture with trailing comments. Five Swift files were typechecked successfully. These host checks do not prove the new actor/native/model path.

The verification-phase and trailing-comment bugs were found independently: the failed native campaign never reached verification and its actual SQL did not contain a trailing comment. They are not asserted as causes of that campaign timeout.

## Continuation

Build and qualify a fresh sealed DEV from the reviewed clean repair commit, then resume the same project's actual Medium migration using the retained source/data and frozen physical-data oracles. Verify generated SQL, final review/promotion, native rollback and first retry before B03 closure. D03 remains the only next task; full D02/frontend and D01/Snake requirements remain retained. Stable0.1.21/Applications, previous DEV artifacts and shared services/models remain preserved; no release.

[Evidence](../../../../output/ear-102/sqlite-feedback-repair-2026-10-10/manifest.json), [terminal history](../../../../output/ear-102/sqlite-feedback-repair-2026-10-10/terminal-history-summary-1.json), [native artifact proof](../../../../output/ear-102/sqlite-feedback-repair-2026-10-10/terminal-artifact-native-proof-1.json), [external failed retry](../../../../output/ear-102/sqlite-feedback-repair-2026-10-10/external-report-1.json), [configured HOST log](../../../../output/ear-102/sqlite-feedback-repair-2026-10-10/integrated-configured-host.log).

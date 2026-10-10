# EAR-102-D03 — native SQLite controls checkpoint

2026-10-10. EAR-102-D03 remains in progress; this checkpoint proves native copied-data selection and inspection, not B03/model migration completion. Distributed 0.1.21 remains unchanged.

The separate D03 SQLite DEV is compiled from clean source `8996f3edf8b344a0f21445803ef6ad8b5f7bc98e`; [qualification](sqlite-dev-qualification-2026-10-10.md) records 640 HOST and 640 full external bundled-Python tests, 66 matching resources and 1,738 unchanged sealed files.

## Observed native outcome

- Opened the actual **Progetti locali…** menu and imported the five previously produced Node/frontend source files. The app showed `sqlite-native · progetto-26ffee7cb180`, five files and zero exclusions; all copied bytes equal the frozen source manifest.
- **Copia database… → Annulla** returned to the panel with no selected SQLite copy and rollback disabled.
- Selected the physically closed synthetic `contacts-v1.sqlite`. The native sheet asked whether the database was closed in every app; explicit confirmation created the private copy. The panel showed **versione 1**, **generazione 1**, **contacts: 3 righe**, and guidance for an explicit migration request.
- **Stato dati** refreshed the same actual host state. No row values or private binary paths appeared in the panel.
- The immutable original database retained SHA-256 `1c1a775f1de85dbf839d056eb7c7556895b7e4db00e2b6d791dbb5eff72441f6`. The selected binding is `data-77edc01f54174f538754c5a26aa2bde7`, generation 1/user_version 1.
- After these native operations, all 1,738 app files matched the qualified seal; `codesign --verify --deep --strict` passed. Stable ZIP SHA-256 remained `0100a96584a63fe39799cafb049b9584d4c8481b4f3fb2208e3fc5b56060ef24`.

## Isolated activation and live campaign

Before activation, the old owned listener and fixture/shared inference queues were idle. The previous DEV was quit through its native menu (PID 38214 absent); only the identified old listener PID/PGID 37726 was stopped. The new owned listener is PID/PGID 56432 on 47521, module revision `51a13f061f6cf912676972bc5fe1458e4114d4ae6956cfff5b086b657c234e7c`. Fixture account/native credential scope is unchanged; credentials are excluded from evidence. Personal Applications, shared services, models and old app artifacts were preserved.

The actual native composer selected **Arc Medium** and submitted a request to migrate the selected copy from v1 to v2, add/backfill a required canonical email and UNIQUE constraint, retain all original values/rows, preserve existing sources/assertions and describe the old-reader/old-writer compatibility boundary. Model weights and settings were not changed. The app/runtime showed **Progetto: genero le modifiche.**, with the existing 900-second job ceiling.

The fixture, expected rows/schema and 16 independent oracles were frozen before inference. Only the imported project ID replaced the human name in the final brief. Byte observation: the template has a terminal newline which the native composer strips; saved native request SHA `11d071df39e33ba545f5b523ccec6bf54493d74c267fa76e8e5727448ab71021` matches its host receipt, while template SHA is `b7fc25c14707997925a59d727fb8006b056e86287fb93d8e00006cd19b5ae6c1`. All instruction bytes otherwise match; neither template nor oracles were edited after dispatch. The campaign is chat `67c2759c-34e9-4452-b876-365e33bdc141`, assistant `d18192e7-6c55-4a63-93cd-5c89397a7cd2`.

At this checkpoint the model job is running. No generated SQL, successful migration, promotion, rollback or model efficacy is claimed. The first read-only preparation attempt used system Python, which lacks `Connection.enable_load_extension`; it made no mutation. Inspection with the app's qualified bundled Python succeeded.

## Remaining gate

Resume this same D03 campaign and inspect its terminal receipt before another inference. Freeze the actual generated SQL, verify production staging/final promotion and the independent physical-data oracles, then exercise native confirmed rollback and first retry. Failed-migration and exact-SQL host retry use separate copies. Preserve any failure rather than weakening the review/oracles. B03/static-review/full D03, D02/frontend and D01/Snake remain open.

[Checkpoint evidence](../../../../output/ear-102/sqlite-native-controls-2026-10-10/campaign.json), [native request bytes](../../../../output/ear-102/sqlite-native-controls-2026-10-10/native-request-byte-observation.json), [post-use integrity](../../../../output/ear-102/sqlite-native-controls-2026-10-10/native-controls-post-use.json). Evidence is a timestamped checkpoint, not a claim about later live state.

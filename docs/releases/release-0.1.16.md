# Earendel 0.1.16 — EAR-002 completed

Delivered 2026-09-25 after the required local release gates. Source commit `99e68b0c4e5d6998cc4aca06bb1f0cc003b8ccba`, branch `codex/ear-002-runtime-diagnostics`, owner Codex.

- Artifact: `dist/ear-002-closure-verified/Earendel-0.1.16.zip`.
- SHA-256: `d6eecf5926285156bea8afd6d5436469fef750e5706836b9e5fd05fecf19275b`.
- Apple notarization Accepted: `e497dbac-596c-48ef-b57c-6bb560a3eb58`; ticket stapled.
- Previous 0.1.14 and 0.1.15 ZIPs preserved with unchanged hashes. Earlier 0.1.16 build in `dist/ear-002-closure-final` failed the PDF intent case and is **not** the delivered artifact.

## Behavior

Local diagnostics export contains correlated, allowlisted events for the last 24 hours, including partial/cancelled requests; bounded 4 MiB retention, JSON/CSV and readable summary. No prompts, replies, documents, personal paths, accounts, credentials or automatic remote transmission. Observed backend timings, service availability and downloaded/resident model states remain distinct; native rendering and semantic correctness are not inferred.

Ordinary responses now publish deterministic final text-block identities after provider shutdown, preserving content, reasoning, tool receipts and attachments. This resolves the reproduced empty assistant blocks without a new generation or duplicate message. Explicit PDF requests containing “con queste istruzioni” / “with the following instructions” now remain file actions; negation and discussion guards are retained.

## Validation

[Detailed observations and evidence](validation/ear-002-closure/observations.md): 71 host + 71 final-bundled tests, final ZIP extracted outside the repository, bundled CPython with `PYTHONDONTWRITEBYTECODE=1` and `-B`. Actual native first-action PDF/open/cancel/save, matching download bytes, ordinary replies, Stop and successful next request, quit cancellation/reopen recovery, arithmetic and duplicate replay passed. Genuine partial/final archives were exported by the packaged native menu and inspected for privacy, outcomes and 24-hour boundaries. Export errors, retention and rotation passed. Strict deep signature, stapled ticket and Gatekeeper passed after native use; extracted bytes still match the ZIP.

Limits: background CUA launch sometimes required window resizing to reveal the chat, as observed previously; this startup/layout behavior was not diagnosed or claimed fixed. Subsequent response tests did not require per-response reload/resize. Receiving-Mac, fresh installation, offline installation and sleep/restart verification remain separate and unperformed here. Installed Applications copy was not replaced during validation.

Manual update: quit Earendel, extract this ZIP and replace Earendel.app in Applications. Preserve local data and models. No updater or EAR-003 feature was added. The only next task is EAR-003, as recorded in ROADMAP.md.

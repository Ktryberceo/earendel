# EAR-006 evaluation protocol v1 — frozen before baseline, 2026-09-28

Owner: Codex / `codex/ear-006-measured-behavior`. Distributed baseline remains 0.1.19.

## Scope and split

40 synthetic, deterministic product cases: 30 development and 10 reserved variants in separate versioned JSON files. Baseline exploration uses development only. Reserved cases must not inform selection or repair; after freezing a candidate, run both original and candidate on them, keeping all outcomes. If used for repair they lose independence and need a new version/split. No private conversations or documents, model judges, training, retrieval changes or model substitution.

The first 15 development cases reuse the production quick suite exactly (arithmetic, extraction, context, long input, real files/PDF/CSV, image, Light/Medium/Light, cancellation/recovery, residency). Additional cases cover exact arithmetic, typed extraction, absent information, quoted data, file content and format, explicit non-creation, bilingual requests and small full-context notes. Reserved variants change both data and phrasing.

## Fixed comparison and budget

Use the existing `portable_verification.Runner` and `Backend` with the production `task_loop.complete_traced` handler, real Open WebUI, installed tools/filters and native Ollama. The development driver has no server or new production endpoint. Before each campaign record model digests, saved model parameters/system hash, tool/filter hashes, instruction/module hashes, fixture hash, host resources and time. Temperature 0 is already set by Backend; retain other saved parameters. The same source/installed configuration must be used for baseline and candidate except the single declared treatment. Record any drift as invalid comparison, not failure improvement.

Three sequential repetitions per case/phase; 3,600-second dispatch budget per campaign, 120-second maximum per ordinary case, existing shorter cancellation/idle deadlines preserved. At most two single-factor candidate attempts; maximum 14,400 seconds cumulative comparative dispatch, excluding native/package gates. No parallel inference. Keep every failure, timeout, skip and abandoned attempt. No latency threshold is a quality PASS; compare medians only within identical case/model/outcome groups.

Do not weaken existing memory/provider admission, scoped Stop, cleanup quarantine or short residency lease. Stop on unsafe/unobservable admission, source/configuration drift, unconfirmed cleanup or another session's resource use. No service restart or model deletion. Existing server on 47321 was observed as older than 0.1.19; it is not labelled the 0.1.19 measurement path. Driver loads the 0.1.19 handler directly and uses the real upstream; confirm installed tool/filter match before dispatch. Native acceptance remains separate.

## Success fixed before observing failures

Select exactly one development defect with at least 2 failures out of 3 repetitions on at least two related cases. Specify the family and hypothesis from those failures before modifying production code. Order: application/tool contract, concise instructions/examples, parameters/routing only if evidence requires it.

Candidate must reach 3/3 on every affected development case, improve the affected-family pass rate by at least 30 percentage points, and pass every previously passing mandatory development case in all repetitions. Reserved evaluation must reach 3/3 on the affected family and every reserved mandatory case, with no before/after loss. Skip/timed-out/unobservable/cancelled (except the successful cancellation oracle) never count as PASS. No selection of best replies. If no reproducible defect meets these criteria, record that outcome without changing product behavior.

## Evidence and release gates

Automatic: relevant unit/integration tests and semantic fixtures. Backend: actual final values, receipt/bytes/hash/content, PDF structure/text, CSV rows and idempotent replay, per-case outcomes/errors/times; preserve synthetic output locally for inspection separately from privacy-safe diagnostics. Qualitative observations cannot override an oracle. Native: visible Light/Medium chat; active Stop and a later answer; real first-request PDF/open/save/cancel/no duplicates; truthful Heavy discovery, isolated absent-model refusal/no inference and no preload after download. Run quick; extended required if coordination, memory, residency or production runner changes, or related failure risk emerges.

Only after comparative improvement and all required gates: build signed/notarized ZIP, preserve 0.1.19, extract outside repository, run bundled tests using included Python with `PYTHONDONTWRITEBYTECODE=1` and `-B`, repeat affected/native regressions, verify post-use bytes/signature/ticket/Gatekeeper. Never replace Applications implicitly. Known blank window/preview until resize remains open; other-Mac evidence is separate.

# EAR-101 scoping evidence — 2026-09-29

Documentation inspection only. This record is not runtime acceptance, a native test report or release evidence. State/ownership/handoff belong to [ROADMAP.md](../../../ROADMAP.md).

## Initial state and preservation

- Read `AGENTS.md`, `ROADMAP.md`, then `docs/skill-system.md`; inspected only the relevant file-action, diagnostics, lifecycle, native download and EAR-006 release evidence.
- Starting branch `codex/ear-006-measured-behavior`, HEAD `d9a92db`; created documentation branch `codex/ear-101-document-scope` without resetting, stashing or staging existing changes.
- Preexisting tracked modifications: `docs/creative-capabilities.md`, `docs/reliability-plan.md`, `docs/video-capabilities.md`. Preexisting untracked content: `.serena/`, `AGENTS.md`, `docs/planning-history/`, `docs/skill-system.md`, `output/brand/`, `output/capability-audit/`, `output/ear-001-backup/`, `output/ear-001/`, `output/ear-002/`, `output/ear-002-closure/`, `output/ear-003/`, `output/ear-004/`, `output/ear-005/`, `output/ear-006/`, `output/ear-006-v2/`. None is adopted as this session's implementation work.
- Process inventory showed the external 0.1.20 validation app, its task-loop/resident helper, native Ollama/provider, a workspace editor worker and unrelated Swift work. Presence is not evidence that a worker is actively editing or that the provider is idle. No process was stopped/restarted, no inference or service mutation was requested.
- The roadmap and current release evidence supersede older memory notes about the earlier failed EAR-006 v1 gate and 0.1.19. Preserve those failures; current distributed baseline is 0.1.20. No ZIP was built, revalidated, replaced or delivered in this session.

## Evidence supporting the contract

| Source inspected | Fact supporting the decision |
|---|---|
| `scripts/file_contract.py` | Intent returns operation/suffix; receipts require a successful paired `write_file` call. No skill identity or expected-content binding |
| `scripts/reasoning.py`, `scripts/context_budget.py` | Existing tool routing, metadata, prose suppression, context fitting and 90-second action budget are reusable; not a skill permission framework |
| `scripts/write_file_tool.py` | UTF-8 TXT uses standard library; existing UUID storage/receipt and in-process deduplication. Empty content becomes LF, paths become basenames, and attachment events precede orchestrator verification |
| `scripts/task_loop.py` | Authorized metadata/content validation, one-artifact check, same-turn bounded recovery, receipt-preserving publication and saved-message replay; missing expected-byte comparison is a concrete gap |
| `tests/test_file_actions.py` | Existing tests describe intent negatives, MIME consistency, retry/deduplication, failed store/cancel, byte/hash verification, branch-specific follow-up and replay. Read, not rerun |
| `scripts/runtime_diagnostics.py` | Correlated local events and strict allowlist already exist; skill identity/version/reasons need explicit schema allowance. No need for a new telemetry system |
| `scripts/portable_verification.py`, `tests/behavior_evaluation.py`, existing v2 fixtures | Reusable synthetic backend and artifact oracles; existing corpora remain historical and must not be rewritten for the new contract |
| `packaging/EarendelWindow.swift`, `packaging/ChatPolicy.swift` | Current `WKDownload`/`NSSavePanel` path preserves explicit destination choice; API evidence does not establish the native interaction |
| [0.1.20 release](../../release-0.1.20.md), [EAR-006 v2 observations](../ear-006/observations-v2.md) | Prior delivery includes 103 host/bundled tests and native file/lifecycle evidence. Historical evidence, not a new run or proof of this skill |

## Scoping result and checks

Chosen contract: [`document.text.export@1.0.0`](../../skills/document-text-export/contract.md), one supplied literal block → one exact UTF-8 TXT attachment. [Acceptance card](../../skills/document-text-export/acceptance.md) fixes the byte oracle, boundaries, negative/replay/cancellation cases and future native/offline gates. No essential product decision remains open; implementation feasibility and all execution gates still require future evidence.

Closure checks are limited to documentation: relative links/anchors, required contract/acceptance fields, roadmap state and one-next-task consistency, diff whitespace, and preservation of preexisting file contents. No app tests, live inference, native acceptance or offline claim is implied. No runtime, dependency/model, personal data, release artifact or external service modification is part of this change set.

Observed closure checks: all relative links/anchors in the five changed/new documents resolve; no trailing whitespace or missing terminal newlines; `git diff --check` passes. SHA-256 checks of the three preexisting modified documents plus untracked `AGENTS.md` and `docs/skill-system.md` match the initial inventory. Runtime paths have no session diff. EAR-101 is `ready` for implementation, with scoping complete, no active implementation owner and EAR-101 implementation as the sole next task; it is not marked implemented, verified or delivered.

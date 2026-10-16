# Earendel working instructions

## Start here

Read [ROADMAP.md](ROADMAP.md) first. It is the sole source of truth for priority, current ownership, task state, distributed baseline and the next task. Then read only the selected task's linked specifications and relevant code/evidence. README is product documentation; design documents and conversations are not competing task queues. If a new user instruction changes scope/order, update the roadmap explicitly.

## Product direction

Use the product purpose in ROADMAP.md as the decision criterion: Earendel should support everyday, technical and creative work when internet is unavailable. Prefer local complete workflows; distinguish offline use after preparation from fresh offline installation and missing dependencies. Do not silently introduce cloud requirements. This principle does not authorize expanding the active task or claiming untested offline behavior.

## One bounded outcome per session

- Follow the roadmap's session contract. Claim only one implementation task with task/session owner and feature branch. Check existing changes and processes before edits; preserve unrelated work and old release artifacts.
- Do not start another task while the selected one is unfinished. A task may span sessions; report partial work honestly and leave the same task as next. Split an oversized task before expanding its scope.
- No parallel edits to the same files, services or inference resources. Do not interrupt another session, restart shared Ollama/Docker or delete models to simulate a fresh install. Keep fixture state separate.
- Handle routine decisions within the authorized scope. Do not ask the user to reconfirm an existing task. Ask only for missing essential information or genuinely new consequential scope.
- Preserve every accepted future requirement when narrowing scope. Deferred means planned later, never discarded. Do not delete/cancel an accepted task without an explicit user decision; retain ID mappings and specifications when merging/reorganizing.
- New ideas go into ROADMAP.md as queued/deferred. Spec-only role/skill/media documents do not authorize installation, inference, training or runtime migration.

## Definition of completion

Require the selected task's observable outcome and evidence. Tool success requires the actual result; visible prose is not proof of file creation. API checks do not prove native UI behavior. Exercise relevant regressions, including cancellation and a subsequent successful request when lifecycle behavior changes.

For a distributable app, follow the final-ZIP gates in ROADMAP.md: bundled tests outside the repository with bytecode disabled, native affected-flow checks, signing/notarization and Gatekeeper after use. Preserve the last delivered ZIP; do not replace the roadmap baseline with an unverified candidate. Record receiving-Mac reports separately from local observations. Manual app replacement remains the update policy until EAR-130 is activated.

## Session closure

At **every session end**, including partial, documentation-only or blocked sessions, update ROADMAP.md and regenerate the same `docs/planning/sessioni-earendel.html` with `python3 scripts/build-session-hub.py`, then run `python3 scripts/build-session-hub.py --check`. This is mandatory even when no task is completed. Include the HTML in the same change set. Show actual closures, including closures with reservations, the task in progress with its owner, and exactly one next action. If work remains open, keep the same task ID as next. Titles, notices and prompts must reflect actual activation and existing authorizations, without an outdated request to activate or repeat completed work. Preserve the stable primary-repository path for the user’s pinned copy; when working in a managed worktree, check current file identity, preserve unrelated changes, refresh the primary consultable copy and run regeneration plus `--check` there too. The HTML is a generated projection of ROADMAP.md, never a second queue. Future tasks keep scoping prompts until activated. Regeneration is an explicit session-closing action; do not claim or create background synchronization.

**A task is not complete until ROADMAP.md is updated.** Before the final response, include the roadmap update in the same change set: task state, completion date, evidence links, active owner, delivered baseline where applicable, handoff and exactly one next task. Never close a task only in chat or CHANGELOG. If a task is unfinished, record the remaining work and resume it next session. This applies to every current and future roadmap task.

Update the task state, compact handoff and exactly one next action **in ROADMAP.md**. Keep specifications technical and free of competing task-status lists. Update CHANGELOG for actual changes, README if externally visible behavior/navigation changes, and release/validation evidence as applicable. Point the parent registry to this roadmap; do not maintain a second ordered backlog there. State whether a new version was actually delivered or the prior baseline remains current.

## End-of-session cleanup

User direction2026-10-15: at every session closure, clean unneeded Earendel material instead of accumulating junk on the Mac. Inventory and label resources created by the session; retain one required candidate ZIP, compact unique evidence and source provenance. After copying required proof, remove owned disposable containers/networks/volumes (only those created by this task), expanded bundles, harness/source copies, build intermediates and temporary caches. Verify process/open-file ownership before removal and record remaining paths/resources. Preserve shared Docker/Ollama/services, models, personal data, protected worktrees and stable/prior releases; no global prune or deletion of preexisting resources by assumption. This cleanup instruction does not authorize application launch, distribution or changes to shared services.

## Runtime boundaries

Ollama is native; the local task module normally listens on 47321 and Open WebUI on 47322; Postgres, Qdrant and SearXNG support the local stack. Inspect current state before acting. Never log credentials or dump .env. Use the repository's existing fixtures/tests and scripts rather than inventing new production entry points solely for tests.

## Prompts for later sessions

A normal session starts from ROADMAP.md and one task ID. If the user asks for a next-session prompt, do not add loop/graph modes automatically. Recommend one only if concretely useful and ask whether to include it before finalizing. A straightforward single-task implementation uses a normal prompt.

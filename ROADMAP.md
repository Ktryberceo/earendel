# Earendel — authoritative product roadmap

Updated: 2026-10-10. This file is the **single source of truth for priority, task state, active ownership, delivery baseline and the next session**. User instructions can change priorities; record the decision here before continuing. Conversations and other documents must not become competing task lists.

## Product purpose — autonomy when the network disappears

User direction, 2026-09-24: **“Domani sparisce internet”**. Earendel should remain a useful personal workshop for everyday life, learning, complex software, hardware design, interfaces, engineering and creative work with images, audio and video. The aim is to help people understand, design and produce usable results on their own Mac, without requiring them to become system administrators.

This is the product direction, not a claim that all of these capabilities or offline guarantees exist in 0.1.14. Apply it as a decision criterion across the roadmap; it does not expand the current session or change EAR-001.

- Core implemented capabilities should continue to work without internet once their required models, tools and resources are installed locally. Verify this behavior explicitly; local inference alone does not prove that an entire workflow is offline.
- Account for the preparation phase: a fresh Mac cannot fetch absent models, dependencies or knowledge without a source. Retain a future requirement for transferable offline installation/resource packs, version checks and local recovery. Do not claim offline fresh installation is currently supported.
- Prefer local execution and portable, user-owned files, knowledge and project state. Online search, external integrations and optional cloud services should be clearly identified enhancements, with truthful behavior when unavailable; no silent cloud fallback for a local task.
- Offline knowledge must be deliberate: installed documentation/reference collections and personal materials can supplement model knowledge. Do not imply live/current knowledge or the contents of the entire internet are built into a model.
- Treat technical and creative workflows as equal parts of the product. Preserve software/hardware/engineering, interface design, everyday document work and image/audio/video creation in future scope.
- Every capability needs real tools, observable progress, usable outputs, cancellation/recovery and explicit limitations. A convincing description is not a completed artifact or a verified engineering result.

## Current checkpoint

| Field | Value |
|---|---|
| Product objective | A dependable local workshop for everyday, technical and creative work, useful when internet is unavailable; see product purpose above |
| Distributed baseline | **0.1.21**, delivered 2026-10-09 after EAR-101 final-ZIP gates; source HEAD `d9a92db` plus frozen dirty-source manifest; [release evidence](docs/release-0.1.21.md) |
| Baseline artifact | `dist/ear-101-release/Earendel-0.1.21.zip`; SHA-256 `0100a96584a63fe39799cafb049b9584d4c8481b4f3fb2208e3fc5b56060ef24`; 0.1.20 and all previous ZIPs preserved |
| Receiving Mac | User confirmed 0.1.13 installation/first answer; **0.1.21 receiving-Mac verification pending**, separate from local release gates |
| Known priorities | EAR-001 through EAR-006 and bounded EAR-101 delivered locally. Preserve receiving-Mac, residual UI timing and historical PDF layout limits separately |
| Active implementation task | **EAR-102-D01 in_progress — developer workspace and reliable source/build workflow**; expanded Frontend/Backend loop authorized2026-10-10, including three Medium Snake timeouts and false unsupported .rs promises |
| Owner / branch for active task | Codex/session `01a120b7-a9d4-7cf2-8abc-335cdfee6e4e`, branch `codex/ear-102-developer-roles`; reused managed worktree `/Users/user/.codex/worktrees/ear-102-frontend-prototype/earendel`. Stable0.1.21 and primary work preserved |
| Next task | **EAR-102-D01 only while unfinished:** diagnose the actual installed .rs/Medium failures, implement controlled project/source/build workflow and prove Rust Snake; D02 frontend and D03 backend remain authorized sequential successors |
| Distribution policy | Manual signed/notarized ZIP replacement in Applications; preserve data and models |

**Delivery exception, 2026-09-25:** after the failed native gate and its reproduction on 0.1.14 were reported, the user explicitly requested “consegna la nuova versione”. Deliver the unchanged signed/notarized 0.1.15 ZIP with this limitation disclosed. This authorizes delivery, not a false PASS or EAR-002 completion. Normal release gates remain mandatory for subsequent releases. **Superseded by 0.1.16:** the reproduced empty-response and first-action PDF gates passed before delivery; see the closure evidence above.

Do not confuse repository HEAD with a distributed release. The baseline stays here until a replacement artifact passes its release gates and is delivered. Preserve prior ZIPs and evidence. Application rollback alone may not reverse a data migration; any migration requires a separate compatibility/recovery plan.

**User feedback, 2026-09-28:** “ho visto funziona”. General confirmation of use only; it does not establish every gate, another-Mac acceptance or the cause of the earlier screenshot 500.

**User direction, 2026-09-29:** scope EAR-101 only, starting from request → write_file → retrieve/verify artifact → download. Produce one implementation-ready technical contract and acceptance card; no skill runtime, dependencies/models, roles, media, RAG, training, cloud, automatic updates or release. Distributed baseline remains 0.1.20. Existing dirty/untracked work and active services must be preserved.

**Implementation authorization, 2026-09-29:** after scoping and the implementation handoff, the user requested “procedi pure allora”. Activate EAR-101 under its frozen contract and acceptance card only; no automatic release, other task, resource installation or framework expansion. Reuse the current feature branch and preserve preexisting work.

**Bounded continuation, 2026-10-09:** the user requested proceeding if it takes only a few minutes. The [readiness check](docs/validation/ear-101/readiness-2026-10-09.md) found the fixture stopped and no prepared offline path preserving native Ollama access; Ollama is now 0.35.1 versus the previously tested 0.34.4. Immediate completion within that window could not be established. No network/service changes or N07 execution were performed. Retain the same task and unchanged acceptance criteria.

**User direction, 2026-09-28:** “rendi tutto stabile per favore e dammi una 006 funzionante e stabile”. Resume EAR-006 through verified delivery; supersede the exhausted v1 two-attempt session limit with a prospectively frozen v2 corpus and outcome-based correction. Preserve every v1 failure. Scope remains one reliable file-output behavior plus necessary release regressions; no model/runtime migration, new RAG or updater.

**Distribution authorization, 2026-10-09:** qualify candidate 8 for signed/notarized ZIP delivery only after all final-bundle, native, regression and post-use gates pass. Reuse N07 while the flow source is unchanged; measure Scarica appearance against processing evidence. Preserve existing checkout/work, personal data/models/services and all prior ZIPs; do not replace Applications automatically. Owner: Codex, session `01a12011-fb9b-7a62-866e-a9a448689317`.

**User correction, 2026-10-09:** repair the Arc Heavy composer-button layout shown in the screenshot as a bounded UI correction within the current EAR-101 candidate. Owner remains Codex on `codex/ear-101-document-scope`; no Heavy installation/inference or distribution is authorized by this correction. Preserve prior qualification evidence and baseline 0.1.20; EAR-101 remains the only next task. **Correction completed locally 2026-10-09:** Heavy moved beside the model slot in the composer action row; sidebar open/closed alignment and native panel open/close verified in a separate isolated UI copy. [Evidence](docs/validation/ear-101/heavy-layout-2026-10-09.md). No new ZIP delivered; the next candidate must be rebuilt to include this layout change.

**Resumption authorization, 2026-10-09:** “ok procediamo” resumes EAR-101 qualification after the Arc Heavy correction. Bound the post-save control issue using actual native operation before changing download code, rebuild the candidate and finish remaining gates. EAR-102 and the rest of the deferred backlog were explained, not activated.

**Repair-loop authorization, 2026-10-09:** the user asks for a persistent diagnosis → correction → native proof → regression loop until closure, then advance. Their EAR-001 reference is interpreted from the active conversation as EAR-101; EAR-001 is already delivered. Failing gates stop delivery, not authorized repair work. Preserve each failed candidate, fix within EAR-101 and repeat affected gates; no deadline/oracle relaxation. EAR-101 remains the sole active task until delivered.

**EAR-102 loop authorization, 2026-10-09:** after confirming the intended ID and first frontend/UI design increment, the user requests “Tu parti con il loop sulla 102”. This supersedes the earlier scoping-only handoff: scope then implement one local frontend prototype capability, iterate diagnosis → correction → verification until its frozen acceptance passes or a genuine external/user-decision dependency prevents progress. Keep 0.1.21 available unchanged while the user tests it; no automatic Applications replacement or release. Other role packs remain retained, not activated.

**Expanded EAR-102 loop authorization, 2026-10-10:** user requests “partire con un loop e chiudere almeno Frontend e Backend” and adds all shown Snake/Rust/Desktop failures: Light promise then unsupported .rs, two Medium timeouts, and a third Medium timeout with bullet-formatted input. Preserve the verified HTML first increment; it does not close the full role packs. Diagnose installed runtime before blaming the model. The goal remains open until controlled file/project access, actual sources/build/run/verified artifacts, frontend screens/forms/loading/error/API integration and backend endpoint/defect/migration compatibility/recovery have observed evidence. Split implementation into sequential D01/D02/D03 within EAR-102; no parallel inference or shared edits, no automatic stable-app replacement/release. Honest prerequisite errors alone do not satisfy the user's installed Rust Snake outcome.

## Document authority

- **ROADMAP.md:** the only ordered backlog, current task/status and session handoff.
- **AGENTS.md:** instructions for working on the repository; points here for priorities.
- **docs/reliability-plan.md:** technical requirements referenced by task ID; section order is not a second roadmap.
- **docs/creative-capabilities.md**, **docs/video-capabilities.md**, **docs/skills/**: designs/specifications, not authorization to start or proof of implementation.
- **docs/release-*.md**, **docs/validation/**: historical release/test evidence with its limits.
- **README.md:** product usage and navigation. **CHANGELOG.md:** history of actual changes.
- The parent project registry is an index that links here, not a duplicate task queue.

## Session contract

1. Read this checkpoint, the selected task and linked specification; inspect Git changes, relevant processes and prior evidence. Preserve unrelated work. Record ownership before changing implementation. One implementation task in progress across sessions; do not modify the same files/services from parallel sessions.
2. State one observable outcome, exclusions and closure criteria. Use the queued scope without repeatedly asking the user to approve routine implementation decisions. A new request can reprioritize work; record it here explicitly.
3. Implement the smallest complete change that reaches that outcome. New ideas and unrelated defects go into this backlog; only a real dependency joins the current task. If the scope is too large, split it here before expanding implementation.
4. Reproduce the defect or establish the baseline, then validate the change with appropriate automated checks and the actual app path. Use narrow native UI checks when the result is visual or interactive. Do not substitute API success for a visible/usable app outcome.
5. Run relevant existing regressions. Preserve chat, history, cancellation, subsequent-request recovery, preparation and signature validity. If a required check fails, fix it or leave the candidate unshipped with the failure recorded. Never call a failing or incomplete candidate an improvement merely because new code exists.
6. For app delivery: build/sign/notarize, extract the final ZIP outside the repo, exercise bundled code and the affected native flow, and verify signature/Gatekeeper after use. Record artifact hash, source commit, tests, limits and receiving-Mac verification separately. Use existing validation until the portable runner is implemented; do not require a future feature to ship an earlier fix.
7. Close this task's row and this file's handoff: outcome, changed scope, evidence paths, commit/branch when available, release/not shipped, remaining blockers and exactly one next task. A session may leave a task unfinished; the following session resumes it instead of starting another feature. No automatic chain into the next task just because time remains.

**Mandatory closure gate:** a roadmap task is not closed until this file has been updated in the same change set as the work, before the final session report. Update its row/state, completion date and evidence links; clear or retain active ownership correctly; update the distributed baseline only if a new artifact was actually delivered; refresh the handoff and exactly one next task. A chat message, CHANGELOG entry, passing test or code commit alone never replaces this update. Apply this rule to every task, including future deferred tasks when activated. If work remains incomplete, record the remaining work here and keep the same task as next.

A task is bounded by an outcome, not a guaranteed number of hours. One session targets one task; a difficult task can span sessions. Planning and research are recorded as such, never as shipped product improvements. No promise of zero regressions: use explicit release gates and preserved baselines to reduce and contain them.

## State definitions

`ready`: next actionable task, with explicit scope. `queued`: ordered but not started. `in_progress`: exactly one owner. `blocked`: concrete dependency recorded. `verified`: implementation passed its specified local checks; not yet distributed. `delivered`: artifact and release evidence available, with remote-device limits stated. `deferred`: planned work retained for a later phase, not discarded or cancelled. Do not mark a task delivered because a plan or test stub exists.

## Ordered implementation queue

| Order / ID | State | One product outcome | Closure evidence | Specification |
|---|---|---|---|---|
| 1 · **EAR-001** | delivered · 2026-09-24 | A file request yields a real PDF attachment on the first action turn, or an honest error; no unsupported success claim | Reproduced fixture defect; 60 host/bundled tests; real first-action PDF, native open/save/cancel, exact download bytes, duplicate replay, arithmetic and Stop/recovery passed. [Evidence](docs/validation/ear-001/observations.md), [0.1.14 delivery](docs/release-0.1.14.md); receiving-Mac check pending | [File action regression](docs/reliability-plan.md#file-action-regression) |
| 2 · **EAR-002** | delivered · 2026-09-25 | Export useful local diagnostics of normal chat use for the last 24 hours | 71 host/final-bundled tests; real native partial/final exports and privacy/rotation/error checks; repaired ordinary-response rendering and PDF-content intent dependency; first-action PDF/download, duplicate replay, Stop/recovery and post-use signature/Gatekeeper passed. [Closure evidence](docs/validation/ear-002-closure/observations.md), [0.1.16 delivery](docs/release-0.1.16.md); receiving-Mac check separate | [Runtime diagnostics](docs/reliability-plan.md#runtime-diagnostics-ear-002) |
| 3 · **EAR-003** | delivered · 2026-09-25 | Start/stop a quick portable “Verifica Earendel” check and obtain a report | 87 host/final-bundled tests; real native-started 15/15 quick run, partial/final export, scoped Stop, busy refusal, typing interruption and visible recovery; PDF/download/replay and post-use integrity passed. [Evidence](docs/validation/ear-003/observations.md), [0.1.17 delivery](docs/release-0.1.17.md); layout limitation and receiving-Mac checks separate | [Portable verification](docs/reliability-plan.md#portable-verification-ear-003-and-ear-004) |
| 4 · **EAR-004** | delivered · 2026-09-26 | Run a bounded extended verification profile and collect comparable evidence | 94 host/final-bundled tests; native-started 48/48 extended and 15/15 quick, raw resource/timing/artifact inspection, native Stop/typing/recovery/report/PDF/download and post-use integrity/Gatekeeper. [Evidence](docs/validation/ear-004/observations.md), [0.1.18 delivery](docs/release-0.1.18.md); layout and receiving-Mac limits remain | [Portable verification](docs/reliability-plan.md#portable-verification-ear-003-and-ear-004) |
| 5 · **EAR-005** | delivered · 2026-09-26 | Discover and download optional Heavy directly from the model area | 101 host/final-bundled tests; native isolated real partial/cached pull, duplicate refusal, Stop/retry, actual inventory/no preload; 48/48 extended, 15/15 quick; native chat/PDF/Stop/download and post-use integrity. [Evidence](docs/validation/ear-005/observations.md), [0.1.19 delivery](docs/release-0.1.19.md); full network transfer and receiving-Mac evidence separate | [Heavy discovery](docs/reliability-plan.md#heavy-discovery) |
| 6 · **EAR-006** | delivered · 2026-09-28 | Preserve requested output format and accept valid file attachments with consistent verified metadata | Fresh v2 development 81/90 → 90/90, reserved 18/30 → 30/30, no regressions; 103 host/final-bundled tests; native PDF/Markdown/Save/Stop/typing/Medium, quick 15/15, extended 48/48, post-use integrity/Gatekeeper. [V2 evidence](docs/validation/ear-006/observations-v2.md), [0.1.20 delivery](docs/release-0.1.20.md); v1 failures preserved | [Model behavior evaluation](docs/reliability-plan.md#model-behavior-evaluation-ear-006) |
| 7 · **EAR-101** | delivered · 2026-10-09 | Export one supplied literal text block as one verified UTF-8 TXT attachment under the frozen identity/permission/content contract | [Final repair/qualification](docs/validation/ear-101/repair-loop-2026-10-09.md), [0.1.21 delivery](docs/release-0.1.21.md): 134 host/external-bundled tests, 42/42 backend with frozen source equivalence, native exact TXT/Cancel/Save/viewer/Stop/first recovery/error/reopen, repeated prepared-isolated-offline N07, quick 15/15 and extended 48/48; signing/notarization/Gatekeeper and unchanged 1,711 files after use. Failed candidates preserved; UI timing, historical PDF compositing and receiving-Mac limits retained | [Technical contract](docs/skills/document-text-export/contract.md), [acceptance card](docs/skills/document-text-export/acceptance.md), [retained requirements](docs/skill-system.md) |

Dependencies: EAR-001 is independent of the future telemetry system. EAR-003 uses EAR-002; EAR-004 extends EAR-003. EAR-005 does not require a model/runtime migration. EAR-006 uses accumulated failures and evaluation infrastructure. EAR-101 reuses EAR-001/006 file actions, EAR-002 diagnostics and EAR-003/004 verification; no new framework, runtime or model is a prerequisite. No session implements the entire table.

### Completed task card — EAR-001 (2026-09-24)

- **Goal:** fix the user-observed PDF false-completion path.
- **Scope:** file intent, required tool/artifact proof, bounded recovery, attachment consistency and truthful user feedback; regression fixtures and native save flow.
- **Excluded:** runtime telemetry redesign, stress runner, Heavy UI, model replacement, skills framework, new RAG, fine-tuning and updater.
- **Success:** a representative follow-up request produces a valid downloadable PDF without the user asking again; tool failure is explicit; retries do not duplicate artifacts; ordinary discussion about PDFs does not create files accidentally. Existing chat/calculation/cancellation checks pass.
- **Important distinction:** current Scarica opens a save destination dialog. Do not claim a file was saved to Desktop until native saving succeeds. Automatic Desktop writing is not part of this task.
- **Delivery outcome:** signed/notarized 0.1.14 ZIP delivered after the final-bundle and native checks; 0.1.13 preserved for rollback. Receiving-Mac acceptance remains separate.
- **User effort:** no new brief needed. Use synthetic materials and the screenshot as a regression description; ask only if an essential product ambiguity remains after inspection.

### Completed task card — EAR-002 (2026-09-25)

- **Outcome:** bounded correlated local diagnostics and real 24-hour native ZIP export, including partial/cancelled requests. Privacy, age/size rotation and failure paths verified.
- **Closure owner / branch:** Codex / `codex/ear-002-runtime-diagnostics`; source `99e68b0`. No active implementation owner after closure.
- **Release dependencies resolved:** deterministic final response blocks repair the reproduced empty ordinary replies; document-content phrases “con queste istruzioni” no longer suppress explicit PDF creation. No extra inference, duplicated message or new feature.
- **Delivery:** signed/notarized 0.1.16 after 71 host/final-bundled tests and native PDF/download/chat/Stop/recovery/export checks. [Evidence](docs/validation/ear-002-closure/observations.md). Earlier failed 0.1.15 gate and user delivery exception remain historical evidence; old ZIPs preserved.
- **Limits:** receiving-Mac acceptance remains pending. Background automation startup sometimes needed window resizing; no startup-layout fix or fresh/offline-install guarantee is claimed. Backend response-policy verification still is not a measurement of native rendering.

### Completed task card — EAR-003 (2026-09-25)

- **Outcome:** native quick verification Start/Stop, progress/current case/elapsed time, saved readable report and local partial/final export. Versioned synthetic suite exercises the actual app backend and EAR-002 with deterministic oracles.
- **Closure owner / branch:** Codex / `codex/ear-003-quick-verification`; source `51c5d5f`. No active owner after closure.
- **Delivery:** signed/notarized 0.1.17; 87 host/external-bundled tests, real 15/15 quick run in 74.413 seconds, native busy refusal/Stop/typing/recovery and PDF/download checks. [Evidence](docs/validation/ear-003/observations.md). Failed first candidate retained separately; all old releases preserved.
- **Limits:** backend results do not certify native rendering/download dialogs or another Mac. Native preview required resize; known background-startup layout observation remains undiagnosed. Receiving-Mac evidence pending. No EAR-004, Heavy, migration or updater work.

### Completed task card — EAR-004 (2026-09-26)

- **Outcome:** native quick/extended selection, versioned 48-case schedule with three repetitions and 30/90/180-second idle/recovery observations, 3,600-second maximum dispatch budget. Actual results, per-case/model/repetition samples and strictly comparable timing groups; no hour-filling delay.
- **Closure owner / branch:** Codex / `codex/ear-004-extended-verification`; app source `9bdb82b`, recipient instructions `4afd3d0`. No active implementation owner after closure.
- **Delivery:** signed/notarized 0.1.18 after 94 host and definitive external-bundle tests, native-started extended 48/48 in 482.750 seconds and quick 15/15 in 61.849 seconds. Scoped Stop, typing interruption, visible subsequent replies, partial/final native export and actual first-action PDF/download passed; all 1,708 bundle files unchanged and Gatekeeper accepted after use. [Evidence](docs/validation/ear-004/observations.md).
- **Limits:** known blank window/preview until resize remains reproduced, undiagnosed and unfixed. Backend reports do not certify native UI or another Mac. No restart/login/sleep-wake/offline-install evidence. Applications copy, old ZIPs, shared Docker/Ollama and models preserved.

### Completed task card — EAR-005 (2026-09-26)

- **Outcome:** Heavy always discoverable beside the model selector; actual availability/residency, manifest size and explicit disk margin, existing optional panel, progress/cancellation/retry and process ownership. Missing/unobservable Heavy refused before provider dispatch; no automatic selection/preload.
- **Closure owner / branch:** Codex / `codex/ear-005-heavy-discovery`; app source `0351b67`. No active implementation owner after closure.
- **Delivery:** signed/notarized 0.1.19 after 101 host/external-bundled tests, native-started 48/48 extended and 15/15 quick, native Heavy and Medium/Light/PDF/Stop/recovery/download, unchanged 1,710 bundle files and accepted post-use Gatekeeper. [Evidence](docs/validation/ear-005/observations.md).
- **Limits:** personal Heavy already existed. Native actual pull/cancel/retry used isolated APFS copies, real partial files and cached completion; no claim of a full 22.62 GB network transfer. Personal models, shared services, Applications and prior ZIPs preserved. Known layout and receiving-Mac limitations remain.

### Completed task card — EAR-006 (2026-09-28)

- **Outcome:** output-format selection stops at an explicitly introduced content clause; format words inside document content do not override the request. Writer storage and receipts share the fallback MIME type, repairing correct Markdown files rejected for inconsistent metadata. No verifier, model or parameter relaxation.
- **Closure owner / branch:** Codex session `01a0e505-1649-7011-85bc-d9a85995ad92`, `codex/ear-006-measured-behavior`; app source `8bb38c5`. No active implementation owner after closure.
- **Evidence:** prospective v2 corpus clarified terminal punctuation and literal newlines with unchanged expected content. Fresh development baseline 81/90 → frozen candidate 90/90; reserved baseline 18/30 → 30/30, no reserved-driven repair and no regression. V1 failed attempts, initial resource-release failure and both earlier candidates remain unchanged historical evidence. [V2 observations](docs/validation/ear-006/observations-v2.md), [v1 failures](docs/validation/ear-006/observations.md).
- **Delivery:** signed/notarized 0.1.20, 103 host/final-bundled tests; native-started quick 15/15 and extended 48/48, actual exports, native first-action PDF/preview/Cancel/Save and exact bytes, Markdown, Medium/Light, Stop/typing and subsequent visible success. All 1,710 bundle files unchanged, post-use signature/staple/Gatekeeper accepted. [Release](docs/release-0.1.20.md).
- **Preservation / limits:** 0.1.19 and older ZIPs, Applications, personal data/models and shared Docker/Ollama preserved. Normal app startup replaced only the old identified task listener with the exact bundle revision. Historical intermittent blank-window/preview anomaly remains undiagnosed; current native checks needed no resize. Prior transient resource-release failure did not recur but its root cause is unestablished. Receiving-Mac/fresh-offline/login/restart/sleep-wake and universal semantic correctness remain unverified.
- **Handoff at EAR-006 closure (historical):** scope EAR-101 only; that scoping is now recorded below. No deferred runtime installation, model migration, fine-tuning, RAG or updater was automatically activated.

### Delivered task card — EAR-101 (scoping 2026-09-29; delivery 2026-10-09)

- **Outcome:** `document.text.export@1.0.0`: one explicit current literal TXT block produces one verified downloadable UTF-8 attachment; saved bytes equal the frozen canonical input. Existing file actions remain available.
- **Closure owner / branch:** Codex, session `01a12011-fb9b-7a62-866e-a9a448689317` / `codex/ear-101-document-scope`; HEAD `d9a92db06a1247259ce7e9cfbd0237b0eedc0ada` plus `output/ear-101/repair-loop-2026-10-09/source-r8.json`. Existing dirty work was preserved; no clean-commit identity claimed. Prior implementation owner/session remains recorded in [implementation evidence](docs/validation/ear-101/implementation.md).
- **Scope:** activation/exclusions, fixed literal input/filename/limits, trusted identity/permissions, existing writer/storage/task/diagnostics/download integration, exact-content verification, one bounded correction, replay and cancellation. [Contract](docs/skills/document-text-export/contract.md), [acceptance card](docs/skills/document-text-export/acceptance.md).
- **Necessary repairs:** attempt-specific provider completion correlation; skill-only resolved writer schema; authenticated TXT byte viewer with late-response protection; shorter attachment cache; support-script/assets installation and the user-authorized Arc Heavy composer alignment.
- **Final proof:** 134 host and extracted-bundle tests with bytecode disabled; all twenty backend resources match the fresh 42/42 r6 campaign. Final r8 native F01/F02/F03 exact 38/45/27-byte saves, Cancel, real local viewers, Stop/first recovery, invalid/download-error recovery, chat reopen/repeat save, PDF, Light/Medium, typing recovery, native-started quick 15/15 and extended 48/48. Additional fresh TXT visual sequence requires no resize/reopen. [Final evidence](docs/validation/ear-101/repair-loop-2026-10-09.md).
- **N07:** repeated because flow source changed. Native Light save and Medium Stop/first recovery/save passed with denied external routes in the prepared isolated backend and allowlisted existing local Ollama access. Host internet stayed available. Historical [candidate-8 N07](docs/validation/ear-101/n07-candidate8-2026-10-09.md) and all failed/incomplete candidates remain preserved; they are not substituted for final gates.
- **Distribution closure:** **0.1.21 delivered 2026-10-09**, signed/notarized, ticket valid and Gatekeeper accepted after use; 1,711 bundle files and bytecode unchanged. All 28 original ZIP hashes and the failed candidates preserved. [Release record](docs/release-0.1.21.md).
- **Limits:** Scarica still has demonstrable additional UI waits (minimum 1.080/3.374/9.233 s on F01/F02/F03); no zero-latency claim. Historical PDF compositing may require resizing. Another Mac and fresh offline installation remain unverified. No Applications replacement, model/dependency installation or shared-service restart.
- **Excluded/retained:** general skill loader/catalog, role activation, richer document formats, media, RAG, training, cloud, runtime migration, updater and crash-safe storage redesign remain deferred under existing IDs/specifications. No accepted future requirement was discarded.
- **Historical evidence:** [scoping](docs/validation/ear-101/scoping.md), [candidate implementation](docs/validation/ear-101/implementation.md), [failed earlier distribution](docs/validation/ear-101/distribution-2026-10-09.md), [Heavy layout](docs/validation/ear-101/heavy-layout-2026-10-09.md).

### Verified task card — EAR-102 first frontend increment (2026-10-10)

- **Observable outcome:** an explicit current brief produces one autonomous HTML prototype, generated with an already available local model, verified as a real chat artifact, saved through the native download flow and usable offline after preparation. First bounded role skill: `frontend.prototype.create@1.0.0`; this is not completion of all five role packs.
- **Implementation boundary:** a trusted local renderer converts a bounded model-supplied design specification into self-contained HTML/CSS and trusted interactions (filterable catalog, local form or FAQ). User/model strings remain data; no arbitrary model code execution, filesystem/shell access, network dependencies or cloud fallback. Declare unsupported requests honestly.
- **Technical references:** [contract](docs/skills/frontend-prototype/contract.md), [acceptance](docs/skills/frontend-prototype/acceptance.md); files available in the isolated worktree until integration.
- **Acceptance:** freeze contract and positive/negative/error fixtures before inference; prove contract/permission/input binding, real artifact structure/bytes, native save/open, desktop/mobile interactions, prepared isolated offline generation/use, Stop/no attachment and first-success recovery, invalid-input/error/replay and existing TXT/PDF/chat/diagnostic regressions. Subjective brief usefulness and visual quality remain separate reviewed evidence.
- **Closure owner / branch:** Codex/session `01a120b7-a9d4-7cf2-8abc-335cdfee6e4e`, branch `codex/ear-102-frontend-prototype`; source81cfc21/300fa2b/3ac74cc, evidence41f6f5d/26df961. Verified locally2026-10-10; no active owner after closure. Worktree retained for later review/integration.
- **Preservation:** delivered 0.1.21 ZIP SHA-256 verified unchanged `0100a96584a63fe39799cafb049b9584d4c8481b4f3fb2208e3fc5b56060ef24`. Inherited EAR-101 source frozen as worktree commit `0a80d6e`; primary dirty/staged/untracked work preserved, no personal app/shared service replacement. A harness diagnostics-path mistake appended redacted synthetic entries to the default store; preserved and disclosed in evidence.
- **Retained scope:** backend, complete frontend project editing/API integration, complete UI/UX role, media manager/editor and general role catalog remain planned under EAR-102; no ID is cancelled or silently marked complete. No release, model/dependency installation, runtime migration, RAG, training or updater included.
- **Verified progress:** final source81cfc21/300fa2b/3ac74cc:204/204 host and external bundled-Python tests; final strict Light/Medium r13 8/8, cleanup released. Native Markdown creation/reopen/Save also passes with69 exact bytes; upstream Markdown preview remains No content/blank, not a rendering PASS. Native final catalog7751bytes has exact names/categories/order; Cancel/Save/reopen same ID/bytes, final Stop/first recovery, invalid/first recovery, download fault/restored first Save and TXT/Medium regressions pass. Quick15/15, extended48/48 and typing interruption released; profiles preceded final frontend-only semantic/options fixes, final204/current native Stop cover those revisions. Final bundle1718files unchanged after use/quit, ad-hoc seal valid. Prepared isolated offline probes denied external connections; saved bytes interact in desktop/mobile loopback browser. [Evidence and retained failures](docs/validation/ear-102/implementation-2026-10-09.md). Direct saved-file opening/filter passed by user confirmation2026-10-10, “funziona perfettamente”; bounded first increment verified, no delivered claim.
- **Manual gate closure, 2026-10-10:** user confirms “funziona perfettamente” after the direct opening/Manuali-filter request for output/ear-102/native-save/ear102-final.html. Recorded as user observation, separate from prior HTTP automation; the file remains7751bytes with the qualified hash. The earlier file:// automation blocker is resolved by this report, with historical failure evidence retained.
- **Delivery / limits:** verified only in the development worktree; distributed0.1.21 remains unchanged. Other roles, full project editing/API integration and release remain deferred; known Markdown preview and historical native rendering limits remain explicit.


### Active task card — EAR-102-D01 developer workspace and source/build workflow

- **Owner / branch:** same session, `codex/ear-102-developer-roles`, reused worktree. Independent specialists own disjoint intent/routing and workspace tests; main chat owns host integration, inference and overall delivery.
- **Outcome:** explicit developer requests produce real source files in a controlled local project, build/test/run through available local tools, expose verified source/build artifacts and actual status/errors. The user's Rust Snake request must create .rs source and a playable macOS executable with a real save-to-Desktop flow. Do not replace this with an HTML demo, code pasted in chat, fabricated attachment or deadline-only change.
- **User regressions:** retain all three Arc Medium timeouts and Light unsupported .rs screenshot evidence. Original plain and bullet-formatted prompts, history/follow-up activation, first successful request, Stop/process cleanup/recovery, malformed plans/path/symlink/authority and repeated-request/artifact idempotency.
- **Preparation / preservation:** Rust1.97.1, Cargo1.97.1 and Node already available on this Mac. Inspect prerequisites; do not install models or dependencies implicitly. Primary services11434/47321/47322 and personal data are shared, inspect without restarting. Owned fixture services are separate.
- **Sequential scope retained:** **EAR-102-D02 frontend role** — edit local projects, screens/forms/loading/error states, builds and actual API integration with interaction/visual/accessibility proof. **EAR-102-D03 backend role** — endpoints, actual defect correction and data migration with behavioral/error/compatibility/recovery proof. Both authorized by the user; activate one after the preceding increment closes. UI/UX/media/catalog requirements remain retained under the parent ID.
- **Technical references:** [contract](docs/skills/developer-project/contract.md), [acceptance](docs/skills/developer-project/acceptance.md), [installed failure diagnosis](docs/validation/ear-102/developer-loop/installed-failures.md). The actual Medium requests were extraction/45s; .rs was supported but action intent was rejected. The developer engine now performs build/test feedback and real artifacts; graphical/user-case qualification is unfinished.
- **Current evidence:** [developer-loop observations](docs/validation/ear-102/developer-loop/progress.md) retain all failed campaigns and actual artifact/native observations. Frozen94a1906 Event Capacity DEV passes400 host/400 external bundled tests, JS3/Swift/shell14 and1732 sealed-file qualification. Source-only .rs/native Cancel/Desktop Save, Stop/first recovery, automatic deadline-failure closure/first subsequent request pass separately. Native U01r4 creates a449589-byte verified ZIP, Cancel/reopen/Desktop Save matches SHA b60e1776; its first subsequent35-byte after-r4.rs request also passes. Tooling/artifact success does not establish playable acceptance.
- **Remaining D01 failures:** original U02r2 fails rapid input and full capacity; actual native model follow-up repairs both and passes native growth/WASD/body collision/R/Escape plus fixed independent conditions. That is recovery, not fresh original first-action success. U01r3 fails900-second deadline with13/15 tests and no artifact; its first41-byte .rs recovery passes. Fresh U01r4 on94 passes14/14 model tests but only1/6 independent conditions, and fails rapid input/body history: head+len reconstructs every body horizontally, causing a native false Game Over after Up→Left. Scalarlen400 guard/reset passes, while actual occupation is20 cells; full400-cell gameplay is not qualified. Preserved sources/ZIP/oracles remain unchanged; fresh Light/Medium cases and remaining lifecycle/replay/offline acceptance stay open.
- **Current repair:** precise literal diagnostics/fallback and generic event-order/capacity guidance are qualified, but94 has not met fresh Snake acceptance. U01r3 thinking repair changes only two fixtures (own15/15, independent6/6 and rapid PASS; actual400-cell food placement still times out2.006s). Both default and low explicit U01r4 review time out420s without content; same-input think:false finishes17.789s but falsely confirms unchanged defective sourcee04, so all three self-review profiles are rejected. Separate read-only static critic finishes60.943s and identifies the body-history representation defect, but its example traces contain inaccuracies; independent source/evidence audit records these explicitly. Source-bound raw-critic repair fails482.351s after two generations: actual Vec body/history and vacating-tail handling are added, build passes but16/18 own tests leave two incoherent collision fixtures. No ZIP is exported. The next context exceeds27648 bytes: frozen engine minimum27907, wrapper27949. Diagnostic action deduplication preserves the full source/request/API and late directive at27441 bytes; runtime fallback efficacy is pending. Original compiler PASS was preserved and no externally corrected feedback injected. Model findings are not verified compiler/native evidence. Separate read-only review integration and compact context fallback are being prepared in the worktree, with source-bound concerns and unchanged420/900s budgets; not adopted in the frozen DEV. No global setting change or DEV hotpatch; preserve420/900s budgets, acceptance and prior failures. Semantic repair and fresh-generation efficacy remain unproved.
- **Isolation:** internal host-owned TCP leases reserve both IP families and default-deny network for Python/Node tests, including revocation/cache binding/Stop. L01 canary checks pass; actual D02/D03 listener/API integration remains a sequential requirement. Immutable generic macOS support contains no Snake logic or substituted application tests.
- **Native fixture / preservation:** root quits old Literal28 with1732 unchanged files/strict-deep signature PASS, then switches only its idle owned listener to frozen94 Resources/module9dc68b8a after all shared/owned queues are empty. Fresh U01r4 chat1e33959e-763d-4992-b378-c0075aec1090/assistantcfbfd61e-632b-47c0-8b0b-6be32ba5a77f retains51 external-denied/local-chat/Ollama-available samples. Its controlled extracted game exits0, owned PID58383 is reaped and private temp removed. Earlier game processes observed separately are preserved, not attributed to this driver. Stable0.1.21 ZIP hash reverified unchanged. No fresh offline-install or full accepted offline-workflow claim.
- **Delivery boundary:** full EAR-102 Frontend/Backend goal remains active; D01 is in_progress. Stable0.1.21/old ZIPs/Applications/data/models/shared services remain preserved. No new version delivered and no D02/D03 implementation claimed.
- **Next action:** D01 qualify the current developer source and repair the original Snake cases through actual generation/build/native game/Desktop save, Stop and first recovery. Stay on D01 until its outcome passes; the overall Frontend/Backend goal remains active through D02/D03.

## Deferred backlog — not concurrent work

These are retained product requirements and planned future work, not discarded ideas. Their implementation is postponed, not removed; technical experiments such as model training still require their stated feasibility/evaluation gates. They are not yet session-sized commitments. Before activating one, give it a bounded task card and acceptance criteria here. Reliability queue above takes precedence. The ordering of the creative items is the preferred sequence within that future area, not permission to start now.

EAR-101 retains its ID in the [delivered task card](#delivered-task-card--ear-101-scoping-2026-09-29-delivery-2026-10-09). Its broader skill requirements and EAR-102 remain planned; only the bounded TXT contract was delivered.

| ID | State | Direction / source |
|---|---|---|
| EAR-102 | first frontend increment verified; D01 in_progress, D02/D03 authorized sequentially; other roles deferred | Frontend engineer, backend engineer, UI/UX designer, media manager and media editor role packs; [role/skill specification](docs/skill-system.md), with controlled project/file/tool execution and verification |
| EAR-103 | deferred | Hardware design and engineering workflows with local reference material, appropriate design/simulation tools and verifiable deliverables; scope individual tasks before implementation |
| EAR-110 | deferred | Shared media project/job storage, progress, cancellation and recovery only as needed for the first complete media workflow |
| EAR-111 | deferred | Editing existing photos/clips into a verified MP4; [video specification](docs/video-capabilities.md) |
| EAR-112 | deferred | Reusable brand kits |
| EAR-113 | deferred | Image preparation, covers and carousels |
| EAR-114 | deferred | Transcription and editable subtitles |
| EAR-115 | deferred | Audio editing and mixing |
| EAR-116 | deferred | Content adaptation into multiple formats |
| EAR-117 | deferred | Generated voiceover |
| EAR-118 | deferred | Model-generated video scenes; separate runtime/resource/quality evaluation |
| EAR-120 | deferred | Targeted RAG improvement for document collections, only from measured full-context/retrieval limitations |
| EAR-121 | deferred | LoRA/QLoRA pilot on a narrow recurring failure with curated data and held-out evaluation; no training on private chats by default |
| EAR-122 | deferred | Ollama/llmster or MLX experiments; existing separate comparison remains research and cannot migrate the active runtime implicitly |
| EAR-130 | deferred | Centralized signed updater, Sparkle or equivalent, with hosting, service coordination, migration/recovery and a real upgrade test; manual ZIP updates continue |
| EAR-140 | deferred | Transferable offline installation/resource packs, local knowledge/tool availability checks and recovery; distinguish offline operation after preparation from fresh offline installation |

Creative details: [capability specification](docs/creative-capabilities.md). Local tool observations: [historical capability audit](docs/capability-audit.md), to be refreshed when relevant.

## Preservation and traceability

No accepted requirement is silently deleted or marked cancelled when sessions are narrowed. Keep its ID, specification and dependency here; cancellation requires an explicit user decision recorded with date/reason. Merging tasks must retain an old-to-new ID mapping. An unavailable tool or failed experiment is a blocker/negative result, not permission to erase the product requirement.

Exact pre-consolidation snapshots from commit `73c5971` are retained as historical text, **not active roadmaps**: [old roadmap](docs/planning-history/roadmap-before-consolidation-2026-09-24.txt), [old reliability plan](docs/planning-history/reliability-plan-before-consolidation-2026-09-24.txt).

| Previous information | Current destination |
|---|---|
| First-launch packaging, downloads, residency, context and setup cancellation | Delivered release records below; preserved regression obligations and baseline |
| Receiving-Mac Stop/history/reopen and PDF/image/download checks | Outstanding device evidence below; EAR-001 and portable coverage EAR-003/EAR-004; remote checks remain open until actually performed |
| Reliability Task A | EAR-002, unchanged technical requirements in reliability specification |
| Reliability Task B | EAR-003 quick profile + EAR-004 extended profile; both export evidence |
| Reliability Task C, PDF and Heavy | EAR-001 + EAR-005, separate outcomes; technical requirements retained |
| Reliability Task D, prompts/examples/parameters | EAR-006; RAG and fine-tuning evaluation retained as EAR-120/EAR-121 |
| Centralized updates | EAR-130; manual ZIP distribution remains current policy |
| Exact calculation, reasoning selection, timeouts and cancellation | 0.1.11 record and mandatory relevant regression checks |
| Shared media foundations and all eight creative capabilities | EAR-110 through EAR-118; complete original creative specification retained |
| Video editing/generation stages and detailed acceptance checks | EAR-111/EAR-118 and unchanged video/skill specification bodies |
| Professional roles and executable skill design discussed in chat | EAR-101 bounded TXT contract delivered under the same ID; EAR-102 and all wider skill-system requirements remain retained in the specification |
| Local engine comparison | EAR-122, isolated research; no implied runtime migration |
| Product purpose: useful without internet, for everyday, technical and creative work | Product purpose above; EAR-103 engineering/hardware, EAR-140 offline preparation/recovery and offline acceptance of each implemented workflow |

## Delivered foundations and outstanding device evidence

- **0.1.11:** bundled Python; arithmetic/cancellation and auxiliary-generation fixes; native/bundled validation. [Record](docs/release-0.1.11.md).
- **0.1.12:** automatic Light/Medium plus document/image downloads, memory-aware preparation, optional Heavy menu download and no periodic chat-time preload. [Record](docs/release-0.1.12.md).
- **0.1.21:** EAR-101 literal TXT export, exact native saved bytes/local viewer, prepared isolated offline, quick 15/15, extended 48/48, 134 host/external-bundled tests and post-use signing/integrity. [Record](docs/release-0.1.21.md).
- **0.1.20:** EAR-006 measured file-output reliability; 90/90 development, 30/30 reserved, 103 host/final-bundled tests, native quick 15/15 and extended 48/48, file/download/Stop/typing regressions and post-use integrity. [Record](docs/release-0.1.20.md).
- **0.1.19:** EAR-005 Heavy discovery; 101 host/final-bundled tests, native actual isolated partial/cached pull/Stop/retry/inventory, 48/48 extended and 15/15 quick, native regressions and post-use integrity. [Record](docs/release-0.1.19.md).
- **0.1.18:** EAR-004 extended verification; 94 host/final-bundled tests, native-started 48/48 extended and 15/15 quick, native regressions and post-use integrity. [Record](docs/release-0.1.18.md).
- **0.1.17:** EAR-003 quick verification; 87 host/bundled tests, real native-started 15/15 backend run, Stop/partial export/busy/typing/recovery and PDF/download checks. [Record](docs/release-0.1.17.md).
- **0.1.16:** EAR-002 local diagnostics and native response finalization; 71 host/bundled tests, real partial/final exports and native chat/PDF/Stop/recovery gates. [Record](docs/release-0.1.16.md).
- **0.1.14:** EAR-001 verified file actions, first-action native PDF/open/save, bounded recovery and idempotency; 60 host/bundled tests and signing/notarization/Gatekeeper after use. [Record](docs/release-0.1.14.md).
- **0.1.13:** fixed binary-plist DMG mounting; native phased setup and automatic local setup-failure reports; 48 tests on host/bundled Python and native smoke evidence. [Record](docs/release-0.1.13.md).
- **Receiving Mac:** first installation and first answer confirmed by the user. Stop/recovery, history across three full reopenings, image behavior, login, sleep/wake and system restart are not established by that report. The PDF screenshot was the EAR-001 regression description. First-action behavior is now verified locally in 0.1.14; no receiving-Mac confirmation of that fix is claimed.
- Canonical identity `final-1` and capability/skill specifications exist; specification completion does not mean runtime integration. Preserve existing model/context and local-data policies unless the selected task explicitly changes them.

## Session handoff

| Field | Latest record |
|---|---|
| Date / scope | 2026-10-10 — first HTML increment verified; expanded EAR-102 Frontend/Backend loop activated |
| Result | D01 tooling implemented in retained worktree; qualification open. Native U01r4 ZIP/save and own14 tests pass, but body-history/rapid-input/native gameplay fail. Raw-critic repair adds actual body state but fails16/18 tests and context size; no accepted game. First HTML increment stays separately verified |
| Delivered baseline | **0.1.21** unchanged; ZIP and prior release evidence preserved while user tests it |
| Owner / branch | Codex/session `01a120b7-a9d4-7cf2-8abc-335cdfee6e4e`; `codex/ear-102-developer-roles` in retained worktree |
| Validation / remaining work | Frozen94a1906 passes400 host/400 external-bundle tests and1732-file/deep-strict signature checks. Recovered U02r2 game passes separate behavioral/native checks, not fresh first-action acceptance. Fresh U01r4 fails independent/native behavior; source-bound review and action deduplication are in preparation. Fresh original Light/Medium, native lifecycle/replay/offline acceptance and D02/D03 remain open. Current D01 is not released. [Retained progress/failures](docs/validation/ear-102/developer-loop/progress.md) |
| Next action | **EAR-102-D01 only while unfinished:** diagnose the actual installed .rs/Medium failures, implement controlled project/source/build workflow and prove Rust Snake; D02 frontend and D03 backend remain authorized sequential successors |

Future session closure replaces this compact handoff and updates the relevant task row; detailed test history stays in release/validation evidence. Git history preserves prior roadmap checkpoints.

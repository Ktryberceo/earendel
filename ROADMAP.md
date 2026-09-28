# Earendel — authoritative product roadmap

Updated: 2026-09-28. This file is the **single source of truth for priority, task state, active ownership, delivery baseline and the next session**. User instructions can change priorities; record the decision here before continuing. Conversations and other documents must not become competing task lists.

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
| Distributed baseline | **0.1.19**, app source `0351b67`; delivered 2026-09-26 after EAR-005 local release gates; [release evidence](docs/release-0.1.19.md) |
| Baseline artifact | `dist/ear-005-release/Earendel-0.1.19.zip`; SHA-256 `467ea8b2887518b4789633a0d109999da2ce876d6afeff9d077f13d62172e6bd`; 0.1.18 and all previous ZIPs preserved |
| Receiving Mac | User confirmed 0.1.13 installation/first answer and reported PDF retries; **0.1.14–0.1.19 receiving-Mac verification pending** |
| Known priorities | EAR-005 completed; next only EAR-006 measured behavior evaluation. Keep native UI and receiving-Mac evidence distinct from backend results |
| Active implementation task | **EAR-006** — resumed: unambiguous v2 evaluation, file-output stability and release gates |
| Owner / branch for active task | Codex session `01a0e505-1649-7011-85bc-d9a85995ad92` / `codex/ear-006-measured-behavior`, 2026-09-28 |
| Next task | **EAR-006 only** — clarify exact-content evaluation prospectively, establish a new baseline and resume the unchanged acceptance gates |
| Distribution policy | Manual signed/notarized ZIP replacement in Applications; preserve data and models |

**Delivery exception, 2026-09-25:** after the failed native gate and its reproduction on 0.1.14 were reported, the user explicitly requested “consegna la nuova versione”. Deliver the unchanged signed/notarized 0.1.15 ZIP with this limitation disclosed. This authorizes delivery, not a false PASS or EAR-002 completion. Normal release gates remain mandatory for subsequent releases. **Superseded by 0.1.16:** the reproduced empty-response and first-action PDF gates passed before delivery; see the closure evidence above.

Do not confuse repository HEAD with a distributed release. The baseline stays here until a replacement artifact passes its release gates and is delivered. Preserve prior ZIPs and evidence. Application rollback alone may not reverse a data migration; any migration requires a separate compatibility/recovery plan.

**User feedback, 2026-09-28:** “ho visto funziona”. General confirmation of use only; it does not establish every gate, another-Mac acceptance or the cause of the earlier screenshot 500.

**User direction, 2026-09-28:** “rendi tutto stabile per favore e dammi una 006 funzionante e stabile”. Resume EAR-006 through verified delivery; supersede the exhausted v1 two-attempt session limit with a prospectively frozen v2 corpus and outcome-based correction. Preserve every v1 failure. Scope remains one reliable file-output behavior plus necessary release regressions; no model/runtime migration, new RAG or updater.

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
| 6 · **EAR-006** | in_progress · 2026-09-28 · gate failed | Improve one measured behavior using instructions/examples or tool logic, backed by comparative evaluation | 40 frozen cases (30 development / 10 reserved); baseline 81/90, two candidates 84/90; PDF 0/3 → 3/3, TXT content 0/3, 81 previously passing repetitions preserved. 102 host tests; no promotion, reserved/native/package gates pending. [Evidence](docs/validation/ear-006/observations.md) | [Model behavior evaluation](docs/reliability-plan.md#model-behavior-evaluation-ear-006) |

Dependencies: EAR-001 is independent of the future telemetry system. EAR-003 uses EAR-002; EAR-004 extends EAR-003. EAR-005 does not require a model/runtime migration. EAR-006 uses accumulated failures and evaluation infrastructure. No session implements the entire table.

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

### Active task card — EAR-006 only

- **Goal:** improve one measured behavior using application/tool contracts or instructions/examples, backed by comparative evaluation; [specification](docs/reliability-plan.md#model-behavior-evaluation-ear-006).
- **Owner:** Codex session `01a0e505-1649-7011-85bc-d9a85995ad92`, branch `codex/ear-006-measured-behavior`, 2026-09-28. Session resumed on user request; controlled sequential evaluation active. Pre-existing changes preserved.
- **V1 result (preserved):** 40 frozen cases; 30 development cases × 3 repetitions. Baseline 81/90; both candidates 84/90. The output-format contract repairs PDF 3/3 but TXT fails the frozen exact-content oracle 3/3. No regression in 81 previously passing repetitions; independent Markdown failure remains. 102 host tests pass. Two-attempt limit reached; no PASS/promotion. [Detailed evidence](docs/validation/ear-006/observations.md), [all comparative outcomes](docs/validation/ear-006/comparison.json).
- **V2 progress:** fresh clarified baseline 81/90 with released cleanup. Markdown diagnostic proved correct bytes but receipt `application/octet-stream` vs null stored MIME; fixed the writer's fallback without relaxing verification. Candidate combines this single additional correction with the retained format-clause fix; 103 host tests pass, full repeated development evaluation running. [Hypothesis/evidence](docs/validation/ear-006/hypothesis-v2-mime.md). No v2 reserved results consulted and no delivery claimed.
- **Retained work:** unshipped output-format contract prototype, targeted regression test, versioned 30/10 fixtures, repeatable driver and strict protocol. The ineffective instruction attempt is preserved in history/evidence but removed from the working prototype. Shared filter restored to baseline.
- **Remaining:** resolve literal-content/terminal-punctuation ambiguity prospectively with a new version and fresh repeated baseline, never relabel v1 failures or weaken thresholds. Then required reserved comparison, native regressions and final-ZIP gates. Reserved v1 cases remain unused. Repeat quick and extended before delivery because an initial resource-release failure occurred; its cause is not established. Establish the exact package/live listener for native evidence, since the running listener was older than 0.1.19.
- **Excluded:** fine-tuning, model substitution, runtime migration, RAG, updater and unrelated features. 0.1.19 and older ZIPs, Applications, personal data/models and shared services preserved. No new release delivered; known layout and receiving-Mac limits remain.

## Deferred backlog — not concurrent work

These are retained product requirements and planned future work, not discarded ideas. Their implementation is postponed, not removed; technical experiments such as model training still require their stated feasibility/evaluation gates. They are not yet session-sized commitments. Before activating one, give it a bounded task card and acceptance criteria here. Reliability queue above takes precedence. The ordering of the creative items is the preferred sequence within that future area, not permission to start now.

| ID | State | Direction / source |
|---|---|---|
| EAR-101 | deferred | Minimal skill routing, tool permissions and result verification for one existing document capability; [preserved skill-system requirements](docs/skill-system.md) |
| EAR-102 | deferred | Frontend engineer, backend engineer, UI/UX designer, media manager and media editor role packs; [role/skill specification](docs/skill-system.md), with controlled project/file/tool execution and verification |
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
| Professional roles and executable skill design discussed in chat | EAR-101/EAR-102 and skill-system specification |
| Local engine comparison | EAR-122, isolated research; no implied runtime migration |
| Product purpose: useful without internet, for everyday, technical and creative work | Product purpose above; EAR-103 engineering/hardware, EAR-140 offline preparation/recovery and offline acceptance of each implemented workflow |

## Delivered foundations and outstanding device evidence

- **0.1.11:** bundled Python; arithmetic/cancellation and auxiliary-generation fixes; native/bundled validation. [Record](docs/release-0.1.11.md).
- **0.1.12:** automatic Light/Medium plus document/image downloads, memory-aware preparation, optional Heavy menu download and no periodic chat-time preload. [Record](docs/release-0.1.12.md).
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
| Date / scope | 2026-09-28 — **EAR-006 incomplete**, one measured file-output behavior |
| Result | Frozen 40-case protocol; baseline 81/90, two candidates 84/90. PDF repaired in backend 3/3; TXT literal-content gate failed 3/3. Two-attempt stop condition reached; [evidence](docs/validation/ear-006/observations.md) |
| Runtime change / new release | **No new release**. 0.1.19 remains distributed, ZIP/hash unchanged. Shared filter restored; unshipped contract prototype retained on branch, ineffective instruction removed |
| Validation | 101 baseline / 102 prototype host tests; diagnostic backend quick 15/15; all before/after attempts and actual synthetic artifacts retained. 81 previously passing repetitions preserved; reserved/native/final-package gates not completed |
| Limits / remaining evidence | Initial resource_release_failed retained, cause unknown. TXT terminal-period ambiguity needs prospective clarification and fresh baseline. Markdown remains failed; known blank-window/preview and receiving-Mac evidence remain open. Running older listener must not be mistaken for 0.1.19 |
| Owner / branch | Codex / `codex/ear-006-measured-behavior`; task retained, session execution closed; no evaluation process left running |
| Next action | **EAR-006 only** — resolve exact-content evaluation prospectively, rerun a fresh baseline and complete its unchanged comparison/native/package gates; do not start a deferred task |

Future session closure replaces this compact handoff and updates the relevant task row; detailed test history stays in release/validation evidence. Git history preserves prior roadmap checkpoints.

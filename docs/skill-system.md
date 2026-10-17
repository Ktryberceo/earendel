# Earendel skill system — preserved product requirements

Specification recorded from the 2026-09-24 discussion. **ROADMAP.md is the sole authority for task state, priority and activation:** [EAR-101 / EAR-102](../ROADMAP.md#deferred-backlog--not-concurrent-work). These capabilities remain planned for later implementation, not discarded. This file is not an installed skill or a working runtime.

## Roles and executable skills

A professional role groups smaller, testable skills. Frontend engineer, backend engineer, UI/UX designer, media manager and media editor are distinct role packs. An individual skill defines a bounded operation and a verifiable output. Role names alone do not confer tool access or execution capability.

| Role | Operations to support | Evidence of completion |
|---|---|---|
| Frontend engineer | Implement screens, forms, loading/error states, layouts and API integration | Build, interaction checks and visual/accessibility review |
| Backend engineer | Implement endpoints, fix defects, design data migrations | Behavioral/error tests and compatibility/recovery verification |
| UI/UX designer | Design flows, reusable components, empty/error states and prototypes | Navigable prototype or implemented flow, consistency and visual review |
| Media manager | Plan content, adapt approved assets to channels, organize deliverables | Complete brief-aligned assets and formats |
| Media editor | Edit clips/audio and compose titles/overlays | Playable verified media, inspected content and technical properties |

## Fundamental cross-role skill: REA

User requirement2026-10-15: [REA — Reverse Engineer Anything](https://github.com/morluto/rea) must be a fundamental capability of Earendel and its engines. Preserve this as a shared skill/tool layer across Light, Medium and Heavy, rather than a role name or a personal Codex installation. It must analyze selected software/artifacts locally, explain findings with verifiable evidence and support subsequent development. Instructions alone do not supply the executable tools or change model weights. The [technical integration requirement](archive/codex-2026/planning/rea-core-skill.md) records dependencies, a bounded first static JavaScript/Electron increment and acceptance; native/dynamic/other-format requirements remain retained. ROADMAP.md owns EAR-104 priority and activation; no runtime installation or implementation is claimed here.

## Versioned skill package

Each skill carries activation and exclusion rules, required inputs/defaults, procedure, tools/dependencies/permissions, expected output contract, validation checks, examples and positive/negative/error test fixtures. A SKILL.md can describe the method, with supporting scripts/assets/schemas where needed. The product must enforce permissions and result validation in code; prose is not a security boundary or proof that tools exist.

Store a skill identifier/version in job diagnostics. Discover prerequisites on each Mac before advertising a capability as executable. Distinguish available, missing prerequisites, running, succeeded, failed and cancelled states. Provide real progress, cancellation, bounded recovery and idempotency through the common job layer instead of each skill implementing a different lifecycle.

## Routing, models and user experience

Select relevant skills automatically from the request, with an explicit role/skill override where useful. Load only the relevant instructions and tool schemas. Light, Medium and Heavy can execute different skills; do not require a separate model per role or equate Heavy with correctness. Choose execution based on demonstrated model/tool capability and available resources; missing dependencies must produce an actionable state rather than an invented result.

Show meaningful actions and outputs to users, such as creating a document or verifying a result. Ask only for missing essential inputs or consequential choices; reuse project context and sensible defaults. No implicit cloud processing, publishing or training on private conversations.

## Incremental implementation boundary

Validate the smallest skill contract on an existing document action first: request → write_file → retrieve/validate artifact → expose download. Extend to PDF reading, image analysis and a first media operation, each as separately scoped roadmap work with deterministic tests and native verification. Preserve source assets and user data. Developer roles require controlled project/file access, execution and review before being offered as functioning capabilities.

Use the runtime diagnostic and portable validation infrastructure for skill fixtures, timing and failure evidence. Never mark a skill successful merely because a model says it completed the work. Subjective design/usefulness still receives visual/human evaluation; automated validation should cover the reproducible parts.

Existing video-editing and video-generation SKILL.md specifications stay under docs/skills/ and remain specifications until tool adapters, dependencies, routing and acceptance tests are implemented. Their details are preserved in [video capabilities](video-capabilities.md). Fine-tuning is a separate future evaluation, not a prerequisite for roles or skills.

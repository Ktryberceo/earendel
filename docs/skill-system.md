# Skills and role packs

A skill describes a bounded operation, its inputs, prerequisites and expected evidence. A proposed professional role can group several skills. Listing a role or shipping a Markdown file does not grant tool permissions. The host and job implementation decide what can run. The [roadmap](../ROADMAP.md) records priorities.

| Implemented path | Source and evidence |
| --- | --- |
| Document text export | [Skill contract](skills/document-text-export/contract.md), [file-action contract](../scripts/file_contract.py) |
| Frontend prototype | [Specification](skills/frontend-prototype/), [chat plug-in](../scripts/frontend_prototype.py) |
| Developer project | [Project skill](skills/developer-project/), [job tools and implementation](../host/crates/job/src/) |
| Static software inspection | The local [REA adapter](../host/crates/host/src/rea_adapter.rs) accepts supported JavaScript-family source inputs and invokes a pinned tool with a scoped workspace. The [skill](skills/rea-static/SKILL.md) describes the evidence expected. This path establishes static observations only. |

The [developer skills](../scripts/developer-skills/) supply instructions for project jobs. The [job skill-source implementation](../host/crates/job/src/skill_sources.rs) controls input to the job. The [capabilities service](../host/crates/host/src/capabilities.rs) can report unavailable prerequisites, and [diagnostics](runtime-diagnostics.md) recognize skill identifiers and versions.

## Design requirements for additional skills

An implementable skill should specify when it applies, the inputs it needs, its tools and permissions, observable output and failure conditions. Provide positive, negative and error fixtures. Check the artifact independently when possible and use human review for subjective qualities.

Frontend, backend, interface design, media management and media editing are proposed role packs. The [video capabilities](video-capabilities.md), [video-editing specification](skills/video-editing/SKILL.md) and [video-generation specification](skills/video-generation/SKILL.md) record intended workflows. A complete skill needs a routed implementation, available prerequisites and evidence from the actual workflow.

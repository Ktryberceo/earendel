---
name: video-generation
description: Generate new moving scenes from text or reference images using an available dedicated video model. Use for synthesized actions or scenes; route simple photo animation, text overlays and music assembly to video editing.
---

# Video generation

Status: future repository workflow specification; no video generator is integrated by this file. The [capability audit](../../capability-audit.md) found no video model in Ollama and no configured generation runtime. Read the [capability design](../../video-capabilities.md) for prerequisites, resource ownership and Stage 2 acceptance criteria.

## Workflow

1. Confirm that the request needs synthesized scene motion. Use the [editing workflow](../video-editing/SKILL.md) when existing photos/clips with pan/zoom, text and music suffice.
2. Discover an actually configured video backend and its supported inputs, durations and output sizes. Arc/Ollama access, a model card or downloaded weights alone do not establish a functioning video generator. If none is available, state the missing integration rather than claiming generation has started.
3. Preserve the brief, references and scene plan. Select a supported model/runtime version and output settings. For local work, verify available memory and disk, model terms and whether text encoding is also local. For cloud work, establish the selected provider, uploaded materials and cost budget within the user's authorization before submitting; do not silently fall back to cloud.
4. Submit the smallest useful scene through the job manager, retaining its job ID, settings and provenance. Observe real progress and bounded failures. Inspect an existing provider job before retrying an uncertain submission so the same request is not billed twice.
5. Inspect the generated clip for brief adherence, motion defects and subject consistency. Record timing, memory and observed quality; do not generalize a single successful sample into a performance guarantee.
6. Revise only the affected scene where possible, preserving accepted clips. Pass selected clips to video editing for exact titles, logos, music and final export.

## Boundaries

- The generation worker loads/unloads the model and executes inference; the skill supplies instructions, not GPU capacity or model support.
- Honor job cancellation and verify completion or cancellation at the worker/provider. An interrupted chat response does not prove inference stopped.
- Keep originals and completed clips. Save the seed where supported without promising exact reproducibility.
- Deliver checked video files and their project records. Identify failed, unverified or unavailable steps explicitly.

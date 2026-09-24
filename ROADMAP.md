# Earendel roadmap

## Reasoning and exact calculation

In the repository, after the 0.1.10 delivery record. The installed app is still that build.

- [x] Separate information extraction, analysis, calculation, and tool actions.
- [x] Exact calculation goes through a deterministic calculator that checks the expression.
- [x] Choose reasoning on a representative set of requests.
- [x] Time limit, visible progress, and cancellation that stops the work.
- [x] A failed or expired request is reported as such. A fast wrong answer does not pass.


## Creative capabilities — priority order

Product plan in Italian: [Earendel — Piano delle capacità creative](docs/creative-capabilities.md). This is the delivery order; shared project/job infrastructure is a prerequisite. Existing video specifications below provide detailed acceptance criteria.

- [x] Document all eight capabilities, their dependencies, acceptance criteria and chat-model independence.
- [ ] Deliver shared project storage, job management, capability discovery, preview, cancellation and recovery.
- [ ] 1. Video editing and animation of existing materials.
- [ ] 2. Reusable brand kits.
- [ ] 3. Image preparation, covers and carousels.
- [ ] 4. Transcription and editable subtitles.
- [ ] 5. Audio processing and mixing.
- [ ] 6. Content adaptation into multiple formats.
- [ ] 7. Generated voiceover.
- [ ] 8. Generation of new video scenes.

## Video capabilities — recorded 2026-09-24

This section records planned video work. It does not replace the current release acceptance criteria or claim release completion.

- [x] Document the distinction between editing existing materials and generating new scenes.
- [x] Write repository skill specifications and acceptance criteria for both workflows.
- [ ] Stage 1: integrate local video editing and animation, including runtime discovery, project storage, preview, revision, cancellation and MP4 delivery.
- [ ] Validate Stage 1 end to end in the installed app with a representative photo/text/music workflow.
- [ ] Stage 2: benchmark a dedicated local video generator separately from the release/stability work; record quality, elapsed time, memory and cancellation behavior.
- [ ] Integrate model-generated scenes only after the benchmark and resource-management checks pass. Cloud generation remains an explicit optional route.

Design, ownership and completion criteria: [Video capabilities](docs/video-capabilities.md).

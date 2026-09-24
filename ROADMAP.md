# Earendel roadmap

## First launch on a second Mac

- [x] Bundle Python and stop requiring a developer environment.
- [x] Download Light and Medium automatically; provide an optional Heavy download in the native menu.
- [x] Show download/loading/readiness/errors; adapt dual residency to available memory without background preloads.
- [x] Match the prompt budget to the startup memory profile.
- [x] Stop the setup process group when the window closes; retain resumable downloads.
- [x] Verify the final signed/notarized 0.1.11 ZIP outside the repository, including three reopenings and no post-answer tasks.
- [x] Verify the signed/notarized 0.1.12 ZIP outside the repository, including bundled-script tests, native Stop, three reopenings and real Light/Medium responses.
- [x] Fix binary-plist mounting, add native phased preparation and automatic local failure reports; validate 0.1.13 from its final ZIP.
- [x] Receiving-Mac first installation and first answer: confirmed by the user on 2026-09-24 (not independently observed).
- [ ] On the receiving Mac: Stop, history and three reopenings.
- [ ] Next bounded task: PDF, image and real file download on the receiving Mac.

## Next bounded reliability work

Scope and acceptance gates: [Portable reliability and product adaptation plan](docs/reliability-plan.md). These items are planned, not shipped in 0.1.13.

- [ ] A: bounded local runtime diagnostics; export the last 24 hours and individual test-run evidence without private conversation content.
- [ ] B: portable “Verifica Earendel” runner, quick/extended profiles, cancellation, deterministic checks and automatic final/partial report. Run the extended profile here before distribution.
- [ ] C: require a real downloadable artifact before declaring file creation successful; reproduce the user's PDF follow-up failure with varied test cases.
- [ ] C: keep optional Heavy visible with download/state controls without making an absent model selectable for inference.
- [ ] D: evaluate application/tool contracts, instructions and examples on a versioned test set before considering fine-tuning.
- Manual updates remain ZIP replacement in Applications; preserve data and installed models.
- [ ] Later, separate task: centralized signed updates through Sparkle or equivalent, including service/data migration checks. Not part of the current reliability work.

## Reasoning and exact calculation

Included in 0.1.11. See docs/release-0.1.11.md for the verification boundary.

- [x] Separate information extraction, analysis, calculation, and tool actions.
- [x] Exact calculation goes through a deterministic calculator that checks the expression.
- [x] Choose reasoning on a representative set of requests.
- [x] Time limit, visible progress, and cancellation that stops the work.
- [x] A failed or expired request is reported as such. A fast wrong answer does not pass.

## Creative capabilities — priority order

Product plan in Italian: [Earendel — Piano delle capacità creative](docs/creative-capabilities.md). Evidence and the reuse decision: [Capability audit](docs/capability-audit.md) (24 September 2026). This is the delivery order; shared project/job infrastructure is a prerequisite. Existing video specifications below provide detailed acceptance criteria.

The audit found the Mac render tools already installed and found no media project in the running chat. It did not enable tools, download a model, or replace the installed app.

- [x] Document all eight capabilities, their dependencies, acceptance criteria and chat-model independence.
- [x] Audit installed Open WebUI 0.11.4, the running services, and the Mac media tools before adding a runtime.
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
- [ ] Stage 1: connect the Mac FFmpeg and `rsvg-convert` already measured in the audit to a local job, including project storage, preview, revision, cancellation and MP4 delivery. The Mac Homebrew build has no `drawtext` or subtitle filter.
- [ ] Validate Stage 1 end to end in the installed app with a representative photo/text/music workflow.
- [ ] Stage 2: benchmark a dedicated local video generator separately from the release/stability work; record quality, elapsed time, memory and cancellation behavior.
- [ ] Integrate model-generated scenes only after the benchmark and resource-management checks pass. Cloud generation remains an explicit optional route.

Design, ownership and completion criteria: [Video capabilities](docs/video-capabilities.md).

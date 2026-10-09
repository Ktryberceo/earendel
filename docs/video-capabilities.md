# Video capabilities

Supporting specification: **[ROADMAP.md](../ROADMAP.md) alone controls priority, status and execution**. The stages below describe technical dependencies within deferred media work.

Status: planned. Specification recorded on 2026-09-24. The [capability audit](capability-audit.md) on the same day measured the media tools already on this Mac and did not enable a video path in the app. No video service, model download, or automatic skill loading was added.

The broader [creative capability plan](creative-capabilities.md) places these video stages within the eight-capability delivery order and defines chat-model independence.

## Product intent

An example request is: “Make a 20-second vertical reel from these photos, with these words, my logo and this music.” Earendel should produce a preview, accept a revision such as “change only the second scene,” and deliver a playable MP4 and an editable project.

This first capability is **editing and animation of existing materials**. It does not require a generative video model. A separate later capability can generate new moving scenes, such as making a subject in a still image walk. Both produce real video files; their production methods differ.

## Two stages

| Stage | Capability | Execution | Skill specification |
|---|---|---|---|
| 1 — first priority | Arrange photos/clips, pan/zoom, transitions, exact text/logo overlays, music, optional supplied captions, export | Mac Homebrew FFmpeg 9.0.2 and ffprobe, plus `rsvg-convert` 2.63.2 for text. That FFmpeg has zoompan, overlay, AAC, libx264 and VideoToolbox; it has no drawtext or subtitle filter. The container FFmpeg is a different build and is not the product path | [video-editing](skills/video-editing/SKILL.md) |
| 2 — later feature | Generate new scenes from text or reference images, then use Stage 1 for assembly | Dedicated video inference service on the Mac, or an explicitly selected cloud provider | [video-generation](skills/video-generation/SKILL.md) |

Speech transcription and synthesized voice are separate optional dependencies. Do not imply that FFmpeg itself understands speech or generates music. Stage 1 can use supplied text and audio without either dependency.

## Proposed architecture

```mermaid
flowchart TD
    User[User: request and materials] --> Arc[Arc through Ollama: brief and scene plan]
    Arc --> Jobs[Earendel job manager: project, queue, state and cancellation]
    Jobs --> Edit[Local editing worker: existing photos and clips]
    Jobs --> Generate[Optional generation worker: new scenes]
    Weights[Model files downloaded from Hugging Face] --> Generate
    Generate --> Edit
    Edit --> Preview[Preview in Earendel]
    Preview -->|Revise selected scene| Jobs
    Preview -->|Accept| Export[MP4 and editable project]
    Jobs --> Store[Persistent project and job storage]
```

Responsibilities:

- Arc interprets the brief, prepares a structured scene plan and invokes narrow tools. Model text is not evidence of a completed render.
- Earendel owns capability discovery, dependency/version checks, project files, job IDs, queueing, progress, cancellation, timeouts and recovery. Load the relevant skill/tool schemas only when needed.
- A local editing worker executes validated render operations on the Mac, not in the Open WebUI container. Pass arguments as structured process arguments; do not interpolate user text into shell commands. Keep source materials intact and store outputs in the project's directory. Render each scene, then concatenate: one `zoompan`+`concat` graph in the audit kept the first scene for the whole file. A playable MP4 after Stop can be shorter than the plan; duration has to be checked.
- A separate generation worker owns model loading, inference and unloading. Model files on disk are different from weights loaded into GPU memory. Use a supported native Apple GPU runtime for the chosen model; do not assume an arbitrary Linux container can use Metal/MPS.
- Docker can continue to host the chat and its supporting services. The container has FFmpeg 5.1 with drawtext, only DejaVu fonts, a 2 GiB cap, and no Metal. Open Terminal is the documented shell companion for this Open WebUI version and is not configured; it is not a substitute for the Mac render tools. A skill, MCP server or plugin packages instructions or connectivity. The skill table on this install is empty.
- The proposed LTX family is a candidate, not a pinned dependency or a measured performance promise. Select a specific version and review model terms, disk requirements and native runtime support during Stage 2. Model availability on Hugging Face does not establish Ollama compatibility.

Use persistent job states such as queued, running, succeeded, failed and cancelled. A successful job requires a validated output file. After a restart, reconcile interrupted work before retrying; do not launch duplicate renders or duplicate paid requests. Preserve completed clips and the scene plan so that recovery can restart only incomplete work; resuming an inference mid-step depends on the engine.

Run one heavy local media job at a time initially. Measure memory pressure and contention with Ollama before admitting work. If needed, coordinate unloading of an idle chat model; do not interrupt unrelated active requests. Stop must terminate the owned worker and child processes or cancel the provider job, and report whether cancellation was acknowledged. Cloud submission requires the selected service, data transfer and cost budget to be clear before submission, with no silent local-to-cloud fallback.

## Stage 1 completion criteria

Use a representative fixture: five photos, a logo, Italian text with accents, and a supplied music track, producing a 20-second vertical reel. This is an acceptance example, not a fixed output format for all requests.

- The 24 September 2026 audit already recorded the tools, fonts, filters and codecs on this Mac. Repeat that check on another machine. Report missing requirements precisely; a skill file is not proof that tools are installed.
- Deliver a playable MP4 and a saved scene plan referencing durable source assets, with order, durations, crop/fit choices, overlays and audio settings.
- Check duration against the requested duration within one output frame, dimensions, codecs, frame rate, video decoding and audio presence. Visually inspect every scene and transition; listen to the audio for clipping, abrupt cuts and synchronization problems. Metadata alone is insufficient.
- Preserve exact requested words and the supplied logo. Keep important subjects and text in frame; do not stretch images or silently truncate captions.
- Revise one scene while retaining the accepted content of the others. A full final export may still need to run again.
- Cancel during rendering, verify the owned work ends, then successfully render a subsequent job. Recover a project after app restart without losing originals or falsely marking an incomplete export as complete.
- Validate preview, file download and reopening in the installed Earendel app. Record elapsed time and memory against the same fixture and keep UI interaction responsive; set release thresholds from measured baselines before acceptance.

## Stage 2 completion criteria

- Compare a short generated clip from text and one from a reference image; record exact model/runtime versions, resolution, duration, settings, hardware, cold/warm timings and peak memory.
- Inspect the resulting motion, subject consistency and fit to the brief. Generating a file successfully does not establish acceptable creative quality.
- Prove cancellation frees resources and a following request can run. Test contention with Arc and memory pressure before integrating into the normal chat workflow.
- Save prompt, references, settings, model version and seed when supported. A seed is not a guarantee of identical outputs across runtimes.
- Feed the generated clip into Stage 1; keep exact logos and typography in the editing layer.
- Validate any cloud route separately, including cost limits, job recovery and media transfer. Local generation must explicitly identify any remote text encoder or enhancement service; “local” means all inference inputs stay on the Mac.

## Integration boundary and references

The linked `SKILL.md` files are repository specifications. They are not installed Codex skills and Earendel does not yet discover or execute them. Integrating them requires tool adapters, dependency provisioning, capability routing and the acceptance checks above. Do not add video dependencies to the current release just because these documents exist.

Technical references, to recheck when implementing:

- [FFmpeg filters](https://ffmpeg.org/ffmpeg-filters.html)
- [LTX native desktop support and model requirements](https://github.com/Lightricks/LTX-Desktop)
- [Lightricks models on Hugging Face](https://huggingface.co/Lightricks)
- [Docker Model Runner execution environments and backends](https://docs.docker.com/ai/model-runner/)

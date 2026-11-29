# Earendel — Creative capabilities plan

**Specification document subordinate to [ROADMAP.md](../ROADMAP.md), the only source for priority, status and next session.** The creative sequence described here is internal to future work: it does not come before the reliability tasks and does not authorize implementation.

Date: 24 September 2026. Status: product proposal. The check made the same day is in [capability-audit.md](capability-audit.md).

This document defines the eight creative capabilities for Earendel, ordered by general usefulness and by the progression of technical dependencies. They are product outcomes, not an obligation to build every component. The examples illustrate the flows and do not limit their scope. The audit found the editing tools already installed on this Mac and found no media project in the running app. It did not turn features on, download models or replace the app. The specifications of the editing and generation skills remain repository documents: Open WebUI's `skill` table is empty.

## Goal

Let people go from a request and their own materials to a finished piece: preview, corrections, export and a project that can be reopened. The experience must stay understandable and responsive even when processing takes time.

The first useful result is a video edited from photos, text, logo and music. It does not need a generative video model. Generating new scenes is a later capability, which reuses the same project and editing system.

## Sequence of capabilities

| Priority | Capability | Example request | Result |
|---|---|---|---|
| 1 | Video editing | «Da queste foto crea un reel con testo e musica» (make a reel from these photos with text and music) | MP4 and an editable project |
| 2 | Brand kit | «Usa il logo, i colori, i font e il tono approvati» (use the approved logo, colours, fonts and tone) | Materials consistent with a reusable brand profile |
| 3 | Image preparation | «Prepara la copertina e un carosello con queste foto» (prepare the cover and a carousel with these photos) | Images exported in the chosen formats and an editable composition |
| 4 | Transcription and subtitles | «Trascrivi questo parlato e aggiungi sottotitoli correggibili» (transcribe this speech and add editable subtitles) | Transcript, timed subtitles and a subtitled video |
| 5 | Audio processing | «Abbassa la musica quando parlo e sfumala alla fine» (lower the music when I speak and fade it at the end) | Processed audio track and mix in the video |
| 6 | Content adaptation | «Da questo progetto ricava reel, storia, copertina e didascalia» (from this project make a reel, a story, a cover and a caption) | Variants linked to the same project |
| 7 | Voice-over | «Leggi questo testo con una voce italiana naturale» (read this text with a natural Italian voice) | Generated voice track ready for editing |
| 8 | Generating new scenes | «Crea la ripresa che manca partendo da questa immagine» (create the missing shot from this image) | Synthetic clip to insert in the edit |

The order concerns the delivery of complete capabilities. The initial editing already includes inserting a logo, text and music with simple adjustments. The brand kit adds reuse and versions; audio processing adds more advanced control and automation.

## Recommended first cycle

The first delivery must complete a single path: **photos + text + logo + music → preview → correction → MP4**. Build alongside this path only the foundations it needs; do not postpone the first result to build a general plug-in system.

1. **Video editing and minimal common base.** Use the materials provided, one initial vertical format, simple transitions and one job at a time. Check export, reopening and Stop first. Logo and style can be chosen in the single project.
2. **Brand kit.** Make those choices reusable: logo, palette, fonts and tone. It is the next step because it improves every new production without adding another inference model.
3. **Image preparation.** Reuse materials and kit for a cover and a carousel, completing a small consistent social package.

The result of the first cycle is a reel with a cover and a carousel, all editable and consistent with the brand. Transcription is fourth because it adds speech recognition to a base of material handling, composition and export that is already verified. It is a general capability planned by the plan, not tied to one person's request. Synthetic voice and scene generation come later, as they need additional engines and trials.

## Common foundations, before the first delivery

These are parts of the application, shared infrastructure supporting every creative capability.

- **Persistent project:** original materials, scene plan, texts, brand references, settings, revisions and results. Temporary files cannot be the only copy of a needed material.
- **Capability catalogue:** Earendel tells installed, working, missing and incompatible tools apart. It loads the instructions and schemas of the tools relevant to the request.
- **Job manager:** queue, identifier, real progress, timeout, final state and recovery after a restart. An error must leave the project and already valid results recoverable.
- **Resource management:** processing in processes separate from the interface, concurrency limits and memory and disk checks. Initially one heavy media job at a time; separating processes does not remove the competition for GPU and RAM.
- **Verifiable Stop:** stops the owned job and its child processes; a following request must be able to start without queuing behind an abandoned process.
- **Preview and revisions:** feedback that can refer to a scene, a sentence or a track, without losing content already approved.
- **Delivery check:** the file exists and opens, technical checks, visual inspection and listening where relevant. A message from Arc saying «done» is not enough.

## 1. Video editing

**Why it comes first.** It produces usable content right away from existing materials and is the base of the later capabilities.

**First version.** Importing photos and clips, ordering, scene duration, framing, zooms and pans, simple transitions, exact texts, logo and supplied music. Preview and MP4 export in the requested format; vertical is a use case, not a universal constraint.

**Tools.** On the Mac of this check: Homebrew FFmpeg 9.0.2, with `zoompan`, `overlay` and `h264_videotoolbox`, without `drawtext` or the subtitles filter; text goes through `rsvg-convert` 2.63.2. The FFmpeg in Open WebUI's container is another build and is not the product path. No generative video model is needed. Motion applied to a photo is an editing effect: it does not make the person in it walk. A single `zoompan` + `concat` graph kept only the first scene; scenes must be rendered and then joined, and a file that opens after Stop may be an interrupted export.

**Skill.** [video-editing](skills/video-editing/SKILL.md), already specified in the repository, still to be connected to Arc. Open WebUI 0.11.4 can load a skill only if it is in its store and the request carries its id.

**Done when.** From five photos, a logo, Italian text and music a 20-second sample reel is produced, with readable texts, audio listened to and no unintended cropping of the subjects. The person can change the second scene, reopen the project and export the file from the installed app. Stop and the following job must work too.

## 2. Brand kit

**Why it is fundamental.** It reduces repeated instructions and keeps each piece from starting again from different choices of logo, colours, fonts and tone.

**First version.** A profile selectable per brand or project with the original logo, allowed variants, palette, fonts, placements, tone of the texts and approved examples. A project saves the kit version it used; a kit update does not retroactively change approved exports.

**Tools.** The files in `assets/brand/final/` are the identity kit already delivered, not a profile selectable in the chat. The text renderer already present is `rsvg-convert`. No model needs training. The assets of one brand must not be mixed with those of another. In the audit the light symbol on the dark frame becomes almost invisible: the night-kit rule must be applied by the profile, not rediscovered at every export.

**Skill to write.** `brand-kit`: selects the approved materials, applies rules and records any exceptions the person asks for.

**Dependencies.** Project store; connection to the video and image renderers.

**Done when.** Two distinct pieces correctly reuse the same kit. Logos and colours stay those supplied; a missing font is reported, without silent substitution. Switching brand and reopening a project keep the right materials.

## 3. Image preparation

**Why it is needed.** It completes social work with covers, slides and carousels, using the same materials as the video.

**First version.** Resizing, controllable cropping, orientation, composition of images and text, slide numbering and applying the brand kit. PNG/JPEG export and keeping the editable composition.

**Tools.** `rsvg-convert` and FFmpeg's scaling on the Mac cover composition and sizes. Pillow is in the container and in Pyodide, not in the Mac's Python, and the code interpreter is not assigned to the models. Open WebUI's image generation (`openai`, `gemini`, `comfyui`, `automatic1111`) is off: an API request received 403 and produced no file. Those engines paint new pixels; they do not lay out a carousel. Background removal and generation remain separate extensions.

**Skill to write.** `image-preparation`: prepares the requested formats, preserves the subjects and checks readability and consistency across slides.

**Dependencies.** Material store and, when asked, the brand kit.

**Done when.** A sample cover and carousel respect the agreed sizes, order, texts and margins. No image is distorted and no text leaves its box. One slide can be changed while keeping the others.

## 4. Transcription and subtitles

**Why it is fourth.** After the image-based path is complete, it extends editing to spoken videos, interviews and voice messages; it avoids manual transcription and makes the content usable without sound.

**First version.** Extracting speech, an editable transcript, timed segments, SRT/VTT export and subtitles burned into the video when asked. Editorial corrections must update the preview without altering the original audio.

**Tools.** Open WebUI 0.11.4 already includes `faster-whisper` and, with the engine empty, would use it locally. The configured model is called `base`, the files are not in the cache, the device in the container is `cpu` and the installed answer keeps only the text, without segment times. Turning that engine on does not produce SRT. Homebrew FFmpeg lacks the `subtitles` filter; the container's has it, with DejaVu fonts only. whisper.cpp remains a candidate only if an adapter that keeps the times is not enough. The transcription trial was not run: downloading the model into the 2 GiB container was not part of the inventory.

**Skill to write.** `transcription-subtitles`: tells a faithful transcript from a rewrite, keeps the times and flags uncertain passages. Automatic speaker separation is not in the first version.

**Dependencies.** Attachment and job handling; editing for the version with burned-in subtitles.

**Done when.** On a representative Italian sample, text and times are compared with a manually corrected transcript, recording errors on names, numbers and negations. Thresholds are set before the trial. A correction must appear both in the subtitle file and in the video, with no cut text or out-of-time segments.

## 5. Audio processing

**Why it comes here.** It takes audio control beyond inserting a music track, which editing already covers.

**First version.** Trimming, volume, normalization, fades and lowering the music during speech. Noise reduction only when it improves the sample without noticeably degrading the voice; always keep the original.

**Tools.** `afade`, `loudnorm` and `sidechaincompress` are compiled both in the Mac's FFmpeg and in the container's. The fade was used on the test tone; loudnorm and ducking were not applied to a voice. These operations need no generative model; advanced restoration and voice/instrument separation must be evaluated separately.

**Skill to write.** `audio-processing`: chooses adjustments against the goal, compares before/after and checks the mix by measurement and listening.

**Dependencies.** Editing engine and track handling. Transcription times can help find speech, but are not required for every automatic ducking method.

**Done when.** The voice is understandable over the music, no distortion or unexpected break is introduced and sync is kept. Record levels and peaks against the chosen export profile; do not apply one value to every channel.

## 6. Content adaptation

**Why it follows the others.** It reuses work already approved to get more formats without rebuilding each piece.

**First version.** Variants of duration, aspect ratio, framing, titles and captions; a cover and frame selection. Each variant stays linked to the project and keeps its own revisions.

**Tools.** Video/image renderers and the chat model for text proposals. Platform specifications must be checked when the export profiles are implemented and kept up to date.

**Skill to write.** `content-adaptation`: keeps the facts, tone and message of the approved piece, adapting its presentation to the chosen format.

**Dependencies.** Editing, brand kit and image preparation; subtitles and audio when present.

**Done when.** From the same project a consistent reel, story, cover and caption are produced, each variant checked. The subjects stay visible, the text does not spill into areas reserved by the platform's interface and no variant invents new claims. Delivering the files does not include automatic publishing.

## 7. Voice-over

**Why it comes later.** It introduces a new model and an evaluation of voice quality, while the earlier capabilities can already use recorded or supplied audio.

**First version.** Synthesis of an approved text with an available voice, preview, pronunciation corrections and regeneration of the changed segments. Editing the track together with music and images.

**Tools.** macOS's `say` has `it_IT` voices, Alice among them. A direct trial wrote a non-silent WAV; the pronunciation was not listened to, so the quality criterion remains open. Open WebUI's TTS has an empty engine and the API answered 404. Cloud engines and `transformers` must not be turned on just to complete the inventory.

**Skill to write.** `voiceover`: keeps the approved text, prepares segments and pronunciations and checks the result by listening. Voice cloning is not in the first version.

**Dependencies.** Model/job handling, editing and audio processing; transcription or verified alignment when synchronized subtitles are needed.

**Done when.** A representative Italian script is read with no omissions or added words; names and numbers are checked. One sentence can be corrected without changing the rest of the script and the voice fits into the mix without unwanted cuts or overlaps.

## 8. Generating new scenes

**Why it is last.** It is useful when footage is missing, but adds compute cost and variability of results. It must use the editing and job-handling base already verified.

**First version.** Generating a short clip from text or a reference image, preview and insertion into the sequence. The initial example is a scene of about five seconds, if the chosen engine supports it; the duration is not a promise of processing time.

**Tools.** No video generator is installed. Ollama on this machine has no video model. Open WebUI's image generation is a still-image API and is off. The LTX family remains a local candidate to measure, not a dependency. A cloud service only as an explicit option. Hugging Face can supply the weights; a compatible runtime must load and run them. The choice is not inferred from the model's name or from Ollama being present.

**Skill.** [video-generation](skills/video-generation/SKILL.md), already specified in the repository, still to be integrated.

**Dependencies.** Resource and job management, editing, a store for prompts/references/settings and model management. Exact text and logos are added in the edit.

**Done when.** Trials from text and from an image produce clips examined for motion, subject consistency and adherence to the brief. Model version, hardware, cold/warm times and memory are recorded. Stop frees the job and a following request succeeds; the interface stays usable. The trial details are in the [video document](video-capabilities.md).

## Independence from Light, Medium and Heavy

Light, Medium and Heavy are selectable chat roles. The creative capabilities belong to Earendel and must be exposed through stable contracts: validated parameters, project/job identifier, state, errors and references to the files produced.

| Layer | Responsibility | Effect of changing the chat model |
|---|---|---|
| Skill | Procedure, constraints and verification criteria | Keep the content; adapt the instruction format only if needed |
| Model adapter | Translating tool calls and answers | May need changes for a new provider or format |
| Job manager | Validation, execution, resources and results | Must keep the same contracts |
| Media engines | Rendering, transcription, speech or video synthesis | Must not change just because Light, Medium or Heavy changes |

Independence does not mean automatic compatibility. Before enabling a new model, check that it picks the right tool, respects text/duration/brand, handles errors, changes a single scene and recognizes completion only from verified results. An existing project must stay reopenable after the model changes.

## Delivery order and conditions to move on

1. **Common base and editing:** complete a first useful flow with existing materials.
2. **Brand kit:** make the work consistent and reusable.
3. **Image preparation:** add covers and carousels.
4. **Transcription and subtitles:** extend the flow to speech.
5. **Audio:** improve control and quality of the mix.
6. **Adaptation:** produce variants without losing approved revisions.
7. **Voice-over:** integrate a voice engine after the quality trials.
8. **New scenes:** introduce the video generator after the resource trials.

Each delivery requires the complete path in the installed app, verified files, a reopenable project and the relevant error/cancellation checks. Performance thresholds must be agreed from representative measures before the trial, not chosen after seeing the results. This plan does not change the criteria of the stabilization and release in progress.

Capabilities 2–7 do not have a `SKILL.md` file yet: the names given are proposals. Writing a skill, installing a tool and delivering a feature in the app are three distinct states. The [audit](capability-audit.md) is the evidence of those three states on this machine.

## References

- [Audit of the capabilities already present](capability-audit.md)
- [Project roadmap](../ROADMAP.md)
- [Detailed video architecture and criteria](video-capabilities.md)
- [FFmpeg: audio and video filters](https://ffmpeg.org/ffmpeg-filters.html)
- [whisper.cpp: transcription and Apple Silicon support](https://github.com/ggml-org/whisper.cpp)
- [LTX: native support and requirements to recheck at integration](https://github.com/Lightricks/LTX-Desktop)

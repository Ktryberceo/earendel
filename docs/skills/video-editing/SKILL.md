---
name: video-editing
description: Assemble and animate supplied photos and clips into a video with exact text, logos and music. Use for reels, slideshows and edits of existing materials; synthesizing new motion inside a scene requires a separate video generator.
---

# Video editing

Status: repository workflow specification; not integrated into Earendel. The [capability audit](../../capability-audit.md) measured FFmpeg and `rsvg-convert` on this Mac and did not load this file into Open WebUI. Follow the [capability design](../../video-capabilities.md) for runtime ownership and acceptance criteria. Never present this file's presence as an enabled app capability.

## Workflow

1. Identify supplied photos/clips, logo, exact text and audio. Establish output duration, aspect ratio and intended use from the request; ask only for missing choices that materially affect the result. Use supplied or appropriately licensed music. Do not invent an available soundtrack or claim permission to publish.
2. Inspect the actual Mac tools before promising execution. On the audited Mac, Homebrew FFmpeg 9.0.2 can scale, zoom, overlay, encode H.264 and mix audio; it cannot draw text or burn subtitles. Render exact text with `rsvg-convert`, then overlay. Render scenes separately before concatenating. Report unavailable requirements; do not install a generative model for ordinary editing.
3. Create a project scene plan: source asset references, order, per-scene duration, crop/fit, pan/zoom, transitions, text timing, logo placement and audio timing/gain/fades. Store source references durably and retain originals. Use settings consistent with the user's requested format.
4. Render a preview through the available job interface. If no integrated job interface exists, distinguish an explicitly authorized development/tool execution from a feature running inside Earendel. Keep user text as data and render only to the project output directory.
5. Inspect scene and transition frames, typography, image orientation/cropping and the complete audio track. Check export metadata and video decoding. Correct defects before presenting a preview; report checks that could not be performed.
6. Apply feedback to the relevant scene plan, preserve accepted content, and export MP4 with compatible video/audio codecs plus the editable project. Verify the delivered file opens; do not equate a successful process exit with a usable video.

## Boundaries

- Photo movement here means camera-like pan/zoom or compositing. Making a depicted person walk or changing the scene's physical motion routes to the separate generation capability.
- Exact text and logos belong in overlays, not in generated pixels. Supplied captions need no transcription model; deriving captions from speech needs a separately verified transcription tool.
- Cancellation and recovery follow the job manager contract. Never report “stopped” while owned rendering processes still run, or delete source assets to recover a job.
- Completion requires an actual checked output, not only a script, command, storyboard or proposed preview.

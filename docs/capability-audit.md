# Capability audit

The [host capability catalog](../host/crates/host/src/capabilities.rs) is the source for the app's inventory. Rows can be active, off or unavailable, depending on the enabled settings, installed tools and local models. For example, dictation can be unavailable when its voice model is missing. A row establishes that prerequisites were observed. It cannot establish that a person's media project was successfully completed.

| Workflow | What the source implements | Evidence still needed for the workflow |
| --- | --- | --- |
| Editing and animating existing material | The [media reader](../host/crates/media/src/lib.rs) can extract audio, sample video frames and produce a reading for attached media. | Play the edited deliverable and inspect cuts, timing and preservation of the source. |
| Brand kit | The [host](../host/crates/host/src/media_route.rs) can extract text from supported attachments. | Apply the requested identity consistently across a set of actual deliverables. |
| Image preparation | The [native helper](../host/crates/media/swift/earendel-media.swift) uses Vision for OCR. The media reader can also pass video frames to a local vision model. | Inspect the required crop, dimensions, format and visual result. |
| Transcription and subtitles | The reader decodes audio and submits chunks for transcription. Extracted speech can enter a project or chat as text. | Compare words and timings to known speech and check the requested subtitle file or rendered video. |
| Audio processing | The job toolchain can provide ffmpeg. [Toolchain discovery](../host/crates/sandbox/src/toolchains.rs) determines availability. | Listen to the result and measure the requested mix or levels. |
| Content adaptation | Developer jobs can produce files and report their checks. | Verify the content, framing, dimensions and suitability of each requested variant. |
| Voiceover | The app has a [bundled voice path](../scripts/bundle-voice.sh) and an [engine speech module](../host/crates/engine/src/tts.rs). | Listen to the requested lines and check pronunciation, content and synchronization. |
| Generating new scenes | The repository includes [video-generation requirements](skills/video-generation/SKILL.md). | Produce and inspect the requested scenes with an identified generator. A specification alone supplies no generator. |

The [skill system](skill-system.md) records intended workflows. The [capability page](../tests/test_capabilities_page.py) and host tests cover inventory and presentation. They do not qualify a complete creative workflow or a specific machine.

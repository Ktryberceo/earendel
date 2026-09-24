# Capability audit

Date: 24 September 2026. Branch: `audit/creative-capabilities`.

This audit checks Earendel 0.1.10 and the Open WebUI already running on this Mac against the [creative capability plan](creative-capabilities.md). The plan describes results. It does not require a new component for every result.

Nothing in this pass changed the running chat, the model menu, or the installed app. No model was downloaded. No paid service was called. Open WebUI was not upgraded: `v0.11.4`, published 2026-09-21, is the newest release as of this date.

## How to read a result

| State | Meaning |
|---|---|
| Already available and proven | A real file, response, or process was checked |
| Configured during this work | Not used. No setting was turned on |
| Implemented and verified | Not used. No new runtime was added |
| Still to integrate | A usable piece exists and is not connected to Arc |
| Blocked or not verified | The check was not run, with the reason |

Intervention:

| Class | Meaning |
|---|---|
| A | Already works. Reuse it |
| B | Present, needs configuration |
| C | Needs an external engine that already exists |
| D | Needs a skill or a small adapter |
| E | Needs Earendel-specific development |
| F | Not verifiable now |

A direct command on the Mac, a call to `127.0.0.1:47322`, and a turn in the Earendel window are three different paths. They are named separately below.

## What is actually running

| Piece | Evidence |
|---|---|
| Open WebUI | Image `ghcr.io/open-webui/open-webui:v0.11.4`. `GET /api/version` on port 47322 returned `0.11.4`. Container healthy. Package version inside the image is `0.11.4`. |
| Window path | Earendel.app is open. The task module listens on `127.0.0.1:47321`. The window talks to that module. The module talks to the chat. |
| Chat service | Docker publishes `127.0.0.1:47322` to container port 8080. API checks in this audit used 47322, not the window. |
| Ollama | `0.34.3` on the Mac, outside Docker. Models: `qwen3.5:9b`, `qwen3.8:27b`, `qwen3.6:35b-coding`, `qwen3-vl:8b`, `qwen3-embedding:4b`. No video model. |
| GPU | Apple M2 Max, 38 GPU cores, Metal 4. The container's Whisper device is `cpu`. Video filters in the proof ran on the CPU. A later VideoToolbox encode of an already rendered file succeeded. |
| Memory caps | Open WebUI 497 MiB of 2 GiB during the audit. Postgres 512 MiB, Qdrant 1 GiB, SearXNG 512 MiB. |

`scripts/pin-chat-models.py` rewrites the menu when `scripts/mac-setup.sh` starts the chat. It installs `write_file`, the global filters `see_image` and `context_budget`, and this builtin set on Arc Light, Medium, and Heavy:

| Category | On the model | Also required before a turn can call it |
|---|---|---|
| `web_search` | on | Global search on, and the message feature |
| `memory` | on | Global memory on, user memory on, and the message feature |
| `files` | on | A non-link attachment, and `file_context` left off. This menu leaves `file_context` unset, so the default keeps full text and does not add the file tools |
| `time`, `user_input`, `knowledge`, `chats`, `subagents`, `image_generation`, `code_interpreter`, `notes`, `channels`, `tasks`, `automations`, `calendar`, `notifications` | off | Each has its own global switch. Several of those switches are already on and still do nothing, because the model flag is off |

`defaultFeatureIds` is `web_search`. `function_calling` is `native`. The skill table is empty. `GET /api/v1/skills/` returned `[]`. `GET /api/v1/terminals/` returned `[]`. The only custom tool is `write_file`.

Stored objects: 36 chat files, 0 folders, 0 knowledge bases, 0 notes, 0 automations, 0 skills. Among 24 chats, the saved JSON mentions `write_file` in 3 and `search_web` in 1. None mention `execute_code`, `generate_image`, `view_skill`, or a task list. Message text was not read.

The same script turns memory on in Postgres and sets each profile's upload context to full text. A checkbox in the admin screen does not survive the next setup run unless the script agrees.

Code execution is enabled globally with engine `pyodide`. The interpreter tool runs in the browser and needs the window's socket; the Jupyter URL is empty. Pillow is in the bundled Pyodide wheels. The model flag is off, so Arc is not offered `execute_code`. That path was not executed.

## Shared foundations

| Result | Candidate already here | In this version | Missing | Proof | Limit | Minimum change |
|---|---|---|---|---|---|---|
| Project that reopens with its materials | Chat files; empty folders, notes, and knowledge | Files persist in `data/open-webui`. There is no media project | A project record the chat can reopen | The proof directory `output/capability-audit/project/` was still on disk after the render and opened again with ffprobe | A chat upload is not a scene plan. This directory is not inside the window | E. One project directory and a plan file, owned by Earendel |
| Capability catalog | Model `builtinTools` plus `pin-chat-models.py` | The script is the catalog Arc actually gets | Discovery of ffmpeg, fonts, and voices | Database `meta.builtinTools` matches the script | Open WebUI will not notice a binary on the Mac | D. Ask the Mac what is installed when a media request arrives. Do not turn the unused builtin categories on |
| Job queue, progress, recovery | Open WebUI tasks and automations; Earendel `task_loop.py` | Tasks are chat checklists. Automations are scheduled prompts. The module recalls a chat turn | A media job id, real progress, and recovery | Task column unused on every chat. `automations.enable` is true and the model flag is off | A checklist does not own an encoder | E. A single media job at a time, beside the chat module |
| Stop the real work | `task_loop.py` forwards stop to the chat task | Proven for chat turns in 0.1.7, not for an encoder | Stop must own the encoder process | Direct: `ffmpeg` asked for 30 seconds, `SIGTERM` after 0.8 seconds, pid gone, no child. ffprobe still opened the file: duration 3.96 seconds | A playable file can be an abandoned encode. The window Stop was not pointed at an encoder, because there is no encoder job | E. Record the requested duration and do not call a short file finished |
| Preview and revisions | Chat files and `write_file` | `write_file` stores text, Markdown, PDF, Word, spreadsheets, CSV, HTML, code, and JSON | A scene the user can point at | Past chats contain `write_file`. No scene plan exists | The tool does not build a video | E, on the same project as the edit |
| Check the delivery | ffprobe and a frame decode, outside the app | The binaries work | The check has to run on the job output | Direct decode of the proof MP4 reported no errors | A process exit code was not treated as success | D. Run that check in the job and keep the window path separate until it is tried there |

## 1. Editing and animation of existing materials

| | |
|---|---|
| Result required | From supplied photos, text, a logo, and music: a playable MP4 and a project that can change one scene |
| Candidate | Homebrew `ffmpeg` 9.0.2 and `ffprobe` on the Mac; `rsvg-convert` 2.63.2; container `ffmpeg` 5.1.9; Open Terminal as a documented shell, not configured |
| Available here | Both FFmpeg builds run. The Mac build has `zoompan`, `overlay`, `afade`, `loudnorm`, `sidechaincompress`, `libx264`, AAC, and `h264_videotoolbox`. It has no `drawtext` and no `subtitles` filter (`ffmpeg-full` is a different formula and is not installed). `/usr/local/bin/ffmpeg` does not run on this CPU. The container build has `drawtext` and `subtitles`, and only DejaVu fonts |
| Missing | A job Arc can call. Brand fonts are not selected by a profile. The window never received the file |
| Proof | Direct Mac render, not the window and not the chat API. Text SVG rendered with Arial, overlaid on two stills with the light symbol. Each scene was rendered alone, then concatenated, then mixed with a 440 Hz tone and fades. Result: `output/capability-audit/project/reel.mp4`, 4.000 seconds, 96,479 bytes, H.264 1080×1920, AAC 48 kHz. Decode stderr empty. Frame at 0.4 s center RGB (23, 56, 73), close to the first still. Frame at 2.6 s center RGB (5, 17, 31), close to the second still. Both frames show `Città, perché.` VideoToolbox re-encoded that video to H.264. Container `drawtext` produced `output/capability-audit/frames/container-title.png` with the same Italian line |
| Limit | One filter graph that ran `zoompan` on both stills and then `concat` stayed on the first color for all 4 seconds. Splitting the scenes fixed it. On the dark still, the light symbol is nearly invisible. Stop left a playable 3.96 second file from a 30 second request. Container fonts cannot carry a brand face. Container memory is capped at 2 GiB |
| Class | D for the Mac render steps that already exist. E for the project, the job, the duration check, and the window path. Do not install Open Terminal to get a shell: it is absent, it would be another Linux container, and the Mac tools already ran |

Still to integrate. Not implemented in the app.

## 2. Brand kit

| | |
|---|---|
| Result required | Reuse a chosen logo, palette, fonts, and tone. A missing font is reported. An old export keeps the kit version it used |
| Candidate | `assets/brand/final/` (`final-1`) and `rsvg-convert`. Packaging still uses the earlier runtime icons |
| Available here | The identity files are on disk, including SVG masters and a ZIP. The plan's runtime profile does not exist |
| Missing | A selectable profile, a version pinned on a project, and a check that refuses a silent font substitute |
| Proof | The edit proof used Arial through `rsvg-convert` and `earendel-symbol-light-1024.png`. No profile was loaded. The final kit's own readme already says the night symbol belongs on a dark ground; the dark frame shows the light symbol failing that rule |
| Limit | Design files are not a kit the chat can select. `packaging/brand/` was not regenerated |
| Class | A for the delivered identity files. E for a project profile. No new logo renderer |

Still to integrate.

## 3. Image preparation

| | |
|---|---|
| Result required | Cover and carousel, chosen sizes, editable composition, no stretched subjects, text inside the frame |
| Candidate | `rsvg-convert` on the Mac; Pillow inside the Open WebUI image and inside Pyodide; image generation engines `openai`, `gemini`, `comfyui`, `automatic1111` |
| Available here | `rsvg-convert` rendered the title card. Pillow imports in the container. Pyodide's Pillow wheel is in the image. Generation and edit are off. Mac Python has no Pillow |
| Missing | A slide document and an export of several sizes. ComfyUI and AUTOMATIC1111 URLs are empty |
| Proof | API `POST /api/v1/images/generations` with prompt `a red square` returned 403. The installed handler returns that status when `image_generation.enable` is false, which it is. No image file was created and no provider key was used. The title PNG from `rsvg-convert` is 23,872 bytes and is the overlay in the reel |
| Limit | The generation engines paint new pixels. They do not lay out a carousel. Pyodide could resize in the browser only if the model flag is turned on, and `pin-chat-models.py` would turn it off again at the next setup. That flag was left off |
| Class | D for stills through `rsvg-convert` and the Mac `ffmpeg` scale. E for the carousel project. Leave image generation off |

Still to integrate.

## 4. Transcription and subtitles

| | |
|---|---|
| Result required | Editable transcript, timed segments, SRT or VTT, and burned subtitles that follow a correction |
| Candidate | `faster-whisper` already imported by Open WebUI; chat STT engines `openai`, `deepgram`, `azure`, `mistral`; Mac `ffmpeg` cannot burn subtitles; container `ffmpeg` can |
| Available here | `faster-whisper` imports. Engine `""` means the local Whisper path. Configured model name is `base`. Device `cpu`, compute `int8`, `WHISPER_MULTILINGUAL` false, language unset |
| Missing | The model files. ` /app/backend/data/cache/whisper/models` does not exist. The local handler joins segment text and returns only `{"text": ...}` |
| Proof | Import and config read inside the container. The cache directory is absent. No transcription was run |
| Limit | Not verified. Downloading `base` into a 2 GiB container, on CPU, was skipped. Even a successful local transcript would not be timed, so turning the engine on does not meet the subtitle result. The Mac build cannot burn an SRT |
| Class | F for a transcript that matches speech. D later, against `faster-whisper` or another local engine that keeps times. Not a new recognition engine until that call is measured |

Blocked: model not on disk, and the installed response drops timestamps.

## 5. Audio processing

| | |
|---|---|
| Result required | Cut, gain, normalize, fades, and music ducked under speech, with the original kept |
| Candidate | The same two FFmpeg builds. `afade`, `loudnorm`, and `sidechaincompress` are listed in both |
| Available here | Filters are compiled in |
| Missing | A mix against real speech, and a job that stores the original |
| Proof | The reel's tone uses `afade` in and out. Decoded WAV peak 2902 of 32767. `loudnorm` and `sidechaincompress` were listed, not applied to a voice |
| Limit | A fade on a sine is not a ducked mix. No listening test in the window |
| Class | D, on the same Mac job as editing. Do not add a second audio product |

Still to integrate. Ducking is not verified.

## 6. Content adaptation

| | |
|---|---|
| Result required | From one project: reel, story, cover, and caption, each checked, without new claims |
| Candidate | The edit and still tools above, plus Arc for the words. `write_file` can store a caption |
| Available here | `write_file` has been used in saved chats. No variant record exists |
| Missing | The project from capability 1 and the still export from capability 3 |
| Proof | No variant was produced. There is no project to derive one from |
| Limit | A caption file would not prove framing, safe areas, or that the facts stayed put |
| Class | E after 1 and 3. No separate publisher |

Still to integrate.

## 7. Voiceover

| | |
|---|---|
| Result required | An approved Italian script, spoken without added or missing words, with one line replaceable in the mix |
| Candidate | macOS `say` (Alice and other `it_IT` voices are installed). Open WebUI TTS engines `openai`, `elevenlabs`, `azure`, `transformers`, `mistral`. Engine is empty |
| Available here | `say` is on the Mac. The chat speech route is not configured |
| Missing | A segment file on the project, and a listening check of names and numbers |
| Proof | Direct: `say -v Alice` wrote `output/capability-audit/project/alice.wav`, PCM 22050 Hz, 2.659 seconds, peak 26658 of 32767. API `POST /api/v1/audio/speech` with input `prova` returned 404, which is the installed response for an empty engine. The window did not play the file. Pronunciation was not listened to |
| Limit | A non-silent WAV is not a passed reading. Local `transformers` TTS would download a model and was not selected |
| Class | C for `say`, D to put its WAV on the edit timeline. F for the pronunciation criterion. Leave the cloud engines off |

Still to integrate. Quality not verified.

## 8. Generation of new scenes

| | |
|---|---|
| Result required | A short clip from text or a reference image, inspected, then cut with the editor. Stop frees the machine |
| Candidate | The plan names the LTX family. Open WebUI image generation is a stills API and is off. Ollama has no video model |
| Available here | None of those runtimes are installed |
| Missing | A chosen model, a native Apple GPU runtime, and a measured job |
| Proof | `ollama` tags listed above. Image generation refused as in capability 3. No weights directory was searched beyond that, and nothing was downloaded |
| Limit | Not verified. Hugging Face or a model card would not show that this Mac can run it |
| Class | F until a specific local runtime is chosen and measured outside the chat. C only after that runtime exists. Cloud stays opt-in |

Blocked: no generator on this Mac.

## What not to build

- Do not add a second FFmpeg. Use the Mac 9.0.2 build for the job, and `rsvg-convert` for text, because that build cannot draw text itself.
- Do not move the render into the Open WebUI container to reuse its `drawtext`. The cap is 2 GiB, the fonts are DejaVu, and the GPU is the Mac's.
- Do not install Open Terminal, ComfyUI, AUTOMATIC1111, or a video model to complete the inventory.
- Do not flip the unused builtin categories on. The 0.1.8 notes already measured unused tool schemas as thousands of tokens. `pin-chat-models.py` turns those categories off on purpose.
- Do not treat `assets/brand/final/` as unfinished art. The missing piece is a profile the project stores.
- Do not treat a repository `SKILL.md` as a loaded skill. The skill table is empty, and `view_skill` is added only when a request carries skill ids.

## Next change

The first unverified product path is still one reel: photos, exact Italian text, logo, and supplied audio, through a project that reopens. The render steps are already on the Mac. The code that is still missing is a single local job that:

1. writes a scene plan next to the originals;
2. renders text with `rsvg-convert` and each scene with the Mac `ffmpeg`, then concatenates;
3. checks duration, size, decode, and a frame from each scene;
4. on Stop, kills that process and refuses a file whose duration is short of the plan.

That job stays independent of Light, Medium, and Heavy. Wiring it into the window is a later step on this branch. It was not done here, because the installed app and its data were left as they are, and an unconnected script would not be the capability.

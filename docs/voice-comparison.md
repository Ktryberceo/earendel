# Voice: dictation and voice conversation — comparison and choice

Status: **engines decided, configuration measurements pending.** whisper.cpp transcribes and
Kokoro speaks (founder decision, 2026-11-01). The measurements below only choose their
configuration (quantization, CPU/GPU/Neural Engine, voices); the coordinator schedules them.

## Decision

- **Transcription: whisper.cpp with OpenAI Whisper large-v3-turbo.**
- **Speech: Kokoro-82M v1.0 through sherpa-onnx v1.13.8**, served by `earendel-tts`.

Why:

- **Portability.** Earendel will also run on Windows. Both are C/C++ runtimes with official
  Windows builds and open weights (MIT, Apache-2.0), so the same models, settings and tests serve
  both systems. Apple's SpeechTranscriber and system voices exist only on macOS (26+ for the
  transcriber, while the app supports macOS 14), so they would be a second path to build and
  test; they stay possible extras, not the way the product speaks.
- **Quality without asking the person to do anything.** Whisper large-v3-turbo is a multilingual
  model that detects Italian or English by itself; Kokoro ships its Italian voices in the app.
  Apple's good Italian voices (Premium/Enhanced) are a manual download in System Settings that
  most people never make, and the voices installed by default on this Mac are only the compact
  ones. The transcriber needs the language chosen in advance.
- **Licenses and weight.** MIT and Apache-2.0 weights, espeak-ng GPL-3.0 (compatible with
  AGPL-3.0); about 550 MB for whisper q5_0 and 180 MB for Kokoro int8 with its runtime.
- **Verified so far** (2026-11-01, light runs): through the engine, whisper.cpp v1.9.5 q5_0 with
  a CPU decoder transcribed a known Italian sentence recorded as WebKit records it ("domani alle
  9 c'è la riunione con il fornitore."); Kokoro int8 said an Italian sentence that whisper read
  back as "Ciao sono Archie, il file è pronto!" — the name Arc needs a pronunciation fix.

## What the product needs

1. Dictation: the microphone in the chat, spoken text enters the composer, never sent by itself,
   Italian and English.
2. Voice conversation: speak, Arc answers aloud, speaking over Arc interrupts it.
3. All on this Mac, offline. The chat models (Light, Heavy) keep the GPU: speech runs on the CPU
   or the Neural Engine, loads only when used and unloads when idle.

4. Earendel will also run on Windows (founder decision, 2026-11-01): at equal or nearly equal
   quality, components that run on both systems win (whisper.cpp or Parakeet for STT, Kokoro for
   TTS). Apple-only components (SpeechTranscriber, system voices) are an extra option, never the
   only path.

## What already exists (read in code, Open WebUI 0.11.4)

- The composer's microphone (`VoiceRecording.svelte`) records, sends the audio to
  `/api/v1/audio/transcriptions` and puts the text in the input; it sends only if the person
  turned on "auto-send" (off by default).
- The voice conversation (`CallOverlay.svelte`): records with `MediaRecorder`, detects speech by
  level (any frequency bin above −55 dB) and ends the turn after **2 s of silence**; the answer is
  read sentence by sentence as it streams (`/api/v1/audio/speech` per sentence); speaking while Arc
  talks stops it only when the user setting `voiceInterruption` is on (off by default).
- Server side, the "openai" engines call `{base}/audio/transcriptions` (multipart) and
  `{base}/audio/speech` (JSON). Without ffmpeg (not bundled) Open WebUI cannot convert audio:
  with `BYPASS_PYDUB_PREPROCESSING=true` the recording goes on unchanged.
- WebKit records AAC in MP4; the call overlay names it `recording.wav`. WebKit plays WAV and AAC
  even when served as `audio/mpeg` (checked in a WKWebView, 2026-11-01), so the speech side may
  answer WAV.
- The bundled faster-whisper "base" path is broken by PyAV 19 (docs/LEARNINGS.md, 2026-10-30).

## Integration (done on `ai/voice`, independent of the engines chosen)

- `earendel-engine` serves `POST /v1/audio/transcriptions` and `POST /v1/audio/speech`
  (`host/crates/engine/src/voice.rs`). Each side is a local server started on the first request,
  stopped after `idle_seconds` without use, started again when needed. It starts only when macOS
  has its memory available now plus the 5 GB margin, decided under the facade's memory lock; it
  never unloads a chat model. Audio is decoded to 16 kHz mono with macOS's `afconvert`.
- The servers are data, not code: `Resources/voice/voice.json` names each side's program,
  arguments, readiness path and memory.
- Open WebUI points both engines at the engine's `/v1`; `voiceInterruption` is on by default.
- Windows: the engine's audio decoding uses macOS's `afconvert` (`voice::decode`); a Windows
  build needs another decoder there (not done, not verified). The rest of the path (HTTP routes,
  start/stop, memory check, Open WebUI settings) is not macOS-specific.
- The native app grants the microphone to the chat view's main frame only, has the usage string
  and the `audio-input` entitlement.

## Candidates considered, versions and licenses (checked at the official source, 2026-11-01)

| Role | Candidate | Version | License | Bundle weight | Runs on | Windows |
|---|---|---|---|---|---|---|
| STT | whisper.cpp + large-v3-turbo q5_0 | v1.9.5 (`d1be6fde`), model rev `5359861c`, sha256 `39422170…` | MIT (code and weights) | 547 MB (+1.2 GB Core ML encoder for the ANE) | CPU, Metal, or ANE encoder + CPU decoder | official Windows builds published (`whisper-bin-x64.zip`, `whisper-bin-win-cpu-arm64.zip` in the `b5454` release); not verified |
| STT | whisper.cpp + large-v3-turbo q8_0 | same, sha256 `317eb69c…` | MIT | 834 MB | as above | as above; not verified |
| STT | Apple SpeechTranscriber / DictationTranscriber | macOS 26+ (this Mac 27.0.1) | system | 0 (model is an OS asset, downloaded once from Apple: it_IT 18 s + 52 s here) | ANE/CPU, in a system process | no |
| STT | Parakeet TDT 0.6b v3 int8 (sherpa-onnx) | sherpa-onnx v1.13.8 | CC-BY-4.0 weights, Apache-2.0 runtime | 640 MB | CPU | sherpa-onnx v1.13.8 publishes Windows x64/arm64 builds; not verified |
| TTS | Apple AVSpeechSynthesizer | system | system | 0 | CPU, in process | no |
| TTS | Kokoro-82M v1.0 (sherpa-onnx, voices `if_sara`, `im_nicola`) | sherpa-onnx v1.13.8 | Apache-2.0 weights; espeak-ng GPL-3.0 (compatible with AGPL-3.0) | 384 MB fp32, 182 MB int8 (+64 MB runtime) | CPU | sherpa-onnx v1.13.8 Windows builds; not verified |
| TTS | Piper `it_IT-paola-medium` | via sherpa-onnx | dataset CC0, but fine-tuned from `lessac`, whose dataset license is not open: **reference only** | 67 MB | CPU | sherpa-onnx Windows builds; not verified |
| TTS | Piper `it_IT-riccardo-x_low` | via sherpa-onnx | M-AILABS dataset | 26 MB | CPU | sherpa-onnx Windows builds; not verified |

Excluded before measuring:

- Piper `it_IT-miro-high`, `it_IT-dii-high`: **CC-BY-NC-ND-4.0** (OpenVoiceOS model cards),
  not compatible with AGPL-3.0.
- sherpa-onnx v2.0.x for Kokoro or Piper in Italian: v2.0.0 removed espeak-ng ("Ignored since
  v2.0.0: espeak-ng is no longer used"), so Italian text is read with the English lexicon
  (one test sentence came out 1.7 s long and unintelligible). v1.13.8 is the last release that
  phonemizes Italian.
- Apple premium/enhanced Italian voices: not installed on this Mac (only `compact` Alice and the
  Eloquence voices). They are downloaded by hand in System Settings → Accessibility → Spoken
  Content; the coordinator asks Giuseppe. A product that depends on them asks every person to do
  the same.
- Apple SpeechTranscriber has no language detection: it needs the locale (Italian or English)
  before the person speaks. Whisper detects it.

## Method (to run: `docs/research/voice/run_all.sh`, about 25 minutes)

- whisper: q5_0 against q8_0; CPU only (4 and 8 threads) against Metal against the Core ML
  encoder on the Neural Engine with a CPU decoder; Italian with and without the language given.
  On 60 Italian and 30 English FLEURS test utterances (CC-BY-4.0, real read speech, one per
  sentence, 14.5 and 4.9 minutes): WER on lower-cased text without punctuation, latency per
  utterance with the model loaded, load time, peak memory (`footprint`). The Core ML encoder's
  first load compiles for about 100 s (seen 2026-11-01), later loads about 7 s.
- Kokoro (`earendel-tts`, model loaded once): int8 against fp32, CPU 4 and 8 threads against
  Core ML, voices `if_sara` and `im_nicola` (and `af_heart` in English). On 12 Italian and 6
  English sentences in Arc's register: time to the first sentence's audio (what the person waits
  before the first sound, since Open WebUI speaks sentence by sentence), real-time factor, peak
  memory, intelligibility as the WER of whisper q8_0 reading the audio back; the audio kept for
  listening.

## Results

_Pending._

## Configuration

_Pending: chosen from the results above. Until then `scripts/bundle-voice.sh` ships q5_0 on the
CPU (6 threads, no Metal) and Kokoro int8 on the CPU (4 threads)._

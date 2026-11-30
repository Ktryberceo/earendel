# Voice: dictation and voice conversation — comparison and choice

Status: **decided and configured.** whisper.cpp transcribes and Kokoro speaks (founder decision,
2026-11-01); their configuration comes from the measurements of 2026-11-01 below.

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
  Content; the coordinator asks the founder. A product that depends on them asks every person to do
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

## Results (2026-11-01, M2 Max 64 GB, macOS 27.0.1, no model engine running)

Raw rows and summaries: [docs/research/voice/results-2026-11-01/](research/voice/results-2026-11-01/).
The first run (all 60 Italian utterances) took 6 minutes for one CPU-only variant, so the other
variants ran on the first 20 Italian and 10 English utterances (`run_rest.sh`). Background load
during the runs: Spotlight indexing and Docker's VM (~50 % of one core); the other project's work stopped.

### whisper.cpp v1.9.5, large-v3-turbo

Latency is per utterance with the model loaded (Italian utterances 7.6-26.5 s long, median ~14 s).
WER counts digits against spelled numbers ("9" for "nove") as errors.

| Variant | Utterances | WER | Median latency | p90 | Real-time factor | Peak memory | Load |
|---|---|---|---|---|---|---|---|
| q5_0, CPU only, 8 threads | 60 it | 2.1 % | 6.11 s | 6.51 s | 0.43 | 841 MB | 5.8 s |
| q5_0, CPU only, 8 threads | 20 it | 1.9 % | 5.94 s | 6.13 s | 0.41 | 832 MB | 0.4 s |
| q5_0, CPU only, 4 threads | 20 it | 1.9 % | 8.63 s | 8.72 s | 0.59 | 827 MB | 0.4 s |
| q5_0, Metal (GPU) | 20 it | 1.9 % | 0.50 s | 0.55 s | 0.036 | 746 MB | 0.4 s |
| **q5_0, Core ML encoder (ANE) + CPU decoder, 8 threads** | 20 it | **1.9 %** | **0.62 s** | 0.92 s | 0.048 | 1,076 MB | 7.1 s |
| q8_0, Core ML encoder + CPU decoder | 20 it | 1.9 % | 0.66 s | 0.73 s | 0.048 | 1,352 MB | 1.0 s |
| q5_0, Core ML, no language given | 20 it | 1.9 % | 1.10 s | 1.20 s | 0.078 | 1,075 MB | 0.6 s |
| q5_0, Core ML | 10 en | 7.9 % | 0.57 s | 1.36 s | 0.061 | 1,056 MB | 0.6 s |

- q8_0 is no more accurate than q5_0 here and takes 280 MB more.
- The CPU alone is ten times slower than the Neural Engine: 6 s after each sentence is too long
  for a conversation.
- Metal is the fastest, but the GPU belongs to the chat models.
- Without the language, whisper detects it (Italian right on all 20) at +0.5 s.
- The Core ML encoder's first load on a Mac compiled for about 100 s once; later starts took 4.7-8 s.

### Kokoro-82M v1.0 (earendel-tts, sherpa-onnx v1.13.8, model loaded once)

| Variant | First sentence | Median sentence | Real-time factor | Peak memory | Read back by whisper (WER) |
|---|---|---|---|---|---|
| **fp32, CPU 4 threads, `if_sara`** | **0.90 s** | 1.01 s | **0.24** | 678 MB | **2.1 %** |
| int8, CPU 4 threads, `if_sara` | 2.29 s | 2.62 s | 0.63 | 492 MB | 2.9 % |
| int8, CPU 8 threads, `if_sara` | 2.31 s | 2.57 s | 0.62 | 508 MB | 2.9 % |
| int8, CPU 4 threads, `im_nicola` | 2.20 s | 2.80 s | 0.63 | 492 MB | 2.9 % |
| int8, Core ML | crashed: ONNX Runtime's Core ML provider refuses a dynamic shape (`TopK` output with zero elements) | | | | |
| int8, CPU 4 threads, `af_heart` (English) | 2.57 s | 2.29 s | 0.75 | 653 MB | 4.6 % |

- int8 is 2.5 times slower than fp32 on this CPU, so fp32 wins despite 180 MB more.
- 8 threads do not help.
- The read-back errors are digits for spelled numbers, dropped punctuation and Arc's name, heard
  as "Archie" in every variant. No spelling tried ("Ark", "Arch", "Arcc", "Àrc") gives "Arc": the
  final consonant gets a supporting vowel. A person still has to listen to it.
- "Ti serve altro?" looked lost in one read-back; it was there, on a line of its own (whisper writes
  one line per segment; the engine now joins them).

### Arc's name and silence (whisper, Core ML encoder, language detected)

Raw rows: [results-2026-11-01/name-and-silence/](research/voice/results-2026-11-01/name-and-silence/).
Sets: the 12 Kokoro sentences (one says "Arc"), 20 Italian and 10 English FLEURS, and 3 s of
silence, of faint noise (−55 dBFS) and of louder noise (−35 dBFS).

| Variant | Kokoro WER | "Arc" heard as | FLEURS it | FLEURS en | Silence and noise |
|---|---|---|---|---|---|
| nothing added | 2.1 % | "Archi" | 1.9 % | 7.9 % | "Thank you.", "." |
| prompt "Arc, Earendel." | 2.1 % | "Archi" | 1.9 % | 7.9 % | "Thank you.", "." |
| prompt "Ciao Arc. Arc è l'assistente di Earendel." | 2.1 % | **"Arc"** | 1.9 % | 7.9 % | "Thank you.", **"Scuola Arc."** |
| Silero VAD | 2.1 % | "Archie" | 2.2 % | 5.6 % | **empty** |
| **Silero VAD + the sentence prompt** | **1.4 %** | **"Arc"** | 2.6 % | 7.5 % | **empty** |

- whisper alone writes "Thank you." for silence. A dictation stopped without a word would put it in
  the field. With the VAD, silence and noise give no text, in 11 ms.
- A sentence with the name fixes "Arc". A bare list of names does nothing. Without the VAD the
  prompt leaks into noise ("Scuola Arc.").
- The Italian difference between VAD and VAD + prompt is two or three words out of about 450
  ("Italiano" for "L'italiano", "è" for "e"). The prompt never inserted "Arc" where it was not said.

## Configuration (in `scripts/bundle-voice.sh`, written into `Resources/voice/voice.json`)

- **Transcription:** whisper.cpp v1.9.5, built without Metal and with Core ML. Large-v3-turbo q5_0,
  its encoder on the Neural Engine, its decoder on 8 CPU threads (`-ng -t 8`). No language forced:
  whisper detects Italian or English, and Open WebUI sends the language when the person set one.
  Silero VAD v6.2.0 (`--vad`, 885 KB, MIT) and the prompt "Ciao Arc. Arc è l'assistente di
  Earendel.". The engine joins whisper's lines into one.
  `need_gb` 1.5, start timeout 300 s, which covers the first Core ML compile.
- **Speech:** Kokoro-82M v1.0 fp32 on 4 CPU threads, default voice `if_sara` (`it`; `it-m` is
  `im_nicola`, `en` is `af_heart`). `need_gb` 1.0.
- Both stop after 300 s without use. Bundle weight: **2.1 GB** (whisper 547 MB, Core ML encoder
  1.2 GB, Kokoro 326 MB, runtimes). The encoder is the price of 0.6 s instead of 6 s.
- Verified with the bundled, signed folder (`the_bundled_voice_listens_and_speaks`): whisper
  started in 8.0 s cold and 4.7 s warm, Kokoro in 1.0-1.3 s. A known Italian sentence was
  transcribed without a language given and a reply was spoken.
- Windows (not verified): no Core ML. The same q5_0 on the CPU, or a GPU backend if it does not
  compete with the chat model there; Kokoro fp32 on the CPU unchanged.

## Still to check live (in the final test)

- Dictation in the chat's composer and in Quick Entry: the text appears, nothing is sent.
- Voice conversation: Arc answers aloud and stops when the person speaks over it. Open WebUI's
  own detection is level-based with 2 s of silence; WebKit's echo cancellation must keep Arc's
  voice from interrupting itself.
- macOS asks for the microphone once (from the chat, and from Quick Entry, a non-activating panel).
- How Arc's name sounds when Kokoro says it (whisper now writes "Arc" when a person says it).
- The first dictation on a new Mac waits for the Core ML compile (about 100 s once).

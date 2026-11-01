# Voice configuration: scripts and results

whisper.cpp (transcription) and Kokoro (speech) are chosen (founder decision 2026-11-01,
[docs/voice-comparison.md](../../voice-comparison.md)); these measurements configure them.
Run from a scratch folder `S`:

1. `bash download.sh $S` (pinned files, checked against `SHA256SUMS`), and FLEURS `it_it`/`en_us`
   `test.tsv` and `audio/test.tar.gz` from `google/fleurs` into `$S/dl/fleurs`; extract the
   sherpa-onnx and Kokoro archives into `$S/x`.
2. `python3 -I subset.py $S/dl/fleurs $S/data`; copy `tts-*.jsonl` into `$S/data`.
3. `bash build_whisper_coreml.sh $S` (whisper.cpp v1.9.5 with Core ML; needs cmake), and
   `cargo build --release -p earendel-engine --bin earendel-tts`, copied to `$S/earendel-tts`.
4. Copy the scripts to `$S/meas` and run `bash run_all.sh $S` (one measurement at a time,
   about 25 minutes, CPU, GPU and ANE).

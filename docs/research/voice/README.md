# Voice comparison: scripts and results

Reproduces [docs/voice-comparison.md](../../voice-comparison.md). Run from a scratch folder `S`:

1. `bash download.sh $S` (pinned files; `SHA256SUMS` lists what was fetched on 2026-11-01), plus
   sherpa-onnx v1.13.8 (`sherpa-onnx-v1.13.8-osx-arm64-shared.tar.bz2`) and FLEURS `it_it`/`en_us`
   `test.tsv` and `audio/test.tar.gz` from `google/fleurs` into `$S/dl/fleurs`; extract the
   archives into `$S/x`.
2. `python3 -I subset.py $S/dl/fleurs $S/data` (first recording of each of the first 60/30
   sentences); copy `tts-*.jsonl` into `$S/data`.
3. `swiftc -O -parse-as-library -o $S/meas/voicebench voicebench.swift`, copy the scripts to `$S/meas`.
4. `bash run_all.sh $S` (one measurement at a time; ~30-40 minutes; uses CPU, GPU and ANE).

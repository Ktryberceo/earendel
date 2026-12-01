#!/bin/bash
# Dictation and voice conversation: the speech servers the engine starts on demand
# (host/crates/engine/src/voice.rs), every file pinned by version and SHA-256, signed with the
# app's identity (hardened runtime). The choice and its measurements: docs/voice-comparison.md.
#   bundle-voice.sh <Contents/Resources> <signing identity> <earendel-tts binary>
# Writes <Resources>/voice/ and its voice.json; licenses go to <Resources>/licenses/.
# EARENDEL_VOICE_WEIGHTS=download leaves the weights out of the app (about 2 GB: whisper's model and
# Core ML encoder, Kokoro's folder): voice.json pins each one (url, size, SHA-256) and the engine fetches
# them after the first chat (host/crates/engine/src/pieces.rs). Default (inside): the app ships them,
# pinned the same way, and the engine uses them where they are.
#   stt  whisper.cpp v1.9.5 whisper-server (MIT), built here from the tagged commit (needs cmake),
#        with OpenAI Whisper large-v3-turbo q5_0 (MIT): the encoder on the Neural Engine (Core ML),
#        the decoder on the CPU, never the GPU (measured 2026-11-01: 0.6 s for a 14 s sentence)
#   tts  earendel-tts with sherpa-onnx v1.13.8 (Apache-2.0; the last release that reads Italian
#        with espeak-ng, GPL-3.0) and Kokoro-82M v1.0 fp32 (Apache-2.0; int8 was 2.5x slower)
set -euo pipefail
resources="$1"
weights="${EARENDEL_VOICE_WEIGHTS:-inside}"
case "$weights" in inside|download) ;; *) echo "voice: EARENDEL_VOICE_WEIGHTS is inside or download, not $weights" >&2; exit 1 ;; esac
identity="$2"
tts_binary="$3"
cache="${HOME}/Library/Caches/Earendel/build/voice"
out="${resources}/voice"
licenses="${resources}/licenses"
mkdir -p "$cache" "$licenses"
rm -rf "$out"
mkdir -p "$out/bin" "$out/lib"

# name url sha256 -> $cache/name, verified
fetch() {
  local name="$1" url="$2" expected="$3" file="${cache}/$1"
  if [ ! -f "$file" ]; then
    curl -fsSL --retry 3 --connect-timeout 15 --max-time 1800 "$url" -o "${file}.partial"
    mv "${file}.partial" "$file"
  fi
  local actual
  actual="$(shasum -a 256 "$file" | awk '{print $1}')"
  if [ "$actual" != "$expected" ]; then
    echo "voice: checksum mismatch for $name ($actual)" >&2
    exit 1
  fi
}

# --- Transcription: whisper.cpp -------------------------------------------------------------
whisper_tag="v1.9.5"
whisper_commit="d1be6fde11ac6e0407606b4e42fe72d34add8037"
whisper_model="ggml-large-v3-turbo-q5_0.bin"
whisper_model_rev="5359861c739e955e79d9a303bcbc70fb988958b1"
fetch "$whisper_model" "https://huggingface.co/ggerganov/whisper.cpp/resolve/${whisper_model_rev}/${whisper_model}" \
  "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2"
# The encoder for the Neural Engine; whisper.cpp finds it beside the model by name (the q5_0 suffix
# dropped). macOS compiles it on a Mac's first load (about 100 s), later loads take seconds.
encoder="ggml-large-v3-turbo-encoder.mlmodelc"
fetch "${encoder}.zip" "https://huggingface.co/ggerganov/whisper.cpp/resolve/${whisper_model_rev}/${encoder}.zip" \
  "84bedfe895bd7b5de6e8e89a0803dfc5addf8c0c5bc4c937451716bf7cf7988a"
# Silero VAD for whisper.cpp (MIT): no speech, no text. Without it, 3 s of silence came back as
# "Thank you." (measured 2026-11-01, docs/voice-comparison.md).
vad_model="ggml-silero-v6.2.0.bin"
fetch "$vad_model" "https://huggingface.co/ggml-org/whisper-vad/resolve/9ffd54a1e1ee413ddf265af9913beaf518d1639b/${vad_model}" \
  "2aa269b785eeb53a82983a20501ddf7c1d9c48e33ab63a41391ac6c9f7fb6987"
src="${cache}/whisper.cpp-${whisper_tag}"
voice_build="${src}/build-coreml-portable-paths"
if [ ! -d "$src" ]; then
  git clone --quiet --depth 1 --branch "$whisper_tag" https://github.com/ggml-org/whisper.cpp.git "$src"
fi
if [ "$(git -C "$src" rev-parse HEAD)" != "$whisper_commit" ]; then
  echo "voice: whisper.cpp ${whisper_tag} is not ${whisper_commit}" >&2
  exit 1
fi
if [ ! -x "${voice_build}/bin/whisper-server" ]; then
  # No Metal: the GPU stays with the chat models. Core ML for the encoder; static libraries, one
  # binary to sign.
  mapped="-ffile-prefix-map=\"$src\"=/sources/whisper.cpp"
  cmake -S "$src" -B "$voice_build" -DCMAKE_C_FLAGS="$mapped" -DCMAKE_CXX_FLAGS="$mapped" \
    -DCMAKE_OBJC_FLAGS="$mapped" -DCMAKE_OBJCXX_FLAGS="$mapped" -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DGGML_METAL=OFF \
    -DWHISPER_COREML=1 -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_EXAMPLES=ON -DCMAKE_OSX_DEPLOYMENT_TARGET=14.0 >/dev/null
  cmake --build "$voice_build" -j 4 --target whisper-server >/dev/null
fi
cp "${voice_build}/bin/whisper-server" "${out}/bin/whisper-server"
cp "${cache}/${vad_model}" "${out}/${vad_model}"
if [ "$weights" = inside ]; then
  cp "${cache}/${whisper_model}" "${out}/${whisper_model}"
  unzip -q "${cache}/${encoder}.zip" -x "__MACOSX/*" -d "$out"
fi
cp "${src}/LICENSE" "${licenses}/whisper.cpp-MIT.txt"

# --- Speech: earendel-tts + sherpa-onnx + Kokoro ---------------------------------------------
sherpa_tag="v1.13.8"
sherpa_archive="sherpa-onnx-${sherpa_tag}-osx-arm64-shared.tar.bz2"
fetch "$sherpa_archive" "https://github.com/k2-fsa/sherpa-onnx/releases/download/${sherpa_tag}/${sherpa_archive}" \
  "b10e5c7e2c30ea03de9c442655d14860d9edc475c6251d58a8f5f06e913a1d56"
kokoro_archive="kokoro-multi-lang-v1_0.tar.bz2"
fetch "$kokoro_archive" "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/${kokoro_archive}" \
  "60703707bc05ccd48d60e1eb723f38b07d6e474795a0b6a588d7220400e0f7a4"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
tar -xjf "${cache}/${sherpa_archive}" -C "$work"
tar -xjf "${cache}/${kokoro_archive}" -C "$work"
sherpa="${work}/sherpa-onnx-${sherpa_tag}-osx-arm64-shared"
kokoro="${work}/kokoro-multi-lang-v1_0"
cp -L "${sherpa}/lib/libsherpa-onnx-c-api.dylib" "${sherpa}/lib/libonnxruntime.dylib" "${out}/lib/"
# The release archive carries no license texts: each at the tag the binaries come from.
fetch "sherpa-onnx-${sherpa_tag}-LICENSE" "https://raw.githubusercontent.com/k2-fsa/sherpa-onnx/${sherpa_tag}/LICENSE" \
  "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"
# ONNX Runtime's licence text is kept in the repository: its address at the tag answered 404 on
# 2026-12-01, which stopped a build from an empty cache. fetch still checks it against the pin.
[ -f "${cache}/onnxruntime-1.28.2-LICENSE" ] || cp "$(dirname "$0")/licenses/onnxruntime-1.28.2-MIT.txt" "${cache}/onnxruntime-1.28.2-LICENSE"
fetch "onnxruntime-1.28.2-LICENSE" "https://raw.githubusercontent.com/microsoft/onnxruntime/v1.28.2/LICENSE" \
  "2f07c72751aed99790b8a4869cf2311df85a860b22ded05fa22803587a48922c"
fetch "espeak-ng-1.52.0-COPYING" "https://raw.githubusercontent.com/espeak-ng/espeak-ng/1.52.0/COPYING" \
  "8ceb4b9ee5adedde47b31e975c1d90c73ad27b6b165a1dcd80c7c545eb65b903"
cp "${cache}/sherpa-onnx-${sherpa_tag}-LICENSE" "${licenses}/sherpa-onnx-Apache-2.0.txt"
cp "${cache}/onnxruntime-1.28.2-LICENSE" "${licenses}/onnxruntime-MIT.txt"
cp "${cache}/espeak-ng-1.52.0-COPYING" "${licenses}/espeak-ng-GPL-3.0.txt"
if [ "$weights" = inside ]; then
  mkdir -p "${out}/kokoro"
  cp "${kokoro}/model.onnx" "${kokoro}/voices.bin" "${kokoro}/tokens.txt" "${kokoro}/lexicon-us-en.txt" "${out}/kokoro/"
  cp -R "${kokoro}/espeak-ng-data" "${out}/kokoro/espeak-ng-data"
fi
cp "${kokoro}/LICENSE" "${licenses}/kokoro-Apache-2.0.txt"
cat > "${licenses}/voice-NOTICE.txt" <<'EOF'
Earendel's voice (dictation and voice conversation), all on this Mac:
- whisper.cpp v1.9.5 (MIT), https://github.com/ggml-org/whisper.cpp
- Silero VAD v6.2.0 for whisper.cpp (MIT), https://huggingface.co/ggml-org/whisper-vad
- OpenAI Whisper large-v3-turbo weights, ggml q5_0 and its Core ML encoder (MIT), https://huggingface.co/ggerganov/whisper.cpp
- sherpa-onnx v1.13.8 (Apache-2.0), https://github.com/k2-fsa/sherpa-onnx
- ONNX Runtime 1.28.2 (MIT), https://github.com/microsoft/onnxruntime
- Kokoro-82M v1.0 (Apache-2.0), https://huggingface.co/hexgrad/Kokoro-82M
- espeak-ng data (GPL-3.0-or-later), https://github.com/espeak-ng/espeak-ng
EOF
cp "$tts_binary" "${out}/bin/earendel-tts"

# --- What the engine starts ------------------------------------------------------------------
# Each side's weights are a piece: where they come from, pinned (the same pins fetch() checked above).
hf="https://huggingface.co/ggerganov/whisper.cpp/resolve/${whisper_model_rev}"
size() { stat -f%z "${cache}/$1"; }
stt_piece="{\"id\": \"voice-stt\", \"label\": \"Whisper large-v3-turbo\", \"bundled\": \".\",
            \"needs\": [\"${whisper_model}\", \"${encoder}\"],
            \"files\": [{\"name\": \"${whisper_model}\", \"url\": \"${hf}/${whisper_model}\", \"size\": $(size "$whisper_model"), \"sha256\": \"394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2\"},
                      {\"name\": \"${encoder}\", \"url\": \"${hf}/${encoder}.zip\", \"size\": $(size "${encoder}.zip"), \"sha256\": \"84bedfe895bd7b5de6e8e89a0803dfc5addf8c0c5bc4c937451716bf7cf7988a\", \"unpack\": \"zip\"}]}"
tts_piece="{\"id\": \"voice-tts\", \"label\": \"Kokoro-82M\", \"bundled\": \"kokoro\",
            \"needs\": [\"model.onnx\", \"voices.bin\", \"tokens.txt\", \"lexicon-us-en.txt\", \"espeak-ng-data\"],
            \"files\": [{\"name\": \"${kokoro_archive}\", \"url\": \"https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/${kokoro_archive}\", \"size\": $(size "$kokoro_archive"),
                       \"sha256\": \"60703707bc05ccd48d60e1eb723f38b07d6e474795a0b6a588d7220400e0f7a4\",
                       \"unpack\": {\"tar_bz2\": {\"root\": \"kokoro-multi-lang-v1_0\", \"take\": [\"model.onnx\", \"voices.bin\", \"tokens.txt\", \"lexicon-us-en.txt\", \"espeak-ng-data\"]}}}]}"
cat > "${out}/voice.json" <<EOF
{
  "idle_seconds": 300,
  "stt": {"name": "whisper.cpp ${whisper_tag} large-v3-turbo q5_0 (Core ML encoder, CPU decoder)", "program": "bin/whisper-server",
          "args": ["-m", "{stt}/${whisper_model}", "--host", "127.0.0.1", "--port", "{port}", "-ng", "-t", "8", "-nt",
                   "--vad", "-vm", "{dir}/${vad_model}", "--prompt", "Ciao Arc. Arc è l'assistente di Earendel."],
          "ready": "/", "need_gb": 1.5, "start_timeout_s": 300, "piece": ${stt_piece}},
  "tts": {"name": "Kokoro-82M v1.0 fp32 (sherpa-onnx ${sherpa_tag}, CPU)", "program": "bin/earendel-tts",
          "args": ["--port", "{port}", "--lib", "{dir}/lib/libsherpa-onnx-c-api.dylib", "--model", "{tts}", "--threads", "4"],
          "ready": "/", "need_gb": 1.0, "start_timeout_s": 60, "piece": ${tts_piece}}
}
EOF

for f in "${out}/lib/"*.dylib "${out}/bin/"*; do
  codesign --force --timestamp --options runtime --sign "$identity" "$f"
done
python3 -c 'import json,sys; json.load(open(sys.argv[1]))' "${out}/voice.json" || { echo "voice: voice.json is not valid JSON" >&2; exit 1; }
echo "voice: $(du -sh "$out" | awk '{print $1}') in ${out} (weights ${weights})"

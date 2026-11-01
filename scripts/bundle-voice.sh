#!/bin/bash
# Dictation and voice conversation: the speech servers the engine starts on demand
# (host/crates/engine/src/voice.rs), every file pinned by version and SHA-256, signed with the
# app's identity (hardened runtime). The choice and its measurements: docs/voice-comparison.md.
#   bundle-voice.sh <Contents/Resources> <signing identity> <earendel-tts binary>
# Writes <Resources>/voice/ and its voice.json; licenses go to <Resources>/licenses/.
#   stt  whisper.cpp v1.9.5 whisper-server (MIT), built here from the tagged commit (needs cmake),
#        with OpenAI Whisper large-v3-turbo quantized (MIT)
#   tts  earendel-tts with sherpa-onnx v1.13.8 (Apache-2.0; the last release that reads Italian
#        with espeak-ng, GPL-3.0) and Kokoro-82M v1.0 (Apache-2.0)
set -euo pipefail
resources="$1"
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
whisper_model_sha="394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2"
whisper_model_rev="5359861c739e955e79d9a303bcbc70fb988958b1"
fetch "$whisper_model" "https://huggingface.co/ggerganov/whisper.cpp/resolve/${whisper_model_rev}/${whisper_model}" "$whisper_model_sha"
src="${cache}/whisper.cpp-${whisper_tag}"
if [ ! -x "${src}/build/bin/whisper-server" ]; then
  rm -rf "$src"
  git clone --quiet --depth 1 --branch "$whisper_tag" https://github.com/ggml-org/whisper.cpp.git "$src"
  if [ "$(git -C "$src" rev-parse HEAD)" != "$whisper_commit" ]; then
    echo "voice: whisper.cpp ${whisper_tag} is not ${whisper_commit}" >&2
    exit 1
  fi
  # CPU only: the GPU stays with the chat models; static libraries, one binary to sign.
  cmake -S "$src" -B "${src}/build" -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DGGML_METAL=OFF \
    -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_EXAMPLES=ON -DCMAKE_OSX_DEPLOYMENT_TARGET=14.0 >/dev/null
  cmake --build "${src}/build" -j 4 --target whisper-server >/dev/null
fi
cp "${src}/build/bin/whisper-server" "${out}/bin/whisper-server"
cp "${cache}/${whisper_model}" "${out}/${whisper_model}"
cp "${src}/LICENSE" "${licenses}/whisper.cpp-MIT.txt"

# --- Speech: earendel-tts + sherpa-onnx + Kokoro ---------------------------------------------
sherpa_tag="v1.13.8"
sherpa_archive="sherpa-onnx-${sherpa_tag}-osx-arm64-shared.tar.bz2"
fetch "$sherpa_archive" "https://github.com/k2-fsa/sherpa-onnx/releases/download/${sherpa_tag}/${sherpa_archive}" \
  "b10e5c7e2c30ea03de9c442655d14860d9edc475c6251d58a8f5f06e913a1d56"
kokoro_archive="kokoro-int8-multi-lang-v1_0.tar.bz2"
fetch "$kokoro_archive" "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/${kokoro_archive}" \
  "72c347230107ef8a31098ec4d468a605244beef5f1ed00db97efa13518800653"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
tar -xjf "${cache}/${sherpa_archive}" -C "$work"
tar -xjf "${cache}/${kokoro_archive}" -C "$work"
sherpa="${work}/sherpa-onnx-${sherpa_tag}-osx-arm64-shared"
kokoro="${work}/kokoro-int8-multi-lang-v1_0"
cp -L "${sherpa}/lib/libsherpa-onnx-c-api.dylib" "${sherpa}/lib/libonnxruntime.dylib" "${out}/lib/"
# The release archive carries no license texts: each at the tag the binaries come from.
fetch "sherpa-onnx-${sherpa_tag}-LICENSE" "https://raw.githubusercontent.com/k2-fsa/sherpa-onnx/${sherpa_tag}/LICENSE" \
  "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"
fetch "onnxruntime-1.28.2-LICENSE" "https://raw.githubusercontent.com/microsoft/onnxruntime/v1.28.2/LICENSE" \
  "2f07c72751aed99790b8a4869cf2311df85a860b22ded05fa22803587a48922c"
fetch "espeak-ng-1.52.0-COPYING" "https://raw.githubusercontent.com/espeak-ng/espeak-ng/1.52.0/COPYING" \
  "8ceb4b9ee5adedde47b31e975c1d90c73ad27b6b165a1dcd80c7c545eb65b903"
cp "${cache}/sherpa-onnx-${sherpa_tag}-LICENSE" "${licenses}/sherpa-onnx-Apache-2.0.txt"
cp "${cache}/onnxruntime-1.28.2-LICENSE" "${licenses}/onnxruntime-MIT.txt"
cp "${cache}/espeak-ng-1.52.0-COPYING" "${licenses}/espeak-ng-GPL-3.0.txt"
mkdir -p "${out}/kokoro"
cp "${kokoro}/model.int8.onnx" "${kokoro}/voices.bin" "${kokoro}/tokens.txt" "${kokoro}/lexicon-us-en.txt" "${out}/kokoro/"
cp -R "${kokoro}/espeak-ng-data" "${out}/kokoro/espeak-ng-data"
cp "${kokoro}/LICENSE" "${licenses}/kokoro-Apache-2.0.txt"
cat > "${licenses}/voice-NOTICE.txt" <<'EOF'
Earendel's voice (dictation and voice conversation), all on this Mac:
- whisper.cpp v1.9.5 (MIT), https://github.com/ggml-org/whisper.cpp
- OpenAI Whisper large-v3-turbo weights, ggml q5_0 (MIT), https://huggingface.co/ggerganov/whisper.cpp
- sherpa-onnx v1.13.8 (Apache-2.0), https://github.com/k2-fsa/sherpa-onnx
- ONNX Runtime 1.28.2 (MIT), https://github.com/microsoft/onnxruntime
- Kokoro-82M v1.0 (Apache-2.0), https://huggingface.co/hexgrad/Kokoro-82M
- espeak-ng data (GPL-3.0-or-later), https://github.com/espeak-ng/espeak-ng
EOF
cp "$tts_binary" "${out}/bin/earendel-tts"

# --- What the engine starts ------------------------------------------------------------------
cat > "${out}/voice.json" <<EOF
{
  "idle_seconds": 300,
  "stt": {"name": "whisper.cpp ${whisper_tag} large-v3-turbo q5_0 (CPU)", "program": "bin/whisper-server",
          "args": ["-m", "{dir}/${whisper_model}", "--host", "127.0.0.1", "--port", "{port}", "-ng", "-t", "6", "-nt"],
          "ready": "/", "need_gb": 1.5, "start_timeout_s": 120},
  "tts": {"name": "Kokoro-82M v1.0 int8 (sherpa-onnx ${sherpa_tag}, CPU)", "program": "bin/earendel-tts",
          "args": ["--port", "{port}", "--lib", "{dir}/lib/libsherpa-onnx-c-api.dylib", "--model", "{dir}/kokoro", "--threads", "4"],
          "ready": "/", "need_gb": 0.8, "start_timeout_s": 60}
}
EOF

for f in "${out}/lib/"*.dylib "${out}/bin/"*; do
  codesign --force --timestamp --options runtime --sign "$identity" "$f"
done
echo "voice: $(du -sh "$out" | awk '{print $1}') in ${out}"

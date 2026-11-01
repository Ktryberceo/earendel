set -u
S=$1
cd $S/dl/whisper
for f in ggml-large-v3-turbo-q5_0.bin ggml-large-v3-turbo-q8_0.bin ggml-large-v3-turbo-encoder.mlmodelc.zip; do
  [ -s $f ] || curl -fsSL -o $f "https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/$f" || echo "FAIL $f"
done
cd $S/dl/sherpa
[ -s sherpa.tar.bz2 ] || curl -fsSL -o sherpa.tar.bz2 https://github.com/k2-fsa/sherpa-onnx/releases/download/v1.13.8/sherpa-onnx-v1.13.8-osx-arm64-shared.tar.bz2 || echo FAIL sherpa
cd $S/dl/models
for f in kokoro-multi-lang-v1_0 kokoro-int8-multi-lang-v1_0; do
  [ -s $f.tar.bz2 ] || curl -fsSL -o $f.tar.bz2 https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/$f.tar.bz2 || echo FAIL $f
done
shasum -a 256 $S/dl/whisper/* $S/dl/sherpa/* $S/dl/models/* > $S/dl/SHA256SUMS
echo DONE

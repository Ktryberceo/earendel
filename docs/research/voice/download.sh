set -u
S=$1
cd $S/dl/whisper
for f in ggml-large-v3-turbo-q5_0.bin ggml-large-v3-turbo-q8_0.bin ggml-large-v3-turbo-encoder.mlmodelc.zip; do
  [ -s $f ] || curl -fsSL -o $f "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/$f" || echo "FAIL $f"
done
cd $S/dl/sherpa
[ -s sherpa.tar.bz2 ] || curl -fsSL -o sherpa.tar.bz2 https://github.com/k2-fsa/sherpa-onnx/releases/download/v2.0.1/sherpa-onnx-v2.0.1-osx-arm64-shared.tar.bz2 || echo FAIL sherpa
cd $S/dl/models
for f in kokoro-multi-lang-v1_0 kokoro-int8-multi-lang-v1_0 vits-piper-it_IT-paola-medium vits-piper-it_IT-miro-high vits-piper-it_IT-dii-high vits-piper-it_IT-riccardo-x_low; do
  [ -s $f.tar.bz2 ] || curl -fsSL -o $f.tar.bz2 https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/$f.tar.bz2 || echo FAIL $f
done
[ -s parakeet.tar.bz2 ] || curl -fsSL -o parakeet.tar.bz2 https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8.tar.bz2 || echo FAIL parakeet
[ -s silero_vad.onnx ] || curl -fsSL -o silero_vad.onnx https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx || echo FAIL silero
shasum -a 256 $S/dl/whisper/* $S/dl/sherpa/* $S/dl/models/* > $S/dl/SHA256SUMS
echo DONE

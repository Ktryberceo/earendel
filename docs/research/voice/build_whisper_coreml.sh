set -eu
S=$1
mkdir -p $S/build && cd $S/build
[ -d whisper.cpp ] || git clone --depth 1 --branch v1.9.5 https://github.com/ggml-org/whisper.cpp.git
cd whisper.cpp && git rev-parse HEAD
cmake -B build-coreml -DWHISPER_COREML=1 -DGGML_METAL=ON -DCMAKE_BUILD_TYPE=Release -DWHISPER_BUILD_TESTS=OFF > /dev/null
cmake --build build-coreml -j 4 --target whisper-server > /dev/null
ls -la build-coreml/bin/whisper-server
cd $S/dl/whisper && [ -d ggml-large-v3-turbo-encoder.mlmodelc ] || unzip -q ggml-large-v3-turbo-encoder.mlmodelc.zip

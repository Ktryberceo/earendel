# Voice comparison: every measurement, one after the other (never two at once).
#   bash run_all.sh <scratchpad>
set -u
S=$1
M=$S/meas; R=$S/results; mkdir -p $R
PY="python3 -I"
WS=/opt/homebrew/bin/whisper-server          # whisper.cpp 1.9.5 (Homebrew build, Metal)
W=$S/dl/whisper
SH=$S/x/sherpa-onnx-v1.13.8-osx-arm64-shared/bin
K=$S/x/kokoro-multi-lang-v1_0; K8=$S/x/kokoro-int8-multi-lang-v1_0
log() { echo "[$(date +%H:%M:%S)] $*"; }

log "build whisper.cpp v1.9.5 with Core ML"
bash $M/build_whisper_coreml.sh $S > $R/build-coreml.log 2>&1 || log "coreml build FAILED (see build-coreml.log)"
WSC=$S/build/whisper.cpp/build-coreml/bin/whisper-server

log "STT it: whisper turbo q5_0 Metal"
$PY $M/stt_whisper.py $WS $W/ggml-large-v3-turbo-q5_0.bin $S/data/it_it.jsonl it $R/stt-it-whisper-q5-metal.jsonl -t 4
log "STT it: whisper turbo q5_0 CPU only"
$PY $M/stt_whisper.py $WS $W/ggml-large-v3-turbo-q5_0.bin $S/data/it_it.jsonl it $R/stt-it-whisper-q5-cpu.jsonl -ng -t 8
log "STT it: whisper turbo q8_0 Metal"
$PY $M/stt_whisper.py $WS $W/ggml-large-v3-turbo-q8_0.bin $S/data/it_it.jsonl it $R/stt-it-whisper-q8-metal.jsonl -t 4
if [ -x "$WSC" ]; then
  log "STT it: whisper turbo q5_0 Core ML encoder (ANE), first run compiles"
  $PY $M/stt_whisper.py $WSC $W/ggml-large-v3-turbo-q5_0.bin $S/data/it_it.jsonl it $R/stt-it-whisper-q5-coreml-warmup.jsonl -t 4
  $PY $M/stt_whisper.py $WSC $W/ggml-large-v3-turbo-q5_0.bin $S/data/it_it.jsonl it $R/stt-it-whisper-q5-coreml.jsonl -t 4
  log "STT it: whisper turbo q5_0 Core ML encoder, decoder on CPU"
  $PY $M/stt_whisper.py $WSC $W/ggml-large-v3-turbo-q5_0.bin $S/data/it_it.jsonl it $R/stt-it-whisper-q5-coreml-cpu.jsonl -ng -t 8
fi
log "STT it: Apple SpeechTranscriber"
$PY $M/stt_apple.py $M/voicebench $S/data/it_it.jsonl it_IT speech $R/stt-it-apple-speech.jsonl
log "STT it: Apple DictationTranscriber"
$PY $M/stt_apple.py $M/voicebench $S/data/it_it.jsonl it_IT dictation $R/stt-it-apple-dictation.jsonl
log "STT it: Parakeet TDT 0.6b v3 int8 (sherpa-onnx, CPU)"
$PY $M/stt_parakeet.py $SH $S/x/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8 $S/data/it_it.jsonl $R/stt-it-parakeet.jsonl 4

log "STT en: whisper q5_0 Metal, Apple speech, Parakeet"
$PY $M/stt_whisper.py $WS $W/ggml-large-v3-turbo-q5_0.bin $S/data/en_us.jsonl en $R/stt-en-whisper-q5-metal.jsonl -t 4
$PY $M/stt_apple.py $M/voicebench $S/data/en_us.jsonl en_US speech $R/stt-en-apple-speech.jsonl
$PY $M/stt_parakeet.py $SH $S/x/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8 $S/data/en_us.jsonl $R/stt-en-parakeet.jsonl 4

log "TTS it"
T=$R/tts; mkdir -p $T
KARGS="--kokoro-voices=$K/voices.bin --kokoro-tokens=$K/tokens.txt --kokoro-data-dir=$K/espeak-ng-data --kokoro-dict-dir=$K/dict --kokoro-lexicon=$K/lexicon-us-en.txt --num-threads=4"
$PY $M/tts.py kokoro-sara-fp32 $S/data/tts-it.jsonl $T/it-kokoro-sara sherpa $SH/sherpa-onnx-offline-tts --kokoro-model=$K/model.onnx $KARGS --kokoro-lang=it --sid=35
$PY $M/tts.py kokoro-nicola-fp32 $S/data/tts-it.jsonl $T/it-kokoro-nicola sherpa $SH/sherpa-onnx-offline-tts --kokoro-model=$K/model.onnx $KARGS --kokoro-lang=it --sid=36
$PY $M/tts.py kokoro-sara-int8 $S/data/tts-it.jsonl $T/it-kokoro-sara-int8 sherpa $SH/sherpa-onnx-offline-tts --kokoro-model=$K8/model.int8.onnx $KARGS --kokoro-lang=it --sid=35
for v in paola-medium riccardo-x_low; do
  P=$S/x/vits-piper-it_IT-$v
  $PY $M/tts.py piper-$v $S/data/tts-it.jsonl $T/it-piper-$v sherpa $SH/sherpa-onnx-offline-tts --vits-model=$P/it_IT-$v.onnx --vits-tokens=$P/tokens.txt --vits-data-dir=$P/espeak-ng-data --num-threads=4
done
$PY $M/tts.py apple-alice-compact $S/data/tts-it.jsonl $T/it-apple-alice apple $M/voicebench com.apple.voice.compact.it-IT.Alice
# Enhanced and premium Italian voices, when the person has downloaded them in System Settings.
for id in $($M/voicebench voices it); do
  $PY $M/tts.py apple-$id $S/data/tts-it.jsonl $T/it-apple-$id apple $M/voicebench $id
done

log "TTS it: earendel-tts (the app's server), model loaded once"
TTSB=$S/earendel-tts   # cargo build --release -p earendel-engine --bin earendel-tts, copied here
LIB=$S/x/sherpa-onnx-v1.13.8-osx-arm64-shared/lib/libsherpa-onnx-c-api.dylib
for variant in "int8 $K8 cpu 4" "int8 $K8 cpu 8" "fp32 $K cpu 4" "int8 $K8 coreml 4"; do
  set -- $variant
  $PY $M/tts_server.py server-$1-$3-$4 $TTSB $LIB $2 $3 $4 $S/data/tts-it.jsonl it $T/it-server-$1-$3-$4
done

log "TTS en"
$PY $M/tts.py kokoro-heart-fp32 $S/data/tts-en.jsonl $T/en-kokoro-heart sherpa $SH/sherpa-onnx-offline-tts --kokoro-model=$K/model.onnx $KARGS --kokoro-lang=en-us --sid=3
$PY $M/tts.py apple-samantha-compact $S/data/tts-en.jsonl $T/en-apple-samantha apple $M/voicebench com.apple.voice.compact.en-US.Samantha

log "Intelligibility: whisper q8_0 Metal reads every TTS output back"
$PY $M/intelligibility.py $WS $W/ggml-large-v3-turbo-q8_0.bin $S/data/tts-it.jsonl it $T/it-* > $R/readback-it.jsonl
$PY $M/intelligibility.py $WS $W/ggml-large-v3-turbo-q8_0.bin $S/data/tts-en.jsonl en $T/en-* > $R/readback-en.jsonl
log "DONE"

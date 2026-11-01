# Continuation after the first run (q5_0 CPU 8 threads on all 60 Italian utterances):
# the other whisper variants on the first 20 Italian / 10 English utterances, then Kokoro.
set -u
S=$1
M=$S/meas; R=$S/results; PY="python3 -I"
WS=/opt/homebrew/bin/whisper-server
WSC=$S/build/whisper.cpp/build-coreml/bin/whisper-server
W=$S/dl/whisper
K=$S/x/kokoro-multi-lang-v1_0; K8=$S/x/kokoro-int8-multi-lang-v1_0
TTSB=$S/earendel-tts
LIB=$S/x/sherpa-onnx-v1.13.8-osx-arm64-shared/lib/libsherpa-onnx-c-api.dylib
T=$R/tts; mkdir -p $T
log() { echo "[$(date +%H:%M:%S)] $*"; }
I=$S/data/it_it20.jsonl; E=$S/data/en_us10.jsonl
log "STT it20: q5_0 CPU 8";   $PY $M/stt_whisper.py $WS $W/ggml-large-v3-turbo-q5_0.bin $I it $R/stt-it20-q5-cpu8.jsonl -ng -t 8
log "STT it20: q5_0 Metal";   $PY $M/stt_whisper.py $WS $W/ggml-large-v3-turbo-q5_0.bin $I it $R/stt-it20-q5-metal.jsonl -t 4
log "STT it20: q5_0 Core ML encoder + CPU decoder"; $PY $M/stt_whisper.py $WSC $W/ggml-large-v3-turbo-q5_0.bin $I it $R/stt-it20-q5-coreml.jsonl -ng -t 8
log "STT it20: q8_0 Core ML encoder + CPU decoder"; $PY $M/stt_whisper.py $WSC $W/ggml-large-v3-turbo-q8_0.bin $I it $R/stt-it20-q8-coreml.jsonl -ng -t 8
log "STT it20: q5_0 CPU 4";   $PY $M/stt_whisper.py $WS $W/ggml-large-v3-turbo-q5_0.bin $I it $R/stt-it20-q5-cpu4.jsonl -ng -t 4
log "STT it20: q5_0 Core ML, no language"; $PY $M/stt_whisper.py $WSC $W/ggml-large-v3-turbo-q5_0.bin $I auto $R/stt-it20-q5-coreml-auto.jsonl -ng -t 8
log "STT en10: q5_0 Core ML"; $PY $M/stt_whisper.py $WSC $W/ggml-large-v3-turbo-q5_0.bin $E en $R/stt-en10-q5-coreml.jsonl -ng -t 8
for variant in "int8 $K8 cpu 4 it" "int8 $K8 cpu 8 it" "fp32 $K cpu 4 it" "int8 $K8 coreml 4 it" "int8 $K8 cpu 4 it-m"; do
  set -- $variant
  log "TTS it: earendel-tts $1 $3 $4 threads, voice $5"
  $PY $M/tts_server.py server-$1-$3-$4-$5 $TTSB $LIB $2 $3 $4 $S/data/tts-it.jsonl $5 $T/it-server-$1-$3-$4-$5
done
log "TTS en"; $PY $M/tts_server.py server-int8-cpu-4-en $TTSB $LIB $K8 cpu 4 $S/data/tts-en.jsonl en $T/en-server-int8-cpu-4-en
log "Intelligibility (whisper q5_0 Metal reads Kokoro back)"
$PY $M/intelligibility.py $WS $W/ggml-large-v3-turbo-q5_0.bin $S/data/tts-it.jsonl it $T/it-* > $R/readback-it.jsonl
$PY $M/intelligibility.py $WS $W/ggml-large-v3-turbo-q5_0.bin $S/data/tts-en.jsonl en $T/en-* > $R/readback-en.jsonl
log "DONE"

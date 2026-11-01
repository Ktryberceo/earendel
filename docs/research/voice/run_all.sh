# Voice configuration: whisper.cpp and Kokoro (founder decision 2026-11-01), every measurement
# one after the other (never two at once).
#   bash run_all.sh <scratchpad>
set -u
S=$1
M=$S/meas; R=$S/results; mkdir -p $R
PY="python3 -I"
WS=/opt/homebrew/bin/whisper-server          # whisper.cpp 1.9.5 (Homebrew build, Metal)
WSC=$S/build/whisper.cpp/build-coreml/bin/whisper-server   # same tag, built with Core ML (build_whisper_coreml.sh)
W=$S/dl/whisper
K=$S/x/kokoro-multi-lang-v1_0; K8=$S/x/kokoro-int8-multi-lang-v1_0
TTSB=$S/earendel-tts   # cargo build --release -p earendel-engine --bin earendel-tts, copied here
LIB=$S/x/sherpa-onnx-v1.13.8-osx-arm64-shared/lib/libsherpa-onnx-c-api.dylib
T=$R/tts; mkdir -p $T
log() { echo "[$(date +%H:%M:%S)] $*"; }

# --- whisper: q5_0 vs q8_0, Metal vs CPU only, Core ML encoder (ANE) -------------------------
for lang in it en; do
  data=$S/data/${lang}_$([ $lang = it ] && echo it || echo us).jsonl
  log "STT $lang: q5_0 CPU only (8 threads)";  $PY $M/stt_whisper.py $WS $W/ggml-large-v3-turbo-q5_0.bin $data $lang $R/stt-$lang-q5-cpu8.jsonl -ng -t 8
  log "STT $lang: q5_0 CPU only (4 threads)";  $PY $M/stt_whisper.py $WS $W/ggml-large-v3-turbo-q5_0.bin $data $lang $R/stt-$lang-q5-cpu4.jsonl -ng -t 4
  log "STT $lang: q8_0 CPU only (8 threads)";  $PY $M/stt_whisper.py $WS $W/ggml-large-v3-turbo-q8_0.bin $data $lang $R/stt-$lang-q8-cpu8.jsonl -ng -t 8
  log "STT $lang: q5_0 Metal";                 $PY $M/stt_whisper.py $WS $W/ggml-large-v3-turbo-q5_0.bin $data $lang $R/stt-$lang-q5-metal.jsonl -t 4
  log "STT $lang: q5_0 Core ML encoder + CPU decoder"; $PY $M/stt_whisper.py $WSC $W/ggml-large-v3-turbo-q5_0.bin $data $lang $R/stt-$lang-q5-coreml-cpu.jsonl -ng -t 8
done
log "STT it: q5_0 CPU, no language given (auto-detect, as dictation sends it)"
$PY $M/stt_whisper.py $WS $W/ggml-large-v3-turbo-q5_0.bin $S/data/it_it.jsonl auto $R/stt-it-q5-cpu8-auto.jsonl -ng -t 8

# --- Kokoro: fp32 vs int8, threads, Core ML, Italian voices ---------------------------------
for variant in "int8 $K8 cpu 4 it" "int8 $K8 cpu 8 it" "fp32 $K cpu 4 it" "int8 $K8 coreml 4 it" "int8 $K8 cpu 4 it-m"; do
  set -- $variant
  log "TTS it: earendel-tts $1 $3 $4 threads, voice $5"
  $PY $M/tts_server.py server-$1-$3-$4-$5 $TTSB $LIB $2 $3 $4 $S/data/tts-it.jsonl $5 $T/it-server-$1-$3-$4-$5
done
log "TTS en: earendel-tts int8 cpu 4, af_heart"
$PY $M/tts_server.py server-int8-cpu-4-en $TTSB $LIB $K8 cpu 4 $S/data/tts-en.jsonl en $T/en-server-int8-cpu-4-en

log "Intelligibility: whisper q8_0 Metal reads every Kokoro output back"
$PY $M/intelligibility.py $WS $W/ggml-large-v3-turbo-q8_0.bin $S/data/tts-it.jsonl it $T/it-* > $R/readback-it.jsonl
$PY $M/intelligibility.py $WS $W/ggml-large-v3-turbo-q8_0.bin $S/data/tts-en.jsonl en $T/en-* > $R/readback-en.jsonl
log "DONE"

# intelligibility.py <whisper-server> <model> <sentences.jsonl> <lang> <outdir>...  -> WER of each engine's audio read back by whisper
import glob, json, os, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
server, model, sentences, lang, dirs = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:]
texts = [json.loads(l)["text"] for l in open(sentences)]
for d in dirs:
    files = sorted(glob.glob(f"{d}/*.wav") + glob.glob(f"{d}/*.caf"), key=lambda p: int(os.path.basename(p).split(".")[0]))
    man = f"{d}/readback.manifest.jsonl"
    with open(man, "w") as f:
        for i, src in enumerate(files):
            wav = f"{d}/{i}.16k.wav"
            subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", src, wav], check=True)
            f.write(json.dumps({"id": str(i), "wav": wav, "ref": texts[i], "norm": texts[i], "seconds": 1}) + "\n")
    out = subprocess.run([sys.executable, "-I", os.path.dirname(os.path.abspath(__file__)) + "/stt_whisper.py", server, model, man, lang, f"{d}/readback.jsonl"], capture_output=True, text=True).stdout
    s = json.loads(out.strip().splitlines()[-1])
    print(json.dumps({"dir": os.path.basename(d), "readback_wer": s["wer"]}))
    for p in glob.glob(f"{d}/*.16k.wav"): os.remove(p)

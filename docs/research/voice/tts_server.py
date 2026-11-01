# tts_server.py <name> <earendel-tts> <sherpa lib> <kokoro dir> <provider> <threads> <sentences.jsonl> <voice> <outdir>
# Arc's real speech server: load time once, then each sentence timed with the model loaded (what
# the person waits before each sentence is heard), peak memory.
import json, os, subprocess, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mem import Peak
name, binary, lib, model, provider, threads, sentences, voice, outdir = sys.argv[1:10]
os.makedirs(outdir, exist_ok=True)
port = 18991
t0 = time.time()
p = subprocess.Popen([binary, "--port", str(port), "--lib", lib, "--model", model, "--provider", provider, "--threads", threads], stderr=open(f"{outdir}/server.log", "w"))
while True:
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1); break
    except Exception:
        if p.poll() is not None: sys.exit("server died")
        time.sleep(0.1)
load_s = time.time() - t0
rows = []
try:
    with Peak(p.pid) as peak:
        for i, line in enumerate(open(sentences)):
            text = json.loads(line)["text"]
            s = time.time()
            req = urllib.request.Request(f"http://127.0.0.1:{port}/speech", data=json.dumps({"text": text, "voice": voice}).encode())
            audio = urllib.request.urlopen(req, timeout=300).read()
            ms = (time.time() - s) * 1000
            open(f"{outdir}/{i}.wav", "wb").write(audio)
            rate = int.from_bytes(audio[24:28], "little")
            rows.append({"i": i, "gen_ms": round(ms), "audio_s": round((len(audio) - 44) / 2 / rate, 2)})
    gens = sorted(r["gen_ms"] for r in rows)
    summary = {"engine": name, "provider": provider, "threads": threads, "load_s": round(load_s, 2), "first_sentence_gen_ms": rows[0]["gen_ms"],
               "median_gen_ms": gens[len(gens)//2], "max_gen_ms": gens[-1], "rtf": round(sum(gens) / 1000 / sum(r["audio_s"] for r in rows), 4),
               "peak_footprint_mb": round(peak.peak)}
    json.dump({"summary": summary, "rows": rows}, open(f"{outdir}/result.json", "w"), indent=1)
    print(json.dumps(summary))
finally:
    p.terminate(); p.wait(10)

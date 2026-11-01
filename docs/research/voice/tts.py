# tts.py <engine-name> <sentences.jsonl> <outdir> <kind> <args...>
#   kind sherpa: args = sherpa-offline-tts binary + model flags; kind apple: args = voicebench voice-identifier
import json, os, re, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mem import Peak
name, sentences, outdir, kind, args = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:]
os.makedirs(outdir, exist_ok=True)
texts = [json.loads(l)["text"] for l in open(sentences)]
rows = []
if kind == "sherpa":
    for i, text in enumerate(texts):
        wav = f"{outdir}/{i}.wav"
        t = time.time()
        p = subprocess.Popen(args + [f"--output-filename={wav}", text], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        with Peak(p.pid, every=0.2) as peak:
            log = p.stdout.read(); p.wait()
        wall = time.time() - t
        gen = float(re.search(r"Elapsed seconds: ([\d.]+)", log).group(1)); audio = float(re.search(r"Audio duration: ([\d.]+)", log).group(1))
        rows.append({"i": i, "gen_ms": round(gen * 1000), "load_ms": round((wall - gen) * 1000), "audio_s": audio, "peak_mb": round(peak.peak)})
else:
    vb, voice = args
    t = time.time()
    p = subprocess.Popen([vb, "tts", sentences, voice, outdir], stdout=subprocess.PIPE, text=True)
    with Peak(p.pid, every=0.2) as peak:
        for line in p.stdout:
            r = json.loads(line); rows.append({"i": r["i"], "gen_ms": round(r["total_ms"]), "first_buffer_ms": round(r["first_ms"]), "audio_s": round(r["audio_s"], 2)})
    p.wait()
    for r in rows: r["peak_mb"] = round(peak.peak)
gens = sorted(r["gen_ms"] for r in rows)
summary = {"engine": name, "n": len(rows), "first_sentence_gen_ms": rows[0]["gen_ms"], "median_gen_ms": gens[len(gens)//2],
           "rtf": round(sum(r["gen_ms"] for r in rows) / 1000 / sum(r["audio_s"] for r in rows), 4),
           "median_load_ms": sorted(r.get("load_ms", 0) for r in rows)[len(rows)//2], "peak_footprint_mb": max(r["peak_mb"] for r in rows)}
if "first_buffer_ms" in rows[0]: summary["first_buffer_ms_median"] = sorted(r["first_buffer_ms"] for r in rows)[len(rows)//2]
json.dump({"summary": summary, "rows": rows}, open(f"{outdir}/result.json", "w"), indent=1)
print(json.dumps(summary))

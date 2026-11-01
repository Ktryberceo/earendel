# stt_apple.py <voicebench> <manifest> <locale> speech|dictation <out.jsonl>
import json, os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mem import Peak, footprint_mb
from wer import wer
vb, manifest, locale, kind, out = sys.argv[1:6]
def daemons():
    ps = subprocess.run(["ps", "-axo", "pid=,comm="], capture_output=True, text=True).stdout
    return {int(l.split()[0]): l.split(None, 1)[1].strip() for l in ps.splitlines() if any(k in l.lower() for k in ("speech", "asr", "dictation", "siri"))}
before = {pid: (name, footprint_mb(pid)) for pid, name in daemons().items()}
refs = {json.loads(l)["id"]: json.loads(l) for l in open(manifest)}
t0 = time.time()
p = subprocess.Popen([vb, "stt", manifest, locale, kind], stdout=subprocess.PIPE, text=True)
rows, pairs, dpeak = [], [], {}
with Peak(p.pid) as peak, open(out, "w") as f:
    for line in p.stdout:
        r = json.loads(line); ref = refs[r["id"]]
        row = {"id": r["id"], "ms": round(r["ms"]), "seconds": r["seconds"], "text": r["text"].strip(), "ref": ref["norm"]}
        f.write(json.dumps(row, ensure_ascii=False) + "\n"); f.flush(); rows.append(row); pairs.append((ref["norm"], row["text"]))
        for pid, name in daemons().items():
            v = footprint_mb(pid)
            if v: dpeak[f"{name}[{pid}]"] = max(dpeak.get(f"{name}[{pid}]", 0), v)
p.wait()
lat = sorted(x["ms"] for x in rows)
summary = {"engine": f"apple-{kind}", "lang": locale, "n": len(rows), "wer": round(wer(pairs), 4), "first_ms": rows[0]["ms"],
           "median_ms": lat[len(lat)//2], "p90_ms": lat[int(len(lat)*0.9)], "rtf": round(sum(x["ms"] for x in rows) / 1000 / sum(x["seconds"] for x in rows), 4),
           "peak_footprint_mb": round(peak.peak), "daemons_peak_mb": {k: round(v) for k, v in dpeak.items()},
           "daemons_before_mb": {f"{n}[{pid}]": round(v or 0) for pid, (n, v) in before.items()}}
print(json.dumps(summary)); open(out + ".summary.json", "w").write(json.dumps(summary, indent=1))

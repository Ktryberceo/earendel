# stt_whisper.py <server-binary> <model> <manifest> <lang> <out.jsonl> [extra server args...]
import json, os, subprocess, sys, time, urllib.request, uuid
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mem import Peak
from wer import wer
server, model, manifest, lang, out, extra = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6:]
port = 18977
t0 = time.time()
p = subprocess.Popen([server, "-m", model, "--port", str(port), "-l", lang, *extra], stdout=subprocess.DEVNULL, stderr=open(out + ".server.log", "w"))
def post(path, wav):
    b = uuid.uuid4().hex
    body = b""
    for k, v in (("language", lang), ("response_format", "json"), ("temperature", "0.0")):
        body += f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
    body += f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.wav\"\r\nContent-Type: audio/wav\r\n\r\n".encode() + open(wav, "rb").read() + f"\r\n--{b}--\r\n".encode()
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body, headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    return json.load(urllib.request.urlopen(r, timeout=600))
while True:
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1); break
    except Exception:
        if p.poll() is not None: sys.exit("server died")
        time.sleep(0.2)
load_s = time.time() - t0
rows, pairs = [], []
try:
    with Peak(p.pid) as peak, open(out, "w") as f:
        for line in open(manifest):
            r = json.loads(line)
            s = time.time(); res = post("/inference", r["wav"]); ms = (time.time() - s) * 1000
            row = {"id": r["id"], "ms": round(ms), "seconds": r["seconds"], "text": res.get("text", "").strip(), "ref": r["norm"]}
            f.write(json.dumps(row, ensure_ascii=False) + "\n"); f.flush(); rows.append(row); pairs.append((r["norm"], row["text"]))
    lat = sorted(x["ms"] for x in rows)
    summary = {"engine": "whisper.cpp", "model": os.path.basename(model), "args": extra, "lang": lang, "n": len(rows), "wer": round(wer(pairs), 4),
               "load_s": round(load_s, 2), "median_ms": lat[len(lat)//2], "p90_ms": lat[int(len(lat)*0.9)], "rtf": round(sum(x["ms"] for x in rows) / 1000 / sum(x["seconds"] for x in rows), 4),
               "peak_footprint_mb": round(peak.peak), "idle_footprint_mb": round(peak.last)}
    print(json.dumps(summary)); open(out + ".summary.json", "w").write(json.dumps(summary, indent=1))
finally:
    p.terminate(); p.wait(10)

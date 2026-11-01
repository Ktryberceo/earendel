# stt_parakeet.py <sherpa bin dir> <model dir> <manifest> <out.jsonl> <threads>
# One process per utterance would time the load each time: one process for all files, timed per file from its own log.
import json, os, re, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mem import Peak
from wer import wer
b, m, manifest, out, threads = sys.argv[1:6]
rows_in = [json.loads(l) for l in open(manifest)]
args = [f"{b}/sherpa-onnx-offline", f"--encoder={m}/encoder.int8.onnx", f"--decoder={m}/decoder.int8.onnx", f"--joiner={m}/joiner.int8.onnx",
        f"--tokens={m}/tokens.txt", f"--num-threads={threads}"]
# load time alone: one short file
t = time.time(); subprocess.run(args + [rows_in[0]["wav"]], capture_output=True); one = time.time() - t
pairs, rows = [], []
t0 = time.time()
p = subprocess.Popen(args + [r["wav"] for r in rows_in], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
with Peak(p.pid) as peak:
    log = p.stdout.read(); p.wait()
total = time.time() - t0
texts = {}
for mm in re.finditer(r'(/\S+\.wav)\n\{.*?"text":\s*"(.*?)"', log, re.S):
    texts[mm.group(1)] = mm.group(2)
with open(out, "w") as f:
    for r in rows_in:
        row = {"id": r["id"], "seconds": r["seconds"], "text": texts.get(r["wav"], ""), "ref": r["norm"]}
        f.write(json.dumps(row, ensure_ascii=False) + "\n"); rows.append(row); pairs.append((r["norm"], row["text"]))
open(out + ".log", "w").write(log)
audio = sum(r["seconds"] for r in rows_in)
summary = {"engine": "parakeet-tdt-0.6b-v3-int8 (sherpa-onnx cpu)", "threads": threads, "n": len(rows), "missing": sum(1 for r in rows if not r["text"]),
           "wer": round(wer(pairs), 4), "single_file_with_load_s": round(one, 2), "batch_total_s": round(total, 2), "rtf_incl_one_load": round(total / audio, 4),
           "peak_footprint_mb": round(peak.peak)}
print(json.dumps(summary)); open(out + ".summary.json", "w").write(json.dumps(summary, indent=1))

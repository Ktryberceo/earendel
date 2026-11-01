import csv, json, sys, tarfile, os, wave
src, out = sys.argv[1], sys.argv[2]
for lang, n in (("it_it", 60), ("en_us", 30)):
    rows, seen = [], set()
    with open(f"{src}/{lang}-test.tsv", newline="") as f:
        for r in csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            if r[0] in seen: continue
            seen.add(r[0]); rows.append(r)
            if len(rows) == n: break
    want = {f"test/{r[1]}": r for r in rows}
    d = f"{out}/{lang}"; os.makedirs(d, exist_ok=True)
    with tarfile.open(f"{src}/{lang}-test.tar.gz") as t:
        for m in t:
            if m.name in want:
                with open(f"{d}/{os.path.basename(m.name)}", "wb") as w: w.write(t.extractfile(m).read())
    with open(f"{out}/{lang}.jsonl", "w") as man:
        for r in rows:
            p = f"{d}/{r[1]}"
            with wave.open(p) as w: dur = w.getnframes() / w.getframerate()
            man.write(json.dumps({"id": r[0], "wav": p, "ref": r[2], "norm": r[3], "seconds": round(dur, 2)}, ensure_ascii=False) + "\n")
    print(lang, len(rows))

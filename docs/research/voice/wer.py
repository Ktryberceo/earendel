import re, unicodedata
def norm(s):
    s = unicodedata.normalize("NFC", s.lower()).replace("’", "'").replace("`", "'")
    s = re.sub(r"[^\w\s']", " ", s)
    s = re.sub(r"(?<=\w)'(?=\w)", "' ", s)  # l'incidente -> l' incidente on both sides
    s = s.replace("_", " ")
    return s.split()
def edits(a, b):
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]
def wer(pairs):
    e = n = 0
    for ref, hyp in pairs:
        r, h = norm(ref), norm(hyp)
        e += edits(r, h); n += len(r)
    return e / max(n, 1)

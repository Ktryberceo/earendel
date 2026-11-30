"""litcheck.py OLD NEW FILE...: every string literal in NEW's version of FILE occurs in OLD's version
(as a multiset). Literals found with count.py's tokenizer (comments, char literals, raw strings)."""
import re, subprocess, sys, collections
ns = {}; exec(open(__file__.replace('litcheck.py', 'count.py')).read().split('\nmain()')[0], ns)
def literals(src):
    code, _ = ns['strip'](src)
    # strip() keeps each literal's first two chars as '""' and blanks the rest; recover spans by
    # walking code and src together: a literal starts where code has '""' and src has a quote/prefix.
    out = []; i = 0; n = len(src)
    while i < n:
        if code.startswith('""', i) and src[i] in 'rb"':
            # find end: the next position where code is no longer blank after the literal
            m = re.match(r'b?r(#*)"', src[i:i+12])
            if m and (src[i] in 'rb'):
                end = src.find('"' + m.group(1), i + m.end()); end = n if end < 0 else end + 1 + len(m.group(1))
            else:
                j = i + (2 if src[i] == 'b' else 1)
                while j < n and src[j] != '"':
                    if src[j] == '\\': j += 1
                    j += 1
                end = j + 1
            out.append(src[i:end]); i = end; continue
        i += 1
    return collections.Counter(out)
def show(rev, f):
    r = subprocess.run(['git', 'show', f'{rev}:{f}'], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ''
old, new, files = sys.argv[1], sys.argv[2], sys.argv[3:]
bad = 0
for f in files:
    extra = literals(show(new, f)) - literals(show(old, f))
    if extra:
        bad += 1; print(f, 'new or changed literals:', [k[:90] for k in extra])
print('files', len(files), 'with new or changed literals', bad)

"""orphans.py <crates>: column-0 pub items (fn/struct/const/static/enum/type) whose name appears
nowhere else in the workspace's .rs files (a lead; removal + cargo check is the proof)."""
import os, re, sys, collections
root = sys.argv[1]
files = [os.path.join(d, f) for d, _, fs in os.walk(root) for f in fs if f.endswith('.rs')]
texts = {p: open(p, errors='replace').read() for p in files}
words = collections.Counter()
for t in texts.values(): words.update(re.findall(r'[A-Za-z_][A-Za-z0-9_]*', t))
ITEM = re.compile(r'(?m)^pub(?:\(crate\))? (?:async )?(fn|struct|const|static|enum|type) ([A-Za-z_]\w*)')
for p, t in sorted(texts.items()):
    if '/bin/' in p: continue
    for m in ITEM.finditer(t):
        kind, name = m.groups()
        if name in ('main',): continue
        if words[name] == 1:
            print(os.path.relpath(p, root), f'{kind}:{name}')

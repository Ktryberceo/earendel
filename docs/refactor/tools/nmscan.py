"""Which source modules and functions survive the linker in the shipped binaries.
Usage: nmscan.py <host/crates> <symbols.txt (demangled)>. A debug build (opt-level 0) linked with
-dead_strip keeps the functions reachable from main; a module with no symbol at all is unreachable.
The per-function list is a lead only (inlined generics, trait objects, consts); proof is removal."""
import os, re, sys
root, symfile = sys.argv[1], sys.argv[2]
PATH = re.compile(r'\b((?:earendel_\w+|pycompat)(?:::[A-Za-z_]\w*)+)')
METH = re.compile(r'<((?:earendel_\w+|pycompat)(?:::[A-Za-z_]\w*)+)(?:<[^<>]*>)?(?: as [^>]+)?>::([A-Za-z_]\w*)')
seen = set()
for line in open(symfile, encoding='utf-8', errors='replace'):
    for m in PATH.finditer(line):
        parts = m.group(1).split('::')
        for k in range(1, len(parts) + 1): seen.add('::'.join(parts[:k]))
    for m in METH.finditer(line):
        seen.add(m.group(1) + '::' + m.group(2))
        # method of a type: also record module::method for the per-module lookup
        seen.add(m.group(1).rsplit('::', 1)[0] + '::' + m.group(2))
LIB = {}
for c in os.listdir(root):
    toml = os.path.join(root, c, 'Cargo.toml')
    if not os.path.exists(toml): continue
    t = open(toml).read()
    m = re.search(r'\[lib\][^\[]*?name\s*=\s*"([^"]+)"', t, re.S) or re.search(r'^name\s*=\s*"([^"]+)"', t, re.M)
    LIB[c] = m.group(1).replace('-', '_')
def modpath(rel):
    parts = rel[:-3].split(os.sep)
    if parts[1] != 'src': return None
    p = parts[2:]
    if p and p[0] == 'bin': return None
    if p[-1] in ('lib', 'main'): p = p[:-1]
    if p and p[-1] == 'mod': p = p[:-1]
    return '::'.join([LIB[parts[0]]] + p)
FN = re.compile(r'\bfn\s+([A-Za-z_]\w*)')
rows = []
for d, _, fs in os.walk(root):
    for f in fs:
        if not f.endswith('.rs'): continue
        p = os.path.join(d, f); rel = os.path.relpath(p, root); mp = modpath(rel)
        if mp is None: continue
        src = open(p, encoding='utf-8', errors='replace').read()
        names = sorted(set(FN.findall(src)))
        dead = [n for n in names if mp + '::' + n not in seen]
        rows.append((mp in seen, src.count('\n'), rel, len(names), dead))
print('## modules with no symbol in any shipped binary (lines, fns)')
for hit, lines, rel, nf, dead in sorted(rows, key=lambda r: -r[1]):
    if not hit: print(f'| {rel} | {lines} | {nf} |')
print('\n## modules with >= 50% of fn names absent (>= 5 fns): lead only')
for hit, lines, rel, nf, dead in sorted(rows, key=lambda r: -len(r[4])):
    if hit and nf >= 5 and len(dead) / nf >= 0.5: print(f'| {rel} | {lines} | {len(dead)}/{nf} | {", ".join(dead[:10])} |')

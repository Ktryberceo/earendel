"""Count Rust metrics per crate: lines, test lines, comment lines, fns, Value uses, structs,
pycompat calls, and the functions with the most branches. Usage: count.py <host/crates> [--top N] [--json]"""
import json, os, re, sys

def strip(src):
    """Return (code, comment_mask): code with comments and string/char literals blanked
    (newlines kept), and a per-line flag 'line is only comment'."""
    out = []
    i, n = 0, len(src)
    comment_lines = set()
    line = 0
    line_has_code = {}
    def mark_code(l):
        line_has_code[l] = True
    while i < n:
        c = src[i]
        if c == '\n':
            out.append('\n'); line += 1; i += 1; continue
        if src.startswith('//', i):
            j = src.find('\n', i)
            j = n if j < 0 else j
            comment_lines.add(line)
            out.append(' ' * (j - i)); i = j; continue
        if src.startswith('/*', i):
            depth = 1; j = i + 2
            comment_lines.add(line)
            while j < n and depth:
                if src.startswith('/*', j): depth += 1; j += 2
                elif src.startswith('*/', j): depth -= 1; j += 2
                else:
                    if src[j] == '\n': line += 1; comment_lines.add(line)
                    j += 1
            seg = src[i:j]
            out.append(''.join('\n' if ch == '\n' else ' ' for ch in seg)); i = j; continue
        m = re.match(r'b?r(#*)"', src[i:i+12])
        if m and (i == 0 or not (src[i-1].isalnum() or src[i-1] == '_')):
            hashes = m.group(1)
            end = '"' + hashes
            j = src.find(end, i + m.end())
            j = n if j < 0 else j + len(end)
            seg = src[i:j]
            mark_code(line)
            out.append('""' + ''.join('\n' if ch == '\n' else ' ' for ch in seg[2:])); line += seg.count('\n'); i = j; continue
        if c == '"' or (c == 'b' and src.startswith('b"', i) and not (i and (src[i-1].isalnum() or src[i-1]=='_'))):
            j = i + (2 if c == 'b' else 1)
            while j < n and src[j] != '"':
                if src[j] == '\\': j += 1
                j += 1
            j += 1
            seg = src[i:j]
            mark_code(line)
            out.append('""' + ''.join('\n' if ch == '\n' else ' ' for ch in seg[2:])); line += seg.count('\n'); i = j; continue
        if c == "'":
            m = re.match(r"'(\\(x[0-9a-fA-F]{2}|u\{[0-9a-fA-F]+\}|.)|[^\\'])'", src[i:i+14])
            if m:
                out.append("' '" + ' ' * (m.end() - 3)); mark_code(line); i += m.end(); continue
        if not c.isspace():
            mark_code(line)
        out.append(c); i += 1
    code = ''.join(out)
    only_comment = {l for l in comment_lines if not line_has_code.get(l)}
    return code, only_comment

FN_RE = re.compile(r'\bfn\s+([A-Za-z_][A-Za-z0-9_]*)')
BRANCH_RE = re.compile(r'\bif\b|\bwhile\b|\bfor\b|\bloop\b|=>|&&|\|\||\?(?=[\s;.)\],])')

def block_end(code, start):
    depth = 0
    for k in range(start, len(code)):
        ch = code[k]
        if ch == '{': depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0: return k
    return len(code) - 1

def test_ranges(code):
    """Char ranges of #[cfg(test)] items (mod blocks or single fns) and #[test] fns."""
    ranges = []
    for m in re.finditer(r'#\[cfg\(test\)\]|#\[test\]|#\[tokio::test[^\]]*\]', code):
        k = m.end()
        # next item: if it ends in ';' before '{' it's `mod x;` (separate file, counted by path)
        semi = code.find(';', k); brace = code.find('{', k)
        if brace < 0 or (0 <= semi < brace): continue
        ranges.append((m.start(), block_end(code, brace)))
    return ranges

def is_test_path(p):
    parts = p.split(os.sep)
    b = os.path.basename(p)
    return 'tests' in parts or b in ('tests.rs', 'test.rs') or b.endswith('_tests.rs') or b.startswith('test_')

def cfg_test_files(root):
    """Files included only via `#[cfg(test)] mod x;`."""
    files = set()
    for d, _, fs in os.walk(root):
        for f in fs:
            if not f.endswith('.rs'): continue
            p = os.path.join(d, f)
            src = open(p, encoding='utf-8', errors='replace').read()
            for m in re.finditer(r'#\[cfg\(test\)\]\s*(?:#\[[^\]]*\]\s*)*(?:pub(?:\([^)]*\))?\s+)?mod\s+(\w+)\s*;', src):
                name = m.group(1)
                base = os.path.dirname(p) if f in ('mod.rs', 'lib.rs', 'main.rs') else os.path.join(os.path.dirname(p), f[:-3])
                for cand in (os.path.join(base, name + '.rs'), os.path.join(base, name, 'mod.rs')):
                    if os.path.exists(cand): files.add(os.path.normpath(cand))
    return files

def main():
    root = sys.argv[1]
    top = 10
    if '--top' in sys.argv: top = int(sys.argv[sys.argv.index('--top') + 1])
    crates = {}
    fns_all = []
    tfiles = cfg_test_files(root)
    files_lines = []
    for d, _, fs in os.walk(root):
        for f in fs:
            if not f.endswith('.rs'): continue
            p = os.path.normpath(os.path.join(d, f))
            rel = os.path.relpath(p, root)
            crate = rel.split(os.sep)[0]
            src = open(p, encoding='utf-8', errors='replace').read()
            code, only_comment = strip(src)
            lines = src.count('\n') + (0 if src.endswith('\n') else 1)
            s = crates.setdefault(crate, dict(lines=0, test=0, comment=0, fns=0, value=0, structs=0, enums=0, py=0, files=0))
            s['files'] += 1
            s['lines'] += lines
            s['comment'] += len(only_comment)
            files_lines.append((lines, rel))
            whole_test = is_test_path(rel) or p in tfiles
            tr = [] if whole_test else test_ranges(code)
            test_lines = lines if whole_test else sum(code[a:b+1].count('\n') + 1 for a, b in tr)
            s['test'] += test_lines
            s['fns'] += len(FN_RE.findall(code))
            s['value'] += len(re.findall(r'\bValue\b', code))
            s['structs'] += len(re.findall(r'\bstruct\s+[A-Z]\w*', code))
            s['enums'] += len(re.findall(r'\benum\s+[A-Z]\w*', code))
            s['py'] += len(re.findall(r'\b(?:py|pyv|pyobj)::', code)) + len(re.findall(r'\bpyre!', code))
            if whole_test: continue
            for m in FN_RE.finditer(code):
                if any(a <= m.start() <= b for a, b in tr): continue
                k = m.end(); depth = 0; brace = -1
                while k < len(code):
                    ch = code[k]
                    if ch in '(<[': depth += 1
                    elif ch in ')>]': depth -= 1
                    elif ch == ';' and depth <= 0: break
                    elif ch == '{' and depth <= 0: brace = k; break
                    k += 1
                if brace < 0: continue
                e = block_end(code, brace)
                body = code[brace:e+1]
                br = len(BRANCH_RE.findall(body))
                ln = src.count('\n', 0, m.start()) + 1
                fns_all.append((br, body.count('\n') + 1, f'{rel}:{ln}', m.group(1)))
    tot = {k: sum(c[k] for c in crates.values()) for k in next(iter(crates.values()))}
    if '--json' in sys.argv:
        print(json.dumps(dict(crates=crates, total=tot, top=sorted(fns_all, reverse=True)[:top],
                              big_files=sorted(files_lines, reverse=True)[:15]), indent=1)); return
    hdr = ['crate', 'files', 'lines', 'test', 'comment', 'fns', 'value', 'structs', 'enums', 'py']
    print('| ' + ' | '.join(hdr) + ' |'); print('|' + '---|' * len(hdr))
    for name in sorted(crates, key=lambda c: -crates[c]['lines']):
        c = crates[name]; print('| ' + ' | '.join([name] + [f"{c[h]:,}" for h in hdr[1:]]) + ' |')
    print('| **total** | ' + ' | '.join(f"{tot[h]:,}" for h in hdr[1:]) + ' |')
    print('\nTop functions by branches (if/while/for/loop/match arm/&&/||/?):')
    for br, ln, where, name in sorted(fns_all, reverse=True)[:top]:
        print(f'| `{name}` | {where} | {br} | {ln} |')
    print('\nLargest files:')
    for l, r in sorted(files_lines, reverse=True)[:15]: print(f'| {r} | {l:,} |')

main()

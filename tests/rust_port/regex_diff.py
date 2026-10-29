"""Differential test of every literal regular expression in scripts/*.py: Python `re` vs Rust.

Each pattern runs on a corpus made of every string literal in tests/*.py, every request in
bench/routing/*.json and mechanical variants of them (upper case, trailing newline, accents
removed, Italian typos). For every text the spans of finditer (with groups), the end of
re.match and re.fullmatch must be identical. Usage:

    python3 tests/rust_port/regex_diff.py [--limit N] [--json out.json]

Exit 1 on any difference. Patterns built at run time and bytes patterns are listed, not run.
"""
import argparse
import ast
import json
from pathlib import Path
import re
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
CALLS = {'compile', 'search', 'match', 'fullmatch', 'sub', 'subn', 'split', 'findall', 'finditer'}
FLAG = {'I': re.I, 'IGNORECASE': re.I, 'S': re.S, 'DOTALL': re.S, 'M': re.M, 'MULTILINE': re.M,
        'A': re.A, 'ASCII': re.A}
RUST_FLAG = {re.I: 1, re.M: 2, re.S: 4, re.A: 8}


def _flags(node):
    if node is None:
        return 0
    if isinstance(node, ast.Attribute) and node.attr in FLAG:
        return FLAG[node.attr]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _flags(node.left) | _flags(node.right)
    if isinstance(node, ast.Constant) and node.value == 0:
        return 0
    raise ValueError('flags')


def _value(node, consts):
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)):
        return node.value
    if isinstance(node, ast.Name) and node.id in consts:
        return consts[node.id]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _value(node.left, consts) + _value(node.right, consts)
    raise ValueError('dynamic')


def patterns():
    found, skipped = {}, []
    for path in sorted((ROOT / 'scripts').glob('*.py')):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        consts = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                try:
                    consts[node.targets[0].id] = _value(node.value, consts)
                except (ValueError, TypeError):
                    pass
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == 're'
                    and node.func.attr in CALLS and node.args):
                continue
            where = f'{path.name}:{node.lineno}'
            try:
                pattern = _value(node.args[0], consts)
                position = {'compile': 1, 'search': 2, 'match': 2, 'fullmatch': 2, 'findall': 2,
                            'finditer': 2, 'split': 3, 'sub': 4, 'subn': 4}[node.func.attr]
                flag_node = node.args[position] if len(node.args) > position else None
                for kw in node.keywords:
                    if kw.arg == 'flags':
                        flag_node = kw.value
                flags = _flags(flag_node)
            except (ValueError, TypeError):
                skipped.append((where, 'built at run time'))
                continue
            if isinstance(pattern, bytes):
                skipped.append((where, 'bytes pattern'))
                continue
            found.setdefault((pattern, flags), []).append(where)
    return found, skipped


def _strip_accents(text):
    return ''.join(c for c in unicodedata.normalize('NFD', text) if not unicodedata.combining(c))


def corpus(limit):
    texts = set()
    for path in sorted((ROOT / 'tests').glob('test_*.py')):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and 0 < len(node.value) <= 4000:
                texts.add(node.value)
    for path in sorted((ROOT / 'bench' / 'routing').glob('*.json')):
        def walk(value):
            if isinstance(value, str) and 0 < len(value) <= 4000:
                texts.add(value)
            elif isinstance(value, list):
                for item in value:
                    walk(item)
            elif isinstance(value, dict):
                for item in value.values():
                    walk(item)
        walk(json.loads(path.read_text(encoding='utf-8')))
    base = sorted(texts)
    variants = set(base)
    for text in base:
        variants.update({text.upper(), text + '\n', _strip_accents(text), text.replace(' ', '  '),
                         text.replace('à', 'à').replace('è', 'è'), text + '\n\n'})
    # Lone surrogates exist only in Python strings; a Rust &str cannot hold them (STATE.md, D4).
    out = sorted(t for t in variants if not any(0xD800 <= ord(c) <= 0xDFFF for c in t))
    return out[:limit] if limit else out


def python_probe(rx, text):
    spans = [[list(m.span(g)) if m.span(g) != (-1, -1) else None for g in range(rx.groups + 1)]
             for m in rx.finditer(text)]
    matched = rx.match(text)
    return {'iter': spans, 'match': matched.end() if matched else None, 'full': rx.fullmatch(text) is not None}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--limit', type=int, default=0)
    parser.add_argument('--json')
    args = parser.parse_args()
    found, skipped = patterns()
    texts = corpus(args.limit)
    rust = bridge.Bridge()
    report = {'patterns': len(found), 'texts': len(texts), 'skipped': skipped, 'differences': [], 'errors': []}
    for (pattern, flags), where in sorted(found.items(), key=lambda kv: kv[1][0]):
        rx = re.compile(pattern, flags)
        rust_flags = sum(v for k, v in RUST_FLAG.items() if flags & k)
        try:
            got = rust.call('re.probe', {'pattern': pattern, 'flags': rust_flags, 'texts': texts})
        except bridge.RustError as error:
            report['errors'].append({'where': where, 'pattern': pattern, 'error': str(error)})
            continue
        for text, rust_result in zip(texts, got):
            expected = python_probe(rx, text)
            if expected != rust_result:
                report['differences'].append({'where': where, 'pattern': pattern, 'flags': flags, 'text': text,
                                              'python': expected, 'rust': rust_result})
                break  # one example per pattern is enough to act on
    rust.close()
    print(f"patterns {report['patterns']}, texts {report['texts']}, skipped {len(skipped)}, "
          f"differences {len(report['differences'])}, errors {len(report['errors'])}")
    for item in report['errors'][:20]:
        print('ERROR', item['where'], item['error'][:200])
    for item in report['differences'][:20]:
        print('DIFF', item['where'], repr(item['pattern'])[:120], '\n   text', repr(item['text'])[:160],
              '\n   py  ', json.dumps(item['python'])[:200], '\n   rs  ', json.dumps(item['rust'])[:200])
    if args.json:
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    return 1 if report['differences'] or report['errors'] else 0


if __name__ == '__main__':
    sys.exit(main())

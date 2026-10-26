"""Differential test of skill_candidates: Python (the app's CPython 3.12.14) vs the Rust port.

Random and adversarial SKILL.md files: frontmatter edge cases (block scalars, quotes, repeated
and Unicode keys, CRLF, unterminated, BOM), names and descriptions around their limits, bodies
of 57-63 and 148-154 lines, bench text disguised one word in seven (zero-width space, soft
hyphen, fullwidth, Cyrillic/Greek look-alikes, combining marks, ligatures), sandbox-only
commands with the same disguises, multilingual text and random code points (Cf, unassigned in
15.0, astral), invalid UTF-8. Per text: import_skill's record or exception, the converted
skill.md and provenance.json bytes, and check / _normalise / _words / mixed_script_words /
parse_skill on the parsed text. bench_shingles is diffed on the real bench/tasks and on odd folders.

    HOME=<scratch>/home EARENDEL_TEST_ISOLATION=1 PYTHONDONTWRITEBYTECODE=1 \\
      EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge \\
      .../python3 -B tests/rust_port/skills/candidates_diff.py --count 20000 --scratch <dir>

Exit 1 on any difference.
"""
import argparse
import collections
import json
import os
from pathlib import Path
import random
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT, outcome, pair  # noqa: E402
import skill_candidates as sc  # noqa: E402

FUNCS = {name: pair(sc, name) for name in
         ('import_skill', 'check', '_normalise', '_words', 'mixed_script_words', 'parse_skill', 'bench_shingles')}

REQUESTS = sorted(p.read_text(encoding='utf-8') for p in (ROOT / 'bench' / 'tasks').glob('*/request.txt'))
CYRILLIC = str.maketrans({'a': 'а', 'e': 'е', 'o': 'о', 'p': 'р', 'c': 'с', 'x': 'х', 'i': 'і'})
GREEK = str.maketrans({'o': 'ο', 'v': 'ν', 'a': 'α', 'i': 'ι'})
DISGUISES = [
    lambda w: w[:2] + '​' + w[2:],
    lambda w: w[:2] + '­' + w[2:],
    lambda w: w[:1] + '⁠' + w[1:],
    lambda w: w[:1] + '﻿' + w[1:],
    lambda w: ''.join(chr(ord(c) + 0xFEE0) if 'a' <= c <= 'z' else c for c in w),
    lambda w: w.translate(CYRILLIC),
    lambda w: w.translate(GREEK),
    lambda w: w.upper(),
    lambda w: w.replace('fi', 'ﬁ').replace('ss', 'ß'),
    lambda w: ''.join(c + '́' if c in 'aeiou' else c for c in w),
    lambda w: w.replace('e', 'é'),
    lambda w: w,
]
UNAVAILABLE = ['curl', 'wget', 'http://example.com/x', 'https://localhost:8080', 'http://127.0.0.1/x',
               'https://127.0.0.2', 'pip install x', 'pip3  add y', 'uv add z', 'npm install', 'apt-get install q',
               'cargo install ripgrep', 'brew add', 'git clone x', 'git\tpush', 'gh pr', 'gh', 'delegate_task',
               'web_search', 'browser_click', 'browser_', 'memory(x)', 'todo_list', 'execute_code', 'tool_search',
               'curly', 'xcurl', 'CURL', 'ｃｕｒｌ', 'cu​rl', 'pi­p install', 'ɡit clone', 'wget⁣']
MULTI = ['Пример: прочитать файл и вывести сумму.', 'Ελληνικά λόγια, ΣΟΦΟΣ σοφός.', '日本語のテキスト、カタカナ語。',
         'مرحبا بالعالم', 'שלום עולם', 'नमस्ते दुनिया', '한국어 문장', 'İstanbul ĞÜŞ ıi', 'Straße MASSE',
         'naïve café coöperate', 'x² ½ ℌ ℍ ㎒ ① Ⅻ', 'emoji 🙂👍🏽 text', 'αβγabc', 'abcабв', 'mixed日本abc',
         'ǅungla ǈ', 'ﬁle ﬂow ﬀ', 'Ꭺ Cherokee ꭰ', 'ⓐⓑⓒ', 'à̖b', 'ẞß']
VOCAB = ('read the first error change one thing rebuild run tests check output file program value group '
         'step verify compile print sum line column csv input standard').split()
NAMES = ['careful-steps', 'a', 'a-b-c', 'x' * 64, 'Bad Name', 'bad_name', '-x', 'x-', 'a--b', '', 'ünï', 'ａｂｃ',
         'name​', '0bsd', 'a' * 41 + 'B', "it's", 'tab\tname', 'k' * 39 + 'é' * 3]
LICENSES = ['MIT', 'Apache-2.0', 'BSD-2-Clause', 'BSD-3-Clause', 'ISC', '0BSD', 'GPL-3.0', 'mit', 'MIT ', '"MIT"',
            "'ISC'", '', 'Apache 2.0', 'ＭＩＴ']
SOURCES = [{'repo': 'example/skills', 'ref': '0123abcd', 'path': 'skills/careful-steps'},
           {'repo': 'ünïcode/✓', 'ref': None, 'path': 'p'},
           {'repo': 5, 'ref': 1.5, 'path': ['a', ('b', 1)]},
           {'repo': 'r'},
           {'ref': 'x', 'path': {'nested': [1, 2.0, True, None]}, 'repo': 'a"b\\c'},
           {'repo': 'big', 'ref': 10 ** 30, 'path': -0.0, 1: 'int key', None: 'none key'}]


def rand_text(rng, n):
    out = []
    for _ in range(n):
        r = rng.random()
        if r < 0.5:
            out.append(chr(rng.randrange(0x20, 0x7f)))
        elif r < 0.7:
            out.append(chr(rng.randrange(0xa0, 0x3000)))
        elif r < 0.8:
            out.append(rng.choice('​­⁠﻿‍‮\U000e0041؀؜'))
        elif r < 0.9:
            c = rng.randrange(0x10000, 0x30000)
            out.append(chr(c))
        else:
            out.append(rng.choice(' \t\n\r\x0b\x0c\x1c\x85 　'))
    return ''.join(out)


def disguised_request(rng):
    words = rng.choice(REQUESTS).split()
    if len(words) > 40:
        start = rng.randrange(0, len(words) - 30)
        words = words[start:start + rng.randrange(8, 30)]
    disguise = rng.choice(DISGUISES)
    step = rng.choice([7, 7, 7, 5, 9, 100])
    offset = rng.randrange(step)
    return ' '.join(disguise(w) if i % step == offset else w for i, w in enumerate(words))


def body_line(rng, i, plain):
    r = rng.random() * (0.9 if plain else 1.0)
    if r < 0.9:
        return f'- Step {i}: ' + ' '.join(rng.choice(VOCAB) for _ in range(rng.randrange(1, 10)))
    if r < 0.93:
        return rng.choice(MULTI)
    if r < 0.94:
        return 'Run `' + rng.choice(DISGUISES)(rng.choice(UNAVAILABLE)) + '` here.'
    if r < 0.96:
        return rand_text(rng, rng.randrange(0, 40))
    return ''


def body(rng):
    target = rng.choice([rng.randrange(55, 66), rng.randrange(145, 157), rng.randrange(0, 200), 60, 151, 59, 152])
    plain = rng.random() < 0.5
    lines = [body_line(rng, i, plain) for i in range(max(target - 4, 0))]
    for _ in range(rng.choice([0, 0, 0, 0, 1, 2])):
        lines.insert(rng.randrange(len(lines) + 1), disguised_request(rng))
    text = '\n'.join(lines)
    return rng.choice(['# Title\n\n', '', '\n\n\n', '#\n']) + text + rng.choice(['\n', '', '\n\n  \n', '\r\n'])


def scalar(rng, value):
    style = rng.random()
    if style < 0.6:
        return f' {value}'
    if style < 0.7:
        return f' "{value}"'
    if style < 0.75:
        return f"'{value}'"
    if style < 0.8:
        marker = rng.choice(['>', '|', '>-', '|-', ' >', '> ', '>+'])
        parts = [value[i:i + 7] for i in range(0, len(value), 7)] or ['']
        indent = rng.choice(['  ', '\t', ' ', '    '])
        tail = rng.choice(['', '\n', '\n  \n'])
        return f'{marker}\n' + '\n'.join(indent + p for p in parts) + tail
    return f'\t{value}  '


def frontmatter(rng):
    fields = []
    name = rng.choice(NAMES) if rng.random() < 0.35 else rng.choice(['careful-steps', 'a', 'x-1-y', '0bsd'])
    description = 'Work in small verified steps.' if rng.random() < 0.6 else rng.choice(['Work in small verified steps.', 'x' * rng.choice([199, 200, 201, 300]), '',
                              'Ünïcode déscription ✓', 'two\\nlines', rand_text(rng, 30)])
    candidates = [('name', name), ('description', description), ('license', rng.choice(LICENSES) if rng.random() < 0.3 else 'MIT'),
                  ('version', '1.0.0'), ('author', rng.choice(['Ann', 'Bø Ü', '', '"q"']))]
    for key, value in candidates:
        if rng.random() < 0.9:
            fields.append(f'{key}:{scalar(rng, value)}')
    if rng.random() < 0.3:
        fields.append('metadata:\n  hermes:\n    tags: [debugging]\n    name: nested')
    if rng.random() < 0.2:
        fields.append(rng.choice(['name: second-name', 'license: MIT', 'clé: valeur', '_k-1: v', '9bad: x',
                                  'description:', 'no colon here', ' name: indented', 'name : spaced']))
    rng.shuffle(fields)
    return '\n'.join(fields)


def skill_text(rng):
    r = rng.random()
    head = '---\n' + frontmatter(rng)
    if r < 0.03:
        return 'no frontmatter\n' + body(rng)
    if r < 0.05:
        return head + '\n'
    if r < 0.07:
        return '﻿' + head + '\n---\n' + body(rng)
    if r < 0.09:
        return (head + '\n---\n' + body(rng)).replace('\n', '\r\n')
    closing = rng.choice(['\n---\n', '\n---\n\n', '\n---', '\n----\n', '\n--- x\n'])
    return head + closing + body(rng)


def encode(rng, text):
    data = text.encode('utf-8', 'surrogatepass')
    if rng.random() < 0.02 and data:
        at = rng.randrange(len(data))
        data = data[:at] + rng.choice([b'\xff', b'\xc3', b'\xed\xa0\x80', b'\xe2\x82', b'\xf0\x9f\x98(']) + data[at:]
    return data


def read_out(out, name):
    folder = Path(out) / name
    return {f: (folder / f).read_bytes() for f in ('skill.md', 'provenance.json') if (folder / f).exists()}


def shingle_sets(rng):
    some = set()
    for request in REQUESTS[:12]:
        words = sc._words(request)
        some.update(tuple(words[i:i + 8]) for i in range(len(words) - 7))
    return [set(), some, frozenset(some), sorted(some)[:50], None]


def diff_bench(scratch, failures):
    real = [FUNCS['bench_shingles'][0](), FUNCS['bench_shingles'][1]()]
    if real[0] != real[1]:
        failures.append({'case': 'bench_shingles(real)', 'py': len(real[0]), 'rs': len(real[1])})
    odd = Path(scratch) / 'odd-tasks'
    shutil.rmtree(odd, ignore_errors=True)
    for folder, text in [('.hidden', 'uno due tre quattro cinque sei sette otto nove'), ('a', 'Ｆｕｌｌ wïdth ﬁle ' * 4),
                         ('b', 'ζ​ω ' * 9), ('real', 'only eight words are here in this one')]:
        (odd / folder).mkdir(parents=True)
        (odd / folder / 'request.txt').write_text(text, encoding='utf-8')
    (odd / 'dir-as-request' / 'request.txt').mkdir(parents=True)
    os.symlink('real', odd / 'link')
    os.symlink('nowhere', odd / 'dangling')
    (odd / 'plain-file').write_text('x')
    for case in ('with-dir', 'without-dir'):
        if case == 'without-dir':
            shutil.rmtree(odd / 'dir-as-request')
        py, rs = (outcome(f, odd) for f in FUNCS['bench_shingles'])
        if py != rs:
            failures.append({'case': f'bench_shingles({case})', 'py': repr(py)[:500], 'rs': repr(rs)[:500]})
    bad = Path(scratch) / 'bad-tasks'
    shutil.rmtree(bad, ignore_errors=True)
    (bad / 't').mkdir(parents=True)
    (bad / 't' / 'request.txt').write_bytes(b'ok \xff bad')
    py, rs = (outcome(f, bad) for f in FUNCS['bench_shingles'])
    if py != rs:
        failures.append({'case': 'bench_shingles(invalid utf-8)', 'py': repr(py), 'rs': repr(rs)})
    return 5


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--count', type=int, default=20000)
    parser.add_argument('--seed', type=int, default=20261026)
    parser.add_argument('--scratch', required=True)
    parser.add_argument('--json', help='write differences here')
    args = parser.parse_args()
    rng = random.Random(args.seed)
    scratch = Path(args.scratch)
    failures, compared, bridge_errors = [], 0, 0
    seen = collections.Counter()
    compared += diff_bench(scratch, failures)
    sets = shingle_sets(rng)
    for index in range(args.count):
        text = skill_text(rng)
        data = encode(rng, text)
        source = rng.choice(SOURCES)
        shingles = rng.choice(sets)
        if shingles is None and rng.random() < 0.9:
            shingles = sets[1]
        case = scratch / 'cases' / str(index % 64)
        shutil.rmtree(case, ignore_errors=True)
        skill = case / 'in' / 'skill'
        skill.mkdir(parents=True)
        (skill / 'SKILL.md').write_bytes(data)
        results = {}
        for side, function in zip(('py', 'rs'), FUNCS['import_skill']):
            out = case / f'out-{side}'
            got = outcome(function, skill, source, out, shingles)
            name = got[1]['name'] if got[0] == 'ok' else None
            results[side] = (got, read_out(out, name) if name else sorted(os.listdir(out)) if out.exists() else None)
        checks = [('import_skill', results['py'], results['rs'])]
        got = results['py'][0]
        if got[0] == 'ok':
            seen[got[1]['status']] += 1
            for problem in got[1]['problems']:
                seen[' '.join(problem.split()[:2]) if not problem[0].isdigit() else problem.split(' ', 1)[1][:20]] += 1
        else:
            seen[got[1]] += 1
        try:
            meta, parsed_body = sc.parse_skill(data.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            meta = parsed_body = None
        if meta is not None:
            for name, args_ in (('check', (meta, parsed_body, shingles if shingles is not None else set())),
                                ('_normalise', (parsed_body,)), ('_words', (parsed_body,)),
                                ('mixed_script_words', (parsed_body,)), ('parse_skill', (data.decode('utf-8'),))):
                py_f, rs_f = FUNCS[name]
                checks.append((name, outcome(py_f, *args_), outcome(rs_f, *args_)))
        for name, py, rs in checks:
            compared += 1
            if 'bridge' in (py[0][0] if name == 'import_skill' else py[0],
                            rs[0][0] if name == 'import_skill' else rs[0]):
                bridge_errors += 1
            if py != rs:
                failures.append({'case': index, 'function': name, 'text': text[:2000],
                                 'py': repr(py)[:1500], 'rs': repr(rs)[:1500]})
        if (index + 1) % 2000 == 0:
            print(f'{index + 1} texts, {len(failures)} differences', flush=True)
    print(f'skill_candidates: {args.count} texts, {compared} comparisons, {len(failures)} differences, '
          f'{bridge_errors} bridge errors')
    print('python outcomes:', dict(seen.most_common()))
    if args.json:
        Path(args.json).write_text(json.dumps(failures, indent=1, ensure_ascii=False), encoding='utf-8')
    for failure in failures[:5]:
        print(json.dumps(failure, ensure_ascii=False)[:3000])
    return 1 if failures or bridge_errors else 0


if __name__ == '__main__':
    sys.exit(main())

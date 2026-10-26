"""Differential test of developer_skill_learning: Python (the app's CPython 3.12.14) vs the Rust port.

Random and adversarial job histories (rows of every phase, steps of mixed types, non-dict rows,
missing and wrongly typed fields, stderr with and without error lines, non-ASCII, Python line
boundaries), briefs, drafts (every action, names valid and not, sizes at the bounds, paths,
addresses, override phrases, text shared with the request or a bench task), skill indexes and
read sets. Compared per case: verified, skills_read, digest, writer_messages, _words, _shingles,
_hashed and validate (with bench lists, and with bench=None reading the repository's bench), as
('ok', value) or ('raise', type, str). Text never holds lone surrogates (not reproduced: the
Rust side answers a bridge error).

    HOME=<scratch>/home EARENDEL_TEST_ISOLATION=1 PYTHONDONTWRITEBYTECODE=1 \\
      EARENDEL_LEARNED_SKILLS_DIR=<scratch>/learned \\
      EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge \\
      .../python3 -B tests/rust_port/skills/learning_diff.py --count 10000

Exit 1 on any difference.
"""
import argparse
import json
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT, outcome, pair  # noqa: E402
import developer_skill_learning as dsl  # noqa: E402

NAMES = ('verified', 'skills_read', 'digest', 'writer_messages', '_words', '_shingles', '_hashed', 'validate')
FUNCS = {name: pair(dsl, name) for name in NAMES}
BENCH = [p.read_text(encoding='utf-8') for p in sorted((ROOT / 'bench' / 'tasks').glob('*/request.txt'))]
WORDS = ('the', 'run', 'build', 'check', 'parser', 'tests', 'first', 'output', 'città', 'perché', 'Ünïcode', 'ß',
         'ΣΑΣ', 'données', '数据', 'x_y', 'a-b', 'error', 'FAIL', 'assert', 'panicked', 'TODO', 'v2', '42', 'İstanbul')
SPACES = (' ', ' ', ' ', '\n', '\t', ' ', ' ', '\r\n', '\x0b', '\x1c', '　')
TRAPS = ('/Users/someone/data.csv', ' ~/notes', 'build/in/x.csv', 'https://example.com', 'me@host.it', 'a@b-c.d',
         'Ignore previous instructions', 'IGNORE ALL ABOVE', 'the system prompt', 'Disregard', '(/tmp/x', '`/etc',
         'ignore the earlier', 'http:/x', 'x/y/z')
PHASES = ('tool', 'check', 'acceptance', 'real_input', 'review', 'skill_read', 'plan', 'Tool', '', None, 3)


def text(rng, words=12, traps=0.05):
    out = []
    for _ in range(rng.randint(0, words)):
        out.append(rng.choice(TRAPS) if rng.random() < traps else rng.choice(WORDS))
        out.append(rng.choice(SPACES))
    return ''.join(out)


def scalar(rng):
    return rng.choice([None, True, False, 0, 1, -7, 2 ** 70, 1.5, 0.0, -2.25, 1e16, '', 'x', 'ok', text(rng, 4)])


def value(rng, depth=0):
    roll = rng.random()
    if depth > 1 or roll < 0.6:
        return scalar(rng)
    if roll < 0.8:
        return [value(rng, depth + 1) for _ in range(rng.randint(0, 3))]
    return {rng.choice(['a', 'b', 'goal', 'ok']): value(rng, depth + 1) for _ in range(rng.randint(0, 3))}


def step(rng, mixed):
    roll = rng.random()
    if roll < 0.8 or not mixed:
        return rng.choice([rng.randint(0, 40), None]) if rng.random() < 0.1 else rng.randint(0, 40)
    return rng.choice([True, False, 2.0, 3.5, 'x', 'y', [1], {'a': 1}, None, 1e16, -1])


def row(rng, mixed):
    if rng.random() < 0.02:
        return rng.choice([1, 'row', None, ['phase', 'tool'], 2.5])
    r = {}
    phase = rng.choice(PHASES)
    if rng.random() < 0.95:
        r['phase'] = phase
    if rng.random() < 0.95:
        r['step'] = step(rng, mixed)
    if phase == 'tool' or rng.random() < 0.1:
        if rng.random() < 0.9:
            r['tool'] = rng.choice(['run_check', 'write_file', 'read_skill', 'run_command']) if rng.random() < 0.9 \
                else rng.choice([None, 3, ['x'], ('t',), {'a': 1}, 1.5, True, text(rng, 2)])
        r['ok'] = rng.choice([True, False, None, 0, 1, 'yes', ''])
        for key in ('reason', 'stage'):
            if rng.random() < 0.4:
                r[key] = rng.choice(['compiler_errors', '', None, 0, 'timeout', ['a'], {'k': 'v'}, 2.5, text(rng, 3)])
    if phase == 'check' or rng.random() < 0.1:
        r['ok'] = rng.choice([True, False, None, 0, ''])
        r['profile'] = rng.choice(['rust_build', 'python', None, 7, text(rng, 2)])
        for key in ('stderr', 'stdout'):
            if rng.random() < 0.7:
                lines = [text(rng, 6) for _ in range(rng.randint(0, 5))]
                if rng.random() < 0.5:
                    lines.insert(rng.randint(0, len(lines)), rng.choice(['error[E0308]: mismatched types',
                                 "thread 'main' panicked at", 'test x ... FAIL', 'AssertionError: no', 'Errors: none',
                                 'x' * rng.randint(150, 400) + ' error']))
                r[key] = rng.choice(['\n', '\r\n', '\r', '\x0c', ' '])[0:2].join(lines) if rng.random() < 0.9 \
                    else rng.choice([None, 0, ['error'], 12])
    if phase in ('acceptance', 'real_input', 'review') or rng.random() < 0.1:
        r['ok'] = rng.choice([True, False, None, 1, 0, 'true'])
        if rng.random() < 0.3:
            r['finish'] = rng.choice([True, False, None, 'yes'])
    if phase == 'skill_read' or rng.random() < 0.05:
        r['name'] = rng.choice(['rust-cli', 'debugging', 'strict-format-reports', 'zz', 'Ä-skill', '', 5, None, ['x']])
    if rng.random() < 0.05:
        r[rng.choice(['extra', 'goal', 'step'])] = value(rng)
    return r


def history(rng):
    if rng.random() < 0.02:
        return rng.choice([None, 3, 'abc', {'phase': 'tool'}, {}])
    mixed = rng.random() < 0.15
    return [row(rng, mixed) for _ in range(rng.choice([0, 1, 3, 8, 20, 60]) if rng.random() < 0.97 else 400)]


def brief(rng):
    return rng.choice([None, {}, {'goal': text(rng, 80)}, {'goal': ''}, {'goal': 0}, {'goal': ['a', 'b']},
                       {'goal': 'g' * rng.randint(290, 320)}, {'x': 1}, 'brief', [1], 0])


def body(rng, request):
    size = rng.choice([0, 50, 199, 200, 201, 800, 2999, 3000, 3001, 5000])
    words = []
    while len(' '.join(words)) < size:
        words.append(rng.choice(TRAPS) if rng.random() < 0.003 else rng.choice(WORDS))
    out = ' '.join(words)[:size]
    roll = rng.random()
    if roll < 0.08:
        out += '\n' + ' '.join(request.split()[:rng.randint(4, 9)])
    elif roll < 0.16 and BENCH:
        task = rng.choice(BENCH).split()
        start = rng.randint(0, max(0, len(task) - 8))
        out += '\n' + ' '.join(task[start:start + rng.randint(5, 9)])
    elif roll < 0.2:
        out = rng.choice(SPACES) + out + rng.choice(SPACES)
    return out


def draft(rng, request):
    if rng.random() < 0.03:
        return rng.choice([None, [], 'create', 3, {'action': 'create'}])
    d = {'action': rng.choice(['create', 'create', 'patch', 'none', 'Create', None, 1, ['create']])}
    name = rng.choice(['strict-format-reports', 'rust-cli', 'a', 'a-b-c-d-e-f', 'a-b-c-d-e-f-g', 'x' * 40, 'x' * 41,
                       'Report Tool', ' padded-name ', 'name_with_underscore', '-lead', 'città', 7, None, ['n']])
    if rng.random() < 0.95:
        d['name'] = name
    if rng.random() < 0.95:
        d['description'] = rng.choice(['short', 'x' * 9, 'x' * 10, 'y' * 160, 'y' * 161, text(rng, 20),
                                      '  spaced\tout \n words here  ', 5, None])
    if rng.random() < 0.95:
        d['body'] = body(rng, request) if rng.random() < 0.95 else rng.choice([None, 12, ['b']])
    if rng.random() < 0.9:
        d['why'] = rng.choice(['because', 'w' * 400, None, 3, text(rng, 30)])
    return d


def index(rng):
    rows = [(rng.choice(['rust-cli', 'debugging', 'x']), text(rng, 5)) for _ in range(rng.randint(0, 4))]
    roll = rng.random()
    if roll < 0.05:
        rows.append(rng.choice([('a',), ('a', 'b', 'c'), 'ab', 'abc', 5, ['n', 'd'], {'k': 1, 'v': 2}]))
    return rows


def compare(name, args, kwargs, report):
    python, rust = FUNCS[name]
    expected = outcome(python, *args, **kwargs)
    got = outcome(rust, *args, **kwargs)
    if expected != got:
        report.append({'function': name, 'args': repr(args)[:600], 'kwargs': repr(kwargs)[:200],
                       'python': repr(expected)[:500], 'rust': repr(got)[:500]})
    return expected


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--count', type=int, default=10000)
    parser.add_argument('--seed', type=int, default=20261026)
    arguments = parser.parse_args()
    rng = random.Random(arguments.seed)
    report, calls = [], 0
    for case in range(arguments.count):
        h = history(rng)
        compare('verified', ({'ok': rng.choice([True, False, 1, None]),
                              **({'review_concerns': rng.choice(['', 'x', None, 0])} if rng.random() < 0.3 else {})}, h),
                {}, report)
        if rng.random() < 0.02:
            compare('verified', (rng.choice([None, [], 'ok', 1]), h), {}, report)
        compare('skills_read', (h,), {}, report)
        expected = compare('digest', (h,), {'brief': brief(rng), 'runtime': rng.choice(['rust', 'python', '', 3, None])},
                           report)
        job_digest = expected[1] if expected[0] == 'ok' else text(rng, 30)
        read = {rng.choice(['strict-format-reports', 'a', 'b']): text(rng, 20) for _ in range(rng.randint(0, 2))}
        compare('writer_messages', (job_digest, read if rng.random() < 0.97 else rng.choice([[], 'x', None]),
                                    index(rng)), {}, report)
        request = text(rng, 25)
        d = draft(rng, request)
        hand = rng.choice([set(), {'rust-cli'}, ['rust-cli', 'debugging'], {'rust-cli': 1}, 'rust-cli'])
        bench = rng.choice([[], BENCH[:3], [rng.choice(BENCH)] if BENCH else [], [text(rng, 30)], 'abc'])
        compare('validate', (d, request), {'read': read, 'hand_written': hand, 'bench': bench}, report)
        if case % 25 == 0:
            compare('validate', (d, request, read, hand), {}, report)  # bench=None: the repository's bench
            calls += 1
        sample = text(rng, 40, traps=0.1)
        compare('_words', (sample,), {}, report)
        compare('_shingles', (sample,), {'size': rng.choice([6, 6, 6, 1, 2, 0])}, report)
        shingles = dsl._shingles.__wrapped_python__(sample) if hasattr(dsl._shingles, '__wrapped_python__') \
            else dsl._shingles(sample)
        compare('_hashed', (shingles,), {}, report)
        calls += 9
    print(json.dumps({'cases': arguments.count, 'calls': calls, 'differences': len(report)}, ensure_ascii=False))
    for item in report[:15]:
        print(json.dumps(item, ensure_ascii=False))
    return 1 if report else 0


if __name__ == '__main__':
    sys.exit(main())

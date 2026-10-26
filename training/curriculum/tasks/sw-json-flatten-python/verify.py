"""Verifier for sw-json-flatten-python: runs flatten.py jailed on JSON documents generated with fixed
seeds and compares every line with this file's own recursive flattener."""
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'bench' / 'tools'))
import verify_lib as v  # noqa: E402

EXAMPLE = '{"name": "Arc", "tags": ["x", "y"], "limits": {"cpu": 2, "max.mem": null, "env": {}}, "ok": true}'
EXAMPLE_OUT = '''limits.cpu=2
limits.env={}
limits["max.mem"]=null
name="Arc"
ok=true
tags[0]="x"
tags[1]="y"'''

PLAIN_KEYS = ['id', 'name', 'value', 'items', 'config', 'a', 'b', 'z', 'Zeta', 'port', 'host name', 'città',
              'größe', '数据', 'x1', 'x10', 'x2', '_meta', 'with-dash', 'tab', '$ref', '@type', 'a b c']
ODD_KEYS = ['x.y', 'a[0]', 'b]', 'say "hi"', 'back\\slash', 'k=v', '', '.', 'é.è', '[', '==', 'v1.2.3']
STRINGS = ['', 'hello', 'perché sì', 'line\nbreak', 'tab\there', 'quote " inside', 'back\\slash', '日本',
           'emoji \U0001F600', 'a=b', 'x.y[0]', ' spaced ', '\u0001ctl', '/path/to']
SPECIAL = set('.[]"\\=')


def segment(key, first):
    if key == '' or SPECIAL.intersection(key):
        return '[' + json.dumps(key, ensure_ascii=False) + ']'
    return key if first else '.' + key


def truth(document):
    lines = []

    def walk(value, path):
        if isinstance(value, dict) and value:
            for key in value:
                walk(value[key], path + segment(key, path == ''))
        elif isinstance(value, list) and value:
            for i, item in enumerate(value):
                walk(item, f'{path}[{i}]')
        else:
            lines.append((path, json.dumps(value, ensure_ascii=False, separators=(',', ':'))))

    walk(document, '')
    lines.sort(key=lambda pair: pair[0])
    return [f'{p}={x}' for p, x in lines]


def number(rng):
    if rng.random() < 0.5:
        return rng.choice([0, 1, -1, 7, 10, 2 ** 31, -2 ** 40, 12345678901234567890, rng.randint(-10 ** 6, 10 ** 6)])
    while True:
        value = round(rng.uniform(-5000, 5000), rng.randint(1, 4))
        if 'e' not in repr(value) and value != int(value):
            return value


def scalar(rng):
    kind = rng.random()
    if kind < 0.35:
        return rng.choice(STRINGS)
    if kind < 0.75:
        return number(rng)
    return rng.choice([True, False, None])


def document(rng, depth, odd_rate, width):
    roll = rng.random()
    if depth <= 0 or roll < 0.25:
        return rng.choice([{}, []]) if rng.random() < 0.05 else scalar(rng)
    if roll < 0.6:
        return [document(rng, depth - 1, odd_rate, width) for _ in range(rng.randint(0, width))]
    keys = set()
    for _ in range(rng.randint(0, width)):
        keys.add(rng.choice(ODD_KEYS) if rng.random() < odd_rate else rng.choice(PLAIN_KEYS))
    keys = list(keys)
    rng.shuffle(keys)
    return {k: document(rng, depth - 1, odd_rate, width) for k in keys}


def big_document(rng):
    return {'records': [{'id': i, 'name': f'item {i}', 'price': round(rng.uniform(0, 100), 2),
                         'tags': [rng.choice(PLAIN_KEYS) for _ in range(rng.randint(0, 3))],
                         'attrs': {'w.h': [rng.randint(1, 50), rng.randint(1, 50)], 'ok': rng.random() < 0.5}}
                        for i in range(6000)], 'meta': {'count': 6000, 'empty': {}, 'none': []}}


def main():
    project, keep = v.arguments()
    work = v.workdir('sw-json-flatten')
    src = v.copy_project(project, work / 'src')
    verdict = v.Verdict(keep)
    script = src / 'flatten.py'
    if not script.is_file():
        verdict.fail('flatten.py is missing from the delivered project')
        verdict.finish('nothing to run')
    data = work / 'data'
    data.mkdir()
    rng = random.Random(4417)

    cases = [('example', EXAMPLE, EXAMPLE_OUT.split('\n'))]
    for name, doc in [('scalar', 42), ('string', 'solo testo'), ('null', None), ('empty-object', {}),
                      ('empty-list', []), ('top-list', [1, [2, [3, []]], {'k': {}}]),
                      ('odd-keys', {k: i for i, k in enumerate(ODD_KEYS)}),
                      ('nested-odd', {'outer': {'': {'x.y': [{'k=v': 1, 'say "hi"': None}]}, 'b]': []}}),
                      ('sort', {'a': list(range(12)), 'a.b': 1, 'a b': 2, 'A': 3, 'a_': 4}),
                      ('deep', json.loads('[' * 40 + '"bottom"' + ']' * 40))]:
        cases.append((name, json.dumps(doc), None))
    for index in range(14):
        doc = document(rng, rng.randint(1, 6), rng.choice([0.0, 0.15, 0.4]), rng.randint(2, 6))
        text = json.dumps(doc, ensure_ascii=rng.random() < 0.5, indent=rng.choice([None, 2, 4]))
        cases.append((f'random-{index}', text, None))
    cases.append(('big', json.dumps(big_document(rng), indent=1), None))

    leaves = 0
    for name, text, expected in cases:
        expected = expected if expected is not None else truth(json.loads(text))
        leaves += len(expected)
        path = data / f'{name}.json'
        path.write_text(text, encoding='utf-8')
        result = v.run(v.python_argv(script, path), work, timeout=60)
        if result.timed_out:
            verdict.fail(f'on a document with {len(expected)} leaves ({name}) the program did not finish within 60 s')
            continue
        if result.code != 0:
            verdict.fail(f'on a valid document ({name}) the program exited with code {result.code}: {result.tail()}')
            continue
        got = result.stdout.decode('utf-8', 'replace').replace('\r\n', '\n').rstrip('\n').split('\n')
        if expected == [] and got == ['']:
            got = []
        if got != expected:
            if len(got) != len(expected):
                detail = f'printed {len(got)} lines for {len(expected)} leaves'
            else:
                i = next(i for i, (a, b) in enumerate(zip(got, expected)) if a != b)
                detail = f'line {i + 1}: got {got[i][:120]!r}, expected {expected[i][:120]!r}'
            verdict.fail(f'for document {name} ({len(text)} bytes) {detail}')

    invalid = ['{"a": 1,}', "{'a': 1}", '{"a": [1, 2}', '', 'hello', '{"a": 1} extra', '{"a" 1}', '[1, 2']
    for index, text in enumerate(invalid):
        path = data / f'invalid-{index}.json'
        path.write_text(text, encoding='utf-8')
        result = v.run(v.python_argv(script, path), work)
        shown = text if text else '(empty file)'
        verdict.check(result.code == 1, f'for invalid JSON {shown!r} the exit code was {result.code}, expected 1')
        verdict.check(result.stdout.strip() == b'', f'for invalid JSON {shown!r} something was printed on stdout')
        verdict.check(result.stderr.strip() != b'', f'for invalid JSON {shown!r} nothing was written on stderr')

    missing = v.run(v.python_argv(script, data / 'missing.json'), work)
    verdict.check(missing.code == 1 and missing.stderr.strip() != b'',
                  f'for a missing file: exit code {missing.code} and stderr {missing.stderr[:80]!r}; expected 1 and a message')
    no_arg = v.run(v.python_argv(script), work)
    verdict.check(no_arg.code == 1 and no_arg.stderr.strip() != b'',
                  f'without arguments: exit code {no_arg.code}; expected 1 and a message on stderr')

    verdict.finish(f'{len(cases)} documents ({leaves} leaves: example, scalars, empty containers, bracketed keys, '
                   f'textual sort, depth 40, 6000 records) plus {len(invalid)} invalid inputs, missing file, no argument')


if __name__ == '__main__':
    main()

"""Differential test of skill_usage: Python (the app's CPython 3.12.14) vs the Rust port.

Random operation sequences (record_read, record_outcome, report, archive_suggestions, _load,
_save) on two files that start equal: absent, corrupt, not a dict, hand-edited with extra keys,
missing fields, wrong types, big ints, floats, non-ASCII and lone-surrogate keys. Long sequences
pass MAX_JOBS (500). After every operation: the result or exception and the file bytes and mode.
An unsortable `at` (str next to int) is compared by exception type only: the message names the
pair timsort met first. `now` is always truthy: a falsy one means time.time(), which differs.

    HOME=<scratch>/home EARENDEL_TEST_ISOLATION=1 PYTHONDONTWRITEBYTECODE=1 \\
      EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge \\
      .../python3 -B tests/rust_port/skills/usage_diff.py --count 5000 --scratch <dir>

Exit 1 on any difference.
"""
import argparse
import json
import os
from pathlib import Path
import random
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import outcome, pair  # noqa: E402
import skill_usage as su  # noqa: E402

FUNCS = {name: pair(su, name) for name in
         ('record_read', 'record_outcome', 'report', 'archive_suggestions', '_load', '_save')}
DAY = 86400
SEEDS = [
    None, b'', b'{not json', b'[]', b'{"jobs": []}', b'{"jobs": {}}', b'{"other": 1}', b'\xff\xfe',
    b'\xef\xbb\xbf{"jobs": {}}', b'{"jobs": {}, "extra": [1, 2]}  \r\n',
    b'{"jobs": {"j1": {"skills": ["debugging"], "ok": true, "at": 10}, "j2": {"skills": ["debugging"], "ok": false, "at": 20.5}}}',
    b'{"jobs": {"j1": {"at": 5}}}', b'{"jobs": {"j1": {"skills": "debugging", "ok": null, "at": 3}}}',
    b'{"jobs": {"j1": {"skills": {"a": 1}, "at": 3}}}', b'{"jobs": {"j1": [1, 2]}}', b'{"jobs": {"j1": 7}}',
    b'{"jobs": {"j1": {"skills": ["s"], "at": "late"}}}', b'{"jobs": {"j1": {"skills": ["s"], "at": "a"}, "j2": {"skills": [], "at": 1}}}',
    b'{"jobs": {"j1": {"skills": ["s"], "at": null}}}', b'{"jobs": {"j1": {"skills": ["s"], "at": true, "ok": 1}}}',
    b'{"jobs": {"j1": {"skills": ["s", 5, null, ["x"]], "at": 100000000000000000000000000001}}}',
    b'{"jobs": {"j1": {"skills": [1e400], "at": -1e-7}, "\\u00e9t\\u00e9": {"skills": ["\\ud800"], "at": 2}}}',
    b'{"jobs": {"\\ud83d\\ude00": {"skills": ["\\u00fc"], "at": 1.0}, "\\udc80": {"skills": [], "at": 0}}}',
    b'{"jobs": {"a": {"skills": ["s"], "at": 1}, "a": {"skills": ["t"], "at": 2}}}',
    b'{"jobs": {"j1": {"skills": ["x"], "at": 9007199254740993}, "j2": {"skills": ["x"], "at": 9007199254740992.0}}}',
    b'[' * 20000 + b']' * 20000,
]
JOBS = ['j1', 'j2', 'j3', 'job-é', 'é', 5, 2.5, None, True, ('t', 1), 'J1', '']
SKILLS = ['debugging', 'rust-cli', 'clustering', 's', 'x', 'ü', '\U0001f600', 'Debugging', '', 5, 1.0, True, None,
          ['x'], ('t',), {'k': 1}]
NOWS = [1, 10, 13, 100 * DAY, 100 * DAY - 40 * DAY, 2.5, 1e9, 1.7e9 + 0.25, 10 ** 20, -5, True, 'now', 1e16]


def snapshot(path):
    if not path.exists():
        return None
    return (path.read_bytes(), oct(path.stat().st_mode & 0o777))


def norm(result):
    """TypeErrors from comparisons are compared by type (the message names timsort's pair)."""
    if result[0] == 'raise' and result[1] == 'TypeError' and 'not supported between' in result[2]:
        return ('raise', 'TypeError', '<comparison>')
    return result


def operation(rng):
    r = rng.random()
    now = rng.choice(NOWS) if rng.random() < 0.3 else rng.randrange(1, 200 * DAY)
    if r < 0.4:
        return 'record_read', (rng.choice(JOBS) if rng.random() < 0.3 else f'j{rng.randrange(40)}',
                               rng.choice(SKILLS[:6]) if rng.random() < 0.8 else rng.choice(SKILLS)), {'now': now}
    if r < 0.7:
        ok = rng.choice([True, False, 1, 0, None, 'yes', '', [], [0], 2.0])
        return 'record_outcome', (rng.choice(JOBS) if rng.random() < 0.3 else f'j{rng.randrange(40)}', ok), {'now': now}
    if r < 0.8:
        skills = rng.choice([(), ['clustering'], ('debugging', 'never'), 'ab', {'zz': 1}, ['a', 'a'], [5, 'x'],
                             {'one'}, [['unhashable']], 7])
        return 'report', (), {'skills': skills}
    if r < 0.93:
        skills = rng.choice([(), ['unused', 'good-skill'], ['zz'], 'ab', [5, 6], [5, 'x']])
        return 'archive_suggestions', (), {'skills': skills, 'now': now,
                                           'min_reads': rng.choice([5, 1, 0, 2.5, 100]),
                                           'idle_days': rng.choice([30, 1, 0, 0.5, 365, 10 ** 6])}
    if r < 0.97:
        return '_load', (), {}
    data = rng.choice([{'jobs': {}}, {'jobs': {'a': {'at': 2}, 'b': {'at': 1}}}, {'jobs': []}, {'nojobs': 1},
                       {'jobs': {'a': {'at': 1.5, 'x': [1, None]}, 'b': {}}}])
    return '_save', (data,), {}


def call(name, function, path, args, kwargs):
    if name in ('_load',):
        return outcome(function, path)
    if name == '_save':
        return outcome(function, path, *args)
    if name in ('report', 'archive_suggestions'):
        return outcome(function, path, *args, **kwargs)
    return outcome(function, *args, path, **kwargs)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--count', type=int, default=5000)
    parser.add_argument('--seed', type=int, default=20261026)
    parser.add_argument('--scratch', required=True)
    parser.add_argument('--json')
    args = parser.parse_args()
    rng = random.Random(args.seed)
    scratch = Path(args.scratch)
    failures, operations, bridge_errors, outcomes = [], 0, 0, {}
    for index in range(args.count):
        case = scratch / 'usage' / str(index % 32)
        shutil.rmtree(case, ignore_errors=True)
        paths = {side: case / side / 'state' / 'usage.json' for side in ('py', 'rs')}
        seed = rng.choice(SEEDS)
        if seed is not None:
            for path in paths.values():
                path.parent.mkdir(parents=True)
                path.write_bytes(seed)
        length = rng.choice([1, 3, 10, 30, 60]) if rng.random() < 0.97 else rng.randrange(500, 560)
        log = []
        for _ in range(length):
            name, op_args, kwargs = operation(rng)
            log.append((name, repr(op_args)[:200], repr(kwargs)[:200]))
            got = {side: call(name, function, paths[side], op_args, kwargs)
                   for side, function in zip(('py', 'rs'), FUNCS[name])}
            operations += 1
            kind = got['py'][0] if got['py'][0] != 'raise' else got['py'][1]
            outcomes[kind] = outcomes.get(kind, 0) + 1
            if 'bridge' in (got['py'][0], got['rs'][0]):
                bridge_errors += 1
            files = {side: snapshot(path) for side, path in paths.items()}
            if norm(got['py']) != norm(got['rs']) or files['py'] != files['rs']:
                failures.append({'case': index, 'seed': repr(seed)[:300], 'ops': log[-5:],
                                 'py': repr(got['py'])[:1500], 'rs': repr(got['rs'])[:1500],
                                 'file_py': repr(files['py'])[:1500], 'file_rs': repr(files['rs'])[:1500]})
                break
        if (index + 1) % 1000 == 0:
            print(f'{index + 1} sequences, {len(failures)} differences', flush=True)
    print(f'skill_usage: {args.count} sequences, {operations} operations, {len(failures)} differences, '
          f'{bridge_errors} bridge errors')
    print('python outcomes:', outcomes)
    if args.json:
        Path(args.json).write_text(json.dumps(failures, indent=1, ensure_ascii=False), encoding='utf-8')
    for failure in failures[:5]:
        print(json.dumps(failure, ensure_ascii=False)[:3000])
    return 1 if failures or bridge_errors else 0


if __name__ == '__main__':
    sys.exit(main())

"""Differential test of developer_skill_learning's file side: Python vs the Rust port.

Each case builds one random learned-skills folder (promoted/, candidates/, archived/, metadata that
is valid, corrupt, not a dict or carries odd dates, symlinks, odd names, a usage.json with reads
and verdicts), copies it twice, and runs one operation on each copy, Python on one and Rust on the
other: promoted() (with EARENDEL_CANDIDATE_SKILLS), promote(), curate(now), usage_report(),
enabled() (developer_settings.path() patched to settings files of every kind), bench_shingles()
(no bench texts; the bundled file next to a patched __file__ in every shape). Compared: the
outcome with the copy's folder written as <base>, and every file left (name, bytes; symlinks as
their target).

    HOME=<scratch>/home EARENDEL_TEST_ISOLATION=1 PYTHONDONTWRITEBYTECODE=1 \\
      EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge \\
      .../python3 -B tests/rust_port/skills/learning_files_diff.py --count 3000 --scratch <dir>

Exit 1 on any difference.
"""
import argparse
import asyncio
import datetime
import json
import os
from pathlib import Path
import random
import shutil
import sys
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import outcome, pair  # noqa: E402
import developer_skill_learning as dsl  # noqa: E402

import learning_diff as gen  # noqa: E402

FUNCS = {name: pair(dsl, name) for name in ('promoted', 'promote', 'curate', 'usage_report', 'enabled', 'bench_shingles',
                                            'after_job', 'drain')}
NAMES = ['alpha', 'beta-two', 'gamma', 'Bad', 'x_y', 'a.b', '.hidden', 'delta-e-f-g-h-i-j']
TODAY = datetime.date.today()
GOOD = {'action': 'create', 'name': 'fresh-one', 'description': 'Programs whose output format the request fixes.',
        'body': ('1. Read the exact output rules first and write them as tests before the parser.\n2. Build, then run '
                 'the program on every example with run_command and compare character by character.\n- Pitfall: decode '
                 'the whole input as UTF-8 first, because a split multi-byte letter becomes two wrong characters.'),
        'why': 'it worked'}
NOW = 1_800_000_000


def day(offset):
    return (TODAY + datetime.timedelta(days=offset)).isoformat()


def meta(rng):
    roll = rng.random()
    if roll < 0.05:
        return rng.choice(['{bad json', '[1, 2]', '"text"', '\udcff'.encode('utf-8', 'surrogatepass').decode('latin-1')])
    m = {'created': rng.choice([day(-rng.randint(0, 90)), '20261001', 'not a date', 7, None, '2026-02-30'])}
    if rng.random() < 0.5:
        m['bench'] = rng.choice([{'date': day(-rng.randint(0, 90))}, {}, None, {'date': None}, [1]])
    m['status'] = rng.choice(['candidate', 'promoted'])
    m['why'] = rng.choice(['w', 'perché ✓'])
    return json.dumps(m, ensure_ascii=rng.random() < 0.5, indent=rng.choice([None, 1]))


def build(rng, base):
    base.mkdir(parents=True, exist_ok=True)
    for kind in ('promoted', 'candidates', 'archived'):
        if rng.random() < 0.8:
            (base / kind).mkdir(parents=True, exist_ok=True)
            for name in rng.sample(NAMES, rng.randint(0, 4)):
                (base / kind / f'{name}.md').write_text(f'description: {name} skill\n\nbody of {name}\n')
                if rng.random() < 0.7:
                    (base / kind / f'{name}.json').write_text(meta(rng))
            if rng.random() < 0.1:
                (base / kind / 'linked.md').symlink_to(base / kind / 'missing.md')
            if rng.random() < 0.1:
                (base / kind / 'folder.md').mkdir()
    if rng.random() < 0.6:
        (base / 'pending').mkdir(exist_ok=True)
        for index in range(rng.randint(0, 3)):
            path = base / 'pending' / f'job-{index}.json'
            roll = rng.random()
            if roll < 0.08:
                path.write_text(rng.choice(['{bad', '[1]', '"x"']))
            else:
                item = {'job': f'job-{index}', 'created': day(-1), 'model': rng.choice(['heavy', 'other', None]),
                        'runtime': 'rust', 'attempts': rng.choice([0, 1, 2, 2, 5, 'x', None]),
                        'digest': gen.text(rng, 30), 'skills_read': rng.choice([[], ['alpha'], ['alpha', 'gamma'], 'alpha']),
                        'request_hashes': rng.choice([[], sorted(dsl._hashed(dsl._shingles(gen.text(rng, 30)))), 'abc'])}
                for key in rng.sample(list(item), 1 if rng.random() < 0.1 else 0):
                    del item[key]
                path.write_text(json.dumps(item, indent=1))
            stamp = 1_700_000_000 + rng.choice([0, 0, 5, 10, 20]) + rng.random() * (rng.random() < 0.5)
            os.utime(path, (stamp, stamp))
    if rng.random() < 0.7:
        jobs = {}
        for index in range(rng.randint(0, 8)):
            jobs[f'j{index}'] = {'skills': rng.sample(NAMES, rng.randint(0, 2)), 'ok': rng.choice([True, False, None]),
                                 'at': NOW - rng.randint(0, 60) * 86400}
        (base / 'usage.json').write_text(json.dumps({'jobs': jobs}))


def snapshot(base):
    out = {}
    if not base.exists():
        return out
    for path in sorted(base.rglob('*')):
        key = str(path.relative_to(base))
        if path.is_symlink():
            out[key] = ('link', os.readlink(path).replace(str(base), '<base>'))
        elif path.is_dir():
            out[key] = ('dir',)
        elif key == 'usage.json':
            # record_read/record_outcome stamp jobs with time.time() (fixtures use ints): compared as '<now>'
            try:
                data = json.loads(path.read_bytes())
                for job in data.get('jobs', {}).values():
                    if isinstance(job, dict) and isinstance(job.get('at'), float):
                        job['at'] = '<now>'
                out[key] = ('usage', json.dumps(data))
            except (ValueError, AttributeError):
                out[key] = ('file', path.read_bytes())
        else:
            out[key] = ('file', path.read_bytes())
    return out


def clean(value, base):
    def plain(o):
        return sorted(o, key=repr) if isinstance(o, (set, frozenset)) else str(o)
    return json.loads(json.dumps(value, default=plain, ensure_ascii=False).replace(str(base), '<base>'))


def run(function, base, op, args, extra):
    env = {dsl.ENV_DIR: str(base), dsl.ENV_SWITCH: extra.get('switch', ''), dsl.ENV_CANDIDATES: extra.get('candidates', '')}
    with mock.patch.dict(os.environ, env):
        if op == 'enabled':
            with mock.patch('developer_settings.path', return_value=base.parent / 'settings.json'):
                result = outcome(function, *args)
        elif op == 'bench_shingles':
            with mock.patch.object(dsl, 'bench_texts', return_value=[]), \
                    mock.patch.object(dsl, '__file__', str(base.parent / 'bundle' / 'developer_skill_learning.py')):
                result = outcome(function, *args)
        elif op == 'drain':
            positional, keywords = args
            result = outcome(lambda: asyncio.run(function(*positional, **keywords)))
        else:
            result = outcome(function, *args)
    return clean(result, base), snapshot(base)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--count', type=int, default=3000)
    parser.add_argument('--seed', type=int, default=26)
    parser.add_argument('--scratch', required=True)
    arguments = parser.parse_args()
    rng = random.Random(arguments.seed)
    scratch = Path(arguments.scratch)
    report = []
    counts, outcomes = {}, {}
    for case in range(arguments.count):
        op = rng.choice(list(FUNCS))
        counts[op] = counts.get(op, 0) + 1
        roots = [scratch / f'case-{side}' for side in ('py', 'rs')]
        for root in roots:
            if root.exists():
                shutil.rmtree(root)
        seed = rng.random()
        extra = {'candidates': rng.choice(['', 'alpha', 'alpha, beta-two', ',,Bad,gamma ', 'zeta']),
                 'switch': rng.choice(['', '', '', '1', ' 0 ', '0', 'no'])}
        settings = rng.choice([None, '{"skill_learning": false}', '{"skill_learning": 0}', '[false]', '{bad',
                               b'\xff', '{"skill_learning": true}', '[' * 50000])
        bundle = rng.choice([None, '["0123456789abcdef", "x"]', '{"k": 1}', '"abc"', '7', '[[1]]', 'nope', b'\xfe'])
        drafts = [gen.draft(rng, gen.text(rng, 20)) if rng.random() < 0.5 else dict(GOOD, name=rng.choice(NAMES + ['fresh-one']))
                  for _ in range(3)]
        failures = [rng.choice([None, None, None, TimeoutError('local_model_timeout'), asyncio.CancelledError(),
                                ValueError('x'), KeyError('k')]) for _ in range(3)]
        idle = rng.choice([True, True, False])
        resident = rng.choice([True, True, False])
        hand = rng.choice([None, {'alpha'}, ['rust-cli']])

        def drain_args():
            answers = list(zip(drafts, failures))

            async def generate(messages):
                draft, failure = answers.pop(0) if answers else (drafts[0], None)
                if failure is not None:
                    raise failure
                return draft
            return ((lambda: idle,), {'generate': generate, 'is_resident': lambda model: resident,
                                      'wait_s': 0.02, 'poll_s': 0.01,
                                      'hand_written': hand})
        history = gen.history(rng)
        if rng.random() < 0.5:
            history = (history if isinstance(history, list) else []) + [{'step': 99, 'phase': 'acceptance', 'ok': True}]
        args = {'drain': drain_args,
                'after_job': (rng.choice(['job-1', 'a/b c', '', 7, 'è' * 90]), {'ok': rng.choice([True, True, False])},
                              history, gen.text(rng, 25), rng.choice(['rust', 3]), rng.choice(['heavy', None]),
                              gen.brief(rng)),
                'promoted': (), 'usage_report': (), 'enabled': (), 'bench_shingles': (),
                'curate': (NOW + rng.choice([0, 86400 * 40]),),
                'promote': (rng.choice(NAMES + ['missing', 3]), rng.choice([0, 1, 2, 'x', 1.5]), rng.choice([0, 1, 2]),
                            rng.choice([1, 4]))}[op]
        results = []
        for root, function in zip(roots, FUNCS[op]):
            base = root / 'learned'
            build(random.Random(seed), base)
            if settings is not None:
                data = settings if isinstance(settings, bytes) else settings.encode()
                (root / 'settings.json').write_bytes(data)
            if bundle is not None:
                (root / 'bundle').mkdir()
                (root / 'bundle' / dsl.BENCH_SHINGLES).write_bytes(bundle if isinstance(bundle, bytes) else bundle.encode())
            results.append(run(function, base, op, args() if callable(args) else args, extra))
        first = results[0][0]
        if op in ('drain', 'after_job') and first[0] == 'ok':
            rows = first[1] if isinstance(first[1], list) else [first[1]]
            for row in rows:
                key = f"{op}:{row.get('outcome')}/{row.get('reason', '')}"[:60]
                outcomes[key] = outcomes.get(key, 0) + 1
        elif op in ('drain', 'after_job'):
            outcomes[f'{op}:{first[0]}'] = outcomes.get(f'{op}:{first[0]}', 0) + 1
        if results[0] != results[1]:
            report.append({'case': case, 'op': op, 'args': repr(args), 'extra': extra,
                           'python': repr(results[0])[:800], 'rust': repr(results[1])[:800]})
    print(json.dumps({'cases': arguments.count, 'ops': counts, 'differences': len(report)}))
    print(json.dumps(dict(sorted(outcomes.items())), ensure_ascii=False))
    for item in report[:10]:
        print(json.dumps(item, ensure_ascii=False))
    return 1 if report else 0


if __name__ == '__main__':
    sys.exit(main())

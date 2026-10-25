"""Differential test of rea_contract (Python) against host/crates/core/src/rea_contract.rs.

Seeds are the real calls the unchanged test modules make (test_rea_contract, test_rea_job),
recorded with their read_fn answers. Each seed then runs unchanged and as random mutations:
keys deleted or added, values replaced by other types, ints moved across bounds and into
floats/bools/huge values, strings given CRLF, astral, non-NFC, control or path characters,
lists shuffled, truncated or duplicated, small limits. Python (an independent copy of the
module, so its internal calls stay Python) and Rust must agree on the result, its key order
and every byte (ZIP payloads included), or on the exception (type; reason for ValueError).

    python3 -B tests/rust_port/rea/contract_diff.py --mutants 12 [--seed 1]
"""
import argparse
import base64
import collections
import copy
import importlib.util
import io
import json
from pathlib import Path
import random
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE.parent), str(ROOT / 'scripts'), str(ROOT / 'tests')]
import bridge  # noqa: E402

FUNCTIONS = ('validate_evidence', 'seed_candidates', 'seed_schema', 'source_citations',
             'semantic_review_projection', 'explanation_schema', 'validate_explanation',
             'explanation_review_schema', 'validate_explanation_review', 'named_explanation_review_schema',
             'validate_named_explanation_review', 'validate_claims', 'export_report', '_inert', '_path', '_json')
LIMITS = ('MAX_RECORD_BYTES', 'MAX_RECORDS_BYTES', 'MAX_ZIP_BYTES')


def reference_module():
    spec = importlib.util.spec_from_file_location('rea_contract_reference', ROOT / 'scripts/rea_contract.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Recorded:
    """A read_fn replaced by its recorded answers (path -> bytes | other value | exception)."""

    def __init__(self, answers):
        self.answers = answers

    def __call__(self, path):
        if path not in self.answers:
            raise KeyError(path)
        answer = self.answers[path]
        if isinstance(answer, BaseException):
            raise answer
        return answer


def capture():
    import rea_contract
    seeds = []
    originals = {name: getattr(rea_contract, name) for name in FUNCTIONS}

    def wrap(name, function):
        def recorder(*args, **kwargs):
            import inspect
            bound = inspect.signature(function).bind(*args, **kwargs)
            bound.apply_defaults()
            params = dict(bound.arguments)
            if name == 'source_citations':
                answers, read = {}, params['read_fn']

                def recording(path):
                    try:
                        value = read(path)
                    except Exception as error:  # noqa: BLE001
                        answers[path] = error
                        raise
                    answers[path] = value
                    return value
                params['read_fn'] = recording
                try:
                    return function(**params)
                finally:
                    seeds.append((name, {**params, 'read_fn': dict(answers)}))
            try:
                seeds.append((name, copy.deepcopy(params)))
            except Exception:  # noqa: BLE001 - uncopyable arguments are not seeds
                pass
            return function(*args, **kwargs)
        return recorder

    for name, function in originals.items():
        setattr(rea_contract, name, wrap(name, function))
    suite = unittest.TestSuite()
    for module in ('test_rea_contract', 'test_rea_job'):
        suite.addTests(unittest.defaultTestLoader.loadTestsFromName(module))
    unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
    for name, function in originals.items():
        setattr(rea_contract, name, function)
    return seeds


STRINGS = ['', 'x', 'é', 'é', '🪐', '\r\n', ' ', '\x00', 'ﬃ', 'ß', 'a/../b', '/abs', 'a:b', 'a\\b',
           'source', 'graph', 'observed', 'inferred', 'source-range', 'ev_' + 'a' * 64, 'f' * 64, 'c1', 's1',
           'src/note.js', 'x' * 600, '<b>*[x](y)*</b>', '`', 'NaN']


def pool_of(value, pool):
    if isinstance(value, str):
        pool.add(value)
    elif isinstance(value, dict):
        for k, v in value.items():
            pool.add(k)
            pool_of(v, pool)
    elif isinstance(value, list):
        for v in value:
            pool_of(v, pool)


def leaf(rng, pool):
    choice = rng.randrange(12)
    if choice == 0:
        return None
    if choice == 1:
        return rng.choice([True, False])
    if choice == 2:
        return rng.choice([0, 1, -1, 2, 3, 10 ** 30, -10 ** 30, 2 ** 53 + 1])
    if choice == 3:
        return rng.choice([0.0, 1.0, 1.5, -0.0, 1e16, 2.0])
    if choice == 4:
        return []
    if choice == 5:
        return {}
    if choice in (6, 7, 8):
        return rng.choice(sorted(pool)) if pool else 'x'
    return rng.choice(STRINGS)


def mutate_value(value, rng, pool):
    if isinstance(value, bool) or value is None:
        return leaf(rng, pool)
    if isinstance(value, int):
        return rng.choice([value - 1, value + 1, 0, -value, float(value), True, 10 ** 30, value * 2, leaf(rng, pool)])
    if isinstance(value, float):
        return rng.choice([int(value) if value == int(value) else value, value + 0.5, leaf(rng, pool)])
    if isinstance(value, str):
        options = [value + rng.choice(STRINGS), rng.choice(STRINGS) + value, value[:len(value) // 2],
                   value.replace('\n', '\r\n'), value.upper(), leaf(rng, pool), '']
        return rng.choice(options)
    if isinstance(value, list):
        value = list(value)
        op = rng.randrange(6)
        if op == 0 and value:
            del value[rng.randrange(len(value))]
        elif op == 1 and value:
            value.append(copy.deepcopy(rng.choice(value)))
        elif op == 2:
            rng.shuffle(value)
        elif op == 3:
            value.append(leaf(rng, pool))
        elif op == 4 and value:
            return value[:1]
        else:
            return leaf(rng, pool)
        return value
    if isinstance(value, dict):
        value = dict(value)
        op = rng.randrange(5)
        if op == 0 and value:
            del value[rng.choice(list(value))]
        elif op == 1:
            value[rng.choice(sorted(pool) or ['x'])] = leaf(rng, pool)
        elif op == 2 and value:
            key = rng.choice(list(value))
            value[key] = leaf(rng, pool)
        elif op == 3:
            items = list(value.items())
            rng.shuffle(items)
            return dict(items)
        else:
            return leaf(rng, pool)
        return value
    return value


def paths(value, prefix=()):
    yield prefix
    if isinstance(value, dict):
        for k, v in value.items():
            yield from paths(v, prefix + (k,))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from paths(v, prefix + (i,))


def mutate(params, rng, pool):
    params = copy.deepcopy(params)
    names = [k for k in params if k != 'read_fn'] or list(params)
    for _ in range(rng.choice([1, 1, 1, 2, 3])):
        name = rng.choice(names)
        if name == 'read_fn':
            continue
        if params[name] is None and name in ('range_provenance', 'review_sources', 'view', 'raw_records'):
            if name == 'range_provenance':
                params[name] = rng.choice([{}, {'x': 1}, []])
            continue
        candidates = list(paths(params[name]))
        target = rng.choice(candidates)
        if not target:
            params[name] = mutate_value(params[name], rng, pool)
            continue
        parent = params[name]
        for key in target[:-1]:
            parent = parent[key]
        try:
            parent[target[-1]] = mutate_value(parent[target[-1]], rng, pool)
        except TypeError:
            pass
    if 'read_fn' in params and rng.random() < 0.15 and params['read_fn']:
        path = rng.choice(list(params['read_fn']))
        params['read_fn'][path] = rng.choice([params['read_fn'][path] + b'x', 'text', OSError('unit read'),
                                             b'\xff\xfe', params['read_fn'][path].replace(b'\n', b'\r\n')])
    return params


def outcome(call):
    try:
        return ('ok', normal(call()))
    except UnicodeError:
        return ('raise', 'UnicodeError', '')
    except ValueError as error:
        return ('raise', 'ValueError', str(error))
    except (KeyError, IndexError, TypeError, AttributeError, RecursionError, OSError) as error:
        return ('raise', type(error).__name__ if not isinstance(error, OSError) else 'OSError', '')


def normal(value):
    if isinstance(value, bytes):
        return {'__bytes__': base64.b64encode(value).decode()}
    if isinstance(value, dict):
        return [[k, normal(v)] for k, v in value.items()]
    if isinstance(value, (list, tuple)):
        return [normal(v) for v in value]
    return value


def rust_call(name, params, limits, spec):
    import rea_contract  # the shim-installed proxies
    function = getattr(rea_contract, name)
    params = dict(params)
    if 'read_fn' in params:
        params['read_fn'] = Recorded(params['read_fn'])
    for key, value in limits.items():
        setattr(rea_contract, key, value)
    return function(**params)


def python_call(module, name, params, limits):
    params = dict(params)
    if 'read_fn' in params:
        params['read_fn'] = Recorded(params['read_fn'])
    for key, value in limits.items():
        setattr(module, key, value)
    return getattr(module, name)(**params)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--mutants', type=int, default=12)
    parser.add_argument('--seed', type=int, default=1)
    args = parser.parse_args()
    seeds = capture()
    reference = reference_module()
    import shim
    shim.install(['rea_contract'])
    rng = random.Random(args.seed)
    pool = set(STRINGS)
    for _, params in seeds:
        pool_of({k: v for k, v in params.items() if k != 'read_fn'}, pool)
    pool = {p for p in pool if len(p) < 200}
    defaults = {key: getattr(reference, key) for key in LIMITS}
    counts, differences, kinds = collections.Counter(), [], collections.Counter()
    weight = {'export_report': 10, 'semantic_review_projection': 5, 'source_citations': 3, 'seed_candidates': 5}
    for name, params in seeds:
        for index in range(args.mutants * weight.get(name, 1) + 1):
            case = params if index == 0 else mutate(params, rng, pool)
            limits = dict(defaults)
            if index and rng.random() < 0.05:
                limits[rng.choice(LIMITS)] = rng.choice([100, 4000, 30000])
            expected = outcome(lambda: python_call(reference, name, copy.deepcopy(case), limits))
            actual = outcome(lambda: rust_call(name, copy.deepcopy(case), limits, None))
            counts[name] += 1
            kinds[expected[0] if expected[0] == 'ok' else expected[1] + ':' + expected[2]] += 1
            if expected != actual:
                differences.append((name, case, expected, actual))
    for name in sorted(counts):
        print(f'{counts[name]:8d}  {name}')
    for kind, n in kinds.most_common(25):
        print(f'{n:8d}  outcome {kind}')
    for name, case, expected, actual in differences[:15]:
        print('DIFF', name, repr(case)[:600], '\n  python:', repr(expected)[:500], '\n  rust:  ', repr(actual)[:500])
    print(f'{sum(counts.values())} cases, {len(differences)} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())

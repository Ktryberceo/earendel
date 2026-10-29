"""Differential: runtime_diagnostics in Python vs Rust (host/crates/host/src/runtime_diagnostics.rs).

    EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge HOME=<scratch>/home \\
        <app python3.12> -B tests/rust_port/runtime_diagnostics_diff.py [--sequences N] [--values N]

1. `clean` and `clean_job_progress` on fuzzed values (every allowlisted key, wrong types, NaN/inf,
   bounds, huge ints, Unicode digits in versions, non-str keys, tuples, bytes). clean_job_progress
   is compared as a dict plus the order of its non-age keys: Python orders the three age keys by
   set iteration (string hashing, random per process).
2. Event store sequences: the same random emits, clock jumps, prunes, reads, external corruption
   (garbage, oversized and partial lines, NaN, extra keys, a file larger than max_bytes) on a
   Python Store and a Rust Store side by side; after every step `events.jsonl` bytes, return
   values, `errors`, `read()` and, now and then, the export ZIP (bytes, entry times pinned) must be
   identical.
Prints the number of cases and differences; exits 1 on any difference.
"""
import argparse
import importlib.util
import json
import math
from pathlib import Path
import random
import shutil
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'scripts'))
import bridge  # noqa: E402
import runtime_diagnostics as d  # noqa: E402

_spec = importlib.util.spec_from_file_location('rust_port_spec_runtime_diagnostics', HERE / 'specs' / 'runtime_diagnostics.py')
spec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(spec)
codec = spec.codec

KEYS = sorted(set(d.ENUMS) | d.BOOLS | d.NUMBERS | d.IDS | d.VERSIONS | {'build', 'prompt', 'path', 'secret', 'rounds'}
              | set(d.JOB_COUNTS) | d.JOB_AGES)


def fuzz_value(rng, key):
    choice = rng.randrange(16)
    if choice == 0 and key in d.ENUMS:
        return rng.choice(sorted(d.ENUMS[key]))
    if choice == 1:
        return rng.choice([True, False, None])
    if choice == 2:
        return rng.choice([0, 1, -1, 12, 13, 3600000, 3600001, 64 * 1024 * 1024, 10 ** 18, 10 ** 18 + 1, 10 ** 30, -10 ** 30])
    if choice == 3:
        return rng.choice([0.0, -0.0, 0.5, 1e18, 1e18 * 1.0000001, float('nan'), float('inf'), -float('inf'), 1e-300, 199999.9])
    if choice == 4:
        return ''.join(rng.choice('0123456789abcdef') for _ in range(rng.choice([31, 32, 33, 64])))
    if choice == 5:
        return rng.choice(['1.2', '1.2.3.4', '1.2.3.4.5', '12345.1', '١.٢', '1.٢٣', '1', '0.2.23', ' 1.2', '1.2\n'])
    if choice == 6:
        return rng.choice(['/Users/private', 'Caffè', '\u0000', 'PRIVATE \U0001f600', ''])
    if choice == 7:
        return [1, 'x']
    if choice == 8:
        return {'nested': 1}
    if choice == 9:
        return (1, 2)
    if choice == 10:
        return b'bytes'
    if choice == 11 and key in d.ENUMS:
        return rng.choice(sorted(d.ENUMS[key])).upper()
    return rng.choice([rng.randrange(0, 100), rng.random() * 1000, 'other', 'request', 'generation'])


def fuzz_event(rng, size=None):
    event = {}
    for _ in range(size if size is not None else rng.randrange(0, 9)):
        key = rng.choice(KEYS)
        event[key] = fuzz_value(rng, key)
    if rng.random() < 0.1:
        event[7] = 'non-str key'
    return event


def text(value):
    return json.dumps(value, sort_keys=False, default=repr)


def rust(name, params):
    return spec.host.result(bridge.shared().call('runtime_diagnostics.' + name, params, {}))


def compare_values(rng, count, report):
    cases = diffs = 0
    for _ in range(count):
        event = fuzz_event(rng)
        if rng.random() < 0.5:
            event.setdefault('phase', rng.choice(['generation', 'check', 'PRIVATE', 3]))
        cases += 2
        expected = d.clean(event)
        got = rust('clean', {'event': codec.encode(event)})
        if text(list(expected.items())) != text(list(got.items())):
            diffs += 1
            report('clean', event, expected, got)
        expected = d.clean_job_progress(event)
        got = rust('clean_job_progress', {'value': codec.encode(event)})
        order = lambda m: [k for k in m if k not in d.JOB_AGES]  # noqa: E731
        if text(sorted(expected.items(), key=str)) != text(sorted(got.items(), key=str)) or order(expected) != order(got):
            diffs += 1
            report('clean_job_progress', event, expected, got)
    return cases, diffs


def corrupt(rng, path, now):
    kind = rng.randrange(7)
    line = {0: b'not JSON\n',
            1: b'x' * rng.choice([4095, 4096, 4097, 5000, 9000]) + b'\n',
            2: (json.dumps({'event': 'request', 'timestamp': now, 'prompt': 'PRIVATE', 'request_id': 'a' * 32}) + '\n').encode(),
            3: (json.dumps({'event': 'step', 'timestamp': float('nan')}) + '\n').encode(),
            4: (json.dumps({'event': 'step', 'timestamp': now - rng.choice([0, 10, d.AGE + 5]), 'step': 3}) + '\n').encode(),
            5: b'{"event": "runtime", "timestamp": ' + str(now).encode() + b'}',
            6: b'[1, 2]\n'}[kind]
    with open(path, 'ab') as out:
        out.write(line)


def zip_bytes(store, destination, validation, fixed):
    real = time.time
    time.time = lambda: fixed
    try:
        return Path(store.export(destination, validation)).read_bytes(), None
    except Exception as error:  # noqa: BLE001 - compared by type
        return None, type(error).__name__
    finally:
        time.time = real


def compare_stores(rng, sequences, report, root):
    cases = diffs = zips = 0
    RustStore = spec._store_class()
    for sequence in range(sequences):
        base = Path(tempfile.mkdtemp(dir=root))
        now = [200000.0 + rng.random()]
        clock = lambda: now[0]  # noqa: E731
        max_bytes = rng.choice([512, 1024, 4096, 20000])
        py = d.Store(base / 'py', max_bytes=max_bytes, clock=clock)
        rs = RustStore(base / 'rs', max_bytes, d.AGE, clock)
        rs.zip_time = py_time = 1_800_000_000.0 + sequence
        for step in range(rng.randrange(5, 60)):
            op = rng.random()
            label = None
            if op < 0.6:
                event = fuzz_event(rng)
                if rng.random() < 0.8:
                    event['event'] = rng.choice(sorted(d.EVENTS))
                if rng.random() < 0.5:
                    event['request_id'] = rng.choice(['a' * 32, 'b' * 32, 'c' * 32])
                if event.get('event') == 'terminal' and rng.random() < 0.8:
                    event['outcome'] = rng.choice(sorted(d.ENUMS['outcome']))
                label = ('emit', event)
                outcome = (py.emit(event), rs.emit(event))
            elif op < 0.7:
                now[0] += rng.choice([0.1, 30, 61, d.AGE / 2, d.AGE + 1])
                continue
            elif op < 0.78:
                label = ('prune',)
                outcome = (py.prune(), rs.prune())
            elif op < 0.88:
                for store in (py, rs):
                    if store.directory.exists():
                        state = random.getstate()
                        random.seed(step)
                        corrupt(random.Random(step * 7 + sequence), store.directory / 'events.jsonl', now[0])
                        random.setstate(state)
                continue
            elif op < 0.95:
                label = ('read',)
                outcome = (text(py.read()), text(rs.read()))
            else:
                validation = rng.choice([None, 'a' * 32, 'b' * 32, 'B' * 32, ''])
                label = ('export', validation)
                outcome = (zip_bytes(py, base / 'py.zip', validation, py_time),
                           zip_bytes(rs, base / 'rs.zip', validation, py_time))
                zips += outcome[0][0] is not None
            cases += 1
            files = [(s.directory / 'events.jsonl').read_bytes() if (s.directory / 'events.jsonl').exists() else None
                     for s in (py, rs)]
            if outcome[0] != outcome[1] or files[0] != files[1] or py.errors != rs.errors:
                diffs += 1
                report('store', label, (outcome[0], files[0], py.errors), (outcome[1], files[1], rs.errors))
        shutil.rmtree(base)
    return cases, diffs, zips


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--sequences', type=int, default=300)
    parser.add_argument('--values', type=int, default=20000)
    parser.add_argument('--seed', type=int, default=1)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    shown = [0]

    def report(kind, case, expected, got):
        if shown[0] < 10:
            shown[0] += 1
            print('DIFF', kind, repr(case)[:300], '\n  python:', repr(expected)[:400], '\n  rust:  ', repr(got)[:400])

    root = Path(tempfile.mkdtemp(prefix='earendel-diag-diff-'))
    try:
        values = compare_values(rng, args.values, report)
        stores = compare_stores(rng, args.sequences, report, root)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print(f'values: {values[0]} cases, {values[1]} differences')
    print(f'store steps: {stores[0]} cases ({stores[2]} identical ZIP archives compared), {stores[1]} differences ({sys.version.split()[0]})')
    return 1 if values[1] or stores[1] else 0


if __name__ == '__main__':
    sys.exit(main())

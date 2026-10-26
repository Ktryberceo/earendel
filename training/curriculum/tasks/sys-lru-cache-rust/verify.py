"""Verifier for sys-lru-cache-rust: builds main.rs, replays generated command streams jailed and
compares every output line with the verifier's own LRU simulation (an OrderedDict)."""
import random
import sys
import time
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'bench' / 'tools'))
import verify_lib as v  # noqa: E402


def simulate(capacity, lines):
    cache, out = OrderedDict(), []
    hits = misses = evictions = 0
    for number, line in enumerate(lines, 1):
        words = line.split()
        if not words:
            continue
        if words[0] == 'SET' and len(words) == 3:
            key, value = words[1], words[2]
            if key in cache:
                cache[key] = value
                cache.move_to_end(key)
            else:
                if len(cache) == capacity:
                    old, _ = cache.popitem(last=False)
                    evictions += 1
                    out.append(f'EVICT {old}')
                cache[key] = value
        elif words[0] == 'GET' and len(words) == 2:
            if words[1] in cache:
                hits += 1
                cache.move_to_end(words[1])
                out.append(cache[words[1]])
            else:
                misses += 1
                out.append('MISS')
        elif words[0] == 'DEL' and len(words) == 2:
            out.append('OK' if cache.pop(words[1], None) is not None else 'MISS')
        elif words == ['STATS']:
            out.append(f'size {len(cache)} hits {hits} misses {misses} evictions {evictions}')
        else:
            out.append(f'ERR {number}')
    return '\n'.join(out)


def stream(rng, count, keys, malformed=0.0):
    lines = []
    for _ in range(count):
        roll = rng.random()
        key = f'k{rng.randrange(keys)}'
        if roll < malformed:
            lines.append(rng.choice(['', 'GET', f'SET {key}', f'get {key}', 'STATS now', f'DEL {key} x',
                                     f'PUT {key} 1', f'SET {key} 1 2']))
        elif roll < 0.45:
            lines.append(f'SET {key} v{rng.randrange(10 ** 6)}')
        elif roll < 0.88:
            lines.append(f'GET {key}')
        elif roll < 0.98:
            lines.append(f'DEL {key}')
        else:
            lines.append('STATS')
    return lines


def main():
    project, keep = v.arguments()
    work = v.workdir('sys-lru')
    src = v.copy_project(project, work / 'src', ('.rs',))
    verdict = v.Verdict(keep)
    if not (src / 'main.rs').is_file():
        verdict.fail('there is no main.rs in the delivered project')
        verdict.finish('nothing to build')
    binary = v.build_rust(src, work, verdict)
    cases = 0

    def expect(capacity, lines, label, timeout=20):
        nonlocal cases
        cases += 1
        stdin = ('\n'.join(lines) + '\n').encode()
        started = time.monotonic()
        result = v.run([str(binary), str(capacity)], work, stdin=stdin, exec_allow=[binary], timeout=timeout)
        elapsed = time.monotonic() - started
        if result.timed_out:
            verdict.fail(f'{label}: {len(lines)} commands with capacity {capacity} did not finish within '
                         f'{timeout} s (operations are not O(1))')
            return
        if result.code != 0:
            verdict.fail(f'{label}: exited with code {result.code} ({result.tail(160)})')
            return
        expected = simulate(capacity, lines)
        actual = v.normalize(result.text)
        if actual != expected:
            verdict.save(f'case-{cases}-capacity-{capacity}.txt', stdin)
            verdict.fail(f'{label} (capacity {capacity}): ' + v.first_difference(actual, expected))
        return elapsed

    def expect_usage_error(args, label):
        nonlocal cases
        cases += 1
        result = v.run([str(binary), *args], work, stdin=b'SET a 1\nGET a\n', exec_allow=[binary], timeout=10)
        if result.timed_out:
            verdict.fail(f'{label}: the program hung')
        elif result.code != 2:
            verdict.fail(f'{label}: exit code {result.code}, expected 2 (stdout {result.text[:60]!r})')
        elif not result.stderr.strip():
            verdict.fail(f'{label}: exit code 2 but no message on stderr')

    example = ['SET a 1', 'SET b 2', 'GET a', 'SET c 3', 'GET b', 'STATS', 'PUT x']
    expect(2, example, 'the example from the request')
    expect(1, ['SET a 1', 'GET a', 'SET b 2', 'GET a', 'GET b', 'STATS'], 'capacity 1')
    expect(2, ['SET a 1', 'SET b 2', 'SET a 9', 'SET c 3', 'GET a', 'GET b', 'STATS'],
           'SET on an existing key makes it most recently used')
    expect(2, ['SET a 1', 'SET b 2', 'GET a', 'GET a', 'SET c 3', 'GET b'], 'GET makes a key most recently used')
    expect(2, ['SET a 1', 'SET b 2', 'DEL a', 'DEL a', 'SET c 3', 'SET d 4', 'STATS'],
           'DEL frees a slot and reports a missing key')
    expect(3, ['SET a 1', 'SET b 2', 'SET c 3', 'DEL b', 'GET a', 'SET d 4', 'SET e 5', 'STATS'],
           'DEL in the middle of the order')
    expect(2, ['', 'GET', 'SET a', 'set a 1', 'STATS now', 'DEL a b', 'FLUSH', '', 'SET a 1 2', 'GET a', 'STATS'],
           'malformed commands and empty lines')
    expect(5, [], 'empty input')

    rng = random.Random(1026)
    for index in range(60):
        capacity = rng.choice([1, 2, 3, 4, 8])
        lines = stream(rng, rng.randint(20, 300), rng.choice([3, 6, 12, 30]), malformed=0.03)
        expect(capacity, lines, f'generated stream {index + 1}')

    expect_usage_error([], 'no capacity argument')
    expect_usage_error(['0'], 'capacity 0')
    expect_usage_error(['-3'], 'a negative capacity')
    expect_usage_error(['ten'], 'a non-numeric capacity')

    # Long streams: many evictions with a small cache, then a large cache where an O(n) structure
    # would take minutes.
    long_rng = random.Random(42)
    expect(64, stream(long_rng, 200_000, 400), '200 000 commands', timeout=30)
    elapsed = expect(100_000, stream(long_rng, 300_000, 160_000), '300 000 commands', timeout=30)
    verdict.finish(f'{cases} cases: example, recency and eviction edges, malformed commands, 60 generated '
                   f'streams, capacity errors, 200 000 and 300 000 command streams'
                   + (f' (largest in {elapsed:.1f} s)' if elapsed else ''))


if __name__ == '__main__':
    main()

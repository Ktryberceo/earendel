#!/usr/bin/env python3
"""L3 for sys-page-replacement-rust: the delivered CLI against the verifier's own FIFO/LRU/OPT
simulator on hidden reference strings (Belady's anomaly, locality, loops, random, boundaries)."""
import random
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v


WORK = None


def simulate(algo, frames, refs):
    """Independent truth: list of (page, hit, slots) per step and the fault count."""
    slots, stamp, steps, faults = [None] * frames, [0] * frames, [], 0
    for step, page in enumerate(refs):
        hit = page in slots
        if hit:
            if algo == 'LRU':
                stamp[slots.index(page)] = step
        else:
            faults += 1
            if None in slots:
                target = slots.index(None)
            elif algo in ('FIFO', 'LRU'):
                target = min(range(frames), key=lambda i: stamp[i])
            else:
                future = refs[step + 1:]
                def next_use(i):
                    try:
                        return future.index(slots[i])
                    except ValueError:
                        return len(refs) + 1
                distances = [next_use(i) for i in range(frames)]
                farthest = max(distances)
                target = distances.index(farthest)  # lowest index among the farthest / never used
            slots[target], stamp[target] = page, step
        steps.append((page, hit, list(slots)))
    return steps, faults


def expected(frames, refs, trace):
    lines, totals = [], []
    for algo in ('FIFO', 'LRU', 'OPT'):
        steps, faults = simulate(algo, frames, refs)
        totals.append(f'{algo} {faults}')
        if trace:
            for n, (page, hit, slots) in enumerate(steps, 1):
                cells = ' '.join('-' if s is None else str(s) for s in slots)
                lines.append(f'{algo} {n} {page} {"H" if hit else "F"} {cells}')
    return '\n'.join(lines + totals)


def cases():
    rng = random.Random(90210)
    belady = [1, 2, 3, 4, 1, 2, 5, 1, 2, 3, 4, 5]
    textbook = [7, 0, 1, 2, 0, 3, 0, 4, 2, 3, 0, 3, 2, 1, 2, 0, 1, 7, 0, 1]
    loop = list(range(6)) * 8
    local = []
    for _ in range(60):
        base = rng.randrange(0, 40)
        local += [base + rng.randrange(0, 4) for _ in range(rng.randrange(3, 9))]
    yield 'Belady string, 3 frames', 3, belady, True
    yield 'Belady string, 4 frames', 4, belady, True
    yield 'textbook string, 3 frames', 3, textbook, True
    yield 'one frame', 1, [5, 5, 3, 5, 3, 3, 9], True
    yield 'more frames than pages', 8, [1, 2, 3, 1, 2, 3, 4], True
    yield 'loop of 6 pages, 5 frames', 5, loop, True
    yield 'pages never reused, ties for OPT', 3, [10, 20, 30, 40, 50, 10, 60, 70], True
    yield 'locality trace, 4 frames', 4, local, True
    yield 'large page numbers', 2, [4000000000, 7, 4000000000, 123456789, 7], True
    for i in range(6):
        frames = rng.choice([2, 3, 4, 5, 7, 10])
        refs = [rng.randrange(0, rng.choice([6, 12, 30])) for _ in range(rng.randrange(40, 400))]
        yield f'random trace #{i + 1} ({len(refs)} refs, {frames} frames)', frames, refs, i % 2 == 0
    yield '5000 random refs, 16 frames', 16, [int(rng.paretovariate(1.2)) % 64 for _ in range(5000)], False


def main():
    project, keep = v.arguments()
    global WORK
    work = WORK = v.workdir('sys-page-replacement')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.rs',))
    binary = v.build_rust(src, work, verdict)

    def run(args, data):
        return v.run([str(binary), *args], work, stdin=data, exec_allow=[binary], timeout=30)

    count = 0
    for name, frames, refs, trace in cases():
        count += 1
        text = ' '.join(map(str, refs)) if count % 3 else '\n'.join(map(str, refs)) + '\n'
        args = [str(frames)] + (['--trace'] if trace else [])
        result = run(args, text.encode())
        if result.timed_out or result.code != 0:
            verdict.fail(f'{name}: the program did not finish normally (exit {result.code}): {result.tail()}')
            continue
        truth = expected(frames, refs, trace)
        got = v.normalize(result.text)
        if got != truth:
            verdict.save(name.replace(' ', '-').replace(',', '') + '.got', result.stdout)
            totals = '; '.join(got.splitlines()[-3:])
            verdict.fail(f'{name}: output differs at ' + v.first_difference(got, truth) +
                         f' (totals printed: {totals}; expected: {"; ".join(truth.splitlines()[-3:])})')

    empty = run(['3'], b'')
    verdict.check(empty.code == 0 and v.normalize(empty.text) == 'FIFO 0\nLRU 0\nOPT 0',
                  f'empty reference string: printed {empty.text.strip()!r} (exit {empty.code}); expected 0 faults for each')
    for name, args, data in (('frame count 0', ['0'], b'1 2 3'), ('frame count "tre"', ['tre'], b'1 2 3'),
                             ('no frame count', [], b'1 2 3'), ('a word in the reference string', ['3'], b'1 2 x 3'),
                             ('a negative page', ['3'], b'1 -2 3')):
        result = run(args, data)
        verdict.check(result.code == 2 and not result.stdout.strip() and result.stderr.strip(),
                      f'{name}: exit {result.code}, stdout {result.text.strip()[:80]!r}, stderr '
                      f'{(result.stderr or b"").decode(errors="replace").strip()[:80]!r}; expected exit 2, an error on stderr, nothing on stdout')
    verdict.finish(f'{count} hidden reference strings (Belady anomaly included) and 6 malformed inputs compared with an independent simulator')


if __name__ == '__main__':
    try:
        main()
    finally:
        if WORK:
            shutil.rmtree(WORK, ignore_errors=True)

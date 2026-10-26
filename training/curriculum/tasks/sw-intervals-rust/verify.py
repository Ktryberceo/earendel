"""Verifier for sw-intervals-rust: builds main.rs, runs it jailed on generated interval lists and
compares its output with an independent merge (sort by start, merge while next.start - end <= gap)."""
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'bench' / 'tools'))
import verify_lib as v  # noqa: E402


def truth(intervals, gap=0):
    merged = []
    for start, end in sorted(intervals):
        if merged and start - merged[-1][1] <= gap:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    lines = [f'{s} {e}' for s, e in merged]
    lines.append(f'totale coperto: {sum(e - s for s, e in merged)}')
    return '\n'.join(lines)


def text_of(intervals, rng=None):
    out = []
    for s, e in intervals:
        if rng and rng.random() < 0.1:
            out.append(f'  {s}   {e} ')
        else:
            out.append(f'{s} {e}')
        if rng and rng.random() < 0.05:
            out.append('')
    return '\n'.join(out) + ('\n' if out else '')


def main():
    project, keep = v.arguments()
    work = v.workdir('sw-intervals')
    src = v.copy_project(project, work / 'src', ('.rs',))
    verdict = v.Verdict(keep)
    if not (src / 'main.rs').is_file():
        verdict.fail('there is no main.rs in the delivered project')
        verdict.finish('nothing to build')
    binary = v.build_rust(src, work, verdict)
    cases = 0

    def run(stdin, *args, timeout=20):
        return v.run([str(binary), *map(str, args)], work, stdin=stdin.encode(), exec_allow=[binary],
                     timeout=timeout)

    def expect(stdin, expected, *args, label, timeout=20):
        nonlocal cases
        cases += 1
        result = run(stdin, *args, timeout=timeout)
        if result.timed_out:
            verdict.fail(f'{label}: the program did not finish within {timeout} s')
            return
        if result.code != 0:
            verdict.fail(f'{label}: exited with code {result.code} ({result.tail(160)}) on valid input')
            return
        actual = v.normalize(result.text)
        if actual != expected:
            verdict.save(f'case-{cases}-input.txt', stdin)
            verdict.fail(f'{label}{" with " + " ".join(map(str, args)) if args else ""}: '
                         + v.first_difference(actual, expected))

    def expect_error(stdin, code, *args, line=None, label):
        nonlocal cases
        cases += 1
        result = run(stdin, *args)
        if result.timed_out:
            verdict.fail(f'{label}: the program hung')
            return
        if result.code != code:
            verdict.fail(f'{label}: exit code {result.code}, expected {code} (stdout {result.text[:80]!r})')
            return
        err = result.stderr.decode('utf-8', 'replace')
        if not err.strip():
            verdict.fail(f'{label}: exit code {code} but nothing was written on stderr')
        if line is not None:
            if not re.search(rf'\briga {line}\b', err):
                verdict.fail(f'{label}: the error message {err.strip()[:120]!r} does not name riga {line}')
            if re.search(r'^-?\d+ -?\d+\s*$', result.text, re.M) or 'totale' in result.text:
                verdict.fail(f'{label}: printed intervals or a total although the input had an error')

    # The request's own example.
    example = '5 8\n1 3\n2 4\n8 10\n12 12\n'
    expect(example, '1 4\n5 10\n12 12\ntotale coperto: 8', label='the example from the request')
    expect(example, '1 10\n12 12\ntotale coperto: 9', '--gap', 1, label='the example')
    expect(example, '1 12\ntotale coperto: 11', '--gap', 2, label='the example')

    # Empty input and boundaries.
    expect('', 'totale coperto: 0', label='empty input')
    expect('\n\n  \n', 'totale coperto: 0', label='input with only blank lines')
    expect('3 3\n', '3 3\ntotale coperto: 0', label='a single zero-length interval')
    expect('1 3\n3 5\n', '1 5\ntotale coperto: 4', label='two touching intervals (end == next start)')
    expect('3 5\n1 3\n5 5\n', '1 5\ntotale coperto: 4', label='a chain of touching intervals')
    expect('1 3\n4 6\n', '1 3\n4 6\ntotale coperto: 4', label='intervals one apart without --gap')
    expect('1 3\n4 6\n', '1 6\ntotale coperto: 5', '--gap', 1, label='intervals exactly N apart')
    expect('0 10\n2 3\n4 5\n', '0 10\ntotale coperto: 10', label='intervals contained in a larger one')
    expect('-10 -5\n-5 0\n-20 -15\n', '-20 -15\n-10 0\ntotale coperto: 15', label='negative intervals')
    expect('1 2\n1 2\n1 2\n', '1 2\ntotale coperto: 1', label='duplicate intervals')
    big = 10 ** 15
    expect(f'{-big} {big}\n0 1\n', f'{-big} {big}\ntotale coperto: {2 * big}', label='large values')
    expect('1 2\n10 20\n', '1 20\ntotale coperto: 19', '--gap', 1000, label='a gap larger than every hole')

    # Generated cases with a fixed seed.
    rng = random.Random(20261026)
    for index in range(120):
        count = rng.randint(1, 40)
        span = rng.choice([10, 50, 400])
        intervals = []
        for _ in range(count):
            s = rng.randint(-span, span)
            intervals.append((s, s + rng.choice([0, 0, 1, 2, 3, rng.randint(0, span // 3)])))
        gap = rng.choice([None, 0, 1, 2, 5])
        args = () if gap is None else ('--gap', gap)
        expect(text_of(intervals, rng), truth(intervals, gap or 0), *args, label=f'generated list {index + 1}')

    # Malformed input: line numbers count from 1 including blank lines.
    expect_error('1 2\n\n5 3\n', 1, line=3, label='a line with start greater than end')
    expect_error('1 2\n3\n', 1, line=2, label='a line with one number')
    expect_error('1 2 3\n', 1, line=1, label='a line with three numbers')
    expect_error('1 2\n4 5\nab cd\n', 1, line=3, label='a line with words')
    expect_error('1.5 2\n', 1, line=1, label='a line with a decimal number')
    lines = [f'{i} {i + 2}' for i in range(0, 9000, 3)]
    lines[1777] = '9 8'
    expect_error('\n'.join(lines) + '\n', 1, line=1778, label='a reversed interval on line 1778 of 3000')
    expect_error('1 2\n', 2, '--gap', label='--gap without a value')
    expect_error('1 2\n', 2, '--gap', 'tre', label='--gap with a word')
    expect_error('1 2\n', 2, '--gap', -1, label='--gap with a negative value')
    expect_error('1 2\n', 2, '--fast', label='an unknown option')

    # Size beyond a toy: 200 000 intervals.
    rng = random.Random(7)
    intervals = []
    for _ in range(200_000):
        s = rng.randint(-5_000_000, 5_000_000)
        intervals.append((s, s + rng.randint(0, 60)))
    expect(text_of(intervals), truth(intervals), label='200 000 intervals', timeout=30)
    expect(text_of(intervals), truth(intervals, 25), '--gap', 25, label='200 000 intervals', timeout=30)

    verdict.finish(f'{cases} cases: example, boundaries, touching intervals, --gap, 120 generated lists, '
                   f'malformed input and options, 200 000 intervals')


if __name__ == '__main__':
    main()

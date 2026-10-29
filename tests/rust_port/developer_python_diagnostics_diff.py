"""Differential test of developer_python_diagnostics: Python vs Rust on generated stderr.

Random unittest-style outputs (labels, frames inside and outside the workspace, caret lines,
multi-line messages, boundaries, every str.splitlines separator, Unicode, oversized causes) and
random line-level mutations of them, at several byte budgets. Summaries or exceptions must match.

    python3 tests/rust_port/developer_python_diagnostics_diff.py [--cases N] [--seed S]

Exit 1 on any difference.
"""
import argparse
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'scripts'))
import shim  # noqa: E402
import developer_python_diagnostics as dpd  # noqa: E402

PATHS = ['/owned/tests/test_a.py', '/owned/tèst.py', 'tests/a.py', '/ownedness/x.py', '/usr/lib/a.py', '../secret.py',
         '/owned/../secret.py', '<string>', 'a\\b.py', '/owned//x/./y.py', './rel.py', '/owned/', '//owned/a.py', 'a\x01.py']
EXCEPTIONS = ['ValueError: invalid value', 'sqlite3.OperationalError: no such table: t', 'KeyError', 'not an exception',
              'OK', 'ValueError: "città 界" \\backslash\tletterale', 'ValueError: ' + '界' * 400, 'AssertionError: 1 != 2',
              'mod.sub.Error:', 'lower: x', '_Private.Err: y']
SEPARATORS = ['\n', '\r\n', '\r', '\x0b', '\x0c', '\x1c', '\x85', '\u2028']


def trace(rng):
    lines = []
    if rng.random() < 0.6:
        lines.append(f'{rng.choice(["ERROR", "FAIL"])}: test_{rng.randint(0, 3)} (suite.Tests.test_{rng.randint(0, 3)})')
    lines.append('-' * rng.choice([3, 70]))
    lines.append('Traceback (most recent call last):')
    for _ in range(rng.randint(0, 3)):
        lines.append(f'  File "{rng.choice(PATHS)}", line {rng.choice([1, 12, 0, 99])}{rng.choice(["", ", in test_value", ", in "])}')
        if rng.random() < 0.7:
            lines.append(rng.choice(['    operation()', '    ^^^^', '   x()']))
    lines.append(rng.choice(EXCEPTIONS))
    if rng.random() < 0.15:
        lines.append('second line')
    lines.append('')
    return lines


def stderr(rng):
    lines = []
    for _ in range(rng.randint(0, 5)):
        lines.extend(trace(rng))
    if rng.random() < 0.5:
        lines.extend(['-' * 70, f'Ran {rng.randint(1, 9)} tests in 0.006s', '', rng.choice(['FAILED (errors=3)', 'OK'])])
    for _ in range(rng.randint(0, 2)):
        if lines:
            at = rng.randrange(len(lines))
            lines[at] = rng.choice([lines[at][:-1], lines[at] + ' ', 'garbage', ''])
    separator = rng.choice(SEPARATORS) if rng.random() < 0.2 else '\n'
    return separator.join(lines) + rng.choice(['', '\n'])


def outcome(*args):
    try:
        return ('ok', repr(dpd.python_traceback_summary(*args)))
    except Exception as error:  # noqa: BLE001
        return ('raise', type(error).__name__, str(error))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--cases', type=int, default=3000)
    parser.add_argument('--seed', type=int, default=20261025)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    corpus = [(stderr(rng), rng.choice(['/owned', '/owned/', None, '/']), rng.choice([512, 768, 2048, 100000]))
              for _ in range(args.cases)]
    corpus += [('x' * (dpd.MAX_PARSE_BYTES + 1), None, 768), ('', None, True), ('', None, 511), (None, None, 768),
               (b'x', None, 768), ('\ud800', None, 768), ({}, None, 768), ('', None, '768')]
    python = [outcome(*case) for case in corpus]
    shim.install(['developer_python_diagnostics'])
    rust = [outcome(*case) for case in corpus]
    differences = [(case, p, r) for case, p, r in zip(corpus, python, rust) if p != r]
    for item in differences[:10]:
        print('DIFF', repr(item)[:1200])
    print(f'{len(corpus)} cases, {len(differences)} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())

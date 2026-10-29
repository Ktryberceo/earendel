"""Differential test of pycompat::difflib against Python's difflib.

SequenceMatcher on strings (ratio, quick_ratio, real_quick_ratio, matching blocks, opcodes),
including sequences of 200+ elements where autojunk removes popular characters, and
unified_diff on lists of lines with n = 0..3. Floats must be bit-identical. Usage:

    python3 tests/rust_port/difflib_diff.py [--count N] [--seed S]

Exit 1 on any difference.
"""
import argparse
import difflib
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge  # noqa: E402

TABLE = [('', ''), ('', 'a'), ('abcd', 'bcde'), ('private Thread currentThread;', 'private volatile Thread currentThread;'),
         ('def f():\n    return 1\n', 'def f():\n    return 2\n'), ('ab' * 150, 'ab'), ('a' * 300, 'a' * 299 + 'b'),
         ('perché è così', 'perche e cosi')]
WORDS = ['a', 'b', 'c', 'def f():', '    return 1', '    return 2', '', ' ', 'x = 1', '---', '+++', '@@', 'è']


def text(rng):
    alphabet = rng.choice(['ab', 'abc', 'abcdefgh', 'ab \n', 'xyz\n\t è'])
    size = rng.choice([rng.randint(0, 20), rng.randint(0, 60), rng.randint(150, 320)])
    return ''.join(rng.choice(alphabet) for _ in range(size))


def mutate(rng, s):
    s = list(s)
    for _ in range(rng.randint(0, 8)):
        op = rng.random()
        at = rng.randint(0, len(s))
        if op < 0.4 and s:
            del s[min(at, len(s) - 1)]
        elif op < 0.8:
            s.insert(at, rng.choice('abxyz\n '))
        elif s:
            s[min(at, len(s) - 1)] = rng.choice('abq')
    return ''.join(s)


def python_matcher(a, b):
    m = difflib.SequenceMatcher(None, a, b)
    return {'ratio': m.ratio(), 'quick_ratio': m.quick_ratio(), 'real_quick_ratio': m.real_quick_ratio(),
            'blocks': [list(x) for x in m.get_matching_blocks()], 'opcodes': [list(x) for x in m.get_opcodes()]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--count', type=int, default=12000)
    parser.add_argument('--seed', type=int, default=20261025)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    rust = bridge.shared()
    differences = 0
    pairs = list(TABLE)
    for _ in range(args.count):
        a = text(rng)
        pairs.append((a, mutate(rng, a) if rng.random() < 0.7 else text(rng)))
    for a, b in pairs:
        want, got = python_matcher(a, b), rust.call('developer_variants.__difflib', {'a': a, 'b': b})
        if want != got:
            differences += 1
            if differences <= 20:
                print('matcher', repr(a), repr(b), '\n  python', want, '\n  rust  ', got)
    diffs = 0
    for _ in range(args.count):
        a = [rng.choice(WORDS) for _ in range(rng.randint(0, 25))]
        b = [rng.choice(WORDS) if rng.random() < 0.3 else line for line in a]
        if rng.random() < 0.3:
            b = b[rng.randint(0, len(b)):] + [rng.choice(WORDS) for _ in range(rng.randint(0, 4))]
        n, lineterm = rng.randint(0, 3), rng.choice(['', '\n'])
        want = list(difflib.unified_diff(a, b, 'a', 'b', n=n, lineterm=lineterm))
        got = rust.call('developer_variants.__unified_diff', {'a': a, 'b': b, 'n': n, 'lineterm': lineterm})
        diffs += 1
        if want != got:
            differences += 1
            if differences <= 20:
                print('unified_diff', a, b, n, '\n  python', want, '\n  rust  ', got)
    print(f'difflib: {len(pairs)} matcher pairs, {diffs} unified diffs, {differences} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())

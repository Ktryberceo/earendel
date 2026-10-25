"""Differential test of pycompat::shlex against Python's shlex (POSIX mode).

shlex.split turns model text into argv, so it is a security boundary: a table of model-like
command lines plus fuzzed inputs (quotes, escapes, comments, unicode, empty strings) must give the
same argv or the same ValueError message; join and quote must give the same text. Usage:

    python3 tests/rust_port/shlex_diff.py [--count N] [--seed S]

Exit 1 on any difference.
"""
import argparse
from pathlib import Path
import random
import shlex
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge  # noqa: E402

TABLE = [
    'python3 main.py corse.csv', 'python3 main.py "estratto conto.csv"', "python3 main.py 'a b' c",
    'cargo run --release -- --input data/in.csv', 'node index.js < input.txt', 'ls -la | head -20',
    'echo "ciao \\"mondo\\""', "echo 'it'\\''s'", 'bash -c "cd build && make"', 'python3 -c "print(1)"',
    'grep -E "a|b" file.txt # comment', 'FOO=bar python3 x.py', 'python3 main.py build/in/x.csv | head -20',
    'npm test -- --watch=false', '', '   ', '""', "''", 'a\\ b', 'a\\', '"unterminated', "'unterminated",
    'echo $HOME ${PATH}', 'echo `date`', 'x\ny', 'x\r\ny\tz', 'perché è così', 'tab\there', '\\"', '"\\\\"',
    '"a\\b"', "'a\\b'", '"\\$x"', 'a"b"c', "a'b'c", '#not a comment', 'x #comment', '-n', '--',
]
ALPHABET = ['a', 'b', 'Z', '1', ' ', ' ', '\t', '\n', '\r', '"', '"', "'", "'", '\\', '\\', '#', '$', '|',
            ';', '&', '(', ')', '<', '>', '*', '?', '=', '-', '.', '/', '~', ',', ':', '@', '%', '+', '_',
            'è', 'ß', 'Ω', '中', ' ', ' ', '\x00', '\x0b', '😀']


def python_split(text, comments):
    try:
        return {'argv': shlex.split(text, comments=comments)}
    except ValueError as error:
        return {'error': str(error)}


def fuzz_text(rng):
    return ''.join(rng.choice(ALPHABET) for _ in range(rng.randint(0, 24)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--count', type=int, default=12000)
    parser.add_argument('--seed', type=int, default=20261025)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    rust = bridge.shared()
    differences = 0
    cases = [(t, c) for t in TABLE for c in (False, True)]
    cases += [(fuzz_text(rng), rng.random() < 0.3) for _ in range(args.count)]
    for text, comments in cases:
        want = python_split(text, comments)
        got = rust.call('developer_variants.__shlex_split', {'s': text, 'comments': comments})
        if want != got:
            differences += 1
            print('split', repr(text), comments, want, got)
    quoted = [fuzz_text(rng) for _ in range(args.count)] + TABLE
    for text in quoted:
        if shlex.quote(text) != rust.call('developer_variants.__shlex_quote', {'s': text}):
            differences += 1
            print('quote', repr(text))
    for _ in range(args.count // 4):
        argv = [fuzz_text(rng) for _ in range(rng.randint(0, 5))]
        joined = rust.call('developer_variants.__shlex_join', {'argv': argv})
        if joined != shlex.join(argv):
            differences += 1
            print('join', argv)
    total = len(cases) + len(quoted) + args.count // 4
    print(f'shlex: {total} inputs, {differences} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())

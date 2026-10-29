"""Differential test of calculator: Python (scripts/calculator.py) vs Rust (earendel-core-bridge).

1. Random expressions over the product alphabet `[0-9.+\\-*/%()\\s]` (numbers with leading zeros,
   floats, `...`, lone dots, parens, calls, unary chains, every operator, whitespace including
   `\\n`, `\\r`, `\\x0b`, `\\x0c`, U+00A0 and non-ASCII digits) through `verify`.
2. Every string literal in tests/*.py and every string in bench/routing/*.json, plus random prose
   with numbers and operator words, through `_prepare`, `_spans`, `extract` (both modes) and
   `answer_matches` (with verified texts from the extraction and random ones).
3. Every string literal through `verify` directly: outside the alphabet the Rust parser is an
   approximation, so those differences are listed separately and do not fail the run.

    python3 tests/rust_port/calculator_diff.py [--cases 50000] [--seed 20261025]

Exit 1 on any difference in parts 1 and 2.
"""
import argparse
import ast
from pathlib import Path
import random
import re
import sys
import warnings

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'scripts'))
import bridge  # noqa: E402
import calculator  # noqa: E402

warnings.simplefilter('ignore')
ALPHABET = re.compile(r'[\d.+\-*/%()\s]+')
SPACES = ['', '', '', ' ', ' ', '  ', '\t', '\n', '\r', '\r\n', '\x0b', '\x0c', '\xa0', ' ', '\x1c']
CLEAN = {'value': False}
OPS = ['+', '-', '*', '/', '//', '%', '**']


def py_result(result):
    if result is None:
        return None
    return {'ok': result.ok, 'expression': result.expression,
            'value': None if result.value is None else str(result.value), 'text': result.text,
            'reason': result.reason, 'shown': result.shown}


def py_call(function, *args):
    try:
        out = getattr(calculator, function)(*args)
    except Exception as error:  # noqa: BLE001 - the exception class is part of the behaviour
        return ('raises', type(error).__name__)
    if function in ('verify', 'extract'):
        return py_result(out)
    return out


def rust_call(function, params):
    try:
        return bridge.shared().call(f'calculator.{function}', params, {})
    except bridge.RustError as error:
        text = str(error)
        return ('raises', 'InvalidOperation') if 'InvalidOperation' in text else ('error', text)


def number(rng):
    kind = rng.random()
    if CLEAN['value'] and kind < 0.8:
        kind = rng.choice([0.1, 0.5, 0.9, 0.9])
    digits = lambda n: ''.join(rng.choice('0123456789') for _ in range(n))  # noqa: E731
    if kind < 0.35:
        return str(rng.randint(0, 99))
    if kind < 0.45:
        return '0' * rng.randint(1, 3) + digits(rng.randint(0, 2))
    if kind < 0.65:
        return digits(rng.randint(0, 3)) + '.' + digits(rng.randint(0, 3))
    if kind < 0.72:
        return digits(rng.randint(1, 20)) + rng.choice(['', '.', '.' + digits(rng.randint(1, 20))])
    if kind < 0.77:
        return rng.choice(['...', '.', '..', '1.2.3', '0.' + '0' * rng.randint(5, 30) + '1'])
    if kind < 0.80:
        return rng.choice(['٣', '２', '2١'])
    return str(rng.choice([1, 2, 3, 5, 7, 10, 12, 100, 1000, 999999999999, 1000000000000]))


def expression(rng, depth=0):
    if depth > 4 or rng.random() < 0.3:
        node = number(rng)
    else:
        node = expression(rng, depth + 1) + sp(rng) + rng.choice(OPS) + sp(rng) + expression(rng, depth + 1)
    roll = rng.random()
    if roll < 0.15:
        node = rng.choice(['-', '+', '--', '-+', '- ']) * rng.randint(1, 3) + node
    elif roll < 0.3:
        node = '(' + sp(rng) + node + sp(rng) + ')'
    elif roll < 0.34:
        node = node + '(' + rng.choice(['', '*', '**', '* *', '***']) + number(rng) + ')'
    elif roll < 0.36:
        node = rng.choice(['()', '(*' + node + ')', node + '()'])
    return node


def sp(rng):
    if CLEAN['value']:
        return rng.choice(['', ' '])
    return rng.choice(SPACES)


def soup(rng):
    chars = '0123456789.+-*/%() \n\t\x0b\xa0'
    return ''.join(rng.choice(chars) for _ in range(rng.randint(1, 25)))


def mutate(rng, text):
    roll = rng.random()
    if roll < 0.1 and text:
        i = rng.randrange(len(text))
        return text[:i] + text[i + 1:]
    if roll < 0.2:
        i = rng.randrange(len(text) + 1)
        return text[:i] + rng.choice('()+-*/%.0 \n') + text[i:]
    if roll < 0.23:
        return '(' * 60 + text + ')' * 60
    return text


def literals():
    found = []
    for path in sorted((ROOT / 'tests').glob('*.py')):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                found.append(node.value)
    import json

    def walk(value):
        if isinstance(value, str):
            found.append(value)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)
    for path in sorted((ROOT / 'bench' / 'routing').glob('*.json')):
        walk(json.loads(path.read_text(encoding='utf-8')))
    # Lone surrogates cannot reach Rust (`str` there is UTF-8); the product never sends them.
    return [text for text in dict.fromkeys(found) if not re.search('[\ud800-\udfff]', text)]


WORDS = ['quanto fa', 'calcola', 'più', 'piu', 'meno', 'per', 'diviso', 'diviso per', 'times', 'plus',
         'minus', 'x', '×', '÷', '−', '·', 'moltiplicato per', 'divided by', 'il', 'risultato', '?', '.',
         'rispondi soltanto con il numero', 'what is', 'e', 'poi', ',', 'ß', 'İ']


def prose(rng):
    parts = []
    for _ in range(rng.randint(1, 9)):
        parts.append(rng.choice(WORDS) if rng.random() < 0.55 else rng.choice([number(rng), str(rng.randint(0, 999)),
                                                                                 f'{rng.randint(0, 99)},{rng.randint(0, 99)}']))
    return rng.choice([' ', '']).join(parts) if rng.random() < 0.2 else ' '.join(parts)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--cases', type=int, default=50000)
    parser.add_argument('--seed', type=int, default=20261025)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    diffs = []
    counts = {}

    def check(part, function, params, *py_args):
        counts[(part, function)] = counts.get((part, function), 0) + 1
        expected = py_call(function, *py_args)
        got = rust_call(function, params)
        if isinstance(expected, tuple):
            expected = list(expected)
        if isinstance(got, tuple):
            got = list(got)
        if expected != got:
            diffs.append((part, function, py_args, expected, got))
        return expected

    reasons = {}
    for i in range(args.cases):
        roll = i % 10
        CLEAN['value'] = roll >= 4
        text = soup(rng) if roll == 0 else expression(rng) if CLEAN['value'] else mutate(rng, expression(rng))
        result = check('random', 'verify', {'expression': text}, text)
        if isinstance(result, dict):
            reasons[result['reason']] = reasons.get(result['reason'], 0) + 1
        if isinstance(result, dict) and result['ok']:
            check('random', 'format_value', {'value': result['value']}, calculator.Decimal(result['value']))

    corpus = literals()
    texts = corpus + [prose(rng) for _ in range(max(2000, args.cases // 10))]
    approx = []
    for text in texts:
        check('corpus', '_prepare', {'text': text}, text)
        work = calculator._prepare(text)
        check('corpus', '_spans', {'work': work}, work)
        found = check('corpus', 'extract', {'text': text, 'embedded': False}, text)
        check('corpus', 'extract', {'text': text, 'embedded': True}, text, True)
        verified = [found['text']] if isinstance(found, dict) and found['text'] else []
        verified += [str(rng.randint(0, 99)), rng.choice(['24', '24.0', '0', '-0', '1.0E+2', 'NaN', 'abc', ' 7 ', ''])]
        for value in verified:
            check('corpus', 'answer_matches', {'prose': text, 'verified_text': value}, text, value)
        if text in corpus:
            expected = py_call('verify', text)
            got = rust_call('verify', {'expression': text})
            if expected != got:
                inside = bool(ALPHABET.fullmatch(text.strip() or ' '))
                (diffs if inside else approx).append(('literal', 'verify', (text,), expected, got))
            counts[('literal', 'verify')] = counts.get(('literal', 'verify'), 0) + 1
    for answer in ['sNaN', '24', 'inf', '1e1', '١٢']:
        check('corpus', 'answer_matches', {'prose': 'il risultato è 24 o 10', 'verified_text': answer},
              'il risultato è 24 o 10', answer)

    for (part, function), n in sorted(counts.items()):
        print(f'{n:7d}  {part:7s} {function}')
    print('verify reasons (random):', dict(sorted(reasons.items())))
    print(f'outside the alphabet (approximation, not failing): {len(approx)} differences')
    for item in approx[:20]:
        print('  approx', repr(item[2][0])[:80], item[3]['reason'] if isinstance(item[3], dict) else item[3],
              '->', item[4]['reason'] if isinstance(item[4], dict) else item[4])
    print(f'differences: {len(diffs)}')
    for item in diffs[:30]:
        print('  DIFF', item[0], item[1], repr(item[2])[:120], '\n     py  ', item[3], '\n     rust', item[4])
    return 1 if diffs else 0


if __name__ == '__main__':
    sys.exit(main())

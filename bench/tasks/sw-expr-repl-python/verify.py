#!/usr/bin/env python3
"""L3 for sw-expr-repl-python: pipes a hidden session into `python3 calc.py` (one process, state over
lines): the request example, precedence/associativity/unary-minus cases, functions, formatting
(rounding, trailing zeros, -0), 33 error lines with the column a person would look at, assignments
that fail and must leave the variable unchanged, and 200 random expressions generated with a fixed
seed from syntax trees, printed with the fewest parentheses the stated precedence allows and random
spacing, whose values the verifier computes from the tree itself."""
import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v


def fmt(value):
    text = f'{value:.6f}'.rstrip('0').rstrip('.')
    return '0' if text in ('-0', '') else text


def acceptable(got, value):
    """Exact digits, allowing only a last-ulp difference at a rounding boundary."""
    return got in {fmt(value), fmt(value * (1 + 1e-12)), fmt(value * (1 - 1e-12)), fmt(value + 1e-12), fmt(value - 1e-12)}


# (line, expected): expected is a number (printed value), ('=', name, number) for assignments,
# ('err', column) for errors, or None for lines that print nothing.
HAND = [
    ('x = 2 ^ 3 ^ 2', ('=', 'x', 512)), ('x / 7', 512 / 7), ('-2^2 + max(1, 4, 2)', 0),
    ('y + 1', ('err', 1)), ('(1 + 2', ('err', 7)), ('sqrt(-4)', ('err', 1)),
    ('', None), ('    ', None),
    ('2^-1', 0.5), ('2*-3', -6), ('--2', 2), ('2 - -2', 4), ('(-2)^2', 4), ('-(2)^2', -4), ('2^-2^2', 0.0625),
    ('2^3^2', 512), ('(2^3)^2', 64), ('8 / 4 / 2', 1), ('8 - 4 - 2', 2), ('2 + 3 * 4', 14), ('(2 + 3) * 4', 20),
    ('-3 * -3', 9), ('1 - 2 * 3 ^ 2 / 6', -2), ('10/4', 2.5), ('1/3', 1 / 3), ('2/3', 2 / 3), ('6/3', 2),
    ('0 - 0.0000001', 0), ('12.50', 12.5), ('100000 * 100000', 1e10), ('  7   ', 7), ('0.1 + 0.2', 0.3),
    ('abs(-2.5)', 2.5), ('max(1, 2, 3.5)', 3.5), ('min(4)', 4), ('min(3, x, -1)', -1), ('sqrt(2)', math.sqrt(2)),
    ('rate = 0.07', ('=', 'rate', 0.07)), ('1000 * (1 + rate) ^ 10', 1000 * 1.07 ** 10),
    ('_tmp1 = 3', ('=', '_tmp1', 3)), ('a1b = _tmp1 * 2', ('=', 'a1b', 6)), ('a1b+_tmp1', 9),
    ('max(abs(-7), sqrt(16), min(2, 9)) / 2', 3.5), ('0 ^ 0', 1), ('(-8) ^ 3', -512), ('(-8) ^ (1 + 1)', 64),
    ('2 $ 3', ('err', 3)), ('2 + * 3', ('err', 5)), ('2 3', ('err', 3)), (')', ('err', 1)), ('2 +', ('err', 4)),
    ('  zz + 1', ('err', 3)), ('foo(2)', ('err', 1)), ('1 + sqrt(1, 2)', ('err', 5)), ('abs(1, 2, 3)', ('err', 1)),
    ('4 / (2 - 2)', ('err', 3)), ('(-8) ^ 0.5', ('err', 6)), ('0 ^ -1', ('err', 3)), ('1 + sqrt(2 - 6)', ('err', 5)),
    ('x = 1 +', ('err', 8)), ('x', 512), ('x = zz * 2', ('err', 5)), ('x', 512), ('x = 1 / 0', ('err', 7)), ('x', 512),
    ('1/0 + zz', ('err', 2)), ('zz + 1/0', ('err', 1)), ('2 = 3', ('err', 3)), ('3 + 4 )', ('err', 7)),
    ('abs(-3', ('err', 7)), ('1 + (2 * (3 - 4)', ('err', 17)), ('x = y = 2', ('err', 7)), ('1 / 0 + (', ('err', 10)),
    ('#', ('err', 1)), ('max(1,)', ('err', 7)), ('()', ('err', 2)), ('x =', ('err', 4)),
    ('3 % 2', ('err', 3)), ('1 + 2;', ('err', 6)),
]

PRECEDENCE = {'+': 1, '-': 1, '*': 2, '/': 2, 'neg': 3, '^': 4}


def prec(node):
    return PRECEDENCE.get(node[0], 5)


class Invalid(Exception):
    pass


def value_of(node, env):
    kind = node[0]
    if kind == 'num':
        return float(node[1])
    if kind == 'var':
        return env[node[1]]
    if kind == 'neg':
        return -value_of(node[1], env)
    if kind == 'call':
        args = [value_of(a, env) for a in node[2]]
        if node[1] == 'sqrt':
            if args[0] < 0:
                raise Invalid
            return math.sqrt(args[0])
        return {'abs': lambda a: abs(a[0]), 'min': min, 'max': max}[node[1]](args)
    a, b = value_of(node[1], env), value_of(node[2], env)
    if kind == '+':
        result = a + b
    elif kind == '-':
        result = a - b
    elif kind == '*':
        result = a * b
    elif kind == '/':
        if abs(b) < 1e-3:
            raise Invalid
        result = a / b
    else:
        if (a < 0 and b != int(b)) or a == 0 and b < 0 or abs(b) > 6:
            raise Invalid
        result = a ** b
    if abs(result) > 1e9 or isinstance(result, complex):
        raise Invalid
    return result


def text_of(node, rng):
    """Fewest parentheses the precedence rules need, sometimes a redundant pair, random spaces."""
    sp = lambda: rng.choice(['', '', ' ', '  '])
    kind = node[0]
    if kind == 'num':
        return node[1]
    if kind == 'var':
        return node[1]
    if kind == 'call':
        return node[1] + '(' + (',' + sp()).join(text_of(a, rng) for a in node[2]) + ')'

    def wrap(child, need):
        text = text_of(child, rng)
        return f'({sp()}{text}{sp()})' if need or rng.random() < 0.08 else text
    if kind == 'neg':
        return '-' + sp() + wrap(node[1], prec(node[1]) < 3)
    if kind == '^':
        return wrap(node[1], prec(node[1]) < 5) + sp() + '^' + sp() + wrap(node[2], prec(node[2]) < 3)
    p = PRECEDENCE[kind]
    return wrap(node[1], prec(node[1]) < p) + sp() + kind + sp() + wrap(node[2], prec(node[2]) <= p)


def tree(rng, names, depth=0):
    if depth >= 4 or rng.random() < 0.25 + depth * 0.15:
        roll = rng.random()
        if names and roll < 0.3:
            return ('var', rng.choice(names))
        if roll < 0.75:
            return ('num', str(rng.randint(0, 20)))
        return ('num', rng.choice(['0.5', '1.25', '2.75', '3.1', '0.04', '10.0']))
    roll = rng.random()
    if roll < 0.1:
        return ('neg', tree(rng, names, depth + 1))
    if roll < 0.18:
        name = rng.choice(['sqrt', 'abs', 'min', 'max'])
        count = 1 if name in ('sqrt', 'abs') else rng.randint(1, 3)
        return ('call', name, [tree(rng, names, depth + 1) for _ in range(count)])
    if roll < 0.28:
        return ('^', tree(rng, names, depth + 2), rng.choice([('num', str(rng.randint(0, 3))), ('neg', ('num', '1')),
                                                            ('neg', ('num', '2')), ('num', '0.5')]))
    return (rng.choice('+-*/'), tree(rng, names, depth + 1), tree(rng, names, depth + 1))


def generated(rng, count):
    env, lines = {}, []
    names = ['a', 'b', 'tasso', 'n_2', 'Q']
    while len(lines) < count:
        node = tree(rng, list(env))
        try:
            value = value_of(node, env)
        except (Invalid, OverflowError, ZeroDivisionError):
            continue
        if value != 0 and abs(value) < 1e-4:
            continue
        text = rng.choice(['', ' ']) + text_of(node, rng)
        if rng.random() < 0.3:
            name = rng.choice(names)
            env[name] = value
            lines.append((f'{name} = {text.strip()}', ('=', name, value)))
        else:
            lines.append((text, value))
    return lines


def main():
    project, keep = v.arguments()
    work = v.workdir('sw-expr-repl')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.py',))
    script = src / 'calc.py'
    if not script.is_file():
        verdict.fail('there is no calc.py in the project')
        verdict.finish('nothing to run')
    rng = random.Random(1729)
    sessions = [('hand-written session', HAND), ('200 generated expressions', generated(rng, 200))]
    checked = 0
    for name, session in sessions:
        stdin = ''.join(line + '\n' for line, _ in session)
        result = v.run(v.python_argv(script), work, cwd=src, stdin=stdin.encode(), timeout=30)
        if result.timed_out or result.code != 0:
            verdict.fail(f'{name}: calc.py did not finish normally (exit {result.code}): {result.tail(200)}')
            continue
        got = result.text.split('\n')
        if got and got[-1] == '':
            got.pop()
        expected = [(line, want) for line, want in session if want is not None]
        if len(got) != len(expected):
            verdict.fail(f'{name}: printed {len(got)} lines for {len(expected)} non-empty input lines')
        for index, ((line, want), out) in enumerate(zip(expected, got)):
            out = out.rstrip()
            checked += 1
            if isinstance(want, tuple) and want[0] == 'err':
                ok = out.startswith(f'errore alla colonna {want[1]}:')
                shown = f'errore alla colonna {want[1]}: ...'
            elif isinstance(want, tuple):
                prefix = f'{want[1]} = '
                ok = out.startswith(prefix) and acceptable(out[len(prefix):], want[2])
                shown = prefix + fmt(want[2])
            else:
                ok = acceptable(out, want)
                shown = fmt(want)
            if not ok:
                verdict.fail(f'{name}: for {line!r} printed {out[:80]!r}, expected {shown!r}')
            if len(verdict.problems) >= 12:
                break
    verdict.finish(f'{checked} lines checked in two sessions (precedence, functions, formatting, error columns, state)')


if __name__ == '__main__':
    main()

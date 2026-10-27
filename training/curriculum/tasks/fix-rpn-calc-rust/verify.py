"""Verifier for fix-rpn-calc-rust: builds the corrected main.rs, feeds it generated RPN expressions
jailed and compares every output line with the verifier's own left-to-right evaluator (IEEE
doubles, math.pow/math.sqrt, the same 6-decimal formatting)."""
import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'bench' / 'tools'))
import verify_lib as v  # noqa: E402

BINARY = {'+', '-', '*', '/', '^'}


class Error(Exception):
    pass


def evaluate(line):
    stack = []
    for token in line.split():
        if token in BINARY:
            if len(stack) < 2:
                raise Error('stack underflow')
            right, left = stack.pop(), stack.pop()
            if token == '+':
                value = left + right
            elif token == '-':
                value = left - right
            elif token == '*':
                value = left * right
            elif token == '/':
                if right == 0.0:
                    raise Error('division by zero')
                value = left / right
            else:
                if left == 0.0 and right < 0:
                    raise OverflowError('0 to a negative power is infinite')  # not generated: sane() skips it
                try:
                    value = math.pow(left, right)
                except ValueError:
                    raise Error('domain') from None
            if not math.isfinite(value):
                raise OverflowError(line)  # infinities are not part of the request: sane() skips them
            stack.append(value)
        elif token == 'sqrt':
            if not stack:
                raise Error('stack underflow')
            value = stack.pop()
            if value < 0:
                raise Error('domain')
            stack.append(math.sqrt(value))
        else:
            try:
                stack.append(float(token))
            except ValueError:
                raise Error(f'unknown token {token}') from None
    if not stack:
        raise Error('stack underflow')
    if len(stack) > 1:
        raise Error('too many values')
    return stack[0]


def fmt(value):
    text = '%.6f' % value
    text = text.rstrip('0').rstrip('.')
    return '0' if text == '-0' else text


def answer(line):
    try:
        return fmt(evaluate(line))
    except Error as error:
        return f'error: {error}'


def number(rng):
    kind = rng.random()
    if kind < 0.12:
        return '0'
    if kind < 0.55:
        return str(rng.randint(-20, 20))
    return f'{rng.uniform(-50, 50):.{rng.choice([1, 2, 3])}f}'


def expression(rng, depth):
    """A random well-formed RPN expression as a token list."""
    if depth == 0 or rng.random() < 0.3:
        return [number(rng)]
    op = rng.choice(['+', '-', '*', '/', '/', '-', '^', 'sqrt'])
    if op == 'sqrt':
        return expression(rng, depth - 1) + ['sqrt']
    if op == '^':
        exponent = rng.choice(['2', '3', '0', '0.5', '-1', '1.5', str(rng.randint(0, 4))])
        return expression(rng, depth - 1) + [exponent, '^']
    return expression(rng, depth - 1) + expression(rng, depth - 1) + [op]


def sane(line):
    """Skips expressions that overflow or reach magnitudes where printing 6 decimals is noise."""
    try:
        value = evaluate(line)
    except Error:
        return True
    except (OverflowError, ZeroDivisionError):
        return False
    return math.isfinite(value) and abs(value) < 1e12


def corrupt(rng, tokens):
    tokens = list(tokens)
    roll = rng.random()
    if roll < 0.35:
        tokens.insert(rng.randrange(len(tokens) + 1), rng.choice(['x', 'abc', '%', '**', '2..3', 'pi', 'SQRT', '--']))
    elif roll < 0.6:
        tokens.append(rng.choice(['+', '-', '*', '/', '^', 'sqrt']))
    elif roll < 0.8:
        tokens.append(number(rng))
    else:
        tokens = tokens[1:] or ['+']
    return tokens


def main():
    project, keep = v.arguments()
    work = v.workdir('fix-rpn-calc')
    src = v.copy_project(project, work / 'src', ('.rs',))
    verdict = v.Verdict(keep)
    if not (src / 'main.rs').is_file():
        verdict.fail('there is no main.rs in the delivered project')
        verdict.finish('nothing to build')
    binary = v.build_rust(src, work, verdict)
    total = 0

    def expect(lines, label):
        nonlocal total
        stdin = ('\n'.join(lines) + '\n').encode()
        result = v.run([str(binary)], work, stdin=stdin, exec_allow=[binary], timeout=20)
        if result.timed_out:
            verdict.fail(f'{label}: the calculator did not finish within 20 s')
            return
        if result.code != 0:
            verdict.fail(f'{label}: exited with code {result.code}: {result.tail(160)}')
            return
        inputs = [line for line in lines if line.strip()]
        expected = [answer(line) for line in inputs]
        actual = result.text.replace('\r\n', '\n').rstrip('\n').split('\n') if result.text.strip() else []
        total += len(inputs)
        if len(actual) != len(expected):
            verdict.fail(f'{label}: printed {len(actual)} lines for {len(inputs)} non-empty input lines')
        wrong = [(i, a, e) for i, (a, e) in enumerate(zip(actual, expected)) if a.strip() != e]
        for i, a, e in wrong[:3]:
            verdict.fail(f'{label}: `{inputs[i]}` printed {a!r}, expected {e!r}')
        if len(wrong) > 3:
            verdict.fail(f'{label}: {len(wrong)} of {len(inputs)} lines wrong in total')

    example = ['10 4 -', '3 4 + 2 *', '2 10 ^', '1 0 /', '-4 sqrt', '5 x +']
    expect(example, 'the example from the request')
    expect(['8 2 /', '9 0.5 ^', '16 sqrt', '-8 0.5 ^', '2 3 /', '0.1 0.2 +', '0 1 /', '1 2 - 3 -', '2 3 ^ 2 ^',
            '2 -1 ^', '0 0 ^', '-2.5 0.5 /', '0 -1 *', '1 2 2 - /', '1 0 / x', 'x 1 0 /', '2 sqrt sqrt'],
           'operand order, division by zero, ^ and sqrt')
    expect(['1 +', '+', 'sqrt', '1 2', '', '   ', '1 2 x', '3 4 + +', '7', '-3', '1e3 1 +', '4 sqrt -'],
           'errors and empty lines')
    expect([], 'empty input')

    rng = random.Random(1026)
    for batch in range(4):
        lines = []
        while len(lines) < 300:
            tokens = expression(rng, rng.randint(1, 5))
            if rng.random() < 0.15:
                tokens = corrupt(rng, tokens)
            line = ' '.join(tokens)
            if sane(line):
                lines.append(line)
        expect(lines, f'generated batch {batch + 1}')
    big = []
    big_rng = random.Random(7)
    while len(big) < 5000:
        line = ' '.join(expression(big_rng, big_rng.randint(1, 6)))
        if sane(line):
            big.append(line)
    expect(big, '5000 expressions')
    verdict.finish(f'{total} expressions: the request example, operand order, division by zero, ^, sqrt and domain '
                   f'errors, kept error messages, 1200 generated lines with malformed ones, 5000 expressions')


if __name__ == '__main__':
    main()

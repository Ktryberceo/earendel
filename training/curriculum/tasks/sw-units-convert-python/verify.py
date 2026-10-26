"""Verifier for sw-units-convert-python: feeds converti.py generated request lines on stdin (jailed) and
compares each output line with an exact conversion computed here with fractions."""
import random
import re
import sys
from fractions import Fraction as Q
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'bench' / 'tools'))
import verify_lib as v  # noqa: E402

LENGTH = {'mm': Q('0.001'), 'cm': Q('0.01'), 'm': Q(1), 'km': Q(1000), 'in': Q('0.0254'), 'ft': Q('0.3048'),
          'yd': Q('0.9144'), 'mi': Q('1609.344')}
MASS = {'mg': Q('0.000001'), 'g': Q('0.001'), 'kg': Q(1), 't': Q(1000), 'oz': Q('0.028349523125'),
        'lb': Q('0.45359237')}
TEMPS = ['C', 'F', 'K', '°C', '°F']
UNKNOWN = ['parsec', 'KM', 'Kg', 'lbs', 'c', 'f', 'metri', 'k', 'MI', 'µm']

EXAMPLE = '12.5 km in mi\n100 C in F\n3,5 lb in g\n2 kg in m\n1 parsec in m\n-40 °F in °C\n'
EXAMPLE_OUT = ['7.7671 mi', '212.0000 F', '1587.5733 g', None, None, '-40.0000 °C']
RESULT = re.compile(r'^(-?\d+\.\d{4}) (\S+)$')


def to_celsius(x, unit):
    unit = unit.lstrip('°')
    return x if unit == 'C' else (x - 32) * Q(5, 9) if unit == 'F' else x - Q('273.15')


def from_celsius(c, unit):
    unit = unit.lstrip('°')
    return c if unit == 'C' else c * Q(9, 5) + 32 if unit == 'F' else c + Q('273.15')


def exact(value_text, source, target):
    """Exact result as a Fraction, or None when the line must be an error."""
    value = Q(value_text.replace(',', '.'))
    for table in (LENGTH, MASS):
        if source in table and target in table:
            return value * table[source] / table[target]
    if source in TEMPS and target in TEMPS:
        return from_celsius(to_celsius(value, source), target)
    return None


def value_text(rng):
    whole = rng.choice([0, 1, 2, 5, 10, 37, 100, 451, 999, rng.randint(0, 1000)])
    decimals = rng.choice(['', '', f'.{rng.randint(0, 9)}', f'.{rng.randint(0, 99):02d}', f'.{rng.randint(0, 999):03d}'])
    text = f'{rng.choice(["", "", "", "-", "+"])}{whole}{decimals}'
    return text.replace('.', ',') if rng.random() < 0.3 else text


def space(rng):
    return ' ' * rng.choice([1, 1, 1, 2, 3])


def valid_line(rng):
    group = rng.choice([list(LENGTH), list(MASS), TEMPS, TEMPS])
    source, target = rng.choice(group), rng.choice(group)
    s = space(rng)
    return f'{rng.choice(["", " "])}{value_text(rng)}{s}{source}{space(rng)}in{s}{target}', True


def error_line(rng):
    kind = rng.randrange(5)
    if kind == 0:
        return f'{value_text(rng)} {rng.choice(UNKNOWN)} in {rng.choice(list(LENGTH))}'
    if kind == 1:
        return f'{value_text(rng)} {rng.choice(list(MASS))} in {rng.choice(UNKNOWN)}'
    if kind == 2:
        groups = [list(LENGTH), list(MASS), TEMPS]
        a, b = rng.sample(groups, 2)
        return f'{value_text(rng)} {rng.choice(a)} in {rng.choice(b)}'
    if kind == 3:
        return f'{rng.choice(["abc", "1.2.3", "12x", "--5", "1,2,3", "dieci"])} km in m'
    return rng.choice([f'{value_text(rng)} km to m', f'{value_text(rng)} km', f'{value_text(rng)} km in m extra',
                       'km in m', 'converti 5 km in m'])


def generate(rng, count, error_rate, blank_rate=0.03):
    lines = []
    for _ in range(count):
        roll = rng.random()
        if roll < blank_rate:
            lines.append(rng.choice(['', '   ']))
        elif roll < blank_rate + error_rate:
            lines.append(error_line(rng))
        else:
            lines.append(valid_line(rng)[0])
    return lines


def expected_for(line):
    parts = line.split()
    if len(parts) != 4 or parts[2] != 'in':
        return None
    if not re.fullmatch(r'[+-]?\d+([.,]\d+)?', parts[0]):
        return None
    result = exact(parts[0], parts[1], parts[3])
    return None if result is None else (result, parts[3])


def check_case(verdict, name, lines, script, work, example_out=None):
    stdin = ('\n'.join(lines) + '\n').encode('utf-8') if lines else b''
    result = v.run(v.python_argv(script), work, stdin=stdin, timeout=60)
    content = [l for l in lines if l.strip()]
    if result.timed_out:
        verdict.fail(f'on {len(content)} lines ({name}) the program did not finish within 60 s')
        return
    got = result.stdout.decode('utf-8', 'replace').replace('\r\n', '\n').split('\n')
    if got and got[-1] == '':
        got.pop()
    if len(got) != len(content):
        verdict.fail(f'on {len(content)} request lines ({name}) the program printed {len(got)} lines')
        return
    any_error = False
    for index, (line, out) in enumerate(zip(content, got)):
        expected = expected_for(line)
        if expected is None:
            any_error = True
            if not out.startswith('errore: '):
                verdict.fail(f'for the line {line!r} ({name}) the program printed {out!r} instead of an "errore: ..." line')
                return
            continue
        value, unit = expected
        match = RESULT.match(out)
        if not match or match.group(2) != unit:
            verdict.fail(f'for {line!r} ({name}) the program printed {out!r}; expected a number with 4 decimals '
                         f'followed by {unit!r} (about {float(value):.4f} {unit})')
            return
        if example_out and example_out[index] is not None and out != example_out[index]:
            verdict.fail(f'for {line!r} in the request example the program printed {out!r} instead of {example_out[index]!r}')
            return
        printed = Q(match.group(1))
        if abs(printed - value) > Q(1, 20000) + abs(value) * Q(1, 10 ** 13):
            verdict.fail(f'for {line!r} ({name}) the program printed {out!r}; the right result is {float(value):.4f} {unit}')
            return
    expected_code = 2 if any_error else 0
    verdict.check(result.code == expected_code,
                  f'on {len(content)} lines ({name}) {"with" if any_error else "without"} errors the exit code was '
                  f'{result.code}, expected {expected_code}')


def main():
    project, keep = v.arguments()
    work = v.workdir('sw-units-convert')
    src = v.copy_project(project, work / 'src')
    verdict = v.Verdict(keep)
    script = src / 'converti.py'
    if not script.is_file():
        verdict.fail('converti.py is missing from the delivered project')
        verdict.finish('nothing to run')
    rng = random.Random(7310)

    cases = [('request example', EXAMPLE.rstrip('\n').split('\n'), EXAMPLE_OUT), ('empty input', [], None),
             ('blank lines only', ['', '  ', ''], None)]
    fixed = ['0 C in K', '0 K in C', '-273.15 C in K', '32 F in C', '98,6 °F in K', '1 mi in km', '1 in in cm',
             '1 lb in oz', '0 F in °F', '1000 t in mg', '5 m in m', '1 yd in ft', '-0,5 K in F']
    cases.append(('boundary conversions', fixed, None))
    cases.append(('all valid', [valid_line(rng)[0] for _ in range(300)], None))
    for index in range(8):
        cases.append((f'mixed-{index}', generate(rng, rng.randint(10, 200), rng.choice([0.1, 0.3, 0.6])), None))
    cases.append(('errors only', [error_line(rng) for _ in range(40)], None))
    cases.append(('5000 lines', generate(rng, 5000, 0.1), None))

    total = 0
    for name, lines, example_out in cases:
        total += sum(1 for l in lines if l.strip())
        check_case(verdict, name, lines, script, work, example_out)
    verdict.finish(f'{len(cases)} inputs, {total} request lines (example, temperatures with offsets, decimal comma, '
                   f'unknown/incompatible units, malformed lines, 5000-line input) with exit codes')


if __name__ == '__main__':
    main()

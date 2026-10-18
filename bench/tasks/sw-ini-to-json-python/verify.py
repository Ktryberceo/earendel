#!/usr/bin/env python3
"""L3 for sw-ini-to-json-python: `python3 ini2json.py file.ini` on hidden INI files (6 written by
hand, 40 generated with a fixed seed: nested and repeated sections, duplicate keys, inline comments,
quoted values with every escape, type inference edge cases, Unicode) compared with the verifier's
own converter, and 13 malformed files whose first bad line must be reported on stderr with exit 1
and nothing on stdout."""
import json
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

PART = r'[A-Za-z0-9_-]+'


class Bad(Exception):
    def __init__(self, line):
        self.line = line


def typed(text):
    if text == 'true' or text == 'false':
        return text == 'true'
    if re.fullmatch(r'-?(?:0|[1-9]\d*)', text, re.A):
        return int(text)
    if re.fullmatch(r'-?(?:0|[1-9]\d*)\.\d+', text, re.A):
        return float(text)
    return text


def value_of(text, line):
    if not text.startswith('"'):
        match = re.search(r'(?:^|(?<=[ \t]))[;#]', text)
        return typed((text[:match.start()] if match else text).rstrip(' \t'))
    match = re.match(r'"((?:[^"\\]|\\.)*)"(.*)$', text, re.S)
    if not match:
        raise Bad(line)
    body, rest = match.groups()
    if any(escaped not in '"\\nt' for escaped in re.findall(r'\\(.)', body, re.S)):
        raise Bad(line)
    rest = rest.strip(' \t')
    if rest and rest[0] not in ';#':
        raise Bad(line)
    return re.sub(r'\\(.)', lambda m: {'n': '\n', 't': '\t'}.get(m.group(1), m.group(1)), body)


def truth(source):
    """JSON text, or the number of the first bad line."""
    root = {}
    here = root
    try:
        for number, raw in enumerate(source.split('\n'), 1):
            line = raw.strip(' \t')
            if line == '' or line[0] in ';#':
                continue
            section = re.fullmatch(rf'\[({PART}(?:\.{PART})*)\]', line, re.A)
            if section:
                here = root
                for part in section.group(1).split('.'):
                    if part in here and not isinstance(here[part], dict):
                        raise Bad(number)
                    here = here.setdefault(part, {})
                continue
            if '=' not in line:
                raise Bad(number)
            key, rest = line.split('=', 1)
            key = key.strip(' \t')
            if not re.fullmatch(PART, key, re.A):
                raise Bad(number)
            value = value_of(rest.strip(' \t'), number)
            if key not in here:
                here[key] = value
            elif isinstance(here[key], dict):
                raise Bad(number)
            elif isinstance(here[key], list):
                here[key].append(value)
            else:
                here[key] = [here[key], value]
    except Bad as error:
        return error.line
    return json.dumps(root, indent=2, ensure_ascii=False) + '\n'


HAND = {
    'the request example': 'nome = demo   ; commento\n[server]\nporta = 8080\n[db.principale]\nhost = "db.local"\n'
                           'tag = a\ntag = b\n[server]\ndebug = true\nrapporto = 0.50\n',
    'escapes and backslashes': 'path = "C:\\\\new\\\\table"\nmsg = "ciao \\"mondo\\"\\n\\tfine \\\\ ok"\n'
                               'raw = C:\\new  # not an escape outside quotes\nlit = "\\\\n is not a newline"\n',
    'type inference edge cases': '[tipi]\na = 007\nb = -0.5\nc = 1.\nd = .5\ne = +1\nf = 1e3\ng = True\nh = false\n'
                                 'i = "42"\nj = -12\nk = 10.000\nl =\nm = 0\nn = 12345678901234567890\n',
    'inline comments': 'a = x;y\nb = x ; y\nc = x\t#tab\nd = #tutto commento\ne = "q" # c\nf = "q";c\n'
                       'url = http://h/p?x=1#frag\ng = a = b\n  h   =   spazi   interni   \n',
    'only comments': '; niente\n# ancora niente\n\n   \n',
    'nested, repeated sections and three duplicates': 'top = 1\n[a.b.c]\nx = 1\n[a]\ny = città\n[a.b]\nz = 2\n'
                                                     '[a.b.c]\nx = 2\nx = "tre"\n[vuota]\n[a]\ny = 2.25\n',
}

BAD = [
    ('a section header without the closing bracket', 'a = 1\n[ok]\n[server\nb = 2\n'),
    ('an empty section part', '[a..b]\nk = 1\n'),
    ('a space in a section name', '; c\n[a b]\n'),
    ('a line with no "="', '[s]\nk = 1\nchiave senza uguale\n'),
    ('a space in a key', 'my key = 1\n'),
    ('an empty key', '[s]\n= 5\n'),
    ('an unknown escape', 'a = 1\nmsg = "ciao \\q"\n'),
    ('an unclosed quote', '\nmsg = "non chiusa\nb = 2\n'),
    ('a backslash before the last quote', 'msg = "fine\\"\n'),
    ('text after the closing quote', 'msg = "x" extra\n'),
    ('a key later used as a section', 'x = 1\ny = 2\n; c\n[x]\nz = 3\n'),
    ('a section later used as a key', '[a.b]\nk = 1\n[a]\nj = 2\nb = 3\n'),
    ('the first of two errors after comments and blank lines',
     '# intestazione\n\n[ok]\nk = 1\n\n; nota\nriga rotta\n[x y]\n'),
]

SECTIONS = ['app', 'app.db', 'app.db.replica', 'log', 'net-1', 'x_y.z', 'app.cache']
KEYS = ['host', 'port', 'debug', 'name', 'tag', 'ratio', 'path', 'msg', 'k-1', 'K_2']
CHARS = 'abc XYZ;#="\\\n\tnàé→1'


def random_value(rng):
    kind = rng.randrange(9)
    if kind == 0:
        return str(rng.randint(-5000, 5000))
    if kind == 1:
        return f'{rng.randint(-99, 99)}.{rng.randint(0, 999):0{rng.randint(1, 3)}d}'
    if kind == 2:
        return rng.choice(['true', 'false', 'True', 'yes', '01', '-0.', '1.5.2'])
    if kind in (3, 4):
        text = ''.join(rng.choice(CHARS) for _ in range(rng.randint(0, 14)))
        text = text.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n').replace('\t', '\\t')
        return f'"{text}"' + rng.choice(['', ' ', ' ; nota', '\t# nota'])
    words = ''.join(rng.choice('abcdefgh ;#=àé') for _ in range(rng.randint(0, 12))).strip()
    words = re.sub(r'^[";#]+', '', words).lstrip()
    return words + rng.choice(['', '   ', ' ; commento', '\t#x'])


def random_file(rng):
    lines = []
    for _ in range(rng.randint(5, 40)):
        roll = rng.random()
        if roll < 0.15:
            lines.append(f'[{rng.choice(SECTIONS)}]')
        elif roll < 0.25:
            lines.append(rng.choice(['', '; commento', '# altro', '   ', '\t; rientrato']))
        else:
            space = rng.choice(['', ' ', '  ', '\t'])
            lines.append(f'{rng.choice(["", " ", chr(9)])}{rng.choice(KEYS)}{space}={space}{random_value(rng)}')
    return '\n'.join(lines) + rng.choice(['\n', ''])


def main():
    project, keep = v.arguments()
    work = v.workdir('sw-ini-json')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.py',))
    script = src / 'ini2json.py'
    if not script.is_file():
        verdict.fail('there is no ini2json.py in the project')
        verdict.finish('nothing to run')
    rng = random.Random(3307)
    cases = list(HAND.items()) + [(f'generated file {i + 1}', random_file(rng)) for i in range(40)] + BAD
    data = work / 'data'
    data.mkdir()
    for index, (name, source) in enumerate(cases):
        expected = truth(source)
        path = data / f'case{index}.ini'
        path.write_text(source, encoding='utf-8')
        result = v.run(v.python_argv(script, path), work, cwd=src, timeout=20)
        if result.timed_out:
            verdict.fail(f'{name}: no answer within 20 s')
            continue
        if isinstance(expected, str):
            if result.code != 0:
                verdict.fail(f'{name}: exit {result.code} instead of 0: {result.tail(200)}')
            elif result.text != expected and v.normalize(result.text) != v.normalize(expected):
                verdict.save(f'case{index}.ini', source)
                verdict.save(f'case{index}.got', result.stdout)
                verdict.fail(f'{name}: JSON differs at ' + v.first_difference(result.text, expected))
            continue
        errors = result.stderr.decode('utf-8', 'replace').splitlines()
        prefix = f'errore alla riga {expected}:'
        if result.code != 1:
            verdict.fail(f'{name}: exit {result.code} instead of 1 (stdout {result.text[:80]!r})')
        elif result.stdout.strip():
            verdict.fail(f'{name}: printed {result.text[:60]!r} on stdout instead of nothing')
        elif not any(line.startswith(prefix) for line in errors):
            verdict.fail(f'{name}: stderr {errors[-1:]!r} has no line starting with {prefix!r}')
    verdict.finish(f'{len(cases) - len(BAD)} INI files converted exactly, {len(BAD)} malformed files with the stated error')


if __name__ == '__main__':
    main()

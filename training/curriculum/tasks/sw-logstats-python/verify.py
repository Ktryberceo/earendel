"""Verifier for sw-logstats-python: runs logstats.py jailed on generated access logs and compares its
report with this file's own Common Log Format parser (written independently, no regex)."""
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'bench' / 'tools'))
import verify_lib as v  # noqa: E402

MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

EXAMPLE = '''10.0.0.1 - - [12/Mar/2026:10:15:32 +0100] "GET /index.html HTTP/1.1" 200 5120
10.0.0.2 - mario [12/Mar/2026:10:15:40 +0100] "GET /logo.png HTTP/1.1" 304 -
10.0.0.1 - - [12/Mar/2026:10:16:01 +0100] "POST /login HTTP/1.1" 302 120
questa riga non è un log
10.0.0.3 - - [12/Mar/2026:10:17:12 +0100] "GET /index.html HTTP/1.1" 200 5120
10.0.0.3 - - [12/Mar/2026:10:17:13 +0100] "GET /manca.html HTTP/1.1" 404 312
'''
EXAMPLE_OUT = '''richieste: 5
byte: 10672
stato 200: 2
stato 302: 1
stato 304: 1
stato 404: 1
top /index.html: 2
top /login: 1
top /logo.png: 1
scartate: 1'''


def ascii_digits(text, length=None):
    return bool(text) and all('0' <= c <= '9' for c in text) and (length is None or len(text) == length)


def valid_date(date):
    # dd/Mon/yyyy:HH:MM:SS +zzzz
    if len(date) != 26 or date[2] != '/' or date[6] != '/' or date[11] != ':' or date[14] != ':' \
            or date[17] != ':' or date[20] != ' ':
        return False
    return (ascii_digits(date[0:2]) and date[3:6] in MONTHS and ascii_digits(date[7:11])
            and ascii_digits(date[12:14]) and ascii_digits(date[15:17]) and ascii_digits(date[18:20])
            and date[21] in '+-' and ascii_digits(date[22:26]))


def parse(line):
    parts = line.split(' ', 3)
    if len(parts) != 4 or not all(parts[:3]):
        return None
    rest = parts[3]
    if not rest.startswith('['):
        return None
    close = rest.find(']')
    if close < 0 or not valid_date(rest[1:close]):
        return None
    rest = rest[close + 1:]
    if not rest.startswith(' "'):
        return None
    end = rest.find('"', 2)
    if end < 0:
        return None
    request = rest[2:end].split(' ')
    if len(request) != 3 or not all(request):
        return None
    tail = rest[end + 1:].split(' ')
    if len(tail) != 3 or tail[0] != '':
        return None
    status, size = tail[1], tail[2]
    if not ascii_digits(status, 3) or not (size == '-' or ascii_digits(size)):
        return None
    return request[1], int(status), 0 if size == '-' else int(size)


def truth(text):
    requests = total = skipped = 0
    statuses, paths = Counter(), Counter()
    for line in text.split('\n'):
        if not line.strip():
            continue
        parsed = parse(line)
        if parsed is None:
            skipped += 1
            continue
        path, status, size = parsed
        requests += 1
        total += size
        statuses[status] += 1
        paths[path] += 1
    out = [f'richieste: {requests}', f'byte: {total}']
    out += [f'stato {s}: {statuses[s]}' for s in sorted(statuses)]
    ranked = sorted(paths, key=lambda p: (-paths[p], p))[:3]
    out += [f'top {p}: {paths[p]}' for p in ranked]
    out.append(f'scartate: {skipped}')
    return '\n'.join(out)


def date(rng):
    return (f'{rng.randint(1, 28):02d}/{rng.choice(MONTHS)}/{rng.randint(2019, 2027)}:'
            f'{rng.randint(0, 23):02d}:{rng.randint(0, 59):02d}:{rng.randint(0, 59):02d} '
            f'{rng.choice("+-")}{rng.choice(["0000", "0100", "0200", "0530", "0800"])}')


def valid_line(rng, paths, path=None):
    host = rng.choice(['10.0.0.%d' % rng.randint(1, 254), '192.168.1.%d' % rng.randint(1, 254),
                       'host%d.example.org' % rng.randint(1, 40), '::1'])
    user = rng.choice(['-', '-', '-', 'mario', 'anna', 'luca_b'])
    method = rng.choice(['GET', 'GET', 'GET', 'POST', 'HEAD', 'PUT', 'DELETE'])
    status = rng.choice([200, 200, 200, 201, 204, 301, 302, 304, 400, 401, 403, 404, 404, 500, 503])
    size = '-' if rng.random() < 0.15 else str(rng.choice([0, rng.randint(1, 999), rng.randint(1000, 2_000_000)]))
    return (f'{host} - {user} [{date(rng)}] "{method} {path or rng.choice(paths)} '
            f'{rng.choice(["HTTP/1.0", "HTTP/1.1", "HTTP/2.0"])}" {status} {size}')


def malformed_line(rng, paths):
    good = valid_line(rng, paths)
    kind = rng.randrange(9)
    if kind == 0:
        return rng.choice(['questa riga non è un log', '-- server restarted --', 'GET /index.html', '???'])
    if kind == 1:
        return good[:good.index(']') + 1]                      # truncated after the date
    if kind == 2:
        head, _, size = good.rpartition(' ')
        return f'{head.rpartition(" ")[0]} {rng.choice(["2000", "OK", "20"])} {size}'  # bad status
    if kind == 3:
        return good.rpartition(' ')[0] + ' ' + rng.choice(['12kb', '1.5', 'n/a'])   # bad bytes
    if kind == 4:
        return good.replace(' HTTP/1.1"', '"').replace(' HTTP/1.0"', '"').replace(' HTTP/2.0"', '"')  # 2-part request
    if kind == 5:
        return good.replace('"', '', 1)                       # missing opening quote
    if kind == 6:
        start = good.index('[') + 4
        return good[:start] + rng.choice(['Foo', 'mar', 'Xyz']) + good[start + 3:]  # bad month
    if kind == 7:
        return good + ' extra'                                  # extra field
    return good.replace('[', '', 1).replace(']', '', 1)        # date without brackets


def generate(rng, lines, pool_size, malformed_rate, blank_rate=0.02):
    paths = ['/', '/index.html', '/about', '/logo.png', '/api/v1/items', '/cerca?q=1', '/cerca',
             '/static/app.js', '/login', '/contatti', '/a', '/b', '/z/zeta', '/favicon.ico'][:pool_size]
    out = []
    for _ in range(lines):
        r = rng.random()
        if r < blank_rate:
            out.append(rng.choice(['', '   ']))
        elif r < blank_rate + malformed_rate:
            out.append(malformed_line(rng, paths))
        else:
            out.append(valid_line(rng, paths))
    return '\n'.join(out) + '\n'


def tie_case(rng):
    # Equal counts whose first appearance is in reverse alphabetical order.
    paths = ['/zeta', '/mela', '/beta', '/alfa']
    lines = [valid_line(rng, paths, '/zeta') for _ in range(4)]
    for p in ('/mela', '/beta', '/alfa'):
        lines += [valid_line(rng, paths, p) for _ in range(3)]
    rng.shuffle(lines[4:])
    return '\n'.join(lines) + '\n'


def main():
    project, keep = v.arguments()
    work = v.workdir('sw-logstats')
    src = v.copy_project(project, work / 'src')
    verdict = v.Verdict(keep)
    script = src / 'logstats.py'
    if not script.is_file():
        verdict.fail('logstats.py is missing from the delivered project')
        verdict.finish('nothing to run')
    data = work / 'data'
    data.mkdir()

    def run_on(name, text):
        path = data / name
        path.write_text(text, encoding='utf-8')
        return v.run(v.python_argv(script, path), work, timeout=60)

    cases = [('example.log', EXAMPLE, EXAMPLE_OUT), ('empty.log', '', truth('')),
             ('blank.log', '\n   \n\n', truth('\n   \n\n'))]
    rng = random.Random(20261026)
    cases.append(('ties.log', tie_case(rng), None))
    cases.append(('two-paths.log', generate(rng, 12, 2, 0.1), None))
    cases.append(('only-malformed.log', '\n'.join(malformed_line(rng, ['/x']) for _ in range(30)) + '\n', None))
    for index in range(10):
        cases.append((f'random-{index}.log', generate(rng, rng.randint(20, 400), rng.randint(3, 14),
                                                     rng.choice([0.0, 0.05, 0.2])), None))
    cases.append(('big.log', generate(rng, 40000, 14, 0.03), None))

    for name, text, expected in cases:
        expected = expected if expected is not None else truth(text)
        result = run_on(name, text)
        lines = text.count('\n')
        if result.timed_out:
            verdict.fail(f'on a {lines}-line log ({name}) the program did not finish within 60 s')
            continue
        if result.code != 0:
            verdict.fail(f'on a {lines}-line log ({name}) the program exited with code {result.code}: {result.tail()}')
            continue
        got = v.normalize(result.text)
        if got != expected:
            verdict.fail(f'on a {lines}-line log ({name}) the report differs: {v.first_difference(got, expected)}')

    missing = v.run(v.python_argv(script, data / 'non-esiste.log'), work)
    verdict.check(missing.code == 1, f'for a file that does not exist the exit code was {missing.code}, expected 1')
    verdict.check(missing.stderr.strip() != b'', 'for a file that does not exist nothing was written on stderr')
    verdict.check('richieste' not in missing.text, 'for a file that does not exist a report was printed anyway')
    no_arg = v.run(v.python_argv(script), work)
    verdict.check(no_arg.code == 1, f'without arguments the exit code was {no_arg.code}, expected 1')
    verdict.check(no_arg.stderr.strip() != b'', 'without arguments nothing was written on stderr')

    verdict.finish(f'{len(cases)} logs (request example, empty, ties, malformed lines of 9 kinds, '
                   f'40000 lines) plus missing file and missing argument')


if __name__ == '__main__':
    main()

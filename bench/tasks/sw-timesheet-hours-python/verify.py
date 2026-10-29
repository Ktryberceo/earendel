#!/usr/bin/env python3
"""L3 for sw-timesheet-hours-python: `python3 ore.py presenze.txt` on hidden timesheets compared
with the verifier's own calculator. A program whose report does not follow its input must fail
with what a user would have seen, so besides 8 hand-written files, 40 generated with a fixed seed
and a year-long file, it runs 20 pairs of files that differ by one minute, one date or one interval
moved, and checks both members exactly. 15 malformed files check exit 1, empty stdout and the line
number of the first bad line."""
import calendar
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

DATE = re.compile(r'(\d{4})-(\d{2})-(\d{2})', re.A)
SPAN = re.compile(r'(\d{2}):(\d{2})-(\d{2}):(\d{2})', re.A)
EXAMPLE = '# ottobre\n2026-10-06 09:00-13:00 14:00-18:30\n2026-10-05 08:45-12:30\n2026-10-05 13:15-17:00\n'
EXAMPLE_REPORT = '2026-10-05 7:30\n2026-10-06 8:30\ntotale 16:00\nstraordinario 0:30\n'


def duration(minutes):
    return f'{minutes // 60}:{minutes % 60:02d}'


def real_date(text):
    match = DATE.fullmatch(text)
    if not match:
        return False
    year, month, day = map(int, match.groups())
    return year >= 1 and 1 <= month <= 12 and 1 <= day <= calendar.monthrange(year, month)[1]


def truth(source):
    """The report text, or the number of the first bad line."""
    days = {}
    for number, raw in enumerate(source.split('\n'), 1):
        line = raw.strip(' \t')
        if not line or line.startswith('#'):
            continue
        fields = re.split(r'[ \t]+', line)
        if not real_date(fields[0]) or len(fields) < 2:
            return number
        spans = days.setdefault(fields[0], [])
        for token in fields[1:]:
            match = SPAN.fullmatch(token)
            if not match:
                return number
            h1, m1, h2, m2 = map(int, match.groups())
            if h1 > 23 or h2 > 23 or m1 > 59 or m2 > 59:
                return number
            start, end = h1 * 60 + m1, h2 * 60 + m2
            if end <= start or any(start < b and a < end for a, b in spans):
                return number
            spans.append((start, end))
    totals = {date: sum(b - a for a, b in spans) for date, spans in days.items()}
    lines = [f'{date} {duration(total)}' for date, total in sorted(totals.items())]
    lines.append(f'totale {duration(sum(totals.values()))}')
    lines.append(f'straordinario {duration(sum(max(0, t - 480) for t in totals.values()))}')
    return '\n'.join(lines) + '\n'


HAND = {
    'the request example': EXAMPLE,
    'leap days and a month boundary': '2028-02-29 08:00-12:00\n2028-03-01 08:00-17:30\n2028-02-28 22:00-23:59\n'
                                      '2026-12-31 10:00-11:00\n2027-01-01 10:00-10:01\n',
    'exactly 8 hours and 8 hours 1 minute': '2026-11-02 09:00-13:00 14:00-18:00\n2026-11-03 09:00-13:00 14:00-18:01\n',
    'a whole day': '2026-11-04 00:00-23:59\n',
    'a date repeated on lines far apart': '2026-10-01 09:00-10:00\n2026-10-02 09:00-17:00\n# pausa\n'
                                          '2026-10-03 07:30-19:45\n2026-10-01 10:00-12:15\n\n2026-10-02 17:00-17:20\n'
                                          '2026-10-01 13:00-19:01\n',
    'tabs, spaces and touching intervals': '   2026-09-14\t09:00-12:00   12:00-13:00\t\t13:00-13:05  \n'
                                           '\t# commento rientrato\n2026-09-15 06:00-06:30\t\n',
    'only comments and blank lines': '# niente\n\n   \n\t# ancora niente\n',
    'no final newline': '2026-10-06 09:00-13:00 14:00-18:30\n2026-10-05 08:45-12:30',
}

BAD = [
    ('a day that does not exist (29 February 2026)', '2026-02-28 09:00-10:00\n2026-02-29 09:00-10:00\n'),
    ('month 13', '# x\n2026-13-01 09:00-10:00\n'),
    ('a date written with slashes', '2026/10/05 09:00-10:00\n'),
    ('hour 24', '2026-10-05 09:00-12:00\n2026-10-06 18:00-24:00\n'),
    ('minute 60', '2026-10-05 09:60-10:00\n'),
    ('an interval that ends when it starts', '2026-10-05 10:00-10:00\n'),
    ('an interval that ends before it starts', '2026-10-05 08:00-09:00\n2026-10-05 18:00-09:00\n'),
    ('a date without intervals', '2026-10-05 09:00-10:00\n2026-10-06\n'),
    ('a one-digit hour', '2026-10-05 9:00-12:00\n'),
    ('intervals without a date', '\n09:00-12:00 13:00-17:00\n'),
    ('an overlap with a line far above', '2026-10-05 09:00-12:00\n2026-10-06 09:00-12:00\n# c\n'
                                         '2026-10-07 09:00-10:00\n2026-10-05 11:59-13:00\n'),
    ('an overlap inside one line', '2026-10-05 09:00-12:00 14:00-18:00 17:00-19:00\n'),
    ('an interval inside another', '2026-10-05 08:00-18:00\n2026-10-05 12:00-13:00\n'),
    ('a comment after the intervals', '2026-10-05 09:00-12:00 # mattina\n'),
    ('the first of two errors after comments and blank lines',
     '# intestazione\n\n2026-10-05 09:00-12:00\n\n# nota\n2026-10-06 12:00-11:00\n2026-02-30 09:00-10:00\n'),
]


def render(entries):
    """entries: [('raw', text)] or [('day', date, [(start, end)], separator, indent)]."""
    out = []
    for entry in entries:
        if entry[0] == 'raw':
            out.append(entry[1])
            continue
        _, date, spans, separator, indent = entry
        tokens = [f'{a // 60:02d}:{a % 60:02d}-{b // 60:02d}:{b % 60:02d}' for a, b in spans]
        out.append(indent + separator.join([date, *tokens]))
    return '\n'.join(out) + '\n'


def random_entries(rng, lines=None, dates=None):
    dates = dates or [f'2026-{m:02d}-{d:02d}' for m, d in ((10, 28), (10, 29), (10, 30), (10, 31), (11, 1),
                                                         (11, 2), (11, 3), (2, 27), (2, 28), (3, 1))]
    taken = {}
    entries = []
    for _ in range(lines or rng.randint(3, 25)):
        if rng.random() < 0.12:
            entries.append(('raw', rng.choice(['', '# nota', '   ', '\t# rientrato', '#'])))
            continue
        date = rng.choice(dates)
        spans = []
        for _ in range(rng.randint(1, 3)):
            for _ in range(20):
                start = rng.randrange(0, 1430)
                end = min(1439, start + rng.randint(1, 330))
                if not any(start < b and a < end for a, b in taken.get(date, []) + spans):
                    spans.append((start, end))
                    break
        if spans:
            taken.setdefault(date, []).extend(spans)
            entries.append(('day', date, spans, rng.choice([' ', '  ', '\t', ' \t ']), rng.choice(['', '', ' ', '\t'])))
    return entries


def year_entries(rng):
    days = [f'2027-{m:02d}-{d:02d}' for m in range(1, 13) for d in range(1, calendar.monthrange(2027, m)[1] + 1)]
    return random_entries(rng, lines=1500, dates=days)


def perturb(rng, entries):
    """A copy that differs in one small, valid way, and how a user would describe the change."""
    days = [i for i, entry in enumerate(entries) if entry[0] == 'day']
    for _ in range(200):
        index = rng.choice(days)
        _, date, spans, separator, indent = entries[index]
        changed = list(entries)
        kind = rng.randrange(3)
        if kind == 0:   # one minute later or earlier at the end of one interval
            which = rng.randrange(len(spans))
            a, b = spans[which]
            new = list(spans)
            new[which] = (a, b + rng.choice((-1, 1)))
            changed[index] = ('day', date, new, separator, indent)
        elif kind == 1:   # the same line under the next or previous date
            year, month, day = map(int, date.split('-'))
            day += rng.choice((-1, 1))
            if not 1 <= day <= calendar.monthrange(year, month)[1]:
                continue
            changed[index] = ('day', f'{year:04d}-{month:02d}-{day:02d}', spans, separator, indent)
        else:   # one interval moved by up to an hour, keeping its length
            which = rng.randrange(len(spans))
            a, b = spans[which]
            shift = rng.choice((-60, -15, -5, 5, 15, 60))
            new = list(spans)
            new[which] = (a + shift, b + shift)
            changed[index] = ('day', date, new, separator, indent)
        before, after = render(entries), render(changed)
        if isinstance(truth(after), str) and truth(after) != truth(before):
            line = render(entries[:index + 1]).count('\n')
            old, new = render([entries[index]]).strip(), render([changed[index]]).strip()
            return changed, f'line {line} {old!r} became {new!r}'
    raise RuntimeError('no valid perturbation found')


def main():
    project, keep = v.arguments()
    work = v.workdir('sw-timesheet')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.py',))
    script = src / 'ore.py'
    if not script.is_file():
        verdict.fail('there is no ore.py in the project')
        verdict.finish('nothing to run')
    data = work / 'data'
    data.mkdir()
    counter = iter(range(10 ** 6))

    def report(name, source):
        """(stdout text, result) of the delivered program on `source`, or None after a failure."""
        index = next(counter)
        path = data / f'case{index}.txt'
        path.write_text(source, encoding='utf-8')
        result = v.run(v.python_argv(script, path), work, cwd=src, timeout=20)
        if result.timed_out:
            verdict.fail(f'{name}: no answer within 20 s')
            return None
        expected = truth(source)
        if isinstance(expected, int):
            errors = result.stderr.decode('utf-8', 'replace').splitlines()
            prefix = f'errore alla riga {expected}:'
            if result.code != 1:
                verdict.fail(f'{name}: exit {result.code} instead of 1 (stdout {result.text[:80]!r})')
            elif result.stdout.strip():
                verdict.fail(f'{name}: printed {result.text[:60]!r} on stdout instead of nothing')
            elif not any(line.startswith(prefix) for line in errors):
                verdict.fail(f'{name}: stderr {errors[-1:]!r} has no line starting with {prefix!r}')
            return None
        if result.code != 0:
            verdict.fail(f'{name}: exit {result.code} instead of 0: {result.tail(200)}')
            return None
        observed[name] = (v.normalize(result.text), v.normalize(expected))
        if result.text != expected and v.normalize(result.text) != v.normalize(expected):
            verdict.save(f'case{index}.txt', source)
            verdict.save(f'case{index}.got', result.stdout)
            if v.normalize(result.text) == v.normalize(EXAMPLE_REPORT):
                verdict.fail(f'{name}: printed the request example\'s report ("totale 16:00") for a different '
                             f'timesheet; expected {v.normalize(expected).splitlines()[-2]!r}')
            else:
                verdict.fail(f'{name}: report differs at ' + v.first_difference(result.text, expected))
        return v.normalize(result.text)

    observed = {}
    rng = random.Random(28102026)
    singles = list(HAND.items()) + [(f'generated timesheet {i + 1}', render(random_entries(rng))) for i in range(40)]
    singles.append(('a year of 1500 lines', render(year_entries(rng))))
    for name, source in singles:
        report(name, source)

    pairs, unchanged = 0, []
    for i in range(20):
        entries = random_entries(rng, lines=rng.randint(4, 14))
        if not any(entry[0] == 'day' for entry in entries):
            continue
        changed, change = perturb(rng, entries)
        name = f'pair {i + 1}'
        first, second = report(f'{name} (original)', render(entries)), report(f'{name} ({change})', render(changed))
        pairs += 1
        if first is not None and first == second:
            before, after = truth(render(entries)).splitlines(), truth(render(changed)).splitlines()
            at = next((i for i, (x, y) in enumerate(zip(before, after)) if x != y), min(len(before), len(after)))
            show = lambda lines: repr(lines[at]) if at < len(lines) else 'no line'
            unchanged.append(f'{name}: the same report for two timesheets that differ only where {change}; '
                             f'a user correcting that line saw nothing change '
                             f'(report line {at + 1} should go from {show(before)} to {show(after)})')
    for message in reversed(unchanged[:2]):
        verdict.problems.insert(0, message)

    outputs = {got for got, _ in observed.values()}
    truths = {expected for _, expected in observed.values()}
    if len(observed) >= 3 and len(outputs) == 1 and len(truths) > 1:
        verdict.problems.insert(0, f'printed the same report for all {len(observed)} different timesheets '
                                   f'({next(iter(outputs)).splitlines()[-2]!r}): the output does not depend on the file')
    for name, source in BAD:
        report(name, source)
    verdict.finish(f'{len(singles)} timesheets and {pairs} pairs of slightly different ones, each report exact; '
                   f'{len(BAD)} malformed files, each refused at its first bad line'
                   if not verdict.problems else
                   f'{len(singles)} timesheets, {pairs} pairs of slightly different ones, {len(BAD)} malformed files')


if __name__ == '__main__':
    main()

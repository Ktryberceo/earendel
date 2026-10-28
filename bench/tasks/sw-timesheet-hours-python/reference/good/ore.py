"""Hours worked per day from a timesheet: python3 ore.py presenze.txt"""
import datetime
import re
import sys

DATE = re.compile(r'\d{4}-\d{2}-\d{2}', re.ASCII)
INTERVAL = re.compile(r'([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)', re.ASCII)
DAY_LIMIT = 8 * 60


class InvalidLine(Exception):
    pass


def parse_date(text):
    if not DATE.fullmatch(text):
        raise InvalidLine(f'data non valida: {text!r}')
    try:
        return datetime.date(int(text[:4]), int(text[5:7]), int(text[8:10]))
    except ValueError:
        raise InvalidLine(f'data inesistente: {text}') from None


def parse_interval(text):
    match = INTERVAL.fullmatch(text)
    if not match:
        raise InvalidLine(f'intervallo non valido: {text!r}')
    h1, m1, h2, m2 = (int(group) for group in match.groups())
    start, end = h1 * 60 + m1, h2 * 60 + m2
    if end <= start:
        raise InvalidLine(f'la fine non viene dopo l\'inizio: {text}')
    return start, end


def read_timesheet(lines):
    """{date: [(start, end), ...]} in minutes since midnight; raises (line number, reason)."""
    days = {}
    for number, raw in enumerate(lines, 1):
        line = raw.strip(' \t')
        if not line or line.startswith('#'):
            continue
        fields = line.replace('\t', ' ').split(' ')
        fields = [field for field in fields if field]
        try:
            date = parse_date(fields[0])
            if len(fields) == 1:
                raise InvalidLine('nessun intervallo')
            intervals = days.setdefault(date, [])
            for text in fields[1:]:
                start, end = parse_interval(text)
                for other_start, other_end in intervals:
                    if start < other_end and other_start < end:
                        raise InvalidLine(f'{text} si sovrappone a un intervallo già letto per {date}')
                intervals.append((start, end))
        except InvalidLine as error:
            raise SystemExit(f'errore alla riga {number}: {error}')
    return days


def hours(minutes):
    return f'{minutes // 60}:{minutes % 60:02d}'


def report(days):
    worked = {date: sum(end - start for start, end in intervals) for date, intervals in days.items()}
    lines = [f'{date.isoformat()} {hours(minutes)}' for date, minutes in sorted(worked.items())]
    lines.append(f'totale {hours(sum(worked.values()))}')
    lines.append(f'straordinario {hours(sum(max(0, minutes - DAY_LIMIT) for minutes in worked.values()))}')
    return '\n'.join(lines) + '\n'


def main(argv):
    if len(argv) != 2:
        sys.stderr.write('uso: python3 ore.py presenze.txt\n')
        return 2
    with open(argv[1], encoding='utf-8') as handle:
        lines = handle.read().split('\n')
    try:
        days = read_timesheet(lines)
    except SystemExit as error:
        sys.stderr.write(f'{error}\n')
        return 1
    sys.stdout.write(report(days))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))

# DEFECT: ties among the top paths keep first-appearance order (Counter.most_common) instead of alphabetical order.
"""Statistiche su un log di accesso in Common Log Format."""
import re
import sys
from collections import Counter

MONTHS = 'Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec'
LINE = re.compile(
    r'^(\S+) (\S+) (\S+) '
    r'\[\d{2}/(?:' + MONTHS + r')/\d{4}:\d{2}:\d{2}:\d{2} [+-]\d{4}\] '
    r'"(\S+) (\S+) (\S+)" '
    r'(\d{3}) (\d+|-)$'
)


def parse_line(line):
    """(path, status, bytes) for a valid line, None for a malformed one."""
    match = LINE.match(line)
    if not match:
        return None
    path, status, size = match.group(5), int(match.group(7)), match.group(8)
    return path, status, 0 if size == '-' else int(size)


def top_paths(counts, n=3):
    return counts.most_common(n)


def summarize(lines):
    requests = total_bytes = skipped = 0
    statuses, paths = Counter(), Counter()
    for raw in lines:
        line = raw.rstrip('\r\n')
        if not line.strip():
            continue
        parsed = parse_line(line)
        if parsed is None:
            skipped += 1
            continue
        path, status, size = parsed
        requests += 1
        total_bytes += size
        statuses[status] += 1
        paths[path] += 1
    out = [f'richieste: {requests}', f'byte: {total_bytes}']
    out += [f'stato {code}: {statuses[code]}' for code in sorted(statuses)]
    out += [f'top {path}: {count}' for path, count in top_paths(paths)]
    out.append(f'scartate: {skipped}')
    return out


def main(argv):
    if len(argv) != 2:
        print('uso: python logstats.py <file di log>', file=sys.stderr)
        return 1
    try:
        with open(argv[1], encoding='utf-8', errors='replace') as handle:
            report = summarize(handle)
    except OSError as error:
        print(f'errore: impossibile leggere {argv[1]}: {error.strerror}', file=sys.stderr)
        return 1
    print('\n'.join(report))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))

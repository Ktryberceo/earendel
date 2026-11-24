"""Check published row identities, verdict counts and optional ZIP contents."""
import argparse
from collections import Counter
import csv
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
SERIES = [
    ('Historical-256K-first-attempts.csv', ('label', 'task'), 'verdict', {'pass': 31, 'fail': 17}),
    ('Benchmark-32K-EN.csv', ('model', 'quant', 'mtp_setting'), 'outcome', {'pass': 9, 'fail': 6, 'timeout': 3}),
    ('MTP-evidence-EN.csv', ('model', 'quant'), 'variant_oracle', {'pass': 3, 'fail': 3, 'timeout': 1}),
    ('Routing-evidence-EN.csv', ('director', 'task'), 'outcome', {'pass': 5, 'fail': 1}),
    ('Light-Heavy-EN.csv', ('worker', 'quant', 'condition'), 'repeat_verdict', {'pass': 2, 'fail': 1, 'incomplete': 1}),
]


def check(archive):
    for name, key, outcome, expected in SERIES:
        path = ROOT / name
        with path.open(newline='', encoding='utf-8') as file:
            rows = list(csv.DictReader(file))
        if len(rows) != len({tuple(r[k] for k in key) for r in rows}):
            raise SystemExit(f'{name}: duplicate configuration or attempt')
        counts = Counter(r[outcome] for r in rows)
        if counts != expected:
            raise SystemExit(f'{name}: observed {counts}, expected {expected}')
        if archive and archive.read(name) != path.read_bytes():
            raise SystemExit(f'{name}: local bytes differ from the public ZIP')
        print(f'{name}: {len(rows)} rows, {dict(counts)}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', nargs='?', type=Path, help='Optional verified Benchmark-data-EN.zip')
    args = parser.parse_args()
    if args.archive:
        with ZipFile(args.archive) as package:
            check(package)
    else:
        check(None)

#!/usr/bin/env python3
"""L3 for chat-csv-country-counts (chat-side command task).

    verify.py --inputs <dir>             writes the attachment (vendite.csv)
    verify.py <out-dir> [--keep <dir>]   judges conteggi.csv left in out/

Truth: a CSV made here with a fixed seed: 400 rows of data,paese,importo,nota, where some
country names are quoted because they contain a comma and many notes contain commas. The truth
counts come from the csv module. conteggi.csv must list every country exactly once with its
count, header paese,righe, sorted by count (ties in any order).
"""
import collections
import csv
import io
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

COUNTRIES = ['Italia', 'Francia', 'Germania', 'Spagna', 'Corea, Repubblica di', 'Bosnia ed Erzegovina',
             'Stati Uniti', 'Congo, Repubblica Democratica del', 'Città del Vaticano', 'Portogallo']
NOTES = ['', 'consegna rapida', 'reso, rimborsato', 'pagato in due rate, saldo a 30 giorni', 'cliente nuovo']


def rows():
    rng = random.Random(20261019)
    weights = [40, 25, 20, 15, 12, 6, 30, 8, 2, 10]
    for index in range(400):
        country = rng.choices(COUNTRIES, weights)[0]
        yield [f'2026-{rng.randint(1, 9):02d}-{rng.randint(1, 28):02d}', country,
               f'{rng.uniform(5, 900):.2f}', rng.choice(NOTES)]


def make_inputs(target):
    target.mkdir(parents=True, exist_ok=True)
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator='\n')
    writer.writerow(['data', 'paese', 'importo', 'nota'])
    writer.writerows(rows())
    (target / 'vendite.csv').write_text(buffer.getvalue(), encoding='utf-8')


def main():
    if sys.argv[1:2] == ['--inputs']:
        make_inputs(Path(sys.argv[2]))
        return
    out, keep = v.arguments()
    verdict = v.Verdict(keep)
    truth = collections.Counter(row[1] for row in rows())
    target = out / 'conteggi.csv'
    if not verdict.check(target.is_file(), 'the chat did not return conteggi.csv'):
        verdict.finish('no conteggi.csv')
    try:
        table = list(csv.reader(io.StringIO(target.read_text(encoding='utf-8-sig'))))
    except (UnicodeError, csv.Error) as error:
        verdict.fail(f'conteggi.csv is not a readable UTF-8 CSV ({error})')
        verdict.finish('unreadable')
    header = [cell.strip().lower() for cell in table[0]] if table else []
    verdict.check(header == ['paese', 'righe'], f'conteggi.csv has header {table[0] if table else "none"}; expected paese,righe')
    body = [row for row in table[1:] if any(cell.strip() for cell in row)]
    counts = {}
    for row in body:
        if len(row) != 2 or not row[1].strip().isdigit():
            verdict.fail(f'conteggi.csv has a malformed row {row}')
            continue
        counts[row[0].strip()] = int(row[1])
    verdict.check(len(body) == len(counts), 'conteggi.csv lists a country more than once')
    for country, number in sorted(truth.items()):
        verdict.check(counts.get(country) == number,
                      f'{country}: conteggi.csv says {counts.get(country, "nothing")}; the CSV has {number} rows')
    extra = sorted(set(counts) - set(truth))
    verdict.check(not extra, f'conteggi.csv lists countries that are not in the CSV: {extra[:5]}')
    values = [int(row[1]) for row in body if len(row) == 2 and row[1].strip().isdigit()]
    verdict.check(values == sorted(values, reverse=True), 'conteggi.csv is not sorted from most to fewest rows')
    verdict.finish(f'{len(truth)} countries counted exactly over 400 rows with quoted, comma-containing names, sorted')


if __name__ == '__main__':
    main()

"""Differential test of pycompat::csv against Python's csv: reader, writer, Sniffer, complex().

Method of tests/test_leggi_dati_parity.py (LEARNINGS 2026-10-23): fuzzed inputs per seed, with the
characters that decide the state machine (quotes, delimiters, bare \\r, \\r\\n, blank lines,
unterminated quotes). Each input must give the same rows, or the same exception and message.
Usage:

    python3 tests/rust_port/csv_diff.py [--count N] [--seed S]

Exit 1 on any difference.
"""
import argparse
import csv
import io
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge  # noqa: E402

CHARS = ['a', 'b', 'x', '1', '2', '0', '.', ',', ',', ';', ';', '\t', ' ', ' ', '"', '"', "'", '\n', '\n',
         '\r', '\r\n', ':', '-', '+', 'e', 'j', '_', '(', ')', 'è', '٣', ' ', '\\', '|', 'é']
CELLS = ['', ' ', 'a', 'abc', 'x y', '1', '12', '3.5', '1e3', '-2', '1+2j', 'nan', 'inf', '1_000', '"q"', "'s'",
         'a"b', "it's", 'è', '٣٤', ' 7 ', '2026-10-25', '5,2', 'a\nb', '']


def error_text(error):
    if isinstance(error, csv.Error):
        return f'Error: {error}'
    if isinstance(error, StopIteration):
        return 'StopIteration'
    return f'{type(error).__name__}: {error}'


def python_reader(text, delimiter=None, sniffed=None):
    try:
        if sniffed:
            class dialect(csv.Dialect):
                lineterminator = '\r\n'
                quoting = csv.QUOTE_MINIMAL
                delimiter = sniffed['delimiter']
                quotechar = sniffed['quotechar']
                doublequote = sniffed['doublequote']
                skipinitialspace = sniffed['skipinitialspace']
            return {'rows': list(csv.reader(io.StringIO(text), dialect))}
        return {'rows': list(csv.reader(io.StringIO(text), delimiter=delimiter))}
    except (csv.Error, ValueError) as error:
        return {'error': error_text(error)}


def python_writer(rows, delimiter, eol, quote_all):
    out = io.StringIO()
    try:
        csv.writer(out, delimiter=delimiter, lineterminator=eol,
                   quoting=csv.QUOTE_ALL if quote_all else csv.QUOTE_MINIMAL).writerows(rows)
    except csv.Error as error:
        return {'error': error_text(error)}
    return {'text': out.getvalue()}


def python_sniff(sample, delimiters):
    try:
        d = csv.Sniffer().sniff(sample, delimiters)
    except csv.Error as error:
        return {'error': error_text(error)}
    return {'delimiter': d.delimiter, 'quotechar': d.quotechar, 'doublequote': bool(d.doublequote),
            'skipinitialspace': bool(d.skipinitialspace)}


def python_has_header(sample):
    try:
        return {'header': csv.Sniffer().has_header(sample)}
    except (csv.Error, ValueError, StopIteration) as error:
        return {'error': error_text(error)}


def python_complex(text):
    try:
        complex(text)
        return True
    except ValueError:
        return False


def noise(rng):
    return ''.join(rng.choice(CHARS) for _ in range(rng.randint(0, 30)))


def table(rng):
    """A text shaped like an export: rows of cells, some quoted, one delimiter, varied line ends."""
    delimiter = rng.choice([',', ';', '\t', ' ', ':', '|'])
    quote = rng.choice(['"', '"', "'"])
    eol = rng.choice(['\n', '\n', '\r\n', '\r'])
    width = rng.randint(1, 5)
    lines = []
    for _ in range(rng.randint(0, 7)):
        cells = []
        for _ in range(width + (rng.random() < 0.15) * rng.choice([-1, 1])):
            cell = rng.choice(CELLS)
            if rng.random() < 0.25:
                cell = quote + cell.replace(quote, quote * 2) + quote
            cells.append(cell)
        sep = delimiter + (' ' if rng.random() < 0.2 else '')
        lines.append(sep.join(cells))
    text = eol.join(lines) + (eol if rng.random() < 0.7 else '')
    if rng.random() < 0.3:
        at = rng.randint(0, len(text))
        text = text[:at] + noise(rng)[:4] + text[at:]
    return text


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--count', type=int, default=12000)
    parser.add_argument('--seed', type=int, default=20261025)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    rust = bridge.shared()
    differences = 0
    counts = dict.fromkeys(('reader', 'writer', 'sniff', 'has_header', 'sniffed_reader', 'complex'), 0)

    def check(kind, want, got, case):
        nonlocal differences
        counts[kind] += 1
        if want != got:
            differences += 1
            if differences <= 30:
                print(kind, repr(case), '\n  python', want, '\n  rust  ', got)

    for _ in range(args.count):
        text = noise(rng) if rng.random() < 0.5 else table(rng)
        for delimiter in (',', ';', '\t'):
            check('reader', python_reader(text, delimiter),
                  rust.call('developer_variants.__csv_reader', {'text': text, 'delimiter': delimiter}), (text, delimiter))
        delimiters = rng.choice([None, None, ',;', ';\t'])
        sniffed = python_sniff(text, delimiters)
        check('sniff', sniffed, rust.call('developer_variants.__csv_sniff', {'sample': text, 'delimiters': delimiters}),
              (text, delimiters))
        check('has_header', python_has_header(text), rust.call('developer_variants.__csv_has_header', {'sample': text}),
              text)
        if 'delimiter' in sniffed and sniffed['delimiter'] != sniffed['quotechar']:
            check('sniffed_reader', python_reader(text, sniffed=sniffed),
                  rust.call('developer_variants.__csv_reader', {'text': text, 'sniffed': sniffed}), (text, sniffed))
        rows = [[rng.choice(CELLS + [noise(rng)[:5]]) for _ in range(rng.randint(0, 4))] for _ in range(rng.randint(0, 4))]
        delimiter, eol, quote_all = rng.choice([',', ';', '\t']), rng.choice(['\n', '\r\n']), rng.random() < 0.3
        check('writer', python_writer(rows, delimiter, eol, quote_all),
              rust.call('developer_variants.__csv_writer', {'rows': rows, 'delimiter': delimiter, 'lineterminator': eol,
                                                            'quote_all': quote_all}), rows)
    texts = [noise(rng)[:8] for _ in range(args.count)] + CELLS
    got = rust.call('developer_variants.__complex', {'texts': texts})
    for text, value in zip(texts, got):
        check('complex', python_complex(text), value, text)
    print('csv:', ', '.join(f'{k} {v}' for k, v in counts.items()), f'inputs; {differences} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())

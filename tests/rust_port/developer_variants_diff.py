"""Differential test of developer_variants (Rust) against scripts/developer_variants.py.

Fuzzed exports (headers or not, dates in three formats with and without times, decimal point or
comma, thousands separators, clock and unit durations, quotes, BOM, CRLF, bare CR, blank lines,
noise) go through variants() and every helper the unchanged tests do not call (_table, _write,
_durations, ...); program outputs go through _lines, _substitute, same_output and diff.
Results must be identical. Usage:

    python3 tests/rust_port/developer_variants_diff.py [--count N] [--seed S]

Exit 1 on any difference.
"""
import argparse
import json
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'scripts'))
import bridge  # noqa: E402
import developer_variants as dv  # noqa: E402

HEADERS = ['Data', 'date', 'Giorno', 'Distanza (km)', 'Durata', 'Durata (min)', 'duration', 'Tempo (s)', 'secs',
           'Ore', 'h', 'minutes', 'Importo', 'Note', 'id', 'ID', 'nome_cliente', 'Nome Cliente', 'valore', 'Ora',
           'élan', 'Straße', 'ǆungla', 'ΟΔΟΣ', 'x', 'x', '', 'Elapsed Time', 'moving_time', 'Prezzo €']
WORDS = ['facile', 'lungo', 'Mario Rossi', 'a;b', 'a,b', 'say "hi"', "l'uso", '', ' ', 'è', 'n/a', '-', 'ok']


def cell(rng, kind):
    d, m, y = rng.randint(1, 31), rng.randint(1, 12), rng.randint(1990, 2030)
    if rng.random() < 0.1:
        d, m = m, d
    if rng.random() < 0.05:
        d = rng.randint(32, 40)
    hm = rng.choice(['', ' 00:00', ' 00:00:00', f' {rng.randint(0, 23):02}:{rng.randint(0, 59):02}',
                     f' {rng.randint(0, 9)}:{rng.randint(0, 59):02}:{rng.randint(0, 59):02}'])
    if kind == 'iso':
        return f'{y}-{m:0{rng.choice([1, 2])}}-{d:02}' + (hm if rng.random() < 0.3 else '')
    if kind == 'slash':
        return f'{d:02}/{m:02}/{y}' + (hm if rng.random() < 0.3 else '')
    if kind == 'dot':
        return f'{d}.{m}.{y}' + (hm if rng.random() < 0.3 else '')
    if kind == 'point':
        whole = rng.choice([str(rng.randint(0, 99)), str(rng.randint(0, 99999)), f'{rng.randint(1000, 9999999):,}'])
        return rng.choice(['', '-', '+', '']) + whole + rng.choice(['', '.' + str(rng.randint(0, 999))])
    if kind == 'comma':
        whole = rng.choice([str(rng.randint(0, 99)), str(rng.randint(0, 99999)),
                            f'{rng.randint(1000, 9999999):,}'.replace(',', '.')])
        return rng.choice(['', '-', '']) + whole + rng.choice(['', ',' + str(rng.randint(0, 99))])
    if kind == 'int':
        return str(rng.randint(-5, 5000))
    if kind == 'clock':
        return rng.choice([f'{rng.randint(0, 80)}:{rng.randint(0, 59):02}',
                           f'{rng.randint(0, 3)}:{rng.randint(0, 59):02}:{rng.randint(0, 59):02}'])
    if kind == 'unicode':
        return rng.choice(['٣٤', '١٢٫٥', '12', '٠٧:٣٠', '２０２６-０１-０２'])
    return rng.choice(WORDS)


KINDS = ['iso', 'slash', 'dot', 'point', 'comma', 'int', 'clock', 'text', 'unicode']


def export(rng):
    width = rng.choice([1, 2, 3, 3, 4, 5])
    kinds = [rng.choice(KINDS) for _ in range(width)]
    delimiter = rng.choice([',', ';', '\t', ',', ';', ' '])
    eol = rng.choice(['\n', '\n', '\n', '\r\n', '\r\n', '\r'])
    rows = []
    if rng.random() < 0.75:
        rows.append([rng.choice(HEADERS) for _ in range(width)])
    for _ in range(rng.choice([0, 1, 2, 3, 4, 6])):
        rows.append([cell(rng, k) if rng.random() < 0.92 else '' for k in kinds])
    lines = []
    for row in rows:
        out = []
        for value in row:
            if delimiter in value or '"' in value or rng.random() < 0.1:
                value = '"' + value.replace('"', '""') + '"'
            out.append(value)
        lines.append(delimiter.join(out))
    if lines and rng.random() < 0.15:
        lines.insert(rng.randint(0, len(lines)), rng.choice(['', ' ', '   ']))
    text = eol.join(lines) + (eol if rng.random() < 0.7 else '') + (eol * 2 if rng.random() < 0.1 else '')
    if rng.random() < 0.15:
        text = '﻿' + text
    if rng.random() < 0.1:
        at = rng.randint(0, len(text))
        text = text[:at] + rng.choice(['"', ';', ',', '\n', '\r', ' ', 'x', '\t']) + text[at:]
    return text


def output(rng, text):
    """A program's output: some lines that echo input values, spacing noise."""
    values = [v for line in text.splitlines() for v in line.replace(';', ',').replace('\t', ',').split(',')][:8]
    lines = [f'{rng.choice(["Totale", "Picco il", "Ritmo:", ""])} {rng.choice(values or ["1"])}'
             for _ in range(rng.randint(0, 5))]
    return rng.choice(['\n', '\r\n', '\n\n']).join(lines) + rng.choice(['', '\n', ' \n'])


def py_durations(header, cells):
    return list(dv._durations(header, cells))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--count', type=int, default=12000)
    parser.add_argument('--seed', type=int, default=20261025)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    rust = bridge.shared()
    differences = 0
    calls = {}

    def check(name, params, want):
        nonlocal differences
        calls[name] = calls.get(name, 0) + 1
        got = rust.call(f'developer_variants.{name}', params)
        if json.loads(json.dumps(want)) != got:
            differences += 1
            if differences <= 20:
                print(name, json.dumps(params, ensure_ascii=False)[:400], '\n  python', json.dumps(want)[:600],
                      '\n  rust  ', json.dumps(got)[:600])

    for _ in range(args.count):
        text = export(rng)
        made, skipped = dv.variants(text)
        check('variants', {'text': text}, [made, skipped])
        table = dv._table(text.lstrip('﻿'))
        check('_table', {'text': text}, list(dv._table(text)) if dv._table(text) else None)
        if table:
            rows, delimiter, quote_all = table
            eol, final, bom = rng.choice(['\n', '\r\n']), rng.random() < 0.5, rng.random() < 0.2
            check('_write', {'rows': rows, 'delimiter': delimiter, 'quote_all': quote_all, 'eol': eol, 'final': final,
                             'bom': bom}, dv._write(rows, delimiter, quote_all, eol, final, bom))
            for i in range(len(rows[0])):
                cells = [r[i].strip() for r in rows[1:] if r[i].strip()]
                if cells:
                    check('_number_style', {'cells': cells}, dv._number_style(cells))
                    check('_date_format', {'cells': cells}, dv._date_format(cells))
                    check('_durations', {'header': rows[0][i], 'cells': cells}, py_durations(rows[0][i], cells))
            for name in rows[0]:
                check('_words', {'name': name}, dv._words(name))
                check('_typed', {'cell': name}, dv._typed(name))
                check('_header_words', {'name': name}, dv._header_words(name))
        original, variant = output(rng, text), output(rng, text)
        subs = made[rng.randrange(len(made))]['subs'] if made else {}
        if rng.random() < 0.3:
            variant = dv._substitute(original, subs)
        check('_lines', {'text': original}, dv._lines(original))
        check('_substitute', {'text': original, 'subs': subs}, dv._substitute(original, subs))
        check('same_output', {'original': original, 'variant': variant, 'subs': subs},
              dv.same_output(original, variant, subs))
        limit = rng.choice([12, 12, 2, 0])
        check('diff', {'original': original, 'variant': variant, 'limit': limit}, dv.diff(original, variant, limit))
    names = HEADERS + WORDS + ['ǅa', 'ﬁle name', 'ŉ x', 'ΣΑΣ Σ', 'aΣ', 'Σa', 'ΑΣ.Σ', 'ΣΣ', 'İstanbul', 'ⅷ ⓐ',
                               'ǈǉ', 'ᾳ ᾼ', 'mIxEd', 'a_b c', 'x1_y2', 'ß', 'ﬀ', 'և']
    for name in names:
        check('_header_words', {'name': name}, dv._header_words(name))
        check('_words', {'name': name}, dv._words(name))
    print('developer_variants:', ', '.join(f'{k} {v}' for k, v in calls.items()), f'calls; {differences} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())

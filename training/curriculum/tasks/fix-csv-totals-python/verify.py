"""Verifier for fix-csv-totals-python: runs the corrected totali.py jailed on generated
semicolon-separated exports (Italian amounts with thousands separators, negative refunds, quoted
fields containing ';' and doubled quotes) and compares with totals the verifier computed from the
Decimal values it generated."""
import random
import re
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'bench' / 'tools'))
import verify_lib as v  # noqa: E402

CATEGORIES = ['alimentari', 'auto', 'casa', 'salute', 'svago', 'viaggi', 'utenze', 'regali', 'scuola', 'sport']
WORDS = ['Spesa', 'Coop', 'Esselunga', 'Benzina', 'Affitto', 'Farmacia', 'Cena', 'ristorante', 'Da Mario',
         'Treno', 'Bolletta', 'luce', 'gas', 'Regalo', 'zia', 'Palestra', 'Libri', 'Bonifico', 'rata', 'Rimborso']


def italian(amount, rng, thousands=True):
    """Decimal -> Italian text: '-1.234,50'. Thousands separators unless told otherwise."""
    sign = '-' if amount < 0 else ''
    cents = abs(amount)
    whole, frac = divmod(cents, 1)
    whole = int(whole)
    digits = f'{whole:,}'.replace(',', '.') if thousands else str(whole)
    frac_text = f'{frac:.2f}'[2:]
    if frac_text == '00' and rng.random() < 0.2:
        return sign + digits
    if frac_text.endswith('0') and rng.random() < 0.2:
        frac_text = frac_text[0]
    return f'{sign}{digits},{frac_text}'


def quote(field):
    return '"' + field.replace('"', '""') + '"'


def description(rng):
    words = rng.sample(WORDS, rng.randint(1, 3))
    text = ' '.join(words)
    roll = rng.random()
    if roll < 0.25:
        text = f'{words[0]}; {rng.choice(WORDS).lower()}'
    elif roll < 0.35:
        text = f'{words[0]} "{rng.choice(WORDS).lower()}"'
    elif roll < 0.42:
        text = f'{words[0]}; "x"; {rng.randint(1, 99)}'
    if any(c in text for c in ';"') or rng.random() < 0.3:
        return quote(text)
    return text


def amount(rng):
    scale = rng.choice([100, 1000, 10_000, 200_000, 300_000_000])
    value = Decimal(rng.randint(1, scale)) / 100
    return -value if rng.random() < 0.18 else value


def export(rng, rows, columns=('data', 'descrizione', 'categoria', 'importo'), thousands=True, crlf=False):
    """(file text, expected output)."""
    totals = {}
    lines = [';'.join(columns)]
    for index in range(rows):
        category = rng.choice(CATEGORIES)
        value = amount(rng)
        totals[category] = totals.get(category, Decimal('0')) + value
        fields = {'data': f'2026-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}',
                  'descrizione': description(rng),
                  'categoria': quote(category) if rng.random() < 0.1 else category,
                  'importo': italian(value, rng, thousands and rng.random() < 0.9),
                  'conto': rng.choice(['IT01', 'IT02', quote('carta; principale')])}
        lines.append(';'.join(fields[c] for c in columns))
    newline = '\r\n' if crlf else '\n'
    expected = '\n'.join(f'{c}: {totals[c]:.2f}'.replace('.', ',') for c in sorted(totals))
    return newline.join(lines) + newline, expected


def main():
    project, keep = v.arguments()
    work = v.workdir('fix-csv-totals')
    src = v.copy_project(project, work / 'src', ('.py',))
    verdict = v.Verdict(keep)
    script = src / 'totali.py'
    if not script.is_file():
        verdict.fail('there is no totali.py in the delivered project')
        verdict.finish('nothing to run')
    data = work / 'data'
    data.mkdir()
    cases = 0

    def run(text, name):
        path = data / name
        path.write_bytes(text.encode('utf-8'))
        return v.run(v.python_argv(script, path), work, cwd=data, timeout=30)

    def expect(text, expected, label):
        nonlocal cases
        cases += 1
        result = run(text, f'case{cases}.csv')
        if result.timed_out:
            verdict.fail(f'{label}: totali.py did not finish within 30 s')
            return
        if result.code != 0:
            verdict.save(f'case-{cases}.csv', text)
            verdict.fail(f'{label}: exited with code {result.code}: {result.tail(200)}')
            return
        actual = v.normalize(result.text)
        if actual != expected:
            verdict.save(f'case-{cases}.csv', text)
            verdict.fail(f'{label}: ' + v.first_difference(actual, expected))

    def expect_error(text, line, label):
        nonlocal cases
        cases += 1
        result = run(text, f'case{cases}.csv')
        err = result.stderr.decode('utf-8', 'replace')
        if result.timed_out:
            verdict.fail(f'{label}: totali.py hung')
        elif result.code != 1:
            verdict.fail(f'{label}: exit code {result.code}, expected 1 (printed {result.text[:80]!r})')
        elif not re.search(rf'\briga {line}\b', err):
            verdict.fail(f'{label}: the message {err.strip()[-160:]!r} does not name riga {line}')

    example = ('data;descrizione;categoria;importo\n'
               '2026-03-01;"Cena; ristorante Da Mario";svago;85,00\n'
               '2026-03-02;Affitto marzo;casa;1.234,50\n'
               '2026-03-05;"Rimborso ""biglietto""";svago;-12,30\n')
    expect(example, 'casa: 1234,50\nsvago: 72,70', 'the example file from the request')
    expect('data;descrizione;categoria;importo\n', '', 'a file with only the header')
    expect('categoria;importo\ncasa;1.234,50\ncasa;-1.234,50\nauto;-40\n', 'auto: -40,00\ncasa: 0,00',
           'refunds cancelling out and a negative total')
    expect('categoria;importo\ncasa;1.234.567,89\ncasa;0,11\n', 'casa: 1234568,00', 'an amount in the millions')
    expect('data;descrizione;categoria;importo\n2026-01-01;Spesa;alimentari;12,30\n\n'
           '2026-01-02;Pane;alimentari;2,20\n', 'alimentari: 14,50', 'a blank line in the middle')

    rng = random.Random(261026)
    for index in range(40):
        expect(*export(rng, rng.randint(3, 80)), f'generated export {index + 1}')
    expect(*export(rng, 60, columns=('importo', 'conto', 'categoria', 'descrizione', 'data')),
           'an export with the columns in another order and an extra quoted column')
    expect(*export(rng, 60, columns=('descrizione', 'importo', 'data', 'categoria')),
           'an export with descrizione before importo')
    expect(*export(rng, 50, thousands=False), 'amounts without thousands separators')
    expect(*export(rng, 50, crlf=True), 'an export with Windows line endings')
    expect(*export(random.Random(99), 20_000), 'an export with 20 000 rows')

    expect_error('data;descrizione;categoria;importo\n2026-01-01;Spesa;casa;10,00\n2026-01-02;Pane;casa;abc\n',
                 3, 'an amount that is a word')
    expect_error('categoria;importo\ncasa;1,00\n\ncasa;dodici\n', 4, 'an invalid amount after a blank line')
    lines = ['data;descrizione;categoria;importo'] + [f'2026-02-01;"Voce; {i}";casa;{i},00' for i in range(1, 500)]
    lines[300] = '2026-02-01;"Voce; rotta";casa;n/d'
    expect_error('\n'.join(lines) + '\n', 301, 'an invalid amount on line 301 after quoted fields with ;')

    verdict.finish(f'{cases} files: the request example, header only, refunds, millions, 40 generated exports '
                   f'with quoted ; and "" fields, column orders, CRLF, 20 000 rows, invalid amounts')


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""L3 for sw-csv-group-report-rust: the delivered CLI on hidden CSV files (quoted commas, doubled
quotes, newlines and CRLF inside fields, CRLF files without a final newline, a sum tie, header only,
40 000 records) against the verifier's own RFC 4180 parser and exact decimal arithmetic, plus the
stated error behaviour (stderr line, record number, exit 2, nothing on stdout) on eight malformed
inputs."""
import math
import random
import re
import sys
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

NUMBER = re.compile(r'-?\d+(?:\.\d+)?')
class Malformed(Exception):
    def __init__(self, record):
        self.record = record


def records_of(text):
    """Strict RFC 4180 reader (state machine over characters)."""
    rows, row, cell = [], [], []
    inside = quoted = closed = False
    i = 0
    while i < len(text):
        c, number = text[i], len(rows) + 1
        if inside:
            if c == '"' and text.startswith('""', i):
                cell.append('"')
                i += 1
            elif c == '"':
                inside, closed = False, True
            else:
                cell.append(c)
        elif c == ',':
            row.append(''.join(cell))
            cell, quoted, closed = [], False, False
        elif c == '\n' or text.startswith('\r\n', i):
            row.append(''.join(cell))
            rows.append(row)
            row, cell, quoted, closed = [], [], False, False
            i += c == '\r'
        elif c == '"':
            if cell or closed:
                raise Malformed(number)
            inside = quoted = True
        elif closed:
            raise Malformed(number)
        else:
            cell.append(c)
        i += 1
    if inside:
        raise Malformed(len(rows) + 1)
    if quoted or cell or row:
        row.append(''.join(cell))
        rows.append(row)
    return rows


def money(value):
    cents = abs(value) * 100
    rounded = math.floor(cents + Fraction(1, 2))
    return ('-' if value < 0 and rounded else '') + f'{rounded // 100}.{rounded % 100:02d}'


def truth(text, group, value):
    """(exit code, stdout, record number of the error or None)."""
    try:
        rows = records_of(text)
    except Malformed as error:
        return 2, '', error.record
    if not rows:
        return 2, '', None
    header = rows[0]
    if group not in header or value not in header:
        return 2, '', None
    g, x = header.index(group), header.index(value)
    sums, counts = {}, {}
    for number, row in enumerate(rows[1:], start=2):
        if len(row) != len(header) or not NUMBER.fullmatch(row[x]):
            return 2, '', number
        sums[row[g]] = sums.get(row[g], 0) + Fraction(row[x])
        counts[row[g]] = counts.get(row[g], 0) + 1
    lines = ['gruppo\tconteggio\tsomma\tmedia']
    for name in sorted(sums, key=lambda k: (-sums[k], k)):
        lines.append(f'{name}\t{counts[name]}\t{money(sums[name])}\t{money(sums[name] / counts[name])}')
    return 0, '\n'.join(lines) + '\n', None


def field(text, rng, force=False):
    if force or any(c in text for c in ',"\r\n') or rng.random() < 0.15:
        return '"' + text.replace('"', '""') + '"'
    return text


def amount(cents, rng):
    sign = '-' if cents < 0 else ''
    whole, rest = divmod(abs(cents), 100)
    if rest == 0:
        return sign + rng.choice([f'{whole}', f'{whole}.00', f'{whole}.0'])
    text = f'{whole}.{rest:02d}'
    return sign + (text.rstrip('0') if rng.random() < 0.5 else text)


def fair(text, group, value):
    """No exact sum ties, no zero or near-zero sums/means, no mean exactly half a cent: any
    correct f64 solution prints the same digits and the same order."""
    rows = records_of(text)
    g, x = rows[0].index(group), rows[0].index(value)
    sums, counts = {}, {}
    for row in rows[1:]:
        sums[row[g]] = sums.get(row[g], 0) + Fraction(row[x])
        counts[row[g]] = counts.get(row[g], 0) + 1
    for name, total in sums.items():
        mean = total / counts[name]
        if abs(total) < Fraction(1, 100) or abs(mean) < Fraction(1, 100) or (abs(mean) * 200).denominator == 1 and (abs(mean) * 200) % 2 == 1:
            return False
    return len(set(sums.values())) == len(sums)


GROUPS = ['nord', 'sud', 'Rossi, Mario', 'Il "Grande" Bar', 'Città', 'zeta', 'Alfa', 'alfa', '日本', 'b b', '', 'x-1', 'ovest']
WORDS = ['consegna', 'fattura', 'nota, con virgola', 'detto "così"', 'riga\nsu due', 'a capo\r\nwindows', 'ok', '']


def dataset(rng, rows, header, group, value, newline='\n', final_newline=True):
    while True:
        lines = [','.join(header)]
        for index in range(rows):
            cells = {}
            for name in header:
                if name == group:
                    cells[name] = field(rng.choice(GROUPS), rng)
                elif name == value:
                    cells[name] = field(amount(rng.randint(-50000, 90000), rng), rng)
                elif name == 'id':
                    cells[name] = str(index + 1)
                else:
                    cells[name] = field(rng.choice(WORDS) + (' ' + rng.choice(WORDS) if rng.random() < 0.3 else ''), rng)
            lines.append(','.join(cells[name] for name in header))
        text = newline.join(lines) + (newline if final_newline else '')
        if fair(text, group, value):
            return text


def main():
    project, keep = v.arguments()
    work = v.workdir('sw-csv-group')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.rs',))
    binary = v.build_rust(src, work, verdict)
    rng = random.Random(6021)

    ok_cases = [
        ('3000 records with quoted commas, quotes and newlines', ('categoria', 'valore'),
         dataset(rng, 3000, ['id', 'descrizione', 'categoria', 'valore', 'extra'], 'categoria', 'valore')),
        ('CRLF file without final newline, value column before group column', ('citta', 'valore'),
         dataset(rng, 400, ['valore', 'nome', 'citta'], 'citta', 'valore', '\r\n', False)),
        ('two groups with the same sum', ('chi', 'quanto'),
         'chi,quanto\nbeta,5\nalfa,3\ngamma,7\nalfa,2\nbeta,0\ndelta,-1\n'),
        ('header only', ('a', 'b'), 'a,b\n'),
        ('header only, no newline', ('b', 'a'), 'a,b'),
        ('last field quoted and empty at end of input', ('k', 'v'), 'k,v,w\nx,1.25,""\ny,2,"q"\nx,3.5,""'),
        ('40 000 records', ('categoria', 'valore'),
         dataset(rng, 40000, ['categoria', 'valore', 'descrizione'], 'categoria', 'valore')),
    ]
    bad_cases = [
        ('empty input', ('a', 'b'), ''),
        ('a requested column that does not exist', ('regione', 'prezzo'), 'regione,importo\nnord,1\n'),
        ('record 4 with an extra field', ('g', 'v'), 'g,v,n\na,1,"due\nrighe"\nb,2,x\nc,3,y,z\nd,4,w\n'),
        ('a non-numeric value in record 5', ('g', 'v'), 'g,v,n\na,1,"x\ny"\nb,2,"p\r\nq"\nc,3,z\nd,abc,w\ne,5,k\n'),
        ('an empty value in record 3', ('g', 'v'), 'g,v\na,1\nb,\nc,3\n'),
        ('a quoted field never closed, opened in record 6', ('g', 'v'),
         'g,v,n\na,1,x\nb,2,"y\nz"\nc,3,w\nd,4,k\ne,5,"aperta\nf,6,m\n'),
        ('a quote inside an unquoted field in record 3', ('g', 'v'), 'g,v,n\na,1,x\nb,2,ab"c\nc,3,y\n'),
        ('text after a closing quote in record 2', ('g', 'v'), 'g,v,n\na,1,"ab"c\nb,2,y\n'),
    ]
    for name, args, text in ok_cases + bad_cases:
        code, expected, record = truth(text, *args)
        result = v.run([str(binary), *args], work, stdin=text.encode(), exec_allow=[binary], timeout=10)
        label = f'{name} (`app {args[0]} {args[1]}`)'
        if result.timed_out:
            verdict.fail(f'{label}: no answer within 10 s')
            continue
        if code == 0:
            if result.code != 0:
                verdict.fail(f'{label}: exit {result.code} instead of 0: {result.tail(200)}')
            elif v.normalize(result.text) != v.normalize(expected):
                verdict.save(name.replace(' ', '-') + '.got', result.stdout)
                verdict.fail(f'{label}: report differs at ' + v.first_difference(v.normalize(result.text), v.normalize(expected)))
            continue
        errors = result.stderr.decode('utf-8', 'replace').splitlines()
        prefix = f'errore: record {record}:' if record else 'errore: '
        if result.code != 2:
            verdict.fail(f'{label}: exit {result.code} instead of 2 (stdout {result.text[:80]!r})')
        elif result.stdout.strip():
            verdict.fail(f'{label}: printed a report on stdout ({result.text[:60]!r}) instead of nothing')
        elif not any(line.startswith(prefix) for line in errors):
            verdict.fail(f'{label}: stderr {errors[:2]!r} has no line starting with {prefix!r}')
    verdict.finish(f'{len(ok_cases)} CSV files compared with an exact RFC 4180 report, '
                   f'{len(bad_cases)} malformed inputs with the stated error')


if __name__ == '__main__':
    main()

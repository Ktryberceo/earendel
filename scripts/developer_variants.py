"""Input variants (M1.12): the same data written the way real exports differ.

The tool loop's try_input_variants runs the program on each variant of an input it already
handles and reports where the output changes. Native tests 2026-10-20..23: programs tested only
on their own sample broke on real files (headers, dd/mm/yyyy HH:MM, decimal commas, "33:42" read
as 3342). Each variant changes one thing and keeps every value; a variant that would need an
invented or dropped value is skipped, with the reason.
"""
import csv
import difflib
import io
import re
import unicodedata

DELIMITERS = {',': 'comma', ';': 'semicolon', '\t': 'tab'}
_POINT = re.compile(r'([+-]?)(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?')
_COMMA = re.compile(r'([+-]?)(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d+))?')
_INT = re.compile(r'[+-]?\d+')
_DATES = {'iso': re.compile(r'(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T](\d{1,2}:\d{2}(?::\d{2})?))?'),
          'slash': re.compile(r'(\d{1,2})/(\d{1,2})/(\d{4})(?: (\d{1,2}:\d{2}(?::\d{2})?))?'),
          'dot': re.compile(r'(\d{1,2})\.(\d{1,2})\.(\d{4})(?: (\d{1,2}:\d{2}(?::\d{2})?))?')}
_DATE_LOOK = {'iso': 'yyyy-mm-dd', 'slash': 'dd/mm/yyyy', 'dot': 'dd.mm.yyyy'}
_CLOCK = re.compile(r'(\d+):([0-5]\d)(?::([0-5]\d))?')
_DURATION_WORDS = {'durata', 'duration', 'elapsed', 'tempo', 'moving'}
_UNITS = {'sec': 1, 'secs': 1, 'secondi': 1, 'seconds': 1, 's': 1, 'min': 60, 'mins': 60, 'minuti': 60,
          'minutes': 60, 'ore': 3600, 'hours': 3600, 'hrs': 3600, 'h': 3600}
_TABLE_NAMES = ('delimiter-comma', 'delimiter-semicolon', 'delimiter-tab', 'decimal', 'thousands', 'date',
                'duration-hms', 'duration-ms', 'header-words', 'column-order', 'extra-column')


def _words(name):
    text = unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode().lower()
    return re.findall(r'[a-z0-9]+', text)


# Values ------------------------------------------------------------------

def _number(cell, style):
    match = (_POINT if style == 'point' else _COMMA).fullmatch(cell.strip())
    sign, whole, fraction = match.groups()
    return sign, re.sub(r'\D', '', whole), fraction or '', not whole.isdigit()


def _render_number(sign, whole, fraction, style, grouped):
    if grouped:
        whole = f'{int(whole):,}'.replace(',', '.' if style == 'comma' else ',')
    return sign + whole + ((',' if style == 'comma' else '.') + fraction if fraction else '')


def _number_style(cells):
    if all(_INT.fullmatch(c) for c in cells):
        return 'int'
    point = all(_POINT.fullmatch(c) for c in cells)
    comma = all(_COMMA.fullmatch(c) for c in cells)
    if point != comma:
        return 'point' if point else 'comma'
    return None


def _date_format(cells):
    for name, pattern in _DATES.items():
        matches = [pattern.fullmatch(c) for c in cells]
        if not all(matches):
            continue
        triples = [(int(m[3]), int(m[2]), int(m[1])) if name == 'iso' else (int(m[1]), int(m[2]), int(m[3]))
                   for m in matches]
        if all(1 <= d <= 31 and 1 <= mo <= 12 for d, mo, _ in triples):
            return name
        return 'month-first' if all(1 <= mo <= 31 and 1 <= d <= 12 for d, mo, _ in triples) else None
    return None


def _render_date(cell, source, target, time=None):
    m = _DATES[source].fullmatch(cell)
    day, month, year = (m[3], m[2], m[1]) if source == 'iso' else (m[1], m[2], m[3])
    day, month = day.zfill(2), month.zfill(2)
    date = f'{year}-{month}-{day}' if target == 'iso' else ('/' if target == 'slash' else '.').join((day, month, year))
    clock = m[4] if time is None else time
    return (date + ' ' + clock) if clock else date


def _durations(header, cells):
    """Seconds per cell when the column is detectably a duration, else (None, why)."""
    words = set(_words(header))
    unit = next((_UNITS[w] for w in _words(header) if w in _UNITS), None)
    if unit in (1, 3600) and not words & _DURATION_WORDS and not words & {'sec', 'secs', 'secondi', 'seconds',
                                                                         'ore', 'hours', 'hrs'}:
        unit = None  # a lone 's' or 'h' is too weak a sign
    clocks = [_CLOCK.fullmatch(c) for c in cells]
    if all(clocks):
        short = [m for m in clocks if m[3] is None]
        if short and len(short) < len(clocks):
            minutes_first = True  # 33:42 next to 1:07:05: the short ones are mm:ss
        elif not short:
            if not (words & _DURATION_WORDS or unit or any(int(m[1]) > 23 for m in clocks)):
                return None, 'times of day, not durations'
            return [int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) for m in clocks], None
        elif unit == 3600:
            minutes_first = False
        elif unit in (1, 60):
            minutes_first = True
        elif not words & _DURATION_WORDS and all(int(m[1]) <= 23 for m in clocks):
            return None, 'times of day, not durations'
        else:
            return None, 'clock values without hours: mm:ss or h:mm is ambiguous'
        total = []
        for m in clocks:
            if m[3] is not None:
                total.append(int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]))
            else:
                total.append(int(m[1]) * 60 + int(m[2]) if minutes_first else int(m[1]) * 3600 + int(m[2]) * 60)
        return total, None
    style = _number_style(cells)
    if not unit or not style:
        return None, 'no duration column (clock values, or a header naming seconds, minutes or hours)'
    total = []
    for cell in cells:
        sign, whole, fraction, _ = _number(cell, 'point' if style == 'int' else style)
        scaled = (int(whole + fraction) * unit)
        if sign == '-' or scaled % (10 ** len(fraction)):
            return None, 'durations that are not whole seconds'
        total.append(scaled // 10 ** len(fraction))
    return total, None


# Tables ------------------------------------------------------------------

def _table(text):
    """(rows, delimiter, quote_all) when every non-blank line has the same number (>= 2) of fields."""
    best = None
    for delimiter in DELIMITERS:
        try:
            rows = [row for row in csv.reader(io.StringIO(text), delimiter=delimiter) if any(c.strip() for c in row)]
        except csv.Error:
            continue
        if len(rows) >= 2 and len(rows[0]) >= 2 and all(len(row) == len(rows[0]) for row in rows):
            if best is None or len(rows[0]) > len(best[0][0]):
                best = (rows, delimiter)
    if best is None:
        return None
    return best[0], best[1], text.lstrip().startswith('"')


def _typed(cell):
    cell = cell.strip()
    return bool(_POINT.fullmatch(cell) or _COMMA.fullmatch(cell) or _CLOCK.fullmatch(cell)
                or any(p.fullmatch(cell) for p in _DATES.values()))


def _write(rows, delimiter, quote_all, eol, final, bom):
    out = io.StringIO()
    csv.writer(out, delimiter=delimiter, lineterminator=eol,
               quoting=csv.QUOTE_ALL if quote_all else csv.QUOTE_MINIMAL).writerows(rows)
    text = out.getvalue()
    return ('﻿' if bom else '') + (text if final else text[:-len(eol)])


def _header_words(name):
    changed = name.title() if name == name.lower() else name.upper()
    return changed.replace('_', ' ') if '_' in changed else (changed.replace(' ', '_')
                                                            if re.fullmatch(r'[\w ]+', changed) else changed)


def variants(text):
    """([{name, what, text, subs}], [{name, why}]) for one input text."""
    made, skipped = [], []
    bom = text.startswith('﻿')
    body = text[1:] if bom else text
    eol = '\r\n' if '\r\n' in body else '\n'
    final = body.endswith(('\n', '\r'))

    def add(name, what, new, subs=None):
        if new == text:
            skipped.append({'name': name, 'why': 'the input is already written this way'})
        else:
            made.append({'name': name, 'what': what, 'text': new, 'subs': subs or {}})

    parsed = _table(body)
    if parsed:
        rows, delimiter, quote_all = parsed
        write = lambda new_rows, d=delimiter: _write(new_rows, d, quote_all, eol, final, bom)
        width = len(rows[0])
        header = not any(_typed(c) for c in rows[0]) and (
            any(any(_typed(r[i]) for r in rows[1:]) for i in range(width)) or len(set(rows[0])) == width)
        data = rows[1:] if header else rows
        names = rows[0] if header else [''] * width
        columns = [[r[i].strip() for r in data if r[i].strip()] for i in range(width)]

        for other, label in DELIMITERS.items():
            if other != delimiter:
                add('delimiter-' + label, f'fields separated by {label}', write(rows, other))

        styles = {i: s for i, cells in enumerate(columns) if cells and (s := _number_style(cells)) in ('point', 'comma')}
        if styles:
            target = 'comma' if list(styles.values()).count('point') >= len(styles) / 2 else 'point'
            switched, grouped, subs, subs_grouped = [list(r) for r in rows], [list(r) for r in rows], {}, {}
            large = False
            for i, style in styles.items():
                for row_new, row_grouped, row in zip(switched[len(rows) - len(data):], grouped[len(rows) - len(data):], data):
                    cell = row[i].strip()
                    if not cell:
                        continue
                    sign, whole, fraction, had = _number(cell, style)
                    row_new[i] = _render_number(sign, whole, fraction, target, had)
                    row_grouped[i] = _render_number(sign, whole, fraction, style, not had)
                    large |= had or int(whole) >= 1000
                    subs[cell], subs_grouped[cell] = row_new[i], row_grouped[i]
            add('decimal-' + target, f'decimal {target} instead of decimal {"point" if target == "comma" else "comma"}',
                write(switched), subs)
            if large:
                add('thousands', 'thousands separators added to large numbers, or removed where present',
                    write(grouped), subs_grouped)
            else:
                skipped.append({'name': 'thousands', 'why': 'no number reaches 1000'})
        else:
            skipped.append({'name': 'decimal', 'why': 'no column of decimal numbers'})
            skipped.append({'name': 'thousands', 'why': 'no column of decimal numbers'})

        formats = {i: f for i, cells in enumerate(columns) if cells and (f := _date_format(cells))}
        if 'month-first' in formats.values():
            skipped.append({'name': 'date', 'why': 'dates with the month first are not rewritten'})
        elif formats:
            offset = len(rows) - len(data)

            def dates(target, time=None):
                new_rows, subs = [list(r) for r in rows], {}
                for i, source in formats.items():
                    for row_new, row in zip(new_rows[offset:], data):
                        cell = row[i].strip()
                        if cell:
                            row_new[i] = _render_date(cell, source, target or source, time)
                            subs[cell] = row_new[i]
                            subs[_render_date(cell, source, source, '')] = _render_date(cell, source, target or source, '')
                return write(new_rows), subs
            for target in _DATES:
                if any(source != target for source in formats.values()):
                    add('date-' + target, 'dates as ' + _DATE_LOOK[target], *dates(target))
            times = {_DATES[formats[i]].fullmatch(c)[4] for i in formats for c in columns[i]}
            if times == {None}:
                add('date-time', 'dates with a time 00:00', *dates(None, '00:00'))
            elif times <= {'00:00', '00:00:00'}:
                add('date-no-time', 'dates without the time 00:00', *dates(None, ''))
            else:
                skipped.append({'name': 'date-time', 'why': 'dates carry real times'})
        else:
            skipped.append({'name': 'date', 'why': 'no date column (yyyy-mm-dd, dd/mm/yyyy, dd.mm.yyyy)'})

        found, why = {}, 'no duration column (clock values, or a header naming seconds, minutes or hours)'
        for i, cells in enumerate(columns):
            if cells and i not in formats:
                seconds, reason = _durations(names[i], cells)
                if seconds is not None:
                    found[i] = dict(zip(cells, seconds))
                elif not reason.startswith('no duration'):
                    why = reason
        if found:
            for name, what, render in (
                    ('duration-hms', 'durations as h:mm:ss', lambda s: f'{s // 3600}:{s % 3600 // 60:02}:{s % 60:02}'),
                    ('duration-ms', 'durations as mm:ss (minutes may exceed 59)', lambda s: f'{s // 60}:{s % 60:02}')):
                new_rows, subs = [list(r) for r in rows], {}
                for i, seconds in found.items():
                    for row_new in new_rows[len(rows) - len(data):]:
                        cell = row_new[i].strip()
                        if cell:
                            row_new[i] = subs[cell] = render(seconds[cell])
                add(name, what, write(new_rows), subs)
        else:
            skipped += [{'name': 'duration-hms', 'why': why}, {'name': 'duration-ms', 'why': why}]

        if header:
            renamed = [_header_words(h) for h in rows[0]]
            add('header-words', 'header names in other case and spacing', write([renamed] + rows[1:]),
                dict(zip(rows[0], renamed)))
            add('column-order', 'columns in reverse order', write([list(reversed(r)) for r in rows]))
            extra = 'Nr' if any(_words(h) == ['id'] for h in rows[0]) else 'ID'
            add('extra-column', f'an extra first column {extra} with row numbers',
                write([[extra] + rows[0]] + [[str(n)] + r for n, r in enumerate(rows[1:], 1)]))
        else:
            why = 'no header row: columns are known only by position'
            skipped += [{'name': n, 'why': why} for n in ('header-words', 'column-order', 'extra-column')]
    else:
        skipped += [{'name': n, 'why': 'not a table (no , ; or tab columns)'} for n in _TABLE_NAMES]

    add('no-bom' if bom else 'bom', 'without the UTF-8 byte order mark' if bom else 'UTF-8 byte order mark at the start',
        body if bom else '﻿' + text)
    add('lf' if eol == '\r\n' else 'crlf', 'Unix line endings (LF)' if eol == '\r\n' else 'Windows line endings (CRLF)',
        text.replace('\r\n', '\n') if eol == '\r\n' else text.replace('\n', '\r\n'))
    lines = body.rstrip('\r\n').split(eol)
    middle = max(1, len(lines) // 2)
    add('blank-lines', 'a blank line inside and blank lines at the end',
        ('﻿' if bom else '') + eol.join(lines[:middle] + [''] + lines[middle:]) + eol * 3)
    add('no-final-newline' if final else 'final-newline',
        'no newline after the last line' if final else 'a newline after the last line',
        text.rstrip('\r\n') if final else text + eol)
    return made, skipped


# Comparing outputs ---------------------------------------------------------

def _lines(text):
    return [' '.join(line.split()) for line in str(text).replace('﻿', '').splitlines() if line.strip()]


def _substitute(text, subs):
    keys = sorted((k for k in subs if k and k != subs[k]), key=len, reverse=True)
    if not keys:
        return text
    pattern = re.compile(r'(?<![\w/])(?<!\d[.,:])(' + '|'.join(map(re.escape, keys)) + r')(?![\w/])(?![.,:]\d)')
    return pattern.sub(lambda m: subs[m[1]], text)


def same_output(original, variant, subs):
    """True when the variant's output equals the original's, allowing values the program repeats
    exactly as the input wrote them."""
    seen = _lines(variant)
    return seen == _lines(original) or seen == _lines(_substitute(original, subs))


def diff(original, variant, limit=12):
    lines = [line for line in difflib.unified_diff(_lines(original), _lines(variant), lineterm='', n=0)
             if not line.startswith(('---', '+++', '@@'))]
    return [line[0] + ' ' + line[1:] for line in lines[:limit]] + (['…'] if len(lines) > limit else [])

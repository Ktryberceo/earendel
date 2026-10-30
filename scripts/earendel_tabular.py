"""Tables in attached files, read as their rows (standard library only).

Shipped next to Open WebUI in the chat bundle (scripts/bundle-open-webui.sh): serve.py replaces
Open WebUI's CSV loader with `row_documents`, and the chat's `search_document` tool parses the
rows it finds. Open WebUI read every CSV as comma-separated, so "…;79,50" became "…;79" plus a
"None: 50" field and sums came out wrong (final6 retest, 2026-10-30). The rules follow the
developer job's input variants (host/crates/core/src/developer_variants.rs): ";" "," tab and "|"
between fields, decimal commas and thousands dots kept as written.
"""
import csv
import io

# Tried in this order: a file whose rows all hold one decimal comma is still ";"-separated.
CANDIDATES = (';', '\t', '|', ',')
SAMPLE_LINES = 50


def _count_outside_quotes(line, sep):
    count, quoted = 0, False
    for char in line:
        if char == '"':
            quoted = not quoted
        elif char == sep and not quoted:
            count += 1
    return count


def delimiter(text):
    """The separator between fields, or None when the text is not a table.

    A candidate must appear in the header and at least as often on four rows in five of the sample
    (a decimal comma is never in the header row; a row may carry extra cells)."""
    lines = [line for line in text.lstrip('\ufeff').splitlines() if line.strip()][:SAMPLE_LINES]
    if len(lines) < 2:
        return None
    for sep in CANDIDATES:
        header = _count_outside_quotes(lines[0], sep)
        if header == 0:
            continue
        same = sum(1 for line in lines[1:] if _count_outside_quotes(line, sep) >= header)
        if same * 5 >= (len(lines) - 1) * 4:
            return sep
    return None


def _columns(header):
    names, seen = [], set()
    for index, name in enumerate(header):
        name = name.lstrip('\ufeff').strip() or f'colonna {index + 1}'
        while name in seen:
            name = f'{name} ({index + 1})'
        seen.add(name)
        names.append(name)
    return names


def cells(columns, values):
    """One row as {column: value}; extra values get a name ("colonna 5"), never None."""
    row = {}
    for index, value in enumerate(values):
        name = columns[index] if index < len(columns) else f'colonna {index + 1}'
        row[name] = value.strip()
    for name in columns[len(values):]:
        row[name] = ''
    return row


def parse_line(line, sep, columns):
    values = next(csv.reader([line], delimiter=sep), [])
    return cells(columns, values)


def parse(text, sep=None):
    """{'delimiter', 'columns', 'rows': [{column: value}]}; rows that are all empty are skipped."""
    sep = sep or delimiter(text) or ','
    reader = csv.reader(io.StringIO(text.lstrip('\ufeff')), delimiter=sep)
    header = next(reader, [])
    columns = _columns(header)
    rows = [cells(columns, values) for values in reader if any(v.strip() for v in values)]
    return {'delimiter': sep, 'columns': columns, 'rows': rows}


def row_documents(file_path, encoding):
    """What Open WebUI stores for a CSV: one text per row, "column: value" per line."""
    with open(file_path, newline='', encoding=encoding or 'utf-8') as file:
        table = parse(file.read())
    return ['\n'.join(f'{name}: {value}' for name, value in row.items()) for row in table['rows']]

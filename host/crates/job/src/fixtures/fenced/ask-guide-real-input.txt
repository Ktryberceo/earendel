description: Read files people actually have: optional header, loose column names, delimiter, decimal commas, blank lines, clear errors.

# Real input

A person's file rarely matches the request word for word. "data e temperatura massima" may
arrive as `Data;Temp. max (°C)`, `date,temperatura_max` or no header at all. Match by meaning,
accept the variations, and fail with a message that says what you found.

## Normalise names, then find columns by meaning

```python
import csv, io, re, unicodedata

def norm(name):
    """'Temp. Max (°C)' -> 'temp max c'; accents and punctuation removed."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))

def find_column(header, *candidates):
    """Index of the first column whose normalised name contains any candidate word."""
    names = [norm(h) for h in header]
    for word in candidates:
        for index, name in enumerate(names):
            if word in name.split() or name.startswith(word):
                return index
    return None
```

## Sniff the delimiter, detect a header, skip blank lines

```python
def read_table(text):
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = [row for row in csv.reader(io.StringIO(text), dialect) if any(cell.strip() for cell in row)]
    if not rows:
        return [], []
    first = rows[0]
    has_header = not any(re.fullmatch(r"-?\d+([.,]\d+)?", cell.strip()) for cell in first[1:])
    return (first, rows[1:]) if has_header else ([], rows)

def number(cell):
    """'1.234,5' and '1234.5' and '1234,5' -> 1234.5"""
    cell = cell.strip().replace(" ", "")
    if "," in cell and "." in cell:
        cell = cell.replace(".", "").replace(",", ".") if cell.rfind(",") > cell.rfind(".") else cell.replace(",", "")
    elif "," in cell:
        cell = cell.replace(",", ".")
    return float(cell)
```

## Put it together, with a useful error

```python
def load_series(text):
    header, rows = read_table(text)
    if header:
        when = find_column(header, "data", "date", "giorno", "day")
        value = find_column(header, "temperatura", "temp", "valore", "value")
    else:
        when, value = 0, 1
    if when is None or value is None:
        raise SystemExit(f"error: columns not found; header was {header!r}")
    return [(row[when].strip(), number(row[value])) for row in rows]

sample = "Data;Temp. max (°C)\n01/01/2026;7,5\n\n02/01/2026;1.012,0\n"
assert load_series(sample) == [("01/01/2026", 7.5), ("02/01/2026", 1012.0)]
assert load_series("2026-01-01,7.5\n2026-01-02,8\n") == [("2026-01-01", 7.5), ("2026-01-02", 8.0)]
print("ok")
```

## Checklist

- Try the program on a file with a header and one without, with `,` and `;`, with a blank last
  line, with `°C` or underscores in the header.
- Once it works on your first sample, and before finish, call `try_input_variants` with the
  command and that sample: it runs the program on the same data written as real exports differ
  and shows every output that changes.
- Dates: accept the formats the request names; when ambiguous, try ISO first, then dd/mm/yyyy.
- Money is printed with two decimals, written as the person writes it (`1.234,50`, never `1234.5`).
- An error message names the file, the line and what was expected, never a bare traceback.
- Do not drop rows silently: count skipped lines and say how many.

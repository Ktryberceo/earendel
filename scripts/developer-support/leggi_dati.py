"""leggi_dati: read the files people actually have (CSV/TSV exports, logs with timestamps).

Provided by Earendel to every Python project that reads a person's files. Standard library only.
leggi_dati.js is the Node version: keep the two identical (tests/test_leggi_dati_parity.py).

    from leggi_dati import load_table, find_column, parse_date, parse_number

    header, rows = load_table("export.csv")            # delimiter and header detected
    when = find_column(header, "date")                 # 'Data', 'Timestamp', 'Giorno', 'Data e ora'...
    value = find_column(header, "temperatura", "temp")  # words matched after normalising names
    for row in rows:
        moment = parse_date(row[when])                  # many formats, returns datetime or None
        start = parse_time("9:05")                      # datetime.time or None
        reading = parse_number(row[value])              # '1.234,5', '1234.5', '-12,30 €' -> float or None
        took = parse_duration("1:07:05")                # timedelta: '33:42', '1h05', '45' (minutes), 'PT1H2M'

Semantic groups make common columns findable whatever their language or spelling:
find_column(header, "date") also matches data, giorno, timestamp, ora, time, datetime, quando;
find_column(header, "duration") matches durata, tempo, moving time, elapsed time...
parse_number never turns a time ('33:42') or a date into a number: it returns None for them.
"""
import csv
from datetime import datetime, timedelta
import io
import os
import re
import unicodedata

__all__ = ["load_table", "find_column", "parse_date", "parse_time", "parse_duration", "parse_number", "normalise"]

_GROUPS = {
    "date": ["date", "data", "giorno", "day", "timestamp", "datetime", "time", "ora", "quando",
             "data e ora", "data operazione", "data valuta", "dataora"],
    "amount": ["importo", "amount", "valore", "value", "totale", "total", "prezzo", "price", "incasso",
               "spesa", "euro", "eur"],
    "name": ["nome", "name", "dipendente", "persona", "cliente", "customer", "client", "contatto", "utente", "user",
             "pagato da", "chi ha pagato", "paid by", "payer"],
    "description": ["descrizione", "description", "causale", "dettaglio", "note", "memo"],
    "duration": ["durata", "duration", "tempo", "tempo totale", "moving time", "elapsed time", "elapsed",
                 "tempo di movimento", "tempo trascorso", "time"],
    "category": ["categoria", "category", "tipo", "type", "classe", "class", "label", "etichetta"],
}

_DATE_FORMATS = [
    "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d",
    "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%d-%m-%Y",
    "%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d.%m.%Y", "%d/%m/%y %H:%M", "%d/%m/%y",
    "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y/%m/%d",
]


def normalise(name):
    """'Temp. Max (°C)' -> 'temp max c'; accents and punctuation removed, lower case."""
    text = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode()
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def find_column(header, *words):
    """Index of the best column for any of the words (or semantic groups: date, amount, name,
    description, category), comparing normalised names. Exact name beats a name that starts with
    the word, which beats a name that only contains it; a date column is chosen only when a date
    is asked for ('Data lettura' is the date, 'Lettura contatore' the reading). None if no match."""
    names = [normalise(h) for h in header]
    wanted = []
    for word in words:
        key = normalise(word)
        wanted.extend(_GROUPS.get(key, []) or [key])
        if key not in wanted:
            wanted.append(key)
    wanted = [normalise(w) for w in wanted]
    asks_date = any(w in _GROUPS["date"] for w in wanted) or any(normalise(w) == "date" for w in words)
    date_like = {i for i, name in enumerate(names)
                 if name.split() and name.split()[0] in ("data", "date", "giorno", "timestamp", "datetime", "day")}
    best, best_score = None, 0
    for order, word in enumerate(wanted):
        for index, name in enumerate(names):
            if not word or (index in date_like and not asks_date):
                continue
            if name == word:
                score = 300
            elif name.startswith(word + " ") or name.startswith(word):
                score = 200
            elif word in name.split() or (" " in word and word in name):
                score = 100
            else:
                continue
            score -= order  # earlier words in the call are preferred
            if score > best_score:
                best, best_score = index, score
    return best


def _looks_numeric_or_date(cell):
    cell = cell.strip()
    return bool(re.fullmatch(r"[-+]?[\d.,]+\s*[€$%]?", cell)) or parse_date(cell) is not None


def load_table(source, encoding="utf-8-sig"):
    """(header, rows) from a path or text. Detects ; , tab or | delimiters, skips blank lines,
    keeps quoted fields with commas. header is [] when the first row is data."""
    if "\n" not in str(source) and os.path.isfile(str(source)):
        with open(source, encoding=encoding, newline="") as handle:
            text = handle.read()
    elif str(source).strip() and "\n" not in str(source) and not any(d in str(source) for d in ";,\t|"):
        # One line with no delimiter is a path, not data: say the file is missing (it was read as a
        # one-column table named after the file, 2026-11-24).
        raise FileNotFoundError(f"file non trovato: {source}")
    else:
        text = str(source)
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=";,\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [row for row in csv.reader(io.StringIO(text, newline=""), dialect) if any(cell.strip() for cell in row)]
    if not rows:
        return [], []
    first = rows[0]
    if sum(_looks_numeric_or_date(cell) for cell in first) >= max(1, len(first) // 2):
        return [], rows
    return [cell.strip() for cell in first], rows[1:]


def parse_date(text, formats=None):
    """datetime for the many ways people write a date and time, or None."""
    text = str(text).strip().replace("Z", "")
    text = re.sub(r"[+-]\d{2}:?\d{2}$", "", text) if re.search(r"T\d", text) else text
    for fmt in formats or _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def parse_time(text):
    """datetime.time for '9:05', '09:05:30', '9.05', '9h05', or None."""
    match = re.fullmatch(r"\s*(\d{1,2})[:.h](\d{2})(?::(\d{2}))?\s*", str(text))
    if not match:
        return None
    hour, minute, second = int(match.group(1)), int(match.group(2)), int(match.group(3) or 0)
    if hour > 23 or minute > 59 or second > 59:
        return None
    from datetime import time
    return time(hour, minute, second)


def parse_number(text):
    """'1.234,50' '1,234.50' '1234,5' '-12,30 €' '(12.30)' -> float, or None.
    None for a time or duration ('33:42') or a date: read those with parse_duration / parse_date."""
    if re.search(r"\d\s*[:/]\s*\d", str(text)) or re.fullmatch(r"\s*\d{4}-\d{1,2}-\d{1,2}.*", str(text)):
        return None
    cell = str(text).strip().replace(" ", "").replace(" ", "")
    negative = cell.startswith("(") and cell.endswith(")")
    cell = re.sub(r"[^\d,.\-+]", "", cell)
    if not re.search(r"\d", cell):
        return None
    if "," in cell and "." in cell:
        cell = cell.replace(".", "").replace(",", ".") if cell.rfind(",") > cell.rfind(".") else cell.replace(",", "")
    elif "," in cell:
        whole, _, frac = cell.rpartition(",")
        cell = cell.replace(",", "") if len(frac) == 3 and whole.lstrip("-+").isdigit() and cell.count(",") > 1 else cell.replace(",", ".")
    try:
        value = float(cell)
    except ValueError:
        return None
    return -abs(value) if negative else value


_UNITS = {"h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600, "ora": 3600, "ore": 3600,
          "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60, "minuto": 60, "minuti": 60, "'": 60,
          "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1, "secondo": 1, "secondi": 1, '"': 1, "''": 1}


def parse_duration(text, two_parts="minutes"):
    """timedelta for how apps and people write a duration, or None.
    '1:07:05' and '33:42' (two parts are minutes:seconds; pass two_parts="hours" for hours:minutes),
    '1h 05m', '1h05'30"', '38 min', '3725 s', ISO 'PT1H2M3S', and a plain number, which is minutes ('52,5')."""
    cell = str(text).strip().lower()
    if not cell:
        return None
    iso = re.fullmatch(r"p(?:t)?(?:(\d+(?:[.,]\d+)?)h)?(?:(\d+(?:[.,]\d+)?)m)?(?:(\d+(?:[.,]\d+)?)s)?", cell)
    if iso and any(iso.groups()):
        h, m, s = (float((g or "0").replace(",", ".")) for g in iso.groups())
        return timedelta(hours=h, minutes=m, seconds=s)
    clock = re.fullmatch(r"(\d+):(\d{1,2})(?::(\d{1,2}(?:[.,]\d+)?))?", cell)
    if clock:
        a, b, c = clock.groups()
        if c is not None:
            return timedelta(hours=int(a), minutes=int(b), seconds=float(c.replace(",", ".")))
        return timedelta(hours=int(a), minutes=int(b)) if two_parts == "hours" else timedelta(minutes=int(a), seconds=int(b))
    parts = re.findall(r"(\d+(?:[.,]\d+)?)\s*(hours|hour|hrs|hr|h|ore|ora|minutes|minute|minuti|minuto|mins|min|m|"
                       r"seconds|second|secondi|secondo|secs|sec|s|''|'|\")?", cell)
    parts = [(n, u) for n, u in parts if n]
    if not parts or re.sub(r"[\d\s.,:hmsinutecondoraexr'\"]", "", cell):
        return None
    if len(parts) == 1 and not parts[0][1]:
        number = parse_number(parts[0][0])
        return None if number is None else timedelta(minutes=number)
    total, last = 0.0, None
    for number, unit in parts:
        if not unit:  # '1h05' -> the bare number after hours is minutes, after minutes is seconds
            unit = {3600: "m", 60: "s"}.get(last)
            if unit is None:
                return None
        total += float(number.replace(",", ".")) * _UNITS[unit]
        last = _UNITS[unit]
    return timedelta(seconds=total)

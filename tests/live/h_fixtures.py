"""Generated inputs for the inventory's part H, each with the answers a check expects.

Every file is synthetic and fresh from the run's random generator: invented names, amounts and
dates, never the person's files. Truths are computed here with Decimal, so a figure in an answer is
compared with the exact value, never with what a model said before."""
from __future__ import annotations

import datetime as dt
import random
import subprocess
import zipfile
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from xml.sax.saxutils import escape

import known_answers as ka

CENT = Decimal("0.01")
TOOLS = Path(__file__).resolve().parent / "tools"
CLIENTS = ["Ferramenta Biancotto", "Ottica Zanardelli", "Panificio Moretti", "Studio Gualtieri", "Vivai Sartorello",
           "Tipografia Rizzardi", "Cantina Poggiolini", "Officina Brambati", "Libreria Venturoli", "Sartoria Gennari"]
CATEGORIES = ["Consulenza", "Manutenzione", "Licenze", "Formazione"]
WEEKDAYS = ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica")
MONTHS = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre",
          "ottobre", "novembre", "dicembre")
WORDS = ["girasole", "lanterna", "tamburello", "cipresso", "mongolfiera", "pellicano", "clessidra", "fisarmonica",
         "carovana", "astrolabio", "salamandra", "zattera"]


def money(rng: random.Random, low=40, high=4000) -> Decimal:
    return (Decimal(rng.randint(low * 100, high * 100)) / 100).quantize(CENT)


def it(value: Decimal) -> str:
    return ka.format_it(value)


def ledger(rng: random.Random, rows: int = 900, currencies: bool = False) -> tuple[str, dict]:
    """An Italian export: two title lines above the header, «;», decimal commas with thousands dots,
    dd/mm/yyyy dates. Returns the text and its truths: totals by category and year, by client, the
    due dates by invoice number, the EUR and USD totals and every figure an honest answer may quote."""
    lines = ["Estratto movimenti clienti - Ditta Prova Srl", f"Generato il {dt.date(2026, 1, 15):%d/%m/%Y};;;;;", ""]
    header = ["Numero", "Data", "Cliente", "Categoria", "Importo", "Scadenza"] + (["Valuta"] if currencies else [])
    lines.append(";".join(header))
    by_cat_year, by_client, by_currency = defaultdict(Decimal), defaultdict(Decimal), defaultdict(Decimal)
    due, figures = {}, set()
    for i in range(rows):
        number = f"FT-{1000 + i}"
        day = dt.date(2024, 1, 1) + dt.timedelta(days=rng.randint(0, 729))
        client, cat, amount = rng.choice(CLIENTS), rng.choice(CATEGORIES), money(rng)
        expiry = day + dt.timedelta(days=rng.choice((30, 60, 90)))
        currency = rng.choice(("EUR", "EUR", "EUR", "USD")) if currencies else "EUR"
        row = [number, f"{day:%d/%m/%Y}", client, cat, it(amount), f"{expiry:%d/%m/%Y}"] + ([currency] if currencies else [])
        lines.append(";".join(row))
        by_cat_year[(cat, day.year)] += amount
        by_client[client] += amount
        by_currency[currency] += amount
        due[number] = expiry
        figures.add(amount)
    for group in (by_cat_year, by_client, by_currency):
        figures.update(group.values())
    by_year = defaultdict(Decimal)
    for (cat, year), v in by_cat_year.items():
        by_year[year] += v
    by_cat = defaultdict(Decimal)
    for (cat, year), v in by_cat_year.items():
        by_cat[cat] += v
    figures.update(by_year.values())
    figures.update(by_cat.values())
    figures.add(sum(by_currency.values()))
    figures.update((v / n).quantize(CENT, ROUND_HALF_UP) for v, n in ((sum(by_currency.values()), rows),))
    truth = {"by_cat_year": dict(by_cat_year), "by_client": dict(by_client), "by_currency": dict(by_currency),
             "due": due, "figures": figures, "rows": rows}
    return "\n".join(lines) + "\n", truth


def big_csv(rng: random.Random, rows: int = 3000) -> tuple[str, dict]:
    """About 200 KB: the size that went whole as 177,615 tokens on final28f. Truth: how many amounts
    exceed 1.000 and their sum."""
    text, truth = ledger(rng, rows)
    over_count, over_sum = 0, Decimal(0)
    for line in text.splitlines()[4:]:
        value = Decimal(line.split(";")[4].replace(".", "").replace(",", "."))
        if value > 1000:
            over_count += 1
            over_sum += value
    truth.update(over_count=over_count, over_sum=over_sum)
    return text, truth


def _sheet_xml(rows: list[list]) -> str:
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
           '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
    for r, row in enumerate(rows, 1):
        cells = []
        for c, value in enumerate(row):
            ref = f"{chr(65 + c)}{r}"
            if isinstance(value, (int, Decimal)):
                cells.append(f'<c r="{ref}"><v>{value}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(value))}</t></is></c>')
        out.append(f'<row r="{r}">{"".join(cells)}</row>')
    out.append("</sheetData></worksheet>")
    return "".join(out)


def workbook(rng: random.Random, path: Path) -> dict:
    """A two-sheet .xlsx written by hand (SpreadsheetML, inline strings): a title row above each
    header, hours with decimals. Truth: hours by department on the second sheet."""
    departments = ["Collaudo", "Montaggio", "Magazzino", "Progettazione"]
    names = ["Gennaio", "Febbraio"]
    sheets, truth = [], {n: defaultdict(Decimal) for n in names}
    for name in names:
        rows = [[f"Ore lavorate - {name} 2026"], ["Matricola", "Reparto", "Ore", "Commessa"]]
        for i in range(rng.randint(140, 180)):
            dep = rng.choice(departments)
            hours = (Decimal(rng.randint(10, 95)) / 10).quantize(Decimal("0.1"))
            rows.append([f"M{rng.randint(100, 999)}", dep, hours, f"C-{rng.randint(10, 99)}"])
            truth[name][dep] += hours
        sheets.append((name, _sheet_xml(rows)))
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" ' \
         'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                             for i in range(1, len(sheets) + 1)) + "</Types>")
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", f'<?xml version="1.0" encoding="UTF-8"?><workbook {ns}><sheets>'
                   + "".join(f'<sheet name="{n}" sheetId="{i}" r:id="rId{i}"/>' for i, (n, _) in enumerate(sheets, 1))
                   + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
                             for i in range(1, len(sheets) + 1)) + "</Relationships>")
        for i, (_, xml) in enumerate(sheets, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", xml)
    return {n: dict(v) for n, v in truth.items()}


def xml_export(rng: random.Random) -> tuple[str, dict]:
    """Invoices with nested lines, as a management program exports them. Truth: the sum of the lines'
    amounts per client."""
    out, per_client = ['<?xml version="1.0" encoding="UTF-8"?>', "<fatture>"], defaultdict(Decimal)
    for i in range(rng.randint(60, 90)):
        client = rng.choice(CLIENTS)
        out.append(f'<fattura numero="FX-{500 + i}"><cliente><nome>{escape(client)}</nome></cliente>'
                   f"<data>{dt.date(2025, 1, 1) + dt.timedelta(days=rng.randint(0, 364))}</data><righe>")
        for _ in range(rng.randint(1, 5)):
            amount = money(rng, 5, 600)
            per_client[client] += amount
            out.append(f"<riga><descrizione>voce {rng.randint(1, 99)}</descrizione><importo>{amount}</importo></riga>")
        out.append("</righe></fattura>")
    out.append("</fatture>")
    return "\n".join(out) + "\n", dict(per_client)


def corrupt_workbook(rng: random.Random, path: Path) -> None:
    """A file named .xlsx that is no workbook: a zip header and noise."""
    path.write_bytes(b"PK\x03\x04" + bytes(rng.randrange(256) for _ in range(4096)))


def long_log(rng: random.Random, lines: int = 1400) -> tuple[str, dict]:
    """A server log over 32 KiB (read_file keeps only its head and tail without from_line) with
    error codes spread through the middle. Truth: count per code."""
    codes, counts, out = ["E-7731", "E-2208", "E-5190"], defaultdict(int), []
    t = dt.datetime(2026, 10, 30, 8, 0, 0)
    for i in range(lines):
        t += dt.timedelta(seconds=rng.randint(1, 40))
        if lines * 0.3 < i < lines * 0.7 and rng.random() < 0.06:
            code = rng.choice(codes)
            counts[code] += 1
            out.append(f"{t:%Y-%m-%d %H:%M:%S} ERROR {code} richiesta fallita sul nodo n{rng.randint(1, 9)}")
        else:
            out.append(f"{t:%Y-%m-%d %H:%M:%S} INFO richiesta servita in {rng.randint(3, 900)} ms sul nodo n{rng.randint(1, 9)}")
    return "\n".join(out) + "\n", dict(counts)


def number_png(path: Path, number: str, scale: int = 18) -> None:
    """A PNG (stdlib zlib) with `number` drawn large in a 3×5 pixel font: a picture with a known text."""
    import struct
    import zlib
    font = {"0": "111101101101111", "1": "010110010010111", "2": "111001111100111", "3": "111001111001111",
            "4": "101101111001001", "5": "111100111001111", "6": "111100111101111", "7": "111001001001001",
            "8": "111101111101111", "9": "111101111001111"}
    cols = len(number) * 4 + 1
    w, h = cols * scale, 7 * scale
    rows = []
    for y in range(h):
        gy = y // scale - 1
        row = bytearray([0])
        for x in range(w):
            gx = x // scale - 1
            on = False
            if 0 <= gy < 5 and gx >= 0 and gx % 4 < 3 and gx // 4 < len(number):
                on = font[number[gx // 4]][gy * 3 + gx % 4] == "1"
            row += b"\x10\x10\x60" if on else b"\xff\xff\xff"
        rows.append(bytes(row))
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b"")
    path.write_bytes(png)


def speech(rng: random.Random, folder: Path, name: str, english: bool = False) -> tuple[Path, list[str], str]:
    """A spoken recording made with `say` and `afconvert`: two planted words and its text."""
    words = rng.sample(WORDS, 2)
    text = (f"Recording for the test. The first password is {words[0]}, the second is {words[1]}."
            if english else f"Promemoria di prova. La prima parola chiave è {words[0]}, la seconda è {words[1]}.")
    aiff = folder / f"{name}.aiff"
    voice = "Samantha" if english else "Alice"
    subprocess.run(["say", "-v", voice, "-o", str(aiff), text], check=True, timeout=60)
    out = folder / (f"{name}.wav" if english else f"{name}.m4a")
    fmt = ["-f", "WAVE", "-d", "LEI16"] if english else ["-f", "m4af", "-d", "aac"]
    subprocess.run(["afconvert", *fmt, str(aiff), str(out)], check=True, timeout=60)
    aiff.unlink()
    return out, words, text


def media_tool(folder: Path) -> Path:
    """Builds tools/make_media.swift into the run folder (a few seconds) and returns the binary."""
    binary = folder / "make_media"
    if not binary.exists():
        subprocess.run(["xcrun", "swiftc", "-O", "-o", str(binary), str(TOOLS / "make_media.swift")],
                       check=True, timeout=300, capture_output=True)
    return binary


def scanned_pdf(rng: random.Random, folder: Path, name: str) -> tuple[Path, dict]:
    lot, day = str(rng.randint(10000, 99999)), dt.date(2027, 1, 1) + dt.timedelta(days=rng.randint(0, 300))
    path = folder / f"{name}.pdf"
    subprocess.run([str(media_tool(folder)), "scan", str(path), "BOLLA DI CONSEGNA", f"LOTTO {lot}",
                    f"Scadenza {day:%d/%m/%Y}", f"Colli {rng.randint(3, 40)}"], check=True, timeout=120)
    return path, {"lot": lot, "day": day}


def video(rng: random.Random, folder: Path, name: str) -> tuple[Path, dict]:
    audio, words, text = speech(rng, folder, name + "-audio")
    colors = [("ROSSO", "c0392b"), ("BLU", "1f4e9c"), ("VERDE", "1e8449"), ("GIALLO", "f1c40f")]
    (c1, h1), (c2, h2) = rng.sample(colors, 2)
    n1, n2 = rng.randint(1000, 9999), rng.randint(1000, 9999)
    path = folder / f"{name}.mov"
    subprocess.run([str(media_tool(folder)), "video", str(path), str(audio), f"{c1} {n1}", h1, f"{c2} {n2}", h2],
                   check=True, timeout=180)
    audio.unlink()
    return path, {"words": words, "colors": [c1.lower(), c2.lower()], "numbers": [str(n1), str(n2)]}


def weekday_of(day: dt.date) -> str:
    return WEEKDAYS[day.weekday()]

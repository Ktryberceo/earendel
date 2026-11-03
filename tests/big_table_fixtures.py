"""Generated tables with invented names and their true figures (docs/design/big-tables.md).

Used by tests/test_big_tables_end_to_end.py and by tests/live/make_big_table_fixtures.py, which writes
the same files for the live run. No real file is read; every value comes from a seeded generator.
"""
import csv
import datetime
import io
import random
import zipfile
from collections import defaultdict
from decimal import Decimal
from xml.sax.saxutils import escape

TODAY = datetime.date.today()
CLIENTS = ['Alfa Ricambi Srl', 'Bottega & Figli Verdi', 'Ceramiche Luna', 'Delta Impianti', 'Edilnova Spa',
           'Fornaci Riunite', 'Gamma Trasporti', 'Idraulica Neri', 'Lattoneria Sole', 'Meccanica Orsa',
           'Nautica Brezza', 'Officine Pino']
AGENTS = ['Agente Uno', 'Agente Due', 'Agente Tre', 'Agente Quattro']


def italian(value):
    """Decimal('1234.5') -> '1.234,50'."""
    text = f'{value:,.2f}'
    return text.replace(',', '#').replace('.', ',').replace('#', '.')


def dmy(day):
    return day.strftime('%d/%m/%Y')


def top(sums, n):
    return sorted(sums.items(), key=lambda kv: (-kv[1], kv[0]))[:n]


def ledger(rows=874, seed=28):
    """A receivables ledger shaped like the live file of final28f/h: BOM, ",", every cell quoted,
    18 columns, one without a name, amounts with a decimal point, dates dd/mm/yyyy."""
    rng = random.Random(seed)
    columns = ['Fattura', 'Data', 'Cliente', 'Partita IVA', 'Agente', 'Zona', 'Scadenza', 'Ritardo', 'Importo',
               'Incassato', 'Da incassare', 'Stato', 'Banca', 'Pagamento', 'Valuta', '', 'Note', 'Aggiornato']
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator='\r\n')
    writer.writerow(columns)
    total, overdue, over90 = Decimal(0), Decimal(0), Decimal(0)
    by_client, by_state = defaultdict(Decimal), defaultdict(int)
    for i in range(rows):
        issued = TODAY - datetime.timedelta(days=rng.randrange(20, 900))
        due = issued + datetime.timedelta(days=rng.choice([30, 60, 90]))
        late = (TODAY - due).days
        amount = Decimal(rng.randrange(8000, 1_200_000)) / 100
        paid = (amount * Decimal(rng.choice(['0', '0', '0.5', '1']))).quantize(Decimal('0.01'))
        rest = amount - paid
        state = 'Incassata' if rest == 0 else ('Non scaduto' if late <= 0 else ('Oltre 90 gg' if late > 90 else 'Scaduta'))
        client = rng.choice(CLIENTS)
        total += rest
        by_client[client] += rest
        by_state[state] += 1
        if late > 0:
            overdue += rest
        if late > 90:
            over90 += rest
        writer.writerow([f'{issued.year}/{i + 1:04d}', dmy(issued), client, f'IT0{rng.randrange(10 ** 9, 10 ** 10)}',
                         rng.choice(AGENTS), rng.choice(['Nord', 'Centro', 'Sud']), dmy(due), str(late), str(amount),
                         str(paid), str(rest), state, rng.choice(['Banca Alfa', 'Banca Beta']), rng.choice(['Bonifico 30 gg', 'RiBa 90 gg']),
                         'EUR', '', rng.choice(['', 'sollecito inviato']), dmy(due + datetime.timedelta(days=5))])
    truth = {'rows': rows, 'total': total, 'overdue': overdue, 'over90': over90, 'top5': top(by_client, 5),
             'clients': len(by_client), 'states': dict(by_state)}
    return '﻿' + out.getvalue(), truth


def movements(rows=2_000_000, seed=7):
    """A large movements file: ";" between fields, decimal commas with thousands dots, dd/mm/yyyy."""
    rng = random.Random(seed)
    lines = ['Data;Cliente;Agente;Importo;Scadenza;Pagato']
    by_agent, total, over90, paid = defaultdict(Decimal), Decimal(0), Decimal(0), 0
    for i in range(rows):
        day = TODAY - datetime.timedelta(days=rng.randrange(0, 700))
        due = day + datetime.timedelta(days=60)
        amount = Decimal(rng.randrange(100, 900_000)) / 100
        done = rng.random() < 0.4
        agent = AGENTS[i % 4]
        by_agent[agent] += amount
        total += amount
        if not done and due < TODAY - datetime.timedelta(days=90):
            over90 += amount
        paid += done
        lines.append(f'{dmy(day)};{CLIENTS[rng.randrange(12)]};{agent};{italian(amount)};{dmy(due)};{"sì" if done else "no"}')
    truth = {'rows': rows, 'total': total, 'by_agent': dict(by_agent), 'over90_open': over90, 'paid': paid}
    return '\n'.join(lines) + '\n', truth


def workbook(rows=60, seed=5):
    """A two-sheet .xlsx: a title row, then the header; amounts as text with decimal commas; a
    second small sheet. Written with the standard library (inline strings)."""
    rng = random.Random(seed)
    data = [['Registro fatture 2026'], ['Cliente', 'Data', 'Importo', 'Categoria']]
    total, by_client = Decimal(0), defaultdict(Decimal)
    for i in range(rows):
        amount = Decimal(rng.randrange(1000, 500_000)) / 100
        client = CLIENTS[i % 5]
        total += amount
        by_client[client] += amount
        day = TODAY - datetime.timedelta(days=rng.randrange(0, 365))
        data.append([client, day.isoformat(), italian(amount), rng.choice(['Servizi', 'Materiali'])])
    notes = [['Voce', 'Valore'], ['Affitto', '1.234,50'], ['Utenze', '98,75']]

    def sheet(rows_):
        cells = []
        for r, row in enumerate(rows_, 1):
            parts = ''.join(f'<c r="{chr(65 + c)}{r}" t="inlineStr"><is><t>{escape(v)}</t></is></c>' for c, v in enumerate(row))
            cells.append(f'<row r="{r}">{parts}</row>')
        return ('<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f'<sheetData>{"".join(cells)}</sheetData></worksheet>')
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr('_rels/.rels', '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr('xl/workbook.xml', '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Fatture" sheetId="1" r:id="rId1"/><sheet name="Note" sheetId="2" r:id="rId2"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/></Relationships>')
        z.writestr('xl/worksheets/sheet1.xml', sheet(data))
        z.writestr('xl/worksheets/sheet2.xml', sheet(notes))
    return out.getvalue(), {'rows': rows, 'total': total, 'top3': top(by_client, 3), 'notes_total': Decimal('1333.25')}


def invoices_xml(records=300, seed=21):
    """An XML export: attributes, nested fields, a list of lines per invoice, decimal commas, «&»."""
    rng = random.Random(seed)
    parts = ['<?xml version="1.0" encoding="UTF-8"?>', '<export generato="2026-11-03">']
    total, lines, by_client = Decimal(0), 0, defaultdict(Decimal)
    for n in range(records):
        client = rng.choice(CLIENTS)
        amounts = [Decimal(rng.randrange(500, 200_000)) / 100 for _ in range(1 + rng.randrange(4))]
        s = sum(amounts)
        total += s
        lines += len(amounts)
        by_client[client] += s
        day = TODAY - datetime.timedelta(days=rng.randrange(0, 300))
        parts.append(f'  <fattura numero="FT-{n + 1:04d}" data="{dmy(day)}"><cliente><nome>{escape(client)}</nome>'
                     f'<piva>0{7654321 + n:010d}</piva></cliente><totale>{italian(s)}</totale><righe>'
                     + ''.join(f'<riga><descrizione>Voce {i + 1}</descrizione><importo>{italian(a)}</importo></riga>' for i, a in enumerate(amounts))
                     + '</righe></fattura>')
    parts.append('</export>')
    return '\n'.join(parts) + '\n', {'records': records, 'lines': lines, 'total': total, 'top3': top(by_client, 3)}


def complex_ledger(rows=120_000):
    """The coordinator's deliberately messy ledger (final28i, 2026-11-03; synthetic, invented names):
    BOM, two title lines, ";", decimal commas with thousands dots, dd/mm/yyyy, an unnamed column,
    quoted notes with ";", doubled quotes and newlines, credit notes, empty cells, EUR and USD.
    Same generator and seed as its make_ledger.py, so the truths are the same; the reference date is
    fixed at 2026-11-03 (the extraction date)."""
    import datetime as dt
    from decimal import ROUND_HALF_UP
    rng = random.Random(20261103)
    today = dt.date(2026, 11, 3)
    prefixes = ["Alfa", "Borea", "Cielo", "Delta", "Eridano", "Fenice", "Gamma", "Iride", "Lumen", "Mirto", "Nadir",
                "Orsa", "Pegaso", "Quarzo", "Rubino", "Sirio", "Tirreno", "Urano", "Vega", "Zefiro"]
    suffixes = ["Srl", "SpA", "Srls", "Snc", "Sas"]
    words = ["Luci", "Eventi", "Allestimenti", "Service", "Audio", "Media", "Congressi", "Studio", "Group", "Italia"]
    clients = sorted({f"{rng.choice(prefixes)} {rng.choice(words)} {rng.choice(suffixes)}" for _ in range(900)})[:600]
    weights = [1 / (i + 1) ** 0.8 for i in range(len(clients))]
    agents = ["Bianchi", "Conti", "De Luca", "Esposito", "Ferrari", "Galli", "Marino", "Rossi"]
    regions = ["Lombardia", "Lazio", "Piemonte", "Veneto", "Emilia-Romagna", "Toscana", "Campania", "Estero"]
    banks = ["Concorda", "Banca Uno", "Credito Nord", "Da verificare"]
    notes_pool = ["", "", "", "cliente chiede proroga; risentire", "contestazione su riga 2\nattesa nota di credito",
                  "pagamento parziale ricevuto", "IBAN errato; rimandare", "\"urgente\" secondo il commerciale"]

    def money(d):
        s = f"{abs(d):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return ("-" if d < 0 else "") + s
    out_rows, facts = [], []
    for i in range(rows):
        client = rng.choices(clients, weights)[0]
        kind = "Nota di credito" if rng.random() < 0.04 else "Fattura"
        issued = dt.date(2023, 1, 1) + dt.timedelta(days=rng.randrange(0, (today - dt.date(2023, 1, 1)).days + 60))
        due = issued + dt.timedelta(days=rng.choice([30, 60, 90, 120]))
        currency = "USD" if rng.random() < 0.03 else "EUR"
        gross = Decimal(rng.randrange(5_000, 9_000_000)) / 100
        if kind == "Nota di credito":
            gross = -gross / 4
        gross = gross.quantize(Decimal("0.01"))
        paid = Decimal(0)
        r = rng.random()
        if kind == "Fattura" and r < 0.35:
            paid = gross
        elif kind == "Fattura" and r < 0.45:
            paid = (gross * Decimal(rng.randrange(10, 90)) / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
        residual = gross - paid
        agent = "" if rng.random() < 0.02 else rng.choice(agents)
        region = rng.choice(regions)
        out_rows.append({"Numero": f"{issued.year}/{i + 1:06d}", "Tipo": kind, "Cliente": client, "Agente": agent,
                         "Regione": region, "Data documento": issued.strftime("%d/%m/%Y"),
                         "Scadenza": due.strftime("%d/%m/%Y"), "Valuta": currency, "Importo": money(gross),
                         "Incassato": money(paid) if paid else "", "Residuo": money(residual), "": "",
                         "Banca": rng.choice(banks), "Note": rng.choice(notes_pool)})
        facts.append((client, kind, issued, due, currency, gross, paid, residual, (today - due).days, agent, region))
    buffer = io.StringIO(newline="")
    buffer.write("﻿Estrazione scadenziario clienti;;;\n")
    buffer.write(f"Data estrazione: {today.strftime('%d/%m/%Y')};Importi in valuta del documento;;\n")
    writer = csv.DictWriter(buffer, fieldnames=list(out_rows[0].keys()), delimiter=";", quoting=csv.QUOTE_MINIMAL)
    writer.writeheader()
    writer.writerows(out_rows)

    def tot(ts):
        return sum((t[7] for t in ts), Decimal(0))
    eur = [t for t in facts if t[4] == "EUR"]
    open_eur = [t for t in eur if t[7] != 0]
    over90 = [t for t in open_eur if t[8] > 90]
    overdue = [t for t in open_eur if t[8] > 0]
    group = lambda ts, key: {k: sum((t[7] for t in ts if key(t) == k), Decimal(0)) for k in {key(t) for t in ts}}
    credit = [t for t in facts if t[1] == "Nota di credito"]
    truth = {
        "righe": len(facts), "clienti": len({t[0] for t in facts}),
        "residuo_eur": tot(open_eur), "scaduto_eur": tot(overdue), "oltre90_eur": tot(over90),
        "fatture_oltre90": len([t for t in over90 if t[1] == "Fattura"]),
        "top5_clienti_residuo_eur": sorted(group(open_eur, lambda t: t[0]).items(), key=lambda kv: -kv[1])[:5],
        "scaduto_per_agente_eur": group(overdue, lambda t: t[9]),
        "residuo_per_anno_documento_eur": group(open_eur, lambda t: t[2].year),
        "oltre90_per_regione_eur": group(over90, lambda t: t[10]),
        "non_scaduto_entro_30_11_2026_eur": tot([t for t in open_eur if t[8] <= 0 and t[3] <= dt.date(2026, 11, 30)]),
        "note_di_credito": len(credit), "note_di_credito_importo": sum((t[5] for t in credit), Decimal(0)),
        "residuo_usd": tot([t for t in facts if t[4] == "USD" and t[7] != 0]),
    }
    return buffer.getvalue(), truth

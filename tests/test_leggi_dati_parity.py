"""leggi_dati.js answers like leggi_dati.py on the same inputs, so the two helpers cannot drift."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SUPPORT = Path(__file__).resolve().parents[1] / 'scripts' / 'developer-support'
sys.path.insert(0, str(SUPPORT))
import leggi_dati  # noqa: E402

TABLES = [
    'Timestamp;Temperatura (°C);Umidità (%)\n20/10/2026 00:10;14,1;76,3\n\n',
    'Data operazione;Data valuta;Descrizione;Categoria;Importo (EUR)\n01/07/2026;01/07/2026;POS;Ristoranti;-1.103,59\n',
    'Data lettura;Lettura contatore (kWh)\n01/07/2026;15238,3\n',
    'Order Date,Customer,Total (€)\n2026-08-26 16:44,Elena,188.03\n',
    '2026-01-01,7.5\n2026-01-02,8\n',
    'Nome,Note\nAnna,"caffè, tè"\n',
    'Data;Distanza (km);Durata\n08/01/2026 07:30;10,75;1:07:05\n03/01/2026 07:30;5,32;33:42\n',
    'Data;Pagato da;Importo (€);Descrizione\n03/10/2026;Anna;45,50;Spesa\n04/10/2026;Luca;116,71;"Cena, bar"\n',
    'Date,Paid by,Amount\r\n2026-10-03,Anna,45.50\r\n2026-10-04,Luca,"1,116.71"\r\n',
    'Nome\tOre\tNote\nAnna\t7,5\tturno "lungo"\nLuca\t8\t\n',
    'id|nome|valore\n1|alfa|3,5\n2|beta|4\n',
    'Nome;Nota\nAnna;"disse ""ciao"", poi uscì"\nLuca;niente\n',
    'Name, City, Score\nAnna, Roma, 3\nLuca, Milano, 4\n',
    'solo\nuna\ncolonna\n',
    '"a","b"\n"1","2"\n',
    'Nome,Descrizione\nAnna,"due\nrighe"\nLuca,una\n',
    '﻿Data;Importo\n01/02/2026;12,00\n',
    '',
    'Data;Importo\n\n\n01/02/2026;12,00\n02/02/2026;\n',
    'Data;Importo\r01/02/2026;12,00\r02/02/2026;"3,5"\r',
    'Nome;Nota\r\nAnna;"due\rrighe"\rLuca;una\r\n',
]
HEADERS = [
    (['Timestamp', 'Temperatura (°C)', 'Umidità (%)'], ['date'], ['temperatura'], ['umidita']),
    (['Data operazione', 'Data valuta', 'Descrizione', 'Categoria', 'Importo (EUR)'],
     ['date'], ['category'], ['amount'], ['description'], ['valuta']),
    (['Data lettura', 'Lettura contatore (kWh)'], ['date'], ['lettura', 'kwh']),
    (['Order Date', 'Customer', 'Total (€)'], ['date'], ['name', 'cliente', 'customer'], ['amount', 'totale', 'total']),
    (['Date', 'Distance', 'Moving Time'], ['duration'], ['date'], ['distance']),
    (['Data', 'Pagato da', 'Importo (€)', 'Descrizione'], ['date'], ['name'], ['amount'], ['chi ha pagato'], ['description']),
    (['Date', 'Chi ha pagato', 'Amount'], ['name'], ['payer']),
    (['Date', 'Paid by', 'Amount'], ['name'], ['date', 'amount']),
    (['Date', 'Payer', 'Amount'], ['name']),
    (['Giorno', 'Ora', 'Valore'], ['date'], ['time'], ['value']),
    (['Tipo', 'Etichetta', 'Note'], ['category'], ['description'], ['nothing']),
    ([], ['date']),
]
DATES = ['2026-10-20 14:03:22', '20/10/2026 14:03', '2026-10-20T14:03:22Z', '20.10.2026', '2026-10-20T14:03:22+02:00',
         '2026-10-20T14:03', '01/02/26', '1/2/2026', '31/02/2026', '2026/10/20 08:00', '20-10-2026 7:05:09',
         '2026-10-20T14:03:22.123456', '20261020', '2026-10-20 14:03:22.5', ' 2026-10-20 ', 'ieri', '', '15238,3',
         '2026-13-01', '29/02/2028', '2026-10-20t14:03:22']
TIMES = ['9.05', '09:05:30', '9h05', '24:00', '9:60', ' 7:30 ', '930', 'nove']
DURATIONS = ['1:07:05', '33:42', '45', '52,5', '1h 05m', '1h05\'30"', '38 min', 'PT1H2M3S', '3725 s', 'veloce',
             '', '0:00:07,5', '2 ore 5 minuti', '1h05', '90s', 'PT45M', 'P', '12:5', '1.5 h', '10 km']
NUMBERS = ['1.234,50', '1,234.50', '7,5', '-12,30 €', '(12.30)', 'n/d', '33:42', '1:07:05', '03/01/2026',
           '2026-01-03', '1,234', '1,234,567', '1.234.567', '+5', '5-', '1.2.3', '12%', '€ 1.000', '',
           '1 234,5', '.5', '45,50', '116,71', '-0', '3 €']
NAMES = ['Temp. Max (°C)', 'Umidità (%)', '  Data e  ora ', 'Ç-ÀÉ_x', 'Total (€)', 42]


def cases(file_path):
    rows = [['loadTable', [text]] for text in TABLES] + [['loadTable', [file_path]]]
    for header, *queries in HEADERS:
        rows += [['findColumn', [header, *words]] for words in queries]
    rows += [['parseDate', [t]] for t in DATES] + [['parseTime', [t]] for t in TIMES]
    rows += [['parseDuration', [t]] for t in DURATIONS] + [['parseNumber', [t]] for t in NUMBERS]
    return rows + [['normalise', [n]] for n in NAMES]


def python_answer(name, args):
    if name == 'loadTable':
        header, rows = leggi_dati.load_table(*args)
        return [header, rows]
    if name == 'findColumn':
        return leggi_dati.find_column(*args)
    if name == 'parseDate':
        d = leggi_dati.parse_date(*args)
        return None if d is None else f'{d:%Y-%m-%d %H:%M:%S}.{d.microsecond // 1000:03d}'
    if name == 'parseTime':
        t = leggi_dati.parse_time(*args)
        return None if t is None else [t.hour, t.minute, t.second]
    if name == 'parseDuration':
        d = leggi_dati.parse_duration(*args)
        return None if d is None else d.total_seconds()
    if name == 'parseNumber':
        return leggi_dati.parse_number(*args)
    return leggi_dati.normalise(*args)


NODE_RUNNER = r"""
const h = require(process.argv[1]);
const pad = (n, w = 2) => String(n).padStart(w, '0');
const out = JSON.parse(require('node:fs').readFileSync(0, 'utf8')).map(([name, args]) => {
  const r = h[name](...args);
  if (name === 'loadTable') return [r[0], r[1]];
  if (name === 'parseDate') return r === null ? null : `${pad(r.getFullYear(), 4)}-${pad(r.getMonth() + 1)}-${pad(r.getDate())} ` +
    `${pad(r.getHours())}:${pad(r.getMinutes())}:${pad(r.getSeconds())}.${pad(r.getMilliseconds(), 3)}`;
  if (name === 'parseTime') return r === null ? null : [r.hour, r.minute, r.second];
  return r;
});
process.stdout.write(JSON.stringify(out));
"""


class Parity(unittest.TestCase):
    def test_javascript_and_python_helpers_agree(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node not installed')
        with tempfile.TemporaryDirectory() as tmp:
            file_path = os.path.join(tmp, 'export.csv')
            with open(file_path, 'w', encoding='utf-8', newline='') as handle:
                handle.write('﻿Data;Pagato da;Importo (€)\r\n03/10/2026;Anna;45,50\r\n')
            table = cases(file_path)
            done = subprocess.run([node, '-e', NODE_RUNNER, str(SUPPORT / 'leggi_dati.js')], input=json.dumps(table),
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            answers = json.loads(done.stdout)
            expected = [python_answer(name, args) for name, args in table]
        self.assertEqual(len(answers), len(table))
        for (name, args), js, py in zip(table, answers, expected):
            with self.subTest(function=name, args=args):
                if isinstance(py, float) and isinstance(js, (int, float)):
                    self.assertAlmostEqual(js, py, places=6)
                else:
                    self.assertEqual(js, py)


if __name__ == '__main__':
    unittest.main()

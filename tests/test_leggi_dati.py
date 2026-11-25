"""The host's data helper reads the files people actually have (native tests 2026-10-20..23)."""
import sys
import unittest
from datetime import datetime, time, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts' / 'developer-support'))
from leggi_dati import find_column, load_table, parse_date, parse_duration, parse_number, parse_time  # noqa: E402


class RealFiles(unittest.TestCase):
    def test_semicolon_export_with_units_and_timestamp(self):
        header, rows = load_table('Timestamp;Temperatura (°C);Umidità (%)\n20/10/2026 00:10;14,1;76,3\n\n')
        self.assertEqual((find_column(header, 'date'), find_column(header, 'temperatura'), find_column(header, 'umidita')), (0, 1, 2))
        self.assertEqual(parse_date(rows[0][0]), datetime(2026, 10, 20, 0, 10))
        self.assertEqual(parse_number(rows[0][1]), 14.1)

    def test_bank_export_amount_and_category(self):
        header, rows = load_table('Data operazione;Data valuta;Descrizione;Categoria;Importo (EUR)\n'
                                  '01/07/2026;01/07/2026;POS;Ristoranti;-1.103,59\n')
        self.assertEqual((find_column(header, 'date'), find_column(header, 'category'), find_column(header, 'amount')), (0, 3, 4))
        self.assertEqual(parse_number(rows[0][4]), -1103.59)

    def test_a_date_column_is_not_taken_for_a_value_that_shares_a_word(self):
        header, _ = load_table('Data lettura;Lettura contatore (kWh)\n01/07/2026;15238,3\n')
        self.assertEqual((find_column(header, 'date'), find_column(header, 'lettura', 'kwh')), (0, 1))
        header, _ = load_table('Order Date,Customer,Total (€)\n2026-08-26 16:44,Elena,188.03\n')
        self.assertEqual((find_column(header, 'date'), find_column(header, 'name', 'cliente', 'customer'),
                          find_column(header, 'amount', 'totale', 'total')), (0, 1, 2))

    def test_no_header_and_quoted_commas(self):
        self.assertEqual(load_table('2026-01-01,7.5\n2026-01-02,8\n')[0], [])
        header, rows = load_table('Nome,Note\nAnna,"caffè, tè"\n')
        self.assertEqual(rows[0][1], 'caffè, tè')

    def test_carriage_return_line_endings(self):
        # Excel for Mac 'CSV (Macintosh)' ends lines with a bare CR; the reader used to raise on it
        header, rows = load_table('Data;Importo\r01/02/2026;12,00\r02/02/2026;"3,5"\r')
        self.assertEqual((header, rows), (['Data', 'Importo'], [['01/02/2026', '12,00'], ['02/02/2026', '3,5']]))

    def test_numbers_dates_and_times(self):
        for text, value in (('1.234,50', 1234.5), ('1,234.50', 1234.5), ('7,5', 7.5), ('-12,30 €', -12.3), ('(12.30)', -12.3)):
            self.assertEqual(parse_number(text), value, text)
        for text in ('2026-10-20 14:03:22', '20/10/2026 14:03', '2026-10-20T14:03:22Z', '20.10.2026'):
            self.assertIsNotNone(parse_date(text), text)
        self.assertEqual(parse_time('9.05'), time(9, 5))
        self.assertIsNone(parse_number('n/d'))

    def test_durations_as_apps_export_them(self):
        # 2026-10-23: '1:07:05' read as 10705 made every running pace ~100 times too large
        header, rows = load_table('Data;Distanza (km);Durata\n08/01/2026 07:30;10,75;1:07:05\n03/01/2026 07:30;5,32;33:42\n')
        self.assertEqual((find_column(header, 'distanza'), find_column(header, 'duration')), (1, 2))
        self.assertEqual(parse_duration(rows[0][2]), timedelta(hours=1, minutes=7, seconds=5))
        self.assertEqual(parse_duration(rows[1][2]), timedelta(minutes=33, seconds=42))
        for text, value in (('45', timedelta(minutes=45)), ('52,5', timedelta(minutes=52, seconds=30)),
                            ('1h 05m', timedelta(hours=1, minutes=5)), ('1h05\'30"', timedelta(hours=1, minutes=5, seconds=30)),
                            ('38 min', timedelta(minutes=38)), ('PT1H2M3S', timedelta(hours=1, minutes=2, seconds=3)),
                            ('3725 s', timedelta(seconds=3725))):
            self.assertEqual(parse_duration(text), value, text)
        self.assertIsNone(parse_duration('veloce'))
        self.assertEqual(find_column(['Date', 'Distance', 'Moving Time'], 'duration'), 2)

    def test_a_payer_column_is_a_name(self):
        # 2026-10-23: a Node program matched 'chi ha pagato' literally and crashed on a real export
        header, _ = load_table('Data;Pagato da;Importo (€);Descrizione\n03/10/2026;Anna;45,50;Spesa\n')
        self.assertEqual((find_column(header, 'date'), find_column(header, 'name'), find_column(header, 'amount'),
                          find_column(header, 'description')), (0, 1, 2, 3))
        for payer in ('Chi ha pagato', 'Paid by', 'Payer'):
            self.assertEqual(find_column(['Date', payer, 'Amount'], 'name'), 1, payer)

    def test_a_time_or_a_date_is_never_a_number(self):
        for text in ('33:42', '1:07:05', '03/01/2026', '2026-01-03'):
            self.assertIsNone(parse_number(text), text)


    def test_a_missing_file_is_named_not_read_as_data(self):
        # collaudo-app 2026-11-24: load_table('spese.csv') with no such file parsed the name as a CSV
        # (header ['spese.csv']), and the program said «colonna 'categoria' non trovata».
        for name in ('spese.csv', 'dati/spese.tsv', 'export'):
            with self.assertRaises(FileNotFoundError, msg=name):
                load_table(name)
        self.assertEqual(load_table('a;b\n1;2\n'), (['a', 'b'], [['1', '2']]))
        self.assertEqual(load_table('a,b')[0], ['a', 'b'])

if __name__ == '__main__':
    unittest.main()

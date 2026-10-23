"""The host's data helper reads the files people actually have (native tests 2026-10-20..23)."""
import sys
import unittest
from datetime import datetime, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts' / 'developer-support'))
from leggi_dati import find_column, load_table, parse_date, parse_number, parse_time  # noqa: E402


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

    def test_numbers_dates_and_times(self):
        for text, value in (('1.234,50', 1234.5), ('1,234.50', 1234.5), ('7,5', 7.5), ('-12,30 €', -12.3), ('(12.30)', -12.3)):
            self.assertEqual(parse_number(text), value, text)
        for text in ('2026-10-20 14:03:22', '20/10/2026 14:03', '2026-10-20T14:03:22Z', '20.10.2026'):
            self.assertIsNotNone(parse_date(text), text)
        self.assertEqual(parse_time('9.05'), time(9, 5))
        self.assertIsNone(parse_number('n/d'))


if __name__ == '__main__':
    unittest.main()

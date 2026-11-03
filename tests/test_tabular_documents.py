"""Tabular attachments in chat are read as their rows, not split at decimal commas.

On 2026-10-30 (final6 retest) a CSV with ";" between fields and "," as the decimal mark was summed
in chat as 456,10 € instead of 458,75 €: Open WebUI's CSV loader reads every file as comma-separated
(`csv.DictReader`), so "…;79,50" became "…;79" plus "None: 50", and `search_document` returned those
broken lines. Now the separator is detected, values stay whole, and the tool answers from the file.
"""
import asyncio
import json
import sys
import tempfile
import types
import unittest
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / 'tests' / 'fixtures' / 'documents'
sys.path.insert(0, str(ROOT / 'scripts'))
import earendel_tabular as tabular  # noqa: E402
import open_webui_serve as serve  # noqa: E402
import write_file_tool as tool  # noqa: E402

SPESE = DOCS / 'spese-ottobre.csv'
UTENZE = DOCS / 'utenze-2023-2025.csv'
TOTAL = Decimal('458.75')


def amount(text):
    return Decimal(text.replace('.', '').replace(',', '.'))


class Delimiters(unittest.TestCase):
    def test_semicolon_with_decimal_commas_comma_tab_and_pipe(self):
        self.assertEqual(tabular.delimiter(SPESE.read_text(encoding='utf-8')), ';')
        self.assertEqual(tabular.delimiter('nome,importo\nRossi,10\nBianchi,20\n'), ',')
        self.assertEqual(tabular.delimiter('nome\timporto\nRossi\t10,5\n'), '\t')
        self.assertEqual(tabular.delimiter('nome|importo\nRossi|10,5\nVerdi|1.200,00\n'), '|')
        # Every data row has one decimal comma, but the header has none: still ";".
        self.assertEqual(tabular.delimiter('a;b\nx;1,5\ny;2,5\n'), ';')
        self.assertIsNone(tabular.delimiter('Una lettera\nsenza colonne.\n'))

    def test_rows_keep_decimal_commas_thousands_and_quoted_separators(self):
        table = tabular.parse(SPESE.read_text(encoding='utf-8'))
        self.assertEqual(table['columns'], ['Data', 'Descrizione', 'Categoria', 'Importo (€)'])
        self.assertEqual(len(table['rows']), 5)
        self.assertEqual(table['rows'][1]['Descrizione'], 'Bollette; luce e gas')
        self.assertEqual(sum(amount(r['Importo (€)']) for r in table['rows']), TOTAL)
        self.assertTrue(all(None not in r and 'None' not in r for r in table['rows']))
        wide = tabular.parse('a;b\n1;2;3\n')
        self.assertEqual(wide['rows'][0], {'a': '1', 'b': '2', 'colonna 3': '3'}, 'extra cells get a name, never None')
        self.assertEqual(tabular.parse('nome;importo\nVerdi;1.200,00\n')['rows'][0]['importo'], '1.200,00')


class Ingestion(unittest.TestCase):
    """What Open WebUI stores for an uploaded CSV, through the loader serve.py installs."""

    def test_each_row_is_stored_whole_with_its_column_names(self):
        documents = tabular.row_documents(str(SPESE), 'utf-8')
        self.assertEqual(len(documents), 5)
        first = documents[0]
        self.assertIn('Importo (€): 79,50', first)
        self.assertIn('Descrizione: Spesa al mercato', first)
        self.assertNotIn('None', '\n'.join(documents))
        self.assertIn('Descrizione: Bollette; luce e gas', documents[1])

    def test_serve_stores_a_table_as_its_first_lines_never_row_by_row(self):
        """docs/design/big-tables.md: the host answers over every row; Open WebUI embeds one small
        document (live final28f: 874 rows embedded on the CPU, twelve minutes without an answer)."""
        class Document:
            def __init__(self, page_content, metadata):
                self.page_content, self.metadata = page_content, metadata

        class CSVLoaderWithSummary:
            def __init__(self, file_path, filename, encoding):
                self.file_path, self.filename, self.encoding = file_path, filename, encoding

            def load(self):
                raise AssertionError('the comma-only loader ran')

        loaders = types.SimpleNamespace(CSVLoaderWithSummary=CSVLoaderWithSummary, Document=Document)
        self.assertTrue(serve.patch_csv_loader(loaders))
        docs = loaders.CSVLoaderWithSummary(str(SPESE), 'spese-ottobre.csv', 'utf-8').load()
        self.assertEqual(len(docs), 1)
        self.assertIn('125,25', docs[0].page_content, 'the rows as written')
        self.assertIn('query_table', docs[0].page_content)
        self.assertEqual(docs[0].metadata, {'source': str(SPESE)})
        self.assertFalse(serve.patch_csv_loader(types.SimpleNamespace()), 'another Open WebUI: left as it is')

    def test_a_big_csv_is_stored_as_twenty_lines(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'grande.csv'
            path.write_text('a;b\n' + ''.join(f'{i};{i},5\n' for i in range(100_000)), encoding='utf-8')
            text = tabular.preview_text(path)
        self.assertEqual(len(text.splitlines()), 1 + 1 + tabular.PREVIEW_LINES)
        self.assertLess(len(text), 1000)

    def test_serve_stores_a_workbook_as_the_first_rows_of_each_sheet(self):
        class Document:
            def __init__(self, page_content, metadata):
                self.page_content, self.metadata = page_content, metadata

        class ExcelLoader:
            def __init__(self, file_path):
                self.file_path = file_path

            def load(self):
                return ['whole workbook']

        loaders = types.SimpleNamespace(ExcelLoader=ExcelLoader, Document=Document)
        saved = tabular.workbook_preview_text
        try:
            tabular.workbook_preview_text = lambda path: f'Sheet: Fatture\nCliente\tImporto ({path})'
            self.assertTrue(serve.patch_excel_loader(loaders))
            docs = loaders.ExcelLoader('/tmp/registro.xlsx').load()
        finally:
            tabular.workbook_preview_text = saved
        self.assertEqual([d.page_content for d in docs], ['Sheet: Fatture\nCliente\tImporto (/tmp/registro.xlsx)'])
        self.assertFalse(serve.patch_excel_loader(types.SimpleNamespace()))


class Tool(unittest.TestCase):
    def run_tool(self, text, broken_content, original, also=None):
        file = types.SimpleNamespace(id='f1', filename='spese-ottobre.csv', path='uploads/f1_spese-ottobre.csv',
                                     data={'content': broken_content})

        async def accessible(files, user, file_id=None):
            return [({'id': 'f1', 'name': 'spese-ottobre.csv'}, file)]

        tool.ACCESSIBLE_FILES = accessible
        tool.ORIGINAL_TEXT = lambda f: original
        self.addCleanup(setattr, tool, 'ACCESSIBLE_FILES', None)
        self.addCleanup(setattr, tool, 'ORIGINAL_TEXT', None)
        return json.loads(asyncio.run(tool.Tools().search_document(text, also=also, __files__=[{'type': 'file', 'id': 'f1'}], __user__={'id': 'u'})))

    def test_rows_come_from_the_file_not_from_the_broken_extraction(self):
        # What Open WebUI stored before this fix: the decimal comma split every amount.
        broken = 'Data;Descrizione;Categoria;Importo (€): 05/10/2026;Spesa al mercato;Casa;79\nNone: 50'
        found = self.run_tool('/2026', broken, SPESE.read_text(encoding='utf-8'))
        rows = found['files'][0]
        self.assertEqual(rows['lines_found'], 5)
        self.assertEqual(rows['columns'], ['Data', 'Descrizione', 'Categoria', 'Importo (€)'])
        self.assertEqual(rows['lines'][0]['text'], '05/10/2026;Spesa al mercato;Casa;79,50')
        self.assertEqual(sum(amount(line['cells']['Importo (€)']) for line in rows['lines']), TOTAL)
        self.assertNotIn('None', json.dumps(found))

    def test_a_column_name_takes_every_row_and_the_tool_sums_it(self):
        # Live final27f (2026-11-02, Arc Heavy): «Quanto ho speso in totale per ogni anno?» on this
        # file. The model searched "importo" with each year, found nothing (the column name is in no
        # row) and answered 1.569,00 / 1.598,99 / 1.674,61 € "calcolato dai dati del file". The
        # exact totals (python csv) are these.
        original = UTENZE.read_text(encoding='utf-8')
        for year, total in (('2023', '2064,54'), ('2024', '1946,69'), ('2025', '2113,34')):
            found = self.run_tool('importo', '', original, also=year)['files'][0]
            self.assertEqual(found['lines_found'], 24, year)
            self.assertEqual(found['totals'], {'importo': {'sum': total, 'rows': 24}}, year)
            self.assertIn('somme esatte', found['note'])
        everything = self.run_tool('Importo', '', original)['files'][0]
        self.assertEqual(everything['lines_found'], 72, 'the header is not a row')
        self.assertEqual(everything['totals']['importo']['sum'], '6124,57')

    def test_sums_cover_every_row_found_and_only_numeric_columns(self):
        count = tool.SEARCH_LINES + 20
        rows = '\n'.join(f'2026-{n:03d};voce {n};1.000,{n % 100:02d}' for n in range(1, count + 1))
        found = self.run_tool('2026', '', 'data;voce;importo\n' + rows + '\n')['files'][0]
        self.assertTrue(found['truncated'], 'more rows than one page shows')
        expected = sum(Decimal(1000) + Decimal(n % 100) / 100 for n in range(1, count + 1))
        self.assertEqual(found['totals'], {'importo': {'sum': f'{expected}'.replace('.', ','), 'rows': count}})
        dotted = self.run_tool('x', '', 'nome,prezzo\nx,10.5\nx,0.25\ny,3\n')['files'][0]
        self.assertEqual(dotted['totals'], {'prezzo': {'sum': '10.75', 'rows': 2}})
        mixed = self.run_tool('a', '', 'k;v\na;12\na;n.d.\n')['files'][0]
        self.assertNotIn('totals', mixed, 'a column with a value that is not a number has no sum')
        found = self.run_tool('/2026', '', SPESE.read_text(encoding='utf-8'))['files'][0]
        self.assertEqual(amount(found['totals']['Importo (€)']['sum']), TOTAL)

    def test_nothing_found_says_that_no_total_was_computed(self):
        found = self.run_tool('gas', '', UTENZE.read_text(encoding='utf-8'), also='2023')['files'][0]
        self.assertEqual(found['lines_found'], 0)
        self.assertNotIn('totals', found)
        self.assertIn('nessun totale', found['note'])
        self.assertIn('data, voce, importo', found['note'])

    def test_a_text_document_is_searched_as_before(self):
        found = self.run_tool('mercato', 'Il mercato apre alle 8.\nChiude alle 13.', None)
        self.assertEqual(found['files'][0]['lines_found'], 1)
        self.assertNotIn('columns', found['files'][0])


if __name__ == '__main__':
    unittest.main()

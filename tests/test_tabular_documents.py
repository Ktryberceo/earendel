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

    def test_serve_replaces_the_comma_only_loader(self):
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
        self.assertEqual(len(docs), 5)
        self.assertIn('Importo (€): 125,25', docs[2].page_content)
        self.assertEqual(docs[2].metadata, {'source': str(SPESE), 'row': 2})
        self.assertFalse(serve.patch_csv_loader(types.SimpleNamespace()), 'another Open WebUI: left as it is')


class Tool(unittest.TestCase):
    def run_tool(self, text, broken_content, original):
        file = types.SimpleNamespace(id='f1', filename='spese-ottobre.csv', path='uploads/f1_spese-ottobre.csv',
                                     data={'content': broken_content})

        async def accessible(files, user, file_id=None):
            return [({'id': 'f1', 'name': 'spese-ottobre.csv'}, file)]

        tool.ACCESSIBLE_FILES = accessible
        tool.ORIGINAL_TEXT = lambda f: original
        self.addCleanup(setattr, tool, 'ACCESSIBLE_FILES', None)
        self.addCleanup(setattr, tool, 'ORIGINAL_TEXT', None)
        return json.loads(asyncio.run(tool.Tools().search_document(text, __files__=[{'type': 'file', 'id': 'f1'}], __user__={'id': 'u'})))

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

    def test_a_text_document_is_searched_as_before(self):
        found = self.run_tool('mercato', 'Il mercato apre alle 8.\nChiude alle 13.', None)
        self.assertEqual(found['files'][0]['lines_found'], 1)
        self.assertNotIn('columns', found['files'][0])


if __name__ == '__main__':
    unittest.main()

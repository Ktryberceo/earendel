"""Counting in an attached document is done on its text, not by the model's eye.

On 2026-10-30 Heavy, with registro-condominio.txt (74K tokens) in context, answered 14 for the
interventions of Fabbro Colombo in 2016 with thinking on, capped or off; the file has 13. The chat's
`search_document` tool counts exact occurrences and returns the lines found.
"""
import asyncio
import json
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / 'tests' / 'fixtures' / 'documents'
sys.path.insert(0, str(ROOT / 'scripts'))
import write_file_tool as tool  # noqa: E402


class SearchTextTests(unittest.TestCase):
    def setUp(self):
        self.condominio = (DOCS / 'registro-condominio.txt').read_text()
        self.assemblee = (DOCS / 'registro-assemblee.txt').read_text()

    def test_interventions_of_one_firm_in_one_year(self):
        found = tool.search_text(self.condominio, 'Fabbro Colombo', also='2016')
        self.assertEqual(found['lines_found'], 13)
        self.assertEqual(found['occurrences'], 13)
        self.assertTrue(all('2016' in l['text'] and 'Fabbro Colombo' in l['text'] for l in found['lines']))
        self.assertEqual(found['lines'][0]['line'], 6, 'line numbers as in the file (Voce 2, 12/01/2016)')

    def test_every_occurrence_of_a_name(self):
        found = tool.search_text(self.assemblee, 'Falegnameria Brenna & Figli')
        self.assertEqual(found['occurrences'], 37)
        self.assertEqual(tool.search_text(self.assemblee, 'falegnameria brenna & figli')['occurrences'], 37,
                         'case is ignored by default')
        self.assertEqual(tool.search_text(self.assemblee, 'falegnameria brenna & figli', ignore_case=False)['occurrences'], 0)
        self.assertEqual(tool.search_text(self.condominio, 'Falegnameria Brenna & Figli')['occurrences'], 0)

    def test_two_on_one_line_count_twice_and_long_results_are_cut_but_counted(self):
        text = '\n'.join(['Rossi e Rossi'] * 100)
        found = tool.search_text(text, 'rossi', limit=10)
        self.assertEqual((found['occurrences'], found['lines_found'], len(found['lines'])), (200, 100, 10))
        self.assertTrue(found['truncated'])


class ToolTests(unittest.TestCase):
    def test_the_tool_reads_the_attached_files_text(self):
        content = (DOCS / 'registro-condominio.txt').read_text()
        file = types.SimpleNamespace(id='f1', filename='registro-condominio.txt', data={'content': content})

        async def accessible(files, user, file_id=None):
            return [({'id': 'f1', 'name': 'registro-condominio.txt'}, file)]

        tool.ACCESSIBLE_FILES = accessible
        self.addCleanup(setattr, tool, 'ACCESSIBLE_FILES', None)
        result = asyncio.run(tool.Tools().search_document(
            'Fabbro Colombo', also='2016', __files__=[{'type': 'file', 'id': 'f1'}], __user__={'id': 'u'}))
        found = json.loads(result)
        self.assertEqual(found['files'][0]['name'], 'registro-condominio.txt')
        self.assertEqual(found['files'][0]['lines_found'], 13)

    def test_without_an_attached_file_it_says_so(self):
        async def accessible(files, user, file_id=None):
            return []

        tool.ACCESSIBLE_FILES = accessible
        self.addCleanup(setattr, tool, 'ACCESSIBLE_FILES', None)
        result = json.loads(asyncio.run(tool.Tools().search_document('x', __files__=[], __user__={'id': 'u'})))
        self.assertIn('error', result)


if __name__ == '__main__':
    unittest.main()

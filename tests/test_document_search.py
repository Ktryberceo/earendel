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


class TruncatedResultTests(unittest.TestCase):
    """final7 retest, 2026-10-30: asked for the highest section, Heavy answered 59. The result said
    occurrences 61 but listed lines only up to "Sezione 59" with truncated: true, and the model took
    the last listed line for the last one. registro-sezioni.txt has the same shape: a title line that
    says "sezione", then Sezione 1 to 60."""

    def setUp(self):
        self.registro = (DOCS / 'registro-sezioni.txt').read_text()

    def test_the_live_shape_shows_the_last_occurrence_and_says_what_is_missing(self):
        found = tool.search_text(self.registro, 'Sezione')
        self.assertEqual((found['occurrences'], found['lines_found'], len(found['lines'])), (61, 61, 60))
        self.assertTrue(found['truncated'])
        self.assertIn('Sezione 59 ', found['lines'][-1]['text'], 'the first 60 lines, as in the live run')
        self.assertIn('Sezione 60 ', found['last']['text'])
        self.assertEqual(found['first']['line'], 1)
        self.assertEqual(found['shown'], {'from': 1, 'to': 60, 'of': 61})
        for words in ('60', '61', 'offset=60', 'last='):
            self.assertIn(words, found['note'])
        self.assertEqual(len(found['all_lines']), 61, 'a compact list of every line found, when it fits')
        self.assertTrue(found['all_lines'][-1].startswith(f"{found['last']['line']}: Sezione 60 "))

    def test_the_rest_is_reachable_with_offset_or_last(self):
        rest = tool.search_text(self.registro, 'Sezione', offset=60)
        self.assertEqual([l['text'][:11] for l in rest['lines']], ['Sezione 60 '])
        self.assertEqual(rest['shown'], {'from': 61, 'to': 61, 'of': 61})
        self.assertIn('offset=0', rest['note'], 'the earlier lines, never an offset past the end')
        tail = tool.search_text(self.registro, 'Sezione', last=3)
        self.assertEqual([l['text'][:11] for l in tail['lines']], ['Sezione 58 ', 'Sezione 59 ', 'Sezione 60 '])
        self.assertEqual(tail['shown'], {'from': 59, 'to': 61, 'of': 61})

    def test_a_complete_result_has_no_note_and_odd_paging_values_are_bounded(self):
        whole = tool.search_text(self.registro, 'Sezione 1 ')
        self.assertFalse(whole['truncated'])
        self.assertNotIn('note', whole)
        self.assertNotIn('all_lines', whole)
        self.assertEqual(whole['first'], whole['last'])
        for offset, last in ((-5, None), (10_000, None), ('7', None), (0, -2), (0, 'x'), (0, 10_000)):
            found = tool.search_text(self.registro, 'Sezione', offset=offset, last=last)
            self.assertLessEqual(len(found['lines']), tool.SEARCH_LINES, (offset, last))
            self.assertIn('Sezione 60 ', found['last']['text'], (offset, last))
        nothing = tool.search_text(self.registro, 'Sezione 61')
        self.assertEqual((nothing['occurrences'], nothing['lines'], nothing['first'], nothing['last']), (0, [], None, None))

    def test_a_huge_result_stays_small_and_keeps_both_ends(self):
        text = '\n'.join(f'riga {n} con Rossi' for n in range(1, 200_001))
        found = tool.search_text(text, 'rossi')
        self.assertNotIn('all_lines', found, 'too many to list')
        self.assertEqual((found['first']['line'], found['last']['line']), (1, 200_000))
        self.assertLess(len(json.dumps(found)), 40_000)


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

    def test_the_tool_pages_through_a_truncated_result(self):
        content = (DOCS / 'registro-sezioni.txt').read_text()
        file = types.SimpleNamespace(id='f1', filename='registro-sezioni.txt', data={'content': content})

        async def accessible(files, user, file_id=None):
            return [({'id': 'f1', 'name': 'registro-sezioni.txt'}, file)]

        tool.ACCESSIBLE_FILES = accessible
        self.addCleanup(setattr, tool, 'ACCESSIBLE_FILES', None)
        call = lambda **paging: json.loads(asyncio.run(tool.Tools().search_document(
            'Sezione', __files__=[{'type': 'file', 'id': 'f1'}], __user__={'id': 'u'}, **paging)))
        first = call()
        self.assertTrue(first['truncated'])
        self.assertIn('Sezione 60 ', first['files'][0]['last']['text'])
        self.assertIn('offset=60', first['note'])
        self.assertEqual([l['text'][:11] for l in call(offset=60)['files'][0]['lines']], ['Sezione 60 '])
        self.assertEqual([l['text'][:11] for l in call(last=1)['files'][0]['lines']], ['Sezione 60 '])

    def test_without_an_attached_file_it_says_so(self):
        async def accessible(files, user, file_id=None):
            return []

        tool.ACCESSIBLE_FILES = accessible
        self.addCleanup(setattr, tool, 'ACCESSIBLE_FILES', None)
        result = json.loads(asyncio.run(tool.Tools().search_document('x', __files__=[], __user__={'id': 'u'})))
        self.assertIn('error', result)


if __name__ == '__main__':
    unittest.main()

"""A large business table in chat answers from Earendel's exact table path, in seconds.

Live final28f (2026-11-03): a 174 KB CSV of receivables (874 rows, 18 quoted columns, UTF-8 with BOM,
one column without a name, amounts like 5947.5, dates like 30/01/2024) and «quanto c'è da incassare
in totale, quanto è già scaduto e quanto è oltre 90 giorni?». Being over 24,000 characters it was not
sent as its own text; the question asks for a total, and Open WebUI's stored "column: value" text
(361,605 characters) passed fits_whole's three bytes a token, so the whole of it went to Heavy:
177,615 tokens to read while the documents model embedded the same rows on the CPU. No answer after
ten minutes. The table now goes as a short sample with the exact figures, and search_document filters
rows by value, number or date, so totals over any condition are computed, not read by the model.

The fixture has the same shape with invented names; the real file is never used.
"""
import asyncio
import csv
import datetime
import io
import json
import random
import sys
from unittest.mock import patch
import unittest
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import context_budget as cb  # noqa: E402
import earendel_tabular as tabular  # noqa: E402
import write_file_tool as tool  # noqa: E402

TODAY = datetime.date(2026, 11, 3)
COLUMNS = ['Fattura', 'Data', 'Cliente', 'Partita IVA', 'Agente', 'Zona', 'Scadenza', 'Ritardo', 'Importo',
           'Incassato', 'Da incassare', 'Stato', 'Banca', 'Pagamento', 'Valuta', '', 'Note', 'Aggiornato']


def receivables(rows=874, seed=28):
    """A table shaped like the live one: invented customers, quoted cells, BOM, CRLF, an unnamed column."""
    rng = random.Random(seed)
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator='\r\n')
    writer.writerow(COLUMNS)
    for i in range(rows):
        issued = datetime.date(2024, 1, 1) + datetime.timedelta(days=rng.randrange(0, 1000))
        due = issued + datetime.timedelta(days=rng.choice([30, 60, 90]))
        late = max(0, (TODAY - due).days) if rng.random() < 0.7 else 0
        amount = round(rng.uniform(80, 12000), 2)
        paid = round(amount * rng.choice([0, 0, 0.5, 1]), 2)
        rest = round(amount - paid, 2)
        state = 'Incassata' if rest == 0 else ('Scaduta' if late > 0 else 'Aperta')
        writer.writerow([f'{issued.year}/{i + 1:04d}', issued.strftime('%d/%m/%Y'), f'Cliente Esempio {rng.randrange(140):03d} S.r.l.',
                         f'IT{rng.randrange(10 ** 10, 10 ** 11)}', rng.choice(['Agente Rossi', 'Agente Verdi', 'Agente Neri']),
                         rng.choice(['Nord', 'Centro', 'Sud']), due.strftime('%d/%m/%Y'), str(late), f'{amount}', f'{paid}', f'{rest}',
                         state, rng.choice(['Banca Alfa', 'Banca Beta', 'Banca Gamma', 'Banca Delta']),
                         rng.choice(['Bonifico 30 gg', 'RiBa 90 gg', 'Rimessa diretta']), 'EUR', '',
                         rng.choice(['', 'sollecito inviato', 'contestata in parte']), (due + datetime.timedelta(days=5)).strftime('%d/%m/%Y')])
    return '﻿' + out.getvalue()


def stored(text):
    """What Open WebUI keeps as the file's content: one "column: value" block per row (about twice longer)."""
    return '\n\n'.join(tabular.row_documents_text(text))


def expected(text, keep):
    rows = tabular.parse(text)['rows']
    return sum((Decimal(r['Da incassare']) for r in rows if keep(r)), Decimal(0))


def day(value):
    d, m, y = value.split('/')
    return datetime.date(int(y), int(m), int(d))


class LargeTableInChat(unittest.TestCase):
    QUESTION = "Dal file allegato: quanto c'è da incassare in totale, quanto di questo è già scaduto e quanto è oltre 90 giorni?"

    def inlet(self, text, status='pending'):
        record = {'status': status, 'content': stored(text), 'name': 'crediti.csv', 'original': text}

        async def lookup(file_id):
            return record
        item = {'type': 'file', 'id': 'f', 'name': 'crediti.csv'}
        body = {'model': 'qwen3.6:35b-coding', 'files': [item], 'metadata': {'files': None},
                'messages': [{'role': 'user', 'content': self.QUESTION}]}
        body['metadata']['files'] = body['files']
        tables = []
        # Count full traversals of the parsed rows during ingestion, excluding fixture setup.
        parse = tabular.parse
        passes = 0

        class Rows(list):
            def __iter__(self):
                nonlocal passes
                passes += 1
                return super().__iter__()

        def counted_parse(*args, **kwargs):
            table = parse(*args, **kwargs)
            table['rows'] = Rows(table['rows'])
            return table

        with patch.object(tabular, 'parse', side_effect=counted_parse) as parsed:
            found = asyncio.run(cb.choose_file_context(body, lookup, self.QUESTION, tables))
        self.assertLessEqual(parsed.call_count, 2, 'one parse for the figures and at most one for the sample')
        return body, tables, found, passes

    def test_the_live_shape_goes_as_a_sample_with_the_figures_not_whole(self):
        text = receivables()
        self.assertGreater(len(text.encode('utf-8')), 150_000)
        self.assertGreater(len(stored(text)), cb.WHOLE_FILE_CHARS, 'the stored text is the one that went whole live')
        body, tables, found, passes = self.inlet(text)
        item = body['files'][0]
        self.assertEqual(item['type'], 'text', 'never the file item: Open WebUI would put its whole text in the prompt')
        self.assertEqual(item.get('context'), 'full')
        self.assertLessEqual(len(item['content']), cb.TABLE_SAMPLE_CHARS + 600)
        self.assertIn('874', item['content'])
        self.assertIn('search_document', item['content'])
        self.assertTrue(item['content'].splitlines()[1].startswith('"Fattura"'), item['content'][:300])
        self.assertIs(body['metadata']['files'][0], item, 'Open WebUI reads metadata.files: the same item')
        self.assertEqual(len(tables), 1)
        self.assertEqual(tables[0]['rows'], 874)
        self.assertFalse(found['reading'] or found['partial'])
        self.assert_linear_passes(tables[0], passes)

    def test_the_figures_note_points_to_exact_filters_for_what_it_does_not_list(self):
        _, tables, _, _ = self.inlet(receivables())
        note = cb.figures_note(tables)
        self.assertIn('where', note)
        self.assertLessEqual(len(note), cb.FIGURES_CHARS + 600)
        total = expected(receivables(), lambda r: True)
        self.assertIn(f'Da incassare {format(total, "f")}', note)

    def assert_linear_passes(self, table, passes):
        # Totals scan each column, candidate grouping keys scan each nonnumeric column,
        # and each grouping partitions all rows once regardless of its number of buckets.
        columns = len(table['columns'])
        self.assertLessEqual(passes, columns + columns - len(table['totals']) + len(table['groups']))

    def test_a_few_megabytes_stay_fast(self):
        text = receivables(rows=15_000, seed=3)
        self.assertGreater(len(text.encode('utf-8')), 3_000_000)
        body, tables, _, passes = self.inlet(text)
        self.assertEqual(tables[0]['rows'], 15_000)
        self.assert_linear_passes(tables[0], passes)
        self.assertLessEqual(len(body['files'][0]['content']), cb.TABLE_SAMPLE_CHARS + 600)

    def test_a_small_table_still_goes_whole(self):
        text = receivables(rows=40)
        self.assertLess(len(text), cb.SMALL_FILE_CHARS)
        body, _, _, _ = self.inlet(text, status='completed')
        self.assertEqual(body['files'][0], {'type': 'text', 'name': 'crediti.csv', 'content': text, 'context': 'full', 'earendel_file_id': 'f'})


class Access(unittest.TestCase):
    """The filter puts a table's text in the prompt itself, so it reads only files the person may read
    (security review 2026-11-03): Open WebUI's own check covers the file item, not this text."""

    class Found:
        id, user_id = 'f', 'owner'

    def test_owner_and_admin_read_others_and_anonymous_do_not(self):
        read = lambda user: asyncio.run(cb.may_read(self.Found(), user))
        self.assertTrue(read({'id': 'owner', 'role': 'user'}))
        self.assertTrue(read({'id': 'someone', 'role': 'admin'}))
        self.assertFalse(read({'id': 'someone', 'role': 'user'}), 'no Open WebUI here: no shared access found')
        self.assertFalse(read(None))
        self.assertFalse(read({'role': 'admin'}))

    def test_an_unreadable_table_never_reaches_the_prompt(self):
        text = receivables()
        calls = []

        async def lookup(file_id, user=None):
            calls.append(user)
            return None  # file_record's answer for a file this person may not read
        original = cb.file_record
        cb.file_record = lookup
        try:
            item = {'type': 'file', 'id': 'f', 'name': 'crediti.csv'}
            body = {'model': 'qwen3.6:35b-coding', 'files': [item], 'messages': [{'role': 'user', 'content': 'Totale?'}]}
            tables = []
            asyncio.run(cb.choose_file_context(body, None, 'Totale?', tables, user={'id': 'u2', 'role': 'user'}))
        finally:
            cb.file_record = original
        self.assertEqual(calls, [{'id': 'u2', 'role': 'user'}], 'the person asking is the one checked')
        self.assertEqual(body['files'][0]['type'], 'file', 'left to Open WebUI, which checks access itself')
        self.assertEqual(tables, [])
        self.assertNotIn(text[:40], json.dumps(body))


class FilteredTotals(unittest.TestCase):
    """search_document's `where`: rows kept by a number, a date or a value, summed exactly."""

    def search(self, text, where, column='Da incassare'):
        result = tool.search_table(text, column, None, True, where=where, today=TODAY)
        return result, Decimal(result['totals']['Da incassare']['sum']) if result.get('totals') else None

    def test_overdue_and_over_ninety_days_are_exact(self):
        text = receivables()
        _, over_90 = self.search(text, 'Ritardo > 90')
        self.assertEqual(over_90, expected(text, lambda r: int(r['Ritardo']) > 90))
        _, overdue = self.search(text, 'Scadenza < oggi')
        self.assertEqual(overdue, expected(text, lambda r: day(r['Scadenza']) < TODAY))
        result, both = self.search(text, 'Scadenza < 03/11/2026; Da incassare > 0')
        self.assertEqual(both, expected(text, lambda r: day(r['Scadenza']) < TODAY and Decimal(r['Da incassare']) > 0))
        self.assertIn('where', result)
        self.assertLess(len(json.dumps(result, ensure_ascii=False)), 8000, 'a total over conditions stays short to read (it was 46,000)')

    def test_a_value_condition_and_a_bad_condition(self):
        text = receivables()
        _, banca = self.search(text, 'Banca = banca alfa')
        self.assertEqual(banca, expected(text, lambda r: r['Banca'] == 'Banca Alfa'))
        result, _ = self.search(text, 'Colonna inesistente > 3')
        self.assertIn('Colonna inesistente', result['error'])
        self.assertIn('Ritardo', result['error'], 'the error lists the columns')

    def test_the_tool_takes_where(self):
        text = receivables()

        class File:
            filename, data, path = 'crediti.csv', {'content': ''}, 'x'
        tool.ACCESSIBLE_FILES = lambda files, user: asyncio.sleep(0, [({'name': 'crediti.csv'}, File())])
        tool.ORIGINAL_TEXT = lambda file: text
        try:
            answer = json.loads(asyncio.run(tool.Tools().search_document('Da incassare', where='Ritardo > 90')))
        finally:
            tool.ACCESSIBLE_FILES = tool.ORIGINAL_TEXT = None
        found = Decimal(answer['files'][0]['totals']['Da incassare']['sum'])
        self.assertEqual(found, expected(text, lambda r: int(r['Ritardo']) > 90))


if __name__ == '__main__':
    unittest.main()

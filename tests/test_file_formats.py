"""The chat's file tool renders the real format from the content the model writes (Markdown or text).

Live 2026-11-29: a presentation of earendel.io asked as a PDF. The model writes Markdown; the tool must
give a PDF whose pages carry that text (headings, bullets, «—», «€», curly quotes), a Word file, a
spreadsheet, a CSV, and say plainly when a format cannot be made here instead of writing text under a
binary name. Runs with the bundle's libraries when present (python-docx, python-pptx, openpyxl, pypdf)
and without them (Homebrew Python in scripts/check.sh)."""
import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")
import asyncio
import csv
import importlib.util
import io
import json
from pathlib import Path
import re
import sys
import unittest
import zipfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import write_file_tool as writer

DECK = """# Earendel
La stella più lontana. La mente più vicina.

## Cosa fa Arc
- **Progetti veri** — scrive i file e prova il codice.
- Documenti e tabelle: i totali li calcola Earendel, non il modello.
- Prezzo: 0 € «gratis», “sempre”.

---

## Modelli
| Livello | Modello |
|---|---|
| Light | Qwen3.5 4B |
| Medium | Gemma 4 26B |
"""


def pdf_text(payload):
    """The text shown on each page, read from the PDF's own content streams."""
    pages = []
    for stream in re.findall(rb'stream\n(.*?)\nendstream', payload, re.S):
        shown = re.findall(rb'\(((?:\\.|[^\\)])*)\)\s*Tj', stream)
        pages.append(' '.join(re.sub(rb'\\(.)', rb'\1', s).decode('cp1252') for s in shown))
    return pages


class FormatTests(unittest.TestCase):
    def test_pdf_pages_carry_the_markdown_text_without_its_marks(self):
        _name, payload = writer.prepare('Earendel-presentazione.pdf', DECK)
        pages = pdf_text(payload)
        self.assertEqual(len(pages), 2, 'a --- line starts a new page')
        text = ' '.join(pages)
        for words in ('Earendel', 'La stella più lontana.', 'Progetti veri — scrive', '0 € «gratis», “sempre”', 'Gemma 4 26B'):
            self.assertIn(words, text)
        self.assertNotIn('**', text)
        self.assertNotIn('## ', text)
        self.assertNotIn('|---', text)
        self.assertIn(b'Helvetica-Bold', payload, 'headings are set in bold')

    def test_pdf_lines_stay_inside_the_page(self):
        """Rendered live content: «POTREBBE USCIRE DAL BORDO DESTRO DELLA PAGINA» at 22 pt bold capitals is
        about 710 pt wide, past the 495 pt between the margins; a character count let it run off the page."""
        heading = '# UN TITOLO MOLTO LUNGO IN MAIUSCOLO CHE POTREBBE USCIRE DAL BORDO DESTRO DELLA PAGINA'
        lines = re.findall(rb'BT /F2 22 Tf 50 \d+ Td \(([^)]*)\) Tj ET', writer.prepare('a.pdf', heading)[1])
        self.assertGreaterEqual(len(lines), 3)
        self.assertTrue(all(len(line) <= 34 for line in lines), lines)
        text = ' '.join(pdf_text(writer.prepare('a.pdf', 'Richiesta → consegna, *Esempio illustrativo*.')[1]))
        self.assertIn('Richiesta -> consegna, Esempio illustrativo.', text)

    def test_pdf_is_checked_before_it_is_announced(self):
        self.assertTrue(writer.pdf_readable(writer.prepare('a.pdf', DECK)[1], DECK))
        self.assertFalse(writer.pdf_readable(b'%PDF-1.4\n%%EOF\n', DECK))
        with patch.object(writer, 'pdf_bytes', lambda text: b'%PDF-1.4\n%%EOF\n'):
            with self.assertRaises(ValueError):
                writer.prepare('a.pdf', DECK)

    def test_docx_has_bold_headings_and_the_text(self):
        _name, payload = writer.prepare('earendel.docx', DECK)
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            document = archive.read('word/document.xml').decode()
        self.assertIn('Progetti veri — scrive', document)
        self.assertIn('<w:b/>', document)
        self.assertNotIn('**', document)
        self.assertNotIn('## ', document)

    def test_a_markdown_table_becomes_rows_in_xlsx_and_csv(self):
        _name, sheet = writer.prepare('modelli.xlsx', DECK)
        with zipfile.ZipFile(io.BytesIO(sheet)) as archive:
            xml = archive.read('xl/worksheets/sheet1.xml').decode()
        self.assertIn('>Livello<', xml)
        self.assertIn('>Gemma 4 26B<', xml)
        self.assertNotIn('---', xml)
        _name, data = writer.prepare('modelli.csv', DECK)
        self.assertEqual(list(csv.reader(io.StringIO(data.decode()))),
                         [['Livello', 'Modello'], ['Light', 'Qwen3.5 4B'], ['Medium', 'Gemma 4 26B']])
        # A CSV written as CSV stays as written.
        self.assertEqual(writer.prepare('a.csv', 'a,b\n1,2\n')[1], b'a,b\n1,2\n')

    def test_markdown_and_text_are_written_as_given(self):
        self.assertEqual(writer.prepare('deck.md', DECK)[1], DECK.encode())
        self.assertEqual(writer.prepare('deck.txt', DECK)[1], DECK.encode())

    def test_pptx_is_made_with_the_bundle_library_or_refused_plainly(self):
        if importlib.util.find_spec('pptx') is not None:
            _name, payload = writer.prepare('earendel.pptx', DECK)
            from pptx import Presentation
            deck = Presentation(io.BytesIO(payload))
            titles = [s.shapes.title.text for s in deck.slides]
            self.assertEqual(titles[:2], ['Earendel', 'Cosa fa Arc'])
        with patch.dict(sys.modules, {'pptx': None}):
            with self.assertRaises(ValueError) as refused:
                writer.prepare('earendel.pptx', DECK)
        self.assertIn('PDF', str(refused.exception))
        self.assertIn('Word', str(refused.exception))

    def test_formats_that_cannot_be_made_are_refused_plainly_not_written_as_text(self):
        for name in ('a.doc', 'a.xls', 'a.ppt', 'a.key', 'a.pages', 'a.odt'):
            with self.subTest(name=name):
                with self.assertRaises(ValueError) as refused:
                    writer.prepare(name, DECK)
                self.assertIn('PDF', str(refused.exception))


class ResultTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        writer.WRITTEN.clear()
        writer.IN_FLIGHT.clear()

    async def test_the_result_says_the_file_exists_and_gives_its_link(self):
        events = []
        async def store(name, data, user):
            return 'abc-123'
        async def emit(event):
            events.append(event)
        with patch.object(writer, 'store', store):
            result = json.loads(await writer.Tools().write_file(
                'Earendel.pdf', DECK, __user__={'id': 'user'}, __metadata__={'message_id': 'reply'},
                __event_emitter__=emit))
        self.assertTrue(result['ok'])
        self.assertEqual(result['link'], '/api/v1/files/abc-123/content')
        self.assertIn('[Earendel.pdf](/api/v1/files/abc-123/content)', result['note'])
        self.assertIn('write_file', result['note'], 'it tells the model not to call the tool again')
        self.assertEqual(events[0]['data']['files'][0]['id'], 'abc-123')

    async def test_an_unavailable_format_answers_the_model_plainly(self):
        with patch.dict(sys.modules, {'pptx': None}):
            result = await writer.Tools().write_file('deck.pptx', DECK, __user__={'id': 'user'},
                                                     __metadata__={'message_id': 'reply'})
        self.assertIn('PDF', result)
        self.assertIn('PowerPoint', result)


if __name__ == '__main__': unittest.main()

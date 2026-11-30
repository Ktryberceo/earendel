"""Recordings, videos and scanned PDFs attached in chat are read by the host (docs/design/file-readers.md).

Open WebUI's upload handler sent a recording whole to the speech engine (no times, no language, one
request limit) and stored nothing for a video; its PDF loader found no text on a scanned page. serve.py
now sends them to the host's media route. The host itself is tested in Rust (host/crates/media,
host/crates/host/src/media_route.rs); here its answers come from a fake host on loopback.
"""
import asyncio
import json
import os
import sys
import threading
import types
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import earendel_media as media  # noqa: E402
import open_webui_serve as serve  # noqa: E402

TRANSCRIPT = 'riunione.m4a: registrazione audio, 12:04, lingua italiano. Trascrizione (whisper, sul Mac) con i tempi:\n[00:03] Buongiorno.'


class FakeHost:
    def __init__(self):
        self.asked = []
        self.reply_text = None
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                outer.asked.append((self.headers['Authorization'], body))
                if 'pages' in body:
                    reply = {'ok': True, 'pages': [[n, f'Testo letto della pagina {n}'] for n in body['pages']]}
                elif body['name'].endswith(('.m4a', '.mp4')):
                    reply = {'ok': True, 'text': TRANSCRIPT}
                elif outer.reply_text:
                    reply = {'ok': True, 'text': outer.reply_text}
                else:
                    reply = {'ok': False, 'reason': 'unsupported'}
                data = json.dumps(reply).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = HTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f'http://127.0.0.1:{self.server.server_port}/earendel/media'

    def close(self):
        self.server.shutdown()


class HostReads(unittest.TestCase):
    def setUp(self):
        self.host = FakeHost()
        os.environ['EARENDEL_MEDIA_URL'] = self.host.url
        os.environ['EARENDEL_MEDIA_KEY'] = 'k' * 64

    def tearDown(self):
        self.host.close()
        os.environ.pop('EARENDEL_MEDIA_URL', None)
        os.environ.pop('EARENDEL_MEDIA_KEY', None)

    def test_an_uploaded_recording_is_transcribed_by_the_host_with_its_real_name(self):
        files = types.SimpleNamespace()
        fallback = []

        async def original(request, file_path, metadata=None, user=None):
            fallback.append(file_path)
            return {'text': 'whole file, one line'}
        files.transcribe = original
        self.assertTrue(serve.patch_upload_transcription(files))
        path = '/uploads/0b1c2d3e-0000-4000-8000-123456789abc_riunione.m4a'
        self.assertEqual(asyncio.run(files.transcribe(None, path, {}, None)), {'text': TRANSCRIPT})
        self.assertEqual(self.host.asked, [('Bearer ' + 'k' * 64, {'path': path, 'name': 'riunione.m4a'})])
        self.assertEqual(fallback, [])
        # What the host cannot read goes to Open WebUI's own transcription, as before.
        other = '/uploads/0b1c2d3e-0000-4000-8000-123456789abc_nota.ogg'
        self.assertEqual(asyncio.run(files.transcribe(None, other, None, None)), {'text': 'whole file, one line'})
        self.assertEqual(fallback, [other])
        self.assertFalse(serve.patch_upload_transcription(types.SimpleNamespace()), 'another Open WebUI: left as it is')

    def test_scanned_pages_of_an_uploaded_pdf_are_read_by_ocr_in_page_and_single_mode(self):
        class Document:
            def __init__(self, page_content, metadata=None):
                self.page_content, self.metadata = page_content, metadata or {}

        made = {}

        class PDFLoader:
            def __init__(self, file_path):
                self.file_path = file_path

            def load(self):
                return made['docs']()
        loaders = types.SimpleNamespace(PDFLoader=PDFLoader)
        self.assertTrue(serve.patch_pdf_loader(loaders))
        text_page = 'Relazione tecnica sul restauro della torre campanaria, anno 1998.'
        made['docs'] = lambda: [Document(text_page), Document('  '), Document('3')]
        docs = loaders.PDFLoader('/uploads/x_verbale.pdf').load()
        self.assertEqual([d.page_content for d in docs], [text_page, 'Testo letto della pagina 2', 'Testo letto della pagina 3'])
        self.assertEqual(self.host.asked[-1][1], {'path': '/uploads/x_verbale.pdf', 'name': 'x_verbale.pdf', 'pages': [2, 3]})
        made['docs'] = lambda: [Document(text_page + '\n\f\n\f')]
        docs = loaders.PDFLoader('/uploads/x_verbale.pdf').load()
        self.assertEqual(docs[0].page_content, f'{text_page}\n\fTesto letto della pagina 2\n\fTesto letto della pagina 3')
        os.environ.pop('EARENDEL_MEDIA_URL')
        made['docs'] = lambda: [Document(''), Document('Printed caption')]
        docs = loaders.PDFLoader('/uploads/x_scan.pdf').load()
        self.assertIn('scanned image', docs[0].page_content)
        self.assertEqual(docs[1].page_content, 'Printed caption')
        # A PDF with text on every page never asks the host.
        asked = len(self.host.asked)
        made['docs'] = lambda: [Document(text_page), Document(text_page)]
        loaders.PDFLoader('/uploads/x_ok.pdf').load()
        self.assertEqual(len(self.host.asked), asked)

    def test_mail_calendars_and_archives_are_read_by_the_host(self):
        class Document:
            def __init__(self, page_content, metadata=None):
                self.page_content, self.metadata = page_content, metadata or {}

        class Loader:
            def load(self, filename, file_content_type, file_path):
                return [Document('Open WebUI')]
        loaders = types.SimpleNamespace(Loader=Loader, Document=Document)
        self.assertTrue(serve.patch_document_loader(loaders))
        self.host.reply_text = 'verbale.eml: e-mail, 1 message\n--- page 1 of 1 ---\nFrom: a@b.it'
        docs = Loader().load('verbale.eml', 'message/rfc822', '/uploads/x_verbale.eml')
        self.assertEqual([d.page_content for d in docs], [self.host.reply_text])
        self.assertEqual(self.host.asked[-1][1], {'path': '/uploads/x_verbale.eml', 'name': 'verbale.eml'})
        asked = len(self.host.asked)
        self.assertEqual(Loader().load('note.txt', 'text/plain', '/uploads/x_note.txt')[0].page_content, 'Open WebUI')
        self.assertEqual(len(self.host.asked), asked, 'other files never ask the host')
        stored = Loader().load('negozio.sqlite', 'application/octet-stream', '/uploads/x_negozio.sqlite')
        self.assertIn('query_table', stored[0].page_content)
        self.assertEqual(len(self.host.asked), asked, 'a data file is stored as a note, read later by query_table')
        for name in ['a.mbox', 'b.ics', 'c.vcf', 'd.doc', 'e.rtf', 'f.odt', 'g.webarchive', 'h.epub', 'i.zip', 'j.tar.gz', 'k.tgz', 'terms.docx', 'slides.pptx']:
            self.assertTrue(media.is_document_name(name), name)

    def test_pdf_layout_keeps_table_rows_and_the_original_reading_order(self):
        class Page(dict):
            def __init__(self, rows):
                self.rows = rows

            def extract_text(self, visitor_text):
                for value, x, y in self.rows:
                    visitor_text(value + '\n', [1, 0, 0, 1, 0, 0], [1, 0, 0, 1, x, y], {}, 12)
                return '\n'.join(value for value, _, _ in self.rows)

        table = Page([('Item', 50, 700), ('Fee', 150, 700), ('Cable', 50, 680), ('12.75', 150, 680)])
        self.assertEqual(media.pdf_page_text(table), 'Item\tFee\nCable\t12.75')
        columns = Page([('Left A', 50, 700), ('Left B', 50, 680), ('Right A', 350, 700), ('Right B', 350, 680)])
        self.assertEqual(media.pdf_page_text(columns), 'Left A\nLeft B\nRight A\nRight B')

    def test_widget_values_and_unsupported_binary_text(self):
        page = {'/Annots': [types.SimpleNamespace(get_object=lambda: {
            '/Subtype': '/Widget', '/T': 'Subscriber', '/V': 'FORM-716'})]}
        self.assertEqual(media.pdf_fields(page), ['Subscriber: FORM-716'])
        indirect = {'/Annots': types.SimpleNamespace(get_object=lambda: page['/Annots'])}
        self.assertEqual(media.pdf_fields(indirect), ['Subscriber: FORM-716'])
        with self.assertRaisesRegex(ValueError, 'binary'):
            media.checked_text('abc\0def')
        self.assertEqual(media.checked_text('Café'), 'Café')

    def test_without_the_host_nothing_changes(self):
        os.environ.pop('EARENDEL_MEDIA_URL')
        self.assertIsNone(media.read_media('/uploads/x_riunione.m4a'))
        self.assertEqual(media.ocr_pages('/uploads/x.pdf', [1]), {})
        self.assertEqual(self.host.asked, [])


class Names(unittest.TestCase):
    def test_names(self):
        self.assertEqual(media.shown_name('/u/0b1c2d3e-0000-4000-8000-123456789abc_Riunione 3.M4A'), 'Riunione 3.M4A')
        self.assertTrue(media.is_media_name('Riunione 3.M4A') and media.is_media_name('clip.mov'))
        self.assertFalse(media.is_media_name('foto.png'))
        self.assertEqual(media.scanned_pages(['testo lungo abbastanza per contare', '', None, 'x']), [2, 3, 4])


if __name__ == '__main__':
    unittest.main()

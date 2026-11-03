"""An attached table, end to end without a model (docs/design/big-tables.md).

For each fixture (a ledger shaped like the live receivables file, a large movements CSV, a two-sheet
workbook, an XML export), the chat request Open WebUI sends for «file attached + question» goes
through the host's real routing and the chat filter, the chat's query_table goes through Open
WebUI's file rule and the host's real tables route to DuckDB, and the filter's outlet checks the
answer's figures. Live final28h: every query_table call answered «no table attached», the follow-up
went to run_command, and invented client totals reached the person; each step is asserted here.

The host side is `earendel-tables-check` (host/crates/host/src/bin): built once if missing. The
movements file has 100,000 rows; EARENDEL_E2E_FULL=1 makes it 2,000,000 (use a release build:
EARENDEL_TABLES_CHECK_BIN=host/target/release/earendel-tables-check).
"""
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
import big_table_fixtures as fx  # noqa: E402
import context_budget as cb  # noqa: E402
import earendel_tabular as tabular  # noqa: E402
import write_file_tool as tool  # noqa: E402

KEY = 'e2e' * 22
QUESTIONS = json.loads((ROOT / 'tests/live/big_tables_questions.json').read_text(encoding='utf-8'))


def check_binary():
    given = os.environ.get('EARENDEL_TABLES_CHECK_BIN')
    if given:
        return Path(given)
    built = ROOT / 'host/target/debug/earendel-tables-check'
    if not built.exists():
        subprocess.run(['nice', '-n', '10', 'cargo', 'build', '-q', '-p', 'earendel-host', '--bin', 'earendel-tables-check'],
                       cwd=ROOT / 'host', check=True, env={**os.environ, 'CARGO_BUILD_JOBS': '4'})
    return built


def plain(value):
    return format(Decimal(value).quantize(Decimal('0.01')), 'f')


class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp(prefix='earendel-e2e-'))
        cls.uploads = cls.folder / 'uploads'
        cls.uploads.mkdir()
        env = {**os.environ, 'EARENDEL_TABLES_CACHE': str(cls.folder / 'cache')}
        cls.server = subprocess.Popen([str(check_binary()), str(cls.uploads), KEY], stdout=subprocess.PIPE, env=env, text=True)
        port = int(cls.server.stdout.readline().split()[1])
        cls.base = f'http://127.0.0.1:{port}'
        cls.saved_env = {k: os.environ.get(k) for k in ('EARENDEL_TABLES_URL', 'EARENDEL_TABLES_KEY')}
        os.environ['EARENDEL_TABLES_URL'] = f'{cls.base}/earendel/tables'
        os.environ['EARENDEL_TABLES_KEY'] = KEY
        rows = 2_000_000 if os.environ.get('EARENDEL_E2E_FULL') == '1' else 100_000
        cls.fixtures = {}
        for name, made in [('scadenziario.csv', fx.ledger()), ('movimenti.csv', fx.movements(rows)),
                           ('registro.xlsx', fx.workbook()), ('fatture.xml', fx.invoices_xml())]:
            data, truth = made
            file_id = f'id{len(cls.fixtures)}'
            path = cls.uploads / f'{file_id}_{name}'
            path.write_bytes(data if isinstance(data, bytes) else data.encode('utf-8'))
            cls.fixtures[name] = {'id': file_id, 'path': path, 'truth': truth}

    @classmethod
    def tearDownClass(cls):
        cls.server.terminate()
        cls.server.wait(10)
        for k, v in cls.saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(cls.folder, ignore_errors=True)

    def setUp(self):
        async def owui_accessible(files, user, file_id=None):
            # Open WebUI 0.11.4 tools/builtin.py _get_accessible_chat_files: only items of type "file".
            found = []
            for item in files or []:
                if isinstance(item, dict) and item.get('type', 'file') == 'file' and item.get('id'):
                    entry = next(f for f in self.fixtures.values() if f['id'] == item['id'])
                    found.append(({**item, 'type': 'file'}, types.SimpleNamespace(id=item['id'], filename=item.get('name'),
                                                                               path=entry['path'].name, data={})))
            return found
        tool.ACCESSIBLE_FILES = owui_accessible
        tool.STORED_PATH = lambda file: str(self.uploads / file.path)

    def tearDown(self):
        tool.ACCESSIBLE_FILES = tool.STORED_PATH = None
        cb.file_record = self.original_record if hasattr(self, 'original_record') else cb.file_record

    # -- the request Open WebUI sends, and what each step does with it --------------------------

    def item(self, name):
        f = self.fixtures[name]
        return {'type': 'file', 'file': {'id': f['id'], 'filename': name, 'meta': {'name': name}}, 'id': f['id'], 'url': f['id'],
                'name': name, 'status': 'uploaded', 'size': f['path'].stat().st_size, 'error': '', 'itemId': 'i1', 'context': 'full'}

    def request(self, name, question, follow_up=False):
        item = self.item(name)
        if not follow_up:
            messages = [{'role': 'user', 'content': question, 'files': [item]}]
        else:
            messages = [{'role': 'user', 'content': QUESTIONS[name][0], 'files': [item]},
                        {'role': 'assistant', 'content': 'Ecco il totale.'}, {'role': 'user', 'content': question}]
        body = {'model': 'qwen3.6:35b-coding', 'chat_id': f'chat-{name}', 'id': 'm1', 'files': [item],
                'user_message': {'id': 'u1', 'role': 'user', 'content': question, 'files': [] if follow_up else [item]},
                'messages': messages, 'metadata': {'files': None}}
        body['metadata']['files'] = body['files']
        return body

    def route(self, body, classifier):
        import urllib.request
        payload = json.dumps({'body': {k: v for k, v in body.items() if k != 'metadata'}, 'classifier': classifier}).encode()
        with urllib.request.urlopen(urllib.request.Request(f'{self.base}/route', data=payload, method='POST'), timeout=30) as r:
            return json.loads(r.read())

    def filtered(self, name, question, follow_up=False):
        """The request after the chat filter, as it goes to the model."""
        f = self.fixtures[name]
        body = self.request(name, question, follow_up)
        record = {'status': 'completed', 'name': name, 'path': str(f['path']),
                  'content': tabular.xml_text(f['path']) if name.endswith('.xml') else
                  (tabular.preview_text(f['path']) if name.endswith('.csv') else 'Sheet: Fatture\nRegistro fatture 2026'),
                  'original': None}
        if name.endswith('.csv') and f['path'].stat().st_size <= cb.TABLE_CHARS:
            record['original'] = f['path'].read_bytes().decode('utf-8-sig')

        async def lookup(file_id, user=None):
            return record
        self.original_record = cb.file_record
        cb.file_record = lookup
        asyncio.run(cb.Filter().inlet(body, __user__={'id': 'u1', 'role': 'user'},
                                      __metadata__={'chat_id': body['chat_id'], 'message_id': 'm1', 'files': body['metadata']['files']}))
        return body

    def query(self, body, sql, name=None):
        result = asyncio.run(tool.Tools().query_table(sql=sql, file=name, __files__=body['metadata']['files'], __user__={'id': 'u1'},
                                                      __metadata__={'chat_id': body['chat_id']}))
        result = json.loads(result)
        self.assertTrue(result.get('ok'), result)
        return result['rows']

    def outlet(self, body, answer):
        out = {'chat_id': body['chat_id'], 'messages': [{'role': 'user', 'content': 'domanda'}, {'role': 'assistant', 'content': answer}]}
        asyncio.run(cb.Filter().outlet(out, __user__={'id': 'u1'}))
        return out['messages'][-1]['content']

    # -- the assertions ---------------------------------------------------------------------------

    def test_every_question_on_an_attached_table_is_the_chat_never_a_command_or_a_job(self):
        for name, questions in QUESTIONS.items():
            for i, question in enumerate(questions):
                for classifier in ('run_command', 'start_project'):
                    answer = self.route(self.request(name, question, follow_up=i > 0), classifier)
                    self.assertEqual(answer['route']['route'], 'chat', f'{name}: {question} ({classifier}) -> {answer}')

    def test_the_model_request_carries_the_card_and_no_rows(self):
        for name, f in self.fixtures.items():
            body = self.filtered(name, QUESTIONS[name][0])
            items = [i for group in (body['files'], body['metadata']['files']) for i in group]
            self.assertFalse([i for i in items if i.get('type') == 'file'], f'{name}: a file item would be retrieved by Open WebUI')
            card = tabular.host_table(str(f['path']), name)
            self.assertTrue(card and card.get('ok'), card)
            self.assertEqual(body['files'][0]['content'], card['card_text'], name)
            self.assertIn(cb.QUERY_NOTE, body['messages'][0]['content'])
            # No row past the card's sample reaches the model: a marker from deep in the file.
            sent = json.dumps(body, ensure_ascii=False)
            deep = {'scadenziario.csv': '/0500"', 'movimenti.csv': None, 'registro.xlsx': None, 'fatture.xml': 'FT-0200'}[name]
            if deep:
                self.assertNotIn(deep, sent, name)
            self.assertLess(len(sent), 12_000, f'{name}: {len(sent)} characters sent')
        self.assertTrue(hasattr(tool.Tools, 'query_table'), 'the chat tool module offers query_table')

    def test_the_queries_a_card_suggests_give_the_true_figures(self):
        ledger = self.fixtures['scadenziario.csv']['truth']
        body = self.filtered('scadenziario.csv', QUESTIONS['scadenziario.csv'][0])
        self.assertIn('"Da incassare" number', body['files'][0]['content'])
        self.assertIn('"Ritardo" integer', body['files'][0]['content'])
        self.assertEqual(self.query(body, 'SELECT sum("Da incassare") FROM t'), [[plain(ledger['total'])]])
        self.assertEqual(self.query(body, 'SELECT sum("Da incassare") FROM t WHERE "Ritardo" > 0'), [[plain(ledger['overdue'])]])
        self.assertEqual(self.query(body, 'SELECT sum("Da incassare") FROM t WHERE "Ritardo" > 90'), [[plain(ledger['over90'])]])
        top5 = self.query(body, 'SELECT "Cliente", sum("Da incassare") AS s FROM t GROUP BY 1 ORDER BY s DESC, 1 LIMIT 5')
        self.assertEqual(top5, [[c, plain(v)] for c, v in ledger['top5']])
        self.assertEqual(self.query(body, 'SELECT count(DISTINCT "Cliente") FROM t'), [[str(ledger['clients'])]])
        self.assertIn(f'{ledger["clients"]} distinct', body['files'][0]['content'], 'the card counts exactly')

        moves = self.fixtures['movimenti.csv']['truth']
        body = self.filtered('movimenti.csv', QUESTIONS['movimenti.csv'][0])
        self.assertIn('"Importo" number (decimal comma in the file)', body['files'][0]['content'])
        self.assertEqual(self.query(body, 'SELECT count(*), sum("Importo") FROM t'), [[str(moves['rows']), plain(moves['total'])]])
        by_agent = self.query(body, 'SELECT "Agente", sum("Importo") FROM t GROUP BY 1 ORDER BY 1')
        self.assertEqual(by_agent, [[a, plain(v)] for a, v in sorted(moves['by_agent'].items())])
        open90 = self.query(body, "SELECT sum(\"Importo\") FROM t WHERE \"Pagato\" = 'no' AND \"Scadenza\" < oggi() - INTERVAL 90 DAY")
        self.assertEqual(open90, [[plain(moves['over90_open'])]])

        book = self.fixtures['registro.xlsx']['truth']
        body = self.filtered('registro.xlsx', QUESTIONS['registro.xlsx'][0])
        self.assertIn('Table fatture (sheet "Fatture")', body['files'][0]['content'])
        self.assertEqual(self.query(body, 'SELECT sum("Importo") FROM fatture'), [[plain(book['total'])]])
        self.assertEqual(self.query(body, 'SELECT "Cliente", sum("Importo") s FROM fatture GROUP BY 1 ORDER BY s DESC LIMIT 3'),
                         [[c, plain(v)] for c, v in book['top3']])
        self.assertEqual(self.query(body, 'SELECT sum("Valore") FROM note'), [[plain(book['notes_total'])]])

        xml = self.fixtures['fatture.xml']['truth']
        body = self.filtered('fatture.xml', QUESTIONS['fatture.xml'][0])
        self.assertIn('one row per <fattura>', body['files'][0]['content'])
        self.assertEqual(self.query(body, 'SELECT count(*), sum(totale) FROM t'), [[str(xml['records']), plain(xml['total'])]])
        self.assertEqual(self.query(body, 'SELECT count(*) FROM riga'), [[str(xml['lines'])]])
        joined = self.query(body, 'SELECT t."cliente/nome", sum(r.importo) s FROM t JOIN riga r USING (_record) GROUP BY 1 ORDER BY s DESC LIMIT 3')
        self.assertEqual(joined, [[c, plain(v)] for c, v in xml['top3']])

    def test_an_answer_quotes_only_figures_a_query_gave(self):
        ledger = self.fixtures['scadenziario.csv']['truth']
        body = self.filtered('scadenziario.csv', QUESTIONS['scadenziario.csv'][0])
        total = self.query(body, 'SELECT sum("Da incassare") FROM t')[0][0]
        written = fx.italian(Decimal(total))
        self.assertEqual(self.outlet(body, f'In totale ci sono {written} € da incassare.'), f'In totale ci sono {written} € da incassare.')
        flagged = self.outlet(body, f'In totale {written} €, di cui 12.345,67 € oltre 90 giorni.')
        self.assertIn('12.345,67', flagged.split('\n')[-1], 'the figure no query gave is named')
        self.assertIn('Attenzione', flagged)
        # The tool missing (no query ever answered in this chat): no figure reaches the person.
        body = self.filtered('fatture.xml', QUESTIONS['fatture.xml'][0])
        body['chat_id'] = 'chat-without-queries'
        tabular.table_turn('chat-without-queries', True)
        self.assertEqual(self.outlet(body, 'Il totale è 98.765,43 €.'), tabular.REFUSAL)
        self.assertNotIn(plain(ledger['total']), tabular.REFUSAL)


if __name__ == '__main__':
    unittest.main()

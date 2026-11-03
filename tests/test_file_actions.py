import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")  # never reach a live model from tests
import asyncio
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch, AsyncMock, Mock
from types import ModuleType

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import file_contract as contract
import reasoning
import task_loop as loop
import write_file_tool as writer
from context_budget import Filter

PROCEDURE = 'Scalda 200 ml di acqua. Lascia il tè in infusione per tre minuti.'
PROMPT = 'generami un pdf con il procedimento spiegato prima e mettilo sul desktop'


def body(prompt=PROMPT):
    return {'id': 'reply', 'chat_id': 'chat', 'messages': [
        {'role': 'user', 'content': 'Come preparo il tè?'},
        {'role': 'assistant', 'content': PROCEDURE},
        {'role': 'user', 'content': prompt}]}


def proof_message():
    payload = writer.pdf_bytes(PROCEDURE)
    card = {'type': 'file', 'id': 'file-1', 'name': 'procedimento.pdf', 'size': len(payload),
            'content_type': 'application/pdf'}
    receipt = {'ok': True, 'operation': 'write_file', 'file': card,
               'sha256': hashlib.sha256(payload).hexdigest()}
    message = {'content': '', 'done': True, 'files': [card], 'output': [
        {'type': 'function_call', 'name': 'write_file', 'call_id': 'call', 'status': 'completed'},
        {'type': 'function_call_output', 'call_id': 'call', 'status': 'completed',
         'output': [{'type': 'input_text', 'text': json.dumps(receipt)}]}]}
    return message, payload, card


class IntentTests(unittest.TestCase):
    def test_action_variants_and_followup(self):
        for prompt in [PROMPT, 'Fammi un PDF con questi passaggi.', 'Puoi creare un PDF?',
                       'Vorrei un pdf del procedimento.', 'Converti il testo in PDF.',
                       'Puoi farmi un PDF?', 'Potresti crearmi un PDF?', 'Puoi generarmi un PDF?',
                       'Crea un PDF chiamato prova.pdf con queste istruzioni: versa 200 ml.',
                       'Create a PDF with the following instructions: wait three minutes.',
                       'Make a PDF with the procedure.', 'Export it as PDF.', 'Salvalo in pdf.']:
            with self.subTest(prompt=prompt):
                self.assertEqual(contract.requested_file(body(prompt))['suffix'], '.pdf')
        follow = body('Sì, crealo.')
        follow['messages'][1]['content'] = 'Posso creare un PDF del procedimento.'
        self.assertEqual(contract.requested_file(follow)['suffix'], '.pdf')
        self.assertIsNone(contract.requested_file(body('Sì.')))

    def test_output_format_is_not_taken_from_explicit_document_content(self):
        cases = [
            ('Crea un PDF chiamato formati.pdf con il testo: CSV e JSON.', '.pdf'),
            ('Crea un file TXT chiamato formati.txt contenente PDF CSV JSON.', '.txt'),
            ('Converti JSON in PDF con questo testo: file CSV.', '.pdf'),
            ('Create a PDF with the text: a JSON example.', '.pdf'),
            ('Create a TXT file containing a discussion of PDF.', '.txt'),
            ('Crea un JSON contenente una stringa sul formato PDF.', '.json'),
        ]
        for prompt, suffix in cases:
            with self.subTest(prompt=prompt):
                request = body(prompt)
                self.assertEqual(contract.requested_file(request)['suffix'], suffix)
                reasoning.apply_request(request)
                self.assertEqual(request['tool_ids'], ['write_file'])
                self.assertIn('estensione ' + suffix, request['messages'][0]['content'])

    def test_discussion_negation_quoted_and_existing_file_are_not_actions(self):
        for prompt in ['Come creare un PDF?', 'Spiegami come creare un PDF.', 'Non creare un PDF.',
                       'Non voglio un PDF, descrivilo qui.', 'How do I create a PDF?',
                       'Dammi istruzioni per creare un PDF.', 'Instructions to create a PDF.',
                       'Non creare un PDF con queste istruzioni.',
                       'Spiegami come creare un PDF con queste istruzioni.',
                       "Don't create a PDF.", 'Il PDF?', 'Leggi il PDF allegato.',
                       'Cosa significa "crea un PDF"?', 'Ripeti "crea un PDF".']:
            with self.subTest(prompt=prompt):
                request = body(prompt)
                request['files'] = [{'type': 'file', 'id': 'old', 'name': 'old.pdf'}]
                self.assertIsNone(contract.requested_file(request))

    def test_prose_and_old_attachment_cannot_complete_file_action(self):
        turn = {}
        reasoning.attach_decision(turn, body(), time.monotonic())
        answer = reasoning.resolution(turn, 'Ho creato il PDF sulla Scrivania.', True, time.monotonic())
        self.assertFalse(answer['accept'])
        self.assertTrue(answer['wait'])
        self.assertEqual(turn['kind'], 'tool')
        self.assertEqual(contract.receipts({'files': [{'id': 'old'}], 'output': []}), [])


class FileTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        writer.WRITTEN.clear()
        writer.IN_FLIGHT.clear()

    async def test_unknown_mime_matches_stored_metadata_and_receipt(self):
        # Minimal registries omit Markdown on some Python installations. Exercise
        # the actual storage path, not a mocked store that hides its metadata.
        files = ModuleType('open_webui.models.files')
        files.FileForm = lambda **fields: fields
        files.Files = Mock(insert_new_file=AsyncMock(return_value=True))
        provider = ModuleType('open_webui.storage.provider')
        provider.Storage = Mock(upload_file=Mock(return_value=(b'', '/synthetic/nota.md')))
        with patch.dict(sys.modules, {'open_webui.models.files': files,
                                      'open_webui.storage.provider': provider}), \
                patch.object(writer.mimetypes, 'guess_type', return_value=(None, None)):
            receipt = json.loads(await writer.Tools().write_file(
                'nota.md', '# Titolo\n\nTesto.', __user__={'id': 'synthetic'},
                __metadata__={'message_id': 'synthetic-reply', 'earendel_file_contract': True}))
        stored = files.Files.insert_new_file.await_args.args[1]
        self.assertEqual(stored['meta']['content_type'], 'application/octet-stream')
        self.assertEqual(receipt['file']['content_type'], stored['meta']['content_type'])
        self.assertEqual(receipt['file']['size'], stored['meta']['size'])
        self.assertEqual(receipt['sha256'], hashlib.sha256('# Titolo\n\nTesto.'.encode()).hexdigest())

    async def test_stream_hides_claim_but_preserves_tool_call(self):
        event = {'choices': [{'delta': {'content': 'Salvato sul Desktop.', 'reasoning_content': 'done',
                  'tool_calls': [{'id': 'a'}]}, 'finish_reason': 'tool_calls'}]}
        result = await Filter().stream(event, __body__=body())
        self.assertNotIn('content', result['choices'][0]['delta'])
        self.assertEqual(result['choices'][0]['delta']['tool_calls'], [{'id': 'a'}])
        ordinary = {'choices': [{'delta': {'content': 'Un PDF è un documento.'}}]}
        self.assertEqual(await Filter().stream(ordinary, __body__=body('Spiega cosa è un PDF.')), ordinary)

    async def test_a_question_naming_the_attached_table_keeps_its_streamed_answer(self):
        """Live final27y (04:26, utenze-r093e.csv): Heavy wrote 104 tokens, then 82 when asked again, and
        the chat showed none: the stream filter judged «Dal file allegato utenze-r093e.csv: … Dammi i tre
        totali.» a request for a .csv file and dropped every word. Open WebUI hands stream() its
        form_data after the files step (`files` popped, the question wrapped in the sources), so the
        host's «chat» route no longer matched the text; the inlet's verdict on the original body holds."""
        question = 'Dal file allegato utenze-r093e.csv: quanto ho speso in totale per ogni anno? Dammi i tre totali.'
        item = {'type': 'file', 'id': '2b735723', 'name': 'utenze-r093e.csv',
                'file': {'id': '2b735723', 'filename': 'utenze-r093e.csv'}}
        route = {'route': 'chat', 'source': 'rule', 'figures': True,
                 'text_sha256': hashlib.sha256(question.encode()).hexdigest()}
        sent = {'model': 'qwen3.6:35b-coding', 'earendel_route': route, 'files': [item],
                'messages': [{'role': 'user', 'content': question}]}
        metadata = {'chat_id': 'chat', 'message_id': 'reply'}
        lookup = AsyncMock(return_value=None)
        with patch('context_budget.file_record', lookup):
            await Filter().inlet(sent, __metadata__=metadata)
        processed = {'model': 'qwen3.6:35b-coding', 'earendel_route': route, 'messages': [
            {'role': 'system', 'content': 'Arc.'},
            {'role': 'user', 'content': f'### Task:\nRispondi.\n<context>data;voce;importo</context>\n<user_query>{question}</user_query>'}]}
        answer = {'choices': [{'delta': {'content': '2023: 2.422,49 €'}}]}
        kept = await Filter().stream(json.loads(json.dumps(answer)), __body__=processed, __metadata__=metadata)
        self.assertEqual(kept, answer)
        # Without the host's route, naming the attached table is still no request for a file.
        alone = {'files': [item], 'messages': [{'role': 'user', 'content': question}]}
        self.assertIsNone(contract.requested_file(alone))
        for asked in ('Dal file allegato utenze-r093e.csv: salvami i totali per anno in un file Excel',
                      'Crea un file totali.csv con i totali per anno'):
            self.assertIsNotNone(contract.requested_file({'files': [item], 'messages': [{'role': 'user', 'content': asked}]}), asked)

    async def test_concurrent_and_changed_retry_produce_one_artifact(self):
        stores, events = [], []
        async def store(name, data, user):
            stores.append(data)
            await asyncio.sleep(.01)
            return 'one'
        async def emit(event):
            events.append(event)
        kw = {'__user__': {'id': 'user'}, '__metadata__': {'message_id': 'reply', 'earendel_file_contract': True},
              '__event_emitter__': emit}
        with patch.object(writer, 'store', store):
            a, b = await asyncio.gather(writer.Tools().write_file('a.pdf', PROCEDURE, **kw),
                                        writer.Tools().write_file('b.pdf', PROCEDURE + ' Retry', **kw))
            c = await writer.Tools().write_file('c.pdf', 'Retry', **kw)
        self.assertEqual(a, b)
        self.assertEqual(a, c)
        self.assertEqual(len(stores), 1)
        self.assertEqual(len(events), 1)
        receipt = json.loads(a)
        self.assertEqual(receipt['sha256'], hashlib.sha256(stores[0]).hexdigest())
        self.assertIn(b'200 ml', stores[0])

    async def test_failed_store_and_cancel_can_retry(self):
        kw = {'__user__': {'id': 'user'}, '__metadata__': {'message_id': 'reply'}}
        async def fail(*args):
            raise OSError('fixture failure')
        with patch.object(writer, 'store', fail):
            result = await writer.Tools().write_file('a.pdf', PROCEDURE, **kw)
        self.assertIn('non è riuscito', result)
        self.assertFalse(writer.IN_FLIGHT)
        async def block(*args):
            await asyncio.sleep(30)
        with patch.object(writer, 'store', block):
            pending = asyncio.create_task(writer.Tools().write_file('a.pdf', PROCEDURE, **kw))
            await asyncio.sleep(0)
            pending.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await pending
        self.assertFalse(writer.IN_FLIGHT)
        async def ok(*args): return 'recovered'
        with patch.object(writer, 'store', ok):
            self.assertTrue(json.loads(await writer.Tools().write_file('a.pdf', PROCEDURE, **kw))['ok'])

    async def test_authorized_download_metadata_hash_and_pdf_required(self):
        message, payload, card = proof_message()
        state = {'status': 200, 'bytes': payload, 'meta': dict(card)}
        async def exchange(method, path, headers, data, **kwargs):
            self.assertEqual(headers['authorization'], 'Bearer fixture')
            if path.endswith('/content'):
                return state['status'], {}, state['bytes']
            return 200, {}, json.dumps({'filename': card['name'], 'meta': state['meta']}).encode()
        with patch.object(loop, 'exchange', exchange):
            verify = lambda: loop.verify_file_message(message, {'suffix': '.pdf'}, {'authorization': 'Bearer fixture'})
            self.assertEqual(await verify(), [card])
            state['status'] = 403
            self.assertIsNone(await verify())
            state['status'] = 200
            state['bytes'] = b'not a PDF'
            self.assertIsNone(await verify())
            state['bytes'] = payload
            state['meta']['size'] = 1
            self.assertIsNone(await verify())

    async def test_missing_tool_recovers_once_same_turn_and_publishes_verified_attachment(self):
        message, payload, card = proof_message()
        empty = {'content': 'Il PDF è pronto.', 'done': True, 'output': [], 'files': []}
        replies = iter([empty, message])
        calls = []
        async def wait(*args): return next(replies)
        async def exchange(method, path, headers, data, **kwargs):
            calls.append((method, path, data))
            if method == 'GET' and path.endswith('/content'): return 200, {}, payload
            if method == 'GET': return 200, {}, json.dumps({'filename':card['name'], 'meta':card}).encode()
            return 200, {}, b'{"task_ids":["retry"]}'
        turn = {'provider_tasks': set(), 'cancelled': False}
        reasoning.attach_decision(turn, body(), time.monotonic())
        with patch.object(loop, 'wait_message', wait), patch.object(loop, 'exchange', exchange), \
             patch.object(loop, 'stop_provider', return_value=True), \
             patch.object(loop, 'declare_message', return_value=True) as publish, patch.object(loop, 'record'):
            await loop.recall(body(), {}, 'chat', 'reply', 'fixture', turn)
        self.assertEqual(turn['outcome'], 'risposta')
        retries = [json.loads(data) for method, path, data in calls if method == 'POST']
        self.assertEqual(len(retries), 1)
        self.assertEqual(retries[0]['assistant_message_id'], 'reply')
        self.assertEqual(publish.call_args.kwargs['files'], [card])
        self.assertIn('Creato nella chat', publish.call_args.args[3])

    async def test_failed_attachment_event_reuses_stored_file(self):
        async def store(*args): return 'existing'
        async def emit(event): raise OSError('disconnected window')
        kw = {'__user__': {'id': 'user'}, '__metadata__': {'message_id': 'reply', 'earendel_file_contract': True}}
        with patch.object(writer, 'store', store) as storage:
            with self.assertRaises(OSError):
                await writer.Tools().write_file('a.pdf', PROCEDURE, __event_emitter__=emit, **kw)
            result = json.loads(await writer.Tools().write_file('retry.pdf', PROCEDURE, **kw))
        self.assertEqual(result['file']['id'], 'existing')
        self.assertEqual(result['file']['name'], 'a.pdf')

    async def test_native_elliptical_request_reads_only_its_branch(self):
        native = {'id': 'reply', 'chat_id': 'chat', 'messages': [],
                  'user_message': {'content': 'Sì, crealo.', 'parentId': 'parent'}}
        history = {'parent': {'role': 'assistant', 'content': 'Posso creare un PDF.', 'parentId': None},
                   'other': {'role': 'assistant', 'content': 'CSV unrelated branch.'}}
        with patch.object(loop, 'exchange', return_value=(200, {}, json.dumps({'chat': {'history': {'messages': history}}}).encode())):
            resolved = json.loads(await loop.file_context(json.dumps(native).encode(), {}))
        self.assertEqual(contract.requested_file(resolved)['suffix'], '.pdf')
        self.assertNotIn('unrelated', json.dumps(resolved))

    async def test_replay_after_completion_does_not_forward_or_write_again(self):
        message, payload, card = proof_message()
        class Response:
            def write(self, data): self.data = data
            async def drain(self): pass
        response = Response()
        with patch.object(loop, 'fetch_message', return_value=message), \
             patch.object(loop, 'verify_file_message', return_value=[card]), \
             patch.object(loop, 'declare_message', return_value=True), \
             patch.object(loop, 'single_forward') as forward, patch.object(loop, 'pin_chat_model'):
            await loop.handle_completion(response, '/api/chat/completions', {}, json.dumps(body()).encode())
        forward.assert_not_called()
        self.assertIn(b'200', response.data)

    async def test_two_missing_results_end_with_honest_error(self):
        empty = {'content': 'File pronto.', 'done': True, 'output': [], 'files': []}
        turn = {'provider_tasks': set(), 'cancelled': False}
        reasoning.attach_decision(turn, body(), time.monotonic())
        with patch.object(loop, 'wait_message', return_value=empty), \
             patch.object(loop, 'exchange', return_value=(200, {}, b'{"task_ids":["retry"]}')) as exchange, \
             patch.object(loop, 'stop_provider', return_value=True), \
             patch.object(loop, 'declare_message', return_value=True) as publish, patch.object(loop, 'record'):
            await loop.recall(body(), {}, 'chat', 'reply', 'fixture', turn)
        self.assertEqual(turn['outcome'], 'fallita')
        self.assertEqual(exchange.await_count, 1)
        self.assertEqual(publish.call_args.args[3], contract.FILE_FAILURE)


if __name__ == '__main__': unittest.main()

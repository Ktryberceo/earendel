"""EAR-102 pipeline fault boundaries; synthetic storage, no inference/services."""
import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")  # never reach a live model from tests
import asyncio
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import frontend_prototype as frontend
import file_contract as fc
import reasoning
import context_budget as budget
import write_file_tool as writer
import task_loop as loop
import runtime_diagnostics as diagnostics

PINS_SPEC = importlib.util.spec_from_file_location('frontend_test_pins', ROOT / 'scripts/pin-chat-models.py')
pins = importlib.util.module_from_spec(PINS_SPEC)
PINS_SPEC.loader.exec_module(pins)

BRIEF = 'Un catalogo di corsi di ceramica con ricerca e categorie.'
DESIGN = {'version': 1, 'title': 'Argilla', 'description': 'Corsi di ceramica nel laboratorio.',
          'layout': 'catalog', 'accent': 'teal', 'items': [
              {'title': 'Tornio', 'description': 'Un corso per iniziare.', 'tag': 'Principianti'},
              {'title': 'Smalti', 'description': 'Colori e finiture.', 'tag': 'Avanzati'}]}


def request(brief=BRIEF, name='argilla.html'):
    return f'Crea un prototipo frontend chiamato {name} con questo brief:\n```text\n{brief}\n```'


def body(prompt=None):
    return {'id': 'reply', 'chat_id': 'chat', 'model': pins.CHAT_MODELS[0],
            'messages': [{'role': 'user', 'content': prompt or request()}]}


def content(design=None):
    return json.dumps(DESIGN if design is None else design, ensure_ascii=False)


def proof(contract=None, payload=None):
    contract = contract or fc.requested_file(body())
    payload = frontend.render_prototype(content(), contract) if payload is None else payload
    card = {'type': 'file', 'id': 'one', 'name': contract['name'],
            'size': len(payload), 'content_type': 'text/html'}
    receipt = {'ok': True, 'operation': 'write_file', 'file': card,
               'sha256': hashlib.sha256(payload).hexdigest(),
               'skill_id': frontend.FRONTEND_ID, 'skill_version': frontend.FRONTEND_VERSION}
    message = {'done': True, 'files': [], 'output': [
        {'type': 'function_call', 'call_id': 'call', 'name': 'write_file', 'status': 'completed'},
        {'type': 'function_call_output', 'call_id': 'call', 'status': 'completed',
         'output': json.dumps(receipt)}]}
    return message, payload, card


class Selection(unittest.TestCase):
    def test_explicit_current_request_selects_identity_and_brief(self):
        contract = fc.requested_file(body())
        self.assertEqual(contract, {'operation': 'write_file', 'suffix': '.html',
            'skill_id': frontend.FRONTEND_ID, 'skill_version': '1.0.0',
            'name': 'argilla.html', 'brief': BRIEF})
        instruction = fc.file_instruction(contract)
        self.assertIn('JSON', instruction)
        self.assertIn('content', instruction)
        self.assertNotIn('senza argomenti', instruction)
        invalid = fc.requested_file(body(request('')))
        self.assertEqual(fc.skill_input_error(invalid), frontend.FRONTEND_INPUT_ERROR)
        self.assertEqual(fc.skill_unavailable(contract), frontend.FRONTEND_UNAVAILABLE)

    def test_current_plain_chat_does_not_inherit_historical_skill(self):
        data = body()
        data['messages'].append({'role': 'user', 'content': 'Parliamo di colori.'})
        self.assertIsNone(fc.requested_file(data))
        txt = fc.requested_file(body('Crea un file TXT con questo testo esatto:\n```text\nCiao.\n```'))
        self.assertEqual(txt['skill_id'], fc.SKILL_ID)
        self.assertIn('senza argomenti', fc.file_instruction(txt))
        self.assertEqual(fc.requested_file(body('Crea un file HTML con questo testo: ciao.')),
                         {'operation': 'write_file', 'suffix': '.html'})

    def test_frontend_request_discards_client_execution_authority(self):
        data = body()
        data.update(tools=[{'function': {'name': 'shell'}}], functions=['shell'],
                    tool_servers=['cloud'], metadata={'skill_id': 'forged'},
                    terminal_id='shell', skill_ids=['other'], model_item={'direct': True},
                    features={'web_search': True, 'memory': True, 'code_interpreter': True})
        chosen = data['model']
        reasoning.apply_request(data)
        self.assertEqual(data['model'], chosen)
        self.assertEqual(data['tool_ids'], ['write_file'])
        self.assertFalse(any(data['features'].values()))
        self.assertEqual(fc.requested_file(data)['brief'], BRIEF)
        for key in ('tools', 'functions', 'tool_servers', 'metadata', 'terminal_id', 'skill_ids', 'model_item'):
            self.assertNotIn(key, data)

    def test_installed_sources_execute_without_repository_imports(self):
        for source in (pins.file_tool_source(), pins.budget_source()):
            with self.subTest(source='writer' if 'class Tools:' in source else 'filter'):
                with patch.dict(sys.modules, {'frontend_prototype': None, 'file_contract': None,
                                             'reasoning': None, 'calculator': None}):
                    namespace = {}
                    exec(compile(source, 'installed-frontend', 'exec'), namespace)
                contract = namespace['requested_file'](body())
                self.assertEqual(contract['skill_id'], frontend.FRONTEND_ID)
                payload = namespace['render_prototype'](content(), contract)
                self.assertTrue(namespace['verify_prototype'](payload, contract))

    def test_diagnostics_accept_only_closed_identity_and_reasons(self):
        self.assertEqual(diagnostics.clean({'skill_id': frontend.FRONTEND_ID,
            'skill_version': '1.0.0', 'skill_reason': 'invalid_design'}),
            {'skill_id': frontend.FRONTEND_ID, 'skill_version': '1.0.0', 'skill_reason': 'invalid_design'})
        self.assertEqual(diagnostics.clean({'brief': BRIEF, 'content': content(),
            'skill_id': 'private-id', 'skill_reason': 'private exception'}), {})


class Boundaries(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        writer.WRITTEN.clear()
        writer.IN_FLIGHT.clear()
        loop.ACTIVE.clear()

    def kw(self, prompt=None, ident='reply'):
        data = body(prompt)
        return {'__user__': {'id': 'fixture'}, '__messages__': data['messages'],
            '__metadata__': {'message_id': ident, 'chat_id': 'chat',
                'earendel_file_contract': fc.requested_file(data),
                'earendel_skill_request': data['messages'][-1]['content']}}

    async def test_resolved_schema_requires_design_and_omits_bound_filename(self):
        spec = {'type': 'function', 'function': {'name': 'write_file', 'parameters': {
            'type': 'object', 'properties': {'path': {'type': 'string'}, 'content': {'type': 'string'}}}}}
        original = copy.deepcopy(spec)
        resolved = await budget.Filter().request({'tools': [spec]}, __metadata__=self.kw()['__metadata__'])
        params = resolved['tools'][0]['function']['parameters']
        self.assertEqual(set(params['properties']), {'content'})
        self.assertEqual(params['properties']['content']['type'], 'string')
        self.assertEqual(params['required'], ['content'])
        self.assertIs(params['additionalProperties'], False)
        self.assertEqual(spec, original)
        for bad in ({'tools': []}, {'tools': [spec, spec]},
                    {'tools': [{'type': 'function', 'function': {'name': 'shell'}}]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                await budget.Filter().request(bad, __metadata__=self.kw()['__metadata__'])
        forged = self.kw()['__metadata__']
        forged['earendel_skill_request'] = request('Un altro brief.')
        with self.assertRaises(ValueError):
            await budget.Filter().request({'tools': [spec]}, __metadata__=forged)

    async def test_frontend_temperature_is_per_request_and_preserves_other_provider_options(self):
        options = {'temperature': 0.95, 'num_ctx': 32768, 'top_p': 0.8, 'think': False}
        data = {'tools': [{'type': 'function', 'function': {'name': 'write_file'}}],
                'options': options}
        result = await budget.Filter().request(data, __metadata__=self.kw()['__metadata__'])
        self.assertEqual(result['options'], {**options, 'temperature': 0})
        self.assertEqual(options['temperature'], 0.95)
        without_options = {'tools': [{'type': 'function', 'function': {'name': 'write_file'}}]}
        result = await budget.Filter().request(without_options, __metadata__=self.kw()['__metadata__'])
        self.assertEqual(result['options'], {'temperature': 0})

    async def test_written_frontend_continuation_retains_zero_temperature_boundary(self):
        metadata = self.kw()['__metadata__']
        metadata['earendel_frontend_written'] = {
            'chat_id': metadata['chat_id'], 'message_id': metadata['message_id'],
            'skill_id': frontend.FRONTEND_ID, 'skill_version': frontend.FRONTEND_VERSION}
        data = {'tools': [{'type': 'function', 'function': {'name': 'write_file'}}],
                'options': {'temperature': 0.7, 'num_ctx': 32768}, 'tool_choice': 'required'}
        result = await budget.Filter().request(data, __metadata__=metadata)
        self.assertNotIn('tools', result)
        self.assertNotIn('tool_choice', result)
        self.assertEqual(result['options'], {'temperature': 0, 'num_ctx': 32768})

    async def test_txt_and_plain_requests_keep_provider_options_unchanged(self):
        prompt = 'Crea un file TXT con questo testo esatto:\n```text\nCiao.\n```'
        for metadata in ({}, self.kw(prompt)['__metadata__']):
            options = {'temperature': 0.85, 'num_ctx': 16384, 'top_k': 30}
            data = {'tools': [{'type': 'function', 'function': {'name': 'write_file'}}],
                    'options': options}
            original = copy.deepcopy(options)
            result = await budget.Filter().request(data, __metadata__=metadata)
            self.assertEqual(result['options'], original)
            self.assertIs(result['options'], options)
        plain = {'messages': [{'role': 'user', 'content': 'Ciao.'}]}
        await budget.Filter().request(plain, __metadata__={})
        self.assertNotIn('options', plain)

    async def test_forged_frontend_authority_does_not_mutate_provider_options(self):
        for fault in ('brief', 'version', 'chat_id', 'message_id'):
            metadata = self.kw()['__metadata__']
            if fault in ('brief', 'version'):
                key = 'brief' if fault == 'brief' else 'skill_version'
                metadata['earendel_file_contract'][key] = 'forged'
            else:
                metadata.pop(fault)
            data = {'tools': [{'type': 'function', 'function': {'name': 'write_file'}}],
                    'options': {'temperature': 0.99, 'num_ctx': 32768}}
            original = copy.deepcopy(data)
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                await budget.Filter().request(data, __metadata__=metadata)
            self.assertEqual(data, original)

    async def test_inlet_preserves_brief_and_strips_metadata_authority(self):
        metadata = {'chat_id': 'chat', 'message_id': 'reply', 'tool_servers': ['remote'], 'files': ['old']}
        result = await budget.Filter().inlet(body(), __metadata__=metadata)
        self.assertEqual(metadata['earendel_file_contract']['brief'], BRIEF)
        self.assertEqual(metadata['earendel_skill_request'], request())
        self.assertIn(BRIEF, '\n'.join(m['content'] for m in result['messages'] if m['role'] == 'user'))
        self.assertNotIn('tool_servers', metadata)
        self.assertNotIn('files', metadata)
        with self.assertRaises(ValueError):
            await budget.Filter().inlet({**body(), 'tools': []}, __metadata__=metadata)
        with patch.object(budget, 'fit_messages', return_value=(
                [{'role': 'user', 'content': request('Troncato.')}], 'changed')):
            with self.assertRaises(ValueError):
                await budget.Filter().inlet(body(), __metadata__={'chat_id': 'chat', 'message_id': 'reply'})

    async def test_writer_renders_once_and_defers_attachment_events(self):
        event = AsyncMock()
        with patch.object(writer, 'store', AsyncMock(return_value='one')) as store:
            first, second = await asyncio.gather(*[
                writer.Tools().write_file(content=content(), __event_emitter__=event, **self.kw()) for _ in range(2)])
        self.assertEqual(first, second)
        store.assert_awaited_once()
        name, payload, _ = store.await_args.args
        self.assertEqual(name, 'argilla.html')
        self.assertTrue(frontend.verify_prototype(payload, fc.requested_file(body())))
        receipt = json.loads(first)
        self.assertEqual(receipt['file']['content_type'], 'text/html')
        self.assertEqual(receipt['skill_id'], frontend.FRONTEND_ID)
        self.assertEqual(receipt['skill_version'], frontend.FRONTEND_VERSION)
        self.assertEqual(receipt['sha256'], hashlib.sha256(payload).hexdigest())
        event.assert_not_awaited()

    async def test_writer_rejects_names_invalid_design_and_forged_identity_without_storage(self):
        invalid = ['', '<script>alert(1)</script>', content({**DESIGN, 'script': 'fetch("/")'}),
                   content({**DESIGN, 'layout': 'custom'}), content({**DESIGN, 'items': []})]
        with patch.object(writer, 'store', AsyncMock()) as store:
            missing = json.loads(await writer.Tools().write_file(**self.kw()))
            self.assertFalse(missing['ok'])
            self.assertEqual(missing['skill_error'], 'input_mismatch')
            for design in invalid:
                with self.subTest(design=str(design)[:50]):
                    result = json.loads(await writer.Tools().write_file(content=design, **self.kw()))
                    self.assertFalse(result['ok'])
                    self.assertEqual(result['skill_error'], 'invalid_design')
            for name in ('other.html', '../argilla.html', 'argilla.txt'):
                result = json.loads(await writer.Tools().write_file(name, content(), **self.kw()))
                self.assertEqual(result['skill_error'], 'input_mismatch')
            for key in ('skill_id', 'skill_version', 'brief', 'name'):
                kw = self.kw()
                kw['__metadata__']['earendel_file_contract'][key] = 'forged'
                result = json.loads(await writer.Tools().write_file(content=content(), **kw))
                self.assertEqual(result['skill_error'], 'permission_denied')
            for missing in ('chat_id', 'message_id', 'earendel_skill_request'):
                kw = self.kw()
                kw['__metadata__'].pop(missing)
                if missing == 'earendel_skill_request':
                    kw.pop('__messages__')
                result = json.loads(await writer.Tools().write_file(content=content(), **kw))
                self.assertEqual(result['skill_error'], 'permission_denied')
            store.assert_not_awaited()

    async def test_writer_cannot_downgrade_original_skill_with_metadata(self):
        with patch.object(writer, 'store', AsyncMock()) as store:
            for supplied in ({'operation': 'write_file', 'suffix': '.html'},
                             None, {'skill_id': None}, {}):
                for source in ('Attendi.', 'Crea un file HTML con questo testo: generico.'):
                    kw = self.kw()
                    kw['__metadata__']['earendel_skill_request'] = source
                    kw['__metadata__']['earendel_file_contract'] = supplied
                    with self.subTest(supplied=supplied, source=source):
                        result = json.loads(await writer.Tools().write_file(
                            path='argilla.html', content='<script>fetch("https://example.invalid")</script>', **kw))
                        self.assertEqual(result['skill_error'], 'permission_denied')
            # A valid frontend source cannot replace a different original
            # skill, brief or ordinary current request either.
            for prompt in (request('Un altro brief.'), 'Crea un file TXT con questo testo esatto:\n```text\nCiao.\n```',
                           'Crea un file HTML con questo testo: generico.'):
                kw = self.kw()
                kw['__messages__'] = [{'role': 'user', 'content': prompt}]
                result = json.loads(await writer.Tools().write_file(content=content(), **kw))
                self.assertEqual(result['skill_error'], 'permission_denied')
            store.assert_not_awaited()

    async def test_same_message_rejects_changed_design_or_brief_then_new_message_succeeds(self):
        with patch.object(writer, 'store', AsyncMock(side_effect=['one', 'two'])) as store:
            first = json.loads(await writer.Tools().write_file(content=content(), **self.kw()))
            self.assertTrue(first['ok'])
            changed = content({**DESIGN, 'title': 'Un altro titolo'})
            result = json.loads(await writer.Tools().write_file(content=changed, **self.kw()))
            self.assertEqual(result['skill_error'], 'input_mismatch')
            other = request('Un catalogo di libri.')
            result = json.loads(await writer.Tools().write_file(content=content(), **self.kw(other)))
            self.assertEqual(result['skill_error'], 'input_mismatch')
            result = json.loads(await writer.Tools().write_file(content=content(), **self.kw(other, 'new')))
            self.assertEqual(result['file']['id'], 'two')
            self.assertEqual(store.await_count, 2)

    async def test_storage_failure_cancellation_and_first_recovery(self):
        with patch.object(writer, 'store', AsyncMock(side_effect=OSError('private path'))):
            result = json.loads(await writer.Tools().write_file(content=content(), **self.kw()))
            self.assertEqual(result['skill_error'], 'storage_failed')
            self.assertNotIn('private path', json.dumps(result))
        self.assertFalse(writer.IN_FLIGHT)
        started = asyncio.Event()
        async def wait(*args):
            started.set()
            await asyncio.Event().wait()
        with patch.object(writer, 'store', wait):
            owner = asyncio.create_task(writer.Tools().write_file(content=content(), **self.kw()))
            await started.wait()
            owner.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await owner
        self.assertFalse(writer.IN_FLIGHT)
        with patch.object(writer, 'store', AsyncMock(return_value='recovered')):
            result = json.loads(await writer.Tools().write_file(content=content(), **self.kw()))
            self.assertTrue(result['ok'])

    async def verify(self, message, payload, card, contract=None, metadata=None):
        async def get(method, path, *args, **kwargs):
            if path.endswith('/content'):
                return 200, {}, payload
            return 200, {}, json.dumps(metadata or {'filename': card['name'], 'meta': card}).encode()
        with patch.object(loop, 'exchange', get):
            return await loop.verify_file_message(message, contract or fc.requested_file(body()), {})

    async def test_verifier_accepts_authentic_canonical_artifact(self):
        message, payload, card = proof()
        self.assertEqual(await self.verify(message, payload, card), [card])

    async def test_verifier_rejects_consistent_receipt_for_wrong_bytes_and_other_brief(self):
        payload = frontend.render_prototype(content(), fc.requested_file(body()))
        for wrong in (payload + b' ', payload.replace(b'Content-Security-Policy', b'Content-Security-PolicY'),
                      b'<!doctype html><html><script>fetch("/")</script></html>'):
            message, _, card = proof(payload=wrong)
            self.assertIsNone(await self.verify(message, wrong, card))
        other = fc.requested_file(body(request('Un catalogo di libri.')))
        message, payload, card = proof(other)
        self.assertIsNone(await self.verify(message, payload, card))

    async def test_verifier_rejects_metadata_hash_identity_and_old_attachment_faults(self):
        for fault in ('mime', 'hash', 'size', 'name', 'version', 'skill', 'call', 'old'):
            message, payload, card = proof()
            metadata = {'filename': card['name'], 'meta': dict(card)}
            receipt = json.loads(message['output'][1]['output'])
            if fault == 'mime':
                metadata['meta']['content_type'] = 'text/plain'
            elif fault == 'hash':
                receipt['sha256'] = '0' * 64
            elif fault == 'size':
                metadata['meta']['size'] += 1
            elif fault == 'name':
                metadata['filename'] = 'other.html'
            elif fault == 'version':
                receipt['skill_version'] = '9.0.0'
            elif fault == 'skill':
                receipt['skill_id'] = fc.SKILL_ID
            elif fault == 'call':
                message['output'][1]['call_id'] = 'other'
            elif fault == 'old':
                message['output'] = []
                message['files'] = [card]
            if message['output']:
                message['output'][1]['output'] = json.dumps(receipt)
            with self.subTest(fault=fault):
                self.assertIsNone(await self.verify(message, payload, card, metadata=metadata))

    async def test_cancellation_after_verification_prevents_publication_and_next_turn_succeeds(self):
        turn = {}
        reasoning.attach_decision(turn, body(), time.monotonic())
        message, _, card = proof()
        async def stop(current):
            current['cancelled'] = True
            return True
        with patch.object(loop, 'verify_file_message', AsyncMock(return_value=[card])), \
                patch.object(loop, 'stop_provider', stop), \
                patch.object(loop, 'declare_message', AsyncMock()) as publish:
            self.assertTrue(await loop.finish_file(turn, {}, 'chat', 'reply', message))
            publish.assert_not_awaited()
        next_turn = {}
        reasoning.attach_decision(next_turn, body(), time.monotonic())
        with patch.object(loop, 'verify_file_message', AsyncMock(return_value=[card])), \
                patch.object(loop, 'stop_provider', AsyncMock(return_value=True)), \
                patch.object(loop, 'declare_message', AsyncMock(return_value=True)) as publish:
            await loop.finish_file(next_turn, {}, 'chat', 'next', message)
            publish.assert_awaited_once()
        self.assertEqual(next_turn['outcome'], 'risposta')


if __name__ == '__main__':
    unittest.main()

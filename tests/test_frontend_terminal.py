"""A stored frontend ends provider tool availability through server-bound metadata."""
import asyncio
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import context_budget as budget
import file_contract as fc
import frontend_prototype as frontend
import write_file_tool as writer

PROMPT = 'Crea un prototipo frontend con questo brief:\n```text\nUn catalogo di un libro.\n```'
DESIGN = json.dumps({'version': 1, 'title': 'Libri', 'description': 'Un catalogo locale.',
    'layout': 'catalog', 'accent': 'teal', 'items': [
        {'title': 'Libro', 'description': 'Un libro utile.', 'tag': 'Lettura'}]})
TOOL = {'type': 'function', 'function': {'name': 'write_file', 'parameters': {
    'type': 'object', 'properties': {'path': {'type': 'string'}, 'content': {'type': 'string'}}}}}
FLAG = 'earendel_frontend_written'


def body(prompt=PROMPT):
    return {'messages': [{'role': 'user', 'content': prompt}]}


def metadata(prompt=PROMPT):
    return {'chat_id': 'fixture-chat', 'message_id': 'fixture-message',
            'earendel_file_contract': fc.requested_file(body(prompt)),
            'earendel_skill_request': prompt}


def expected_flag(meta):
    return {key: meta[key] for key in ('chat_id', 'message_id')} | {
        'skill_id': frontend.FRONTEND_ID, 'skill_version': frontend.FRONTEND_VERSION}


def kw(meta, prompt=PROMPT):
    return {'__user__': {'id': 'fixture-user'}, '__metadata__': meta,
            '__messages__': body(prompt)['messages']}


class ServerCompletionBoundary(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        writer.WRITTEN.clear()
        writer.IN_FLIGHT.clear()

    async def test_successful_writer_same_metadata_removes_tools_for_continuation(self):
        meta = metadata()
        entered = asyncio.Event()
        release = asyncio.Event()
        async def store(*args):
            entered.set()
            await release.wait()
            return 'stored-file'
        with patch.object(writer, 'store', store):
            pending = asyncio.create_task(writer.Tools().write_file(content=DESIGN, **kw(meta)))
            await entered.wait()
            self.assertNotIn(FLAG, meta)
            release.set()
            result = json.loads(await pending)
        self.assertTrue(result['ok'])
        self.assertEqual(meta[FLAG], expected_flag(meta))
        continuation = {'tools': [copy.deepcopy(TOOL)], 'tool_choice': 'required',
            'functions': ['write_file'], 'function_call': {'name': 'write_file'},
            'messages': [{'role': 'assistant', 'content': 'Conferma finale.'}]}
        resolved = await budget.Filter().request(continuation, __metadata__=meta)
        for key in ('tools', 'tool_choice', 'functions', 'function_call'):
            self.assertNotIn(key, resolved)
        self.assertEqual(resolved['messages'], [{'role': 'assistant', 'content': 'Conferma finale.'}])

    async def test_cached_success_sets_flag_in_fresh_metadata_without_second_storage(self):
        initial = metadata()
        cached = metadata()
        with patch.object(writer, 'store', AsyncMock(return_value='stored-file')) as store:
            first = await writer.Tools().write_file(content=DESIGN, **kw(initial))
            second = await writer.Tools().write_file(content=DESIGN, **kw(cached))
        self.assertEqual(first, second)
        store.assert_awaited_once()
        self.assertEqual(cached[FLAG], expected_flag(cached))
        self.assertNotIn('tools', await budget.Filter().request({'tools': [copy.deepcopy(TOOL)]}, __metadata__=cached))

    async def test_concurrent_waiter_gets_flag_only_after_shared_storage_completes(self):
        first_meta, second_meta = metadata(), metadata()
        started = asyncio.Event()
        release = asyncio.Event()
        async def store(*args):
            started.set()
            await release.wait()
            return 'stored-file'
        with patch.object(writer, 'store', store):
            first = asyncio.create_task(writer.Tools().write_file(content=DESIGN, **kw(first_meta)))
            await started.wait()
            second = asyncio.create_task(writer.Tools().write_file(content=DESIGN, **kw(second_meta)))
            await asyncio.sleep(0)
            self.assertNotIn(FLAG, first_meta)
            self.assertNotIn(FLAG, second_meta)
            release.set()
            self.assertEqual(*(await asyncio.gather(first, second)))
        self.assertEqual(first_meta[FLAG], expected_flag(first_meta))
        self.assertEqual(second_meta[FLAG], expected_flag(second_meta))

    async def test_failed_design_storage_permission_or_replay_never_sets_flag(self):
        for failure in ('design', 'store', 'permission', 'replay'):
            writer.WRITTEN.clear()
            meta = metadata()
            if failure == 'permission':
                meta['earendel_file_contract']['skill_version'] = 'forged'
            if failure == 'replay':
                with patch.object(writer, 'store', AsyncMock(return_value='stored-file')):
                    await writer.Tools().write_file(content=DESIGN, **kw(metadata()))
            content = '{}' if failure == 'design' else DESIGN
            if failure == 'replay':
                changed = json.loads(DESIGN)
                changed['description'] = 'Contenuto diverso.'
                content = json.dumps(changed)
            store = AsyncMock(side_effect=OSError('private failure')) if failure == 'store' else AsyncMock()
            with self.subTest(failure=failure), patch.object(writer, 'store', store):
                result = json.loads(await writer.Tools().write_file(content=content, **kw(meta)))
                self.assertFalse(result['ok'])
                self.assertNotIn(FLAG, meta)
                if failure != 'store':
                    store.assert_not_awaited()

    async def test_cancelled_storage_never_sets_flag(self):
        meta = metadata()
        started = asyncio.Event()
        async def store(*args):
            started.set()
            await asyncio.Event().wait()
        with patch.object(writer, 'store', store):
            pending = asyncio.create_task(writer.Tools().write_file(content=DESIGN, **kw(meta)))
            await started.wait()
            pending.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await pending
        self.assertNotIn(FLAG, meta)
        self.assertFalse(writer.IN_FLIGHT)

    async def test_inlet_erases_caller_completion_flag_before_initial_request(self):
        for data in (body(), body('Ciao.'), {'messages': []}):
            meta = metadata()
            meta[FLAG] = expected_flag(meta)
            await budget.Filter().inlet(data, __metadata__=meta)
            with self.subTest(body=data):
                self.assertNotIn(FLAG, meta)
        meta = metadata()
        meta[FLAG] = expected_flag(meta)
        await budget.Filter().inlet(body(), __metadata__=meta)
        resolved = await budget.Filter().request({'tools': [copy.deepcopy(TOOL)]}, __metadata__=meta)
        self.assertEqual(resolved['tools'][0]['function']['parameters']['required'], ['content'])

    async def test_cross_chat_turn_identity_and_version_flags_do_not_remove_tools(self):
        for field in ('chat_id', 'message_id', 'skill_id', 'skill_version'):
            meta = metadata()
            meta[FLAG] = {**expected_flag(meta), field: 'another'}
            with self.subTest(field=field):
                result = await budget.Filter().request({'tools': [copy.deepcopy(TOOL)]}, __metadata__=meta)
                self.assertIn('tools', result)
                self.assertEqual(result['tools'][0]['function']['parameters']['required'], ['content'])
        meta = metadata()
        meta[FLAG] = expected_flag(meta)
        meta['earendel_file_contract']['skill_version'] = '9.0.0'
        with self.assertRaises(ValueError):
            await budget.Filter().request({'tools': [copy.deepcopy(TOOL)]}, __metadata__=meta)

    async def test_txt_writer_and_request_keep_existing_zero_argument_tool_behavior(self):
        prompt = 'Crea un file TXT con questo testo esatto:\n```text\nCiao.\n```'
        meta = metadata(prompt)
        with patch.object(writer, 'store', AsyncMock(return_value='txt-file')):
            self.assertTrue(json.loads(await writer.Tools().write_file(**kw(meta, prompt)))['ok'])
        self.assertNotIn(FLAG, meta)
        meta[FLAG] = expected_flag(meta)
        resolved = await budget.Filter().request({'tools': [copy.deepcopy(TOOL)]}, __metadata__=meta)
        self.assertEqual(resolved['tools'][0]['function']['parameters'],
                         {'type': 'object', 'properties': {}, 'additionalProperties': False})


if __name__ == '__main__':
    unittest.main()

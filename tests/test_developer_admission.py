"""Admission and branch lookup are owned before their first await; no inference."""
import asyncio
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import developer_runtime as runtime

WINDOW = '00000000-0000-0000-0000-000000000000'
AUTH = {'authorization': 'fixture'}
HEADERS = {**AUTH, 'x-earendel-window': WINDOW}
PROMPT = 'Costruiscimi un progetto Rust'


class Writer:
    def __init__(self):
        self.values = []
    def write(self, value):
        self.values.append(value)
    async def drain(self):
        pass


def fixture_loop():
    loop = SimpleNamespace(ACTIVE={}, WINDOW_HEADER='x-earendel-window', CANCELLED='Richiesta annullata.',
                           auth_from=lambda h: {k: v for k, v in h.items() if k == 'authorization'},
                           turn_busy=lambda t: bool(t and t.get('task') and not t['task'].done()),
                           reply=lambda status, value: (status, json.loads(value)),
                           attach_decision=Mock(), remember=Mock())
    def begin(message_id, chat_id, headers):
        current = loop.ACTIVE.get(message_id)
        if loop.turn_busy(current):
            return False, current
        turn = {'message_id': message_id, 'chat_id': chat_id, 'auth': AUTH.copy(),
                'window_id': headers.get('x-earendel-window'), 'cancelled': False,
                'stopped_event': asyncio.Event()}
        loop.ACTIVE[message_id] = turn
        return True, turn
    loop.begin_turn = Mock(side_effect=begin)
    async def exchange(method, path, headers, body=None, timeout=3):
        if headers.get('authorization') != AUTH['authorization']:
            raise AssertionError('Fixture closure must use the owning authentication')
        if method == 'GET' and path == '/api/tasks/chat/fixture-chat':
            return 200, {}, b'{"task_ids":[]}'
        if method == 'POST' and path == '/api/v1/chats/fixture-chat/messages/reply/event':
            event = json.loads(body)
            if event != {'type': 'chat:active', 'data': {'active': False}}:
                raise AssertionError('Unexpected fixture closure event')
            return 200, {}, b'true'
        raise AssertionError('Unexpected fixture lifecycle endpoint: ' + method + ' ' + path)
    loop.exchange = AsyncMock(side_effect=exchange)
    loop.declare_message = AsyncMock(return_value=True)
    return loop


class AdmissionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.loop = fixture_loop()
        self.output = Writer()
        self.body = {'id': 'reply', 'chat_id': 'fixture-chat', 'model': 'fixture',
                     'user_message': {'id': 'user', 'role': 'user', 'content': 'ok vai', 'parentId': 'prior'}}

    async def test_stop_during_branch_lookup_cancels_claim_without_admission_or_forward(self):
        entered = asyncio.Event()
        async def lookup(*args):
            entered.set()
            await asyncio.Event().wait()
        with patch.object(runtime, 'active_context', side_effect=lookup), \
                patch.object(runtime, '_admit', AsyncMock()) as admit:
            task = asyncio.create_task(runtime.dispatch(self.loop, self.output, self.body, HEADERS, None))
            await entered.wait()
            turn = self.loop.ACTIVE['reply']
            self.assertIs(turn['task'], task)
            self.assertTrue(turn['developer_contract'])
            turn['cancelled'] = True
            self.assertTrue(await runtime.stop_owned(turn))
            self.assertTrue(task.cancelled())
            self.assertEqual(turn['outcome'], 'annullata')
            self.assertTrue(turn['stopped_event'].is_set())
            self.assertNotIn('reply', self.loop.ACTIVE)
            admit.assert_not_awaited()
            self.assertEqual(self.output.values, [])

    async def test_no_developer_in_resolved_branch_releases_claim(self):
        async def lookup(loop, body, headers):
            self.assertIn('reply', loop.ACTIVE)
            return body
        with patch.object(runtime, 'active_context', side_effect=lookup), \
                patch.object(runtime, '_admit', AsyncMock()) as admit:
            self.assertFalse(await runtime.dispatch(self.loop, self.output, self.body, HEADERS, None))
            self.assertEqual(self.loop.ACTIVE, {})
            admit.assert_not_awaited()

    async def test_cancelled_branch_result_never_returns_false_to_forward_path(self):
        async def lookup(loop, body, headers):
            loop.ACTIVE['reply']['cancelled'] = True
            return body
        with patch.object(runtime, 'active_context', side_effect=lookup), \
                patch.object(runtime, '_admit', AsyncMock()) as admit:
            with self.assertRaises(asyncio.CancelledError):
                await runtime.dispatch(self.loop, self.output, self.body, HEADERS, None)
            self.assertEqual(self.loop.ACTIVE, {})
            admit.assert_not_awaited()

    async def test_resolved_followup_reuses_one_claim_for_auth_and_admission(self):
        resolved = {**self.body, 'messages': [{'role': 'user', 'content': PROMPT}]}
        async def admit(loop, *args):
            self.assertIn('reply', loop.ACTIVE)
            self.assertEqual(loop.ACTIVE['reply']['developer_contract']['runtime'], 'rust')
            return True
        with patch.object(runtime, 'active_context', AsyncMock(return_value=resolved)), \
                patch.object(runtime, '_admit', side_effect=admit):
            self.assertTrue(await runtime.dispatch(self.loop, self.output, self.body, HEADERS, None))
            self.loop.begin_turn.assert_called_once()
            self.assertEqual(self.loop.ACTIVE, {})

    async def test_lock_wait_is_cancellable_before_auth_or_admission(self):
        resolved = {**self.body, 'messages': [{'role': 'user', 'content': PROMPT}]}
        lock = asyncio.Lock()
        await lock.acquire()
        entered = asyncio.Event()
        async def lookup(*args):
            entered.set()
            return resolved
        with patch.object(runtime, 'ADMISSION', lock), patch.object(runtime, 'active_context', side_effect=lookup), \
                patch.object(runtime, '_admit', AsyncMock()) as admit:
            task = asyncio.create_task(runtime.dispatch(self.loop, self.output, self.body, HEADERS, None))
            await entered.wait()
            turn = self.loop.ACTIVE['reply']
            turn['cancelled'] = True
            self.assertTrue(await runtime.stop_owned(turn))
            self.assertTrue(task.cancelled())
            self.assertEqual(self.loop.ACTIVE, {})
            admit.assert_not_awaited()
        lock.release()

    async def test_retry_does_not_replace_or_cleanup_existing_job(self):
        started = asyncio.Event()
        async def worker():
            started.set()
            await asyncio.Event().wait()
        task = asyncio.create_task(worker())
        await started.wait()
        existing = {'message_id': 'reply', 'chat_id': 'fixture-chat', 'auth': AUTH,
                    'window_id': WINDOW, 'task': task, 'developer_contract': {'existing': True}}
        self.loop.ACTIVE['reply'] = existing
        with patch.object(runtime, 'active_context', AsyncMock(return_value=self.body)):
            self.assertFalse(await runtime.dispatch(self.loop, self.output, self.body, HEADERS, None))
        self.assertIs(self.loop.ACTIVE['reply'], existing)
        self.assertIs(existing['task'], task)
        self.assertFalse(task.done())
        self.loop.begin_turn.assert_not_called()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task

    async def test_unauthenticated_followup_never_reads_saved_branch(self):
        with patch.object(runtime, 'active_context', AsyncMock()) as lookup:
            self.assertTrue(await runtime.dispatch(self.loop, self.output, self.body,
                                                   {'x-earendel-window': WINDOW}, None))
        self.assertEqual(self.output.values[0][0], 403)
        lookup.assert_not_awaited()
        self.loop.begin_turn.assert_not_called()


if __name__ == '__main__':
    unittest.main()

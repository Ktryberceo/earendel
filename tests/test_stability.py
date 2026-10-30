import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")  # never reach a live model from tests
import asyncio
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import context_budget as budget
import task_loop as loop


class ContextTests(unittest.TestCase):
    def test_prose_and_corrections_in_middle_survive(self):
        filler = 'Una frase di riempimento. ' * 700
        facts = ['La bevanda della sera è la tisana.', 'La sala scelta era quella azzurra.',
                 'Cambio idea: scegliamo quella verde.', 'Evita il corsivo.',
                 'Per il prossimo invito usa la seconda scelta, non la prima.']
        messages = [{'role': 'user', 'content': filler + fact + ' ' + filler} for fact in facts]
        messages += [{'role': 'user', 'content': 'Quale sala e quale bevanda?'}]
        saved = copy.deepcopy(messages)
        fitted, _ = budget.fit_messages(messages)
        self.assertEqual(messages, saved)
        for fact, message in zip(facts, fitted):
            self.assertIn(fact, message['content'])
        self.assertEqual(fitted[-1], messages[-1])

    def test_code_tool_pairs_images_never_rewritten(self):
        messages = [
            {'role': 'user', 'content': '```python\n' + 'print("hello")\n' * 350 + '```'},
            {'role': 'assistant', 'content': '', 'tool_calls': [{'id': 'abc', 'function': {'name':'x','arguments':'{}'}}]},
            {'role': 'tool', 'tool_call_id':'abc', 'content':'output\n' * 400},
            {'role': 'user', 'content':[{'type':'text','text':'Leggi questa foto'}, {'type':'image_url','image_url':{'url':'data:image/png;base64,abc'}}]},
        ]
        fitted, _ = budget.fit_messages(messages)
        self.assertEqual(messages, fitted)

    def test_unique_oversized_request_is_explicit_error(self):
        # Sized against the chat budget (4000 lines for the old 27648-token one; 256K since 2026-10-29).
        lines = 4000 * budget.PROMPT_BUDGET // 27648
        messages = [{'role':'user','content': ''.join(f'Riga {i}: dato distinto.\n' for i in range(lines))}]
        original = copy.deepcopy(messages)
        with self.assertRaisesRegex(ValueError, 'conservata'):
            budget.fit_messages(messages)
        self.assertEqual(messages, original)

    def test_schemas_are_budgeted(self):
        with self.assertRaises(ValueError):
            budget.fit_messages([{'role':'user','content':'Ciao'}], extra_tokens=budget.PROMPT_BUDGET)

    def test_unicode_and_system_are_budgeted(self):
        with self.assertRaises(ValueError):
            budget.fit_messages([{'role':'system','content':'界' * (12000 * budget.PROMPT_BUDGET // 27648)}, {'role':'user','content':'ciao'}])


class CancelTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        loop.ACTIVE.clear()
        self.exchange = loop.exchange
        self.calls = []
        async def exchange(method,path,headers,body,timeout=20):
            self.calls.append(path)
            return 200, {}, b'{"status":true}'
        loop.exchange = exchange
        loop.os.environ['EARENDEL_TASK_LOOP_LOG'] = str(Path(tempfile.mkdtemp()) / 'log')

    async def asyncTearDown(self):
        loop.exchange = self.exchange
        loop.ACTIVE.clear()

    async def test_close_before_ack_cancels_late_provider_task(self):
        entered, release = asyncio.Event(), asyncio.Event()
        async def sender():
            entered.set()
            await release.wait()
            return 200, {}, b'{"task_ids":["late"],"chat_id":"chat"}'
        call = asyncio.create_task(loop.single_forward(json.dumps({'id':'msg','chat_id':'chat'}).encode(), sender,
                   {'authorization':'Bearer test','x-earendel-window':'window'}, watch=False))
        await entered.wait()
        stop = asyncio.create_task(loop.stop_window('window'))
        await asyncio.sleep(0)
        release.set()
        await call
        result = await stop
        self.assertTrue(result['stopped'])
        self.assertEqual(self.calls, ['/api/tasks/chat/chat/stop'])

    async def test_other_windows_are_not_stopped(self):
        loop.begin_turn('other','chat',{'authorization':'Bearer test','x-earendel-window':'other'})
        self.assertEqual(await loop.stop_window('mine'), {'stopped':True,'turns':0})
        self.assertFalse(loop.ACTIVE['other']['cancelled'])
        self.assertEqual(self.calls, [])

    async def test_provider_failure_is_not_success(self):
        async def failed(*args,**kwargs): return 401, {}, b'{}'
        loop.exchange = failed
        _,turn = loop.begin_turn('id','chat',{'authorization':'Bearer expired','x-earendel-window':'mine'})
        turn['pending_forward'] = False
        self.assertFalse((await loop.stop_window('mine'))['stopped'])

if __name__ == '__main__': unittest.main()

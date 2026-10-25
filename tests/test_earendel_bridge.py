"""The bridge puts an outside agent in the actor's place without changing anything else in the job."""
import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'bench' / 'tools'))
import earendel_bridge as bridge
from developer_tools import ToolLoopJob
from test_developer_tools import MemoryWorkspace, contract, verdict


class AgentInTheActorsPlace(unittest.IsolatedAsyncioTestCase):
    async def test_a_scripted_agent_goes_through_a_whole_job(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        exchange = bridge.Exchange(folder.name)
        workspace = MemoryWorkspace()

        async def reviewer(model, messages, timeout):
            return verdict(), {}
        job = ToolLoopJob(workspace, contract(runtime='python'), 'host-model',
                          chat=bridge.agent_chat(exchange, 30), reviewer=reviewer)
        plan = [{'content': 'Looking.', 'tool_calls': [{'name': 'list_files', 'arguments': {}}]},
                {'tool_calls': [{'name': 'write_file', 'arguments': {'path': 'main.py', 'content': 'print(1)\n'}}]},
                {'tool_calls': [{'name': 'finish', 'arguments': {'summary': 'Done.'}}]}]
        seen = []

        async def agent():
            for reply in plan + [{'content': 'nothing more'}] * 5:
                while exchange.pending() is None:
                    if job_task.done():
                        return
                    await asyncio.sleep(0.05)
                n, request = exchange.pending()
                seen.append(request)
                exchange.write_reply(n, reply)
        job_task = asyncio.ensure_future(job.run())
        await asyncio.wait_for(asyncio.gather(job_task, agent()), 60)
        result = job_task.result()
        # The agent sees what the model sees: the system prompt and the opening first, then only new messages.
        first = seen[0]
        self.assertEqual(first['new_messages'][0]['role'], 'system')
        self.assertIn('<request>', first['new_messages'][1]['content'])
        self.assertTrue(all(isinstance(t, dict) for t in first['tools']))
        self.assertEqual(seen[1]['new_messages'][0]['role'], 'assistant')
        self.assertEqual(seen[1]['new_messages'][-1]['role'], 'tool')
        self.assertIn('main.py', workspace.files)
        self.assertTrue((Path(folder.name) / 'exchange' / 'request-1.json').exists())
        self.assertIn('ok', result)

    def test_replies_keep_the_models_shape(self):
        shaped = bridge.valid_reply({'tool_calls': [{'name': 'read_file', 'arguments': {'path': 'a'}}]}, [])
        self.assertEqual(shaped['tool_calls'][0]['function']['name'], 'read_file')
        with self.assertRaises(ValueError):
            bridge.valid_reply({'tool_calls': [{'arguments': {}}]}, [])


if __name__ == '__main__':
    unittest.main()

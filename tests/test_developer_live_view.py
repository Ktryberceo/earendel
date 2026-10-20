import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import developer_runtime  # noqa: E402


class LiveViewTests(unittest.IsolatedAsyncioTestCase):
    async def test_reasoning_streams_then_steps_and_phase_show(self):
        posted = []

        async def fake_post(loop, turn, content):
            posted.append(content)
        original = developer_runtime.post_live
        developer_runtime.post_live = fake_post
        try:
            turn = {'notice': 'Progetto: genero le modifiche.'}
            view = developer_runtime.LiveView(None, turn)
            view.sink('turn', '1')
            view.sink('thinking', 'Devo leggere la cartella <foto>.\nPoi rinomino.')
            await asyncio.sleep(1.1)
            self.assertIn('done="false"', posted[-1])
            self.assertIn('‹foto›', posted[-1])          # markup in the reasoning cannot break the block
            view.sink('step', '✓ scrive rename.py')
            await asyncio.sleep(1.1)
            self.assertIn('done="true"', posted[-1])
            self.assertIn('- ✓ scrive rename.py', posted[-1])
            self.assertIn('*Progetto: genero le modifiche.*', posted[-1])
        finally:
            developer_runtime.post_live = original


if __name__ == '__main__':
    unittest.main()

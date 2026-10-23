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

    async def test_a_closed_view_never_overwrites_the_final_message(self):
        # 0.2.8 native chat (2026-10-23): a live update scheduled 0.7 s before the job ended was
        # posted after the failure message and replaced it with "correggo e verifico".
        posted = []

        async def fake_post(loop, turn, content):
            posted.append(content)
        original = developer_runtime.post_live
        developer_runtime.post_live = fake_post
        try:
            view = developer_runtime.LiveView(None, {})
            view.sink('step', '✓ scrive main.rs')
            await asyncio.sleep(1.1)
            view.sink('step', '✗ chiede la verifica finale')
            view.close()
            await asyncio.sleep(1.2)
            self.assertEqual(len(posted), 1)
            view.sink('step', '✓ late')
            await asyncio.sleep(1.2)
            self.assertEqual(len(posted), 1)
        finally:
            developer_runtime.post_live = original

    def test_an_action_line_is_one_line_of_code(self):
        import developer_tools
        line = developer_tools._step_text('run_command', {'command': 'python3 -c "\nimport os\n\n# File con `x`\nprint(1)"'},
                                          {'ok': True})
        self.assertNotIn('\n', line)
        self.assertEqual(line.count('`'), 2)
        self.assertTrue(line.startswith('✓ esegue: `python3 -c " import os # File con'))
        self.assertEqual(developer_tools._step_text('write_file', {'path': 'my_data__file.py'}, {'ok': True}),
                         '✓ scrive `my_data__file.py`')


if __name__ == '__main__':
    unittest.main()

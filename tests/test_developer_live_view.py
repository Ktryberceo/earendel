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
            self.assertIn('<details type="tool_calls" done="true" id="step-1" name="✓ scrive rename.py"', posted[-1])
            self.assertIn('*Progetto: genero le modifiche. · Tempo trascorso 0:00*', posted[-1])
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


    def test_each_tool_call_is_a_row_with_duration_command_and_a_short_output_tail(self):
        # S4, 2026-10-28: the founder wants each step as a collapsed row that opens on what was run.
        import developer_tools
        out = '\n'.join(f'riga {i}' for i in range(20)) + '\nerrore in /Users/persona/segreto/x.rs:3'
        row = developer_tools._step_row('run_command', {'command': 'cargo test', 'stdin': ''},
                                        {'ok': True, 'stdout': out, 'exit_code': 0}, 41.4)
        self.assertEqual(row['name'], '✓ esegue: cargo test · 41 s')
        self.assertEqual(row['arguments'], {'command': 'cargo test'})
        self.assertEqual(row['output'].splitlines()[0], 'riga 15')
        self.assertLessEqual(len(row['output'].splitlines()), developer_tools.STEP_TAIL_LINES)
        self.assertNotIn('/Users', row['output'])
        row = developer_tools._step_row('run_check', {'profile': 'rust_test'},
                                        {'ok': False, 'stderr': 'x' * 2000}, 75)
        self.assertEqual(row['name'], '✗ controlla: rust_test (non riuscito) · 1:15')
        self.assertLessEqual(len(row['output']), developer_tools.STEP_TAIL_CHARS)
        row = developer_tools._step_row('write_file', {'path': 'src/`main`.rs', 'content': 'fn main() {}'}, {'ok': True}, 0.2)
        self.assertEqual((row['name'], row['arguments'], row['output']), ("✓ scrive src/'main'.rs · 0 s", {'path': 'src/`main`.rs'}, ''))

    async def test_rows_render_as_open_webui_tool_call_blocks_and_stay_in_the_final_answer(self):
        view = developer_runtime.LiveView(None, {'notice': 'Progetto: genero le modifiche.'})
        view.sink('call', {'name': '✓ esegue: cargo test · 41 s', 'arguments': {'command': 'cargo test "a&b"'},
                           'output': 'test result: ok. 9 passed <fine>'})
        view.sink('step', 'Delego (verifica): controlla gli input')
        html = view.render()
        self.assertEqual(html.count('<details type="tool_calls" done="true"'), 2)
        self.assertIn('name="✓ esegue: cargo test · 41 s"', html)
        self.assertIn('arguments="{&quot;command&quot;: &quot;cargo test \\&quot;a&amp;b\\&quot;&quot;}"', html)
        self.assertIn('result="&quot;test result: ok. 9 passed &lt;fine&gt;&quot;"', html)
        self.assertIn('name="Delego (verifica): controlla gli input" arguments="{}" result="&quot;&quot;"', html)
        self.assertTrue(html.rstrip().endswith('*Progetto: genero le modifiche. · Tempo trascorso 0:00*'))
        final = developer_runtime.with_steps({'developer_live': view}, 'Progetto verificato.')
        self.assertTrue(final.endswith('\n\nProgetto verificato.'))
        self.assertEqual(final.count('type="tool_calls"'), 2)
        self.assertNotIn('Progetto: genero', final)
        self.assertEqual(developer_runtime.with_steps({}, 'Progetto verificato.'), 'Progetto verificato.')
        view.close()

    async def test_a_long_job_keeps_the_newest_rows_and_says_how_many_came_before(self):
        view = developer_runtime.LiveView(None, {})
        for i in range(developer_runtime.LIVE_ROWS + 5):
            view.sink('step', f'passo {i}')
        html = view.render()
        self.assertEqual(html.count('type="tool_calls"'), developer_runtime.LIVE_ROWS + 1)
        self.assertIn('name="5 passaggi precedenti"', html)
        self.assertIn(f'name="passo {developer_runtime.LIVE_ROWS + 4}"', html)
        self.assertNotIn('name="passo 4"', html)
        view.close()

    def test_the_live_line_carries_what_the_floating_box_showed(self):
        class Job:
            def progress_snapshot(self, now=None):
                return {'phase': 'check', 'round': 2, 'round_limit': 6, 'phase_elapsed_ms': 38000,
                        'output_bytes': 18000, 'thinking_bytes': 204, 'last_fragment_age_ms': None}
        turn = {'developer_job': Job(), 'started_at': 100.0, 'notice': 'Progetto: eseguo build e test.'}
        self.assertEqual(developer_runtime.live_line(turn, 352.0),
                         'Progetto: eseguo build e test · tentativo 2 di 6 · Tempo trascorso 4:12 · Fase 0:38 · '
                         'Dati ricevuti 18.204 B')
        self.assertEqual(developer_runtime.live_line({'notice': 'Verifico gli strumenti.', 'started_at': 100.0}, 107.5),
                         'Verifico gli strumenti. · Tempo trascorso 0:07')
        self.assertEqual(developer_runtime.live_line({}, 1.0), '')

    def test_the_web_loader_has_no_floating_progress_box(self):
        loader = (Path(__file__).resolve().parents[1] / 'packaging/loader.js').read_text()
        self.assertFalse('earendel-progress' in loader)

    async def test_a_long_reasoning_keeps_its_beginning_live_and_in_the_final_answer(self):
        # S4, 2026-10-28: "vedevo lo scorrere del pensiero e perdevo la parte di prima": the live
        # view showed only the last 3,500 characters of the reasoning.
        view = developer_runtime.LiveView(None, {})
        view.sink('turn', '1')
        view.sink('thinking', 'INIZIO del ragionamento. ' + 'passo ' * 1500 + 'FINE.')
        html = view.render()
        self.assertIn('INIZIO del ragionamento.', html)
        self.assertIn('FINE.', html)
        self.assertIn('done="false"', html)
        view.sink('step', '✓ scrive main.rs')
        final = developer_runtime.with_steps({'developer_live': view}, 'Progetto verificato.')
        self.assertTrue(final.startswith('<details type="reasoning" done="true"'))
        self.assertIn('INIZIO del ragionamento.', final)
        self.assertLess(final.index('INIZIO'), final.index('type="tool_calls"'))
        self.assertTrue(final.endswith('\n\nProgetto verificato.'))
        view.sink('turn', '2')
        view.sink('thinking', 'x' * 13000 + 'ULTIMO')
        self.assertNotIn('INIZIO', view.render())
        self.assertEqual(len(view.reasoning), 12000)
        view.close()

if __name__ == '__main__':
    unittest.main()

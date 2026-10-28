"""The delivery message is written for a person (S4, 2026-10-28: the BPM delivery repeated the brief
in the future tense and added remarks about windows and internal review terms to a command-line
tool)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import developer_runtime  # noqa: E402
import developer_tools  # noqa: E402

CLI = {'runtime': 'rust', 'needs_launch': False}
WINDOW = {'runtime': 'rust', 'needs_launch': True}
JARGON = ('review statica', 'accettazione', 'avvio grafico', 'Scrivania non', 'Ecco cosa preparo', 'Verrà')


class DeliveryText(unittest.IsolatedAsyncioTestCase):
    def test_a_command_line_tool_says_what_it_is_and_how_to_run_it_with_a_run_from_the_job(self):
        text = developer_runtime.delivery_text(CLI, 'build e test superati', None, None,
                                               {'command': 'build/app 120', 'output': '500.00'})
        self.assertEqual(text, 'Progetto verificato: build e test superati. È un programma da riga di comando in Rust. '
                               'Per usarlo, scarica il progetto con Scarica, apri il Terminale nella cartella '
                               'scaricata e scrivi:\n\n```\n./build/app 120\n```\n\nDurante le prove `./build/app 120` '
                               'ha stampato `500.00`.')
        for word in JARGON + ('Scrivania', 'finestra'):
            self.assertNotIn(word, text)
        text = developer_runtime.delivery_text({'runtime': 'python'}, 'controlli sui sorgenti e test superati', None,
                                               None, {'command': 'python3 main.py  a`b', 'output': 'ok `x`'})
        self.assertIn('È un programma da riga di comando in Python.', text)
        self.assertIn('È un servizio in Node.', developer_runtime.delivery_text(
            {'runtime': 'node', 'role': 'backend'}, 'controlli sui sorgenti e test superati', None, None, None))
        self.assertIn("```\npython3 main.py a'b\n```", text)
        self.assertIn("ha stampato `ok 'x'`.", text)
        text = developer_runtime.delivery_text(CLI, 'build e test superati', None, None, None)
        self.assertTrue(text.endswith('Scarica il progetto con Scarica: il programma e i sorgenti sono nella cartella.'))

    def test_a_window_app_says_where_it_is(self):
        text = developer_runtime.delivery_text(WINDOW, 'build e test superati', None, 'orto',
                                               {'command': 'build/app', 'output': 'x'})
        self.assertEqual(text, 'Progetto verificato: build e test superati. È un’app con finestra in Rust. '
                               'L’app è sulla Scrivania: orto. Aprila con doppio clic; i sorgenti sono anche in Scarica.')
        text = developer_runtime.delivery_text(WINDOW, 'build e test superati', None, None, None)
        # Not seen opening and not on the Desktop: true for a window app, so said in plain words.
        self.assertTrue(text.endswith('Non l’ho ancora vista aprirsi sul tuo Mac e non è sulla Scrivania: scarica il '
                                      'progetto con Scarica, l’app è nella cartella build, e aprila con doppio clic.'))
        for word in JARGON + ('Terminale',):
            self.assertNotIn(word, text)

    def test_real_reservations_stay_in_plain_words(self):
        text = developer_runtime.delivery_text(CLI, 'build e test superati',
                                               'Not delivered. Verified problems: 0 BPM prints inf.', None,
                                               {'command': 'build/app 120', 'output': '500.00'})
        self.assertTrue(text.startswith('Consegnato con riserve: build e test superati'))
        self.assertIn('0 BPM prints inf.', text)
        self.assertIn('./build/app 120', text)
        self.assertNotIn('Progetto verificato', text)

    def test_only_a_clean_run_of_the_program_itself_is_an_example(self):
        ok = {'ok': True, 'exit_code': 0, 'stdout': '\n500.00\nsecond line\n'}
        self.assertEqual(developer_tools._example('run_command', {'command': 'build/app   120'}, ok),
                         {'command': 'build/app 120', 'output': '500.00'})
        self.assertEqual(developer_tools._example('run_command', {'command': 'python3 bpm.py 60'}, ok)['command'],
                         'python3 bpm.py 60')
        for name, arguments, result in [
                ('run_check', {'command': 'build/app 120'}, ok),
                ('run_command', {'command': 'build/app 120 | head'}, ok),
                ('run_command', {'command': 'ls build'}, ok),
                ('run_command', {'command': 'build/app 120', 'stdin': '5'}, ok),
                ('run_command', {'command': 'build/app 0'}, {'ok': False, 'exit_code': 1, 'stderr': 'errore'}),
                ('run_command', {'command': 'build/app'}, {'ok': True, 'exit_code': 0, 'stdout': '  \n'})]:
            with self.subTest(arguments=arguments):
                self.assertIsNone(developer_tools._example(name, arguments, result))

    async def test_the_brief_becomes_a_folded_step_above_the_others(self):
        view = developer_runtime.LiveView(None, {})
        view.sink('step', '✓ scrive main.rs · 3 s')
        view.note('Cosa avevo previsto', 'Ecco cosa preparo: un contatore BPM.')
        blocks = view.answer_blocks()
        self.assertLess(blocks.index('name="Cosa avevo previsto"'), blocks.index('scrive main.rs'))
        self.assertIn('result="&quot;Ecco cosa preparo: un contatore BPM.&quot;"', blocks)
        view.close()


if __name__ == '__main__':
    unittest.main()

"""The delivery message is written for a person (S4, 2026-10-28: the BPM delivery repeated the brief
in the future tense and added remarks about windows and internal review terms to a command-line
tool). It leads with running the program where it already is, quotes only a run the job really
made, and keeps the download as a copy."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import developer_runtime  # noqa: E402
import developer_tools  # noqa: E402

CLI = {'runtime': 'rust', 'needs_launch': False}
WINDOW = {'runtime': 'rust', 'needs_launch': True}
JARGON = ('review statica', 'accettazione', 'avvio grafico', 'Scrivania non', 'Ecco cosa preparo', 'Verrà')
DIR = '~/Library/Application\\ Support/Earendel/Projects/acct/bpm'
# "Progetto verificato" needs the independent checker's passing verdict (docs/acceptance-checks.md).
PASSED = {'state': 'observed_pass', 'reason': None, 'detail': ''}


class DeliveryText(unittest.IsolatedAsyncioTestCase):
    def test_a_command_line_tool_is_run_where_it_is_with_a_real_run_quoted(self):
        text = developer_runtime.delivery_text(CLI, 'build e test superati', None, None,
                                               {'command': 'build/app 120', 'output': '500.00'}, DIR, PASSED)
        self.assertEqual(text, 'Progetto verificato: build e test superati. È un programma da riga di comando in Rust. '
                               'Per usarlo, apri il Terminale e scrivi:\n\n```\ncd ' + DIR + '\n./build/app 120\n```\n\n'
                               'Durante le prove `./build/app 120` ha stampato `500.00`.\n\nSe vuoi una copia, usa Scarica.')
        for word in JARGON + ('Scrivania', 'finestra'):
            self.assertNotIn(word, text)
        text = developer_runtime.delivery_text({'runtime': 'python'}, 'controlli sui sorgenti e test superati', None,
                                               None, {'command': 'python3 main.py  a`b', 'output': 'ok `x`'}, DIR)
        self.assertIn('È un programma da riga di comando in Python.', text)
        self.assertIn("```\ncd " + DIR + "\npython3 main.py a'b\n```", text)
        self.assertIn("ha stampato `ok 'x'`.", text)
        self.assertIn('È un servizio in Node.', developer_runtime.delivery_text(
            {'runtime': 'node', 'role': 'backend'}, 'controlli sui sorgenti e test superati', None, None, None, DIR))

    def test_no_output_is_claimed_when_no_run_was_recorded(self):
        text = developer_runtime.delivery_text(CLI, 'build e test superati', None, None, None, DIR)
        self.assertTrue(text.endswith('```\ncd ' + DIR + '\n./build/app\n```\n\nSe vuoi una copia, usa Scarica.'))
        self.assertNotIn('ha stampato', text)
        text = developer_runtime.delivery_text({'runtime': 'python'}, 'x', None, None, {'command': 'python3 a.py', 'output': ''}, DIR)
        self.assertNotIn('ha stampato', text)
        self.assertIn('```\ncd ' + DIR + '\npython3 main.py\n```', text)  # rc1 row 36: the brief's command, not cd alone
        text = developer_runtime.delivery_text(CLI, 'build e test superati', None, None, None, None)
        self.assertTrue(text.endswith('Scarica il progetto con Scarica: il programma e i sorgenti sono nella cartella.'))
        self.assertIsNone(developer_tools.example_from([]))
        self.assertIsNone(developer_tools.example_from([{'phase': 'command', 'program': 'build/app', 'ok': True, 'exit_code': 0}]))

    def test_the_example_is_the_last_clean_recorded_run_of_the_program(self):
        history = [
            {'phase': 'command', 'program': 'build/app', 'ok': True, 'exit_code': 0, 'command': 'build/app 60',
             'with_stdin': False, 'stdout_head': '1000.00\n'},
            {'phase': 'command', 'program': 'build/app', 'ok': True, 'exit_code': 0, 'command': 'build/app 120',
             'with_stdin': False, 'stdout_head': '500.00\n'},
            {'phase': 'command', 'program': 'build/app', 'ok': True, 'exit_code': 0, 'command': 'build/app 7',
             'with_stdin': True, 'stdout_head': '1\n'},
            {'phase': 'command', 'program': 'sh', 'ok': True, 'exit_code': 0, 'command': 'build/app 3 | head',
             'with_stdin': False, 'stdout_head': '2\n'},
            {'phase': 'command', 'program': 'build/app', 'ok': False, 'exit_code': 1, 'command': 'build/app 0',
             'with_stdin': False, 'stdout_head': ''},
            {'phase': 'check', 'ok': True}]
        self.assertEqual(developer_tools.example_from(history), {'command': 'build/app 120', 'output': '500.00'})

    def test_a_window_app_says_where_it_is(self):
        text = developer_runtime.delivery_text(WINDOW, 'build e test superati', None, 'orto',
                                               {'command': 'build/app', 'output': 'x'}, DIR, PASSED)
        self.assertEqual(text, 'Progetto verificato: build e test superati. È un’app con finestra in Rust. '
                               'L’app è sulla Scrivania: orto. Aprila con doppio clic; i sorgenti sono anche in Scarica.')
        text = developer_runtime.delivery_text(WINDOW, 'build e test superati', None, None, None, DIR)
        # Not seen opening and not on the Desktop: true for a window app, so said in plain words.
        self.assertIn('Non l’ho ancora vista aprirsi sul tuo Mac e non è sulla Scrivania', text)
        self.assertIn('```\nopen ' + DIR + '/build\n```', text)
        self.assertTrue(text.endswith('Se vuoi una copia, usa Scarica.'))
        for word in JARGON + ('ha stampato',):
            self.assertNotIn(word, text)

    def test_real_reservations_stay_in_plain_words(self):
        text = developer_runtime.delivery_text(CLI, 'build e test superati',
                                               'Not delivered. Verified problems: 0 BPM prints inf.', None,
                                               {'command': 'build/app 120', 'output': '500.00'}, DIR)
        self.assertTrue(text.startswith('Consegnato con riserve: build e test superati'))
        self.assertIn('0 BPM prints inf.', text)
        self.assertIn('./build/app 120', text)
        self.assertNotIn('Progetto verificato', text)

    def test_the_project_folder_is_written_as_typed_in_the_terminal(self):
        self.assertEqual(developer_runtime.shell_path('/Users/p/Library/Application Support/Earendel/Projects/a/b', '/Users/p'),
                         DIR.replace('acct/bpm', 'a/b'))
        self.assertEqual(developer_runtime.shell_path("/Users/px/a b'c", '/Users/p'), "/Users/px/a\\ b\\'c")

    def test_the_printed_folder_is_the_project_folder_where_build_app_is(self):
        # Coordinator review, 2026-10-28: a cd to the account folder made ./build/app "no such file".
        import os
        import shlex
        import tempfile
        from unittest.mock import patch
        from developer_workspace import Workspace
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            owner = home / 'Library/Application Support/Earendel/Projects/acct'
            workspace = Workspace(owner / 'progetto-6d1ce2dca4f8')
            (workspace.root / 'build').mkdir(exist_ok=True)
            (workspace.root / 'build/app').write_text('#!/bin/sh\n')
            with patch.dict(os.environ, {'HOME': str(home)}):
                folder = developer_runtime.project_folder(workspace)
            self.assertTrue(folder.startswith('~/Library/Application\\ Support/Earendel/Projects/acct/progetto-'), folder)
            expanded = Path(shlex.split(folder.replace('~', str(home), 1))[0])
            self.assertEqual(expanded, workspace.root)
            self.assertTrue((expanded / 'build/app').is_file())
            self.assertIsNone(developer_runtime.project_folder(object()))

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

"""Acceptance by execution: the request's examples run against the delivered program.

2026-10-25 brief-language bench: 8 of 8 runs hit the 80-turn limit, 6 of them with code the hidden
verifier passed. ml-kmeans-python's finish was refused 14 times because the request's example
`kmeans.py input.csv 2` ran with the data on standard input and no input.csv, so the program
answered "file not found" (exit 2).
"""
import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")
import asyncio
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import developer_acceptance as acceptance
from developer_workspace import Workspace

READS_FILE = 'import sys\nprint(len(open(sys.argv[1]).read().splitlines()))\n'
READS_STDIN = 'import sys\nprint(len(sys.stdin.read().splitlines()))\n'


@unittest.skipUnless(shutil.which('sandbox-exec'), 'needs sandbox-exec')
class ExamplesWithFiles(unittest.IsolatedAsyncioTestCase):
    def workspace(self, program):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        workspace = Workspace(Path(folder.name) / 'project')
        workspace.write_file('count.py', program)
        return workspace

    def spec(self, args, stdin='0,0\n0,1\n10,10\n'):
        return {'command': ['python3', 'count.py'], 'oracle': '',
                'examples': [{'args': args, 'stdin': stdin, 'stdout': '3', 'exit_code': 0}]}

    async def test_an_example_naming_an_input_file_gets_its_data_in_that_file(self):
        workspace = self.workspace(READS_FILE)
        report = await acceptance.check(workspace, self.spec(['input.csv']))
        self.assertEqual(report['examples'], [])
        # The data never becomes a project file: only under build/.
        self.assertFalse((workspace.root / 'input.csv').exists())

    async def test_a_program_reading_standard_input_still_gets_the_data_there(self):
        workspace = self.workspace(READS_STDIN)
        self.assertEqual((await acceptance.check(workspace, self.spec([])))['examples'], [])
        self.assertEqual((await acceptance.check(workspace, self.spec(['input.csv'])))['examples'], [])

    async def test_a_failure_names_the_command_the_host_ran_and_the_errors(self):
        # Session C on the 2026-10-26 Medium run (ml-kmeans): three refusals said only "printed '' with exit
        # code 2"; the cause was on stderr and the host ran build/acceptance-in/<file>, neither shown. Medium
        # answered with path-guessing code. Claude inside Earendel runs 1 and 1b reported the same gap.
        workspace = self.workspace('import sys\nsys.stderr.write("errore: file mancante\\n")\nsys.exit(2)\n')
        report = await acceptance.check(workspace, self.spec(['input.csv']))
        self.assertEqual(len(report['examples']), 1)
        failure = report['examples'][0]
        self.assertIn('the host ran `python3 count.py build/acceptance-in/input.csv`', failure)
        self.assertIn('errore: file mancante', failure)

    async def test_a_wrong_answer_is_still_refused(self):
        workspace = self.workspace(READS_FILE)
        spec = self.spec(['input.csv'])
        spec['examples'][0]['stdout'] = '4'
        report = await acceptance.check(workspace, spec)
        self.assertEqual(len(report['examples']), 1)
        self.assertIn('input.csv', report['examples'][0])

    async def test_an_example_the_host_cannot_run_never_blocks(self):
        # Same bench: "app regione importo" (the usage name, not {program}) and "<cartella> --top 2"
        # (a placeholder for a folder) refused 9 and 33 finishes with command_not_allowed.
        workspace = self.workspace(READS_FILE)
        spec = {'command': ['app'], 'oracle': '',   # a compiled program that was never built: cannot run
                'examples': [{'args': ['<cartella>', '--top', '2'], 'stdin': '', 'stdout': '3', 'exit_code': 0},
                             {'args': ['input.csv'], 'stdin': 'a\n', 'stdout': '1', 'exit_code': 0}]}
        report = await acceptance.check(workspace, spec)
        self.assertEqual(report['examples'], [])
        self.assertEqual(len(report['unvalidated']), 2)

    def test_a_usage_name_is_the_compiled_program(self):
        self.assertEqual(acceptance.program_argv({'command': ['app']}, ['a', 'b']), ['build/app', 'a', 'b'])
        self.assertEqual(acceptance.program_argv({'command': ['{program}']}, []), ['build/app'])
        self.assertEqual(acceptance.program_argv({'command': ['python3', 'x.py']}, ['1']), ['python3', 'x.py', '1'])
        # Claude inside Earendel, runs 1 and 1b: the brief's `cargo run` reached the spec; there is no Cargo.
        self.assertEqual(acceptance.program_argv({'command': ['cargo', 'run', '--']}, ['a']), ['build/app', 'a'])
        self.assertEqual(acceptance.program_argv({'command': ['./app']}, []), ['build/app'])

    def test_example_values_the_spec_put_in_the_command_are_not_doubled(self):
        # S2 parity, 2026-10-26/27 (both hosts): the spec model wrote example values into the command, and keeping
        # every word after the program doubled them: `build/app regione regione importo`, `build/app 3 3 --trace`,
        # `build/app main.rs test_folder output.tar`, `python3 kmeans.py kmeans.py points.csv 2`. Correct programs
        # were refused, refusals hit the cap of three, and wrong programs were then delivered.
        argv = acceptance.program_argv
        spec = lambda command, *examples: {'command': command, 'examples': [{'args': list(a)} for a in examples]}
        self.assertEqual(argv(spec(['cargo', 'run', '--', 'regione'], ['regione', 'importo']), ['regione', 'importo']),
                         ['build/app', 'regione', 'importo'])
        page = spec(['cargo', 'run', '--', '3'], ['3'], ['3', '--trace'], ['1'])
        self.assertEqual(argv(page, ['3', '--trace']), ['build/app', '3', '--trace'])
        self.assertEqual(argv(page, ['1']), ['build/app', '1'])
        self.assertEqual(argv(spec(['rustc', 'main.rs'], ['encode']), ['encode']), ['build/app', 'encode'])
        self.assertEqual(argv(spec(['python3', 'kmeans.py'], ['kmeans.py', 'points.csv', '2']),
                              ['kmeans.py', 'build/acceptance-in/points.csv', '2']),
                         ['python3', 'kmeans.py', 'build/acceptance-in/points.csv', '2'])
        # A fixed subcommand or flag that no example repeats stays.
        self.assertEqual(argv(spec(['tool', 'report'], ['f.csv']), ['f.csv']), ['build/app', 'report', 'f.csv'])
        self.assertEqual(argv(spec(['./app', '--fast'], ['x']), ['x']), ['build/app', '--fast', 'x'])

    def test_fixed_words_after_the_program_are_kept(self):
        # Found by the Rust session in 4cfa1a86: every word after the first was dropped, so a fixed flag or
        # subcommand of the usage line vanished and correct programs were refused.
        argv = acceptance.program_argv
        self.assertEqual(argv({'command': ['./app', '--fast']}, ['x']), ['build/app', '--fast', 'x'])
        self.assertEqual(argv({'command': ['tool', 'report']}, ['f.csv']), ['build/app', 'report', 'f.csv'])
        self.assertEqual(argv({'command': ['{program}', 'stats']}, []), ['build/app', 'stats'])
        self.assertEqual(argv({'command': ['cargo', 'run', '--release', '--', '--top', '3']}, ['a']),
                         ['build/app', '--top', '3', 'a'])
        self.assertEqual(argv({'command': ['cargo', 'run', '--release']}, ['a']), ['build/app', 'a'])
        self.assertEqual(argv({'command': ['npm', 'run', 'report', '--', '--json']}, []), ['build/app', '--json'])
        self.assertEqual(argv({'command': ['go', 'run', '.', 'sum']}, []), ['build/app', 'sum'])

    async def test_oracle_cases_the_host_cannot_run_never_count_against_the_program(self):
        # Runs 1 and 1b: every oracle case "printed '' with exit code None" and blocked a correct program once.
        workspace = self.workspace(READS_FILE)
        oracle = 'def expected(args, stdin):\n    return "1", 0\ndef cases():\n    return [(["x"], "a")]\n'
        spec = {'command': ['app'], 'oracle': oracle, 'examples': []}
        report = await acceptance.check(workspace, spec)
        self.assertEqual(report.get('disagreements'), [])
        self.assertEqual(report.get('unvalidated'), [])

    def test_a_data_file_name_is_an_input_file_even_when_the_actor_made_one(self):
        # 2026-10-25 rerun: Arc had its own points.csv in the project; acceptance ran on it instead of the
        # example's data.
        names = acceptance.input_file_args(['input.csv', '--seed', '3', 'count.py', '-o', 'out', '2'])
        self.assertEqual(names, ['input.csv'])


if __name__ == '__main__':
    unittest.main()

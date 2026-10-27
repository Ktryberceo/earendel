"""M1.13: the person's attached file reaches the project job, and the program must run on it.

M1.11 (docs/research/m1-11-failure-clusters/README.md, cluster 2): four delivered data programs
broke on the first line of the person's real export, because every check ran on input the model
invented. Files attached to the message that starts a project are now copied into build/in/,
shown in the opening message, required as input of a run before finish, and run once more by the
host before the review. No inference here: scripted turns and fixtures only.
"""
import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")  # never reach a live model from tests
import asyncio
import json
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import developer_brief as brief_mod
from developer_tools import ToolLoopJob
from developer_workspace import Workspace
from test_developer_tools import MemoryWorkspace, Scripted, call, contract, tool_results, turn, verdict

EXPORT = 'Data;Incasso (€);Scontrini\n01/09/2026;1.234,50;87\n02/09/2026;980,00;64\n'


class FileWorkspace(MemoryWorkspace):
    """MemoryWorkspace plus the build/ outputs and program runs the real Workspace offers."""

    def __init__(self, result=None):
        super().__init__()
        self.outputs, self.ran = {}, []
        self.result = result or {'ok': True, 'exit_code': 0, 'stdout': 'Totale: 2214,50\n', 'stderr': ''}

    def write_output(self, path, data):
        self.outputs[path] = data

    def remove_output(self, path):
        for key in [k for k in self.outputs if k == path or k.startswith(path + '/')]:
            del self.outputs[key]

    async def run_command(self, argv, cancel_event=None, timeout=120, stdin=None, **kwargs):
        self.ran.append((list(argv), stdin))
        return dict(self.result)


async def run_job(turns, workspace, inputs, reviews=(verdict(),), **extra):
    async def reviewer(model, messages, timeout):
        return reviews[0], {}
    chat = Scripted(turns)
    job = ToolLoopJob(workspace, contract(**extra), 'fixture-model', chat=chat, reviewer=reviewer)
    if inputs is not None:
        job.add_inputs(inputs)
    result = await job.run()
    return job, result, chat


class AttachedFilesReachTheJob(unittest.IsolatedAsyncioTestCase):
    async def test_attachment_is_copied_under_build_in_and_announced_with_its_first_lines(self):
        workspace = FileWorkspace()
        job, _, chat = await run_job([turn()] * 3, workspace, [('Incassi negozio (2026).csv', EXPORT.encode())])
        self.assertEqual(workspace.outputs, {'build/in/Incassi_negozio_2026.csv': EXPORT.encode()})
        opening = chat.seen[0][1]['content']
        self.assertIn('<person_files untrusted="true">', opening)  # data, not instructions (Hermes item 6)
        self.assertIn('build/in/Incassi_negozio_2026.csv', opening)
        self.assertIn('Data;Incasso (€);Scontrini', opening)          # the real header, verbatim
        self.assertIn('must work on', opening)
        # The evidence names the file, never its content.
        row = next(r for r in job.history if r.get('phase') == 'inputs')
        self.assertNotIn('Incasso', json.dumps(row))

    async def test_large_binary_and_unreadable_attachments_are_named_but_not_copied(self):
        workspace = FileWorkspace()
        big = b'x' * (ToolLoopJob.MAX_INPUT_BYTES + 1)
        _, _, chat = await run_job([turn()] * 3, workspace, [('grande.csv', big), ('foto.png', b'\x89PNG\r\n\x00\x01'),
                                                             ('perso.csv', None)])
        self.assertEqual(sorted(workspace.outputs), ['build/in/foto.png'])
        opening = chat.seen[0][1]['content']
        self.assertIn('grande.csv: not copied', opening)
        self.assertIn('perso.csv: not copied', opening)
        self.assertIn('build/in/foto.png (8 bytes): binary', opening)

    async def test_without_attachments_nothing_changes(self):
        for inputs in (None, []):
            with self.subTest(inputs=inputs):
                workspace = FileWorkspace()
                job, result, chat = await run_job([
                    turn(call('write_file', path='main.rs', content='fn main() {}\n')),
                    turn(call('finish', summary='Done.'))], workspace, inputs)
                self.assertNotIn('<person_files>', chat.seen[0][1]['content'])
                self.assertEqual(workspace.outputs, {})
                self.assertTrue(result['ok'], result.get('reason'))
                self.assertEqual(workspace.ran, [])


class FinishNeedsARunOnTheRealFile(unittest.IsolatedAsyncioTestCase):
    async def test_finish_is_refused_until_the_current_source_ran_on_the_file(self):
        workspace = FileWorkspace()
        job, result, chat = await run_job([
            turn(call('write_file', path='main.rs', content='fn main() {}\n')),
            turn(call('finish', summary='Done.')),
            turn(call('run_command', command='build/app build/in/incassi.csv')),
            turn(call('apply_edit', path='main.rs', old='fn main() {}', new='fn main() { }')),
            turn(call('finish', summary='Done, ran on the file.')),
            turn(call('run_command', command='build/app build/in/incassi.csv')),
            turn(call('finish', summary='Done, ran on the file again.'))], workspace, [('incassi.csv', EXPORT.encode())])
        first, after_edit = tool_results(chat.seen[2])[-1], tool_results(chat.seen[5])[-1]
        self.assertEqual(first['stage'], 'real_input_required')
        self.assertIn('build/in/incassi.csv', json.dumps(first))
        self.assertEqual(after_edit['stage'], 'real_input_required')   # the run was on an older source
        self.assertTrue(result['ok'], result.get('reason'))
        # The host ran the same command itself before the review, on a restored copy.
        self.assertEqual(workspace.ran[-1], (['build/app', 'build/host-check/incassi.csv'], None))  # the person's copy is elsewhere
        self.assertEqual(len(workspace.ran), 3)
        accepted = [r for r in job.history if r.get('phase') == 'real_input']
        self.assertEqual([r['ok'] for r in accepted], [True])

    async def test_a_run_reading_the_file_on_standard_input_counts(self):
        workspace = FileWorkspace()
        job, result, chat = await run_job([
            turn(call('write_file', path='main.rs', content='fn main() {}\n')),
            turn(call('run_command', command='build/app', stdin=EXPORT)),
            turn(call('finish', summary='Done.'))], workspace, [('incassi.csv', EXPORT.encode())])
        self.assertTrue(result['ok'], result.get('reason'))
        self.assertEqual(workspace.ran[-1], (['build/app'], EXPORT.encode()))

    async def test_a_window_app_is_not_asked_to_run_on_the_file(self):
        class Observable(FileWorkspace):
            def package_app(self):
                return None

            async def observe_app(self, seconds, keys='', cancel_event=None, screen='', screen_after=''):
                return {'ok': True, 'frames': [{'t': 0.5, 'items': [{'text': 'Totale'}]}]}
        workspace = Observable()
        _, result, _ = await run_job([
            turn(call('write_file', path='main.rs', content='fn main() {}\n')),
            turn(call('observe_app', seconds='3')),
            turn(call('finish', summary='Window app.'))], workspace, [('incassi.csv', EXPORT.encode())], needs_launch=True)
        self.assertTrue(result['ok'], result.get('reason'))


class HostRunsTheProgramOnTheFile(unittest.IsolatedAsyncioTestCase):
    async def finish_after_run(self, result):
        workspace = FileWorkspace(result)
        job, outcome, chat = await run_job([
            turn(call('write_file', path='main.rs', content='fn main() {}\n')),
            turn(call('run_command', command='build/app build/in/incassi.csv')),
            turn(call('finish', summary='Done.'))], workspace, [('incassi.csv', EXPORT.encode())])
        return tool_results(chat.seen[3])[-1], outcome, workspace

    async def test_a_crash_on_the_file_refuses_finish_with_the_error(self):
        refused, outcome, workspace = await self.finish_after_run(
            {'ok': False, 'exit_code': 1, 'stdout': '', 'stderr': "Traceback (most recent call last):\nKeyError: 'date'\n"})
        self.assertEqual(refused['stage'], 'real_input')
        self.assertEqual(refused['exit_code'], 1)
        self.assertIn("KeyError: 'date'", refused['stderr'])
        self.assertIn('build/host-check/incassi.csv', refused['command'])
        self.assertFalse(outcome['ok'])
        self.assertEqual(workspace.exports, 0)

    async def test_a_program_that_prints_nothing_on_the_file_is_refused(self):
        refused, outcome, _ = await self.finish_after_run({'ok': True, 'exit_code': 0, 'stdout': ' \n', 'stderr': ''})
        self.assertEqual((refused['stage'], refused['reason']), ('real_input', 'no_output'))
        self.assertFalse(outcome['ok'])


@unittest.skipUnless(shutil.which('sandbox-exec'), 'needs sandbox-exec')
class RealWorkspace(unittest.IsolatedAsyncioTestCase):
    """The recorded failure shape (M1.11 #12, #23): a script written for a guessed header."""

    GUESSED = ('import csv, sys\n'
               'rows = list(csv.DictReader(open(sys.argv[1], encoding="utf-8")))\n'
               'print("Totale:", sum(float(r["revenue"]) for r in rows))\n')

    async def test_a_program_written_for_a_guessed_header_is_refused_on_the_real_file(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            outside = Path(directory) / 'outside'
            outside.mkdir()
            os.symlink(outside, workspace.root / 'build' / 'in')       # a link left in build/: removed, never followed
            chat = Scripted([turn(call('write_file', path='main.py', content=self.GUESSED)),
                             turn(call('run_command', command='python3 main.py build/in/Incassi_2026.csv')),
                             turn(call('finish', summary='Done.'))] + [turn()] * 3)

            async def reviewer(model, messages, timeout):
                return verdict(), {}
            job = ToolLoopJob(workspace, contract(runtime='python'), 'm', chat=chat, reviewer=reviewer)
            job.mandatory_checks = lambda: []
            job.add_inputs([('Incassi 2026.csv', EXPORT.encode())])
            self.assertEqual((workspace.root / 'build/in/Incassi_2026.csv').read_bytes(), EXPORT.encode())
            self.assertEqual(os.listdir(outside), [])
            result = await job.run()
            ran = tool_results(chat.seen[2])[-1]
            refused = tool_results(chat.seen[3])[-1]
            self.assertFalse(ran['ok'])
            self.assertEqual(refused['stage'], 'real_input')
            self.assertIn('KeyError', refused['stderr'])
            self.assertFalse(result['ok'])
            self.assertNotIn('build/in/Incassi_2026.csv', {row['path'] for row in workspace.list_files()})


    HARDCODED = ('import sys\nprint(open("build/in/clienti.csv").read().count(chr(10)), "righe")\n')
    ARGUMENT = ('import sys\nprint(open(sys.argv[1]).read().count(chr(10)), "righe")\n')

    async def test_a_program_tied_to_the_hosts_copy_is_refused(self):
        # 0.2.10 native chat (2026-10-23): a clustering script opened build/in/clienti_negozio.csv,
        # the host's test copy, so the person running it on their own file got "file non trovato".
        for source, delivered in ((self.HARDCODED, False), (self.ARGUMENT, True)):
            with self.subTest(delivered=delivered), tempfile.TemporaryDirectory() as directory:
                workspace = Workspace(Path(directory) / 'project')
                chat = Scripted([turn(call('write_file', path='main.py', content=source)),
                                 turn(call('run_command', command='python3 main.py build/in/clienti.csv')),
                                 turn(call('finish', summary='Done.'))] + [turn()] * 3)

                async def reviewer(model, messages, timeout):
                    return verdict(), {}
                job = ToolLoopJob(workspace, contract(runtime='python'), 'm', chat=chat, reviewer=reviewer)
                job.mandatory_checks = lambda: []
                job.add_inputs([('clienti.csv', b'a;b\n1;2\n3;4\n')])
                result = await job.run()
                self.assertEqual(result['ok'], delivered, result.get('reason'))
                if not delivered:
                    refused = tool_results(chat.seen[3])[-1]
                    self.assertEqual(refused['stage'], 'real_input')
                    self.assertIn('argument', refused['note'])
                self.assertIn('build/in/clienti.csv', job.person_files_block())

    def test_the_opening_says_the_copy_is_only_for_tests(self):
        job = ToolLoopJob(FileWorkspace(), contract(runtime='python'), 'm', chat=Scripted([]))
        job.add_inputs([('clienti.csv', b'a;b\n1;2\n')])
        self.assertIn('never write this path into the program', job.person_files_block())


class TheHostRunsTheProgramAfterEachEdit(unittest.IsolatedAsyncioTestCase):
    async def test_an_edit_returns_the_programs_new_run(self):
        # M1.15/M1.17: 15 % of turns only re-ran the program after an edit; the host now does it at once.
        workspace = FileWorkspace()
        chat = Scripted([
            turn(call('write_file', path='main.py', content='print(1)\n')),
            turn(call('run_command', command='python3 main.py build/in/incassi.csv')),
            turn(call('apply_edit', path='main.py', old='print(1)', new='print(2)')),
            turn(call('finish', summary='Done.'))] + [turn()] * 3)

        async def reviewer(model, messages, timeout):
            return verdict(), {}
        job = ToolLoopJob(workspace, contract(runtime='python'), 'm', chat=chat, reviewer=reviewer)
        job.add_inputs([('incassi.csv', EXPORT.encode())])
        result = await job.run()
        edit = tool_results(chat.seen[3])[-1]
        self.assertEqual(edit['program_after_edit']['command'], 'python3 main.py build/in/incassi.csv')
        self.assertIn('2214,50', edit['program_after_edit']['stdout'])
        self.assertTrue(result['ok'], result.get('reason'))    # the rerun counts as a run on the person's file

    async def test_no_rerun_before_the_program_ever_ran(self):
        workspace = FileWorkspace()
        chat = Scripted([turn(call('write_file', path='main.py', content='print(1)\n')),
                         turn(call('apply_edit', path='main.py', old='print(1)', new='print(2)'))] + [turn()] * 3)
        job = ToolLoopJob(workspace, contract(runtime='python'), 'm', chat=chat, reviewer=None)
        await job.run()
        self.assertNotIn('program_after_edit', tool_results(chat.seen[2])[-1])


class FollowUpKeepsThePersonsFile(unittest.IsolatedAsyncioTestCase):
    async def test_a_correction_without_a_new_attachment_reuses_the_first_file(self):
        # Founder, 2026-10-24: "il totale è sbagliato" comes without the file again; the program must
        # still be checked on the export the person attached the first time.
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            inputs = workspace.root / 'build' / 'in'
            inputs.mkdir(parents=True)
            (inputs / 'estratto.csv').write_bytes(EXPORT.encode())
            outside = Path(directory) / 'secret.txt'
            outside.write_text('not for the job')
            os.symlink(outside, inputs / 'link.txt')                      # never followed
            job = ToolLoopJob(workspace, contract(runtime='python', continues=True), 'm', chat=Scripted([]))
            job.reuse_inputs()
            self.assertEqual([item['name'] for item in job.copied_inputs()], ['estratto.csv'])
            self.assertNotIn('not for the job', job.person_files_block())
            fresh = ToolLoopJob(workspace, contract(runtime='python'), 'm', chat=Scripted([]))
            fresh.reuse_inputs()                                           # a new project reuses nothing
            self.assertEqual(fresh.copied_inputs(), [])


class ACorrectionKeepsWhatWasRight(unittest.IsolatedAsyncioTestCase):
    """0.2.18 native round, 2026-10-24: the guest-list correction fixed the counts but its rewrite
    called people who said no "non risposto" and dropped the confirmed names; the review passed it.
    The host has the program's earlier output on the person's file: it shows what changed."""

    BEFORE = 'Tavolo 1: Confermati: Giulia, Paolo\nNon risposto: Martina\nBambini: 4\n'
    AFTER = 'Tavolo 1: 2 confermati\nNon risposto: Marco, Martina\nBambini: 4\n'

    async def test_the_earlier_output_is_shown_and_lost_lines_are_flagged_once(self):
        import developer_memory

        class Project(FileWorkspace):
            memory = developer_memory.render({'run': 'python3 main.py build/in/invitati.csv',
                                              'output': 'Tavolo 1: Confermati: Giulia, Paolo'})

            def read_memory(self):
                return self.memory

            def write_memory(self, text):
                self.memory = text

            async def run_command(self, argv, cancel_event=None, timeout=120, stdin=None, **kwargs):
                self.ran.append((list(argv), stdin))
                new = 'v2' in self.files.get('main.py', '')
                return {'ok': True, 'exit_code': 0, 'stdout': owner.AFTER if new else owner.BEFORE, 'stderr': ''}
        owner = self
        workspace = Project()
        workspace.files['main.py'] = 'print("v1")\n'
        chat = Scripted([
            turn(call('apply_edit', path='main.py', old='v1', new='v2')),
            turn(call('finish', summary='Fatto.')),
            turn(call('finish', summary='Fatto, le righe tolte erano volute.'))] + [turn()] * 3)

        async def reviewer(model, messages, timeout):
            return verdict(), {}
        job = ToolLoopJob(workspace, contract(runtime='python', continues=True,
                                              request='Voglio il numero dei confermati per tavolo.'),
                          'm', chat=chat, reviewer=reviewer)
        job.add_inputs([('invitati.csv', b'Nome,Tavolo,Risposta\nGiulia,1,si\n')])
        result = await job.run()
        # Before any change the host ran the earlier command, and Arc reads its output first.
        self.assertEqual(workspace.ran[0][0], ['python3', 'main.py', 'build/in/invitati.csv'])
        self.assertIn('Non risposto: Martina', chat.seen[0][1]['content'])
        # Each edit's rerun says which earlier lines are gone and which are new.
        change = tool_results(chat.seen[1])[-1]['program_after_edit']['compared_to_before']
        self.assertIn('Non risposto: Martina', change['removed'])
        self.assertIn('Non risposto: Marco, Martina', change['added'])
        self.assertNotIn('Bambini: 4', change['removed'] + change['added'])
        # The first finish is refused once with the lost lines; the same finish again is accepted.
        refused = tool_results(chat.seen[2])[-1]
        self.assertEqual(refused['stage'], 'output_changed')
        self.assertIn('Tavolo 1: Confermati: Giulia, Paolo', refused['removed'])
        self.assertTrue(result['ok'], result.get('reason'))

    async def test_an_earlier_shell_line_is_replayed_through_the_shell(self):
        # M1.20: the recorded run can be a shell line; split into words it would be refused.
        import developer_memory

        class Project(FileWorkspace):
            memory = developer_memory.render({'run': 'python3 main.py build/in/invitati.csv | head -20',
                                              'output': 'Tavolo 1: Confermati: Giulia, Paolo'})

            def read_memory(self):
                return self.memory

            def write_memory(self, text):
                self.memory = text

            async def run_shell(self, line, cancel_event=None, timeout=120, stdin=None):
                self.ran.append((['shell', line], stdin))
                return {'ok': True, 'exit_code': 0, 'stdout': 'Tavolo 1: Confermati: Giulia, Paolo\n', 'stderr': ''}
        workspace = Project()
        workspace.files['main.py'] = 'print("v1")\n'
        chat = Scripted([turn()] * 3)
        job = ToolLoopJob(workspace, contract(runtime='python', continues=True, request='Aggiungi i bambini.'),
                          'm', chat=chat, reviewer=None)
        job.add_inputs([('invitati.csv', b'Nome,Tavolo,Risposta\nGiulia,1,si\n')])
        await job.run()
        self.assertEqual(workspace.ran[0][0], ['shell', 'python3 main.py build/in/invitati.csv | head -20'])
        self.assertIn('Tavolo 1: Confermati: Giulia, Paolo', chat.seen[0][1]['content'])

    def test_a_reformat_that_loses_values_is_seen_word_by_word(self):
        # 0.2.19 native round, 2026-10-25: the person asked for "Tavolo 1: 4 confermati" with the names
        # below. Every earlier line changed format, so lines alone said "all removed, as asked"; Arc
        # finished again and the confirmed names were gone, replaced by the people who said no.
        before = ('Tavolo 1: Confermati: 4 (Giulia Bianchi, Paolo Colombo); Non risposto: 0 (-)\n'
                  'Tavolo 5: Confermati: 2 (Sara Romano, Pietro Longo); Non risposto: 1 (Martina Costa)\n'
                  'Bambini: 4\n')
        after = ('Tavolo 1: 4 confermati\n  - Federico Giordano\n'
                 'Tavolo 5: 2 confermati\n  - Andrea Bruno\n  - Martina Costa\n'
                 'Totale confermati: 6\nBambini: 4\n')
        job = ToolLoopJob(FileWorkspace(), contract(runtime='python', continues=True), 'm', chat=Scripted([]))
        job._previous_output = before
        change = job.output_change(after)
        self.assertEqual(change['gone'][:4], ['Giulia', 'Bianchi', 'Paolo', 'Colombo'])
        self.assertIn('risposto', change['gone'])
        self.assertNotIn('Martina', change['gone'])              # still printed
        self.assertNotIn('confermati', change['gone'])           # same word, other case
        self.assertIn('Federico', change['new'])
        self.assertIn('Totale', change['new'])
        self.assertEqual(job.output_change(before), {'removed': [], 'added': [], 'gone': [], 'new': []})

    async def test_a_new_project_has_no_earlier_output(self):
        workspace = FileWorkspace()
        chat = Scripted([turn(call('write_file', path='main.py', content='print(1)\n')),
                         turn(call('run_command', command='python3 main.py build/in/incassi.csv')),
                         turn(call('apply_edit', path='main.py', old='print(1)', new='print(2)'))] + [turn()] * 3)
        job = ToolLoopJob(workspace, contract(runtime='python'), 'm', chat=chat, reviewer=None)
        job.add_inputs([('incassi.csv', EXPORT.encode())])
        await job.run()
        self.assertNotIn('compared_to_before', tool_results(chat.seen[3])[-1]['program_after_edit'])


class BriefDescribesFilesByMeaning(unittest.TestCase):
    def test_rule_in_the_instruction(self):
        prompt = brief_mod.BRIEF_INSTRUCTION
        self.assertIn('by meaning', prompt)
        self.assertIn('never as exact', prompt)

    def test_attached_files_are_shown_to_the_brief_only_when_present(self):
        plain = brief_mod.brief_messages('Fammi un report dal mio estratto conto', 'python')
        self.assertNotIn('<attached_files', plain[1]['content'])
        shown = brief_mod.brief_messages('Fammi un report dal mio estratto conto', 'python',
                                         files=[('build/in/estratto.csv', 'Data;Importo\n01/09/2026;-12,50')])
        self.assertIn('<attached_files', shown[1]['content'])
        self.assertIn('Data;Importo', shown[1]['content'])

    def test_the_job_passes_the_attachments_to_the_brief(self):
        seen = {}

        async def briefer(model, request, runtime_name, timeout, **kwargs):
            seen.update(kwargs)
            return {'goal': 'Report.', 'requirements': ['Legge il file.'], 'interfaces': [], 'constraints': [],
                    'acceptance': [], 'open_questions': []}, {}
        cls = type('BriefJob', (ToolLoopJob,), {'brief_first': True})
        job = cls(FileWorkspace(), contract(), 'm', chat=Scripted([turn()] * 3), reviewer=None, briefer=briefer)
        job.add_inputs([('incassi.csv', EXPORT.encode())])
        asyncio.run(job.run())
        # The name only: the host's copy path became a reviewer requirement (repair run, 2026-10-24).
        self.assertEqual(seen['files'][0][0], 'incassi.csv')
        self.assertIn('Data;Incasso', seen['files'][0][1])


class RuntimeHandsTheAttachmentsToTheJob(unittest.IsolatedAsyncioTestCase):
    async def run_owned(self, body):
        import developer_runtime as runtime
        from test_developer_runtime import Boundaries

        async def exchange(method, route, headers, data, **kwargs):
            if method == 'GET' and route == '/api/v1/files/file-1/content':
                return 200, {}, EXPORT.encode()
            return 200, {}, b'{}'
        fixture = Boundaries()
        loop, turn_, workspace, job = fixture.job_fixture(exchange=AsyncMock(side_effect=exchange))
        job.add_inputs = Mock()
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DeveloperJob', return_value=job), \
                patch.object(runtime, 'upload', AsyncMock(return_value={'id': 'fixture-file'})):
            await runtime.run_owned(loop, {'model': 'fixture', **body}, turn_, workspace, Path(directory) / 'job.json', {})
        return job

    async def test_attachments_are_fetched_and_given_to_the_job(self):
        job = await self.run_owned({'files': [{'type': 'file', 'id': 'file-1', 'name': 'Incassi (settembre).csv'}]})
        job.add_inputs.assert_called_once_with([('Incassi_settembre.csv', EXPORT.encode())])

    async def test_no_attachments_no_call(self):
        job = await self.run_owned({})
        job.add_inputs.assert_not_called()


if __name__ == '__main__':
    unittest.main()

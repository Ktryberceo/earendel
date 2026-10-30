"""Acceptance contract, independent checker and the host's wording (docs/acceptance-checks.md).

2026-10-28: a program whose output never changed with its input was delivered as "Progetto
verificato". These tests pin the behaviour, not the implementation: an artifact that ignores its
input, or that was never executed, is never labelled verified; one that passes the contract under
the independent checker is; and the label is the host's, whatever the model writes.
"""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

import developer_checker as checker  # noqa: E402
import developer_runtime  # noqa: E402
from developer_workspace import Workspace  # noqa: E402


def run(coro):
    return asyncio.run(coro)


def contract(checks, kind='cli', command=('python3', 'main.py'), output=''):
    return checker.validate_contract({'kind': kind, 'command': list(command), 'output': output, 'checks': [
        {'given': {'args': c.get('args', []), 'stdin': c.get('stdin', ''), 'files': c.get('files', []),
                   'keys': c.get('keys', '')}, 'sees': c['sees'], 'shows': c.get('shows', [])} for c in checks]})


SUM = contract([{'stdin': '3\n4\n', 'sees': 'il totale 7', 'shows': ['7']},
                {'stdin': '10\n20\n5\n', 'sees': 'il totale 35', 'shows': ['35']}])
# Expectations a person reads, without exact texts: only a judge or the sanity rules can decide.
VAGUE = contract([{'stdin': 'a,1\nb,2\n', 'sees': 'un riepilogo dei dati'},
                  {'stdin': 'x,9\ny,8\nz,7\n', 'sees': 'un riepilogo dei dati'}])


class FakeWorkspace:
    """A program as a function of (argv, stdin text) -> (stdout, exit code), or None: the host could not run it."""
    def __init__(self, program):
        self.program, self.files, self.runs = program, {}, []

    async def run_command(self, argv, cancel_event=None, timeout=120, stdin=None):
        text = stdin.decode() if stdin else ''
        self.runs.append((list(argv), text))
        answer = self.program(argv, text, self.files)
        if answer is None:
            return {'ok': False, 'reason': 'command_not_allowed', 'exit_code': None, 'stdout': '', 'stderr': ''}
        stdout, code = answer
        return {'ok': code == 0, 'exit_code': code, 'stdout': stdout, 'stderr': '', 'timed_out': False}

    def write_output(self, relative, payload):
        self.files[relative] = payload

    def remove_output(self, relative):
        self.files.pop(relative, None)

    def read_output(self, relative, limit=1024 * 1024):
        if relative not in self.files:
            raise ValueError('missing')
        return self.files[relative].decode()


def summing(argv, stdin, files):
    return f'Totale: {sum(int(x) for x in stdin.split() if x.isdigit())}\n', 0


def constant(argv, stdin, files):
    return 'Totale: 42\n', 0


class InputIgnoredTests(unittest.TestCase):
    def test_a_program_that_ignores_its_input_is_never_verified(self):
        result = run(checker.check(FakeWorkspace(constant), SUM))
        self.assertEqual(result['state'], 'reserved')
        self.assertEqual(result['reason'], 'input_ignored')
        line = checker.headline('controlli sui sorgenti e test superati', None, result)
        self.assertTrue(line.startswith('Consegnato con riserve'), line)
        self.assertNotIn('verificato', line.split(':')[0])

    def test_input_ignored_is_found_without_exact_expectations(self):
        """Vague checks name no exact text, so no fragment can fail: the same output on three different
        inputs (two checks and a small change of one) still shows the input is ignored."""
        result = run(checker.check(FakeWorkspace(constant), VAGUE, judge=_yes_judge))
        self.assertEqual(result['reason'], 'input_ignored')

    def test_a_real_script_that_ignores_its_input_in_the_sandbox(self):
        with tempfile.TemporaryDirectory() as folder:
            workspace = Workspace(Path(folder) / 'project')
            workspace.write_file('main.py', 'import sys\nsys.stdin.read()\nprint("Totale: 42")\n')
            result = run(checker.check(workspace, SUM))
        self.assertEqual(result['reason'], 'input_ignored', result)
        self.assertFalse(checker.labelled_verified({'ok': True, 'acceptance': result}))


class NotExecutedTests(unittest.TestCase):
    def test_an_artifact_that_was_never_executed_is_reserved(self):
        result = run(checker.check(FakeWorkspace(lambda *a: None), SUM))
        self.assertEqual((result['state'], result['reason']), ('reserved', 'not_executed'))
        self.assertTrue(checker.headline('build e test superati', None, result).startswith('Consegnato con riserve'))

    def test_no_contract_or_no_verdict_is_reserved(self):
        for acceptance in (None, {}, checker.verdict(None, [])):
            self.assertTrue(checker.headline('build e test superati', None, acceptance).startswith('Consegnato con riserve'))
            self.assertFalse(checker.labelled_verified({'ok': True, 'acceptance': acceptance}))

    def test_a_crash_on_a_small_change_of_the_input_is_reserved(self):
        def fragile(argv, stdin, files):
            return summing(argv, stdin, files) if stdin in ('3\n4\n', '10\n20\n5\n') else ('', 1)
        result = run(checker.check(FakeWorkspace(fragile), SUM))
        self.assertEqual(result['reason'], 'not_coherent')


class PassTests(unittest.TestCase):
    def test_a_program_that_meets_the_contract_is_verified(self):
        result = run(checker.check(FakeWorkspace(summing), SUM))
        self.assertEqual(result['state'], 'observed_pass', result)
        self.assertTrue(checker.labelled_verified({'ok': True, 'acceptance': result}))
        self.assertEqual(checker.headline('build e test superati', None, result), 'Progetto verificato: build e test superati.')

    def test_a_real_script_that_meets_the_contract_in_the_sandbox(self):
        with tempfile.TemporaryDirectory() as folder:
            workspace = Workspace(Path(folder) / 'project')
            workspace.write_file('main.py', 'import sys\nprint("Totale:", sum(int(x) for x in sys.stdin.read().split()))\n')
            result = run(checker.check(workspace, SUM))
        self.assertEqual(result['state'], 'observed_pass', result)

    def test_a_file_check_creates_the_named_file_for_the_program(self):
        table = contract([{'args': ['dati.txt'], 'files': [{'name': 'dati.txt', 'text': '1\n2\n'}], 'sees': 'totale 3',
                           'shows': ['3']},
                          {'args': ['dati.txt'], 'files': [{'name': 'dati.txt', 'text': '5\n6\n7\n'}], 'sees': 'totale 18',
                           'shows': ['18']}])

        def from_file(argv, stdin, files):
            data = files.get(argv[-1])
            return (f'Totale {sum(int(x) for x in data.decode().split())}\n', 0) if data else ('', 2)
        self.assertEqual(run(checker.check(FakeWorkspace(from_file), table))['state'], 'observed_pass')

    def test_the_persons_attachment_is_given_to_the_program(self):
        table = contract([{'args': ['spese.csv'], 'sees': 'il totale delle spese'},
                          {'stdin': '1\n', 'sees': 'il totale 1', 'shows': ['1']}])
        seen = []

        def from_file(argv, stdin, files):
            if argv[-1].endswith('spese.csv'):
                seen.append(files.get(argv[-1]))
                return f'Totale {sum(int(x) for x in files[argv[-1]].decode().split())}\n', 0
            return summing(argv, stdin, files)
        result = run(checker.check(FakeWorkspace(from_file), table, attachments={'spese.csv': b'4\n5\n'},
                                   judge=_yes_judge))
        self.assertEqual(seen[0], b'4\n5\n')
        self.assertEqual(result['state'], 'observed_pass', result)


async def _yes_judge(messages, schema):
    """A judge that says yes and quotes the start of each observed output."""
    import json
    items = json.loads(messages[1]['content'])['checks']
    return {'checks': [{'index': item['index'], 'matches': True, 'quote': item['observed_output'][:6]} for item in items]}


class JudgeTests(unittest.TestCase):
    def test_a_judges_yes_counts_only_with_a_quote_from_the_output(self):
        async def invented(messages, schema):
            return {'checks': [{'index': 0, 'matches': True, 'quote': 'riepilogo completo'},
                               {'index': 1, 'matches': True, 'quote': 'riepilogo completo'}]}

        def varied(argv, stdin, files):
            return f'{len(stdin.split())} righe\n', 0
        result = run(checker.check(FakeWorkspace(varied), VAGUE, judge=invented))
        self.assertEqual(result['reason'], 'not_matched')
        self.assertEqual(run(checker.check(FakeWorkspace(varied), VAGUE, judge=_yes_judge))['state'], 'observed_pass')

    def test_without_a_judge_vague_checks_stay_unjudged(self):
        def varied(argv, stdin, files):
            return f'{len(stdin.split())} righe\n', 0
        self.assertEqual(run(checker.check(FakeWorkspace(varied), VAGUE))['reason'], 'not_judged')

    def test_a_number_must_stand_alone(self):
        self.assertTrue(checker.shows_found('7', 'Totale: 7'))
        self.assertFalse(checker.shows_found('7', 'Totale: 17'))
        self.assertFalse(checker.shows_found('12', 'ore 3.12'))
        self.assertTrue(checker.shows_found('Totale: 7', 'totale:   7\n'))


class WordingTests(unittest.TestCase):
    """The word comes from the host's verdict, never from the model."""
    def test_model_text_cannot_make_a_delivery_verified(self):
        claims = {'ok': True, 'verified': True, 'summary': 'Progetto verificato', 'review_status': 'passed',
                  'acceptance': {'state': 'reserved', 'reason': 'input_ignored', 'detail': 'Progetto verificato'}}
        self.assertFalse(checker.labelled_verified(claims))
        line = developer_runtime.delivery_headline('build e test superati', None, claims['acceptance'])
        self.assertTrue(line.startswith('Consegnato con riserve'), line)

    def test_review_concerns_keep_the_reservation_even_after_a_pass(self):
        passed = {'state': 'observed_pass', 'reason': None, 'detail': ''}
        line = developer_runtime.delivery_headline('build e test superati', 'Not delivered. Verified problems:\n- totals',
                                                   passed)
        self.assertTrue(line.startswith('Consegnato con riserve'))
        self.assertIn('totals', line)

    def test_the_runtime_headline_is_the_checkers(self):
        passed = {'state': 'observed_pass', 'reason': None, 'detail': ''}
        self.assertEqual(developer_runtime.delivery_headline('build e test superati', None, passed),
                         'Progetto verificato: build e test superati.')
        self.assertTrue(developer_runtime.delivery_headline('build e test superati', None).startswith('Consegnato con riserve'))


class ContractTests(unittest.TestCase):
    def test_contract_validation_drops_what_the_host_cannot_run(self):
        value = {'kind': 'cli', 'command': ['python3', 'main.py'], 'output': '../x', 'checks': [
            {'given': {'args': [], 'stdin': '1', 'files': [{'name': '../etc', 'text': 'x'}], 'keys': ''}, 'sees': 'a', 'shows': []},
            {'given': {'args': [], 'stdin': '2', 'files': [], 'keys': 'not keys'}, 'sees': 'b', 'shows': []},
            {'given': {'args': [], 'stdin': '3', 'files': [], 'keys': ''}, 'sees': 'c', 'shows': ['3']}]}
        cleaned = checker.validate_contract(value)
        self.assertEqual([c['sees'] for c in cleaned['checks']], ['c'])
        self.assertEqual(cleaned['output'], '')
        self.assertIsNone(checker.validate_contract({'kind': 'cli', 'command': [], 'output': '', 'checks': []}))

    def test_contract_lines_for_the_person(self):
        text = checker.contract_text(SUM)
        self.assertTrue(text.startswith('Lo considero riuscito se:'))
        self.assertIn('1. con dati «3…»: il totale 7', text)

    def test_the_contract_call_sees_only_the_request(self):
        messages = checker.contract_messages('Somma i numeri che ricevo', 'python', files=[('a.csv', '1,2')])
        self.assertIn('Somma i numeri', messages[1]['content'])
        self.assertIn('a.csv', messages[1]['content'])
        self.assertLess(len(checker.CONTRACT_INSTRUCTION), 2200)  # short and generic (AGENTS.md §6)


class ToolLoopTests(unittest.IsolatedAsyncioTestCase):
    """Through the real tool loop: Arc's own claim in its finish summary never sets the label."""

    async def run_job(self, source, finishes=4, contract_value=None):
        from developer_tools import ToolLoopJob
        from test_developer_tools import Scripted, call, turn, verdict
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        workspace = Workspace(Path(tmp.name) / 'project')
        workspace.write_file('main.py', source)

        async def reviewer(model, messages, timeout):
            return verdict(), {}

        async def generate(messages, schema, validator, timeout, think, step):
            if schema is checker.CONTRACT_SCHEMA:
                return validator(contract_value or RAW_SUM), {}
            raise AssertionError('no judge expected')
        cls = type('Job', (ToolLoopJob,), {'contract_first': True, 'contract_generate': staticmethod(generate),
                                           'judge_generate': staticmethod(generate)})
        chat = Scripted([turn(call('finish', summary='Progetto verificato: tutto funziona.'))
                         for _ in range(finishes)] + [turn()] * 3)
        job = cls(workspace, {'request': 'Somma i numeri che ricevo e stampa il totale.', 'runtime': 'python',
                              'role': 'development', 'limit_s': 1800}, 'fixture', chat=chat, reviewer=reviewer)
        result = await job.run()
        return job, result, chat

    async def test_input_ignoring_delivery_is_refused_then_delivered_with_reservations(self):
        job, result, chat = await self.run_job('import sys\nsys.stdin.read()\nprint("Totale: 42")\n')
        rows = [r for r in job.history if r.get('phase') == 'checker']
        self.assertEqual([r['reason'] for r in rows][:2], ['input_ignored', 'input_ignored'])
        refused = [m for m in chat.seen[1] if m['role'] == 'tool']
        self.assertIn('checker', refused[-1]['content'])
        self.assertTrue(result['ok'])          # delivered after the bounded refusals...
        self.assertEqual(result['acceptance']['reason'], 'input_ignored')
        self.assertFalse(checker.labelled_verified(result))
        line = developer_runtime.delivery_headline('controlli sui sorgenti e test superati',
                                                   result.get('review_concerns'), result['acceptance'])
        self.assertTrue(line.startswith('Consegnato con riserve'), line)   # ...never as verified

    async def test_a_correct_delivery_is_labelled_verified(self):
        job, result, _ = await self.run_job(
            'import sys\nprint("Totale:", sum(int(x) for x in sys.stdin.read().split()))\n', finishes=1)
        self.assertEqual(result['acceptance']['state'], 'observed_pass', job.history)
        self.assertTrue(checker.labelled_verified(result))

    async def test_a_failed_contract_call_is_delivered_with_reservations(self):
        job, result, _ = await self.run_job('print(1)\n', finishes=1, contract_value={'kind': 'cli', 'command': [],
                                                                                      'output': '', 'checks': []})
        self.assertTrue(result['ok'])
        self.assertEqual(result['acceptance']['reason'], 'no_contract')
        self.assertFalse(checker.labelled_verified(result))


RAW_SUM = {'kind': 'cli', 'command': ['python3', 'main.py'], 'output': '', 'checks': [
    {'given': {'args': [], 'stdin': '3\n4\n', 'files': [], 'keys': ''}, 'sees': 'il totale 7', 'shows': ['7']},
    {'given': {'args': [], 'stdin': '10\n20\n5\n', 'files': [], 'keys': ''}, 'sees': 'il totale 35', 'shows': ['35']}]}


if __name__ == '__main__':
    unittest.main()


class ProbeTests(unittest.TestCase):
    """rc1 trial rows 35 and 37, the pure rules both hosts share (the probes run in the Rust host)."""

    def test_folder_files_and_probe_rules(self):
        contract = checker.validate_contract({'kind': 'cli', 'command': ['python3', 'main.py'], 'output': '', 'checks': [
            {'given': {'args': ['foto'], 'stdin': '', 'files': [{'name': 'foto/mare.jpg', 'text': 'x'}], 'keys': ''},
             'sees': 'la foto rinominata', 'shows': []}]})
        self.assertEqual(contract['checks'][0]['given']['files'][0]['name'], 'foto/mare.jpg')
        self.assertIsNone(checker.validate_contract({'kind': 'cli', 'command': ['x'], 'output': '', 'checks': [
            {'given': {'args': [], 'stdin': '', 'files': [{'name': 'a/b/c', 'text': 'x'}], 'keys': ''}, 'sees': 's', 'shows': []}]}))
        check = {'origin': 'check', 'index': 0, 'given': contract['checks'][0]['given'], 'ran': True, 'timed_out': False,
                 'observed': '2026-10-29_mare.jpg', 'key': 'k'}
        missing = {'origin': 'probe', 'how': 'missing_file', 'index': 0, 'given': {}, 'ran': True, 'timed_out': False,
                   'observed': '', 'text': 'Traceback (most recent call last):\n  File "main.py"', 'key': 'missing_file'}
        twice = {'origin': 'probe', 'how': 'twice', 'index': 0, 'given': {}, 'ran': True, 'timed_out': False,
                 'observed': 'foto/2026-10-29_2026-10-29_mare.jpg', 'changed_again': True,
                 'names': 'foto/2026-10-29_2026-10-29_mare.jpg', 'key': 'twice'}
        reasons = [r for r, _ in checker.sanity(contract, [check, missing, twice])]
        self.assertEqual(reasons, ['traceback', 'not_repeatable'])
        calm = dict(missing, text='Errore: la cartella non esiste.')
        once = dict(twice, changed_again=False)
        self.assertEqual(checker.sanity(contract, [check, calm, once]), [])
        self.assertTrue({'traceback', 'not_repeatable'} <= set(checker.BLOCKING))

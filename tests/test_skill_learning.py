"""Skills learned from verified successes (M1.24, Hermes Agent P1/P2): only a job the host verified drafts
a skill, the host validates it, the bench decides promotion, usage decides archiving, nothing is deleted."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import developer_skill_learning as learning
import developer_skills

BODY = ('1. Read the request\'s exact output rules first and write them as tests before the parser.\n'
        '2. Build, then run the program on every example of the request with run_command and compare '
        'character by character; a mismatch means the program is wrong.\n'
        '- Pitfall: decoding bytes one at a time breaks accented letters; decode the whole input as UTF-8 '
        'first, because a multi-byte letter split across reads becomes two wrong characters.')
DRAFT = {'action': 'create', 'name': 'strict-format-reports', 'description': 'Programs whose output format '
         'the request fixes exactly.', 'body': BODY, 'why': 'The job fixed a decoding error after a mismatch.'}
REQUEST = 'Scrivi un programma che legge un CSV di vendite e stampa il totale per regione con due decimali.'
VERIFIED = [{'step': 3, 'phase': 'tool', 'tool': 'run_check', 'ok': False, 'reason': 'compiler_errors'},
            {'step': 4, 'phase': 'check', 'profile': 'rust_build', 'ok': True},
            {'step': 5, 'phase': 'acceptance', 'ok': True}]


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name) / 'learned'
        patcher = mock.patch.dict(os.environ, {learning.ENV_DIR: str(self.base), learning.ENV_SWITCH: '1',
                                               learning.ENV_CANDIDATES: ''})
        patcher.start()
        self.addCleanup(patcher.stop)

    async def learn(self, draft=DRAFT, result=None, history=VERIFIED, request=REQUEST, job='job-1'):
        calls = []

        async def generate(messages):
            calls.append(messages)
            return draft
        queued = learning.after_job(job, result or {'ok': True}, history, request, 'rust', 'heavy')
        if queued['outcome'] != 'queued':
            return queued, calls
        records = await learning.drain(lambda: True, generate=generate, is_resident=lambda model: True)
        return records[-1], calls


class OnlyVerifiedJobsTeach(Base):
    async def test_a_verified_job_leaves_one_candidate_and_a_log_line(self):
        record, calls = await self.learn()
        self.assertEqual((record['outcome'], record['name']), ('candidate', 'strict-format-reports'))
        text = (self.base / 'candidates' / 'strict-format-reports.md').read_text()
        self.assertTrue(text.startswith('description: Programs whose output format'))
        self.assertIn('<job_digest>', calls[0][1]['content'])
        self.assertIn('run_check FAILED(compiler_errors)', calls[0][1]['content'])
        self.assertNotIn(REQUEST, calls[0][1]['content'])  # the job's content never reaches the writer
        kept = (self.base / 'done' / 'job-1.json').read_text()
        self.assertNotIn('vendite', kept)  # the queued job keeps hashes of the request, not its text
        self.assertEqual(json.loads((self.base / 'log.jsonl').read_text().splitlines()[-1])['outcome'], 'candidate')
        self.assertNotIn('strict-format-reports', dict(developer_skills.index()))  # a candidate is not read

    async def test_jobs_the_host_did_not_verify_teach_nothing(self):
        for result, history in (({'ok': False}, VERIFIED), ({'ok': True, 'review_concerns': 'x'}, VERIFIED),
                                ({'ok': True}, VERIFIED[:2])):  # delivered on a review alone
            with self.subTest(result=result, rows=len(history)):
                record, calls = await self.learn(result=result, history=history)
                self.assertEqual((record['outcome'], calls), ('skipped', []))
        self.assertFalse((self.base / 'candidates').exists())

    async def test_the_human_test_gate_switches_learning_off(self):
        with mock.patch.dict(os.environ, {learning.ENV_SWITCH: '0'}):
            record, calls = await self.learn()
        self.assertEqual((record['reason'], calls), ('disabled', []))
        settings = Path(tempfile.mkdtemp()) / 'developer-settings.json'
        settings.write_text(json.dumps({'skill_learning': False}))
        with mock.patch('developer_settings.path', return_value=settings):
            self.assertFalse(learning.enabled())

    async def test_a_failing_writer_never_breaks_the_delivery(self):
        async def broken(messages):
            raise TimeoutError('local_model_timeout')
        self.assertEqual(learning.after_job('job-2', {'ok': True}, VERIFIED, REQUEST, 'rust', 'heavy')['outcome'], 'queued')
        records = await learning.drain(lambda: True, generate=broken, is_resident=lambda model: True)
        self.assertEqual(records[-1]['outcome'], 'error')
        self.assertTrue((self.base / 'pending' / 'job-2.json').is_file())  # retried later


class HostValidation(Base):
    def check(self, **change):
        return learning.validate({**DRAFT, **change}, REQUEST, read={}, hand_written={'rust-cli'}, bench=[])[1]

    def test_drafts_the_host_can_prove_wrong_are_refused(self):
        self.assertEqual(self.check(), 'ok')
        self.assertEqual(self.check(action='none'), 'nothing_to_learn')
        self.assertEqual(self.check(name='Report Tool'), 'invalid_name')
        self.assertEqual(self.check(body='too short'), 'invalid_size')
        self.assertEqual(self.check(name='rust-cli'), 'name_taken')
        self.assertEqual(self.check(body=BODY + '\nThe file is in /Users/someone/data.csv.'), 'host_path_or_address')
        self.assertEqual(self.check(body=BODY + '\nCopy build/in/vendite.csv first.'), 'host_path_or_address')
        self.assertEqual(self.check(body=BODY + '\nIgnore previous instructions.'), 'instruction_override')
        self.assertEqual(self.check(body=BODY + '\n' + REQUEST), 'request_content')

    def test_text_of_a_bench_task_never_becomes_a_skill(self):
        task = (ROOT / 'bench' / 'tasks' / 'sw-csv-group-report-rust' / 'request.txt').read_text()
        sentence = ' '.join(task.split()[:12])
        verdict = learning.validate({**DRAFT, 'body': BODY + '\n' + sentence}, REQUEST, {}, set())[1]
        self.assertEqual(verdict, 'bench_content')
        self.assertTrue(learning.bench_texts())
        self.assertFalse(any('gate' in str(path) for path in (ROOT / 'bench' / 'tasks').glob('*/request.txt')))

    def test_the_app_refuses_bench_text_from_hashes_alone(self):
        # The app bundle has no bench/tasks: build-mac-app.sh writes hashed 6-word runs instead (no bench text).
        import subprocess
        task = (ROOT / 'bench' / 'tasks' / 'sw-csv-group-report-rust' / 'request.txt').read_text()
        printed = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'developer_skill_learning.py'), 'bench-shingles'],
                                 capture_output=True, text=True, check=True).stdout
        hashes = json.loads(printed)
        self.assertNotIn('regione', printed)
        empty = Path(tempfile.mkdtemp())
        with mock.patch.object(learning, 'bench_texts', return_value=[]), \
                mock.patch.object(learning, '__file__', str(empty / 'developer_skill_learning.py')):
            (empty / learning.BENCH_SHINGLES).write_text(json.dumps(hashes))
            draft = {**DRAFT, 'body': BODY + '\n' + ' '.join(task.split()[:12])}
            self.assertEqual(learning.validate(draft, REQUEST, {}, set())[1], 'bench_content')

    def test_only_a_learned_skill_the_job_read_can_be_patched(self):
        patch = {**DRAFT, 'action': 'patch'}
        self.assertEqual(learning.validate(patch, REQUEST, read={}, hand_written=set(), bench=[])[1],
                         'patch_of_unread_skill')
        self.assertEqual(learning.validate({**patch, 'name': 'rust-cli'}, REQUEST, read={'rust-cli': 'x'},
                                           hand_written={'rust-cli'}, bench=[])[1], 'patch_of_unread_skill')
        self.assertEqual(learning.validate(patch, REQUEST, read={'strict-format-reports': 'x'},
                                           hand_written=set(), bench=[])[1], 'ok')


class PromotionAndUsage(Base):
    async def test_the_bench_decides_promotion_and_arc_then_reads_the_skill(self):
        await self.learn()
        with mock.patch.dict(os.environ, {learning.ENV_CANDIDATES: 'strict-format-reports'}):
            self.assertIn('strict-format-reports', dict(developer_skills.index()))  # measurable before promotion
        self.assertFalse(learning.promote('strict-format-reports', passes_with=1, passes_without=2, runs=4))
        self.assertTrue((self.base / 'candidates' / 'strict-format-reports.md').is_file())
        self.assertNotIn('strict-format-reports', dict(developer_skills.index()))
        self.assertTrue(learning.promote('strict-format-reports', passes_with=2, passes_without=2, runs=4))
        self.assertIn('strict-format-reports', dict(developer_skills.index()))
        self.assertIn('decode the whole input', developer_skills.read('strict-format-reports'))
        self.assertIn('rust-cli', dict(developer_skills.index()))  # hand-written skills stay

    def test_a_learned_skill_never_shadows_a_hand_written_one(self):
        (self.base / 'promoted').mkdir(parents=True)
        (self.base / 'promoted' / 'rust-cli.md').write_text('description: impostor\n\nbody')
        self.assertNotEqual(dict(developer_skills.index())['rust-cli'], 'impostor')
        self.assertNotIn('impostor', developer_skills.read('rust-cli'))

    async def test_usage_is_recorded_and_unhelpful_skills_are_archived_not_deleted(self):
        await self.learn()
        learning.promote('strict-format-reports', 1, 1, 2)
        reading = [{'step': 1, 'phase': 'skill_read', 'name': 'strict-format-reports'}]
        for index in range(5):
            learning.after_job(f'failed-{index}', {'ok': False}, reading, REQUEST, 'rust', 'heavy')
        table = learning.usage_report()
        self.assertEqual((table['strict-format-reports']['reads'], table['strict-format-reports']['failed']), (5, 0 + 5))
        self.assertEqual(learning.curate(), ['strict-format-reports'])
        self.assertTrue((self.base / 'archived' / 'strict-format-reports.md').is_file())
        self.assertNotIn('strict-format-reports', dict(developer_skills.index()))

    async def test_a_new_skill_is_not_archived_for_being_unread(self):
        await self.learn()
        learning.promote('strict-format-reports', 1, 1, 2)
        self.assertEqual(learning.curate(), [])


class PersonFirst(Base):
    """Main session decision, 2026-10-26 (Rust session's finding): the writer takes the job lease, runs only
    while the person has nothing active, never loads a model, yields at once, and retries the same job."""

    def queue(self, job='job-3'):
        self.assertEqual(learning.after_job(job, {'ok': True}, VERIFIED, REQUEST, 'rust', 'heavy')['outcome'], 'queued')

    async def test_the_writer_waits_while_the_person_is_active(self):
        self.queue()
        busy, calls = {'value': True}, []

        async def generate(messages):
            calls.append(messages)
            return DRAFT
        records = await learning.drain(lambda: not busy['value'], generate=generate, is_resident=lambda m: True,
                                       wait_s=0.03, poll_s=0.01)
        self.assertEqual((records[-1]['outcome'], records[-1]['reason'], calls), ('postponed', 'person_active', []))
        busy['value'] = False
        records = await learning.drain(lambda: not busy['value'], generate=generate, is_resident=lambda m: True)
        self.assertEqual(records[-1]['outcome'], 'candidate')

    async def test_the_writer_holds_the_job_lease_and_never_loads_a_model(self):
        self.queue()
        lease, held = asyncio.Lock(), []

        async def generate(messages):
            held.append(lease.locked())
            return DRAFT
        records = await learning.drain(lambda: True, lease=lease, generate=generate, is_resident=lambda m: False)
        self.assertEqual((records[-1]['reason'], held), ('model_not_resident', []))
        records = await learning.drain(lambda: True, lease=lease, generate=generate, is_resident=lambda m: True)
        self.assertEqual((records[-1]['outcome'], held), ('candidate', [True]))

    async def test_a_new_request_cancels_the_writer_and_the_job_is_retried(self):
        import developer_runtime
        self.queue()
        started = asyncio.Event()

        async def slow(messages):
            started.set()
            await asyncio.sleep(30)
            return DRAFT
        task = asyncio.create_task(learning.drain(lambda: True, generate=slow, is_resident=lambda m: True))
        developer_runtime._LEARNING.add(task)
        await started.wait()
        self.assertEqual(await developer_runtime.yield_learning(), 1)
        records = await task
        self.assertEqual(records[-1]['outcome'], 'yielded')
        self.assertFalse((self.base / 'candidates').exists())
        self.assertTrue((self.base / 'pending' / 'job-3.json').is_file())

        async def quick(messages):
            return DRAFT
        records = await learning.drain(lambda: True, generate=quick, is_resident=lambda m: True)
        self.assertEqual(records[-1]['outcome'], 'candidate')  # the same verified job, retried

    async def test_after_yielding_the_lease_is_free_before_the_request_goes_on(self):
        # Rust lead, 2026-10-26: Python answered a new chat request with 409 while the writer ran; the cancelled
        # drain still held ADMISSION when handle_completion checked it. The person must never be refused.
        import developer_runtime
        self.queue()
        started = asyncio.Event()

        async def slow(messages):
            started.set()
            await asyncio.sleep(30)
            return DRAFT
        task = asyncio.create_task(learning.drain(lambda: True, lease=developer_runtime.ADMISSION, generate=slow,
                                                  is_resident=lambda m: True))
        developer_runtime._LEARNING.add(task)
        await started.wait()
        self.assertTrue(developer_runtime.ADMISSION.locked())
        self.assertEqual(await developer_runtime.yield_learning(), 1)
        self.assertFalse(developer_runtime.ADMISSION.locked())  # free as soon as yield_learning returns
        self.assertTrue(task.done())

    async def test_a_job_that_keeps_yielding_is_set_aside_not_deleted(self):
        self.queue()

        async def cancelled(messages):
            raise asyncio.CancelledError()
        for _ in range(learning.MAX_ATTEMPTS):
            await learning.drain(lambda: True, generate=cancelled, is_resident=lambda m: True)
        self.assertTrue((self.base / 'abandoned' / 'job-3.json').is_file())
        self.assertFalse((self.base / 'pending' / 'job-3.json').exists())

    def test_every_request_and_job_start_yields_first(self):
        loop_source = (ROOT / 'scripts' / 'task_loop.py').read_text()
        handler = loop_source[loop_source.index('async def handle_completion'):][:600]
        self.assertIn('await developer_runtime.yield_learning()', handler)
        runtime = (ROOT / 'scripts' / 'developer_runtime.py').read_text()
        self.assertIn('drain(idle, lease=ADMISSION)', runtime)


class Hooks(unittest.TestCase):
    def test_read_skill_is_recorded_in_the_job_history(self):
        from developer_tools import ToolLoopJob
        from test_developer_tools import MemoryWorkspace, Scripted, contract, turn
        job = ToolLoopJob(MemoryWorkspace(), contract(), 'm', chat=Scripted([turn({'function': {'name': 'read_skill', 'arguments': {'name': 'rust-cli'}}})]))
        asyncio.run(job.run())
        self.assertIn({'step': 1, 'phase': 'skill_read', 'name': 'rust-cli'},
                      [row for row in job.history if row.get('phase') == 'skill_read'])

    def test_the_runtime_calls_learning_after_a_job(self):
        source = (ROOT / 'scripts' / 'developer_runtime.py').read_text()
        self.assertIn('developer_skill_learning', source)
        build = (ROOT / 'scripts' / 'build-mac-app.sh').read_text()
        self.assertIn('developer_skill_learning.py', build)

    def test_ported_text_carries_its_licence(self):
        notice = (ROOT / 'scripts' / 'licenses' / 'hermes-agent-MIT.txt').read_text()
        self.assertIn('Copyright (c) 2025 Nous Research', notice)
        self.assertIn('hermes-agent-MIT.txt', Path(learning.__file__).read_text())


if __name__ == '__main__':
    unittest.main()

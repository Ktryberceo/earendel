"""Arc Bench runner (bench/run.py), report (bench/report.py) and the u05 L3 verifier."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


run = load('bench_run', ROOT / 'bench' / 'run.py')
report = load('bench_report', ROOT / 'bench' / 'report.py')
U05 = ROOT / 'bench' / 'tasks' / 'u05-python-mlp-circle'

PASS = {'verdict': 'pass', 'summary': 'all good', 'seconds': 1.0}
FAIL = {'verdict': 'fail', 'summary': 'reported 2 colours on a 4-colour screen', 'seconds': 1.0}


class Classify(unittest.TestCase):
    def test_finished_job_and_verifier_pass_is_a_pass(self):
        outcome, notes, flags = run.classify({'ok': True}, PASS, [])
        self.assertEqual(outcome, 'pass')
        self.assertIn('all good', notes)
        self.assertEqual(flags, {})

    def test_accepted_job_rejected_by_verifier_is_a_fail_and_a_review_false_accept(self):
        outcome, notes, flags = run.classify({'ok': True}, FAIL, [])
        self.assertEqual(outcome, 'fail')
        self.assertIn('2 colours', notes)
        self.assertTrue(flags['review_false_accept'])

    def test_engine_reason_is_an_error_with_the_server_log_text(self):
        line = 'panic: cache: offset 7049 exceeds 7048 stored keys'
        outcome, notes, _ = run.classify({'ok': False, 'reason': 'local_model_failed'}, None, [line])
        self.assertEqual(outcome, 'error')
        self.assertIn(line, notes)

    def test_timeout_with_engine_panic_is_an_error_without_it_a_fail(self):
        job = {'ok': False, 'reason': 'local_model_timeout'}
        self.assertEqual(run.classify(job, None, ['panic: mlx: [METAL] Impacting Interactivity'])[0], 'error')
        self.assertEqual(run.classify(job, None, [])[0], 'fail')

    def test_failed_job_stays_a_fail_even_when_the_verifier_would_pass(self):
        outcome, notes, flags = run.classify({'ok': False, 'reason': 'correction_limit'}, PASS, [])
        self.assertEqual(outcome, 'fail')
        self.assertIn('PASS', notes)
        self.assertNotIn('review_false_reject', flags)
        _, _, flags = run.classify({'ok': False, 'reason': 'review_concern'}, PASS, [])
        self.assertTrue(flags['review_false_reject'])

    def test_verifier_error_is_never_blamed_on_the_model(self):
        broken = {'verdict': 'error', 'summary': 'verifier error (exit 2): swiftc missing', 'seconds': 0}
        self.assertEqual(run.classify({'ok': True}, broken, [])[0], 'error')
        self.assertEqual(run.classify({'ok': False, 'reason': 'turn_limit'}, broken, [])[0], 'error')


class Verifier(unittest.TestCase):
    def verdict(self, body):
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / 'verify.py'
            script.write_text(textwrap.dedent(body))
            return run.run_verifier(script, Path(directory), Path(directory) / 'keep', timeout=20)

    def test_contract(self):
        self.assertEqual(self.verdict("print('PASS: fine')")['verdict'], 'pass')
        failed = self.verdict("import sys\nprint('FAIL: one'); print('FAIL: two'); sys.exit(1)")
        self.assertEqual((failed['verdict'], failed['summary']), ('fail', 'one; two'))
        self.assertEqual(self.verdict("raise RuntimeError('screen capture denied')")['verdict'], 'error')
        self.assertEqual(self.verdict("print('looks ok')")['verdict'], 'error')
        self.assertIn('screen capture denied', self.verdict("raise RuntimeError('screen capture denied')")['summary'])

    def test_timeout_is_an_error(self):
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / 'verify.py'
            script.write_text('import time\ntime.sleep(5)\n')
            result = run.run_verifier(script, Path(directory), Path(directory) / 'keep', timeout=1)
        self.assertEqual(result['verdict'], 'error')
        self.assertIn('timeout', result['summary'])


class RunTask(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        base = Path(self.directory.name)
        self.out, self.results = base / 'output', base / 'results.jsonl'
        task_dir = base / 'tasks' / 'x-demo'
        task_dir.mkdir(parents=True)
        (task_dir / 'request.txt').write_text('Scrivi un progetto Python.')
        (task_dir / 'verify.py').write_text('')
        self.task = {'id': 'x-demo', 'domain': 'software', 'difficulty': 2, 'kind': 'hidden', 'dir': task_dir}
        self.seen = {}

    def run_task(self, job, verifier=PASS, engine=()):
        async def job_runner(task, request, model, loop, project, evidence, log):
            self.seen.update(request=request, model=model, loop=loop, project=project)
            if isinstance(job, Exception):
                raise job
            project.mkdir()
            (project / 'main.py').write_text('print(1)\n')
            return dict(job)

        def verifier_runner(path, project, keep):
            self.seen['verified'] = project
            return verifier
        return run.run_task(self.task, model='m:1', loop='tool', git='abc12345', digest='d1', offline=True,
                            out_root=self.out, results=self.results, job_runner=job_runner,
                            verifier_runner=verifier_runner, engine_offset=lambda: 0,
                            engine_errors=lambda offset: list(engine), today='2026-10-18', echo=lambda text: None)

    def test_pass_appends_one_schema_line_and_keeps_evidence(self):
        line = self.run_task({'ok': True, 'turns': 7, 'review_model': 'heavy', 'history': [{'phase': 'turn'}]})
        rows = [json.loads(text) for text in self.results.read_text().splitlines()]
        self.assertEqual(rows, [line])
        for key in ('date', 'git', 'task', 'model', 'loop', 'outcome', 'minutes', 'rounds', 'evidence', 'notes'):
            self.assertIn(key, line)
        self.assertEqual((line['outcome'], line['rounds'], line['domain'], line['difficulty']), ('pass', 7, 'software', 2))
        self.assertEqual((line['runner'], line['offline'], line['review_model']), (run.RUNNER, True, 'heavy'))
        evidence = Path(line['evidence'])
        self.assertEqual(evidence.name, 'x-demo-m_1-tool')
        for name in ('run.json', 'job.json', 'history.json', 'progress.log'):
            self.assertTrue((evidence / name).is_file(), name)
        self.assertEqual(self.seen['request'], 'Scrivi un progetto Python.')
        self.assertEqual(self.seen['verified'], evidence / 'project')

    def test_row_names_the_model_and_the_level_that_ran(self):
        # The engine's applied level (earendel_core::thinking), not the one asked for (2026-11-29).
        ran = {'model': 'Qwen3.6 35B-A3B', 'level': 'acceso', 'tokens': None, 'effort': None}
        line = self.run_task({'ok': True, 'turns': 2, 'reasoning': ran, 'history': [{'phase': 'turn'}]})
        self.assertEqual(line['reasoning'], ran)
        line = self.run_task({'ok': True, 'turns': 2, 'history': [{'phase': 'turn'}]})
        self.assertIsNone(line['reasoning'], 'not said by the engine: null, never guessed')

    def test_row_records_the_delivery_label_and_the_acceptance_state(self):
        observed = {'state': 'observed_pass', 'reason': None, 'detail': 'ran 3 cases', 'cases': [1, 2, 3]}
        line = self.run_task({'ok': True, 'acceptance': observed})
        self.assertIs(line['labelled_verified'], True)
        self.assertEqual(line['acceptance'], {'state': 'observed_pass', 'reason': None})   # no detail, no cases
        line = self.run_task({'ok': True, 'acceptance': observed, 'review_concerns': ['output ignores input']})
        self.assertIs(line['labelled_verified'], False)
        line = self.run_task({'ok': True, 'acceptance': {'state': 'reserved', 'reason': 'no_contract', 'detail': ''}})
        self.assertEqual((line['labelled_verified'], line['acceptance']), (False, {'state': 'reserved', 'reason': 'no_contract'}))
        line = self.run_task({'ok': True})
        self.assertEqual((line['labelled_verified'], line['acceptance']), (False, None))
        line = self.run_task(run.HarnessError('workspace admission failed'))
        self.assertIs(line['labelled_verified'], False)

    def test_summary_counts_false_accepts_of_the_runs(self):
        lines = [{'outcome': 'fail', 'labelled_verified': True, 'verifier': FAIL},
                 {'outcome': 'pass', 'labelled_verified': True, 'verifier': PASS},
                 {'outcome': 'fail', 'labelled_verified': False, 'verifier': FAIL}]
        summary = run.summary(lines)
        self.assertEqual(summary['outcomes'], {'pass': 1, 'fail': 2, 'error': 0})
        self.assertEqual((summary['labelled_verified'], summary['false_accepts'], summary['false_accept_rate']),
                         (2, 1, 0.5))
        self.assertIsNone(run.summary([{'outcome': 'fail', 'labelled_verified': False, 'verifier': FAIL}])['false_accept_rate'])

    def test_a_second_run_never_overwrites_evidence(self):
        first = self.run_task({'ok': True})
        second = self.run_task({'ok': True})
        self.assertNotEqual(first['evidence'], second['evidence'])
        self.assertTrue(second['evidence'].endswith('-2'))
        self.assertEqual(len(self.results.read_text().splitlines()), 2)

    def test_harness_exception_is_recorded_as_error_without_verifier(self):
        line = self.run_task(run.HarnessError('workspace admission failed: sandbox_probe_failed'))
        self.assertEqual(line['outcome'], 'error')
        self.assertIn('sandbox_probe_failed', line['notes'])
        self.assertNotIn('verified', self.seen)

    def test_unexpected_exception_is_recorded_not_raised(self):
        line = self.run_task(KeyError('history'))
        self.assertEqual(line['outcome'], 'error')
        self.assertIn('KeyError', line['notes'])

    def test_engine_lines_are_kept_as_evidence(self):
        line = self.run_task({'ok': False, 'reason': 'local_model_failed'}, engine=['panic: boom'])
        self.assertEqual(line['outcome'], 'error')
        self.assertTrue((Path(line['evidence']) / 'engine-errors.json').is_file())


class Selection(unittest.TestCase):
    def test_tasks_and_verifiers(self):
        tasks = {task['id']: task for task in run.load_tasks('all')}
        self.assertIn('u05-python-mlp-circle', tasks)
        self.assertIsNone(run.verifier_path(tasks['u03-rust-screen-colors-literal']))  # audited
        self.assertEqual(run.verifier_path(tasks['u05-python-mlp-circle']).name, 'verify_real.py')
        self.assertEqual([t['id'] for t in run.load_tasks('u05-python-mlp-circle,u04-kohonen-screen-colors')],
                         ['u05-python-mlp-circle', 'u04-kohonen-screen-colors'])
        with self.assertRaises(SystemExit):
            run.load_tasks('no-such-task')

    def test_the_job_gets_the_contract_the_app_builds_after_the_chat_routes_to_develop(self):
        from developer_intent import developer_request
        task = {'language': 'rust', 'graphical': False}
        contract = developer_request(run.routed_body(task, 'Fai un programmino che somma due numeri.'))
        self.assertEqual((contract['runtime'], contract.get('skill_error')), ('rust', None))
        task = {'language': 'rust', 'graphical': True}
        contract = developer_request(run.routed_body(task, 'Fai un programmino che somma due numeri.'))
        self.assertTrue(contract['needs_launch'] and contract['needs_build'])

    def test_retired_tasks_run_only_by_explicit_id(self):
        with tempfile.TemporaryDirectory() as directory:
            for name, extra in (('a', {}), ('b', {'retired': 'superseded by a'})):
                (Path(directory) / name).mkdir()
                (Path(directory) / name / 'task.json').write_text(json.dumps({'id': name, **extra}))
            self.assertEqual([t['id'] for t in run.load_tasks('all', Path(directory))], ['a'])
            self.assertEqual([t['id'] for t in run.load_tasks('b', Path(directory))], ['b'])

    def test_loops_use_the_class_the_app_would_select(self):
        from developer_intent import developer_request
        import heavy_model
        contract = developer_request({'user_message': (U05 / 'request.txt').read_text()})
        with patch.object(heavy_model, 'inventory', return_value={heavy_model.MODEL: {}}):
            tool = run.job_class_for(contract, 'tool')
        self.assertIn('ToolLoopJob', [cls.__name__ for cls in tool.__mro__])
        self.assertEqual(tool.review_v2_model, heavy_model.MODEL)   # Heavy reviews, as in the app
        self.assertEqual(run.job_class_for(contract, 'plan').__name__, 'DeveloperJob')
        import developer_settings
        self.assertNotEqual(developer_settings.engine.__name__, '<lambda>')  # setting restored
        with patch.object(run, 'REVIEW_MODEL', 'qwen3.6:35b-a3b-coding-mtp-q4_K_M'):
            self.assertEqual(run.job_class_for(contract, 'tool').review_v2_model, 'qwen3.6:35b-a3b-coding-mtp-q4_K_M')
        import developer_runtime
        self.assertEqual(developer_runtime.review_model.__name__, 'review_model')  # restored
        with patch.object(heavy_model, 'inventory', return_value={}):
            self.assertTrue(run.job_class_for(contract, 'tool').brief_first)
            with patch.object(run, 'BRIEF', False):
                self.assertFalse(run.job_class_for(contract, 'tool').brief_first)
            self.assertFalse(run.job_class_for(contract, 'tool').delegate)
            with patch.object(run, 'DELEGATE', True):
                self.assertTrue(run.job_class_for(contract, 'tool').delegate)

    def test_no_contract_turns_the_contract_step_off_like_no_brief(self):
        import developer_runtime

        class Job:
            contract_first = True
        with patch.object(developer_runtime, 'developer_job_class', return_value=Job):
            self.assertTrue(run.job_class_for({}, 'tool').contract_first)
            with patch.object(run, 'CONTRACT', False):
                off = run.job_class_for({}, 'tool')
        self.assertFalse(off.contract_first)
        self.assertTrue(issubclass(off, Job))
        self.assertTrue(Job.contract_first)   # the app's class is never changed
        parser_help = subprocess.run([sys.executable, '-B', str(ROOT / 'bench' / 'run.py'), '--help'],
                                     capture_output=True, text=True, timeout=60).stdout
        self.assertIn('--no-contract', parser_help)


class Preflight(unittest.TestCase):
    def test_other_runs(self):
        ps = ('  101 /opt/homebrew/bin/python3 bench/run.py --task all\n'
              '  102 python3 -B tests/developer_evaluation.py --case U04\n'
              '  103 /bin/zsh -c grep bench/run.py\n'
              '  104 vim notes.txt\n')
        self.assertEqual(len(run.other_runs(ps, own={101})), 1)
        self.assertEqual(run.other_runs(ps, own={101, 102}), [])

    def test_lock_is_exclusive(self):
        with tempfile.TemporaryDirectory() as directory:
            with run.run_lock(Path(directory)):
                with self.assertRaises(SystemExit):
                    with run.run_lock(Path(directory)):
                        pass
            with run.run_lock(Path(directory)):
                pass

    def test_engine_failures_reads_only_new_error_lines(self):
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / 'server.log'
            log.write_text('panic: old crash\n')
            offset = run.log_offset(log)
            with open(log, 'a') as handle:
                handle.write('[GIN] 200 | POST "/api/chat"\nlevel=INFO msg=load\n'
                             'panic: cache: offset 7049 exceeds 7048 stored keys\n')
            self.assertEqual(run.engine_failures(offset, log), ['panic: cache: offset 7049 exceeds 7048 stored keys'])
            self.assertEqual(run.engine_failures(None, log), [])

    @unittest.skipUnless((ROOT / '.git').exists(),
                         'not a git checkout (an exported tree): there is no primary checkout to find')
    def test_evidence_outlives_worktrees(self):
        self.assertTrue((run.EVIDENCE_ROOT / '.git').is_dir(), run.EVIDENCE_ROOT)   # primary checkout
        self.assertEqual(run.OUTPUT, run.EVIDENCE_ROOT / 'output' / 'bench')

    def test_loopback(self):
        self.assertTrue(run.loopback('http://127.0.0.1:11434'))
        self.assertTrue(run.loopback('http://localhost:11434'))
        self.assertFalse(run.loopback('http://10.0.0.5:11434'))


def line(task, outcome, model='m', loop='tool', level=3, domain='ml', **extra):
    return {'task': task, 'outcome': outcome, 'model': model, 'loop': loop, 'difficulty': level,
            'domain': domain, 'runner': run.RUNNER, **extra}


class Report(unittest.TestCase):
    def summarize(self, rows, all_runs=False):
        for number, row in enumerate(rows, 1):
            row['_line'] = number
        return report.summarize(rows, {}, all_runs)

    def test_latest_non_error_run_per_task_counts(self):
        rows = [line('a', 'fail'), line('a', 'pass'), line('a', 'error', notes='engine'),
                line('b', 'fail'), {'task': 'a', 'outcome': 'pass', 'model': 'm', 'loop': 'tool'}]
        summary = self.summarize(rows)
        self.assertEqual(len(summary['table']), 1)
        row = summary['table'][0]
        self.assertEqual((row['passed'], row['runs'], row['tasks']), (1, 2, 2))
        self.assertEqual((len(summary['errors']), summary['legacy']), (1, 1))
        self.assertEqual(self.summarize(rows, all_runs=True)['table'][0]['runs'], 3)  # a, a, b

    def test_frontier_is_highest_level_at_or_above_70_percent(self):
        rows = ([line(f'l2-{i}', 'pass', level=2) for i in range(3)]
                + [line(f'l3-{i}', o, level=3) for i, o in enumerate(('pass', 'pass', 'pass', 'fail'))]
                + [line(f'l4-{i}', o, level=4) for i, o in enumerate(('pass', 'fail'))])
        self.assertEqual(self.summarize(rows)['table'][0]['frontier'], 3)
        self.assertIsNone(report.frontier({4: (1, 2)}))

    def test_groups_by_domain_model_loop_and_counts_false_passes(self):
        rows = [line('a', 'pass', domain='software'), line('b', 'pass', model='heavy'),
                line('c', 'fail', review_false_accept=True),
                {'task': 'u04', 'outcome': 'false_pass', 'model': 'm', 'loop': 'plan'}]
        summary = self.summarize(rows)
        self.assertEqual([(r['domain'], r['model']) for r in summary['table']],
                         [('software', 'm'), ('ml', 'heavy'), ('ml', 'm')])
        self.assertEqual((len(summary['false_pass']), len(summary['review_false_accepts'])), (1, 1))
        text = report.render(summary, report.read_tasks())
        self.assertIn('False PASS: 1', text)
        self.assertIn('Review false accepts (job accepted, verifier rejected): 1', text)

    def test_an_audit_line_supersedes_a_misattributed_run(self):
        rows = [line('a', 'fail', review_false_accept=True),
                {'task': 'a', 'outcome': 'error', 'model': 'm', 'loop': 'tool', 'runner': 'audit',
                 'supersedes': 1, 'notes': 'host defect M1.6'}]
        summary = self.summarize(rows)
        self.assertEqual(summary['table'], [])
        self.assertEqual(summary['review_false_accepts'], [])
        self.assertEqual([r['_line'] for r in summary['errors']], [2])
        self.assertEqual(summary['superseded'], 1)

    def test_a_later_audit_can_correct_an_earlier_audit(self):
        rows = [line('a', 'fail', review_false_accept=True),
                {'task': 'a', 'outcome': 'error', 'model': 'm', 'loop': 'tool', 'runner': 'audit', 'supersedes': 1},
                line('a', 'fail', runner='audit', supersedes=[1, 2], review_false_accept=True)]
        summary = self.summarize(rows)
        self.assertEqual((summary['table'][0]['passed'], summary['table'][0]['runs']), (0, 1))
        self.assertEqual([r['_line'] for r in summary['review_false_accepts']], [3])
        self.assertEqual((summary['errors'], summary['superseded']), ([], 2))

    def test_a_superseded_audit_no_longer_hides_its_target(self):
        rows = [line('a', 'pass'),
                {'task': 'a', 'outcome': 'error', 'model': 'm', 'loop': 'tool', 'runner': 'audit', 'supersedes': 1},
                {'task': 'a', 'outcome': 'note', 'model': 'm', 'loop': 'tool', 'runner': 'audit', 'supersedes': [2]}]
        self.assertEqual(self.summarize(rows)['table'][0]['passed'], 1)

    def test_false_accept_is_a_delivery_labelled_verified_that_the_verifier_rejects(self):
        rows = [line('a', 'fail', labelled_verified=True, verifier=FAIL),       # false accept
                line('b', 'pass', labelled_verified=True, verifier=PASS),       # verified and right
                line('c', 'fail', labelled_verified=False, verifier=FAIL),      # reserved and wrong: honest
                line('d', 'fail', verifier=FAIL, review_false_accept=True),     # before the label existed
                line('e', 'pass', model='heavy', labelled_verified=False, verifier=PASS)]
        summary = self.summarize(rows)
        accepts = summary['false_accepts']
        self.assertEqual([r['task'] for r in accepts['rows']], ['a'])
        self.assertEqual(accepts['models']['m'], {'labelled': 2, 'false_accepts': 1, 'false_accept_rate': 0.5,
                                                  'unknown': 1, 'runs': 4})
        self.assertEqual(accepts['models']['heavy'], {'labelled': 0, 'false_accepts': 0, 'false_accept_rate': None,
                                                      'unknown': 0, 'runs': 1})
        self.assertEqual(accepts['overall'], {'labelled': 2, 'false_accepts': 1, 'false_accept_rate': 0.5,
                                              'unknown': 1, 'runs': 5})
        text = report.render(summary, report.read_tasks())
        self.assertIn('False accepts (labelled "Progetto verificato", verifier rejected): 1 of 2 labelled (50%)', text)
        self.assertIn('1 older run without labelled_verified: unknown, excluded from the rate', text)

    def test_false_accept_rate_is_null_without_labelled_runs_and_old_rows_are_never_guessed(self):
        rows = [line('a', 'fail', verifier=FAIL, review_false_accept=True), line('b', 'pass', verifier=PASS)]
        accepts = self.summarize(rows)['false_accepts']
        self.assertEqual(accepts['overall'], {'labelled': 0, 'false_accepts': 0, 'false_accept_rate': None,
                                              'unknown': 2, 'runs': 2})
        self.assertIn('False accepts (labelled "Progetto verificato", verifier rejected): 0 of 0 labelled (rate n/a)',
                      report.render(self.summarize(rows), {}))

    def test_a_false_pass_labelled_verified_is_a_false_accept(self):
        rows = [line('a', 'false_pass', labelled_verified=True, verifier=PASS)]
        self.assertEqual(self.summarize(rows)['false_accepts']['overall']['false_accepts'], 1)

    def test_report_reads_the_real_results_file(self):
        rows = report.read_lines(report.RESULTS)
        self.assertTrue(rows)
        report.render(report.summarize(rows, report.read_tasks()), report.read_tasks())


class U05Verifier(unittest.TestCase):
    """The verifier is proven on a reference solution (pass) and a broken one (fail)."""

    def verify(self, project):
        done = subprocess.run([sys.executable, '-B', str(U05 / 'verify_real.py'), str(project)],
                              capture_output=True, text=True, timeout=600)
        return done.returncode, done.stdout

    def test_reference_passes(self):
        code, out = self.verify(U05 / 'reference' / 'good')
        self.assertEqual(code, 0, out)
        self.assertTrue(out.startswith('PASS: '), out)

    def test_broken_reference_fails_with_what_a_user_would_see(self):
        code, out = self.verify(U05 / 'reference' / 'broken')
        self.assertEqual(code, 1, out)
        self.assertIn('FAIL: the printed loss did not fall', out)
        self.assertIn('below 90 %', out)

    def test_non_standard_library_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            (project / 'train.py').write_text('import numpy\nif __name__ == "__main__":\n    print(1)\n')
            code, out = self.verify(project)
        self.assertEqual(code, 1, out)
        self.assertIn('outside the standard library', out)

    def test_model_code_cannot_run_other_programs_or_write_outside(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as outside:
            target = Path(outside) / 'escaped'
            (Path(directory) / 'train.py').write_text(textwrap.dedent(f'''
                import subprocess
                if __name__ == "__main__":
                    try:
                        subprocess.run(['/usr/bin/touch', {str(target)!r}])
                    except OSError as error:
                        print('exec denied', error)
                    try:
                        open({str(target)!r}, 'w').write('x')
                    except OSError as error:
                        print('write denied', error)
                '''))
            code, out = self.verify(directory)
            self.assertEqual(code, 1)
            self.assertFalse(target.exists())

    def test_missing_terminal_script(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / 'net.py').write_text('def predict(p):\n    return 0.5\n')
            code, out = self.verify(directory)
        self.assertEqual(code, 1)
        self.assertIn('no terminal script', out)

    def test_parsing(self):
        verifier = load('u05_verify', U05 / 'verify_real.py')
        out = 'epoca   100  perdita 0.5\nepoca 200 perdita 0,25\nAccuratezza sul set di verifica: 93.5%\n'
        self.assertEqual(verifier.loss_rows(out), [(100, 0.5), (200, 0.25)])
        self.assertAlmostEqual(verifier.final_accuracy(out), 0.935)
        self.assertAlmostEqual(verifier.final_accuracy('validation accuracy: 0.91'), 0.91)
        self.assertEqual(verifier.loss_rows('Epoch 100/1000 - loss: 1.2e-01'), [(100, 0.12)])


if __name__ == '__main__':
    unittest.main()

"""Every Arc Bench task is well formed, routes to the developer job, and its hidden verifier is
proven: it passes reference/good and fails reference/broken without touching either
(ROADMAP M1.2, bench/README.md)."""
import concurrent.futures
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / 'bench' / 'tasks'
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'bench' / 'tools'))
from developer_intent import developer_request
import verify_lib
import importlib.util
_spec = importlib.util.spec_from_file_location('bench_run_for_tasks', ROOT / 'bench' / 'run.py')
bench_run = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bench_run)

DOMAINS = ('software', 'ml', 'systems', 'hardware')
RUNTIMES = {'rust': 'rust', 'python': 'python', 'node': 'node'}
FIELDS = ('id', 'domain', 'language', 'kind', 'difficulty', 'requirements', 'added', 'level')


def tasks(include_retired=False):
    rows = []
    for path in sorted(TASKS.glob('*/task.json')):
        task = json.loads(path.read_text())
        task['dir'] = path.parent
        if include_retired or not task.get('retired'):
            rows.append(task)
    return rows


def runnable():
    return [t for t in tasks() if t.get('kind') in ('real', 'hidden')]


def verifier(task):
    return task['dir'] / (task.get('verifier') or {'real': 'verify_real.py', 'hidden': 'verify.py'}[task['kind']])


def references(task):
    """good, broken, and any further broken-<defect> references (each must be rejected)."""
    extra = sorted(p.name for p in (task['dir'] / 'reference').glob('broken-*') if p.is_dir())
    return ('good', 'broken', *extra)


def prove(task, which):
    reference = task['dir'] / 'reference' / which
    before = verify_lib.tree_digest(reference)
    done = subprocess.run([sys.executable, '-B', str(verifier(task)), str(reference)],
                          capture_output=True, text=True, timeout=900)
    return {'code': done.returncode, 'stdout': done.stdout, 'stderr': done.stderr[-600:],
            'untouched': verify_lib.tree_digest(reference) == before}


class TaskFiles(unittest.TestCase):
    def test_every_task_is_well_formed(self):
        for task in tasks(include_retired=True):
            with self.subTest(task=task['dir'].name):
                for field in FIELDS if task['kind'] != 'audited' else FIELDS[:-1]:
                    self.assertIn(field, task)
                self.assertEqual(task['id'], task['dir'].name)
                self.assertIn(task['domain'], DOMAINS)
                self.assertIn(task['difficulty'], (1, 2, 3, 4, 5))
                self.assertIn(task['kind'], ('real', 'hidden', 'audited', 'chat'))
                self.assertTrue((task['dir'] / 'request.txt').read_text().strip())
                if task['kind'] != 'audited' and not task.get('retired'):
                    self.assertTrue(verifier(task).is_file())
                    self.assertIn(task['level'], ('L2', 'L3'))

    def test_requests_reach_the_developer_job_as_the_app_would_route_them(self):
        """The chat model routes in the app (M1.0); the bench enters right after, with task.json's
        route. The request must still be accepted: no absolute paths, a supported runtime."""
        for task in tasks():
            if task['kind'] == 'chat':
                continue   # chat tasks are answered by a command, never the developer job
            with self.subTest(task=task['id']):
                contract = developer_request(bench_run.routed_body(task, (task['dir'] / 'request.txt').read_text()))
                self.assertIsNotNone(contract)
                self.assertNotIn('skill_error', contract)
                self.assertEqual(contract['runtime'], RUNTIMES[task['language']])

    def test_hidden_material_never_reaches_the_request(self):
        for task in runnable():
            with self.subTest(task=task['id']):
                request = (task['dir'] / 'request.txt').read_text()
                self.assertNotIn('verify', request.lower())
                self.assertNotIn('reference/', request)

    def test_every_runnable_task_has_both_references(self):
        for task in runnable():
            if task.get('needs_screen'):
                continue
            with self.subTest(task=task['id']):
                self.assertTrue((task['dir'] / 'reference' / 'good').is_dir())
                self.assertTrue((task['dir'] / 'reference' / 'broken').is_dir())


class ChatTasks(unittest.TestCase):
    """Chat-side tasks (M1.4): references are commands run in the real per-chat sandbox; the
    verifier makes the attachments and judges the outputs."""

    def chat_tasks(self):
        return [t for t in tasks() if t['kind'] == 'chat']

    def test_chat_tasks_are_well_formed(self):
        self.assertGreaterEqual(len(self.chat_tasks()), 2)
        for task in self.chat_tasks():
            with self.subTest(task=task['id']):
                self.assertTrue(task.get('attachments'))
                self.assertEqual(task['level'], 'L3')
                for which in ('good', 'broken'):
                    self.assertTrue((task['dir'] / 'reference' / which / 'command.txt').read_text().strip())
                request = (task['dir'] / 'request.txt').read_text()
                self.assertNotIn('verify', request.lower())
                self.assertNotIn('in/', request)   # the person never names sandbox paths

    @unittest.skipIf(os.environ.get('EARENDEL_SKIP_BENCH_PROOFS') == '1', 'bench proofs skipped by request')
    @unittest.skipUnless(Path('/usr/bin/sandbox-exec').exists(), 'macOS sandbox required')
    def test_references_pass_and_fail_through_the_chat_sandbox(self):
        import asyncio, shutil, tempfile
        for task in self.chat_tasks():
            if not all(shutil.which(t) or Path('/opt/homebrew/bin', t).is_file() for t in task.get('requires', ())):
                continue
            for which, code in (('good', 0), ('broken', 1)):
                with self.subTest(task=task['id'], reference=which), tempfile.TemporaryDirectory() as tmp:
                    inputs, out = Path(tmp) / 'inputs', Path(tmp) / 'out'
                    bench_run.chat_inputs(task, inputs)
                    command = (task['dir'] / 'reference' / which / 'command.txt').read_text().strip()
                    result = asyncio.run(bench_run.run_chat_command(task, command, inputs, out))
                    self.assertTrue(result.get('ok'), result)
                    verdict = subprocess.run([sys.executable, '-B', str(verifier(task)), str(out)],
                                             capture_output=True, text=True, timeout=300)
                    self.assertEqual(verdict.returncode, code, verdict.stdout + verdict.stderr)
                    self.assertIn('PASS: ' if code == 0 else 'FAIL: ', verdict.stdout)

    def test_chat_runner_records_a_wrong_first_action_as_the_models_failure(self):
        import asyncio, tempfile
        task = next(t for t in self.chat_tasks() if t['id'] == 'chat-csv-country-counts')
        with tempfile.TemporaryDirectory() as tmp:
            evidence = Path(tmp)
            job = asyncio.run(bench_run.run_chat_job(task, (task['dir'] / 'request.txt').read_text(), 'qwen3.5:9b',
                'chat', evidence / 'project', evidence, lambda line: None,
                decide=lambda messages: {'route': 'develop', 'runtime': 'python', 'task': 'x'}))
            self.assertEqual((job['ok'], job['reason']), (False, 'first_action_develop'))
            seen = []
            asyncio.run(bench_run.run_chat_job(task, 'conta', 'qwen3.6:35b-coding', 'chat', evidence / 'p2', evidence,
                lambda line: None, decide=lambda messages: seen.append(messages) or {'route': 'chat'}))
            self.assertIn('in/vendite.csv', seen[0][-1]['content'])


class Composition(unittest.TestCase):
    """Arc Bench v1 (ROADMAP M1.2): 30 tasks with verifiers, >= 6 per domain, levels 1-4 weighted
    towards 3-4, about 15 quick ones covering every domain."""

    def test_bench_v1_composition(self):
        rows = runnable()
        self.assertGreaterEqual(len(rows), 30)
        for domain in DOMAINS:
            self.assertGreaterEqual(sum(t['domain'] == domain for t in rows), 6, domain)
            self.assertGreaterEqual(sum(t['domain'] == domain and bool(t.get('quick')) for t in rows), 3, domain)
        self.assertLessEqual(sum(t['difficulty'] <= 2 for t in rows), 8)
        self.assertTrue(all(t['difficulty'] <= 4 for t in rows))
        self.assertTrue(13 <= sum(bool(t.get('quick')) for t in rows) <= 17)
        self.assertEqual(len({t['id'] for t in rows}), len(rows))


class VerifierJail(unittest.TestCase):
    """Model code under verify_lib.run: no external network even for local services, no other
    programs, no writes outside the work directory."""

    def setUp(self):
        import shutil, tempfile
        self.work = verify_lib.workdir('jail-test')
        self.outside = Path(tempfile.mkdtemp(prefix='jail-outside-'))
        self.addCleanup(shutil.rmtree, self.work, True)
        self.addCleanup(shutil.rmtree, self.outside, True)
        self.node = verify_lib.node()

    def js(self, code, **kwargs):
        return verify_lib.run([self.node, '-e', code], self.work, exec_allow=[self.node], timeout=20, **kwargs)

    def test_external_network_is_denied_even_with_loopback(self):
        code = ('fetch("http://93.184.215.14/").then(()=>console.log("reached"))'
                '.catch(()=>console.log("denied"))')
        self.assertEqual(self.js(code, loopback=verify_lib.free_port()).text.strip(), 'denied')
        self.assertEqual(self.js(code).text.strip(), 'denied')

    def test_loopback_allows_only_the_service_port(self):
        import http.server, threading
        port = verify_lib.free_port()
        code = (f'const s=require("http").createServer((q,r)=>r.end("hi")).listen({port},"127.0.0.1",()=>'
                f'fetch("http://127.0.0.1:{port}/").then(r=>r.text()).then(t=>{{console.log(t);s.close()}}))')
        self.assertEqual(self.js(code, loopback=port).text.strip(), 'hi')
        other = http.server.HTTPServer(('127.0.0.1', 0), http.server.BaseHTTPRequestHandler)
        threading.Thread(target=other.serve_forever, daemon=True).start()
        self.addCleanup(other.shutdown)
        probe = (f'fetch("http://127.0.0.1:{other.server_address[1]}/").then(()=>console.log("reached"))'
                 '.catch(()=>console.log("denied"))')
        self.assertEqual(self.js(probe, loopback=port).text.strip(), 'denied')   # e.g. Ollama, Postgres
        with self.assertRaises(ValueError):
            verify_lib.profile(self.work, loopback=True)

    def test_no_other_programs_and_no_writes_outside(self):
        target = self.outside / 'escaped'
        self.js(f'try{{require("child_process").execFileSync("/usr/bin/touch",[{str(target)!r}])}}catch(e){{}}'
                f'try{{require("fs").writeFileSync({str(target)!r},"x")}}catch(e){{}}')
        self.assertFalse(target.exists())
        python = verify_lib.run(verify_lib.python_argv('-c', 'print(1)')[:4] + ['-c', 'import subprocess; '
                                'subprocess.run(["/usr/bin/osascript", "-e", "1"])'], self.work)
        self.assertNotEqual(python.code, 0)


@unittest.skipIf(os.environ.get('EARENDEL_SKIP_BENCH_PROOFS') == '1', 'bench proofs skipped by request')
class VerifierProofs(unittest.TestCase):
    """Screen tasks (needs_screen) are proven by hand: their verifier takes over the display."""

    def test_verifiers_pass_good_and_fail_broken(self):
        import shutil
        # A task that needs an installed program (e.g. ffmpeg) is proven where that program exists.
        present = lambda task: all(shutil.which(tool) or Path('/opt/homebrew/bin', tool).is_file()
                                   for tool in task.get('requires', ()))
        jobs = [(task, which) for task in runnable() if not task.get('needs_screen') and present(task)
                for which in references(task)]
        # Timing-sensitive verifiers measure parallelism or retransmit delays: the bench runs one
        # verifier at a time, so prove them alone after the parallel batch, as they will run.
        batch = [job for job in jobs if not job[0].get('timing_sensitive')]
        alone = [job for job in jobs if job[0].get('timing_sensitive')]
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(2, (os.cpu_count() or 4) // 2)) as pool:
            results = dict(zip([(t['id'], w) for t, w in batch], pool.map(lambda job: prove(*job), batch)))
        results.update({(t['id'], w): prove(t, w) for t, w in alone})
        for (task_id, which), result in sorted(results.items()):
            with self.subTest(task=task_id, reference=which):
                self.assertTrue(result['untouched'], 'the verifier wrote into the project')
                if which == 'good':
                    self.assertEqual(result['code'], 0, result['stdout'] + result['stderr'])
                    self.assertTrue(result['stdout'].startswith('PASS: '), result['stdout'])
                else:
                    self.assertEqual(result['code'], 1, result['stdout'] + result['stderr'])
                    self.assertIn('FAIL: ', result['stdout'])



@unittest.skipIf(os.environ.get('EARENDEL_SKIP_BENCH_PROOFS') == '1', 'bench proofs skipped by request')
class OutputFollowsInput(unittest.TestCase):
    """sw-timesheet-hours-python measures the false-accept class of 2026-10-28 (a delivery whose
    output never changed with its input): a constant program and one that only handles the
    request's example are both rejected, with what a user would have seen."""
    TASK = TASKS / 'sw-timesheet-hours-python'

    def task(self):
        return {**json.loads((self.TASK / 'task.json').read_text()), 'dir': self.TASK}

    def test_every_extra_broken_reference_names_its_defect(self):
        for which in references(self.task())[1:]:
            with self.subTest(reference=which):
                first = next((self.TASK / 'reference' / which).glob('*.py')).read_text().splitlines()[0]
                self.assertTrue(first.startswith('# Deliberately broken: '), first)

    def test_a_constant_report_fails_as_output_that_ignores_the_file(self):
        result = prove(self.task(), 'broken')
        self.assertEqual(result['code'], 1, result['stdout'])
        first = result['stdout'].splitlines()[0]
        self.assertTrue(first.startswith('FAIL: printed the same report for all '), first)
        self.assertIn('the output does not depend on the file', first)
        self.assertIn('a user correcting that line saw nothing change', result['stdout'])

    def test_a_program_that_only_handles_the_example_fails(self):
        result = prove(self.task(), 'broken-adjacent')
        self.assertEqual(result['code'], 1, result['stdout'])
        self.assertIn('a date repeated on lines far apart: report differs', result['stdout'])
        self.assertNotIn('the request example: ', result['stdout'])   # the example itself is right


if __name__ == '__main__':
    unittest.main()

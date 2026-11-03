"""Training curriculum (training/curriculum): every verifier proven on its references, splits fixed
by the pre-registered rule, no task overlapping the bench, the runner wired to its own folders."""
import hashlib
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CURRICULUM = ROOT / 'training' / 'curriculum'
TASKS = sorted(p.parent for p in (CURRICULUM / 'tasks').glob('*/task.json'))


def verify(task, project):
    task_json = json.loads((task / 'task.json').read_text())
    # nice(1) rather than preexec_fn=os.nice: Python code in the forked child of this multi-threaded
    # suite failed under load ("Exception occurred in preexec_fn", check.sh 2026-11-03); no
    # Python runs between fork and exec now, and the verifier still runs at nice 10.
    done = subprocess.run(['/usr/bin/nice', '-n', '10', sys.executable, '-B', str(task / task_json['verifier']), str(project)],
                          capture_output=True, text=True, timeout=600)
    return done.returncode, done.stdout + done.stderr


class Curriculum(unittest.TestCase):
    def test_batch_one_is_complete(self):
        self.assertGreaterEqual(len(TASKS), 16)
        for task in TASKS:
            with self.subTest(task=task.name):
                meta = json.loads((task / 'task.json').read_text())
                self.assertEqual(meta['id'], task.name)
                for name in ('request.txt', meta['verifier'], 'reference/good', 'reference/broken'):
                    self.assertTrue((task / name).exists(), name)

    def test_split_follows_the_rule_fixed_before_any_run(self):
        for task in TASKS:
            meta = json.loads((task / 'task.json').read_text())
            rule = 'heldout' if int(hashlib.sha256(meta['id'].encode()).hexdigest(), 16) % 4 == 0 else 'train'
            self.assertEqual(meta['split'], rule, meta['id'])

    def test_no_curriculum_task_shares_an_id_or_request_with_the_bench(self):
        bench = {p.name for p in (ROOT / 'bench' / 'tasks').iterdir() if p.is_dir()}
        requests = {(p / 'request.txt').read_text().strip() for p in (ROOT / 'bench' / 'tasks').iterdir()
                    if (p / 'request.txt').is_file()}
        for task in TASKS:
            self.assertNotIn(task.name, bench)
            self.assertNotIn((task / 'request.txt').read_text().strip(), requests)

    def test_requests_never_name_the_checks(self):
        for task in TASKS:
            text = (task / 'request.txt').read_text().lower()
            for word in ('verify', 'verifier', 'verificatore', 'hidden', 'nascost', '/tmp', '/users'):
                self.assertNotIn(word, text, f'{task.name}: {word}')

    def test_good_references_pass_and_broken_ones_fail(self):
        for task in TASKS:
            with self.subTest(task=task.name, reference='good'):
                code, output = verify(task, task / 'reference' / 'good')
                self.assertEqual(code, 0, output[-800:])
                self.assertIn('PASS:', output)
            with self.subTest(task=task.name, reference='broken'):
                code, output = verify(task, task / 'reference' / 'broken')
                self.assertEqual(code, 1, output[-800:])
                self.assertIn('FAIL:', output)


class Runner(unittest.TestCase):
    def test_runner_uses_its_own_tasks_results_and_evidence(self):
        spec = importlib.util.spec_from_file_location('curriculum_run', CURRICULUM / 'run.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(module.TASKS, CURRICULUM / 'tasks')
        self.assertEqual(module.RESULTS, CURRICULUM / 'results.jsonl')
        tasks = [{'id': 'a', 'split': 'train'}, {'id': 'b', 'split': 'heldout'}]
        self.assertEqual([t['id'] for t in module.select('heldout', lambda s: tasks)], ['b'])
        self.assertEqual(module.select('a', lambda s: ['loaded ' + s]), ['loaded a'])


if __name__ == '__main__':
    unittest.main()

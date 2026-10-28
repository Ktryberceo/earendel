"""A differential that hangs is ended at its time limit and counts as a failure, never a pass."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'tests' / 'rust_port' / 'fast_differentials.sh'

HANG = '''import pathlib, subprocess, sys, time
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])
pathlib.Path(sys.argv[1]).write_text(str(child.pid))
print('started', flush=True)
time.sleep(600)
'''
PASS = 'print("0 differences in 3 cases")\n'


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class FastDifferentialsTimeoutTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='earendel-fast-diffs-')
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        (self.dir / 'hang_diff.py').write_text(HANG)
        (self.dir / 'pass_diff.py').write_text(PASS)
        self.child_file = self.dir / 'child.pid'

    def run_script(self, diffs, limit='2'):
        env = dict(os.environ, EARENDEL_DIFF_DIR=str(self.dir), EARENDEL_DIFFS=diffs,
                   EARENDEL_DIFF_TIMEOUT=limit)
        started = time.monotonic()
        result = subprocess.run(['bash', str(SCRIPT), sys.executable, '/nonexistent-bridge'],
                                env=env, capture_output=True, text=True, timeout=60)
        return result, time.monotonic() - started

    def test_a_hung_diff_is_ended_and_reported_as_a_failure(self):
        result, seconds = self.run_script(f'hang_diff.py {self.child_file};pass_diff.py')
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertLess(seconds, 30)
        self.assertIn('FAIL  hang_diff.py', result.stdout)
        self.assertIn('timed out after 2 s', result.stdout)
        self.assertNotIn('ok    hang_diff.py', result.stdout)
        # The diffs after the hung one still run.
        self.assertIn('ok    pass_diff.py', result.stdout)
        # The hung diff's own children are ended too, not left behind.
        child = int(self.child_file.read_text())
        deadline = time.monotonic() + 5
        while alive(child) and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertFalse(alive(child), f'child {child} of the hung diff is still running')

    def test_diffs_within_the_limit_pass(self):
        result, _ = self.run_script('pass_diff.py', limit='30')
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn('ok    pass_diff.py: 0 differences in 3 cases', result.stdout)


if __name__ == '__main__':
    unittest.main()

"""The matrix puts the Claude actor, Heavy and Medium side by side on the same commits."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bench' / 'tools'))
import claude_matrix


def row(task, outcome, git='aaaa1111', **extra):
    return {'task': task, 'outcome': outcome, 'git': git, 'runner': 'r', 'rounds': 5, 'minutes': 9.0,
            'verifier': {'verdict': outcome if outcome in ('pass', 'fail') else 'error'}, **extra}


class Matrix(unittest.TestCase):
    def test_columns_commits_and_invalid_runs(self):
        rows = [row('t1', 'pass', actor='claude', model='claude-x'),
                row('t1', 'invalid', actor='claude', model='claude-x'),
                row('t1', 'fail', model='qwen3.6:35b-coding'),
                row('t1', 'pass', git='bbbb2222', model='qwen3.8:27b-q4_K_M'),
                row('t2', 'invalid', actor='claude', model='claude-x')]
        text = claude_matrix.matrix(rows, ['t1', 't2'], {'aaaa1111'})
        t1, t2, total = text.splitlines()[2:]
        self.assertIn('PASS, 5 t', t1.split('|')[2])      # the valid Claude line wins over a later invalid one
        self.assertIn('FAIL', t1.split('|')[3])
        self.assertIn('not run', t1.split('|')[4])        # another commit does not count
        self.assertIn('INVALID', t2)
        self.assertIn('**1/1** | **0/1** | **0/0**', total)


if __name__ == '__main__':
    unittest.main()

"""scripts/bench_shingles.py: the hashed bench runs build-mac-app.sh bundles as bench_shingles.json."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


class BenchShinglesTests(unittest.TestCase):
    def test_prints_hashes_of_every_six_word_run_and_no_bench_text(self):
        printed = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'scripts' / 'bench_shingles.py')],
                                 capture_output=True, text=True, check=True).stdout
        hashes = json.loads(printed)
        self.assertEqual(hashes, sorted(set(hashes)))
        self.assertTrue(all(len(value) == 16 for value in hashes))
        task = (ROOT / 'bench' / 'tasks' / 'sw-csv-group-report-rust' / 'request.txt').read_text()
        self.assertNotIn('regione', printed)
        words = __import__('re').findall(r'[^\W_]+', task.lower())[:6]
        self.assertIn(hashlib.sha256(' '.join(words).encode()).hexdigest()[:16], hashes)

    def test_reads_only_bench_tasks_never_the_gate(self):
        source = (ROOT / 'scripts' / 'bench_shingles.py').read_text()
        self.assertIn("'tasks'", source)
        self.assertNotIn("'gate'", source)


if __name__ == '__main__':
    unittest.main()

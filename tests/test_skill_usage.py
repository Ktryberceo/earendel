"""Skill telemetry counts reads against the host's verdict and only suggests archiving."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import skill_usage as usage

DAY = 86400


class SkillUsageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / 'state' / 'usage.json'

    def tearDown(self):
        self.tmp.cleanup()

    def test_reads_are_counted_once_per_job_against_the_verdict(self):
        usage.record_read('j1', 'debugging', self.file, now=10)
        usage.record_read('j1', 'debugging', self.file, now=11)
        usage.record_read('j1', 'rust-cli', self.file, now=12)
        usage.record_outcome('j1', True, self.file, now=13)
        usage.record_read('j2', 'debugging', self.file, now=20)
        usage.record_outcome('j2', False, self.file, now=21)
        usage.record_read('j3', 'debugging', self.file, now=30)  # still running
        table = usage.report(self.file, skills=['clustering'])
        self.assertEqual(table['debugging'], {'reads': 3, 'passed': 1, 'failed': 1, 'last': 30})
        self.assertEqual(table['rust-cli']['passed'], 1)
        self.assertEqual(table['clustering'], {'reads': 0, 'passed': 0, 'failed': 0, 'last': None})

    def test_suggestions_never_read_idle_and_never_verified(self):
        now = 100 * DAY
        usage.record_read('old', 'stale-skill', self.file, now=now - 40 * DAY)
        for index in range(5):
            usage.record_read(f'f{index}', 'bad-skill', self.file, now=now - DAY)
            usage.record_outcome(f'f{index}', False, self.file, now=now - DAY)
        usage.record_read('ok', 'good-skill', self.file, now=now - DAY)
        usage.record_outcome('ok', True, self.file, now=now - DAY)
        suggestions = dict(usage.archive_suggestions(self.file, skills=['unused', 'good-skill'], now=now))
        self.assertEqual(suggestions['unused'], 'never read')
        self.assertIn('30 days', suggestions['stale-skill'])
        self.assertIn('none verified', suggestions['bad-skill'])
        self.assertNotIn('good-skill', suggestions)
        self.assertTrue(self.file.exists())  # suggestions only: nothing is moved or deleted

    def test_a_corrupt_file_starts_over_and_old_jobs_are_dropped(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_text('{not json')
        self.assertEqual(usage.report(self.file), {})
        for index in range(usage.MAX_JOBS + 3):
            usage.record_outcome(f'j{index}', True, self.file, now=index + 1)
        jobs = usage._load(self.file)['jobs']
        self.assertEqual(len(jobs), usage.MAX_JOBS)
        self.assertNotIn('j0', jobs)


if __name__ == '__main__':
    unittest.main()

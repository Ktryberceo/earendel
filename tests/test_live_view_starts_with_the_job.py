"""2026-10-30 live test: for 2.5 minutes a project chat showed "Progetto: preparo gli strumenti ·
Tempo trascorso 0:00" while the job prepared (round 0, 38 KB from the model). The live view only
started its one-second refresh on the job's first sink (round 1). The Rust host now starts it as
soon as the view and the job exist. The host's run_owned_body has no unit harness, so this reads
the order of the calls in its source."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class LiveViewStartTests(unittest.TestCase):
    def test_the_live_view_refreshes_from_the_start_of_the_job(self):
        source = (ROOT / 'host/crates/host/src/developer_runtime/owned.rs').read_text()
        body = re.search(r'fn run_owned_body\(.*?\n    \}\n', source, re.S).group(0)
        job_set = body.index('self.set(turn, "developer_job", job.clone())?;')
        started = body.find('Some("schedule")')
        self.assertGreater(started, job_set, 'the live view must start its clock once the job exists')
        self.assertLess(started, body.index('"admission"'), 'before admission and the model calls')

    def test_the_live_view_is_closed_whatever_ends_the_job(self):
        source = (ROOT / 'host/crates/host/src/developer_runtime/owned.rs').read_text()
        owner = re.search(r'pub fn run_owned\(.*?\n    \}\n', source, re.S).group(0)
        after_body = owner[owner.index('self.run_owned_body('):owner.index('let handled')]
        self.assertIn('Some("close")', after_body, 'an early failure must not leave the view refreshing')


if __name__ == '__main__':
    unittest.main()

"""The plan and review prompt budget follows the 262144-token context (founder decision 2026-10-29:
256K is the minimum for every service). The suites that exercise overflow, compaction and fallbacks
run at the old 27648-byte budget their fixtures were sized for; this module pins the production
budget and shows that a project the old budget refused now reaches the model whole."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import developer_jobs as jobs  # noqa: E402
import rea_job  # noqa: E402
from developer_context import context_size  # noqa: E402
from developer_review import build_review_messages  # noqa: E402

OLD_BUDGET = 27648


def review(source, **changes):
    return build_review_messages(request='Implement a local counter with reset.', runtime='rust',
                                 role='development', source=source, host_support=None, **changes)


class ProductionBudget(unittest.TestCase):
    def test_the_budget_is_the_262144_window_less_reply_and_template_room(self):
        self.assertEqual(jobs.CONTEXT_BYTES, 262144 - 4096 - 1024)
        self.assertEqual(rea_job.CONTEXT_BYTES, jobs.CONTEXT_BYTES)

    def test_a_source_the_old_budget_refused_now_reaches_the_reviewer_whole(self):
        source = {'main.rs': 'fn main() {}\n' + '// original complete bytes\n' * 3800}
        self.assertGreater(len(source['main.rs']), 3 * OLD_BUDGET)
        with self.assertRaisesRegex(ValueError, 'project_context_too_large'):
            review(source, context_bytes=OLD_BUDGET)
        built = review(source)
        self.assertEqual(json.loads(built[1]['content'])['source'], source)
        self.assertLessEqual(context_size(built), jobs.CONTEXT_BYTES)


if __name__ == '__main__':
    unittest.main()

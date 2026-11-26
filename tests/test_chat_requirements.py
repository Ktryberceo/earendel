"""scripts/chat_requirements.py: the chat's lock less what packaging/open-webui/exclude.txt leaves out."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import chat_requirements  # noqa: E402

LOCK = """# header
alpha==1.0 \\
    --hash=sha256:%s
    # via open-webui
Beta_Two==2.0 \\
    --hash=sha256:%s
    # via alpha
gamma[extra]==3.0 \\
    --hash=sha256:%s
""" % ('a' * 64, 'b' * 64, 'c' * 64)


class ChatRequirements(unittest.TestCase):
    def test_an_excluded_distribution_leaves_with_its_hashes_and_comments(self):
        kept = chat_requirements.kept(LOCK, 'beta-two  # only for a feature the app does not use\n')
        self.assertNotIn('Beta_Two', kept)
        self.assertNotIn('b' * 64, kept)
        self.assertNotIn('# via alpha', kept)
        self.assertEqual(kept, LOCK.replace('Beta_Two==2.0 \\\n    --hash=sha256:%s\n    # via alpha\n' % ('b' * 64), ''))

    def test_a_name_the_lock_does_not_have_stops_the_build(self):
        with self.assertRaises(SystemExit) as stop:
            chat_requirements.kept(LOCK, 'delta  # gone\n')
        self.assertIn('delta', str(stop.exception))

    def test_an_exclusion_without_a_reason_stops_the_build(self):
        with self.assertRaises(SystemExit):
            chat_requirements.kept(LOCK, 'alpha\n')

    def test_the_real_exclusions_name_locked_distributions_and_keep_open_webui(self):
        lock = (ROOT / 'packaging/open-webui/requirements.txt').read_text()
        exclude = (ROOT / 'packaging/open-webui/exclude.txt').read_text()
        kept = chat_requirements.kept(lock, exclude)
        self.assertIn('\nopen-webui==0.11.4 \\', kept)
        _, blocks = chat_requirements.entries(kept)
        for name, block in blocks:
            self.assertRegex(block, r'--hash=sha256:[0-9a-f]{64}', name)
        for name in chat_requirements.exclusions(exclude):
            self.assertNotIn(name, [n for n, _ in blocks])


if __name__ == '__main__':
    unittest.main()

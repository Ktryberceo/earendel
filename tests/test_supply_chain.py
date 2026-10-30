"""Supply chain: every third-party artifact the product runs is pinned to exact bytes (Hermes
Agent's exact-pin rule, docs/research/hermes-agent/ecosystem.md §8 #12)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINNED = re.compile(r'^[\w./-]+:[\w.-]+@sha256:[0-9a-f]{64}$')


class Pins(unittest.TestCase):
    def test_every_compose_image_is_pinned_by_digest(self):
        images = re.findall(r'^\s+image:\s*(\S+)', (ROOT / 'docker-compose.yml').read_text(), re.M)
        self.assertGreaterEqual(len(images), 4)
        for image in images:
            self.assertRegex(image, PINNED, f'{image}: a tag can be re-pushed; pin tag@sha256')

    def test_scripts_use_the_same_pinned_images_as_compose(self):
        compose = set(re.findall(r'^\s+image:\s*(\S+)', (ROOT / 'docker-compose.yml').read_text(), re.M))
        for path in (ROOT / 'scripts').glob('*.py'):
            for image in re.findall(r'"((?:ghcr\.io/)?[\w-]+/[\w-]+:v?[\d.]+[\w.@:-]*)"', path.read_text()):
                self.assertIn(image, compose, f'{path.name} runs {image}, not the pinned compose image')

    def test_bundled_python_runtime_is_checksummed(self):
        script = (ROOT / 'scripts' / 'bundle-python.sh').read_text()
        self.assertRegex(script, r'expected="[0-9a-f]{64}"')
        self.assertIn('checksum mismatch', script)


if __name__ == '__main__':
    unittest.main()


class ChatToolLimit(unittest.TestCase):
    def test_a_chat_answer_has_few_tool_calls(self):
        # owui-native live test 2026-10-30: a chat answer looped write_file/search_memories (default 256).
        found = re.search(r'CHAT_RESPONSE_MAX_TOOL_CALL_ITERATIONS:\s*"(\d+)"', (ROOT / 'docker-compose.yml').read_text())
        self.assertIsNotNone(found)
        self.assertLessEqual(int(found.group(1)), 8)

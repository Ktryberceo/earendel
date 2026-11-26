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


    def test_the_bundled_chat_is_the_compose_version_and_every_wheel_is_hashed(self):
        text = (ROOT / 'packaging' / 'open-webui' / 'requirements.txt').read_text()
        entries = re.split(r'\n(?=[A-Za-z0-9])', '\n'.join(l for l in text.splitlines() if not l.startswith('#')))
        entries = [e for e in entries if e.strip()]
        self.assertGreater(len(entries), 100)
        for entry in entries:
            self.assertRegex(entry, r'^[A-Za-z0-9_.-]+(\[[\w,]+\])?==[\w.+-]+ \\\n', entry[:60])
            self.assertRegex(entry, r'--hash=sha256:[0-9a-f]{64}', entry[:60])
        compose = (ROOT / 'docker-compose.yml').read_text()
        version = re.search(r'open-webui/open-webui:v([\d.]+)@', compose).group(1)
        self.assertIn(f'\nopen-webui=={version} \\', '\n' + text)
        script = (ROOT / 'scripts' / 'bundle-open-webui.sh').read_text()
        # What is installed is the lock less packaging/open-webui/exclude.txt, still every wheel by hash.
        self.assertIn('--require-hashes --no-deps -r "$installed"', script)
        self.assertIn('scripts/chat_requirements.py "$requirements" "$exclude" > "$installed"', script)
        self.assertIn('requirements="packaging/open-webui/requirements.txt"', script)


class ChatLauncher(unittest.TestCase):
    """scripts/open_webui_serve.py: what earendel-host runs as the chat (chat_server.rs)."""

    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('serve', ROOT / 'scripts' / 'open_webui_serve.py')
        self.serve = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.serve)

    def test_arguments_are_the_ones_the_host_passes(self):
        self.assertEqual(self.serve.arguments(['serve.py', '/b/site-packages', '--port', '47322']),
                         ('/b/site-packages', 47322))
        for wrong in (['serve.py'], ['serve.py', 'x', '--port', 'abc'], ['serve.py', 'x', '--host', '0.0.0.0']):
            with self.assertRaises(SystemExit):
                self.serve.arguments(wrong)

    def test_it_listens_on_this_mac_only(self):
        source = (ROOT / 'scripts' / 'open_webui_serve.py').read_text()
        self.assertIn("host='127.0.0.1'", source)
        self.assertNotIn('0.0.0.0', source)

    def test_it_refuses_to_start_without_the_secret(self):
        import os
        from unittest.mock import patch
        with patch.dict(os.environ, {'WEBUI_SECRET_KEY': ''}), self.assertRaises(SystemExit) as stop:
            self.serve.main(['serve.py', '/nowhere', '--port', '1'])
        self.assertIn('WEBUI_SECRET_KEY', str(stop.exception))

    def test_it_stops_when_the_host_is_gone(self):
        import subprocess, sys, tempfile, textwrap, time
        with tempfile.TemporaryDirectory() as temp:
            # A parent that starts a child running watch_parent, prints its pid and exits at once.
            child = textwrap.dedent(f"""
                import importlib.util, os, sys, time
                spec = importlib.util.spec_from_file_location('serve', {str(ROOT / 'scripts' / 'open_webui_serve.py')!r})
                serve = importlib.util.module_from_spec(spec); spec.loader.exec_module(serve)
                serve.PARENT_POLL_S = 0.05
                import signal, threading
                signal.signal(signal.SIGTERM, lambda *a: os._exit(0))
                threading.Thread(target=serve.watch_parent, args=(os.getppid(),), daemon=True).start()
                time.sleep(30)
            """)
            parent = ('import subprocess, sys\n'
                      f'p = subprocess.Popen([sys.executable, "-c", {child!r}], stdout=subprocess.DEVNULL, '
                      'stderr=subprocess.DEVNULL)\n'
                      'print(p.pid, flush=True)\n')
            out = subprocess.run([sys.executable, '-c', parent], capture_output=True, text=True, timeout=30)
            pid = int(out.stdout.split()[0])
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if subprocess.run(['ps', '-p', str(pid)], capture_output=True).returncode != 0:
                    break
                time.sleep(0.05)
            self.assertNotEqual(subprocess.run(['ps', '-p', str(pid)], capture_output=True).returncode, 0,
                                'the chat outlived its host')


if __name__ == '__main__':
    unittest.main()


class ChatToolLimit(unittest.TestCase):
    def test_a_chat_answer_has_few_tool_calls(self):
        # owui-native live test 2026-10-30: a chat answer looped write_file/search_memories (default 256).
        found = re.search(r'CHAT_RESPONSE_MAX_TOOL_CALL_ITERATIONS:\s*"(\d+)"', (ROOT / 'docker-compose.yml').read_text())
        self.assertIsNotNone(found)
        self.assertLessEqual(int(found.group(1)), 8)

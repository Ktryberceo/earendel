"""The engine's address is one setting with one default (11434), read the same way in every
language: EARENDEL_ENGINE_PORT, else the port the engine recorded in the support folder
(`engine-port`), else 11434 (host/crates/address).

Here: the Python helper (scripts/engine_address.py), the shell helper (`engine_port` in
scripts/mac-setup.sh), the Swift helper (packaging/EngineAddress.swift), the plug-in that reads
Open WebUI's own engine address, and a guard that no caller writes the port by hand again. A scratch
support folder and an ephemeral port held by the test: nothing live is read or touched.
"""
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

import engine_address  # noqa: E402


def held_port():
    """An ephemeral port this test holds, as another program (Ollama) would hold 11434."""
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    s.listen()
    return s, s.getsockname()[1]


class PythonHelper(unittest.TestCase):
    def setUp(self):
        self.support = Path(tempfile.mkdtemp(prefix='earendel-address-'))
        self.addCleanup(shutil.rmtree, self.support, True)

    def test_nothing_recorded_is_the_default(self):
        self.assertEqual(engine_address.DEFAULT_PORT, 11434)
        self.assertEqual(engine_address.port({}, self.support), 11434)
        self.assertEqual(engine_address.url({}, self.support), 'http://127.0.0.1:11434')

    def test_the_recorded_port_is_read_and_the_variable_wins(self):
        (self.support / 'engine-port').write_text('11435\n')
        self.assertEqual(engine_address.port({}, self.support), 11435)
        self.assertEqual(engine_address.url({}, self.support), 'http://127.0.0.1:11435')
        self.assertEqual(engine_address.port({'EARENDEL_ENGINE_PORT': '40001'}, self.support), 40001)
        (self.support / 'engine-port').write_text('eleven')
        self.assertEqual(engine_address.port({}, self.support), 11434)

    def test_the_default_is_always_a_live_port(self):
        self.assertEqual(engine_address.live_ports()[0], 11434)

    def test_the_support_folder_follows_the_environment(self):
        (self.support / 'engine-port').write_text('11436\n')
        self.assertEqual(engine_address.port({'EARENDEL_SUPPORT_DIR': str(self.support)}), 11436)
        self.assertEqual(engine_address.support_dir({'HOME': '/Users/x'}), Path('/Users/x/Library/Application Support/Earendel'))


class ShellHelper(unittest.TestCase):
    """`engine_port` and `engine_url` in mac-setup.sh, run alone with a scratch support folder."""

    def run_helper(self, support, extra=None):
        text = (ROOT / 'scripts' / 'mac-setup.sh').read_text()
        start = text.index('# The engine\'s address')
        end = text.index('\n}\n', text.index('engine_url()', start)) + 3
        script = text[start:end] + '\nengine_port\nengine_url\n'
        env = {'PATH': '/usr/bin:/bin', 'HOME': '/nonexistent', 'EARENDEL_SUPPORT_DIR': str(support), **(extra or {})}
        out = subprocess.run(['/bin/bash', '-c', script], env=env, capture_output=True, text=True, check=True).stdout
        return out.split()

    def test_with_the_default_port_taken_the_recorded_one_is_returned(self):
        holder, port = held_port()
        self.addCleanup(holder.close)
        support = Path(tempfile.mkdtemp(prefix='earendel-address-sh-'))
        self.addCleanup(shutil.rmtree, support, True)
        self.assertEqual(self.run_helper(support), ['11434', 'http://127.0.0.1:11434'])
        (support / 'engine-port').write_text(f'{port + 1}\n')
        self.assertEqual(self.run_helper(support), [str(port + 1), f'http://127.0.0.1:{port + 1}'])
        self.assertEqual(self.run_helper(support, {'EARENDEL_ENGINE_PORT': '40002'})[0], '40002')
        (support / 'engine-port').write_text('x1')
        self.assertEqual(self.run_helper(support)[0], '11434')


class SwiftHelper(unittest.TestCase):
    def test_the_swift_helper_reads_the_same_setting(self):
        swiftc = shutil.which('swiftc')
        if not swiftc:
            self.skipTest('swiftc missing')
        work = Path(tempfile.mkdtemp(prefix='earendel-address-swift-'))
        self.addCleanup(shutil.rmtree, work, True)
        main = work / 'main.swift'
        main.write_text('print(EngineAddress.port)\nprint(EngineAddress.url("/api/ps").absoluteString)\n')
        binary = work / 'check'
        subprocess.run([swiftc, '-target', 'arm64-apple-macosx13.0', str(ROOT / 'packaging' / 'EngineAddress.swift'), str(main), '-o', str(binary)],
                       check=True, capture_output=True)
        support = work / 'support'
        support.mkdir()
        env = {'HOME': '/nonexistent', 'EARENDEL_SUPPORT_DIR': str(support)}
        run = lambda extra={}: subprocess.run([str(binary)], env={**env, **extra}, capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(run(), ['11434', 'http://127.0.0.1:11434/api/ps'])
        (support / 'engine-port').write_text('11437\n')
        self.assertEqual(run(), ['11437', 'http://127.0.0.1:11437/api/ps'])
        self.assertEqual(run({'EARENDEL_ENGINE_PORT': '40003'})[0], '40003')


class PlugIn(unittest.TestCase):
    def test_the_photo_filter_reads_open_webuis_engine_address(self):
        source = (ROOT / 'scripts' / 'see_image_filter.py').read_text()
        self.assertNotIn('11434', source)
        self.assertIn('os.environ.get("OLLAMA_BASE_URL"', source)

    def test_the_photo_filter_follows_the_port_pin_chat_models_writes(self):
        # A container started again by `docker start` keeps the OLLAMA_BASE_URL it was created with,
        # Ollama's port when the engine has since moved: pin-chat-models writes the engine's port into
        # the source it installs (ENGINE_PORT = <port>, every copy), and the filter puts it on the
        # address the chat was given (host.docker.internal in Docker, 127.0.0.1 on the Mac).
        source = (ROOT / 'scripts' / 'see_image_filter.py').read_text()
        self.assertGreaterEqual(source.count('\nENGINE_PORT = 0\n'), 1)

        def loaded(text, base):
            saved = os.environ.get('OLLAMA_BASE_URL')
            os.environ['OLLAMA_BASE_URL'] = base
            try:
                scope = {'__name__': 'see_image_filter_under_test'}
                exec(compile(text, 'see_image_filter.py', 'exec'), scope)
                return scope['OLLAMA_URL']
            finally:
                if saved is None:
                    os.environ.pop('OLLAMA_BASE_URL', None)
                else:
                    os.environ['OLLAMA_BASE_URL'] = saved

        pinned = source.replace('\nENGINE_PORT = 0\n', '\nENGINE_PORT = 11435\n')
        stale = 'http://host.docker.internal:' + '11434'
        self.assertEqual(loaded(pinned, stale), 'http://host.docker.internal:11435')
        self.assertEqual(loaded(pinned, 'http://127.0.0.1:11435/'), 'http://127.0.0.1:11435')
        # Nothing written (11434 free, or a chat set up before this): the chat's address as given.
        self.assertEqual(loaded(source, stale), stale)


# Files that may still write the number: the one default per language, data and fixtures that are
# not an address the code calls (Unicode tables, a sandbox argument, request fixtures in test files),
# Open WebUI's own messages quoted in tests, and the tests that hold a listener in its place.
ALLOWED_FILES = {
    'host/crates/address/src/lib.rs',
    'scripts/engine_address.py',
    'packaging/EngineAddress.swift',
    'host/crates/core/src/skill_candidates/unicode.rs',
    'host/crates/pycompat/src/unicode15.rs',
    'host/crates/sandbox/src/workspace_tests.rs',
    'host/crates/sandbox/tests/ported_workspace_a.rs',
    'host/crates/web/tests/web.rs',
    'host/crates/engine/tests/facade.rs',
    'host/crates/host/src/chat_server/tests.rs',
    'host/crates/job/src/developer_agents/tests.rs',
    'host/crates/setup/src/prepare_models/tests.rs',
    'tests/test_open_webui_patch.py',
    'tests/test_voice_errors.cjs',
    'tests/test_bench_runner.py',
    'tests/test_engine_address.py',
    'tests/test_host_selection.py',
}
# Single lines elsewhere: the shell helper's default, Ollama's own port when Ollama is the chosen
# engine and the Continue template (install-continue.sh writes the engine's address over it).
ALLOWED_LINES = {
    ('scripts/mac-setup.sh', 'local p="${EARENDEL_ENGINE_PORT:-}" default=11434'),
    ('scripts/mac-setup.sh', 'record_engine_port 11434'),
    ('scripts/install-continue.sh', 'sed "s|http://127.0.0.1:11434|$(python3 -B "${ROOT}/scripts/engine_address.py")|g" "$SRC" > "$DEST"'),
    ('continue/config.yaml', 'apiBase: http://127.0.0.1:11434'),
}
CODE = re.compile(r'\.(rs|py|sh|swift|js|cjs|yml|yaml)$')
# A whole-line comment, per language.
COMMENT = {'rs': ('//',), 'swift': ('//',), 'js': ('//',), 'cjs': ('//',), 'py': ('#',), 'sh': ('#',), 'yml': ('#',), 'yaml': ('#',)}


def code_lines(name, text):
    """(number, line) of the code that runs: no comment lines, no Rust test module."""
    if name.endswith('.rs'):
        at = text.find('#[cfg(test)]\nmod tests {')
        text = text[:at] if at >= 0 else text
    comment = COMMENT[name.rsplit('.', 1)[1]]
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip().startswith(comment):
            yield number, line


def source_files():
    roots = ('host', 'scripts', 'packaging', 'tests', 'bench', 'continue')
    if (ROOT / '.git').exists():
        return subprocess.check_output(['git', 'ls-files', *roots], cwd=ROOT, text=True).splitlines()
    # Source archives have no Git index. Scan their shipped sources, pruning build output and
    # the sealed release gate before walking into either directory.
    files = []
    for root in roots:
        for directory, children, names in os.walk(ROOT / root):
            parent = Path(directory).relative_to(ROOT)
            children[:] = [child for child in children if child != 'target' and parent / child != Path('bench/gate')]
            files.extend((parent / name).as_posix() for name in names)
    return files


class NoPortWrittenByHand(unittest.TestCase):
    def test_every_caller_reads_the_address_from_the_one_setting(self):
        stray = []
        for name in source_files():
            if not CODE.search(name) or name in ALLOWED_FILES or name.startswith(('tests/rust_port/', 'bench/gate/')):
                continue
            path = ROOT / name
            if not path.is_file():
                continue
            for number, line in code_lines(name, path.read_text(errors='replace')):
                if re.search(r'(?<![0-9a-fA-Fx])11434(?![0-9])', line) and (name, line.strip()) not in ALLOWED_LINES:
                    stray.append(f'{name}:{number}: {line.strip()}')
        self.assertEqual(stray, [], 'the engine port written by hand; read it through the helper of this language')


if __name__ == '__main__':
    unittest.main()

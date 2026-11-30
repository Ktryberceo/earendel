"""The first-start screen, design EAR-131-UX01 (docs/design/setup-screen.md): its state logic
(packaging/SetupCheck.swift) and the AppKit screen (packaging/SetupViewCheck.swift: default sky and
its memory, pause, reduced motion, keyboard and VoiceOver, a background switch that leaves progress
and errors alone) run; the app build includes them; mac-setup.sh reports the web search step from
the host's answer to an empty query; the window has no visible title bar (WindowChromeCheck.swift). No app launch, no model, no network, nothing drawn."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'
TARGET = ['-target', 'arm64-apple-macosx13.0']


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
class SetupScreenSwift(unittest.TestCase):
    def test_state_logic_checks_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'setup-check'
            built = subprocess.run(['swiftc', '-parse-as-library', *TARGET, '-o', str(binary),
                                    str(PACKAGING / 'SetupModel.swift'), str(PACKAGING / 'L10n.swift'), str(PACKAGING / 'SetupCheck.swift')],
                                   capture_output=True, text=True, timeout=300)
            self.assertEqual(built.returncode, 0, built.stderr)
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=30)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')

    def test_the_screen_checks_pass(self):
        sources = [str(PACKAGING / name) for name in
                   ('WindowChrome.swift', 'Palette.swift', 'SetupModel.swift', 'SetupBackdrop.swift', 'SetupControls.swift', 'SetupView.swift', 'L10n.swift', 'SetupViewCheck.swift')]
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'setup-view-check'
            built = subprocess.run(['swiftc', '-parse-as-library', *TARGET, '-o', str(binary), *sources,
                                    '-framework', 'Cocoa', '-framework', 'Metal', '-framework', 'MetalKit'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')

    def test_the_column_never_overlaps(self):
        # Logo, wordmark, tagline, steps, download and bottom bar at the minimum, default and
        # full-screen sizes, and with a long error and the details open (SetupLayoutCheck.swift).
        sources = [str(PACKAGING / name) for name in
                   ('WindowChrome.swift', 'Palette.swift', 'SetupModel.swift', 'SetupBackdrop.swift', 'SetupControls.swift', 'SetupView.swift',
                    'L10n.swift', 'SetupLayoutCheck.swift')]
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'setup-layout-check'
            built = subprocess.run(['swiftc', '-parse-as-library', *TARGET, '-o', str(binary), *sources,
                                    '-framework', 'Cocoa', '-framework', 'Metal', '-framework', 'MetalKit'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')

    def test_the_window_has_no_visible_title_bar(self):
        # Setup and work window: content under the traffic lights, text and controls below the bar,
        # the bar area drags the window (packaging/WindowChromeCheck.swift).
        sources = [str(PACKAGING / name) for name in
                   ('WindowChrome.swift', 'Palette.swift', 'SetupModel.swift', 'SetupBackdrop.swift', 'SetupControls.swift', 'SetupView.swift',
                    'Workspace.swift', 'Downloads.swift', 'SidebarControls.swift', 'Avatars.swift', 'CloudModels.swift', 'WorkspaceViews.swift', 'DeveloperWindow.swift', 'ArcSettings.swift', 'UndoJob.swift', 'VerificationWindow.swift',
                    'EngineAddress.swift', 'ChatPanelHost.swift', 'L10n.swift', 'WindowChromeCheck.swift')]
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'window-chrome-check'
            built = subprocess.run(['swiftc', '-parse-as-library', *TARGET, '-o', str(binary), *sources,
                                    '-framework', 'Cocoa', '-framework', 'WebKit', '-framework', 'Metal', '-framework', 'MetalKit'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            env = dict(os.environ, EARENDEL_LANGUAGE='it', EARENDEL_L10N_DIR=str(PACKAGING / 'en.lproj'))
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')

    def test_the_preview_compiles(self):
        result = subprocess.run(['swiftc', '-typecheck', '-parse-as-library', *TARGET,
                                 *(str(PACKAGING / name) for name in
                                   ('WindowChrome.swift', 'Palette.swift', 'SetupModel.swift', 'SetupBackdrop.swift', 'SetupControls.swift', 'SetupView.swift',
                                    'SetupPreview.swift', 'L10n.swift'))],
                                capture_output=True, text=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stderr[-4000:])


class SetupScreenWiring(unittest.TestCase):
    def test_the_app_build_includes_the_screen_and_metal(self):
        script = (ROOT / 'scripts/build-mac-app.sh').read_text()
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', script, re.M)
        order = [sources.index(f'packaging/{name}.swift') for name in ('SetupModel', 'SetupBackdrop', 'SetupView')]
        self.assertEqual(order, sorted(order))
        self.assertIn('-framework Metal -framework MetalKit', script)
        self.assertIn('packaging/WindowChrome.swift', sources)
        self.assertNotIn('packaging/WindowChromeCheck.swift', sources)  # its own @main

    def test_every_window_is_made_by_window_chrome(self):
        # A window or panel made any other way would show the grey title bar. Alerts, open/save
        # panels and popovers are system sheets without one and stay as they are.
        made = re.compile(r'\b(NSWindow|NSPanel|NSWindowController)\s*\(|\bWindowGroup\b|\.styleMask\s*=')
        offenders = []
        for path in sorted(PACKAGING.glob('*.swift')):
            if path.name in ('WindowChrome.swift',) or path.name.endswith('Check.swift'):
                continue
            for number, line in enumerate(path.read_text().splitlines(), 1):
                if made.search(line.split('//')[0]):
                    offenders.append(f'{path.name}:{number}: {line.strip()}')
        self.assertEqual(offenders, [], 'make windows with WindowChrome.window or WindowChrome.panel')
        made_here = [path.name for path in PACKAGING.glob('*.swift') if not path.name.endswith('Check.swift')
                     and ('WindowChrome.window(' in path.read_text() or 'WindowChrome.panel(' in path.read_text())]
        self.assertEqual(sorted(made_here), ['AgentsPanel.swift', 'DeveloperWindow.swift', 'EarendelWindow.swift', 'HelpWindow.swift', 'SettingsWindow.swift',
                                             'SetupPreview.swift', 'VerificationWindow.swift'])

    def test_earendel_colours_replace_the_system_blue(self):
        # The final logo's colours (assets/brand/final/brand.json) in the native views and on the
        # chat page, never the system accent blue and no longer copper; every palette value passes
        # WCAG AA on the app's backgrounds.
        offenders = []
        for path in sorted(PACKAGING.glob('*.swift')) + [PACKAGING / 'loader.js', PACKAGING / 'heavy-discovery.js']:
            if path.name.endswith('Check.swift'):
                continue
            for number, line in enumerate(path.read_text().splitlines(), 1):
                if re.search(r'controlAccentColor|systemBlue|#0a84ff|#0a7aff', line, re.I):
                    offenders.append(f'{path.name}:{number}')
        self.assertEqual(offenders, [])
        brand = json.loads((ROOT / 'assets/brand/final/brand.json').read_text())['palette']
        palette = (PACKAGING / 'Palette.swift').read_text()
        for name, value in brand.items():
            self.assertIn(f'static let {name} = rgb(0x{value[1:].lower()})', palette)
        chat = (PACKAGING / 'brand/chat.css').read_text() + (PACKAGING / 'loader.js').read_text()
        self.assertNotRegex(chat, r'9a5530|dba480|1d6670|7fc4cd')

        def luminance(value):
            channels = [((value >> shift) & 0xff) / 255 for shift in (16, 8, 0)]
            r, g, b = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
            return 0.2126 * r + 0.7152 * g + 0.0722 * b

        def contrast(a, b):
            high, low = sorted((luminance(a), luminance(b)), reverse=True)
            return (high + 0.05) / (low + 0.05)

        palette = (PACKAGING / 'Palette.swift').read_text()
        # Accent and fill are Impostazioni › Aspetto's choices (AccentChoice); Earendel's are the
        # default and are chat.css's own. Every other accent is measured by AppearanceCheck.swift.
        def value(name, case='earendel'):
            block = palette[palette.index(f'var {name}: Int {{'):]
            return re.search(rf'case \.{case}: return 0x([0-9a-f]{{6}})', block).group(1)
        self.assertIn('var fillLight: Int { self == .earendel ? 0x081321 : light }', palette)
        pairs = [(value('light'), value('dark')), ('081321', value('dark'))]
        self.assertEqual(pairs, [('1f5f7a', 'c7e6f3'), ('081321', 'c7e6f3')])
        css = (PACKAGING / 'brand/chat.css').read_text()
        for light, dark in pairs:
            self.assertIn(f'#{light}', css + (PACKAGING / 'loader.js').read_text())
            for background in (0xffffff, 0xf5f5f7, 0xececee):
                self.assertGreaterEqual(contrast(int(light, 16), background), 4.5, (light, hex(background)))
            for background in (0x171717, 0x1c1c1e, 0x262626):
                self.assertGreaterEqual(contrast(int(dark, 16), background), 4.5, (dark, hex(background)))

    def test_the_app_window_uses_the_chrome_and_the_workspace_layout(self):
        window = (ROOT / 'packaging/EarendelWindow.swift').read_text()
        self.assertIn('WindowChrome.window(', window)
        # Its one panel was the old Arc Heavy window, gone in final26 (point 10).
        self.assertIn('layoutWorkspace(root: root,', window)
        self.assertIn('panel.topAnchor.constraint(equalTo: root.safeAreaLayoutGuide.topAnchor)', window)

    def test_the_screen_names_neither_docker_nor_ollama(self):
        text = ''.join((PACKAGING / name).read_text() for name in ('SetupView.swift', 'SetupModel.swift', 'SetupBackdrop.swift'))
        strings = ' '.join(re.findall(r'"([^"\\]*)"', text))
        self.assertNotIn('Docker', strings)
        self.assertNotIn('Ollama', strings)

    def test_orbite_is_not_an_option(self):
        model = (PACKAGING / 'SetupModel.swift').read_text()
        self.assertIn('case nebulosa, polvere', model)
        self.assertNotIn('orbite', model.lower().replace('(orbite, 1, is not an option)', ''))

    def search_step(self, http_code):
        script = (ROOT / 'scripts/mac-setup.sh').read_text()
        function = re.search(r'^check_web_search\(\) \{\n.*?^\}\n', script, re.M | re.S).group(0)
        with tempfile.TemporaryDirectory() as directory:
            fake = Path(directory) / 'curl'
            fake.write_text('#!/bin/bash\n[[ "${@: -1}" == "$CHAT_URL/earendel/web/search?q=" ]] || exit 1\n'
                            f'printf %s {http_code}\n')
            fake.chmod(0o755)
            harness = ('note() { printf "%s\\n" "$1"; }\n'
                       'phase() { printf "EARENDEL_STAGE\\t%s\\t%s\\n" "$1" "$2"; }\n'
                       + function + 'check_web_search\n')
            out = subprocess.run(['/bin/bash', '-c', harness], capture_output=True, text=True, timeout=30,
                                 env={**os.environ, 'PATH': f'{directory}:/usr/bin:/bin',
                                      'CHAT_URL': 'http://127.0.0.1:12345'})
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.splitlines()

    def event(self, lines):
        self.assertEqual(lines[0], 'EARENDEL_STAGE\tsearch\tPreparo la ricerca web.')
        prefix, body = lines[1].split(' ', 1)
        self.assertEqual(prefix, 'EARENDEL_SETUP')
        event = json.loads(body)
        self.assertEqual(event['stage'], 'search')
        return event

    def test_an_empty_query_answered_400_means_ready(self):
        self.assertEqual(self.event(self.search_step(400))['phase'], 'done')

    def test_switched_off_or_unreachable_is_a_warning_not_a_failure(self):
        off = self.event(self.search_step(503))
        self.assertEqual((off['phase'], off['message']), ('warning', 'Ricerca web disattivata.'))
        down = self.event(self.search_step('000'))
        self.assertEqual((down['phase'], down['message']), ('warning', 'Ricerca web non disponibile adesso.'))

    def test_the_step_does_not_ask_which_host_runs(self):
        # The Python host left the bundle (2026-10-30): the step always runs.
        script = (ROOT / 'scripts/mac-setup.sh').read_text()
        function = re.search(r'^check_web_search\(\) \{\n.*?^\}\n', script, re.M | re.S).group(0)
        self.assertNotIn('task_host', function)


class FirstLogin(unittest.TestCase):
    """final26: «set password to …» is an AppleScript error (password is a reserved word), whose text,
    the admin password in it, went into the setup diagnostics that promise no credentials."""
    SECRET = '8a26823cb251b54780228634150b6d705b35'

    @staticmethod
    def setup_function(name):
        script = (ROOT / 'scripts/mac-setup.sh').read_text()

        def extract(function):
            return re.search(r'^' + function + r'\(\) \{\n.*?^\}\n', script, re.M | re.S).group(0)

        return extract('write_private_lines') + extract(name)

    def test_an_interrupted_first_credentials_write_can_be_retried(self):
        function = self.setup_function('write_env')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / '.env'
            env = dict(os.environ, ROOT=directory)

            def write(limit):
                return subprocess.run(['/bin/bash', '-c', 'set -eu\n' + limit + function + 'write_env Fixture\n'],
                                      env=env, capture_output=True, timeout=20)

            interrupted = write("trap '' XFSZ\nulimit -f 0\n")
            self.assertNotEqual(interrupted.returncode, 0)
            self.assertFalse(path.exists(), 'setup treats any existing .env as a completed write')
            retry = write('')
            self.assertEqual(retry.returncode, 0, retry.stderr)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertIn('WEBUI_ADMIN_NAME=Fixture\n', path.read_text())

    def test_an_interrupted_login_note_preserves_the_previous_note(self):
        function = self.setup_function('show_login')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'primo-accesso.txt'
            path.write_text('previous note')
            env = dict(os.environ, ROOT=directory, EARENDEL_WINDOW='1', email='test', admin='fixture')
            run = subprocess.run(['/bin/bash', '-c', "set -eu\ntrap '' XFSZ\nulimit -f 0\n" + function + 'show_login'],
                                 env=env, capture_output=True, timeout=20)
            self.assertNotEqual(run.returncode, 0)
            self.assertEqual(path.read_text(), 'previous note')

    def show_login(self, window):
        function = self.setup_function('show_login')
        with tempfile.TemporaryDirectory() as directory:
            calls = Path(directory) / 'calls'
            fake = Path(directory) / 'osascript'
            # As the real error did: the values it was given, on stderr, and a failure.
            fake.write_text(f'#!/bin/bash\ncat > "{directory}/script.applescript"\necho called >> "{calls}"\n'
                            'for value in "$@"; do echo "execution error: Can\u2019t set password to \\"$value\\". (-10006)" >&2; done\nexit 1\n')
            fake.chmod(0o755)
            harness = ('note() { printf "%s\\n" "$1"; }\n' + function
                       + f'ROOT="{directory}"; email=a@earendel.local; admin={self.SECRET}; show_login\n')
            env = {**os.environ, 'PATH': f'{directory}:/usr/bin:/bin'}
            env.pop('EARENDEL_WINDOW', None)
            if window:
                env['EARENDEL_WINDOW'] = '1'
            out = subprocess.run(['/bin/bash', '-c', harness], capture_output=True, text=True, timeout=30, env=env)
            applescript = (Path(directory) / 'script.applescript').read_text() if (Path(directory) / 'script.applescript').exists() else ''
            return out, calls.exists(), (Path(directory) / 'primo-accesso.txt').read_text(), applescript

    def test_the_password_never_reaches_the_output(self):
        for window in (False, True):
            out, _, saved, _ = self.show_login(window)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertNotIn(self.SECRET, out.stdout + out.stderr)
            self.assertIn(self.SECRET, saved)  # the file alone keeps it

    def test_the_app_window_gets_no_macos_dialog(self):
        self.assertFalse(self.show_login(window=True)[1])
        self.assertTrue(self.show_login(window=False)[1])

    @unittest.skipUnless(shutil.which('osacompile'), 'osacompile not installed')
    def test_the_dialog_script_compiles_without_the_reserved_word(self):
        applescript = self.show_login(window=False)[3]
        self.assertNotRegex(applescript, r'set password to')
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'login.applescript'
            source.write_text(applescript)
            built = subprocess.run(['osacompile', '-o', str(Path(directory) / 'login.scpt'), str(source)], capture_output=True, text=True, timeout=30)
        self.assertEqual(built.returncode, 0, built.stderr)


class FirstName(unittest.TestCase):
    """final26: the first start waited 201 s on a «Come ti chiami?» dialog that could hide behind the
    window. In the app's window nothing is asked: the macOS full name, else «Utente»."""

    def ask(self, full_name, window=True):
        script = (ROOT / 'scripts/mac-setup.sh').read_text()
        function = re.search(r'^ask_name\(\) \{\n.*?^\}\n', script, re.M | re.S).group(0)
        with tempfile.TemporaryDirectory() as directory:
            calls = Path(directory) / 'calls'
            (Path(directory) / 'osascript').write_text(f'#!/bin/bash\necho called >> "{calls}"\necho Utente\n')
            (Path(directory) / 'id').write_text(f'#!/bin/bash\n[ "$1" = -F ] && printf %s "{full_name}"\n')
            for name in ('osascript', 'id'):
                (Path(directory) / name).chmod(0o755)
            env = {**os.environ, 'PATH': f'{directory}:/usr/bin:/bin'}
            env.pop('EARENDEL_WINDOW', None)
            if window:
                env['EARENDEL_WINDOW'] = '1'
            out = subprocess.run(['/bin/bash', '-c', function + 'ask_name\n'], capture_output=True, text=True, timeout=30, env=env)
            self.assertEqual(out.returncode, 0, out.stderr)
            return out.stdout, calls.exists()

    def test_the_app_window_asks_nothing(self):
        self.assertEqual(self.ask('Ada Rossi'), ('Ada Rossi', False))

    def test_no_macos_name_gives_a_neutral_one(self):
        self.assertEqual(self.ask(''), ('Utente', False))


if __name__ == '__main__':
    unittest.main()

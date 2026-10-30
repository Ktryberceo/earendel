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
                                    str(PACKAGING / 'SetupModel.swift'), str(PACKAGING / 'SetupCheck.swift')],
                                   capture_output=True, text=True, timeout=300)
            self.assertEqual(built.returncode, 0, built.stderr)
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=30)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')

    def test_the_screen_checks_pass(self):
        sources = [str(PACKAGING / name) for name in
                   ('WindowChrome.swift', 'SetupModel.swift', 'SetupBackdrop.swift', 'SetupView.swift', 'SetupViewCheck.swift')]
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
                   ('WindowChrome.swift', 'SetupModel.swift', 'SetupBackdrop.swift', 'SetupView.swift',
                    'SetupLayoutCheck.swift')]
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
                   ('WindowChrome.swift', 'SetupModel.swift', 'SetupBackdrop.swift', 'SetupView.swift',
                    'Workspace.swift', 'WorkspaceViews.swift', 'WindowChromeCheck.swift')]
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'window-chrome-check'
            built = subprocess.run(['swiftc', '-parse-as-library', *TARGET, '-o', str(binary), *sources,
                                    '-framework', 'Cocoa', '-framework', 'Metal', '-framework', 'MetalKit'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')

    def test_the_preview_compiles(self):
        result = subprocess.run(['swiftc', '-typecheck', '-parse-as-library', *TARGET,
                                 *(str(PACKAGING / name) for name in
                                   ('WindowChrome.swift', 'SetupModel.swift', 'SetupBackdrop.swift', 'SetupView.swift',
                                    'SetupPreview.swift'))],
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

    def test_the_app_window_uses_the_chrome_and_the_workspace_layout(self):
        window = (ROOT / 'packaging/EarendelWindow.swift').read_text()
        self.assertIn('WindowChrome.apply(window)', window)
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

    def search_step(self, http_code, host='rust'):
        script = (ROOT / 'scripts/mac-setup.sh').read_text()
        function = re.search(r'^check_web_search\(\) \{\n.*?^\}\n', script, re.M | re.S).group(0)
        with tempfile.TemporaryDirectory() as directory:
            fake = Path(directory) / 'curl'
            fake.write_text(f'#!/bin/bash\nprintf %s {http_code}\n')
            fake.chmod(0o755)
            harness = ('note() { printf "%s\\n" "$1"; }\n'
                       'phase() { printf "EARENDEL_STAGE\\t%s\\t%s\\n" "$1" "$2"; }\n'
                       f'task_host() {{ printf "%s\\n" {host}; }}\n' + function + 'check_web_search\n')
            out = subprocess.run(['/bin/bash', '-c', harness], capture_output=True, text=True, timeout=30,
                                 env={**os.environ, 'PATH': f'{directory}:/usr/bin:/bin'})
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

    def test_the_python_host_skips_the_step(self):
        self.assertEqual(self.search_step(400, host='python'), [])


if __name__ == '__main__':
    unittest.main()

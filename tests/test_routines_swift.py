"""The Routine page (packaging/RoutinesView.swift): reading the host's routines, the Italian
wording, AA contrast in light and dark with the logo's colours only, and the layout of the list,
the empty state and the editor. RoutinesCheck.swift lays it out in a window that is never shown;
set EARENDEL_ROUTINES_RENDER to a directory to also get the PNGs. No app launch, no model, no
network. The host side is tested in host/crates/host/src/routines/."""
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
class RoutinesPage(unittest.TestCase):
    def test_list_editor_empty_state_and_contrast(self):
        sources = [str(PACKAGING / name) for name in
                   ('Palette.swift', 'SidebarControls.swift', 'RoutinesView.swift', 'L10n.swift', 'RoutinesCheck.swift')]
        render = os.environ.get('EARENDEL_ROUTINES_RENDER')
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'routines-check'
            built = subprocess.run(['swiftc', '-parse-as-library', *TARGET, '-o', str(binary), *sources,
                                    '-framework', 'Cocoa', '-framework', 'WebKit'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            ran = subprocess.run([str(binary), *([render] if render else [])], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')


class RoutinesWiring(unittest.TestCase):
    def test_the_build_the_sidebar_and_the_window_use_the_page(self):
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', (ROOT / 'scripts/build-mac-app.sh').read_text(), re.M)
        self.assertIn('packaging/RoutinesView.swift', sources)
        self.assertNotIn('packaging/RoutinesCheck.swift', sources)  # its own @main
        views = (PACKAGING / 'WorkspaceViews.swift').read_text()
        self.assertIn('SidebarActionRow(symbol: "clock.arrow.circlepath", title: L("Routine"), keys: [])', views)
        # The row sits under the other page rows, after Capacità (coordinator's order, 2026-10-30).
        self.assertIn('NSStackView(views: [newRow, agentsRow, artifactsRow, capabilitiesRow, routinesRow, memoryRow, terminalRow, connectorsRow])', views)
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.assertIn('.routines: { [weak self] in self?.showRoutines() }', window)
        self.assertIn('sidebar.onRoutines = ', (PACKAGING / 'WorkspacePages.swift').read_text())
        # The routines get every sign-in through setToken, not only the launch's (test_chat_sign_in).
        self.assertIn('startRoutines(token: token)', window)
        # Opening a chat leaves the page: navigating hides the page before the chat moves (other pages are hidden there too).
        self.assertRegex(window, r'private func navigate\(to path: String\) \{\n(?:[ \t]+[^\n]*\n)*?[ \t]+pages\.reveal\(nil\)\n(?:[ \t]+[^\n]*\n)*?[ \t]+let source = ')

    def test_runs_open_in_an_unseen_page_with_the_windows_scripts_and_report_back(self):
        page = (PACKAGING / 'RoutinesView.swift').read_text()
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        for route in ('"/claim"', '"/started"', '"/failed"'):
            self.assertIn(route, page)
        self.assertIn('URLQueryItem(name: "q", value: text)', page)
        self.assertIn('addUserScript(startupScript(session: LocalSession(token: token', window)
        self.assertIn('view.alphaValue = 0', window)
        # It carries the login: only the local chat, no downloads, no new windows.
        self.assertIn('view.navigationDelegate = self', page)
        self.assertIn('routineNavigationAllowed(action.request.url)', page)
        self.assertIn('windowFeatures: WKWindowFeatures) -> WKWebView? { nil }', page)

    def test_the_run_page_reports_its_chat_with_the_completion_request(self):
        # work-swift-app-2: the address became /c/<id> only after the answer, so the run's chat is read
        # from the completion request the page sends (its body names chat_id), whatever the model's speed.
        import json, shutil, subprocess, tempfile
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.assertIn('WKUserScript(source: RoutineRunner.chatScript, injectionTime: .atDocumentStart', window)
        self.assertIn('configuration.userContentController.add(routineRunner, name: RoutineRunner.chatMessage)', window)
        page = (PACKAGING / 'RoutinesView.swift').read_text()
        self.assertNotIn('age > 90', page)
        # Once the run reported its chat a dead page is never reloaded: its address is still /?q=<text>,
        # and loading it again would send the request a second time.
        died = page[page.index('func webViewWebContentProcessDidTerminate'):][:300]
        self.assertNotIn('reload()', died)
        node = shutil.which('node')
        if not node:
            self.skipTest('node missing')
        script = page.split('static let chatScript = """', 1)[1].split('"""', 1)[0]
        script = script.replace('\\(RoutineRunner.chatMessage)', 'earendelRoutineChat')
        harness = """
const posted = [], sent = [];
global.location = { href: 'http://127.0.0.1:47321/', origin: 'http://127.0.0.1:47321' };
global.window = { fetch: function(input, init) { sent.push(String(input)); return Promise.resolve('answer'); },
  webkit: { messageHandlers: { earendelRoutineChat: { postMessage: b => posted.push(b) } } } };
global.Request = class { constructor(url, init) { this.url = url; this.method = (init && init.method) || 'GET'; this.body = (init && init.body) || ''; }
  clone() { return this; } text() { return Promise.resolve(this.body); } };
SCRIPT
(async () => {
  const body = JSON.stringify({ chat_id: 'c-1', messages: [] });
  const answer = await window.fetch('/api/chat/completions', { method: 'POST', body });
  await window.fetch('/api/v1/chats/', {});
  await window.fetch('http://other.example/api/chat/completions', { method: 'POST', body });
  const asked = JSON.stringify({ chat_id: 'c-2' });
  await window.fetch(new Request('http://127.0.0.1:47321/api/chat/completions', { method: 'POST', body: asked }));
  await new Promise(done => setTimeout(done, 0));
  console.log(JSON.stringify({ posted, sent, answer }));
})();
""".replace('SCRIPT', script)
        with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as handle:
            handle.write(harness)
        ran = subprocess.run([node, handle.name], capture_output=True, text=True)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        seen = json.loads(ran.stdout.strip().splitlines()[-1])
        self.assertEqual(seen['posted'], [json.dumps({'chat_id': 'c-1', 'messages': []}, separators=(',', ':')),
                                          json.dumps({'chat_id': 'c-2'}, separators=(',', ':'))], f'a body string or a Request: {seen}')
        self.assertEqual(len(seen['sent']), 4, 'every request still goes out')
        self.assertEqual(seen['answer'], 'answer')


if __name__ == '__main__':
    unittest.main()

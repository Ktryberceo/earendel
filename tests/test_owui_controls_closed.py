"""Live 2026-11-30 (builds 197a969a to de314b63): Open WebUI's own Controls panel (Valves, System
Prompt, Advanced Params) stayed open on the right of every chat, beside Earendel's right-hand panel.
Open WebUI 0.11.4 stores it as localStorage.showControls and restores it at every load
(src/routes/(app)/+layout.svelte: `showControls.set(!$mobile ? localStorage.showControls === 'true' : false)`);
the app's WebKit store held showControls = "true". The window's document-start script (workspaceScript in
EarendelWindow.swift) runs before Open WebUI's layout: this runs that script's JavaScript as written, on a
store holding "true", then Open WebUI's own restore line."""
from pathlib import Path
import json
import re
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


def workspace_script():
    text = (ROOT / 'packaging/EarendelWindow.swift').read_text(encoding='utf-8')
    body = text[text.index('fileprivate func workspaceScript()'):]
    source = body[body.index('let source = """') + len('let source = """'):body.index('"""', body.index('let source = """') + 20)]
    # Swift's interpolations: the view mode, the sidebar line, the CSS, the avatar and appearance scripts.
    source = source.replace("\\(prefs.mode.rawValue)", 'simple')
    source = re.sub(r'\\\((?:native \? "[^"]*" : "")\)', '', source)
    source = re.sub(r'\\\([^\n]*\)', '', source)
    return source


class OpenWebUIControlsClosed(unittest.TestCase):
    def test_a_stored_open_controls_panel_starts_closed(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node not installed')
        script = ('const store = {showControls: "true", theme: "dark"};'
                  'const localStorage = {getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }};'
                  'const document = {documentElement: {setAttribute() {}}, createElement: () => ({}), head: {appendChild() {}}};'
                  + workspace_script() +
                  ';const $mobile = false; const showControls = !$mobile ? localStorage.showControls === "true" || store.showControls === "true" : false;'
                  'console.log(JSON.stringify({showControls, stored: store.showControls}));')
        out = json.loads(subprocess.run([node, '-e', script], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, {'showControls': False, 'stored': 'false'})


if __name__ == '__main__':
    unittest.main()

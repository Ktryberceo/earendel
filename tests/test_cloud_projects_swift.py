"""Progetti › «Consenti il cloud…» (packaging/DeveloperWindow.swift, design docs/design/cloud-tools.md
§4): the window reads and sets each project's consent on the host's /earendel/cloud/projects, and
asks before giving it with the folder that would leave the Mac; withdrawing needs no question.
The window itself is compiled by test_web_console.py; the host side is tested in
host/crates/host/src/cloud_projects.rs. No app launch, no model, no network."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CloudConsentInProgetti(unittest.TestCase):
    def setUp(self):
        self.window = (ROOT / 'packaging/DeveloperWindow.swift').read_text()
        self.host = (ROOT / 'host/crates/host/src/cloud_projects.rs').read_text()

    def test_the_window_uses_the_hosts_route(self):
        route = re.search(r'pub const ROUTE: &str = "([^"]+)";', self.host).group(1)
        self.assertEqual(route, '/earendel/cloud/projects')
        self.assertIn('"http://127.0.0.1:47321' + route + '"', self.window)
        self.assertIn('["project": project.id, "allow": allow]', self.window)

    def test_consent_is_asked_with_the_folder_and_withdrawal_is_immediate(self):
        toggle = self.window[self.window.index('@objc private func toggleCloud()'):]
        toggle = toggle[:toggle.index('/// `/earendel/cloud/projects` on the host')]
        self.assertIn('if current.allowed { send(false); return }', toggle)
        self.assertIn('confirm(L("Far lavorare un modello cloud su questo progetto?")', toggle)
        self.assertIn('\\(current.folder)', toggle)
        self.assertIn('cloudButton] { button.target = self }', self.window)


if __name__ == '__main__':
    unittest.main()

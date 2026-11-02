"""The Artifacts page (packaging/ArtifactsPage.swift) over GET /earendel/artifacts: rows from the
host's receipts, tabs by kind, search, empty states, preview kinds, links refused and AA contrast.
ArtifactsCheck.swift lays it out in a window that is never shown; set EARENDEL_ARTIFACTS_RENDER to
a directory to also get the page, a preview open and the empty state, light and dark. No app
launch, no model, no network."""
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
class ArtifactsPage(unittest.TestCase):
    def test_rows_tabs_search_empty_states_preview_and_contrast(self):
        sources = [str(PACKAGING / name) for name in
                   ('WindowChrome.swift', 'Palette.swift', 'ArcActivity.swift', 'SidebarControls.swift', 'Workspace.swift',
                    'Downloads.swift', 'Avatars.swift', 'CloudModels.swift', 'WorkspaceViews.swift', 'ArtifactsPage.swift', 'L10n.swift', 'ArtifactsCheck.swift')]
        render = os.environ.get('EARENDEL_ARTIFACTS_RENDER')
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'artifacts-check'
            built = subprocess.run(['swiftc', '-parse-as-library', *TARGET, '-o', str(binary), *sources,
                                    '-framework', 'Cocoa', '-framework', 'WebKit', '-framework', 'PDFKit'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            ran = subprocess.run([str(binary), *([render] if render else [])], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')


class ArtifactsWiring(unittest.TestCase):
    def test_the_build_the_sidebar_and_the_window_open_the_page(self):
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', (ROOT / 'scripts/build-mac-app.sh').read_text(), re.M)
        self.assertLess(sources.index('packaging/WorkspaceViews.swift'), sources.index('packaging/ArtifactsPage.swift'))
        self.assertNotIn('packaging/ArtifactsCheck.swift', sources)  # its own @main
        views = (PACKAGING / 'WorkspaceViews.swift').read_text()
        self.assertIn('SidebarActionRow(symbol: "square.stack.3d.up", title: L("Artefatti"), keys: [])', views)
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.assertIn('attachArtifactsPage(root: root, over: view, client: client)', window)
        # The row goes through WorkspacePages (one page at a time; test_workspace_pages.py drives it).
        self.assertIn('.artifacts: { [weak self] in self?.artifactsPage?.isHidden = false', window)
        self.assertIn('sidebar.onArtifacts = ', (PACKAGING / 'WorkspacePages.swift').read_text())
        page = (PACKAGING / 'ArtifactsPage.swift').read_text()
        # Data from the host only; the preview of a web page never runs it.
        self.assertIn('"/earendel/artifacts"', page)
        self.assertIn('allowsContentJavaScript = false', page)
        self.assertIn('.nonPersistent()', page)
        self.assertNotRegex(page, r'/api/v1/chats/[^"]*messages')


if __name__ == '__main__':
    unittest.main()

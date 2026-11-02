"""The work window's size limits (packaging/WindowLimitsCheck.swift, built with every app source but
EarendelWindow.swift): with the sidebar, the project panel and every page that takes the chat's place,
the content never needs more width than the window's minimum, and a frame saved larger than the
screen comes back inside it. Live on final22: 1646 pt on a 1280 pt screen, never below 1459.
No app launch, no host, no model."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
class WindowLimits(unittest.TestCase):
    def test_the_window_never_needs_more_than_its_minimum(self):
        sources = [s for s in re.findall(r'^\s+(packaging/\w+\.swift) \\$', (ROOT / 'scripts/build-mac-app.sh').read_text(), re.M)
                   if s != 'packaging/EarendelWindow.swift']
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'window-limits-check'
            built = subprocess.run(['swiftc', '-parse-as-library', '-target', 'arm64-apple-macosx13.0', '-o', str(binary),
                                    *sources, 'packaging/WindowLimitsCheck.swift'],
                                   cwd=ROOT, capture_output=True, text=True, timeout=900)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=120, cwd=directory)
        self.assertEqual(ran.returncode, 0, ran.stderr[-4000:])
        self.assertEqual(ran.stdout.strip(), 'PASS')

    def test_the_window_fits_its_saved_frame_to_the_screen(self):
        window = (ROOT / 'packaging/EarendelWindow.swift').read_text()
        autosave = window.index('window.setFrameAutosaveName("EarendelChat")')
        # The saved size, fitted to the screen the person is on (WindowChrome.place → placeWindow).
        fit = window.index('WindowChrome.place(window)')
        self.assertLess(autosave, fit)
        views = (ROOT / 'packaging/WorkspaceViews.swift').read_text()
        self.assertEqual(views.count('columnWidth('), 4)
        for name in ('CapabilitiesPage', 'ConnectorsPage', 'MemoryPage', 'TerminalPage', 'ArtifactsPage', 'WorkspacePages'):
            self.assertIn('pageTrailing(', (ROOT / f'packaging/{name}.swift').read_text(), name)



class WindowPlacement(unittest.TestCase):
    def test_no_window_is_centred_by_appkit(self):
        # final26: center() followed a saved frame or AppKit's main screen onto the other display;
        # every window opens through WindowChrome.place (placeWindow, checked in WorkspaceCheck).
        for source in sorted((ROOT / 'packaging').glob('*.swift')):
            if source.name.endswith(('Check.swift', 'Preview.swift')):
                continue
            self.assertNotIn('.center()', source.read_text(), source.name)

if __name__ == '__main__':
    unittest.main()

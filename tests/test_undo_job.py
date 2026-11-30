"""Annulla questo lavoro (packaging/UndoJob.swift): the native app asks the host which files Arc's
last job changed (POST /earendel/projects/review), shows them with their differences, asks before
anything changes, then restores (POST /earendel/projects/review/restore). UndoJobCheck.swift checks
the texts for every host answer and the sheet's contents, in a window that is never shown. Live
case: final17, a routine overwrote main.py of a project and nothing in the app could undo it.
No app launch, no model, no network."""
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
class UndoJob(unittest.TestCase):
    def test_review_texts_refusals_and_the_sheet(self):
        sources = [str(PACKAGING / name) for name in
                   ('WindowChrome.swift', 'Palette.swift', 'DeveloperWindow.swift', 'ArcSettings.swift', 'UndoJob.swift', 'EngineAddress.swift', 'L10n.swift', 'UndoJobCheck.swift')]
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'undo-check'
            built = subprocess.run(['swiftc', '-parse-as-library', *TARGET, '-o', str(binary), *sources,
                                    '-framework', 'Cocoa', '-framework', 'WebKit'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            env = dict(os.environ, EARENDEL_LANGUAGE='it', EARENDEL_L10N_DIR=str(PACKAGING / 'en.lproj'))
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')


class UndoJobWiring(unittest.TestCase):
    def test_the_app_offers_undo_in_the_chat_and_in_progetti(self):
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', (ROOT / 'scripts/build-mac-app.sh').read_text(), re.M)
        self.assertIn('packaging/UndoJob.swift', sources)
        self.assertLess(sources.index('packaging/DeveloperWindow.swift'), sources.index('packaging/UndoJob.swift'))
        self.assertNotIn('packaging/UndoJobCheck.swift', sources)  # its own @main
        undo = (PACKAGING / 'UndoJob.swift').read_text()
        self.assertIn('"/review"', undo)
        self.assertIn('"/review/restore"', undo)
        # The chat: the project chip of the status bar opens a menu with the undo.
        self.assertIn('var onProject: ((NSView) -> Void)?', (PACKAGING / 'WorkspaceViews.swift').read_text())
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.assertIn('statusBar.onProject = { [weak self] view in self?.showProjectMenu(view) }', window)
        self.assertIn('L("Annulla questo lavoro…")', window)
        # Progetti: a button beside Ricetta.
        developer = (PACKAGING / 'DeveloperWindow.swift').read_text()
        self.assertIn('NSButton(title: L("Annulla questo lavoro…")', developer)
        self.assertIn('undoButton.action = #selector(undoLastJob)', developer)


if __name__ == '__main__':
    unittest.main()

"""The first start on a new Mac (packaging/FirstRunCheck.swift), in Italian and in English: no models,
a slow and a stalled download, no network, a disk too small, Arc Light that does not fit in memory,
a download resumed after a quit. Set EARENDEL_FIRST_RUN_RENDER to a directory to also get a PNG
of each scenario. No app launch, no model, no network."""
import os
import re
import sys
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'
SOURCES = ('WindowChrome.swift', 'Palette.swift', 'SetupModel.swift', 'SetupBackdrop.swift', 'SetupControls.swift', 'SetupView.swift',
           'L10n.swift', 'FirstRunCheck.swift')


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
class FirstRun(unittest.TestCase):
    def test_every_scenario_in_both_languages(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'first-run-check'
            built = subprocess.run(['swiftc', '-parse-as-library', '-target', 'arm64-apple-macosx13.0', '-o', str(binary),
                                    *[str(PACKAGING / name) for name in SOURCES],
                                    '-framework', 'Cocoa', '-framework', 'Metal', '-framework', 'MetalKit'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            for language in ('it', 'en'):
                env = dict(os.environ, EARENDEL_LANGUAGE=language, EARENDEL_L10N_DIR=str(PACKAGING / 'en.lproj'))
                ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=120, env=env)
                self.assertEqual(ran.returncode, 0, f'{language}: {ran.stderr}')
                self.assertEqual(ran.stdout.strip(), 'PASS', language)


class Language(unittest.TestCase):
    """test_i18n skips every `case` line (switch patterns); a `case .x: return "…"` is a text a
    person reads. In the first start's files none is left outside L(…)."""

    FILES = ('SetupModel.swift', 'SetupView.swift', 'SetupControls.swift', 'Onboarding.swift', 'OnboardingView.swift',
             'OnboardingApps.swift', 'LayoutPresets.swift')

    def test_no_italian_returned_from_a_case(self):
        sys.path.insert(0, str(ROOT / 'scripts'))
        import i18n_strings
        left = []
        for name in self.FILES:
            src = (PACKAGING / name).read_text()
            lines = src.split('\n')
            for lit in i18n_strings.swift_literals(src):
                line = lines[lit.line - 1]
                if i18n_strings._wrapped(src, lit) or i18n_strings.KEEP in line or not re.match(r'\s*case\b', line):
                    continue
                before = src[src.rfind('\n', 0, lit.start) + 1:lit.start]
                if re.search(r'return\s*$|\?\s*$|:\s*$', before) and not re.match(r'\s*case\s*$', before) and 'return' in before \
                        and i18n_strings.italianish(lit.probe, before):
                    left.append(f'{name}:{lit.line}: {lit.text}')
        self.assertEqual(left, [])


class BuildWiring(unittest.TestCase):
    def test_the_check_is_not_in_the_app(self):
        self.assertNotIn('packaging/FirstRunCheck.swift', (ROOT / 'scripts/build-mac-app.sh').read_text())  # its own @main


if __name__ == '__main__':
    unittest.main()

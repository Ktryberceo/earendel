"""Earendel in English (docs/i18n.md): the native app's and the chat page's texts have an English
entry in packaging/en.lproj/Localizable.strings, keyed by their Italian; no Italian-looking text
is left outside L(…); the entries keep their values; L10nCheck.swift runs in both languages.
No app launch, no model, no network."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'
sys.path.insert(0, str(ROOT / 'scripts'))
import i18n_strings  # noqa: E402

PLACEHOLDER = re.compile(r'%(?:(\d+)\$)?@')


def placeholders(text: str) -> int:
    """How many values a text takes: %@ in order, or the highest %N$@."""
    found = PLACEHOLDER.findall(text.replace('%%', ''))
    positional = [int(n) for n in found if n]
    return max(positional) if positional else len(found)


@unittest.skipUnless(shutil.which('plutil'), 'plutil (macOS) not installed')
class Table(unittest.TestCase):
    def setUp(self):
        self.table = i18n_strings.table()
        self.used = i18n_strings.used_keys()

    def test_every_text_the_code_uses_has_english(self):
        missing = {key: where for key, where in self.used.items() if key not in self.table}
        self.assertEqual(missing, {}, 'add these to packaging/en.lproj/Localizable.strings '
                                      '(python3 scripts/i18n_strings.py pending …)')

    def test_no_entry_is_left_that_the_code_no_longer_uses(self):
        unused = sorted(key for key in self.table if key not in self.used)
        self.assertEqual(unused, [], 'remove these entries: no L("…") or t("…") uses them any more')

    def test_every_english_text_takes_the_same_values(self):
        wrong = {key: value for key, value in self.table.items() if placeholders(key) != placeholders(value)}
        self.assertEqual(wrong, {})

    def test_no_italian_text_outside_L(self):
        left = [f'{path.name}:{lit.line}: {lit.text}' for path in i18n_strings.app_sources()
                for lit in i18n_strings.unwrapped(path)]
        self.assertEqual(left, [], 'write these as L("…"), or end the line with // i18n: keep and say why')

    def test_the_chat_page_texts_have_english(self):
        page = i18n_strings.table(i18n_strings.LOADER_TABLE)
        used = set(i18n_strings.loader_keys())
        self.assertEqual(sorted(used - set(page)), [], 'add these to packaging/en.lproj/Loader.strings')
        self.assertEqual(sorted(set(page) - used), [], 'remove these from Loader.strings: loader.js no longer uses them')
        names = re.compile(r'\{\{(\w+)\}\}')
        self.assertEqual({k: v for k, v in page.items() if sorted(names.findall(k)) != sorted(names.findall(v))}, {})

    def test_the_microphone_prompt_is_in_english_too(self):
        info = i18n_strings.table(PACKAGING / 'en.lproj' / 'InfoPlist.strings')
        self.assertIn('microphone', info['NSMicrophoneUsageDescription'])


class Keys(unittest.TestCase):
    def test_keys_are_built_as_swift_builds_them(self):
        src = 'L("Elimina «\\(name)» al \\(Int(x * 100)) %")\nL("Annulla", context: "undo")\nfoo("Chiudi")\n'
        path = Path(tempfile.mkdtemp()) / 'Sample.swift'
        path.write_text(src)
        self.assertEqual(i18n_strings.swift_keys(path), ['Elimina «%@» al %@ %%', 'Annulla #undo'])
        self.assertEqual([lit.text for lit in i18n_strings.unwrapped(path)], ['Chiudi'])

    def test_the_build_ships_both_languages(self):
        build = (ROOT / 'scripts' / 'build-mac-app.sh').read_text()
        self.assertIn('packaging/L10n.swift', build)
        self.assertIn('cp packaging/en.lproj/*.strings', build)
        info = (PACKAGING / 'Info.plist').read_text()
        self.assertRegex(info, r'<key>CFBundleLocalizations</key>\s*<array>\s*<string>it</string>\s*<string>en</string>')
        self.assertNotIn('packaging/L10nCheck.swift', build)  # its own @main

    def test_the_language_reaches_the_chat_and_the_host(self):
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.assertIn('L10n.bootstrap()', window)
        self.assertIn("localStorage.setItem('locale', '\\(preferredLocale())');", window)
        self.assertIn('settings.onRestart = { relaunch() }', window)
        self.assertIn('window.__earendelEN = \\(L10n.loaderTableJSON())', window)


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
class Check(unittest.TestCase):
    def test_both_languages(self):
        sources = [str(PACKAGING / name) for name in ('WindowChrome.swift', 'HelpWindow.swift', 'L10n.swift', 'L10nCheck.swift')]
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'l10n-check'
            built = subprocess.run(['swiftc', '-parse-as-library', '-target', 'arm64-apple-macosx13.0', '-o', str(binary), *sources,
                                    '-framework', 'Cocoa'], capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            for language in ('it', 'en'):
                env = dict(os.environ, EARENDEL_LANGUAGE=language, EARENDEL_L10N_DIR=str(PACKAGING / 'en.lproj'))
                ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60, env=env)
                self.assertEqual(ran.returncode, 0, f'{language}: {ran.stderr}')
                self.assertIn(f'ok ({language})', ran.stdout)


if __name__ == '__main__':
    unittest.main()

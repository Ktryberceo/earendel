"""No tracked file carries an unfinished merge, and the app build refuses to package one.

Live 2026-11-30 (dist-alpha-f855f37d): the build was made while a merge of fix/file-quality was stopped
on a conflict in packaging/loader.js. The bundled loader had «<<<<<<< HEAD» at line 86, so the whole
script failed to parse and none of Earendel's page sections ran: the composer showed Open WebUI's stock
«+» menu without «Project» and the reasoning picker, the reasoning was drawn open, and a file's dialog
opened on «No content»."""
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARKER = re.compile(rb'^(?:<<<<<<< |=======$|>>>>>>> )', re.M)


def markers(data):
    return [data[:m.start()].count(b'\n') + 1 for m in MARKER.finditer(data)]


class MergeMarkers(unittest.TestCase):
    def test_the_check_finds_a_conflict(self):
        self.assertEqual(markers(b'a\n<<<<<<< HEAD\nb\n=======\nc\n>>>>>>> fix/x\n'), [2, 4, 6])
        self.assertEqual(markers(b'a\n======== not one\n<<<<<<<HEAD\n'), [])

    def test_no_tracked_file_has_a_conflict(self):
        listed = subprocess.run(['git', 'ls-files', '-z'], cwd=ROOT, capture_output=True, check=True).stdout
        found = []
        for name in filter(None, listed.decode().split('\0')):
            path = ROOT / name
            if not path.is_file():
                continue
            data = path.read_bytes()
            if b'\0' in data[:8192]:
                continue
            lines = markers(data)
            if lines:
                found.append(f'{name}: lines {lines}')
        self.assertEqual(found, [], 'unfinished merge in tracked files')

    def test_the_build_stops_on_an_unfinished_merge_or_a_loader_that_does_not_parse(self):
        build = (ROOT / 'scripts/build-mac-app.sh').read_text()
        guard = build.index('git diff --name-only --diff-filter=U')
        self.assertLess(guard, build.index('cp packaging/loader.js'))
        self.assertLess(build.index('node --check packaging/loader.js'), build.index('cp packaging/loader.js'))
        self.assertLess(build.index('node --check packaging/chat-cards.js'), build.index('cp packaging/chat-cards.js'))


if __name__ == '__main__':
    unittest.main()

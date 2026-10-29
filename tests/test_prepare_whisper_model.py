"""prepare_whisper_model.py: the pinned faster-whisper model the native chat transcribes with offline.

Fake files stand in for the model; the network is never used (the download function is replaced).
"""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import prepare_whisper_model as whisper

FILES = {'config.json': b'{"x": 1}', 'model.bin': b'weights', 'tokenizer.json': b'{}', 'vocabulary.txt': b'a\nb\n'}


def pins():
    return [{'file': name, 'bytes': len(body), 'sha256': hashlib.sha256(body).hexdigest()} for name, body in FILES.items()]


class PrepareWhisperModel(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.cache = self.temp / 'cache'
        self.output = self.temp / 'Resources/whisper/faster-whisper-base'
        self.fetched = []
        patcher = patch.object(whisper, 'FILES', pins())
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_fetch(self, bodies=FILES):
        def fetch(url, dest):
            self.fetched.append(url)
            dest.write_bytes(bodies[url.rsplit('/', 1)[1]])
        return patch.object(whisper, 'fetch', fetch)

    def test_the_model_is_pinned_to_a_revision_and_checked(self):
        self.assertRegex(whisper.REVISION, r'^[0-9a-f]{40}$')
        self.assertEqual(whisper.LICENSE, 'MIT')
        real = {row['file'] for row in whisper.PINNED}
        self.assertEqual(real, set(FILES))
        for row in whisper.PINNED:
            self.assertRegex(row['sha256'], r'^[0-9a-f]{64}$')
            self.assertGreater(row['bytes'], 0)

    def test_download_verify_and_install(self):
        with self.fake_fetch():
            whisper.prepare(self.output, self.cache)
        for name, body in FILES.items():
            self.assertEqual((self.output / name).read_bytes(), body)
        self.assertTrue((self.output / 'LICENSE.txt').is_file())
        self.assertTrue(all(whisper.REVISION in url for url in self.fetched))
        # A second run uses the cache: nothing is fetched again.
        self.fetched.clear()
        other = self.temp / 'other'
        with self.fake_fetch():
            whisper.prepare(other, self.cache)
        self.assertEqual(self.fetched, [])

    def test_a_wrong_file_is_refused_and_nothing_is_installed(self):
        bad = dict(FILES, **{'model.bin': b'weightz'})
        with self.fake_fetch(bad), self.assertRaises(whisper.ModelError):
            whisper.prepare(self.output, self.cache)
        self.assertFalse(self.output.exists())
        self.assertFalse((self.cache / 'model.bin').exists(), 'a bad download is not kept in the cache')

    def test_offline_needs_the_cache(self):
        with self.fake_fetch(), self.assertRaises(whisper.ModelError):
            whisper.prepare(self.output, self.cache, offline=True)
        self.assertEqual(self.fetched, [])

    def test_an_existing_model_folder_is_replaced_whole(self):
        self.output.mkdir(parents=True)
        (self.output / 'stale').write_text('x')
        with self.fake_fetch():
            whisper.prepare(self.output, self.cache)
        self.assertFalse((self.output / 'stale').exists())
        self.assertEqual(sorted(p.name for p in self.output.iterdir()), sorted([*FILES, 'LICENSE.txt']))


if __name__ == '__main__':
    unittest.main()

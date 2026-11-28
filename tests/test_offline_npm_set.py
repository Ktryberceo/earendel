"""The offline npm set the engine downloads at first start (scripts/offline-packages/npm).

collaudo-livelli l4, 2026-11-27: an Express job that tests its routes ran `npm install --save-dev jest
supertest`; supertest was not in the set, npm installs all or nothing, and the job gave up jest too.
Every package the lock pins for this Mac must have its source with the same integrity and a SHA-256,
so the mirror (host/crates/engine/src/mirror.rs) can fetch and check it."""
import json
import re
import unittest
from pathlib import Path

NPM = Path(__file__).resolve().parents[1] / 'scripts/offline-packages/npm'


def for_this_mac(entry):
    oses, cpus = entry.get('os'), entry.get('cpu')
    ok_os = not oses or any(o == 'darwin' or (o.startswith('!') and o != '!darwin') for o in oses)
    ok_cpu = not cpus or any(c == 'arm64' or (c.startswith('!') and c != '!arm64') for c in cpus)
    return ok_os and ok_cpu


class OfflineNpmSet(unittest.TestCase):
    def setUp(self):
        self.package = json.loads((NPM / 'package.json').read_text())
        self.lock = json.loads((NPM / 'package-lock.json').read_text())
        self.sources = json.loads((NPM / 'sources-npm.json').read_text())

    def test_route_tests_for_express_can_be_installed(self):
        pinned = self.package['devDependencies'].get('supertest', '')
        self.assertRegex(pinned, r'^\d+\.\d+\.\d+$', 'pinned at an exact version, as the others')
        self.assertEqual(self.lock['packages']['']['devDependencies']['supertest'], pinned)
        self.assertEqual(self.lock['packages']['node_modules/supertest']['version'], pinned)
        self.assertIn('node_modules/supertest', {s['path'] for s in self.sources})

    def test_every_package_pinned_for_this_mac_has_a_checked_source(self):
        by_url = {s['url']: s for s in self.sources}
        for path, entry in self.lock['packages'].items():
            if not path or 'resolved' not in entry or not for_this_mac(entry):
                continue
            source = by_url.get(entry['resolved'])
            self.assertIsNotNone(source, path)
            self.assertEqual(source['integrity'], entry['integrity'], path)
            self.assertRegex(source['sha256'], r'^[0-9a-f]{64}$', path)
            self.assertGreater(source['size'], 0, path)
        for name, version in {**self.package['dependencies'], **self.package['devDependencies']}.items():
            self.assertEqual(self.lock['packages'][f'node_modules/{name}']['version'], version, name)
            self.assertTrue(re.match(r'^\d', version), name)


if __name__ == '__main__':
    unittest.main()

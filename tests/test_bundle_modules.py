"""Every project module the app imports is copied into the bundle (2026-10-20: the app lacked
developer_acceptance.py, so the first native project request died at finish)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class BundleModules(unittest.TestCase):
    def test_every_imported_project_module_is_copied(self):
        build = (ROOT / 'scripts/build-mac-app.sh').read_text()
        copied = set(re.findall(r'cp scripts/([a-z_]+\.py) ', build)) | set(re.findall(r'cp scripts/\{([^}]*)\}', build))
        listed = set(re.findall(r'^\s+([a-z_]+\.py)$', build, re.M))
        bundled = copied | listed
        imported = set()
        for path in (ROOT / 'scripts').glob('developer_*.py'):
            for name in re.findall(r'^\s*(?:import|from) ([a-z_]+)', path.read_text(), re.M):
                if (ROOT / 'scripts' / (name + '.py')).is_file():
                    imported.add(name + '.py')
        missing = sorted(name for name in imported if name not in bundled and name not in build)
        self.assertEqual(missing, [])

    def test_every_host_support_file_is_required_in_the_bundle(self):
        # Seeded helpers (leggi_dati.py, leggi_dati.js) must reach the app, or projects start without them.
        build = (ROOT / 'scripts/build-mac-app.sh').read_text()
        listed = set(re.findall(r'^\s+(developer-support/\S+)$', build, re.M))
        support = {f'developer-support/{p.name}' for p in (ROOT / 'scripts/developer-support').iterdir() if p.is_file()}
        self.assertEqual(sorted(support - listed), [])


if __name__ == '__main__':
    unittest.main()

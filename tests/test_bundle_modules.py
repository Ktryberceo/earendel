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


if __name__ == '__main__':
    unittest.main()

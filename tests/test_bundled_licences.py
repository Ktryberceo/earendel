"""The release inventory covers actual package versions and loadable files."""
import importlib.util
import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("licences", ROOT / "packaging" / "licences.py")
licences = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(licences)


class BundledLicenceTests(unittest.TestCase):
    def test_unlisted_wheel_and_binary_are_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            resources = Path(folder)
            info = resources / "open-webui/site-packages/extra-1.dist-info"
            info.mkdir(parents=True)
            (info / "METADATA").write_text("Name: extra\nVersion: 1\n")
            (resources / "extra").write_bytes(bytes.fromhex("cffaedfe") + bytes(24))
            errors = licences.missing_entries(resources, {}, set())
            self.assertIn("wheel extra 1", errors)
            self.assertIn("file extra", errors)

    def test_new_crate_version_requires_its_own_entry(self):
        rows = {("crate", "crate-a", "1.0")}
        self.assertEqual(licences.missing_crates(rows, {"crate-a v1.1", "crate-a v1.0"}),
                         ["crate crate-a 1.1"])

    def test_proc_macro_marker_does_not_exempt_registry_packages(self):
        self.assertEqual(licences.missing_crates(set(), {"derive v1.0 (proc-macro)"}),
                         ["crate derive 1.0"])

    def test_every_pinned_chat_wheel_has_an_entry(self):
        rows = licences.read_table(licences.RELEASE / "components.tsv")
        names = {(re.sub(r"[-_.]+", "-", row["component"].lower()), row["version"])
                 for row in rows if row["kind"] == "wheel"}
        requirements = (ROOT / "packaging/open-webui/requirements.txt").read_text()
        for name, version in re.findall(r"^([\w.-]+)==([^ \\;\n]+)", requirements, re.MULTILINE):
            with self.subTest(name=name):
                self.assertIn((re.sub(r"[-_.]+", "-", name.lower()), version), names)

    def test_checked_in_notices_resolve(self):
        self.assertEqual(licences.check_notice_archive(ROOT / "docs/third-party/release"), [])

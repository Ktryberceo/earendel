"""The release inventory covers actual package versions and loadable files."""
import importlib.util
import re
import struct
import tempfile
import zipfile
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

    def test_unknown_data_only_component_and_framework_are_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            contents = Path(folder) / "Contents"
            asset = contents / "Resources" / "vendor" / "dictionary.dat"
            framework = contents / "Frameworks" / "Extra.framework" / "Extra"
            for path in (asset, framework):
                path.parent.mkdir(parents=True)
                path.write_bytes(b"payload")
            self.assertCountEqual(licences.bundle_paths(contents),
                                  ["Resources/vendor/dictionary.dat", "Frameworks/Extra.framework/Extra"])

    def test_changed_prebundled_javascript_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            file = root / "app.js"
            file.write_text("updated library")
            self.assertEqual(licences.changed_frontend(root, {"app.js": "old"}),
                             ["changed browser payload app.js"])

    def test_native_code_change_is_detected_independently_of_signing_data(self):
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / "library.dylib"
            # One 64-bit segment and section, followed by four code bytes and a signature.
            segment = struct.pack("<II16sQQQQIIII", 0x19, 152, b"__TEXT", 0, 0, 0, 0, 0, 0, 1, 0)
            section = struct.pack("<16s16sQQIIIIIIII", b"__text", b"__TEXT", 0, 4, 184,
                                  0, 0, 0, 0, 0, 0, 0)
            header = struct.pack("<8I", 0xfeedfacf, 0x100000c, 0, 6, 1, 152, 0, 0)
            prefix = header + segment + section
            binary.write_bytes(prefix + b"code" + b"signature")
            original = licences.native_code_hash(binary)
            binary.write_bytes(prefix + b"code" + b"another signature")
            self.assertEqual(licences.native_code_hash(binary), original)
            binary.write_bytes(prefix + b"edit" + b"another signature")
            self.assertNotEqual(licences.native_code_hash(binary), original)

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

    def test_a_component_without_a_notice_fails_the_archive_check(self):
        with tempfile.TemporaryDirectory() as folder:
            release = Path(folder)
            (release / "components.tsv").write_text("component\tnotices\nmissing\t\n")
            with zipfile.ZipFile(release / "notices.zip", "w"):
                pass
            self.assertIn("unresolved notice missing", licences.check_notice_archive(release))

    def test_published_bundle_must_contain_the_reviewed_notices(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            resources, release = base / "Resources", base / "review"
            release.mkdir()
            (release / "NOTICE.md").write_bytes(b"terms")
            target = resources / "licenses/release/NOTICE.md"
            target.parent.mkdir(parents=True)
            self.assertTrue(licences.missing_packaged_notices(resources, release))
            target.write_bytes(b"wrong")
            self.assertTrue(licences.missing_packaged_notices(resources, release))
            target.write_bytes(b"terms")
            self.assertEqual(licences.missing_packaged_notices(resources, release), [])

    def test_checked_in_notices_resolve(self):
        self.assertEqual(licences.check_notice_archive(ROOT / "docs/third-party/release"), [])

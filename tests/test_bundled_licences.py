"""The release inventory covers actual package versions and loadable files."""
import gzip
import hashlib
import importlib.util
import json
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

    def test_removed_wheel_is_reported_even_if_its_notice_still_exists(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(licences.missing_entries(Path(folder), {("wheel", "old", "1")}, set()),
                             ["unshipped wheel old 1"])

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

    def test_packaged_wheel_directories_match_the_catalog(self):
        with gzip.open(licences.RELEASE / "bundle-paths.txt.gz", "rt") as paths:
            shipped = {match.groups() for path in paths
                       if (match := re.search(r"/([^/]+)-([^/-]+)\.dist-info/METADATA$", path.rstrip()))}
        components = licences.read_table(licences.RELEASE / "components.tsv")
        def normalize(name):
            return re.sub(r"[-_.]+", "-", name.lower())

        self.assertEqual({(normalize(name), version) for name, version in shipped},
                         {(normalize(row["component"]), row["version"]) for row in components
                          if row["kind"] == "wheel"})

    def test_every_payload_distribution_has_a_notice_entry(self):
        catalog = licences.read_table(licences.RELEASE / "components.tsv")
        owners = {" ".join((row["kind"], row["component"], row["version"])) for row in catalog
                  if row["notices"]}
        owners.add("Earendel repository / build-mac-app.sh")
        for table in ("files.tsv", "macho.tsv"):
            for row in licences.read_table(licences.RELEASE / table):
                for owner in row["distribution"].split(" | "):
                    self.assertIn(owner, owners, row["path"])

    def test_checked_in_notices_resolve(self):
        self.assertEqual(licences.check_notice_archive(ROOT / "docs/third-party/release"), [])


class CodeEditorInventoryTests(unittest.TestCase):
    """The Files panel's editor (CodeMirror 6) ships with its notice and registered paths."""

    def test_the_editor_bundle_is_registered(self):
        release = licences.RELEASE
        files = {row["path"] for row in licences.read_table(release / "files.tsv")}
        self.assertIn("code-editor/code-editor.js", files)
        with gzip.open(release / "bundle-paths.txt.gz", "rt", encoding="utf-8") as stream:
            known = set(stream.read().splitlines())
        for path in ("Resources/code-editor/code-editor.js", "Resources/code-editor/editor.html",
                     "Resources/licenses/codemirror-6-MIT.txt"):
            self.assertIn(path, known)
        notice = (ROOT / "scripts/licenses/codemirror-6-MIT.txt").read_bytes()
        rows = [row for row in licences.read_table(release / "components.tsv") if "CodeMirror" in row["component"]
                or row["component"] == "codemirror-6-MIT.txt"]
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(row["notices"], hashlib.sha256(notice).hexdigest() + ".txt")
        build = (ROOT / "scripts/build-mac-app.sh").read_text()
        self.assertIn('cp packaging/code-editor/editor.html packaging/code-editor/code-editor.js', build)
        commands = [line for line in build.splitlines() if not line.lstrip().startswith('#')]
        self.assertFalse([line for line in commands if 'npm ' in line or 'code-editor/build.sh' in line])

    def test_every_bundled_package_is_named_in_the_notice(self):
        lock = json.loads((ROOT / "packaging/code-editor/package-lock.json").read_text())
        notice = (ROOT / "scripts/licenses/codemirror-6-MIT.txt").read_text()
        for name in lock["packages"][""]["dependencies"]:
            self.assertIn(name + " ", notice)

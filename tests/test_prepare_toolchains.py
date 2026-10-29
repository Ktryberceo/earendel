"""The offline toolchain pack (M2, 2026-10-29).

Arc's builds used Homebrew's node and ffmpeg and rustup's rustc/cargo, so a Mac without them could
not build anything but Python. `prepare_toolchains.py` installs pinned official archives into one
folder with a manifest the Rust host reads (`host/crates/sandbox/src/toolchains.rs`). These tests
build small fake archives shaped like the real ones and pin their checksums, so nothing here needs
the network or runs a downloaded program.
"""
import hashlib
import io
import json
import os
import stat
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import prepare_toolchains as pt


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def tar_xz(path, members):
    """members: name -> bytes (a file, mode 0755) or None (a directory)."""
    with tarfile.open(path, 'w:xz') as archive:
        for name, body in members.items():
            info = tarfile.TarInfo(name)
            if body is None:
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                archive.addfile(info)
            else:
                info.size, info.mode = len(body), 0o755
                archive.addfile(info, io.BytesIO(body))


def zip_one(path, name, body):
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr(name, body)


def fake_archives(folder):
    """Archives with the real archives' layout and their pins."""
    folder = Path(folder)
    node = folder / 'node-v1.0.0-darwin-arm64.tar.xz'
    tar_xz(node, {'node-v1.0.0-darwin-arm64/': None,
                  'node-v1.0.0-darwin-arm64/bin/node': b'#!/bin/sh\necho node\n',
                  'node-v1.0.0-darwin-arm64/LICENSE': b'MIT\n'})
    rust = folder / 'rust-1.0.0-aarch64-apple-darwin.tar.xz'
    base = 'rust-1.0.0-aarch64-apple-darwin/'
    tar_xz(rust, {
        base + 'components': b'rustc\ncargo\nrust-std-aarch64-apple-darwin\nrust-docs\n',
        base + 'rustc/manifest.in': b'file:bin/rustc\ndir:lib/rustlib/etc\n',
        base + 'rustc/bin/rustc': b'#!/bin/sh\necho rustc\n',
        base + 'rustc/lib/rustlib/etc/gdb.py': b'# helper\n',
        base + 'cargo/manifest.in': b'file:bin/cargo\n',
        base + 'cargo/bin/cargo': b'#!/bin/sh\necho cargo\n',
        base + 'rust-std-aarch64-apple-darwin/manifest.in': b'dir:lib/rustlib/aarch64-apple-darwin/lib\n',
        base + 'rust-std-aarch64-apple-darwin/lib/rustlib/aarch64-apple-darwin/lib/libstd.rlib': b'rlib',
        base + 'rust-docs/manifest.in': b'dir:share/doc/rust/html\n',
        base + 'rust-docs/share/doc/rust/html/index.html': b'<html>',
        base + 'LICENSE-MIT': b'MIT\n',
    })
    ffmpeg, ffprobe = folder / 'ffmpeg.zip', folder / 'ffprobe.zip'
    zip_one(ffmpeg, 'ffmpeg', b'#!/bin/sh\necho ffmpeg\n')
    zip_one(ffprobe, 'ffprobe', b'#!/bin/sh\necho ffprobe\n')
    return {
        'node': dict(pt.PINS['node'], version='1.0.0', archives=[{'file': node.name, 'url': 'https://example.invalid/' + node.name, 'sha256': sha(node)}],
                     root='node-v1.0.0-darwin-arm64'),
        'rust': dict(pt.PINS['rust'], version='1.0.0', archives=[{'file': rust.name, 'url': 'https://example.invalid/' + rust.name, 'sha256': sha(rust)}],
                     root='rust-1.0.0-aarch64-apple-darwin'),
        'ffmpeg': dict(pt.PINS['ffmpeg'], version='1.0.0', archives=[
            {'file': ffmpeg.name, 'url': 'https://example.invalid/ffmpeg.zip', 'sha256': sha(ffmpeg), 'member': 'ffmpeg'},
            {'file': ffprobe.name, 'url': 'https://example.invalid/ffprobe.zip', 'sha256': sha(ffprobe), 'member': 'ffprobe'}]),
    }


class PreparePackTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.archives = self.base / 'archives'
        self.archives.mkdir()
        self.pins = fake_archives(self.archives)
        patcher = mock.patch.object(pt, 'PINS', self.pins)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.no_network = mock.patch.object(pt, 'download', side_effect=AssertionError('network used'))
        self.no_network.start()
        self.addCleanup(self.no_network.stop)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.base, ignore_errors=True)

    def prepare(self, **kwargs):
        return pt.prepare(self.base / 'toolchains', self.archives, offline=True, **kwargs)

    def test_offline_pack_from_local_archives_has_the_manifest_the_host_reads(self):
        manifest = self.prepare()
        pack = self.base / 'toolchains'
        self.assertEqual(json.loads((pack / 'manifest.json').read_text()), manifest)
        self.assertEqual(manifest['schema'], 1)
        self.assertEqual(sorted(manifest['tools']), ['cargo', 'ffmpeg', 'ffprobe', 'node', 'rustc'])
        for name, row in manifest['tools'].items():
            path = pack / row['path']
            self.assertFalse(Path(row['path']).is_absolute(), name)
            self.assertEqual(row['bytes'], path.stat().st_size, name)
            self.assertEqual(row['sha256'], sha(path), name)
            self.assertTrue(os.access(path, os.X_OK), name)
        self.assertEqual(manifest['tools']['rustc']['path'], 'rust/bin/rustc')
        self.assertEqual(manifest['tools']['node']['path'], 'node/bin/node')
        self.assertEqual(manifest['tools']['ffprobe']['path'], 'ffmpeg/bin/ffprobe')
        # Every archive's pin and source is recorded for the offline installer's checksum list.
        self.assertEqual(manifest['packs']['rust']['archives'][0]['sha256'], self.pins['rust']['archives'][0]['sha256'])

    def test_rust_installs_only_the_needed_components_by_their_manifests(self):
        self.prepare()
        rust = self.base / 'toolchains/rust'
        self.assertTrue((rust / 'lib/rustlib/aarch64-apple-darwin/lib/libstd.rlib').is_file())
        self.assertTrue((rust / 'lib/rustlib/etc/gdb.py').is_file())
        self.assertFalse((rust / 'share/doc/rust/html').exists(), 'rust-docs is not a needed component')
        self.assertTrue((self.base / 'toolchains/licenses/rust/LICENSE-MIT').is_file())

    def test_a_checksum_mismatch_stops_before_anything_is_installed(self):
        tampered = self.archives / self.pins['node']['archives'][0]['file']
        tampered.write_bytes(tampered.read_bytes() + b'x')
        with self.assertRaisesRegex(pt.PackError, 'checksum_mismatch: node'):
            self.prepare()
        self.assertFalse((self.base / 'toolchains').exists())
        self.assertEqual([p.name for p in self.base.iterdir()], ['archives'], 'no partial folder is left behind')

    def test_an_existing_pack_is_never_overwritten(self):
        (self.base / 'toolchains').mkdir()
        (self.base / 'toolchains/keep').write_text('x')
        with self.assertRaisesRegex(pt.PackError, 'output_exists'):
            self.prepare()
        self.assertEqual((self.base / 'toolchains/keep').read_text(), 'x')

    def test_offline_never_downloads_a_missing_archive(self):
        (self.archives / 'ffprobe.zip').unlink()
        with self.assertRaisesRegex(pt.PackError, 'archive_missing: ffprobe.zip'):
            self.prepare()

    def test_component_manifests_cannot_escape_the_install_folder(self):
        base = 'rust-1.0.0-aarch64-apple-darwin/'
        for line in (b'file:../../evil', b'file:/etc/evil', b'link:bin/x'):
            rust = self.archives / 'rust-1.0.0-aarch64-apple-darwin.tar.xz'
            tar_xz(rust, {base + 'components': b'rustc\n', base + 'rustc/manifest.in': line + b'\n',
                          base + 'rustc/bin/rustc': b'x'})
            self.pins['rust']['archives'][0]['sha256'] = sha(rust)
            with self.assertRaisesRegex(pt.PackError, 'unsafe_component_entry'), mock.patch.object(pt, 'PINS', self.pins):
                self.prepare(only=['rust'])
            self.assertFalse((self.base / 'toolchains').exists())

    def test_a_zip_with_other_members_is_refused(self):
        zip_path = self.archives / 'ffmpeg.zip'
        with zipfile.ZipFile(zip_path, 'w') as archive:
            archive.writestr('ffmpeg', b'x')
            archive.writestr('../evil', b'x')
        self.pins['ffmpeg']['archives'][0]['sha256'] = sha(zip_path)
        with self.assertRaisesRegex(pt.PackError, 'unexpected_archive_members: ffmpeg.zip'):
            self.prepare(only=['ffmpeg'])

    def test_only_selects_packs(self):
        manifest = self.prepare(only=['node'])
        self.assertEqual(list(manifest['tools']), ['node'])


class PinTests(unittest.TestCase):
    def test_real_pins_are_https_sha256_and_licensed(self):
        for name, pin in pt.PINS.items():
            self.assertIn('license', pin, name)
            self.assertTrue(pin['tools'], name)
            for archive in pin['archives']:
                self.assertTrue(archive['url'].startswith('https://'), archive)
                self.assertRegex(archive['sha256'], r'^[0-9a-f]{64}$')
                self.assertTrue(archive['url'].endswith(archive['file']), archive)

    def test_node_pin_matches_the_rea_preparation(self):
        # One Node for Earendel: prepare-rea-tools.py verified this checksum against the signed SHASUMS.
        source = (ROOT / 'scripts/prepare-rea-tools.py').read_text()
        self.assertIn(pt.PINS['node']['archives'][0]['sha256'], source)

    def test_pack_tools_match_the_host(self):
        rust = (ROOT / 'host/crates/sandbox/src/toolchains.rs').read_text()
        listed = sorted(name for pin in pt.PINS.values() for name in pin['tools'])
        for name in listed:
            self.assertIn(f'"{name}"', rust.split('PACK_TOOLS')[1].split(';')[0])
        self.assertEqual(listed, sorted(['rustc', 'cargo', 'node', 'ffmpeg', 'ffprobe']))


if __name__ == '__main__':
    unittest.main()

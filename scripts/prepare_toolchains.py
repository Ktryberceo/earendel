#!/usr/bin/env python3
"""Prepare Earendel's offline toolchain pack (M2): pinned Node, Rust and ffmpeg for Arc's builds.

Without it the Rust host takes node and ffmpeg from Homebrew and rustc/cargo from rustup, so a Mac
without them builds only Python. The pack is one folder with a `manifest.json` that
`host/crates/sandbox/src/toolchains.rs` reads; a tool it lists wins over the one on PATH.

    prepare_toolchains.py                      # download once into the cache, then install
    prepare_toolchains.py --archives KIT --offline   # install from an offline kit, no network
    prepare_toolchains.py --download-only --archives KIT   # fill a kit for another Mac

Every archive is checked against the SHA-256 pinned below before anything is extracted. Nothing
downloaded is executed: Rust's components are copied by their own `manifest.in` lists instead of
running its install.sh. The pack is built beside the output and renamed into place, so a failed
run leaves nothing behind; an existing pack is never overwritten (move it to the Trash first).
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import shutil
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

SCHEMA = 1
SUPPORT = Path.home() / 'Library/Application Support/Earendel'
CACHE = Path.home() / 'Library/Caches/Earendel/toolchains'

# Pins taken from the projects' own release listings on 2026-10-29:
# nodejs.org/dist/v24.19.0/SHASUMS256.txt (signed; the same pin prepare-rea-tools.py verifies),
# static.rust-lang.org/dist/*.tar.xz.sha256, and ffmpeg.martin-riedl.de (the arm64 macOS static
# builds linked from ffmpeg.org/download.html), each archive's published .sha256.
PINS = {
    'node': {
        'version': '24.19.0', 'license': 'MIT', 'root': 'node-v24.19.0-darwin-arm64',
        'archives': [{'file': 'node-v24.19.0-darwin-arm64.tar.xz',
                      'url': 'https://nodejs.org/dist/v24.19.0/node-v24.19.0-darwin-arm64.tar.xz',
                      'sha256': '3f1cf157479c1480352083105e13faf9d008ede98e7e157746b6df940d197b94',
                      'bytes': 27162556}],
        'tools': {'node': 'node/bin/node'},
        'licenses': ['LICENSE'],
    },
    'rust': {
        'version': '1.97.1', 'license': 'MIT OR Apache-2.0', 'root': 'rust-1.97.1-aarch64-apple-darwin',
        'archives': [{'file': 'rust-1.97.1-aarch64-apple-darwin.tar.xz',
                      'url': 'https://static.rust-lang.org/dist/rust-1.97.1-aarch64-apple-darwin.tar.xz',
                      'sha256': 'c9748cc86107734a2a024069908a895de7caa2d37062fb641eef9f756938ace2',
                      'bytes': 204675456}],
        'components': ['rustc', 'cargo', 'rust-std-aarch64-apple-darwin'],
        'tools': {'rustc': 'rust/bin/rustc', 'cargo': 'rust/bin/cargo'},
        'licenses': ['LICENSE-MIT', 'LICENSE-APACHE', 'COPYRIGHT'],
    },
    'ffmpeg': {
        # --enable-gpl --enable-version3, no nonfree: GPL-3.0-or-later, run as a separate program.
        'version': '9.0.2', 'license': 'GPL-3.0-or-later',
        'archives': [{'file': 'ffmpeg.zip', 'member': 'ffmpeg',
                      'url': 'https://ffmpeg.martin-riedl.de/download/macos/arm64/1789931890_9.0.2/ffmpeg.zip',
                      'sha256': 'c8ed4c4e6978a03c485edbfe4e0a5dc2380f8a30bba5150531b31b094492d924',
                      'bytes': 28395699},
                     {'file': 'ffprobe.zip', 'member': 'ffprobe',
                      'url': 'https://ffmpeg.martin-riedl.de/download/macos/arm64/1789931890_9.0.2/ffprobe.zip',
                      'sha256': 'fcbe839537485eaee7a7a8bc5cbc0f90d53617e80943e8a5b2e31cb851197ea6',
                      'bytes': 28317701}],
        'tools': {'ffmpeg': 'ffmpeg/bin/ffmpeg', 'ffprobe': 'ffmpeg/bin/ffprobe'},
        'licenses': [],
    },
}


class PackError(Exception):
    pass


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def download(url, path):
    partial = path.with_name(path.name + '.partial')
    with urllib.request.urlopen(url, timeout=120) as response, partial.open('wb') as output:
        shutil.copyfileobj(response, output)
    partial.replace(path)


def archive_path(name, archive, archives, offline):
    path = archives / archive['file']
    if not path.is_file():
        if offline:
            raise PackError('archive_missing: ' + archive['file'])
        archives.mkdir(parents=True, exist_ok=True)
        download(archive['url'], path)
    if digest(path) != archive['sha256']:
        raise PackError(f"checksum_mismatch: {name}: {archive['file']}")
    return path


def safe_relative(text):
    path = PurePosixPath(text)
    if not text or path.is_absolute() or any(part in ('', '.', '..') for part in text.split('/')):
        raise PackError('unsafe_component_entry: ' + text)
    return path


def install_node(pin, archive, scratch, pack):
    with tarfile.open(archive) as tf:
        tf.extractall(scratch, filter='data')
    source = scratch / pin['root']
    shutil.move(str(source), pack / 'node')
    return pack / 'node'


def install_rust(pin, archive, scratch, pack):
    with tarfile.open(archive) as tf:
        tf.extractall(scratch, filter='data')
    source = scratch / pin['root']
    available = (source / 'components').read_text().split()
    target = pack / 'rust'
    for component in pin['components']:
        if component not in available:
            raise PackError('component_missing: ' + component)
        base = source / component
        for line in (base / 'manifest.in').read_text().splitlines():
            if not line.strip():
                continue
            kind, _, entry = line.partition(':')
            relative = safe_relative(entry)
            origin, destination = base / relative, target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            if kind == 'file' and origin.is_file() and not origin.is_symlink():
                shutil.copy2(origin, destination)
            elif kind == 'dir' and origin.is_dir() and not origin.is_symlink():
                shutil.copytree(origin, destination, symlinks=True, dirs_exist_ok=True)
            else:
                raise PackError('unsafe_component_entry: ' + line)
    return source


def install_ffmpeg(pin, archives, pack):
    bin_dir = pack / 'ffmpeg/bin'
    bin_dir.mkdir(parents=True, exist_ok=True)
    for archive, path in archives:
        with zipfile.ZipFile(path) as zf:
            if zf.namelist() != [archive['member']]:
                raise PackError('unexpected_archive_members: ' + archive['file'])
            destination = bin_dir / archive['member']
            with zf.open(archive['member']) as source, destination.open('xb') as output:
                shutil.copyfileobj(source, output)
            os.chmod(destination, 0o755)


def prepare(output, archives, *, offline=False, only=None):
    output, archives = Path(output), Path(archives)
    if output.exists() or output.is_symlink():
        raise PackError('output_exists: ' + str(output))
    names = [name for name in PINS if only is None or name in only]
    # Every archive is verified before anything is extracted.
    verified = {name: [(archive, archive_path(name, archive, archives, offline)) for archive in PINS[name]['archives']]
                for name in names}
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = Path(tempfile.mkdtemp(prefix='.' + output.name + '-partial-', dir=output.parent))
    try:
        pack, scratch = partial / 'pack', partial / 'scratch'
        pack.mkdir()
        scratch.mkdir()
        manifest = {'schema': SCHEMA, 'platform': 'darwin-arm64', 'packs': {}, 'tools': {}}
        for name in names:
            pin, rows = PINS[name], verified[name]
            notices = None
            if name == 'node':
                notices = install_node(pin, rows[0][1], scratch, pack)
            elif name == 'rust':
                notices = install_rust(pin, rows[0][1], scratch, pack)
            elif name == 'ffmpeg':
                install_ffmpeg(pin, rows, pack)
            for license_name in pin.get('licenses', []):
                if notices is not None and (notices / license_name).is_file():
                    (pack / 'licenses' / name).mkdir(parents=True, exist_ok=True)
                    shutil.copy2(notices / license_name, pack / 'licenses' / name / license_name)
            manifest['packs'][name] = {'version': pin['version'], 'license': pin['license'],
                                       'archives': [{k: a[k] for k in ('file', 'url', 'sha256')} for a, _ in rows]}
            for tool, relative in pin['tools'].items():
                path = pack / relative
                if not path.is_file() or not os.access(path, os.X_OK):
                    raise PackError('tool_missing: ' + relative)
                manifest['tools'][tool] = {'path': relative, 'bytes': path.stat().st_size,
                                           'sha256': digest(path), 'version': pin['version']}
        shutil.rmtree(scratch)
        (pack / 'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
        pack.rename(output)
        return manifest
    finally:
        # Only the unique folder created above is disposable.
        if partial.parent == output.parent and partial.name.startswith('.' + output.name + '-partial-'):
            shutil.rmtree(partial, ignore_errors=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--output', type=Path, default=SUPPORT / 'toolchains')
    parser.add_argument('--archives', type=Path, default=CACHE)
    parser.add_argument('--offline', action='store_true', help='never download; every archive must be in --archives')
    parser.add_argument('--download-only', action='store_true', help='fill --archives and verify, install nothing')
    parser.add_argument('--only', action='append', choices=sorted(PINS))
    args = parser.parse_args(argv)
    if platform.system() != 'Darwin' or platform.machine() != 'arm64':
        raise SystemExit('toolchains_platform_unsupported: darwin-arm64 required')
    try:
        if args.download_only:
            for name in PINS:
                if args.only is None or name in args.only:
                    for archive in PINS[name]['archives']:
                        archive_path(name, archive, args.archives, args.offline)
            print(json.dumps({'archives': str(args.archives), 'verified': True}))
            return 0
        manifest = prepare(args.output, args.archives, offline=args.offline, only=args.only)
    except PackError as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps({'output': str(args.output), 'tools': sorted(manifest['tools'])}))
    return 0


if __name__ == '__main__':
    sys.exit(main())

"""Host-only, bounded UTF-8 project snapshots; never edits the selected original.

Selection/uid/window authorization belongs to the native host caller. This module
accepts no planner authority, reads only the explicit root, and imports no assets
or dependencies implicitly. ``original_unchanged`` verifies admitted source bytes
and directory identities at the snapshot boundaries; excluded secrets are unread.
"""
from contextlib import contextmanager
import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import unicodedata
import uuid

from developer_workspace import (MAX_FILES, MAX_FILE_BYTES, MAX_SOURCE_BYTES,
                                 Workspace, WorkspaceError)

# Known binary assets are explicitly unsupported, rather than decoded or copied.
_BINARY_SUFFIXES = frozenset({'.png', '.jpg', '.jpeg', '.gif', '.webp', '.ico', '.avif',
                             '.woff', '.woff2', '.ttf', '.otf', '.pdf', '.zip', '.gz',
                             '.mp3', '.wav', '.mp4', '.mov', '.sqlite', '.db', '.wasm'})
_CACHE_NAMES = frozenset({'dist', 'cache', 'coverage'})
MAX_SCAN_ENTRIES = MAX_FILES * 16


class ProjectImportError(ValueError):
    """Closed host error reason, never a source/OS exception or absolute path."""


def _cancel(event):
    if event is not None and event.is_set():
        raise ProjectImportError('cancelled')


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def _node(info):
    return info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)


def _absolute(path):
    if not isinstance(path, Path) or not path.is_absolute() or '..' in path.parts:
        raise ProjectImportError('unsafe_path')
    if path == Path('/') or '\0' in str(path):
        raise ProjectImportError('unsafe_path')
    return path


@contextmanager
def _directory(path):
    """Hold every ancestor open, refusing symlinks even above the selected root."""
    descriptors = [os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)]
    chain = []
    try:
        for name in path.parts[1:]:
            parent = descriptors[-1]
            descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                 dir_fd=parent)
            descriptors.append(descriptor)
            info = os.fstat(descriptor)
            if _node(os.stat(name, dir_fd=parent, follow_symlinks=False)) != _node(info):
                raise ProjectImportError('source_changed')
            chain.append((parent, name, descriptor, _node(info)))
        yield descriptors[-1], chain
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def _check_chain(chain):
    for parent, name, descriptor, expected in chain:
        if (_node(os.fstat(descriptor)) != expected
                or _node(os.stat(name, dir_fd=parent, follow_symlinks=False)) != expected):
            raise ProjectImportError('source_changed')


def _excluded(relative, directory=False):
    try:
        # _parts is pure; do not construct a Workspace or create source internals.
        Workspace._parts(None, relative)
    except WorkspaceError as error:
        if str(error) == 'restricted_file':
            return 'restricted_file'
        raise ProjectImportError('unsafe_path') from None
    if any(piece.casefold() in _CACHE_NAMES for piece in relative.split('/')):
        return 'generated_or_cache'
    if not directory and Path(relative).suffix.casefold() in _BINARY_SUFFIXES:
        return 'unsupported_binary_asset'
    return None


def _read_file(parent, name, before, event):
    descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    try:
        actual = os.fstat(descriptor)
        if (_identity(actual) != _identity(before) or not stat.S_ISREG(actual.st_mode)
                or actual.st_nlink != 1):
            raise ProjectImportError('source_changed')
        if actual.st_size > MAX_FILE_BYTES:
            raise ProjectImportError('file_too_large')
        chunks, size = [], 0
        while True:
            _cancel(event)
            chunk = os.read(descriptor, min(16384, MAX_FILE_BYTES + 1 - size))
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
            if size > MAX_FILE_BYTES:
                raise ProjectImportError('file_too_large')
        if (_identity(os.fstat(descriptor)) != _identity(before)
                or _identity(os.stat(name, dir_fd=parent, follow_symlinks=False)) != _identity(before)):
            raise ProjectImportError('source_changed')
        payload = b''.join(chunks)
        try:
            payload.decode('utf-8')
        except UnicodeError:
            raise ProjectImportError('binary_source') from None
        return payload
    finally:
        os.close(descriptor)


def _write_file(root, relative, payload):
    parts = Workspace._parts(None, relative)
    descriptors = [os.dup(root)]
    try:
        for name in parts[:-1]:
            try:
                os.mkdir(name, mode=0o700, dir_fd=descriptors[-1])
            except FileExistsError:
                pass
            descriptors.append(os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                       dir_fd=descriptors[-1]))
        descriptor = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=descriptors[-1])
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def _scan(root, event, destination=None):
    rows, excluded, identities, keys = [], [], {}, set()
    total = entries = 0

    def walk(descriptor, prefix=''):
        nonlocal total, entries
        _cancel(event)
        before = os.fstat(descriptor)
        identities[prefix] = _identity(before)
        names = []
        with os.scandir(descriptor) as iterator:
            for entry in iterator:
                _cancel(event)
                entries += 1
                if entries > MAX_SCAN_ENTRIES:
                    raise ProjectImportError('scan_limit')
                names.append(entry.name)
        for name in sorted(names):
            _cancel(event)
            relative = prefix + '/' + name if prefix else name
            info = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
            if stat.S_ISLNK(info.st_mode):
                raise ProjectImportError('unsafe_path')
            if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                raise ProjectImportError('nonregular_file')
            if stat.S_ISREG(info.st_mode) and info.st_nlink != 1:
                raise ProjectImportError('hardlinked_file')
            reason = _excluded(relative, stat.S_ISDIR(info.st_mode))
            if reason:
                excluded.append({'path': relative, 'reason': reason})
                continue
            key = unicodedata.normalize('NFC', relative).casefold()
            if key in keys:
                raise ProjectImportError('path_alias')
            keys.add(key)
            identities[relative] = _identity(info)
            if stat.S_ISDIR(info.st_mode):
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
                try:
                    if _identity(os.fstat(child)) != _identity(info):
                        raise ProjectImportError('source_changed')
                    walk(child, relative)
                    if _identity(os.stat(name, dir_fd=descriptor, follow_symlinks=False)) != _identity(info):
                        raise ProjectImportError('source_changed')
                finally:
                    os.close(child)
            else:
                if len(rows) >= MAX_FILES:
                    raise ProjectImportError('source_limit')
                payload = _read_file(descriptor, name, info, event)
                total += len(payload)
                if total > MAX_SOURCE_BYTES:
                    raise ProjectImportError('source_limit')
                rows.append({'path': relative, 'bytes': len(payload),
                             'sha256': hashlib.sha256(payload).hexdigest()})
                if destination is not None:
                    _write_file(destination, relative, payload)
        if _identity(os.fstat(descriptor)) != _identity(before):
            raise ProjectImportError('source_changed')

    walk(root)
    return sorted(rows, key=lambda row: row['path']), excluded, identities


def _check_snapshot(root, identities, event):
    """Recheck ALL recorded source identities after the final byte/hash pass."""
    for relative, expected in identities.items():
        _cancel(event)
        descriptors = [os.dup(root)]
        try:
            if not relative:
                actual = os.fstat(root)
            else:
                pieces = relative.split('/')
                for name in pieces[:-1]:
                    descriptors.append(os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                               dir_fd=descriptors[-1]))
                actual = os.stat(pieces[-1], dir_fd=descriptors[-1], follow_symlinks=False)
            if _identity(actual) != expected:
                raise ProjectImportError('source_changed')
        finally:
            for descriptor in reversed(descriptors):
                os.close(descriptor)


def _remove_contents(descriptor):
    # FD-relative cleanup cannot follow a replaced staging directory into a root.
    for name in os.listdir(descriptor):
        info = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
        if stat.S_ISDIR(info.st_mode):
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            try:
                _remove_contents(child)
            finally:
                os.close(child)
            os.rmdir(name, dir_fd=descriptor)
        else:
            os.unlink(name, dir_fd=descriptor)


def _publish(parent, temporary, destination):
    """Atomically rename without ever replacing even an empty existing directory."""
    library = ctypes.CDLL(None, use_errno=True)
    if sys.platform == 'darwin' and hasattr(library, 'renameatx_np'):
        operation, flag = library.renameatx_np, 4  # RENAME_EXCL
    elif sys.platform.startswith('linux') and hasattr(library, 'renameat2'):
        operation, flag = library.renameat2, 1  # RENAME_NOREPLACE
    else:
        raise ProjectImportError('atomic_publish_unavailable')
    operation.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    operation.restype = ctypes.c_int
    if operation(parent, os.fsencode(temporary), parent, os.fsencode(destination), flag):
        code = ctypes.get_errno()
        raise ProjectImportError('destination_exists' if code in (errno.EEXIST, errno.ENOTEMPTY)
                                 else 'publication_failed')


def import_project(selected_root: Path, destination: Path, *, cancel_event=None):
    """Snapshot an explicitly host-selected project into a NEW controlled root.

    Limits are inherited from Workspace: 128 files, 128 KiB/file, 1 MiB total;
    traversal additionally bounds metadata to MAX_SCAN_ENTRIES. Unsupported known
    assets, secrets, generated/cache and hidden paths are excluded without reads.
    No supported source, invalid UTF-8, races or cancellation publish anything.
    """
    selected_root, destination = _absolute(selected_root), _absolute(destination)
    _cancel(cancel_event)
    try:
        with _directory(selected_root) as (source, source_chain), _directory(destination.parent) as (parent, parent_chain):
            source_node = _node(os.fstat(source))
            if source_node in [_node(os.fstat(parent))] + [item[3] for item in parent_chain]:
                raise ProjectImportError('destination_overlap')
            try:
                os.stat(destination.name, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise ProjectImportError('destination_exists')
            temporary = '.earendel-import-' + uuid.uuid4().hex
            os.mkdir(temporary, mode=0o700, dir_fd=parent)
            stage_node = _node(os.stat(temporary, dir_fd=parent, follow_symlinks=False))
            stage, published = None, False
            try:
                stage = os.open(temporary, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                if _node(os.fstat(stage)) != stage_node:
                    raise ProjectImportError('destination_changed')
                rows, excluded, identities = _scan(source, cancel_event, stage)
                if not rows:
                    raise ProjectImportError('no_sources')
                check_rows, check_excluded, check_identities = _scan(source, cancel_event)
                if (rows != check_rows or excluded != check_excluded or identities != check_identities):
                    raise ProjectImportError('source_changed')
                _check_snapshot(source, identities, cancel_event)
                _check_chain(source_chain)
                _check_chain(parent_chain)
                if _node(os.stat(temporary, dir_fd=parent, follow_symlinks=False)) != stage_node:
                    raise ProjectImportError('destination_changed')
                _cancel(cancel_event)
                counts = {}
                for row in excluded:
                    counts[row['reason']] = counts.get(row['reason'], 0) + 1
                receipt = {'files': rows, 'excluded': {'rows': excluded, 'counts': counts},
                           'source_fingerprint': hashlib.sha256(json.dumps(rows, ensure_ascii=True,
                               sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest(),
                           'original_unchanged': True}
                _publish(parent, temporary, destination.name)
                published = True
                return receipt
            finally:
                try:
                    if not published:
                        if _node(os.stat(temporary, dir_fd=parent, follow_symlinks=False)) != stage_node:
                            raise ProjectImportError('cleanup_failed')
                        if stage is not None:
                            _remove_contents(stage)
                        os.rmdir(temporary, dir_fd=parent)
                finally:
                    if stage is not None:
                        os.close(stage)
    except ProjectImportError:
        raise
    except OSError as error:
        reason = ('unsafe_path' if error.errno in (errno.ELOOP, errno.ENOTDIR) else
                  'source_changed' if error.errno == errno.ENOENT else 'import_io_failed')
        raise ProjectImportError(reason) from None

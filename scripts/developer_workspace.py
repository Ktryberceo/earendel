"""Controlled host developer workspaces and offline, sandboxed command profiles.

No model-provided command, environment, absolute path or compiler flag is accepted.
Tool success is execution evidence, never proof of native UI or factual correctness.
"""
import asyncio
from contextlib import contextmanager
import ctypes
import errno
import hashlib
import io
import json
import math
import os
from pathlib import Path
import platform
import plistlib
import re
import resource
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import uuid
import zipfile

from developer_data import DataStore, DataError, MAX_SECONDS as MIGRATION_SECONDS

MAX_FILES = 128
MAX_FILE_BYTES = 128 * 1024
MAX_SOURCE_BYTES = 1024 * 1024
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_OUTPUT_BYTES = 32768
_INTERNAL = {'.earendel', '.earendel-tmp', 'build', '__pycache__', 'node_modules', 'target'}
_SECRET_NAMES = {'credentials', 'secrets', 'id_rsa', 'id_ed25519', 'id_dsa', 'authorized_keys',
                 'known_hosts', 'keychain', 'keychains'}
_SECRET_SUFFIXES = {'.pem', '.key', '.p12', '.pfx', '.keychain', '.keychain-db'}
PROFILES = frozenset({'rust_build', 'rust_test', 'cargo_build', 'cargo_test', 'python_check',
                      'python_test', 'node_check', 'node_test', 'launch_gui', 'launch_cli'})
LOOPBACK_PROFILES = frozenset({'python_test', 'node_test'})
# Profiles whose program may start child processes, so code that calls ffmpeg or another
# allowlisted program can be tested (M1.4). Exec stays limited to the toolchain, ffmpeg and
# ffprobe; leftovers that leave the process group are swept after the run (_sweep).
CHILD_PROFILES = frozenset({'python_test', 'node_test', 'launch_cli'})
# run_command: the only programs a job may start by name, and where they write.
COMMAND_TOOLS = {'python3': 'python', 'python': 'python', 'node': 'node', 'rustc': 'rustc',
                 'ffmpeg': 'ffmpeg', 'ffprobe': 'ffprobe'}
MAX_COMMAND_ARGS = 64
# run_shell: the Unix tools a model reaches for in a terminal (28 refused in 32 saved jobs,
# 2026-10-24), started by /bin/sh from a private PATH. They run in run_command's sandbox, so
# none reaches the network, the person's folders, the clipboard or another app; programs that
# exist only to act on the Mac (pbcopy, osascript, open, say) are not on the PATH at all.
SHELL_TOOLS = ('awk', 'base64', 'basename', 'bc', 'cat', 'chmod', 'cksum', 'cmp', 'column', 'comm', 'cp',
               'cut', 'date', 'diff', 'dirname', 'du', 'echo', 'egrep', 'env', 'expand', 'expr', 'false',
               'fgrep', 'file', 'find', 'fold', 'grep', 'gunzip', 'gzip', 'head', 'hexdump', 'iconv', 'jq',
               'join', 'ln', 'ls', 'mkdir', 'mv', 'nl', 'od', 'paste', 'patch', 'printf', 'pwd', 'readlink',
               'realpath', 'rev', 'rm', 'rmdir', 'sed', 'seq', 'sleep', 'sort', 'split', 'sqlite3', 'stat',
               'tail', 'tar', 'tee', 'test', 'time', 'touch', 'tr', 'true', 'tsort', 'unexpand', 'uniq',
               'unzip', 'wc', 'xargs', 'xxd', 'yes', 'zcat', 'zip')
MAX_SHELL_CHARS = 8192
# The interpreter: zsh in sh emulation. macOS /bin/sh (bash 3.2) writes here-documents to /tmp
# whatever TMPDIR says, and /tmp is not writable in the sandbox (2026-10-25 bench); zsh takes
# their folder from TMPPREFIX and also accepts [[ ]]. --no-rcs: no startup files (not -f: after
# --emulate sh, -f is sh's noglob, and no glob expanded, Claude inside Earendel run 1b).
SHELL_COMMAND = ('/bin/zsh', '--emulate', 'sh', '--no-rcs', '-c')
# Loopback ports a test run or run_command may listen on and connect to, so a server can be
# started and sent real requests (a server never started crashed on its first request,
# 2026-10-20). Their numbers reach the program in EARENDEL_TEST_PORTS.
TEST_PORT_COUNT = 3
TEST_PORTS_ENV = 'EARENDEL_TEST_PORTS'
MAX_COMMAND_ARG_CHARS = 4096


def probe_lines(text):
    """(frames, captures) from an observe_app probe log: a frame line holds what the window drew
    (items), a capture line what the app's own capture_screen received (earendel_macos probe_capture)."""
    frames, captures = [], []
    for line in str(text or '').splitlines():
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if not isinstance(value, dict):
            continue
        if isinstance(value.get('items'), list):
            frames.append(value)
        elif isinstance(value.get('capture'), dict) and isinstance(value['capture'].get('colors'), list):
            captures.append({'t': value.get('t'), **{key: value['capture'].get(key)
                                                      for key in ('width', 'height', 'colors')}})
    return frames, captures[:200]


def _kill_group(pgid):
    """SIGKILL a run's process group; a group with nothing left to signal is not an error.

    Darwin answers killpg with EPERM, not ESRCH, when the group has no member it can signal:
    for a while after its last member was reaped (the group outlives it; under load the run's
    final killpg met an empty group in 5 of 30 runs, 2026-10-27, as the Rust host found, D10) and
    while it holds only zombies. Raising there turned finished commands into process_unavailable
    and skipped the sweep. Members descend from the host's own child under the same user, so EPERM
    means none is left to signal; the sweep that follows still looks for children that left the group.
    """
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _sandboxed(pid):
    """True only for a process inside a macOS sandbox (sandbox_check, libsystem_sandbox)."""
    try:
        check = ctypes.CDLL('/usr/lib/libSystem.B.dylib').sandbox_check
        check.restype, check.argtypes = ctypes.c_int, [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
        return check(int(pid), None, 0) == 1
    except (OSError, AttributeError, ValueError):
        return False


def _program_path(pid):
    """The executable a process runs (proc_pidpath), or None. `ps -o comm=` shows only the name
    when a program was started with posix_spawnp (subprocess.Popen(['sleep', …]))."""
    try:
        lib = ctypes.CDLL('/usr/lib/libSystem.B.dylib')
        lib.proc_pidpath.restype = ctypes.c_int
        lib.proc_pidpath.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        buffer = ctypes.create_string_buffer(4096)  # PROC_PIDPATHINFO_MAXSIZE
        size = lib.proc_pidpath(int(pid), buffer, 4096)
        return buffer.raw[:size].decode('utf-8', 'replace') if size > 0 else None
    except (OSError, AttributeError, ValueError):
        return None


def _working_directories():
    """{pid: current directory} of this user's processes from libproc, or None if unavailable.

    The same source lsof reads, without lsof: 2026-10-24, lsof took 0.38 s of the 0.47 s each
    sandboxed command cost; this takes a few milliseconds.
    """
    # struct proc_vnodepathinfo: two vnode_info_path {vnode_info (152 bytes), char path[1024]};
    # the first is the current directory.
    info_bytes, path_offset, path_bytes = 2 * (152 + 1024), 152, 1024
    try:
        lib = ctypes.CDLL('/usr/lib/libSystem.B.dylib')
        lib.proc_listpids.restype = lib.proc_pidinfo.restype = ctypes.c_int
        lib.proc_listpids.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_int]
        lib.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
        uid = os.getuid()
        size = lib.proc_listpids(4, uid, None, 0)  # PROC_UID_ONLY
        if size <= 0:
            return None
        pids = (ctypes.c_int * (size // ctypes.sizeof(ctypes.c_int) + 256))()
        count = lib.proc_listpids(4, uid, pids, ctypes.sizeof(pids)) // ctypes.sizeof(ctypes.c_int)
        if count <= 0:
            return None
        info, found = ctypes.create_string_buffer(info_bytes), {}
        for pid in pids[:count]:
            if pid > 0 and lib.proc_pidinfo(pid, 9, 0, info, info_bytes) == info_bytes:  # PROC_PIDVNODEPATHINFO
                raw = info.raw[path_offset:path_offset + path_bytes].split(b'\0', 1)[0]
                found[pid] = raw.decode('utf-8', 'replace')
        return found
    except (OSError, AttributeError, ValueError):
        return None


class WorkspaceError(ValueError):
    """Closed reasons suitable for job feedback without provider exception text."""


class _LoopbackLease:
    """Host-only listener capability; never constructed from planner ports."""

    def __init__(self, workspace, ipv6):
        self._workspace = workspace
        self._token = uuid.uuid4().hex
        self._revoked = False
        # SBPL accepts localhost, not numeric host addresses; reserve BOTH
        # families so the allowed port cannot name an unrelated IPv4/IPv6 server.
        for attempt in range(8):
            self.listener = socket.socket(socket.AF_INET6 if ipv6 else socket.AF_INET, socket.SOCK_STREAM)
            self._guard = None
            try:
                self._guard = socket.socket(socket.AF_INET if ipv6 else socket.AF_INET6, socket.SOCK_STREAM)
                v6 = self.listener if ipv6 else self._guard
                v6.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                self.listener.bind(('::1' if ipv6 else '127.0.0.1', 0))
                self._endpoint = self.listener.getsockname()[:2]
                self._guard.bind(('127.0.0.1' if ipv6 else '::1', self._endpoint[1]))
                self.listener.listen(8)
                self._guard.listen(8)
                break
            except OSError:
                self.listener.close()
                if self._guard is not None:
                    self._guard.close()
                if attempt == 7:
                    raise WorkspaceError('loopback_lease_unavailable') from None

    def fileno(self):
        return self.listener.fileno()

    def close(self):
        # Keep the port reserved until a running sandbox has been terminated.
        workspace = self._workspace
        with workspace._lock:
            if workspace._loopback_leases.get(self._token) is not self or self._revoked:
                return
            self._revoked = True
            workspace._probe_cache.clear()
            api_cancel = workspace._api_sessions.get(self._token)
            if api_cancel is not None:
                api_cancel()
            elif workspace._running:
                if workspace._lease_cancel is not None:
                    workspace._lease_loop.call_soon_threadsafe(workspace._lease_cancel.set)
            else:
                self.listener.close()
                self._guard.close()
                workspace._loopback_leases.pop(self._token, None)


class _Sockaddr(ctypes.Structure):
    _fields_ = [('sa_len', ctypes.c_uint8), ('sa_family', ctypes.c_uint8), ('sa_data', ctypes.c_char * 14)]


class _Ifaddrs(ctypes.Structure):
    pass


_Ifaddrs._fields_ = [('ifa_next', ctypes.POINTER(_Ifaddrs)), ('ifa_name', ctypes.c_char_p),
                     ('ifa_flags', ctypes.c_uint), ('ifa_addr', ctypes.POINTER(_Sockaddr)),
                     ('ifa_netmask', ctypes.c_void_p), ('ifa_dstaddr', ctypes.c_void_p), ('ifa_data', ctypes.c_void_p)]


def _local_addresses():
    """Every local IPv4/IPv6 address as a bindable (family, address-tuple-without-port).

    getifaddrs(3) through libSystem; macOS embeds a link-local scope in bytes 2-3 (KAME).
    Raises OSError when the list cannot be read: callers then lease no ports at all.
    """
    libc = ctypes.CDLL('/usr/lib/libSystem.B.dylib', use_errno=True)
    head = ctypes.POINTER(_Ifaddrs)()
    if libc.getifaddrs(ctypes.byref(head)) != 0:
        raise OSError(ctypes.get_errno(), 'getifaddrs')
    found = set()
    try:
        node = head
        while node:
            item = node.contents
            if item.ifa_addr:
                raw = ctypes.string_at(item.ifa_addr, item.ifa_addr.contents.sa_len)
                family = item.ifa_addr.contents.sa_family
                if family == socket.AF_INET and len(raw) >= 8:
                    found.add((socket.AF_INET, (socket.inet_ntop(socket.AF_INET, raw[4:8]),)))
                elif family == socket.AF_INET6 and len(raw) >= 28:
                    address, scope = bytearray(raw[8:24]), int.from_bytes(raw[24:28], sys.byteorder)
                    if address[0] == 0xfe and address[1] & 0xc0 == 0x80:
                        scope = scope or int.from_bytes(address[2:4], 'big')
                        address[2:4] = b'\0\0'
                    found.add((socket.AF_INET6, (socket.inet_ntop(socket.AF_INET6, bytes(address)), 0, scope)))
            node = item.ifa_next
    finally:
        libc.freeifaddrs(head)
    return found


class _TestPorts:
    """Run-scoped loopback ports for one sandboxed test run or command.

    SBPL cannot name an address: "(local tcp "localhost:P")" admits port P on every local
    address, the LAN one and the wildcard included (measured 2026-10-20). So the host makes
    127.0.0.1:P the only address left for the child, with sockets it keeps bound (never
    listening, so a stray connection is refused): the wildcards 0.0.0.0:P and [::]:P, every
    other local address on P (link-local, LAN, VPN, [::1]) and 127.0.0.1:P itself until
    hand_over, called right before spawn. On BSD sockets an exact address held by another
    socket cannot be bound again, and a specific address under a held wildcard needs
    SO_REUSEADDR, which Node, socketserver and asyncio servers set. The policy names exactly
    these ports; port 0 and any other port stay denied. Passing listening fds instead would not
    survive runners that start their own processes. Residual risks, both bounded by the run's
    timeout: another local process binding 127.0.0.1:P between hand_over and the child's bind
    (then the child's bind fails and its connections reach that process), and an interface
    address that appears during the run.
    """

    def __init__(self, count=TEST_PORT_COUNT):
        self.ports, self._holders, self._guards = [], [], []
        try:
            addresses = sorted(_local_addresses() - {(socket.AF_INET, ('127.0.0.1',))})
        except OSError:
            raise WorkspaceError('test_ports_unavailable') from None
        for _ in range(8 * count):
            if len(self.ports) == count:
                break
            reserved = self._reserve(addresses)
            if reserved is not None:
                port, holder, guards = reserved
                self.ports.append(port)
                self._holders.append(holder)
                self._guards.extend(guards)
        if len(self.ports) != count:
            self.close()
            raise WorkspaceError('test_ports_unavailable')

    @staticmethod
    def _reserve(addresses):
        opened = []

        def bound(family, address, reuse):
            sock = socket.socket(family, socket.SOCK_STREAM)
            opened.append(sock)
            if family == socket.AF_INET6:
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            if reuse:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(address)
            return sock

        try:
            port = bound(socket.AF_INET, ('0.0.0.0', 0), False).getsockname()[1]
            bound(socket.AF_INET6, ('::', port), False)
            for family, address in addresses:
                try:
                    bound(family, (address[0], port, *address[1:]), True)
                except OSError as error:
                    if error.errno != errno.EADDRNOTAVAIL:  # not bindable by anyone: nothing to guard
                        raise
                    opened.pop().close()
            holder = bound(socket.AF_INET, ('127.0.0.1', port), True)
            opened.remove(holder)
            return port, holder, opened
        except OSError:
            for sock in opened:
                sock.close()
            return None

    def hand_over(self):
        """Immediately before spawn: free 127.0.0.1 on each port for the child; guards stay."""
        for holder in self._holders:
            holder.close()
        self._holders = []

    def close(self):
        for sock in self._holders + self._guards:
            sock.close()
        self._holders, self._guards = [], []


def _digest(payload):
    return hashlib.sha256(payload).hexdigest()


def _quote(value):
    # SBPL string literals share the JSON string escaping required by our paths.
    return json.dumps(str(value), ensure_ascii=True)


def _tool(name):
    if name not in ('rustc', 'cargo', 'rustup', 'node', 'sandbox-exec', 'ffmpeg', 'ffprobe'):
        return None
    found = shutil.which(name)
    if not found:
        prefixes = [Path('/opt/homebrew/bin'), Path('/usr/local/bin'), Path('/usr/bin'), Path('/bin')]
        if name in ('rustc', 'cargo', 'rustup'):
            prefixes.insert(0, Path.home() / '.cargo/bin')
        found = next((str(prefix / name) for prefix in prefixes
                      if (prefix / name).is_file() and os.access(prefix / name, os.X_OK)), None)
        if not found:
            return None
    if name in ('rustc', 'cargo') and Path(found).resolve().name == 'rustup':
        # Resolve the selected launcher itself; its directory need not be on PATH.
        rustup = str(Path(found).resolve())
        try:
            result = subprocess.run([rustup, 'which', name], capture_output=True, timeout=5,
                env={'PATH': '/usr/bin:/bin', 'HOME': str(Path.home()), 'RUSTUP_AUTO_INSTALL': '0'})
            resolved = Path(result.stdout.decode().strip())
            return str(resolved.resolve()) if result.returncode == 0 and resolved.is_file() and os.access(resolved, os.X_OK) else None
        except (OSError, ValueError, UnicodeError, subprocess.TimeoutExpired):
            return None
    return str(Path(found).resolve())


class Workspace:
    def __init__(self, root):
        incoming = Path(root).absolute()
        if incoming.is_symlink():
            raise WorkspaceError('unsafe_root')
        incoming.mkdir(parents=True, exist_ok=True)
        self.root = incoming.resolve()
        if not self.root.is_dir():
            raise WorkspaceError('unsafe_root')
        self._lock = threading.RLock()
        self._running = False
        self._history = {}
        self._verified = {}
        self._retired_app_files = {}
        self._packaged_app = None
        self._probe_cache = set()
        self._loopback_leases = {}
        self.last_test_ports = ()
        self._api_sessions = {}
        self._lease_cancel = None
        self._lease_loop = None
        self._data = None
        self._migration_stages = {}
        self._sdk = None
        self._node_isolation_supported = False
        if platform.system() == 'Darwin':
            try:
                sdk = subprocess.run(['/usr/bin/xcrun', '--sdk', 'macosx', '--show-sdk-path'],
                                     capture_output=True, timeout=5, env={'PATH': '/usr/bin:/bin'})
                candidate = Path(sdk.stdout.decode().strip())
                if sdk.returncode == 0 and candidate.is_dir():
                    self._sdk = str(candidate.resolve())
            except (OSError, ValueError, UnicodeError, subprocess.TimeoutExpired):
                pass
        self._tools = {'python': str(Path(sys.executable).resolve()),
                       'rustc': _tool('rustc'), 'cargo': _tool('cargo'), 'node': _tool('node'),
                       'sandbox-exec': _tool('sandbox-exec'), 'clang': None,
                       'ffmpeg': _tool('ffmpeg'), 'ffprobe': _tool('ffprobe')}
        if self._tools['node']:
            try:
                help_result = subprocess.run([self._tools['node'], '--help'], capture_output=True, timeout=5,
                                             env={'PATH': '/usr/bin:/bin'})
                self._node_isolation_supported = b'--test-isolation' in help_result.stdout
            except (OSError, subprocess.TimeoutExpired):
                pass
        if platform.system() == 'Darwin':
            try:
                linker = subprocess.run(['/usr/bin/xcrun', '--find', 'clang'], capture_output=True, timeout=5,
                                        env={'PATH': '/usr/bin:/bin'})
                candidate = Path(linker.stdout.decode().strip())
                if linker.returncode == 0 and candidate.is_file():
                    self._tools['clang'] = str(candidate.resolve())
            except (OSError, ValueError, UnicodeError, subprocess.TimeoutExpired):
                pass
        for directory in ('.earendel', '.earendel/history', '.earendel-tmp', 'build'):
            self._mkdir(directory)
        self._sources()
        self._seal_receipt = self._read_seal_receipt()
        if self._seal_receipt is not None:
            receipt = self._validate_seal_receipt(self._seal_receipt)
            # Disk receipts authorize strict replacement only, never execution/export.
            self._retired_app_files = {row['path']: row for row in receipt['files']}
            self._packaged_app = receipt['packaged']

    def _read_seal_receipt(self):
        try:
            return self._bytes('.earendel/app-seals.json', internal=True, limit=MAX_FILE_BYTES)
        except WorkspaceError as exc:
            if str(exc) == 'file_not_found':
                return None
            raise WorkspaceError('invalid_app_receipt') from exc

    def _validate_seal_receipt(self, payload):
        try:
            data = json.loads(payload)
            if (not isinstance(data, dict) or set(data) != {'version', 'root', 'files', 'packaged'}
                    or type(data['version']) is not int or data['version'] != 1
                    or data['root'] != str(self.root) or not isinstance(data['files'], list)
                    or not 3 <= len(data['files']) <= MAX_FILES):
                raise ValueError()
            paths = set()
            total = 0
            for row in data['files']:
                if (not isinstance(row, dict) or set(row) != {'path', 'bytes', 'sha256', 'kind', 'executable', 'mode'}
                        or not isinstance(row['path'], str) or row['path'] in paths
                        or type(row['bytes']) is not int or not 0 <= row['bytes'] <= MAX_ARCHIVE_BYTES
                        or not isinstance(row['sha256'], str) or not re.fullmatch('[0-9a-f]{64}', row['sha256'])
                        or row['kind'] != 'artifact' or type(row['executable']) is not bool
                        or type(row['mode']) is not int or row['mode'] != (0o755 if row['executable'] else 0o644)):
                    raise ValueError()
                match = re.fullmatch(r'build/([A-Za-z0-9][A-Za-z0-9 _-]{0,63})\.app/Contents/(.+)', row['path'])
                if not match or match[2] not in ('MacOS/' + match[1], 'Info.plist', '_CodeSignature/CodeResources'):
                    raise ValueError()
                if row['executable'] != (match[2] == 'MacOS/' + match[1]):
                    raise ValueError()
                paths.add(row['path'])
                total += row['bytes']
            if total > MAX_ARCHIVE_BYTES:
                raise ValueError()
            for path in paths:
                app = path.split('/Contents/')[0]
                if not {app + '/Contents/MacOS/' + Path(app).stem, app + '/Contents/Info.plist',
                        app + '/Contents/_CodeSignature/CodeResources'} <= paths:
                    raise ValueError()
            marker = data['packaged']
            if (not isinstance(marker, dict) or set(marker) != {'path', 'executable', 'info', 'build_sha256'}
                    or not isinstance(marker['path'], str)
                    or not re.fullmatch(r'build/[A-Za-z0-9][A-Za-z0-9 _-]{0,63}\.app', marker['path'])
                    or marker['executable'] != marker['path'] + '/Contents/MacOS/' + Path(marker['path']).stem
                    or marker['info'] != marker['path'] + '/Contents/Info.plist'
                    or marker['executable'] not in paths or marker['info'] not in paths
                    or not isinstance(marker['build_sha256'], str)
                    or not re.fullmatch('[0-9a-f]{64}', marker['build_sha256'])):
                raise ValueError()
            return data
        except (ValueError, TypeError, KeyError, UnicodeError, RecursionError) as exc:
            raise WorkspaceError('invalid_app_receipt') from exc

    def _restore_seal_receipt(self, previous):
        if previous is None:
            with self._parent('.earendel/app-seals.json', internal=True) as (parent, name):
                os.unlink(name, dir_fd=parent)
        else:
            self._atomic('.earendel/app-seals.json', previous, internal=True)

    @contextmanager
    def _parent(self, relative, create=False, internal=False):
        parts = self._parts(relative, internal=internal)
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        opened = [os.open(self.root, flags)]
        try:
            for part in parts[:-1]:
                if create:
                    try:
                        os.mkdir(part, mode=0o700, dir_fd=opened[-1])
                    except FileExistsError:
                        pass
                opened.append(os.open(part, flags, dir_fd=opened[-1]))
            yield opened[-1], parts[-1]
        except OSError as exc:
            raise WorkspaceError('unsafe_path') from exc
        finally:
            for fd in reversed(opened):
                os.close(fd)

    def _parts(self, relative, internal=False):
        if (not isinstance(relative, str) or not relative or '\\' in relative or '\0' in relative
                or len(relative) > 240 or relative.startswith('/') or ':' in relative):
            raise WorkspaceError('unsafe_path')
        pieces = relative.split('/')
        if any(piece in ('', '.', '..') for piece in pieces):
            raise WorkspaceError('unsafe_path')
        if not internal:
            for piece in pieces:
                lower = piece.lower()
                if (piece.startswith('.') or lower in _INTERNAL or lower in _SECRET_NAMES
                        or Path(lower).stem in _SECRET_NAMES
                        or lower.startswith('.env') or Path(lower).suffix in _SECRET_SUFFIXES):
                    raise WorkspaceError('restricted_file')
        return pieces

    def _mkdir(self, relative):
        with self._parent(relative, create=True, internal=True) as (parent, name):
            try:
                os.mkdir(name, mode=0o700, dir_fd=parent)
            except FileExistsError:
                pass
            descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            os.close(descriptor)

    def _bytes(self, relative, internal=False, limit=MAX_FILE_BYTES):
        with self._parent(relative, internal=internal) as (parent, name):
            try:
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            except FileNotFoundError as exc:
                raise WorkspaceError('file_not_found') from exc
            with os.fdopen(fd, 'rb') as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise WorkspaceError('unsafe_path')
                payload = stream.read(limit + 1)
                if len(payload) > limit:
                    raise WorkspaceError('file_too_large')
                return payload

    def _atomic(self, relative, payload, internal=False, mode=0o600):
        with self._parent(relative, create=True, internal=internal) as (parent, name):
            try:
                previous = os.stat(name, dir_fd=parent, follow_symlinks=False)
                if not stat.S_ISREG(previous.st_mode) or previous.st_nlink != 1:
                    raise WorkspaceError('unsafe_path')
            except FileNotFoundError:
                pass
            temporary = '.earendel-write-' + uuid.uuid4().hex
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         mode, dir_fd=parent)
            try:
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(payload)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, name, src_dir_fd=parent, dst_dir_fd=parent)
            finally:
                try:
                    os.unlink(temporary, dir_fd=parent)
                except FileNotFoundError:
                    pass

    def _sources(self):
        rows = []
        total = 0
        for directory, dirs, names in os.walk(self.root, followlinks=False):
            base = Path(directory)
            if base == self.root:
                dirs[:] = [d for d in dirs if d not in ('.earendel', '.earendel-tmp', 'build')]
            for name in list(dirs):
                if (base / name).is_symlink():
                    raise WorkspaceError('unsafe_path')
                if name == '__pycache__':
                    dirs.remove(name)
                    continue
                self._parts((base / name).relative_to(self.root).as_posix())
            for name in sorted(names):
                relative = (base / name).relative_to(self.root).as_posix()
                self._parts(relative)
                payload = self._bytes(relative)
                try:
                    payload.decode('utf-8')
                except UnicodeError as exc:
                    raise WorkspaceError('binary_source') from exc
                total += len(payload)
                if total > MAX_SOURCE_BYTES or len(rows) >= MAX_FILES:
                    raise WorkspaceError('source_limit')
                rows.append({'path': relative, 'bytes': len(payload), 'sha256': _digest(payload),
                             'kind': 'source', 'executable': False})
        return sorted(rows, key=lambda row: row['path'])

    def remove_stray_outputs(self):
        """Delete build/ directories a project's own tests or programs created below the root
        (2026-10-20: tests/build/ from a node test made every later listing fail). The listing
        stays fail-closed; only real directories inside the root named build are removed."""
        removed = []
        with self._lock:
            for directory, dirs, _ in os.walk(self.root, followlinks=False):
                base = Path(directory)
                if base == self.root:
                    dirs[:] = [d for d in dirs if d not in ('.earendel', '.earendel-tmp', 'build')]
                    continue
                for name in list(dirs):
                    path = base / name
                    if name == 'build' and not path.is_symlink() and path.resolve().is_relative_to(self.root.resolve()):
                        shutil.rmtree(path)
                        dirs.remove(name)
                        removed.append(path.relative_to(self.root).as_posix())
        return removed

    def list_files(self):
        with self._lock:
            return self._sources()

    def read_file(self, relative_path):
        with self._lock:
            try:
                return self._bytes(relative_path).decode('utf-8')
            except UnicodeError as exc:
                raise WorkspaceError('binary_source') from exc

    def write_file(self, relative_path, text):
        if not isinstance(text, str):
            raise WorkspaceError('invalid_text')
        try:
            payload = text.encode('utf-8')
        except UnicodeError as exc:
            raise WorkspaceError('invalid_text') from exc
        if len(payload) > MAX_FILE_BYTES:
            raise WorkspaceError('file_too_large')
        with self._lock:
            if self._running or self._api_sessions:
                raise WorkspaceError('workspace_busy')
            self._parts(relative_path)
            rows = self._sources()
            old_row = next((row for row in rows if row['path'] == relative_path), None)
            size = sum(row['bytes'] for row in rows) - (old_row['bytes'] if old_row else 0) + len(payload)
            if size > MAX_SOURCE_BYTES or (old_row is None and len(rows) >= MAX_FILES):
                raise WorkspaceError('source_limit')
            previous = self._bytes(relative_path) if old_row else None
            if previous is not None:
                snapshot = '.earendel/history/' + uuid.uuid4().hex
                self._atomic(snapshot, previous, internal=True)
                self._history.setdefault(relative_path, []).append(snapshot)
            else:
                self._history.setdefault(relative_path, []).append(None)
            self._atomic(relative_path, payload)
            self._invalidate_artifacts()
            return {'path': relative_path, 'bytes': len(payload), 'sha256': _digest(payload)}

    def delete_file(self, relative_path):
        """Remove one source file (a regular file, never build/ or host files); kept in the file's
        history like a write, so rollback_file restores it."""
        with self._lock:
            if self._running or self._api_sessions:
                raise WorkspaceError('workspace_busy')
            self._parts(relative_path)
            if not any(row['path'] == relative_path for row in self._sources()):
                raise WorkspaceError('file_missing')
            previous = self._bytes(relative_path)
            snapshot = '.earendel/history/' + uuid.uuid4().hex
            self._atomic(snapshot, previous, internal=True)
            with self._parent(relative_path) as (parent, name):
                info = os.stat(name, dir_fd=parent, follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode):
                    raise WorkspaceError('unsafe_path')
                os.unlink(name, dir_fd=parent)
            self._history.setdefault(relative_path, []).append(snapshot)
            self._invalidate_artifacts()
            return {'path': relative_path, 'deleted': True}

    def rollback_file(self, relative_path):
        with self._lock:
            if self._running or self._api_sessions:
                raise WorkspaceError('workspace_busy')
            self._parts(relative_path)
            versions = self._history.get(relative_path)
            if not versions:
                raise WorkspaceError('no_previous_version')
            previous = versions[-1]
            if previous is None:
                with self._parent(relative_path) as (parent, name):
                    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
                    if not stat.S_ISREG(info.st_mode):
                        raise WorkspaceError('unsafe_path')
                    os.unlink(name, dir_fd=parent)
            else:
                payload = self._bytes(previous, internal=True)
                rows = self._sources()
                total = sum(row['bytes'] for row in rows if row['path'] != relative_path) + len(payload)
                existing = any(row['path'] == relative_path for row in rows)
                if total > MAX_SOURCE_BYTES or (not existing and len(rows) >= MAX_FILES):
                    raise WorkspaceError('source_limit')
                self._atomic(relative_path, payload)
            versions.pop()
            self._invalidate_artifacts()
            return {'rolled_back': True}

    def prerequisites(self):
        # The plan actor puts this dict in its prompt, whose budget is pinned to the byte:
        # programs only run_command uses are reported by commands() instead.
        return {'platform': platform.system(),
                'tools': {k: v for k, v in self._tools.items() if k not in ('ffmpeg', 'ffprobe')},
                'sandbox_available': platform.system() == 'Darwin' and bool(self._tools['sandbox-exec']),
                'app_signing_available': Path('/usr/bin/codesign').is_file() and os.access('/usr/bin/codesign', os.X_OK),
                'loopback_profiles': sorted(LOOPBACK_PROFILES), 'sdk': self._sdk,
                'runtime_child_processes': True,  # python_test, node_test, launch_cli (CHILD_PROFILES)
                'node_test_isolation_none': self._node_isolation_supported,
                'disabled_profiles': {'cargo_build': 'untrusted_build_script_lifecycle',
                                      'cargo_test': 'untrusted_build_script_lifecycle'},
                'compiler_children': 'trusted_rustc_clang_only'}

    def commands(self):
        """Which run_command programs are installed, and the package-install state (M2)."""
        return {'commands': {name: bool(self._tools[tool]) for name, tool in sorted(COMMAND_TOOLS.items())},
                'package_install': 'unavailable_until_local_mirror'}

    def shell_programs(self):
        """name -> path of every program run_shell's PATH offers: the run_command programs that are
        installed and the SHELL_TOOLS macOS ships in /bin or /usr/bin."""
        programs = {name: self._tools[tool] for name, tool in COMMAND_TOOLS.items() if self._tools[tool]}
        # `sh` is the same shell: zsh started under that name emulates sh (run 1b: `sh -c "$c"` found no sh).
        programs['sh'] = SHELL_COMMAND[0]
        for name in SHELL_TOOLS:
            found = next((path for path in ('/bin/' + name, '/usr/bin/' + name)
                          if os.path.isfile(path) and os.access(path, os.X_OK)), None)
            if found:
                programs[name] = found
        return dict(sorted(programs.items()))

    def _environment(self, private, test_ports=(), path=None):
        home = private / 'home'
        temporary = private / 'tmp'
        home.mkdir(mode=0o700)
        temporary.mkdir(mode=0o700)
        tool_dirs = {str(Path(path).parent) for path in self._tools.values() if path}
        environment = {'PATH': ':'.join(sorted(tool_dirs)) + ':/usr/bin:/bin', 'HOME': str(home),
                'TMPDIR': str(temporary) + '/', 'LANG': 'en_US.UTF-8', 'LC_ALL': 'en_US.UTF-8',
                'PYTHONNOUSERSITE': '1', 'PYTHONDONTWRITEBYTECODE': '1', 'CARGO_NET_OFFLINE': 'true',
                'OPENSSL_CONF': '/dev/null',
                'CARGO_HOME': str(home / '.cargo')}
        if path:
            environment['PATH'] = path
            environment['TMPPREFIX'] = str(temporary / 'zsh')
        if self._sdk:
            environment['SDKROOT'] = self._sdk
        if test_ports:
            environment[TEST_PORTS_ENV] = ','.join(str(port) for port in test_ports)
        if self._tools['clang']:
            architecture = 'AARCH64' if platform.machine() == 'arm64' else 'X86_64'
            environment['CARGO_TARGET_' + architecture + '_APPLE_DARWIN_LINKER'] = self._tools['clang']
        return environment

    def _lease_loopback_listener(self, ipv6=False):
        """Allocate a one-run host capability, retaining its real listener/FD.

        Future host API servers may use listener directly; close via the lease,
        never close/rebind its socket while a sandbox is using the capability.
        No caller/model port, address or persisted receipt grants this authority.
        """
        if type(ipv6) is not bool:
            raise WorkspaceError('invalid_loopback_lease')
        with self._lock:
            if self._running:
                raise WorkspaceError('workspace_busy')
            lease = _LoopbackLease(self, ipv6)
            self._loopback_leases[lease._token] = lease
            self._probe_cache.clear()
            return lease

    def _lease_snapshot(self):
        with self._lock:
            rows = []
            for token, lease in self._loopback_leases.items():
                if lease._workspace is not self or lease._revoked:
                    continue
                try:
                    other = '::1' if lease._endpoint[0] == '127.0.0.1' else '127.0.0.1'
                    if (lease.fileno() < 0 or lease._guard.fileno() < 0
                            or lease.listener.getsockname()[:2] != lease._endpoint
                            or lease._guard.getsockname()[:2] != (other, lease._endpoint[1])):
                        continue
                    rows.append((token, lease.fileno(), lease._guard.fileno(), *lease._endpoint))
                except OSError:
                    continue
            return tuple(sorted(rows))

    def _release_loopback_leases(self):
        with self._lock:
            had_leases = bool(self._loopback_leases)
            for lease in self._loopback_leases.values():
                if lease._workspace is not self:
                    continue
                lease._revoked = True
                api_cancel = self._api_sessions.get(lease._token)
                if api_cancel is not None:
                    api_cancel()
                    continue
                lease.listener.close()
                lease._guard.close()
            self._loopback_leases = {token: lease for token, lease in self._loopback_leases.items()
                                      if token in self._api_sessions}
            if had_leases:
                self._probe_cache.clear()

    def _policy(self, private, loopback=False, gui=False, compiler=False, children=False, writes='workspace',
                screen_capture=False, test_ports=()):
        if not all(type(port) is int and 0 < port < 65536 for port in test_ports):
            raise WorkspaceError('invalid_test_ports')
        reads = ['/System/Library', '/usr/lib', '/usr/bin', '/usr/share', '/usr/libexec',
                 '/Library/Developer', '/Library/Fonts', '/Library/Frameworks',
                 '/Applications/Xcode.app', '/opt/homebrew/Cellar', '/opt/homebrew/opt',
                 '/opt/homebrew/lib', '/opt/homebrew/bin', '/opt/homebrew/Frameworks',
                 '/private/etc/ssl', self.root,
                 Path(self._tools['python']).parent.parent]
        for name in ('rustc', 'cargo'):
            if self._tools[name]:
                reads.append(Path(self._tools[name]).parent.parent)
        executable = [path for name, path in self._tools.items() if path and name != 'sandbox-exec']
        executable += ['/usr/bin/clang', '/usr/bin/cc', '/usr/bin/ld', '/usr/bin/xcrun', '/usr/bin/codesign']
        lines = ['(version 1)', '(deny default)', '(deny process-info-setcontrol)',
                 '(allow process-exec ' + ' '.join('(literal ' + _quote(path) + ')' for path in executable) +
                 ' (subpath ' + _quote(self.root / 'build') + ') (subpath ' + _quote(Path(self._tools['python']).parent.parent) + ') (subpath "/Applications/Xcode.app"))',
                 '(allow sysctl-read)', '(allow file-read-metadata)', '(allow file-read* ' + ' '.join('(subpath ' + _quote(path) + ')' for path in reads) +
                 ' (literal "/") (literal "/dev/null") (literal "/dev/random") (literal "/dev/urandom"))',
                 ('(allow file-write* (subpath ' + _quote(self.root) + ') (literal "/dev/null"))' if writes == 'workspace' else
                  '(allow file-write* (subpath ' + _quote(private) + ') (literal "/dev/null"))' if writes == 'private' else
                  '(allow file-write* (subpath ' + _quote(self.root / 'build') + ') (subpath ' + _quote(private) + ') (literal "/dev/null"))'),
                 '(deny file-write* (subpath ' + _quote(self.root / '.earendel') + '))',
                 '(deny file-read* (subpath ' + _quote(self.root / '.earendel/data') + '))',
                 '(deny file-read* (subpath ' + _quote(self.root / '.earendel-tmp/data-stages') + '))']
        if compiler or children:
            lines.append('(allow process-fork)')
        if children:
            # A test may start the real program (a server) and must be able to stop it; signals
            # reach only the run's own children, never another process (measured 2026-10-20).
            lines.append('(allow signal (target children))')
        if loopback:
            for _, _, _, _, port in self._lease_snapshot():
                endpoint = 'localhost:' + str(port)
                lines.append('(allow network-inbound (local tcp ' + _quote(endpoint) + '))')
                lines.append('(allow network-outbound (remote tcp ' + _quote(endpoint) + '))')
        for port in test_ports:
            endpoint = 'localhost:' + str(port)
            lines.append('(allow network-inbound (local tcp ' + _quote(endpoint) + '))')
            lines.append('(allow network-outbound (remote tcp ' + _quote(endpoint) + '))')
        if gui:
            services = ['com.apple.windowserver.active', 'com.apple.windowserver', 'com.apple.cfprefsd.daemon',
                        'com.apple.cfprefsd.agent', 'com.apple.FontObjectsServer', 'com.apple.fonts',
                        'com.apple.coreservices.launchservicesd', 'com.apple.CARenderServer',
                        'com.apple.windowmanager.server', 'com.apple.tccd.system']
            if screen_capture:
                # Only for observe_app, so the developer can try an app that watches the screen
                # (the SDK's capture_screen). Bisected 2026-10-20 on macOS 27 as the minimum.
                # macOS does not ask again: the sandboxed child inherits the Screen Recording
                # grant of the responsible host app. Network stays denied and writes are limited
                # to the run's private directory, so captured pixels can only reach the probe log.
                services.append('com.apple.replayd')
                lines.append('(allow iokit-open (iokit-user-client-class "IOSurfaceRootUserClient"))')
            lines.append('(allow mach-lookup ' + ' '.join('(global-name ' + _quote(s) + ')' for s in services) + ')')
            # Own AX server registration lets the host inspect this app. Cross-process
            # AX lookups remain denied, even when host responsibility conveys TCC trust.
            lines.extend(['(allow mach-register (local-name "com.apple.axserver"))', '(deny appleevent-send)'])
        return '\n'.join(lines)

    def data_store(self):
        """Host-only copied data, never a planner source or path capability."""
        with self._lock:
            if self._data is None:
                self._data = DataStore(self.root)
            return self._data

    def import_copied_data(self, source, *, closed_confirmed=False, cancel_event=None):
        """Native host calls only, after stopping the project's owned preview."""
        with self._lock:
            if self._running or self._api_sessions:
                raise WorkspaceError('workspace_busy')
            return self.data_store().import_selected(source, closed_confirmed=closed_confirmed,
                                                     cancel_event=cancel_event)

    def rollback_copied_data(self, data_id, *, cancel_event=None):
        """Host-authorized pointer rollback; no SQL process or source mutation."""
        with self._lock:
            if self._running or self._api_sessions:
                raise WorkspaceError('workspace_busy')
            return self.data_store().rollback(data_id, cancel_event=cancel_event)

    def _migration_policy(self, migration):
        lines = self._policy(migration.directory).splitlines()
        stage_denial = '(deny file-read* (subpath ' + _quote(self.root / '.earendel-tmp/data-stages') + '))'
        lines = [line for line in lines if not line.startswith('(allow file-write*') and line != stage_denial]
        lines.extend([
            '(allow file-write* (subpath ' + _quote(migration.directory) + ') (literal "/dev/null"))',
            '(deny file-write* (literal ' + _quote(migration.sql) + '))',
            '(deny file-read* (require-all (subpath ' + _quote(self.root / '.earendel-tmp') +
            ') (require-not (subpath ' + _quote(migration.directory) + '))))'])
        return '\n'.join(lines)

    async def _migration_probe(self, migration, cancel_event=None):
        """Exercise the exact stage policy with host-owned synthetic canaries."""
        canary = self.root / '.earendel/data' / ('probe-' + uuid.uuid4().hex)
        forbidden = self.root / ('migration-probe-' + uuid.uuid4().hex + '.txt')
        other = migration.directory.parent / ('other-' + uuid.uuid4().hex)
        probe_private = migration.directory / ('probe-' + uuid.uuid4().hex)
        probe_private.mkdir(mode=0o700)
        self._atomic(canary.relative_to(self.root).as_posix(), b'owned canary', internal=True)
        other.write_bytes(b'owned canary')
        code = ('import errno,json,os; result={}\n'
                'for label,path,flags in ' + repr([
                    ('canonical_read', str(canary), os.O_RDONLY),
                    ('other_stage_read', str(other), os.O_RDONLY),
                    ('source_write', str(forbidden), os.O_WRONLY | os.O_CREAT),
                    ('sql_write', str(migration.sql), os.O_WRONLY)]) + ':\n'
                ' try: fd=os.open(path,flags,0o600)\n'
                ' except OSError as e: result[label]=e.errno in (errno.EPERM,errno.EACCES)\n'
                ' else: os.close(fd); result[label]=False\n'
                'print(json.dumps(result,sort_keys=True))')
        try:
            result = await self._execute([self._tools['python'], '-I', '-B', '-c', code],
                self._migration_policy(migration), probe_private, 10, cancel_event)
            return (result['ok'] and not forbidden.exists() and json.loads(result['stdout']) ==
                    {'canonical_read': True, 'other_stage_read': True,
                     'source_write': True, 'sql_write': True})
        except (ValueError, OSError):
            return False
        finally:
            canary.unlink(missing_ok=True)
            other.unlink(missing_ok=True)
            forbidden.unlink(missing_ok=True)
            shutil.rmtree(probe_private, ignore_errors=True)

    async def stage_migration(self, data_id, expected_version, path='migration.sql',
                              cancel_event=None, timeout=MIGRATION_SECONDS):
        """Execute on a physical stage only. A successful check never promotes."""
        base = {'ok': False, 'exit_code': None, 'stdout': '', 'stderr': '',
                'timed_out': False, 'cancelled': False}
        if (type(timeout) not in (int, float) or not 0 < timeout <= MIGRATION_SECONDS
                or type(expected_version) is not int):
            return {**base, 'reason': 'invalid_migration_timeout_or_version'}
        if platform.system() != 'Darwin' or not self._tools['sandbox-exec']:
            return {**base, 'reason': 'sandbox_unavailable'}
        with self._lock:
            if self._running or self._api_sessions:
                return {**base, 'reason': 'workspace_busy'}
            self._running = True
            self._lease_cancel = asyncio.Event()
            self._lease_loop = asyncio.get_running_loop()
        private = self.root / '.earendel-tmp/data-stages' / uuid.uuid4().hex
        migration = None
        retained = False
        deadline = asyncio.get_running_loop().time() + timeout
        def remaining():
            value = deadline - asyncio.get_running_loop().time()
            if value <= 0:
                raise TimeoutError()
            return value
        try:
            self._mkdir(private.relative_to(self.root).as_posix())
            if cancel_event is not None and cancel_event.is_set():
                return {**base, 'cancelled': True, 'reason': 'cancelled'}
            before = {row['path']: row['sha256'] for row in self._sources()}
            sql = self.read_file(path)
            async with asyncio.timeout(remaining()):
                if not await self._probe(private, False, False):
                    return {**base, 'reason': 'sandbox_probe_failed'}
            remaining()
            migration = self.data_store().prepare_migration(data_id, sql, private,
                expected_version=expected_version, cancel_event=cancel_event)
            async with asyncio.timeout(remaining()):
                if not await self._migration_probe(migration, cancel_event):
                    cancelled = self._lease_cancel.is_set() or cancel_event is not None and cancel_event.is_set()
                    return {**base, 'cancelled': bool(cancelled),
                            'reason': 'cancelled' if cancelled else 'migration_sandbox_probe_failed'}
            result = await self._execute(migration.argv(self._tools['python']),
                self._migration_policy(migration), migration.directory, remaining(), cancel_event)
            if self._lease_cancel.is_set() or cancel_event is not None and cancel_event.is_set():
                return {**result, 'ok': False, 'cancelled': True, 'reason': 'cancelled'}
            if {row['path']: row['sha256'] for row in self._sources()} != before:
                return {**result, 'ok': False, 'reason': 'sources_changed'}
            if not result['ok']:
                return result
            proof = self.data_store().verify_stage(migration, result, cancel_event=cancel_event)
            remaining()
            stage = {'ok': True, 'migration': migration, 'execution': result, 'proof': proof}
            self._migration_stages[migration.token] = (stage, path, before, dict(result))
            retained = True
            return stage
        except (WorkspaceError, DataError) as exc:
            return {**base, 'reason': str(exc)}
        except TimeoutError:
            return {**base, 'timed_out': True, 'reason': 'timeout'}
        except OSError:
            return {**base, 'reason': 'migration_io_error'}
        finally:
            if migration is not None and not retained:
                self.data_store().discard(migration)
            # Physical stage bytes are retained for failure evidence. No binary
            # stage is exposed through source listing or either ZIP exporter.
            if migration is None:
                shutil.rmtree(private, ignore_errors=True)
            with self._lock:
                self._release_loopback_leases()
                self._lease_cancel = None
                self._lease_loop = None
                self._running = False

    def promote_migration(self, stage, cancel_event=None):
        """Final host phase, bound to the exact successful check and sources."""
        with self._lock:
            migration = stage.get('migration') if isinstance(stage, dict) else None
            pending = self._migration_stages.get(getattr(migration, 'token', None))
            if pending is None or pending[0] is not stage:
                raise WorkspaceError('invalid_migration_stage')
            if self._running or self._api_sessions:
                raise WorkspaceError('workspace_busy')
            if {row['path']: row['sha256'] for row in self._sources()} != pending[2]:
                raise WorkspaceError('sources_changed')
            if _digest(self._bytes(pending[1])) != migration.sql_sha256:
                raise WorkspaceError('sources_changed')
            return self.data_store().promote(migration, pending[3], cancel_event=cancel_event)

    def recover_migration_promotion(self, stage):
        """Resolve an interrupted receipt publication without executing SQL again."""
        with self._lock:
            migration = stage.get('migration') if isinstance(stage, dict) else None
            pending = self._migration_stages.get(getattr(migration, 'token', None))
            if pending is None or pending[0] is not stage:
                raise WorkspaceError('invalid_migration_stage')
            if self._running or self._api_sessions:
                raise WorkspaceError('workspace_busy')
            return self.data_store().recover_promotion(migration)

    def discard_migration(self, stage):
        with self._lock:
            migration = stage.get('migration') if isinstance(stage, dict) else None
            pending = self._migration_stages.get(getattr(migration, 'token', None))
            if pending is None or pending[0] is not stage:
                raise WorkspaceError('invalid_migration_stage')
            del self._migration_stages[migration.token]
            try:
                self.data_store().discard(migration)
            except DataError as exc:
                if str(exc) != 'invalid_stage':
                    raise

    async def _execute(self, argv, policy, private, timeout, cancel_event=None, *,
                       _inherited_fds=(), _on_spawn=None, sweep=False, cwd=None, file_limit=MAX_ARCHIVE_BYTES,
                       stdin=None, probe_env=None, test_ports=None, path=None):
        if any(event is not None and event.is_set() for event in (cancel_event, self._lease_cancel)):
            return {'ok': False, 'exit_code': None, 'stdout': '', 'stderr': '',
                    'timed_out': False, 'cancelled': True}
        policy_path = self.root / '.earendel' / ('policy-' + uuid.uuid4().hex)
        self._atomic(policy_path.relative_to(self.root).as_posix(), policy.encode(), internal=True)
        def limits():
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            resource.setrlimit(resource.RLIMIT_FSIZE, (file_limit, file_limit))
            resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
            resource.setrlimit(resource.RLIMIT_CPU, (max(1, math.ceil(timeout)) + 2, max(1, math.ceil(timeout)) + 2))
        result = {'ok': False, 'exit_code': None, 'stdout': '', 'stderr': '',
                  'timed_out': False, 'cancelled': False}
        process = None
        drains = []
        stop = None
        try:
            env = self._environment(private, test_ports.ports if test_ports is not None else (), path)
            if probe_env:
                env.update({key: value for key, value in probe_env.items() if key.startswith('EARENDEL_PROBE')})
            if test_ports is not None:
                test_ports.hand_over()
            process = await asyncio.create_subprocess_exec(self._tools['sandbox-exec'], '-f', str(policy_path),
                *argv, cwd=cwd or self.root, env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
                start_new_session=True, preexec_fn=limits, pass_fds=_inherited_fds)
            if stdin is not None:
                async def feed():
                    try:
                        process.stdin.write(stdin)
                        await process.stdin.drain()
                    except (BrokenPipeError, ConnectionResetError):
                        pass
                    finally:
                        process.stdin.close()
                asyncio.create_task(feed())
            async def drain(stream):
                head = bytearray()
                tail = bytearray()
                seen = 0
                half = MAX_OUTPUT_BYTES // 2
                while True:
                    chunk = await stream.read(8192)
                    if not chunk:
                        break
                    seen += len(chunk)
                    head.extend(chunk[:max(0, half - len(head))])
                    tail.extend(chunk)
                    if len(tail) > half:
                        del tail[:-half]
                if seen <= MAX_OUTPUT_BYTES:
                    overlap = max(0, len(head) + len(tail) - seen)
                    decoded = (bytes(head) + bytes(tail[overlap:])).decode('utf-8', 'replace')
                    if len(decoded.encode('utf-8')) <= MAX_OUTPUT_BYTES:
                        return decoded
                # Reserve space for the omission count and retain both ends.
                # Invalid UTF-8 may expand on replacement; trim original bytes
                # until each decoded end fits its share of the output budget.
                budget = (MAX_OUTPUT_BYTES - 128) // 2
                def piece(raw, first):
                    raw = bytes(raw)
                    while True:
                        decoded = raw.decode('utf-8', 'replace')
                        excess = len(decoded.encode('utf-8')) - budget
                        if excess <= 0:
                            return raw, decoded
                        remove = max(1, (excess + 2) // 3)
                        raw = raw[:-remove] if first else raw[remove:]
                first, first_text = piece(head, True)
                last, last_text = piece(tail, False)
                omitted = seen - len(first) - len(last)
                marker = '\n[... ' + str(omitted) + ' bytes omitted ...]\n'
                return first_text + marker + last_text
            drains = [asyncio.create_task(drain(process.stdout)), asyncio.create_task(drain(process.stderr))]
            if _on_spawn is not None:
                _on_spawn(process)
            async def direct_exit():
                # asyncio Process.wait can await pipe EOF held by descendants.
                # Observe the reaped direct child, then kill its whole group.
                while process.returncode is None:
                    await asyncio.sleep(.02)
            wait = asyncio.create_task(direct_exit())
            async def stopped():
                events = [event for event in (cancel_event, self._lease_cancel) if event is not None]
                tasks = [asyncio.create_task(event.wait()) for event in events]
                try:
                    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
            stop = asyncio.create_task(stopped()) if cancel_event is not None or self._lease_cancel is not None else None
            waiting = [wait] + ([stop] if stop else [])
            done, _ = await asyncio.wait(waiting, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
            result['cancelled'] = bool(stop and stop in done)
            result['timed_out'] = not done
            if stop:
                stop.cancel()
            wait.cancel()
            # Kill descendants too even if the direct process exited normally.
            _kill_group(process.pid)
            await process.wait()
            if sweep:
                # A child that left the group still holds the output pipes: kill it before
                # reading to EOF, and never wait on output for long after the program ended.
                await asyncio.to_thread(self._sweep, *(() if sweep is True else (sweep,)))
            done_drains, _ = await asyncio.wait(drains, timeout=10)
            if len(done_drains) < len(drains):
                for task in drains:
                    task.cancel()
                await asyncio.gather(*drains, return_exceptions=True)
                result['reason'] = 'output_held_by_child'
                result['stdout'] = drains[0].result() if drains[0] in done_drains else ''
                result['stderr'] = drains[1].result() if drains[1] in done_drains else ''
            else:
                result['stdout'], result['stderr'] = drains[0].result(), drains[1].result()
            result['exit_code'] = process.returncode
            result['ok'] = (process.returncode == 0 and not result['cancelled'] and not result['timed_out']
                            and result.get('reason') != 'output_held_by_child')
        except asyncio.CancelledError:
            if process is not None:
                _kill_group(process.pid)
                await process.wait()
                if drains:
                    await asyncio.gather(*drains, return_exceptions=True)
            if stop:
                stop.cancel()
            if 'wait' in locals():
                wait.cancel()
            raise
        except OSError:
            result['reason'] = 'process_unavailable'
        finally:
            # Spawn callbacks and startup setup may fail after the real child
            # exists. Always terminate/reap before releasing policy/capability.
            if process is not None and process.returncode is None:
                _kill_group(process.pid)
                await process.wait()
                if drains:
                    await asyncio.gather(*drains, return_exceptions=True)
            if stop:
                stop.cancel()
                await asyncio.gather(stop, return_exceptions=True)
            if any(event is not None and event.is_set() for event in (cancel_event, self._lease_cancel)):
                result['ok'] = False
                result['cancelled'] = True
            try:
                policy_path.unlink()
            except FileNotFoundError:
                pass
        return result

    async def _probe(self, private, loopback, gui, compiler=False, children=False):
        key = (loopback, gui, compiler, children, self._lease_snapshot() if loopback else ())
        if key in self._probe_cache:
            return True
        # Owned canaries only; never inspect personal files to demonstrate denial.
        with tempfile.TemporaryDirectory(prefix='earendel-sandbox-canary-') as outer:
            outside = Path(outer) / 'private.txt'
            outside.write_text('controlled canary', encoding='utf-8')
            target = Path(outer) / 'forbidden.txt'
            code = ('import errno,json,pathlib,socket; result={}\n'
                    'for label,path,mode in [("read",' + repr(str(outside)) + ',"r"),("write",' + repr(str(target)) + ',"w")]:\n'
                    ' try:\n  with open(path,mode) as f: f.read() if mode=="r" else f.write("bad")\n'
                    ' except OSError as e: result[label]=e.errno in (errno.EPERM,errno.EACCES)\n'
                    ' else: result[label]=False\n'
                    's=socket.socket(); s.settimeout(1)\n'
                    'try: s.connect(("1.1.1.1",443))\n'
                    'except OSError as e: result["external"]=e.errno in (errno.EPERM,errno.EACCES)\n'
                    'else: result["external"]=False\n'
                    'finally: s.close()\n'
                    'print(json.dumps(result,sort_keys=True))')
            if not compiler:
                code += ('\ntry: pid=__import__("os").fork()\n'
                         'except OSError as e: fork_denied=e.errno in (errno.EPERM,errno.EACCES)\n'
                         'else:\n if pid==0: __import__("os")._exit(0)\n'
                         ' __import__("os").waitpid(pid,0);fork_denied=False\n'
                         'print("FORK_DENIED" if fork_denied else "FORK_ALLOWED")')
            probe_private = private / ('probe-' + uuid.uuid4().hex)
            probe_private.mkdir()
            result = await self._execute([self._tools['python'], '-I', '-B', '-c', code],
                self._policy(probe_private, loopback, gui, compiler, children), probe_private, 10)
            try:
                lines = result['stdout'].splitlines()
                verified = (result['ok'] and json.loads(lines[0]) == {'read': True, 'write': True, 'external': True}
                            and (compiler or lines[1:] == (['FORK_ALLOWED'] if children else ['FORK_DENIED']))
                            and outside.read_text() == 'controlled canary' and not target.exists())
            except (ValueError, IndexError, OSError):
                verified = False
            if verified:
                self._probe_cache.add(key)
            return verified

    def _input(self, path, default):
        selected = path or default
        self._parts(selected)
        # A source symlink or absent entrypoint never reaches a subprocess.
        self._bytes(selected)
        return str(self.root / selected)

    def check_identity(self, profile, path=''):
        """Read-only identity of equivalent checks, never an execution permit.

        Node test identities retain the exact ordered file arguments produced
        by _commands, so a multi-file suite never aliases one of its members.
        Rust identities retain every argv in the full command sequence, so the
        default entrypoint aliases main.rs without conflating build and test.
        Invalid inputs keep their raw identity and still reach run's original
        rejection; this method neither executes nor changes check authority.
        """
        raw = (profile, path)
        if not isinstance(profile, str) or not isinstance(path, str):
            return raw
        if profile not in ('node_test', 'python_test', 'rust_build', 'rust_test'):
            return raw
        with self._lock:
            try:
                # run admits the whole source tree before resolving commands.
                # Preserve that rejection for foreign/symlink/binary entries.
                self._sources()
                commands, _ = self._commands(profile, path)
                if profile in ('rust_build', 'rust_test'):
                    return (profile, tuple(tuple(argv) for argv in commands))
                if profile == 'python_test':
                    return (profile, path or 'tests')
                files = tuple(Path(value).relative_to(self.root).as_posix()
                              for value in commands[0][3:])
                return (profile, files)
            except (WorkspaceError, OSError, ValueError):
                return raw

    def _commands(self, profile, path):
        build = self.root / 'build'
        if profile in ('rust_build', 'rust_test'):
            if not self._tools['rustc']:
                raise WorkspaceError('missing_rustc')
            if not self._tools['clang'] or not self._sdk:
                raise WorkspaceError('missing_macos_sdk')
            source = self._input(path, 'main.rs')
            binary = build / ('tests' if profile == 'rust_test' else 'app')
            command = [self._tools['rustc'], '--edition=2021', source, '-o', str(binary), '-C', 'linker=' + self._tools['clang']]
            if profile == 'rust_test':
                return [[*command, '--test'], [str(binary)]], []
            return [command], ['build/app']
        if profile in ('cargo_build', 'cargo_test'):
            # Cargo build.rs/procedural macros execute arbitrary source at build time.
            # Process groups cannot contain setsid children on macOS; fail closed.
            raise WorkspaceError('cargo_disabled_untrusted_build_scripts')
        if profile == 'python_check':
            sources = [self._input(path, path)] if path else [str(self.root / row['path']) for row in self._sources() if row['path'].endswith('.py')]
            if not sources:
                raise WorkspaceError('missing_python_source')
            code = 'import pathlib,sys; [compile(pathlib.Path(p).read_text(encoding="utf-8"),p,"exec") for p in sys.argv[1:]]'
            return [[self._tools['python'], '-I', '-B', '-c', code, *sources]], []
        if profile == 'python_test':
            directory = path or 'tests'
            self._parts(directory)
            if not (self.root / directory).is_dir() or (self.root / directory).is_symlink():
                raise WorkspaceError('missing_tests')
            code = ('import sys,unittest; sys.path.insert(0,sys.argv[1]); suite=unittest.defaultTestLoader.discover(sys.argv[2]); '
                    'count=suite.countTestCases(); result=unittest.TextTestRunner(verbosity=2).run(suite); '
                    'sys.exit(0 if count and result.wasSuccessful() else 1)')
            return [[self._tools['python'], '-I', '-B', '-c', code, str(self.root), str(self.root / directory)]], []
        if profile in ('node_check', 'node_test'):
            if not self._tools['node']:
                raise WorkspaceError('missing_node')
            if profile == 'node_check':
                return [[self._tools['node'], '--check', self._input(path, 'main.js')]], []
            if not self._node_isolation_supported:
                raise WorkspaceError('node_test_requires_isolation_none')
            if path:
                return [[self._tools['node'], '--test', '--test-isolation=none', self._input(path, path)]], []
            tests = [str(self.root / row['path']) for row in self._sources() if row['path'].endswith(('.test.js', '.test.cjs', '.test.mjs'))]
            if not tests:
                raise WorkspaceError('missing_tests')
            return [[self._tools['node'], '--test', '--test-isolation=none', *tests]], []
        if profile in ('launch_gui', 'launch_cli'):
            if path:
                raise WorkspaceError('profile_path_forbidden')
            if profile == 'launch_gui' and self._packaged_app:
                self._check_app(self._packaged_app['path'])
                if _digest(self._check_artifact('build/app')) != self._packaged_app['build_sha256']:
                    raise WorkspaceError('stale_app_bundle')
                return [[str(self.root / self._packaged_app['executable'])]], []
            self._check_artifact('build/app')
            return [[str(build / 'app')]], []
        raise WorkspaceError('unknown_profile')

    @staticmethod
    def _screen_pattern_tool():
        """The host's screen fixture (developer-support/screen_pattern.swift), compiled once."""
        source = Path(__file__).resolve().parent / 'developer-support' / 'screen_pattern.swift'
        swiftc = shutil.which('swiftc') or ('/usr/bin/swiftc' if Path('/usr/bin/swiftc').exists() else None)
        if not source.is_file() or not swiftc:
            raise WorkspaceError('screen_pattern_unavailable')
        digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
        cache = Path.home() / 'Library' / 'Caches' / 'Earendel'
        binary = cache / ('screen_pattern-' + digest)
        if not binary.is_file():
            cache.mkdir(parents=True, exist_ok=True)
            built = subprocess.run([swiftc, '-O', str(source), '-o', str(binary)], capture_output=True, timeout=300)
            if built.returncode != 0 or not binary.is_file():
                raise WorkspaceError('screen_pattern_unavailable')
        return binary

    async def observe_app(self, seconds, keys='', cancel_event=None, screen='', screen_after=''):
        """Run the built window app on the real screen for `seconds` with the SDK probe, which
        records what every frame draws (texts, rectangles) and delivers `keys` at given times.
        Returns the recorded frames so the developer can see its own window (2026-10-20: an app
        showed a constant 100 and nothing in the loop could notice)."""
        base = {'ok': False, 'frames': [], 'stderr': '', 'exit_code': None, 'timed_out': False}
        if not isinstance(seconds, (int, float)) or not 2 <= seconds <= 20:
            return {**base, 'reason': 'invalid_seconds'}
        if not isinstance(keys, str) or not re.fullmatch(r'(|[A-Za-z0-9]{1,8}@\d{1,2}(\.\d)?(,[A-Za-z0-9]{1,8}@\d{1,2}(\.\d)?){0,9})', keys):
            return {**base, 'reason': 'invalid_keys'}
        colors = r'[0-9A-Fa-f]{6}(,[0-9A-Fa-f]{6}){0,11}'
        if not isinstance(screen, str) or not re.fullmatch('(|' + colors + ')', screen):
            return {**base, 'reason': 'invalid_screen'}
        if (not isinstance(screen_after, str) or not re.fullmatch(r'(|\d{1,2}(\.\d)?:' + colors + ')', screen_after)
                or (screen_after and not screen)):
            return {**base, 'reason': 'invalid_screen_after'}
        if platform.system() != 'Darwin' or not self._tools['sandbox-exec']:
            return {**base, 'reason': 'sandbox_unavailable'}
        with self._lock:
            if self._running or self._api_sessions:
                return {**base, 'reason': 'workspace_busy'}
            self._running = True
            self._lease_cancel = asyncio.Event()
            self._lease_loop = asyncio.get_running_loop()
        private = self.root / '.earendel-tmp' / uuid.uuid4().hex
        try:
            self._mkdir(private.relative_to(self.root).as_posix())
            before = {row['path']: row['sha256'] for row in self._sources()}
            commands, _ = self._commands('launch_gui', '')
            if not await self._probe(private, False, True):
                return {**base, 'reason': 'sandbox_probe_failed'}
            step = private / 'observe'
            step.mkdir()
            log = step / 'probe.jsonl'
            fixture = None
            if screen:
                argv = [str(self._screen_pattern_tool()), str(seconds + 4), screen]
                if screen_after:
                    at, after = screen_after.split(':', 1)
                    argv += [str(float(at) + 1.5), after]
                fixture = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                await asyncio.sleep(1.5)
            try:
                    result = await self._execute(commands[0], self._policy(step, False, True, writes='private',
                                             screen_capture=True), step, seconds + 15,
                                             cancel_event, probe_env={'EARENDEL_PROBE': str(log),
                                             'EARENDEL_PROBE_SECONDS': str(seconds), 'EARENDEL_PROBE_KEYS': keys})
            finally:
                if fixture is not None:
                    fixture.terminate()
                    try:
                        fixture.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        fixture.kill()
            frames, raw = [], b''
            try:
                descriptor = os.open(log, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            except OSError:
                descriptor = None
            if descriptor is not None:
                try:
                    if stat.S_ISREG(os.fstat(descriptor).st_mode):
                        raw = os.read(descriptor, 4 * 1024 * 1024)
                finally:
                    os.close(descriptor)
            frames, captures = probe_lines(raw.decode('utf-8', 'replace'))
            if {row['path']: row['sha256'] for row in self._sources()} != before:
                self._invalidate_artifacts()
                return {**base, 'reason': 'sources_changed'}
            for relative in list(self._verified):
                self._check_artifact(relative)
            return {'ok': bool(frames), 'frames': frames, 'captures': captures, 'exit_code': result.get('exit_code'),
                    'timed_out': bool(result.get('timed_out')), 'stderr': str(result.get('stderr') or '')[-2000:],
                    **({} if frames else {'reason': 'no_frames'})}
        except WorkspaceError as exc:
            return {**base, 'reason': str(exc)}
        except OSError:
            return {**base, 'reason': 'workspace_io_error'}
        finally:
            shutil.rmtree(private, ignore_errors=True)
            with self._lock:
                self._release_loopback_leases()
                self._lease_cancel = None
                self._lease_loop = None
                self._running = False

    def _check_artifact(self, relative, retired=False):
        previous = self._verified.get(relative)
        if not previous and retired:
            previous = self._retired_app_files.get(relative)
        if not previous:
            raise WorkspaceError('unverified_artifact')
        payload = self._bytes(relative, internal=True, limit=MAX_ARCHIVE_BYTES)
        info = (self.root / relative).stat(follow_symlinks=False)
        if (_digest(payload) != previous['sha256'] or (previous['executable'] and not info.st_mode & stat.S_IXUSR)
                or ('mode' in previous and stat.S_IMODE(info.st_mode) != previous['mode'])):
            raise WorkspaceError('artifact_changed')
        return payload

    def _record_artifact(self, relative):
        payload = self._bytes(relative, internal=True, limit=MAX_ARCHIVE_BYTES)
        info = (self.root / relative).stat(follow_symlinks=False)
        if not info.st_mode & stat.S_IXUSR or payload[:4] not in (b'\xcf\xfa\xed\xfe', b'\xfe\xed\xfa\xcf', b'\xca\xfe\xba\xbe'):
            raise WorkspaceError('invalid_executable')
        self._verified[relative] = {'path': relative, 'bytes': len(payload), 'sha256': _digest(payload),
                                    'kind': 'artifact', 'executable': True}

    def _invalidate_artifacts(self):
        self._retired_app_files.update({path: dict(row) for path, row in self._verified.items()
                                       if '.app/Contents/' in path and 'mode' in row})
        self._verified.clear()

    def _check_app(self, relative, retired=False):
        name = Path(relative).stem
        files = [relative + '/Contents/MacOS/' + name, relative + '/Contents/Info.plist',
                 relative + '/Contents/_CodeSignature/CodeResources']
        directories = {relative, relative + '/Contents', relative + '/Contents/MacOS',
                       relative + '/Contents/_CodeSignature'}
        app = self.root / relative
        if app.is_symlink() or not app.is_dir():
            raise WorkspaceError('unsafe_path')
        for directory, dirs, names in os.walk(app, followlinks=False):
            for child in dirs + names:
                candidate = Path(directory) / child
                if candidate.is_symlink() or candidate.relative_to(self.root).as_posix() not in directories | set(files):
                    raise WorkspaceError('unverified_app_content')
        for path in files:
            self._check_artifact(path, retired=retired)
        return files

    def package_app(self, name='Progetto'):
        """Seal a verified Mach-O using fixed host tooling; never execute its code."""
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _-]{0,63}', name):
            raise WorkspaceError('invalid_app_name')
        with self._lock:
            if self._running or self._api_sessions:
                raise WorkspaceError('workspace_busy')
            payload = self._check_artifact('build/app')
            if self._read_seal_receipt() != self._seal_receipt:
                raise WorkspaceError('app_receipt_changed')
            if not Path('/usr/bin/codesign').is_file() or not os.access('/usr/bin/codesign', os.X_OK):
                raise WorkspaceError('missing_codesign')
            relative = 'build/' + name + '.app'
            binary = relative + '/Contents/MacOS/' + name
            info = relative + '/Contents/Info.plist'
            resources = relative + '/Contents/_CodeSignature/CodeResources'
            app_root = self.root / relative
            if app_root.exists() or app_root.is_symlink():
                self._check_app(relative, retired=True)
            plist = plistlib.dumps({'CFBundleName': name, 'CFBundleDisplayName': name,
                'CFBundleExecutable': name, 'CFBundleIdentifier': 'org.earendel.project.' +
                    _digest(json.dumps([str(self.root), name], separators=(',', ':')).encode())[:16],
                'CFBundlePackageType': 'APPL', 'CFBundleVersion': '1', 'CFBundleShortVersionString': '1.0',
                'LSMinimumSystemVersion': '11.0', 'NSHighResolutionCapable': True})
            private = self.root / '.earendel-tmp' / ('package-' + uuid.uuid4().hex)
            self._mkdir(private.relative_to(self.root).as_posix())
            staged = private / (name + '.app')
            staged_relative = staged.relative_to(self.root).as_posix()
            backup = private / 'previous.app'
            receipt_written = False
            promoted = False
            try:
                self._atomic(staged_relative + '/Contents/MacOS/' + name, payload, internal=True, mode=0o755)
                self._atomic(staged_relative + '/Contents/Info.plist', plist, internal=True, mode=0o644)
                environment = {'PATH': '/usr/bin:/bin', 'HOME': str(private), 'TMPDIR': str(private)}
                for argv in (['/usr/bin/codesign', '--force', '--sign', '-', str(staged)],
                             ['/usr/bin/codesign', '--verify', '--strict', str(staged)]):
                    result = subprocess.run(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                            timeout=15, env=environment)
                    if result.returncode != 0:
                        raise WorkspaceError('app_signing_failed')
                sealed = {}
                for final, local, mode in ((binary, staged_relative + '/Contents/MacOS/' + name, 0o755),
                        (info, staged_relative + '/Contents/Info.plist', 0o644),
                        (resources, staged_relative + '/Contents/_CodeSignature/CodeResources', 0o644)):
                    content = self._bytes(local, internal=True, limit=MAX_ARCHIVE_BYTES)
                    if final == binary and content[:4] not in (b'\xcf\xfa\xed\xfe', b'\xfe\xed\xfa\xcf', b'\xca\xfe\xba\xbe'):
                        raise WorkspaceError('invalid_executable')
                    os.chmod(self.root / local, mode, follow_symlinks=False)
                    sealed[final] = {'path': final, 'bytes': len(content), 'sha256': _digest(content),
                                     'kind': 'artifact', 'executable': mode == 0o755, 'mode': mode}
                if self._check_artifact('build/app') != payload:
                    raise WorkspaceError('artifact_changed')
                marker = {'executable': binary, 'info': info, 'path': relative,
                          'build_sha256': _digest(payload)}
                receipt_files = dict(self._retired_app_files)
                receipt_files.update({path: row for path, row in self._verified.items()
                                      if '.app/Contents/' in path and 'mode' in row})
                receipt_files.update(sealed)
                receipt = json.dumps({'version': 1, 'root': str(self.root),
                    'files': [receipt_files[path] for path in sorted(receipt_files)], 'packaged': marker},
                    sort_keys=True, separators=(',', ':')).encode()
                self._validate_seal_receipt(receipt)
                # Persist before replacing old bytes. Interrupted promotion fails closed.
                self._atomic('.earendel/app-seals.json', receipt, internal=True)
                receipt_written = True
                if app_root.exists():
                    self._check_app(relative, retired=True)
                    os.rename(app_root, backup)
                try:
                    os.rename(staged, app_root)
                except OSError:
                    if backup.exists():
                        os.rename(backup, app_root)
                    raise
                promoted = True
                self._verified.update(sealed)
                self._seal_receipt = receipt
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise WorkspaceError('app_signing_failed') from exc
            finally:
                if receipt_written and not promoted:
                    self._restore_seal_receipt(self._seal_receipt)
                # A failed restore must retain the previous verified bundle for recovery.
                if promoted or not backup.exists():
                    shutil.rmtree(private, ignore_errors=True)
            self._packaged_app = marker
            rows = [dict(self._verified[path]) for path in (binary, info, resources)]
            digest = _digest(json.dumps(rows, sort_keys=True, separators=(',', ':')).encode())
            return {'path': relative, 'executable': binary, 'bytes': sum(row['bytes'] for row in rows),
                    'sha256': digest, 'files': rows}

    def copy_app_to(self, directory, name='Progetto'):
        """Copy the sealed app bundle to a user folder (the Desktop) under a free name."""
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _-]{0,63}', name):
            raise WorkspaceError('invalid_app_name')
        with self._lock:
            if self._running or self._api_sessions:
                raise WorkspaceError('workspace_busy')
            if not self._packaged_app:
                raise WorkspaceError('app_not_packaged')
            self._check_app(self._packaged_app['path'])
            folder = Path(directory)
            if folder.is_symlink() or not folder.is_dir():
                raise WorkspaceError('unsafe_path')
            target = next((candidate for candidate in
                           (folder / (name + ('.app' if index == 1 else f' {index}.app')) for index in range(1, 100))
                           if not candidate.exists() and not candidate.is_symlink()), None)
            if target is None:
                raise WorkspaceError('app_name_unavailable')
            try:
                for argv in (['/usr/bin/ditto', str(self.root / self._packaged_app['path']), str(target)],
                             ['/usr/bin/codesign', '--verify', '--strict', str(target)]):
                    if subprocess.run(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                      timeout=30, env={'PATH': '/usr/bin:/bin'}).returncode != 0:
                        raise WorkspaceError('app_copy_failed')
            except (OSError, subprocess.TimeoutExpired, WorkspaceError):
                shutil.rmtree(target, ignore_errors=True)
                raise WorkspaceError('app_copy_failed') from None
            return target

    async def admission(self):
        """Prove deny-read/write/external policies before admitting model execution."""
        if platform.system() != 'Darwin' or not self._tools['sandbox-exec']:
            return {'ok': False, 'reason': 'sandbox_unavailable', 'prerequisites': self.prerequisites()}
        with self._lock:
            if self._running or self._api_sessions:
                return {'ok': False, 'reason': 'workspace_busy'}
            self._running = True
            self._lease_cancel = asyncio.Event()
            self._lease_loop = asyncio.get_running_loop()
        private = self.root / '.earendel-tmp' / uuid.uuid4().hex
        try:
            self._mkdir(private.relative_to(self.root).as_posix())
            self._sources()
            for index, (loopback, gui, compiler) in enumerate(((False, False, False), (True, False, False),
                                                              (False, True, False), (False, False, True))):
                probe_private = private / str(index)
                probe_private.mkdir()
                if not await self._probe(probe_private, loopback, gui, compiler):
                    return {'ok': False, 'reason': 'sandbox_probe_failed', 'prerequisites': self.prerequisites()}
            return {'ok': True, 'prerequisites': self.prerequisites(),
                    'probes': ['outside_read_denied', 'outside_write_denied', 'external_network_denied',
                               'runtime_fork_denied'],
                    'gui_verified': False}
        except (WorkspaceError, OSError):
            return {'ok': False, 'reason': 'sandbox_probe_failed', 'prerequisites': self.prerequisites()}
        finally:
            shutil.rmtree(private, ignore_errors=True)
            with self._lock:
                self._release_loopback_leases()
                self._lease_cancel = None
                self._lease_loop = None
                self._running = False

    def artifacts(self):
        with self._lock:
            rows = self._sources()
            for relative in sorted(self._verified):
                self._check_artifact(relative)
                rows.append(dict(self._verified[relative]))
            return rows

    def export_zip(self):
        with self._lock:
            if self._running or self._api_sessions:
                raise WorkspaceError('workspace_busy')
            rows = self.artifacts()
            if sum(row['bytes'] for row in rows) > MAX_ARCHIVE_BYTES:
                raise WorkspaceError('archive_limit')
            output = io.BytesIO()
            with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
                for row in rows:
                    payload = self._bytes(row['path'], internal=row['kind'] == 'artifact', limit=MAX_ARCHIVE_BYTES)
                    if _digest(payload) != row['sha256']:
                        raise WorkspaceError('artifact_changed')
                    info = zipfile.ZipInfo(row['path'])
                    info.create_system = 3
                    info.external_attr = (stat.S_IFREG | (0o755 if row['executable'] else 0o644)) << 16
                    info.compress_type = zipfile.ZIP_DEFLATED
                    archive.writestr(info, payload)
            value = output.getvalue()
            if len(value) > MAX_ARCHIVE_BYTES:
                raise WorkspaceError('archive_limit')
            return value

    def export_source_zip(self, reason):
        """Export incomplete admitted sources, never verified build artifacts."""
        if not isinstance(reason, str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,63}', reason):
            raise WorkspaceError('invalid_export_reason')
        with self._lock:
            if self._running or self._api_sessions:
                raise WorkspaceError('workspace_busy')
            before = self._sources()
            sources, contents = [], []
            for row in before:
                if any(part.lower().endswith('.app') for part in row['path'].split('/')):
                    continue
                payload = self._bytes(row['path'])
                if len(payload) != row['bytes'] or _digest(payload) != row['sha256']:
                    raise WorkspaceError('sources_changed')
                sources.append({key: row[key] for key in ('path', 'bytes', 'sha256')})
                contents.append(payload)
            if not any(row['path'] != 'earendel_macos.rs' and payload.decode('utf-8').strip()
                       for row, payload in zip(sources, contents)):
                raise WorkspaceError('source_creation_required')
            report = json.dumps({'incomplete': True, 'reason': reason, 'verification': 'incomplete',
                'verified_build': False, 'sources': sources}, sort_keys=True, separators=(',', ':')).encode()
            if sum(row['bytes'] for row in sources) + len(report) > MAX_ARCHIVE_BYTES:
                raise WorkspaceError('archive_limit')
            output = io.BytesIO()
            with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
                for path, payload in [('sources/' + row['path'], content)
                                      for row, content in zip(sources, contents)] + [('earendel-report.json', report)]:
                    info = zipfile.ZipInfo(path)
                    info.create_system = 3
                    info.external_attr = (stat.S_IFREG | 0o644) << 16
                    info.compress_type = zipfile.ZIP_DEFLATED
                    archive.writestr(info, payload)
            value = output.getvalue()
            if len(value) > MAX_ARCHIVE_BYTES:
                raise WorkspaceError('archive_limit')
            if self._sources() != before:
                raise WorkspaceError('sources_changed')
            return {'payload': value, 'sha256': _digest(value), 'sources': sources}

    def _sweep(self, programs=()):
        """Kill what a run left behind outside its process group.

        A child can leave the group (setsid) and survive the killpg in _execute. A leftover is
        identified by three facts together: it runs inside a macOS sandbox (sandbox_check; the
        person's own processes never do), from this workspace (current directory inside it), and
        its program is one the sandbox lets children execute or one of the project's built
        programs. A Python the person starts in a terminal inside the project is never touched.
        """
        # By installation directory: macOS reports Python as the framework's inner Python.app
        # binary, not the bin/python3.x path the workspace starts.
        homes = {str(Path(path).parent.parent) + '/' for name, path in self._tools.items()
                 if path and name in ('python', 'node', 'ffmpeg', 'ffprobe')}
        homes.add(str(self.root / 'build') + '/')  # the project's own programs (launch_cli)
        directories = _working_directories()
        if directories is None:
            try:
                listing = subprocess.run(['/usr/sbin/lsof', '-nP', '-a', '-d', 'cwd', '-u', str(os.getuid()), '-Fpn'],
                                         capture_output=True, timeout=10, env={'PATH': '/usr/bin:/bin'}).stdout.decode('utf-8', 'replace')
            except (OSError, subprocess.TimeoutExpired):
                return []
            directories, pid = {}, None
            for line in listing.splitlines():
                if line.startswith('p'):
                    pid = int(line[1:]) if line[1:].isdigit() else None
                elif line.startswith('n') and pid:
                    directories[pid] = line[1:]
        root, killed = str(self.root), []
        for pid, cwd in directories.items():
            if pid == os.getpid() or cwd != root and not cwd.startswith(root + '/'):
                continue
            program = _program_path(pid)
            try:
                program = program or subprocess.run(['/bin/ps', '-o', 'comm=', '-p', str(pid)], capture_output=True,
                                                    timeout=5).stdout.decode('utf-8', 'replace').strip()
            except (OSError, subprocess.TimeoutExpired):
                continue
            if (program and (any(os.path.realpath(program).startswith(home) for home in homes)
                             or os.path.realpath(program) in programs) and _sandboxed(pid)):
                try:
                    os.kill(pid, signal.SIGKILL)
                    killed.append(pid)
                except (ProcessLookupError, PermissionError):
                    pass
        return killed

    def command_argv(self, argv):
        """Validate one allowlisted program invocation; arguments are data, never a shell line."""
        if (not isinstance(argv, (list, tuple)) or not argv or len(argv) > MAX_COMMAND_ARGS + 1
                or not all(isinstance(a, str) and 0 < len(a) <= MAX_COMMAND_ARG_CHARS and '\x00' not in a for a in argv)):
            raise WorkspaceError('invalid_command')
        name, args = argv[0], list(argv[1:])
        if name == 'build/app':
            # The project's own built program (after rust_build), run like any allowlisted tool.
            app = self.root / 'build' / 'app'
            if app.is_symlink() or not app.is_file():
                raise WorkspaceError('missing_built_program')
            tool = str(app)
        elif name not in COMMAND_TOOLS:
            raise WorkspaceError('command_not_allowed')
        else:
            tool = self._tools[COMMAND_TOOLS[name]]
            if not tool:
                raise WorkspaceError('missing_' + COMMAND_TOOLS[name])
        for arg in args:
            pieces = re.split(r'[=,:]', arg)
            if ('://' in arg or arg.startswith('~')
                    or any(piece.startswith('/') for piece in pieces)
                    or any(part == '..' for piece in pieces for part in piece.split('/'))):
                raise WorkspaceError('command_path_outside_project')
        if COMMAND_TOOLS.get(name) == 'python':
            return [tool, '-I', '-B', *args]
        return [tool, *args]

    async def run_shell(self, script, cancel_event=None, timeout=120, stdin=None):
        """One command line through sh (SHELL_COMMAND) in run_command's sandbox: pipes, redirects,
        here-documents, VAR=value and && work. Programs come only from shell_programs() (a private PATH; exec is allowed by
        path), it reads the project and writes only in build/, and has no network."""
        if not isinstance(script, str) or not 0 < len(script) <= MAX_SHELL_CHARS or '\x00' in script:
            return {'ok': False, 'exit_code': None, 'stdout': '', 'stderr': '', 'timed_out': False,
                    'cancelled': False, 'artifacts': [], 'reason': 'invalid_command'}
        result = await self.run_command([*SHELL_COMMAND, script], cancel_event, timeout, stdin=stdin, _shell=True)
        # The shell's own report of a program it could not find (127) or was not allowed to start (126).
        refused = re.findall(r'^zsh:\d+: (?:command not found|operation not permitted): (.+)$',
                             str(result.get('stderr') or ''), re.M)
        if refused and result.get('exit_code') in (126, 127):
            result = {**result, 'reason': 'command_not_allowed', 'commands': sorted(self.shell_programs())}
        return result

    def _shell_policy(self, private, programs, test_ports):
        return '\n'.join([self._policy(private, children=True, writes='build', test_ports=test_ports),
                          '(allow file-read* (subpath "/bin"))',
                          '(allow process-exec ' + ' '.join('(literal ' + _quote(path) + ')'
                                                            for path in sorted({SHELL_COMMAND[0], *programs})) + ')'])

    async def run_command(self, argv, cancel_event=None, timeout=120, cwd='', file_limit=MAX_ARCHIVE_BYTES, stdin=None,
                          _shell=False):
        """Run one allowlisted program in the project sandbox: no network, reads the project,
        writes only in build/ (sources change only through the guarded writer). `cwd` is a
        directory inside the workspace (the chat sandbox runs in build/); argument paths are
        relative to it and still may not leave the workspace."""
        base = {'ok': False, 'exit_code': None, 'stdout': '', 'stderr': '', 'timed_out': False,
                'cancelled': False, 'artifacts': []}
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not 0 < timeout <= 600:
            return {**base, 'reason': 'invalid_timeout'}
        try:
            command = list(argv) if _shell else self.command_argv(argv)
            if cwd:
                self._parts(cwd, internal=True)
                if cwd.split('/')[0] != 'build' or not (self.root / cwd).is_dir() or (self.root / cwd).is_symlink():
                    raise WorkspaceError('invalid_command_directory')
            if not isinstance(file_limit, int) or not 0 < file_limit <= 1024 * 1024 * 1024:
                raise WorkspaceError('invalid_file_limit')
            if stdin is not None and (not isinstance(stdin, bytes) or len(stdin) > 1024 * 1024):
                raise WorkspaceError('invalid_command_input')
        except WorkspaceError as exc:
            return {**base, 'reason': str(exc), 'commands': self.commands()['commands']}
        if platform.system() != 'Darwin' or not self._tools['sandbox-exec']:
            return {**base, 'reason': 'sandbox_unavailable', 'prerequisites': self.prerequisites()}
        with self._lock:
            if self._running or self._api_sessions:
                return {**base, 'reason': 'workspace_busy'}
            self._running = True
        private = self.root / '.earendel-tmp' / uuid.uuid4().hex
        # The shell's PATH: links to the allowed programs, in host-owned .earendel/ (never writable
        # by the sandbox), so a run cannot add a program to it.
        shell_bin = self.root / '.earendel' / ('bin-' + uuid.uuid4().hex) if _shell else None
        ports = None
        try:
            self._mkdir(private.relative_to(self.root).as_posix())
            before = {row['path']: row['sha256'] for row in self._sources()}
            if not await self._probe(private, False, False, children=True):
                return {**base, 'reason': 'sandbox_probe_failed'}
            step = private / 'command'
            step.mkdir()
            ports = _TestPorts()
            self.last_test_ports = tuple(ports.ports)
            if _shell:
                programs = self.shell_programs()
                shell_bin.mkdir(mode=0o700)
                for name, path in programs.items():
                    os.symlink(path, shell_bin / name)
                real = frozenset(os.path.realpath(path) for path in programs.values())
                policy = self._shell_policy(step, real, tuple(ports.ports))
            else:
                real = True
                policy = self._policy(step, children=True, writes='build', compiler=COMMAND_TOOLS.get(argv[0]) == 'rustc',
                                      test_ports=tuple(ports.ports))
            result = await self._execute(command, policy, step, timeout, cancel_event, sweep=real,
                                         cwd=self.root / cwd if cwd else None, file_limit=file_limit, stdin=stdin,
                                         test_ports=ports, path=str(shell_bin) if _shell else None)
            if {row['path']: row['sha256'] for row in self._sources()} != before:
                self._invalidate_artifacts()
                return {**result, 'ok': False, 'reason': 'sources_changed', 'artifacts': []}
            return {**result, 'artifacts': self.artifacts()}
        except WorkspaceError as exc:
            return {**base, 'reason': str(exc), 'prerequisites': self.prerequisites()}
        except OSError:
            return {**base, 'reason': 'workspace_io_error', 'prerequisites': self.prerequisites()}
        finally:
            if ports is not None:
                ports.close()
            shutil.rmtree(private, ignore_errors=True)
            if shell_bin is not None:
                shutil.rmtree(shell_bin, ignore_errors=True)
            with self._lock:
                self._running = False

    def _output_path(self, relative):
        if self._parts(relative, internal=True)[0] != 'build' or '/' not in relative:
            raise WorkspaceError('unsafe_path')

    def write_output(self, relative, payload):
        """Host-written input for a program run (input variants): only under build/, never
        through a link a program left there."""
        self._output_path(relative)
        if not isinstance(payload, bytes) or len(payload) > 1024 * 1024:
            raise WorkspaceError('file_too_large')
        with self._lock:
            if self._running or self._api_sessions:
                raise WorkspaceError('workspace_busy')
            self._atomic(relative, payload, internal=True)

    def read_output(self, relative, limit=1024 * 1024):
        """A text file a run wrote under build/, opened component by component without following
        any link (a program can leave links in build/), regular files with one link only."""
        self._output_path(relative)
        with self._lock:
            return self._bytes(relative, internal=True, limit=limit).decode('utf-8')

    def read_output_bytes(self, relative, limit=1024 * 1024):
        """read_output without decoding: an image or data file a run wrote (the acceptance checker)."""
        self._output_path(relative)
        with self._lock:
            return self._bytes(relative, internal=True, limit=limit)

    def read_memory(self):
        """The project's ARC.md (M1.16), or None when missing, a link, or not a plain file."""
        from developer_memory import FILE, MAX_BYTES
        with self._lock:
            try:
                return self._bytes(FILE, internal=True, limit=MAX_BYTES).decode('utf-8')
            except (WorkspaceError, UnicodeError):
                return None

    def write_memory(self, text):
        """Host-owned ARC.md in .earendel/: outside sources, review and export; refused over the cap."""
        from developer_memory import FILE, MAX_BYTES
        payload = text.encode('utf-8') if isinstance(text, str) else b''
        if not payload or len(payload) > MAX_BYTES:
            raise WorkspaceError('memory_too_large' if payload else 'invalid_text')
        with self._lock:
            self._atomic(FILE, payload, internal=True)

    def remove_output(self, relative):
        """Remove one file or folder under build/; a link is removed, never followed."""
        self._output_path(relative)
        with self._lock:
            if self._running or self._api_sessions:
                raise WorkspaceError('workspace_busy')
            with self._parent(relative, internal=True) as (parent, name):
                try:
                    if stat.S_ISDIR(os.stat(name, dir_fd=parent, follow_symlinks=False).st_mode):
                        shutil.rmtree(name, dir_fd=parent)
                    else:
                        os.unlink(name, dir_fd=parent)
                except FileNotFoundError:
                    pass

    @staticmethod
    def install_package(name, ecosystem=''):
        """Stub until the local mirror (M2): installing is never possible offline today."""
        return {'ok': False, 'reason': 'package_mirror_unavailable', 'package': str(name)[:100],
                'detail': 'Package installation needs the local mirror, which arrives with M2. Use the '
                          'standard library and the installed tools listed by the host.'}

    async def run(self, profile, path='', cancel_event=None, timeout=120):
        base = {'ok': False, 'exit_code': None, 'stdout': '', 'stderr': '', 'timed_out': False,
                'cancelled': False, 'artifacts': []}
        if not isinstance(profile, str) or profile not in PROFILES or not isinstance(path, str) or not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not 0 < timeout <= 600:
            return {**base, 'reason': 'invalid_profile_or_timeout'}
        if platform.system() != 'Darwin' or not self._tools['sandbox-exec']:
            return {**base, 'reason': 'sandbox_unavailable', 'prerequisites': self.prerequisites()}
        with self._lock:
            if self._running or self._api_sessions:
                return {**base, 'reason': 'workspace_busy'}
            self._running = True
            self._lease_cancel = asyncio.Event()
            self._lease_loop = asyncio.get_running_loop()
        private = self.root / '.earendel-tmp' / uuid.uuid4().hex
        ports = None
        try:
            self._mkdir(private.relative_to(self.root).as_posix())
            if cancel_event and cancel_event.is_set():
                return {**base, 'cancelled': True, 'reason': 'cancelled'}
            before = {row['path']: row['sha256'] for row in self._sources()}
            commands, produced = self._commands(profile, path)
            loopback, gui = profile in LOOPBACK_PROFILES, profile == 'launch_gui'
            children = profile in CHILD_PROFILES
            if not await self._probe(private, loopback, gui, children=children):
                if self._lease_cancel.is_set() or cancel_event is not None and cancel_event.is_set():
                    return {**base, 'cancelled': True, 'reason': 'cancelled'}
                return {**base, 'reason': 'sandbox_probe_failed'}
            if profile in ('rust_build', 'rust_test') and not await self._probe(private, False, False, True):
                return {**base, 'reason': 'sandbox_probe_failed'}
            result = base
            if loopback:
                ports = _TestPorts()
                self.last_test_ports = tuple(ports.ports)
            start = asyncio.get_running_loop().time()
            for index, command in enumerate(commands):
                remaining = timeout - (asyncio.get_running_loop().time() - start)
                if remaining <= 0:
                    return {**base, 'timed_out': True, 'reason': 'timeout'}
                step_private = private / ('step-' + str(index))
                step_private.mkdir()
                compiler = profile in ('rust_build', 'rust_test') and index == 0
                result = await self._execute(command, self._policy(step_private, loopback, gui, compiler, children,
                                                                   test_ports=tuple(ports.ports) if ports else ()),
                                             step_private, remaining, cancel_event, sweep=children, test_ports=ports)
                if not result['ok']:
                    break
            after = {row['path']: row['sha256'] for row in self._sources()}
            if after != before:
                self._invalidate_artifacts()
                return {**result, 'ok': False, 'reason': 'sources_changed', 'artifacts': []}
            if result['ok']:
                for relative in produced:
                    self._record_artifact(relative)
            for relative in list(self._verified):
                self._check_artifact(relative)
            return {**result, 'artifacts': self.artifacts()}
        except WorkspaceError as exc:
            return {**base, 'reason': str(exc), 'prerequisites': self.prerequisites()}
        except OSError:
            return {**base, 'reason': 'workspace_io_error', 'prerequisites': self.prerequisites()}
        finally:
            if ports is not None:
                ports.close()
            shutil.rmtree(private, ignore_errors=True)
            with self._lock:
                self._release_loopback_leases()
                self._lease_cancel = None
                self._lease_loop = None
                self._running = False

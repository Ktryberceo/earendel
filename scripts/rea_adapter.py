"""Private, pinned, offline REA CLI adapter for the static feature lane.

No shell, target execution, target dependency install, provider or implicit fetch.
Only Workspace-verified UTF-8 copies enter the sandbox. Evidence is never clipped.
"""
import asyncio
import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import signal
import stat
import tempfile
import time
import unicodedata
import uuid

MAX_EVIDENCE_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 24 * 1024 * 1024
NODE_VERSION = '24.19.0'
REA_VERSION = '6.5.0'
REA_SHA256 = '531717a06e92ca651aab52691190f916fac044272c01f875e22c5e293218e699'
DEFAULT_TOOLS = Path.home() / 'Library/Application Support/Earendel/Tools/rea' / ('6.5.0-' + REA_SHA256[:16])

class ReaError(ValueError):
    def __init__(self, reason, detail=None):
        super().__init__(reason)
        self.reason = reason
        self.detail = detail


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode()


def _read(path, limit=MAX_TOTAL_BYTES):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ReaError('rea_integrity_mismatch')
            value = stream.read(limit + 1)
            if len(value) > limit:
                raise ReaError('analysis_resource_limit')
            return value
    except OSError as exc:
        raise ReaError('rea_prerequisite_missing') from exc


def _write(path, payload):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as output:
        output.write(payload)
        output.flush()
        os.fsync(output.fileno())


def _quote(path):
    return json.dumps(str(path))


# Start time is obtained from the Darwin kernel, not a command-line substring.
class _BSDInfo(ctypes.Structure):
    _fields_ = [('prefix', ctypes.c_uint32 * 12), ('comm', ctypes.c_char * 16),
                ('name', ctypes.c_char * 32), ('nfiles', ctypes.c_uint32),
                ('pgid', ctypes.c_uint32), ('jobc', ctypes.c_uint32),
                ('tdev', ctypes.c_uint32), ('tpgid', ctypes.c_uint32),
                ('nice', ctypes.c_int32), ('start_sec', ctypes.c_uint64),
                ('start_usec', ctypes.c_uint64)]


def _identity(pid):
    if platform.system() != 'Darwin':
        return None
    lib = ctypes.CDLL('/usr/lib/libproc.dylib')
    info = _BSDInfo()
    if lib.proc_pidinfo(pid, 3, 0, ctypes.byref(info), ctypes.sizeof(info)) != ctypes.sizeof(info):
        return None
    path = ctypes.create_string_buffer(4096)
    if lib.proc_pidpath(pid, path, len(path)) <= 0:
        return None
    return {'pid': pid, 'ppid': int(info.prefix[4]), 'pgid': int(info.pgid),
            'uid': int(info.prefix[5]), 'run_token': [info.start_sec, info.start_usec],
            'executable': path.value.decode('utf-8', 'strict'), 'status': int(info.prefix[1])}


def _child_pids(parent_pid):
    """Read only this parent's immediate children using the Darwin kernel API.

    libproc.h declares (pid_t, void *, int). Apple libproc returns a PID count,
    while the buffer argument is bytes. No shell/global process table is used.
    """
    lib = ctypes.CDLL('/usr/lib/libproc.dylib', use_errno=True)
    query = lib.proc_listchildpids
    query.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
    query.restype = ctypes.c_int
    capacity = 32
    while capacity <= 4096:
        buffer = (ctypes.c_int * capacity)()
        ctypes.set_errno(0)
        count = query(parent_pid, buffer, ctypes.sizeof(buffer))
        error = ctypes.get_errno()
        if count <= 0:
            if error in (0, errno.ESRCH):
                return []
            raise ReaError('cleanup_unconfirmed', {'stage': 'process_discovery', 'errno': error})
        if count < capacity:
            return [pid for pid in buffer[:count] if pid > 0]
        capacity *= 2
    raise ReaError('cleanup_unconfirmed', {'stage': 'process_discovery', 'reason': 'child_process_limit'})


class ReaAdapter:
    def __init__(self, workspace, job_id, cancel_event=None, notify=None):
        self.workspace = workspace
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', job_id):
            raise ReaError('invalid_job_id')
        self.job_id = job_id
        self.cancel_event = cancel_event
        self.notify = notify
        self.tool_root = Path(os.environ.get('EARENDEL_REA_TOOLS_DIR', str(DEFAULT_TOOLS))).absolute()
        self.tool_manifest = {}
        self.source_rows = []
        self.source_fingerprint = None
        self.records = []
        self.raw_records = {}
        self.confinement_proof = {}
        self.cleanup_proof = {'confirmed': False, 'processes': []}
        self.scratch = None
        self.staging = None
        self._owned = {}
        self._active = None
        self._closed = False
        self._prepared = False
        self._total = 0
        self._inputs_total = 0
        self._evidence = {}
        self._deadline = time.monotonic() + 900
        self._allowed_executables = set()

    def _cancel(self):
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise ReaError('cancelled')
        if time.monotonic() >= self._deadline:
            raise ReaError('deadline')

    def _sources(self):
        try:
            return [{key: row[key] for key in ('path', 'bytes', 'sha256')} for row in self.workspace._sources()]
        except ValueError as exc:
            raise ReaError('project_changed') from exc

    def _check_sources(self):
        if self._sources() != self.source_rows:
            raise ReaError('project_changed')
        if self.staging is not None:
            for row in self.source_rows:
                payload = _read(self.staging / row['path'], 128 * 1024)
                if len(payload) != row['bytes'] or _sha(payload) != row['sha256']:
                    raise ReaError('project_changed')

    def _check_tool_manifest(self):
        if self.tool_root.is_symlink() or not self.tool_root.is_dir():
            raise ReaError('rea_prerequisite_missing')
        try:
            manifest_bytes = _read(self.tool_root / 'manifest.json')
            manifest = json.loads(manifest_bytes)
            if manifest.get('node_version') != NODE_VERSION or manifest.get('rea_version') != REA_VERSION:
                raise ReaError('rea_integrity_mismatch')
            if not manifest.get('prepared') or manifest.get('downloads', {}).get('rea', {}).get('sha256') != REA_SHA256:
                raise ReaError('rea_integrity_mismatch')
            rows = manifest['files']
            if _sha(_canonical(rows)) != manifest['tree_sha256']:
                raise ReaError('rea_integrity_mismatch')
            for row in rows:
                relative = PurePosixPath(row['path'])
                if relative.is_absolute() or '..' in relative.parts:
                    raise ReaError('rea_integrity_mismatch')
                p = self.tool_root / relative
                p.resolve(strict=True).relative_to(self.tool_root.resolve())
                if 'link' in row:
                    if not p.is_symlink() or os.readlink(p) != row['link']:
                        raise ReaError('rea_integrity_mismatch')
                else:
                    data = _read(p, 256 * 1024 * 1024)
                    if len(data) != row['bytes'] or _sha(data) != row['sha256'] or stat.S_IMODE(p.stat().st_mode) != row['mode']:
                        raise ReaError('rea_integrity_mismatch')
            inventory = {row['path'] for row in rows}
            actual = {p.relative_to(self.tool_root).as_posix() for p in self.tool_root.rglob('*') if p.is_file() or p.is_symlink()}
            if actual != inventory | {'manifest.json'}:
                raise ReaError('rea_integrity_mismatch')
            if manifest['node_executable'] != 'node/bin/node' or manifest['cli'] != 'rea/scripts/rea.mjs':
                raise ReaError('rea_integrity_mismatch')
            for row in manifest['executables']:
                if _sha(Path(row['path']).read_bytes()) != row['sha256']:
                    raise ReaError('rea_integrity_mismatch')
            for row in manifest.get('compiler_libraries', []):
                if _sha(Path(row['path']).read_bytes()) != row['sha256']:
                    raise ReaError('rea_integrity_mismatch')
            compiler = manifest['compiler']
            if _sha(Path(compiler['path']).read_bytes()) != compiler['sha256']:
                raise ReaError('rea_integrity_mismatch')
            if _sha(Path(compiler['sdk'], 'SDKSettings.json').read_bytes()) != compiler['sdk_settings_sha256']:
                raise ReaError('rea_integrity_mismatch')
            skill_candidates = [Path(__file__).resolve().parent.parent / 'docs/skills/rea-static/SKILL.md', Path(__file__).resolve().parent / 'skills/rea-static/SKILL.md']
            skill = next((p for p in skill_candidates if p.is_file()), None)
            if skill is None:
                raise ReaError('rea_prerequisite_missing')
            if _sha(_read(skill)) != manifest['skill_sha256']:
                raise ReaError('rea_integrity_mismatch')
            self.tool_manifest = {**manifest, 'manifest_sha256': _sha(manifest_bytes)}
        except ReaError:
            raise
        except (OSError, KeyError, ValueError, TypeError) as exc:
            raise ReaError('rea_prerequisite_missing') from exc

    async def prepare(self):
        if self._prepared:
            return self.tool_manifest
        self._cancel()
        if platform.system() != 'Darwin' or not Path('/usr/bin/sandbox-exec').is_file():
            raise ReaError('analysis_confinement_unavailable')
        await asyncio.to_thread(self._check_tool_manifest)
        self._cancel()
        self.source_rows = self._sources()
        self.source_fingerprint = _sha(_canonical(self.source_rows))
        if len(self.source_rows) > 128 or sum(row['bytes'] for row in self.source_rows) > 1024 * 1024 or any(row['bytes'] > 128 * 1024 for row in self.source_rows):
            raise ReaError('analysis_resource_limit')
        if not self.source_rows or not any(row['path'].endswith(('.js', '.cjs', '.mjs', '.ts', '.tsx', '.jsx')) for row in self.source_rows):
            raise ReaError('unsupported_target')
        self.scratch = Path(tempfile.mkdtemp(prefix='earendel-rea-' + self.job_id + '-')).resolve()
        os.chmod(self.scratch, 0o700)
        _write(self.scratch / '.owner.json', _canonical({'job_id': self.job_id, 'nonce': uuid.uuid4().hex}))
        self._owner = _read(self.scratch / '.owner.json')
        for name in ('staged', 'home', 'tmp', 'records', 'inputs', 'module-cache'):
            (self.scratch / name).mkdir(mode=0o700)
        self.staging = self.scratch / 'staged'
        aliases = set()
        for row in self.source_rows:
            self._cancel()
            relative = PurePosixPath(row['path'])
            alias = unicodedata.normalize('NFC', str(relative)).casefold()
            if relative.is_absolute() or '..' in relative.parts or alias in aliases or str(relative) != unicodedata.normalize('NFC', str(relative)):
                raise ReaError('unsupported_target')
            aliases.add(alias)
            payload = self.workspace.read_file(row['path']).encode('utf-8')
            if len(payload) != row['bytes'] or _sha(payload) != row['sha256']:
                raise ReaError('project_changed')
            destination = self.staging / row['path']
            destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            _write(destination, payload)
            os.chmod(destination, 0o400)
        self._validate_static_paths()
        self._check_sources()
        for directory, dirs, files in os.walk(self.staging, topdown=False):
            os.chmod(directory, 0o500)
        self.node = self.tool_root / 'node/bin/node'
        self.cli = self.tool_root / 'rea/scripts/rea.mjs'
        self._allowed_executables = {str(self.node.resolve()), str(self.tool_root / 'helpers/ps')} | {row['path'] for row in self.tool_manifest['executables']}
        await self._probe_confinement()
        self._prepared = True
        return self.tool_manifest

    def _validate_static_paths(self):
        # Static checking only: package lifecycle scripts are deliberately data.
        paths = {row['path'] for row in self.source_rows}
        if 'package.json' in paths:
            try:
                data = json.loads(_read(self.staging / 'package.json', 128 * 1024))
                main = data.get('main')
                if main is not None:
                    if not isinstance(main, str) or not main or main.startswith(('/', '\\')) or '..' in PurePosixPath(main.replace('\\', '/')).parts or re.match(r'\w+:', main):
                        raise ReaError('unsupported_target')
            except (ValueError, UnicodeError, AttributeError) as exc:
                raise ReaError('unsupported_target') from exc
        # Catch literal relative import/require escapes before asking REA to read.
        for row in self.source_rows:
            if not row['path'].endswith(('.js', '.cjs', '.mjs', '.ts', '.tsx', '.jsx')):
                continue
            source = _read(self.staging / row['path'], 128 * 1024).decode('utf-8')
            for value in re.findall(r'(?:\bfrom\s*|\brequire\s*\(\s*|\bimport\s*\(\s*|\bimport\s*)[\'\"]([^\'\"]+)[\'\"]', source):
                if value.startswith(('/', '\\', 'file:')):
                    raise ReaError('unsupported_target')
                if value.startswith('.'):
                    parts = list(PurePosixPath(row['path']).parent.parts)
                    for item in value.replace('\\', '/').split('/'):
                        if item == '..':
                            if not parts:
                                raise ReaError('unsupported_target')
                            parts.pop()
                        elif item not in ('', '.'):
                            parts.append(item)

    def _environment(self):
        compiler = self.tool_manifest['compiler']
        return {'PATH': str(self.tool_root / 'helpers') + ':/usr/bin:/bin', 'HOME': str(self.scratch / 'home'),
                'TMPDIR': str(self.scratch / 'tmp') + '/', 'LANG': 'en_US.UTF-8', 'LC_ALL': 'en_US.UTF-8',
                'SDKROOT': compiler['sdk'], 'REA_DARWIN_SWIFTC_PATH': compiler['path'],
                'REA_DARWIN_MODULE_CACHE_PATH': str(self.scratch / 'module-cache'),
                'CLANG_MODULE_CACHE_PATH': str(self.scratch / 'module-cache'),
                'REA_SWIFTC_COMPILE_TIMEOUT_MS': '30000', 'OPENSSL_CONF': '/dev/null'}

    def _policy(self):
        # Read-only system libraries/SDK; exact executable allowlist. No HOME,
        # original workspace, shared services, networking, GUI or shell access.
        reads = ['/System/Library', '/usr/lib', '/usr/share', '/private/var/db/dyld',
                 '/Library/Developer/CommandLineTools', '/Applications/Xcode.app/Contents/SharedFrameworks/llbuild.framework', self.tool_manifest['compiler']['sdk'],
                 str(Path(self.tool_manifest['compiler']['path']).parent.parent),
                 self.tool_root, self.scratch]
        executable = sorted(self._allowed_executables | {self.tool_manifest['compiler']['path']})
        lines = ['(version 1)', '(deny default)', '(allow process-fork)', '(allow process-info*)',
                 '(allow signal (target self) (target children) (target same-sandbox))', '(allow sysctl-read)', '(allow file-read-metadata)',
                 '(allow file-read* ' + ' '.join('(subpath ' + _quote(p) + ')' for p in reads) +
                 ' (literal "/bin/ps") (literal "/") (literal "/dev/null") (literal "/dev/random") (literal "/dev/urandom"))',
                 '(allow file-write* (subpath ' + _quote(self.scratch) + ') (literal "/dev/null"))',
                 '(deny file-write* (subpath ' + _quote(self.staging) + '))',
                 '(allow process-exec ' + ' '.join('(literal ' + _quote(p) + ')' for p in executable) +
                 ' (regex ' + _quote('^' + re.escape(str(self.scratch / 'tmp')) + '/rea-process-token-[^/]+/reader$') + '))']
        return '\n'.join(lines)

    async def _probe_confinement(self):
        # Host-authored inline probe, never code supplied by target/model.
        outside = Path(tempfile.mkdtemp(prefix='earendel-rea-canary-')).resolve()
        canary = outside / 'canary'
        _write(canary, b'private-canary')
        marker = outside / 'written'
        try:
            script = ("const fs=require('node:fs'),net=require('node:net'),cp=require('node:child_process');"
                      "let r={};try{fs.readFileSync(process.argv[1]);r.read=false}catch(e){r.read=['EPERM','EACCES'].includes(e.code)}"
                      "try{fs.writeFileSync(process.argv[2],'bad');r.write=false}catch(e){r.write=['EPERM','EACCES'].includes(e.code)}"
                      "r.exec=['EPERM','EACCES'].includes(cp.spawnSync('/bin/sh',['-c','exit 0']).error?.code);"
                      "let s=net.connect({host:'127.0.0.1',port:9});"
                      "s.on('connect',()=>{r.network=false;s.destroy();console.log(JSON.stringify(r))});"
                      "s.on('error',e=>{r.network=['EPERM','EACCES'].includes(e.code);console.log(JSON.stringify(r))});")
            result = await self._run_raw([str(self.node), '-e', script, str(canary), str(marker)], 'probe', timeout=10)
            proof = json.loads(result)
            if proof != {'read': True, 'write': True, 'exec': True, 'network': True} or canary.read_bytes() != b'private-canary' or marker.exists():
                raise ReaError('analysis_confinement_unavailable')
            self.confinement_proof = {'confirmed': True, 'checks': proof,
                                      'policy_sha256': _sha(self._policy().encode()),
                                      'network_allowed': False, 'target_executed': False}
        except ReaError:
            raise
        except (ValueError, OSError) as exc:
            raise ReaError('analysis_confinement_unavailable') from exc
        finally:
            if outside.name.startswith('earendel-rea-canary-') and canary.is_file():
                shutil.rmtree(outside)

    async def _inventory(self, root_pid):
        # Kernel queries are scoped to already verified job identities. Spawning
        # global ps made snapshots stale before brief detached workers could be
        # identified; UID/run-token/executable checks remain unchanged.
        own = {pid for pid, row in self._owned.items() if self._same(row)}
        frontier = sorted(own)
        for _ in range(8):
            discovered = []
            for parent_pid in frontier:
                if not self._same(self._owned[parent_pid]):
                    continue
                for pid in _child_pids(parent_pid):
                    if pid in own:
                        continue
                    identity = _identity(pid)
                    if (identity is None or identity['uid'] != os.getuid()
                            or identity['ppid'] != parent_pid):
                        continue
                    executable = identity['executable']
                    reader = (executable.startswith(str(self.scratch / 'tmp') + '/rea-process-token-')
                              and executable.endswith('/reader'))
                    if executable in self._allowed_executables or reader:
                        self._owned[pid] = identity
                        own.add(pid)
                        discovered.append(pid)
            if not discovered:
                break
            frontier = discovered

    @staticmethod
    def _same(row):
        current = _identity(row['pid'])
        return current is not None and current['run_token'] == row['run_token'] and current['uid'] == row['uid'] and current['executable'] == row['executable'] and current['status'] != 5

    async def _cleanup(self, process, *, interrupted=False):
        if process is not None:
            await self._inventory(process.pid)
        # Cooperative CLI shutdown must get its upstream worker cleanup window.
        if interrupted and process is not None and process.returncode is None:
            previous = self._owned.get(process.pid)
            current = _identity(process.pid)
            if current is not None and previous is not None and current['run_token'] == previous['run_token'] and current['uid'] == os.getuid() and current['executable'] in self._allowed_executables | {'/usr/bin/sandbox-exec'}:
                self._owned[process.pid] = current
                try:
                    os.kill(process.pid, signal.SIGINT)
                except ProcessLookupError:
                    pass
            elif process.returncode is None and current is not None:
                raise ReaError('cleanup_unconfirmed')
            stop_at = time.monotonic() + 1
            while process.returncode is None and time.monotonic() < stop_at:
                await self._inventory(process.pid)
                await asyncio.sleep(.025)
        for sig in (signal.SIGTERM, signal.SIGKILL):
            for row in list(self._owned.values()):
                if self._same(row):
                    try:
                        os.kill(row['pid'], sig)
                    except ProcessLookupError:
                        pass
            if process is not None and process.returncode is None:
                row = self._owned.get(process.pid)
                if row is not None and self._same(row):
                    try:
                        os.kill(process.pid, sig)
                    except ProcessLookupError:
                        pass
            await asyncio.sleep(.1)
        if process is not None:
            try:
                await asyncio.wait_for(process.wait(), 2)
            except asyncio.TimeoutError as exc:
                raise ReaError('cleanup_unconfirmed') from exc
        remaining = [row for row in self._owned.values() if self._same(row)]
        self.cleanup_proof = {'confirmed': not remaining, 'processes': list(self._owned.values()),
                              'remaining': [r['pid'] for r in remaining]}
        if remaining:
            raise ReaError('cleanup_unconfirmed')

    async def _run_raw(self, argv, label, timeout=120):
        self._cancel()
        self._check_sources()
        policy = self.scratch / ('policy-' + uuid.uuid4().hex + '.sb')
        _write(policy, self._policy().encode())
        partial = self.scratch / 'records' / (label + '-' + uuid.uuid4().hex + '.partial')
        output = os.fdopen(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), 'wb')
        started = time.monotonic()
        process = None
        tasks = []
        overflow = asyncio.Event()
        reason = None
        seen = 0
        stderr = bytearray()
        async def drain_stdout():
            nonlocal seen
            while True:
                chunk = await process.stdout.read(65536)
                if not chunk:
                    break
                seen += len(chunk)
                if seen <= MAX_EVIDENCE_BYTES:
                    output.write(chunk)
                else:
                    overflow.set()
        async def drain_stderr():
            while True:
                chunk = await process.stderr.read(4096)
                if not chunk:
                    break
                stderr.extend(chunk[:max(0, 32768 - len(stderr))])
        try:
            self._cancel()
            process = await asyncio.create_subprocess_exec('/usr/bin/sandbox-exec', '-f', str(policy), *argv,
                cwd=self.scratch, env=self._environment(), stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, start_new_session=True)
            self._active = process
            row = _identity(process.pid)
            if row:
                # sandbox-exec execs Node; refresh once after that transition.
                self._owned[process.pid] = row
            tasks = [asyncio.create_task(drain_stdout()), asyncio.create_task(drain_stderr())]
            command_deadline = min(self._deadline, started + timeout)
            while process.returncode is None:
                row = _identity(process.pid)
                if row and row['executable'] in self._allowed_executables:
                    self._owned[process.pid] = row
                await self._inventory(process.pid)
                if overflow.is_set():
                    reason = 'analysis_resource_limit'
                    break
                if self.cancel_event is not None and self.cancel_event.is_set():
                    reason = 'cancelled'
                    break
                if time.monotonic() >= command_deadline:
                    reason = 'deadline'
                    break
                await asyncio.sleep(.02)
            await self._cleanup(process, interrupted=reason is not None)
            await asyncio.wait_for(asyncio.gather(*tasks), 2)
            if overflow.is_set():
                reason = 'analysis_resource_limit'
            if process.returncode and reason is None:
                reason = ('analysis_confinement_unavailable'
                          if process.returncode == 71 and bytes(stderr).startswith(b'sandbox-exec: sandbox_apply:')
                          else 'analysis_failed')
            if reason:
                output.flush()
                failed_bytes = partial.read_bytes()
                self.records.append({'command': label, 'argv': argv, 'exit_code': process.returncode,
                                     'duration_seconds': round(time.monotonic() - started, 3),
                                     'bytes': seen, 'sha256': _sha(failed_bytes), 'path': str(partial),
                                     'complete': False, 'reason': reason,
                                     'stderr_sha256': _sha(bytes(stderr)), 'stdout_limit': MAX_EVIDENCE_BYTES,
                                     'timeout_seconds': timeout})
                raise ReaError(reason, {'exit': process.returncode, 'stderr': stderr.decode(errors='replace'), 'output_path': str(partial)})
            output.flush()
            os.fsync(output.fileno())
            output.close()
            payload = _read(partial, MAX_EVIDENCE_BYTES)
            self._total += len(payload)
            if self._total + self._inputs_total > MAX_TOTAL_BYTES:
                raise ReaError('analysis_resource_limit')
            self._cancel()
            self._check_sources()
            self.records.append({'command': label, 'argv': argv, 'exit_code': process.returncode,
                                 'duration_seconds': round(time.monotonic() - started, 3),
                                 'bytes': len(payload), 'sha256': _sha(payload),
                                 'path': str(partial), 'stderr_sha256': _sha(bytes(stderr)),
                                 'stdout_limit': MAX_EVIDENCE_BYTES, 'timeout_seconds': timeout})
            return payload
        except asyncio.CancelledError:
            await asyncio.shield(self._cleanup(process, interrupted=True))
            raise
        finally:
            if not output.closed:
                output.close()
            if process is not None and process.returncode is None:
                await asyncio.shield(self._cleanup(process, interrupted=True))
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self._active = None

    async def _call(self, command, args, label, *, parent=None):
        await self.prepare()
        self._cancel()
        raw = await self._run_raw([str(self.node), '--max-old-space-size=512', str(self.cli), command, *args, '--json'], label)
        try:
            evidence = json.loads(raw)
            if (not isinstance(evidence, dict) or not isinstance(evidence.get('evidence_id'), str)
                    or not isinstance(evidence.get('normalized_result'), dict)
                    or evidence.get('error') or not evidence.get('operation')
                    or 'subject' not in evidence or 'provider' not in evidence):
                raise ValueError()
            if parent is not None:
                links = evidence.get('evidence_links', [])
                # Upstream links may be IDs or records; parent binding is also
                # independently checked in the derived parameters below.
                parameters = evidence.get('parameters') or {}
                if label == 'view' and parameters.get('parent_evidence_id') != parent['evidence_id']:
                    raise ValueError()
            else:
                serialized = json.dumps(evidence.get('subject')) + json.dumps(evidence.get('parameters'))
                if str(self.staging) not in serialized:
                    raise ValueError()
        except (ValueError, TypeError) as exc:
            raise ReaError('invalid_evidence') from exc
        current = self.records[-1]
        complete = self.scratch / 'records' / (label + '.json')
        os.replace(current['path'], complete)
        current['path'] = str(complete)
        current['evidence_id'] = evidence['evidence_id']
        current['complete'] = True
        self._evidence[label] = evidence
        self.raw_records[label] = raw
        return evidence

    async def analyze(self):
        await self.prepare()
        return await self._call('analyze-javascript-application', [str(self.staging), '--max-heap-mb', '512', '--analysis-timeout-ms', str(min(120000, max(1, int((self._deadline - time.monotonic()) * 1000))))], 'application')

    def _application(self, application):
        if application is not self._evidence.get('application') and _canonical(application) != _canonical(self._evidence.get('application')):
            raise ReaError('invalid_evidence')

    def _input(self, path, value):
        payload = _canonical(value)
        self._inputs_total += len(payload)
        if self._inputs_total + self._total > MAX_TOTAL_BYTES:
            raise ReaError('analysis_resource_limit')
        _write(path, payload)

    async def view(self, application):
        self._application(application)
        path = self.scratch / 'inputs' / ('view-' + uuid.uuid4().hex + '.json')
        self._input(path, {'source': {'kind': 'inline', 'evidence': application}, 'view': {'kind': 'summary'}})
        return await self._call('inspect-analysis-view', [str(path)], 'view', parent=application)

    async def trace(self, application, seed):
        self._application(application)
        if not isinstance(seed, dict) or set(seed) != {'kind', 'value', 'match', 'case_sensitive'} or seed.get('kind') not in ('node-id', 'route', 'string', 'channel', 'module', 'native-export', 'api') or not isinstance(seed.get('value'), str) or len(seed['value']) > 512 or seed.get('match') not in ('exact', 'contains') or type(seed.get('case_sensitive')) is not bool:
            raise ReaError('feature_not_found')
        path = self.scratch / 'inputs' / ('trace-' + uuid.uuid4().hex + '.json')
        self._input(path, {'application': application, 'seed': seed, 'direction': 'both'})
        return await self._call('trace-application-feature', [str(path)], 'trace', parent=application)

    def read_record(self, label):
        raw = self.raw_records.get(label)
        row = next((r for r in reversed(self.records) if r['command'] == label), None)
        if raw is None or row is None or _sha(raw) != row['sha256']:
            raise ReaError('invalid_evidence')
        return raw

    async def close(self):
        if self._closed:
            return
        if self._active is not None:
            await self._cleanup(self._active, interrupted=True)
        elif self._owned:
            await self._cleanup(None)
        else:
            self.cleanup_proof = {'confirmed': True, 'processes': [], 'remaining': []}
        if self.scratch is not None and self.scratch.exists():
            if _read(self.scratch / '.owner.json') != self._owner or not self.cleanup_proof['confirmed']:
                raise ReaError('cleanup_unconfirmed')
            # staged dirs were read-only. Unique marker + process check precede removal.
            for directory, dirs, files in os.walk(self.scratch):
                os.chmod(directory, 0o700)
            shutil.rmtree(self.scratch)
        self._closed = True

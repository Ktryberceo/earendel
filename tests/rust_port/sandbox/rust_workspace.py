"""`RustWorkspace`: `developer_workspace.Workspace` backed by the Rust crate `earendel-sandbox`.

Every public method, attribute and exception of the Python class is proxied to the helper
binary `earendel-sandbox-helper` (JSON lines; host/crates/sandbox/src/bin/). Async methods run
the blocking Rust call on a thread; a `cancel_event` (asyncio or threading) is mirrored into a
Rust event the moment it is set. Errors come back as the same exception classes with the same
messages: `developer_workspace.WorkspaceError`, `developer_data.DataError`, `OSError(errno)`.

Private members come in two groups. The ones sibling host modules call (developer_jobs,
developer_context, developer_projects, developer_review, developer_preview, developer_sessions):
`_parts`, `_sources`, `_bytes`, `_atomic`, `_commands`, `_lease_loopback_listener`,
`_release_loopback_leases`, `_lease_snapshot`, and `_lock` (a lock of this proxy: Python callers
use it to make check-then-act sequences atomic; the Rust state is consistent on its own). And the
state Python tests read or override as host configuration: `_tools`, `_sdk`,
`_node_isolation_supported`, `_running`, `_api_sessions`, `_verified`, `_packaged_app`,
`_migration_stages`, `_loopback_leases`, `_probe_cache` (its size). Everything else private
(`_probe`, `_sweep`, ...) does not exist here: tests that patch those internals are ported as
Rust tests instead. `_policy` and `_record_artifact` are the Rust functions themselves, for the
tests that call them.

The copied-data store is still Python (`developer_data.DataStore`, being ported separately): the
Rust workspace reaches it through its `DataStore` trait, which the helper implements by calling
back into this proxy.

Helper path: $EARENDEL_SANDBOX_HELPER.

Rust store: with the data crate's `earendel-workspace-helper` as the helper, the store is the
Rust `earendel_data::DataStore` (default) and migrations run the `earendel-migrate` binary named
by $EARENDEL_MIGRATE (default: next to the helper; it must be where the migration policy allows
`process-exec`, e.g. inside the interpreter's home). `data_store()` then returns
`_RustDataStore` and stages carry `_RustMigration` objects. $EARENDEL_DATA_STORE=python keeps the
Python store behind the callback. `_execute` and `_migration_policy` exist for the Python tests
that call them directly (not for tests that patch them: the Rust workspace never calls back).
"""
import asyncio
import itertools
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'scripts'))
import developer_workspace  # noqa: E402
from developer_workspace import WorkspaceError  # noqa: E402
import developer_data  # noqa: E402
from developer_data import DataError  # noqa: E402

SUPPORT_DIR = ROOT / 'scripts' / 'developer-support'


class _Opaque:
    """Python objects that cross the helper unchanged (by reference)."""
    table = {}
    counter = itertools.count(1)

    @classmethod
    def put(cls, value):
        key = next(cls.counter)
        cls.table[key] = value
        return {'$opaque': key}


def _encode(value):
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else {'$float': repr(value)}
    if isinstance(value, (bytes, bytearray)):
        return {'$bytes': bytes(value).hex()}
    if isinstance(value, os.PathLike):
        return os.fspath(value)
    if isinstance(value, (list, tuple)):
        return [_encode(item) for item in value]
    if isinstance(value, dict) and all(isinstance(key, str) for key in value):
        return {key: _encode(item) for key, item in value.items()}
    return _Opaque.put(value)


def _decode(value):
    if isinstance(value, list):
        return [_decode(item) for item in value]
    if isinstance(value, dict):
        if len(value) == 1:
            (key, inner), = value.items()
            if key == '$bytes':
                return bytes.fromhex(inner)
            if key == '$tuple':
                return tuple(_decode(item) for item in inner)
            if key == '$path':
                return Path(inner)
            if key == '$opaque':
                return _Opaque.table[inner]
        return {key: _decode(item) for key, item in value.items()}
    return value


def _raise(error):
    kind = error.get('type')
    if kind == 'WorkspaceError':
        raise WorkspaceError(error['message'])
    if kind == 'DataError':
        raise DataError(error['message'])
    if kind == 'OSError':
        raise OSError(error['errno'], os.strerror(error['errno']))
    if kind == 'TimeoutExpired':
        raise subprocess.TimeoutExpired('helper', 0)
    if kind == 'CancelledError':
        raise asyncio.CancelledError()
    if kind == 'AttributeError':
        raise AttributeError(error.get('message'))
    raise ValueError(error.get('message'))


class _Helper:
    """One helper process per Python process, shared by every RustWorkspace."""
    _instance = None
    _instance_lock = threading.Lock()

    @classmethod
    def get(cls):
        with cls._instance_lock:
            if cls._instance is None or cls._instance._process.poll() is not None:
                cls._instance = cls()
            return cls._instance

    def __init__(self):
        path = os.environ.get('EARENDEL_SANDBOX_HELPER')
        if not path:
            raise RuntimeError('EARENDEL_SANDBOX_HELPER is not set')
        self._process = subprocess.Popen([path], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0,
                                         close_fds=True)
        self._ids = itertools.count(1)
        self._write = threading.Lock()
        self._pending = {}
        self._contexts = {}
        self._lock = threading.Lock()
        threading.Thread(target=self._read, daemon=True, name='rust-workspace-reader').start()

    def _read(self):
        for line in self._process.stdout:
            message = json.loads(line)
            if 'callback' in message:
                threading.Thread(target=self._callback, args=(message,), daemon=True).start()
                continue
            with self._lock:
                slot = self._pending.pop(message.get('id'), None)
            if slot is not None:
                slot[1] = message
                slot[0].set()
        with self._lock:
            for slot in self._pending.values():
                slot[1] = {'error': {'type': 'ValueError', 'message': 'helper exited'}}
                slot[0].set()

    def send(self, message):
        data = (json.dumps(message, ensure_ascii=True, allow_nan=False) + '\n').encode()
        with self._write:
            self._process.stdin.write(data)
            self._process.stdin.flush()

    def request(self, op, context=None, **fields):
        request_id = next(self._ids)
        slot = [threading.Event(), None]
        with self._lock:
            self._pending[request_id] = slot
            if context is not None:
                self._contexts[request_id] = context
        try:
            self.send({'id': request_id, 'op': op, **fields})
            slot[0].wait()
        finally:
            with self._lock:
                self._contexts.pop(request_id, None)
        answer = slot[1]
        if 'error' in answer:
            _raise(answer['error'])
        return _decode(answer.get('ok'))

    # Callbacks: the Rust workspace asks the Python DataStore.
    def _callback(self, message):
        with self._lock:
            context = self._contexts.get(message['for'], {})
        if message['method'] == 'on_spawn':
            self.send({'op': 'reply', 'callback': message['callback'], **_Workspaces.get(message['args']['handle'])._spawned(message['args']['pid'])})
            return
        try:
            result = {'ok': _encode(self._data(message['method'], message['args'], context))}
        except DataError as error:
            result = {'error': str(error)}
        except Exception as error:  # noqa: BLE001 - reported as a closed reason
            result = {'error': type(error).__name__}
        self.send({'op': 'reply', 'callback': message['callback'], **result})

    def _data(self, method, args, context):
        workspace = _Workspaces.get(args['handle'])
        cancel = context.get('cancel')
        if method == 'new':
            workspace._data = developer_workspace.DataStore(workspace.root)
            return None
        store = workspace._data
        original = context.get('args', {})
        if method == 'import_selected':
            return store.import_selected(original['source'], closed_confirmed=original.get('closed_confirmed', False),
                                         cancel_event=cancel)
        if method == 'rollback':
            return store.rollback(original['data_id'], cancel_event=cancel)
        if method == 'prepare_migration':
            migration = store.prepare_migration(args['data_id'], args['sql'], Path(args['private_dir']),
                                                expected_version=args['expected_version'], cancel_event=cancel)
            workspace._migrations[migration.token] = migration
            return {'token': migration.token, 'directory': str(migration.directory), 'database': str(migration.database),
                    'sql': str(migration.sql), 'data_id': migration.data_id, 'base_version': migration.base_version,
                    'input_sha256': migration.input_sha256, 'sql_sha256': migration.sql_sha256}
        migration = workspace._migrations[args['token']]
        if method == 'migration_argv':
            return migration.argv(args['python'])
        if method == 'verify_stage':
            return store.verify_stage(migration, args['execution'], cancel_event=cancel)
        if method == 'promote':
            return store.promote(migration, args['execution'], cancel_event=cancel)
        if method == 'recover_promotion':
            return store.recover_promotion(migration)
        if method == 'discard':
            return store.discard(migration)
        raise DataError('unknown_callback')


def _store_options():
    """The `new` request fields that pick the copied-data store and the migration runner."""
    options = {}
    if os.environ.get('EARENDEL_DATA_STORE'):
        options['store'] = os.environ['EARENDEL_DATA_STORE']
    if os.environ.get('EARENDEL_MIGRATE'):
        options['migrate'] = os.environ['EARENDEL_MIGRATE']
    return options


class _RustMigration:
    """`developer_data.Migration` held by the Rust store: the fields, by token."""

    def __init__(self, owner, fields):
        self._owner = owner
        self.token = fields['token']
        self.directory = Path(fields['directory'])
        self.database = Path(fields['database'])
        self.sql = Path(fields['sql'])
        self.data_id = fields['data_id']
        self.base_version = fields['base_version']
        self.input_sha256 = fields['input_sha256']
        self.sql_sha256 = fields['sql_sha256']

    def argv(self, python):
        return self._owner._data._op('argv', {'token': self.token, 'python': str(python)})


class _RustDataStore:
    """`developer_data.DataStore` API over the Rust store (`{"op": "store"}`). A migration is
    accepted only when it is the very `_RustMigration` object this workspace handed out
    (Python: `stage['capability'] is migration`)."""

    def __init__(self, owner):
        self._owner = owner

    def _op(self, method, args, cancel_event=None):
        encoded = {key: _encode(value) for key, value in args.items()}
        if cancel_event is not None:
            encoded['cancel_event'] = {'$event': self._owner._new_event(cancel_event)}
        return self._owner._helper.request('store', handle=self._owner._handle, method=method, args=encoded)

    def _token(self, migration):
        token = getattr(migration, 'token', None)
        return token if isinstance(token, str) and self._owner._migrations.get(token) is migration else ''

    def _held(self, fields):
        return self._owner._migrations.setdefault(fields['token'], _RustMigration(self._owner, fields))

    @property
    def root(self):
        return self._op('root', {})

    def inspect(self, data_id):
        return self._op('inspect', {'data_id': data_id})

    def import_selected(self, source, *, closed_confirmed=False, cancel_event=None):
        return self._op('import_selected', {'source': source, 'closed_confirmed': closed_confirmed}, cancel_event)

    def rollback(self, data_id, *, cancel_event=None):
        return self._op('rollback', {'data_id': data_id}, cancel_event)

    def prepare_migration(self, data_id, sql, private_dir, *, expected_version, cancel_event=None):
        return self._held(self._op('prepare_migration', {'data_id': data_id, 'sql': sql, 'private_dir': private_dir,
                                                         'expected_version': expected_version}, cancel_event))

    def verify_stage(self, migration, execution, *, cancel_event=None):
        return self._op('verify_stage', {'token': self._token(migration), 'execution': execution}, cancel_event)

    def promote(self, migration, execution, *, cancel_event=None):
        return self._op('promote', {'token': self._token(migration), 'execution': execution}, cancel_event)

    def recover_promotion(self, migration):
        return self._op('recover_promotion', {'token': self._token(migration)})

    def discard(self, migration):
        return self._op('discard', {'token': self._token(migration)})


class _Workspaces:
    by_handle = {}

    @classmethod
    def get(cls, handle):
        return cls.by_handle[handle]


class _Tools(dict):
    """`_tools`: a dict whose changes reach the Rust workspace (tests override tools)."""

    def __init__(self, owner, values):
        super().__init__(values)
        self._owner = owner

    def _push(self):
        self._owner._set('tools', {key: value for key, value in self.items()})

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        self._push()

    def __delitem__(self, key):
        super().__delitem__(key)
        self._owner._set('tools', {key: None})

    def update(self, *args, **kwargs):
        super().update(*args, **kwargs)
        self._push()

    def __deepcopy__(self, memo):
        return dict(self)


class _SpawnedProcess:
    """What `_on_spawn` receives: the spawned process, by pid (it lives in the helper)."""

    def __init__(self, pid):
        self.pid = pid


class _EventView:
    def __init__(self, value):
        self._value = value

    def is_set(self):
        return self._value


class _Listener:
    """What can be asked of the lease's listener from this process: its address."""

    def __init__(self, endpoint):
        self._endpoint = endpoint

    def getsockname(self):
        return self._endpoint


class _Lease:
    """`_LoopbackLease` as the holder sees it (the sockets live in the helper process)."""

    def __init__(self, workspace, info):
        self._workspace = workspace
        self._token = info['token']
        self._endpoint = tuple(info['endpoint'])
        self._fileno = info['fileno']
        self.listener = _Listener(self._endpoint)

    def _state(self):
        return self._workspace._helper.request('lease_state', handle=self._workspace._handle, token=self._token) or {}

    @property
    def _revoked(self):
        return bool(self._state().get('revoked'))

    def fileno(self):
        return self._state().get('fileno', -1)

    def close(self):
        self._workspace._helper.request('lease_close', handle=self._workspace._handle, token=self._token)


_DEFAULT = object()


class RustWorkspace:
    def __init__(self, root):
        self._helper = _Helper.get()
        self._data = None
        self._migrations = {}
        self._stages = {}
        handle = self._helper.request('new', root=_encode(root) if isinstance(root, (str, os.PathLike)) else None,
                                      python=str(Path(sys.executable).resolve()), support_dir=str(SUPPORT_DIR),
                                      **_store_options())
        self._handle = handle
        _Workspaces.by_handle[handle] = self
        state = self._state()
        self.root = Path(state['root'])
        self._tools_dict = _Tools(self, state['tools'])
        self._initial = {'sdk': state['sdk'], 'node_isolation_supported': state['node_isolation_supported']}
        self._lock = threading.RLock()
        self._leases = {}

    def __del__(self):
        try:
            self._helper.send({'id': 0, 'op': 'drop', 'handle': self._handle})
        except Exception:  # noqa: BLE001 - interpreter shutdown
            pass

    # ------------------------------------------------------------------ plumbing
    def _state(self):
        return self._helper.request('state', handle=self._handle)

    def _set(self, field, value):
        self._helper.request('set', handle=self._handle, field=field, value=value)

    def _call(self, method, args, cancel=None, events=None):
        context = {'args': args, 'cancel': cancel}
        encoded = {key: _encode(value) for key, value in args.items()}
        if cancel is not None:
            cancel_id = events[0] if events else self._new_event(cancel)
            encoded['cancel_event'] = {'$event': cancel_id}
        if events and events[1] is not None:
            encoded['abort_event'] = {'$event': events[1]}
        return self._helper.request('call', context=context, handle=self._handle, method=method, args=encoded)

    def _new_event(self, cancel=None):
        """A fresh Rust event for one call (a Python Event can be cleared and reused)."""
        event_id = self._helper.request('event_new')
        if cancel is not None and cancel.is_set():
            self._helper.request('event_set', event=event_id)
        return event_id

    def _mirror(self, cancel, event_id, done):
        """Set the Rust event when the Python one is set (threading or asyncio Event)."""
        while not done.is_set():
            if cancel.is_set():
                self._helper.request('event_set', event=event_id)
                return
            done.wait(0.02)

    async def _async(self, method, args, cancel=None):
        done = threading.Event()
        cancel_id = self._new_event(cancel) if cancel is not None else None
        abort_id = self._new_event()
        if cancel is not None:
            threading.Thread(target=self._mirror, args=(cancel, cancel_id, done), daemon=True).start()
        future = asyncio.ensure_future(asyncio.to_thread(self._call, method, args, cancel, (cancel_id, abort_id)))
        try:
            return await asyncio.shield(future)
        except asyncio.CancelledError:
            # Task cancellation: abort the Rust call, wait for its cleanup, then propagate.
            if not future.done():
                self._helper.request('event_set', event=abort_id)
                try:
                    await future
                except BaseException:  # noqa: BLE001 - the cancellation below is the outcome
                    pass
            raise
        finally:
            done.set()

    # ------------------------------------------------------------------ mirrored attributes
    @property
    def _tools(self):
        return self._tools_dict

    @_tools.setter
    def _tools(self, value):
        self._tools_dict = _Tools(self, value)
        self._tools_dict._push()

    def _config_property(field):  # noqa: N805 - property factory
        def get(self):
            return self._state()[field]

        def put(self, value):
            self._set(field, value)

        def remove(self):
            self._set(field, self._initial[field])
        return property(get, put, remove)

    _sdk = _config_property('sdk')
    _node_isolation_supported = _config_property('node_isolation_supported')

    @property
    def _running(self):
        return self._state()['running']

    @_running.setter
    def _running(self, value):
        self._set('running', bool(value))

    @_running.deleter
    def _running(self):
        self._set('running', False)

    @property
    def _api_sessions(self):
        return {token: None for token in self._state()['api_sessions']}

    @_api_sessions.setter
    def _api_sessions(self, value):
        self._set('api_sessions', [str(token) for token in value])

    @_api_sessions.deleter
    def _api_sessions(self):
        self._set('api_sessions', [])

    @property
    def _verified(self):
        return {row['path']: row for row in self._state()['verified']}

    @property
    def _packaged_app(self):
        return self._state()['packaged_app']

    @property
    def _migration_stages(self):
        tokens = self._state()['migration_stages']
        return {token: stage for stage, _ in self._stages.values()
                for token in [getattr(stage.get('migration'), 'token', None)] if token in tokens}

    @property
    def _loopback_leases(self):
        return {token: self._leases[token] for token in self._state()['lease_tokens'] if token in self._leases}

    @property
    def _lease_cancel(self):
        """`None` outside a run that leases cancellation (the event itself lives in Rust)."""
        state = self._state()['lease_cancel']
        return None if state is None else _EventView(state)

    @property
    def _lease_loop(self):
        return None if self._state()['lease_cancel'] is None else asyncio

    @property
    def _probe_cache(self):
        return set(range(self._state()['probe_cache']))

    @property
    def last_test_ports(self):
        return tuple(self._state()['last_test_ports'])

    # ------------------------------------------------------------------ files
    def list_files(self):
        return self._call('list_files', {})

    def artifacts(self):
        return self._call('artifacts', {})

    def read_file(self, relative_path):
        return self._call('read_file', {'relative_path': relative_path})

    def write_file(self, relative_path, text):
        return self._call('write_file', {'relative_path': relative_path, 'text': text})

    def rollback_file(self, relative_path):
        return self._call('rollback_file', {'relative_path': relative_path})

    def delete_file(self, relative_path):
        return self._call('delete_file', {'relative_path': relative_path})

    def remove_stray_outputs(self):
        return self._call('remove_stray_outputs', {})

    def prerequisites(self):
        return self._call('prerequisites', {})

    def commands(self):
        return self._call('commands', {})

    def shell_programs(self):
        return self._call('shell_programs', {})

    @staticmethod
    def install_package(name, ecosystem=''):
        return _Helper.get().request('install_package', name=str(name))

    def write_output(self, relative, payload):
        return self._call('write_output', {'relative': relative, 'payload': payload})

    def read_output(self, relative, limit=1024 * 1024):
        # The helper returns the bytes; decoding here raises Python's own UnicodeDecodeError.
        return self._call('read_output', {'relative': relative, 'limit': limit}).decode('utf-8')

    def remove_output(self, relative):
        return self._call('remove_output', {'relative': relative})

    def read_memory(self):
        return self._call('read_memory', {})

    def write_memory(self, text):
        return self._call('write_memory', {'text': text})

    def export_zip(self):
        return self._call('export_zip', {})

    def export_source_zip(self, reason):
        return self._call('export_source_zip', {'reason': reason})

    def package_app(self, name='Progetto'):
        return self._call('package_app', {'name': name})

    def copy_app_to(self, directory, name='Progetto'):
        return self._call('copy_app_to', {'directory': directory, 'name': name})

    # ------------------------------------------------------------------ runs
    def check_identity(self, profile, path=''):
        if not isinstance(profile, str) or not isinstance(path, str):
            return (profile, path)
        return self._call('check_identity', {'profile': profile, 'path': path})

    def command_argv(self, argv):
        return self._call('command_argv', {'argv': list(argv) if isinstance(argv, (list, tuple)) else None})

    async def run(self, profile, path='', cancel_event=None, timeout=120):
        return await self._async('run', {'profile': profile, 'path': path, 'timeout': timeout}, cancel_event)

    async def run_command(self, argv, cancel_event=None, timeout=120, cwd='', file_limit=developer_workspace.MAX_ARCHIVE_BYTES,
                          stdin=None):
        argv = list(argv) if isinstance(argv, (list, tuple)) else None
        return await self._async('run_command', {'argv': argv, 'timeout': timeout, 'cwd': cwd, 'file_limit': file_limit,
                                                 'stdin': stdin}, cancel_event)

    async def run_shell(self, script, cancel_event=None, timeout=120, stdin=None):
        return await self._async('run_shell', {'script': script, 'timeout': timeout, 'stdin': stdin}, cancel_event)

    async def admission(self):
        return await self._async('admission', {})

    async def observe_app(self, seconds, keys='', cancel_event=None, screen='', screen_after=''):
        return await self._async('observe_app', {'seconds': seconds, 'keys': keys, 'screen': screen,
                                                 'screen_after': screen_after}, cancel_event)

    # ------------------------------------------------------------------ copied data and migrations
    def data_store(self):
        self._call('data_store', {})
        if self._data is None:  # the Rust store (the Python one is set by the 'new' callback)
            self._data = _RustDataStore(self)
        return self._data

    def import_copied_data(self, source, *, closed_confirmed=False, cancel_event=None):
        return self._call('import_copied_data', {'source': source, 'closed_confirmed': closed_confirmed}, cancel_event)

    def rollback_copied_data(self, data_id, *, cancel_event=None):
        return self._call('rollback_copied_data', {'data_id': data_id}, cancel_event)

    async def stage_migration(self, data_id, expected_version, path='migration.sql', cancel_event=None,
                              timeout=developer_data.MAX_SECONDS):
        answer = await self._async('stage_migration', {'data_id': data_id, 'expected_version': expected_version,
                                                       'path': path, 'timeout': timeout}, cancel_event)
        if 'failed' in answer:
            return answer['failed']
        staged = answer['staged']
        if staged['migration']['token'] not in self._migrations:  # the Rust store
            self.data_store()._held(staged['migration'])
        stage = {'ok': True, 'migration': self._migrations[staged['migration']['token']],
                 'execution': staged['execution'], 'proof': staged['proof']}
        self._stages[id(stage)] = (stage, staged['nonce'])
        return stage

    def _stage_ref(self, stage):
        """Python checks `pending[0] is stage`: the token of the stage's migration and the nonce of
        the stage dict this proxy returned, when it is that very dict."""
        migration = stage.get('migration') if isinstance(stage, dict) else None
        token = getattr(migration, 'token', None)
        held = self._stages.get(id(stage))
        nonce = held[1] if held is not None and held[0] is stage else ''
        return {'token': token if isinstance(token, str) else '', 'nonce': nonce}

    def promote_migration(self, stage, cancel_event=None):
        return self._call('promote_migration', self._stage_ref(stage), cancel_event)

    def recover_migration_promotion(self, stage):
        return self._call('recover_migration_promotion', self._stage_ref(stage))

    def discard_migration(self, stage):
        return self._call('discard_migration', self._stage_ref(stage))

    # ------------------------------------------------------------------ internals Python tests call
    async def _execute(self, argv, policy, private, timeout, cancel_event=None, _on_spawn=None, **kwargs):
        """`_on_spawn(process)` is called by the Rust run (a callback with the child's pid) right
        after the spawn; its `OSError` becomes `process_unavailable`, any other exception is
        raised here, as in Python, after Rust killed and reaped the process group."""
        if kwargs:
            raise TypeError('RustWorkspace._execute: unsupported options ' + ', '.join(sorted(kwargs)))
        args = {'argv': list(argv), 'policy': policy, 'private': str(private), 'timeout': timeout}
        if _on_spawn is not None:
            args.update(on_spawn=True, handle=self._handle)
        self._on_spawn, self._spawn_error = _on_spawn, None
        try:
            return await self._async('_execute', args, cancel_event)
        except ValueError:
            if self._spawn_error is not None:
                raise self._spawn_error from None
            raise
        finally:
            self._on_spawn = None

    def _spawned(self, pid):
        """The reply to the helper's `on_spawn` callback."""
        try:
            self._on_spawn(_SpawnedProcess(pid))
        except OSError:
            return {'error': 'OSError'}
        except Exception as error:  # noqa: BLE001 - re-raised by _execute
            self._spawn_error = error
            return {'error': type(error).__name__}
        return {'ok': None}

    def _policy(self, private, loopback=False, gui=False, compiler=False, children=False, writes='workspace',
                screen_capture=False, test_ports=()):
        """The Rust policy text (earendel_sandbox::policy::policy, with this workspace's live leases)."""
        return self._call('_policy', {'private': str(private), 'loopback': bool(loopback), 'gui': bool(gui),
                                      'compiler': bool(compiler), 'children': bool(children),
                                      'writes': writes if isinstance(writes, str) else None,
                                      'screen_capture': bool(screen_capture), 'test_ports': list(test_ports)})

    def _record_artifact(self, relative):
        return self._call('_record_artifact', {'relative': relative})

    # developer_sessions reads `.earendel/selected-data.json` through `_parent`: it yields directory
    # descriptors of the caller's own process, so it runs here (Python's code, path validation by
    # the Rust `_parts`). The Rust host has the same walk in `earendel_sandbox::fsops`.
    _parent = developer_workspace.Workspace._parent

    def _migration_policy(self, migration):
        return self._call('_migration_policy', {'directory': str(migration.directory), 'sql': str(migration.sql)})

    # ------------------------------------------------------------------ members sibling modules use
    def _parts(self, relative, internal=False):
        """Also called unbound, `Workspace._parts(None, path)`: a pure path validator."""
        return _Helper.get().request('parts', relative=relative if isinstance(relative, str) else None,
                                     internal=bool(internal))

    def _sources(self):
        return self._call('_sources', {})

    def _bytes(self, relative, internal=False, limit=developer_workspace.MAX_FILE_BYTES):
        return self._call('_bytes', {'relative': relative, 'internal': internal, 'limit': limit})

    def _atomic(self, relative, payload, internal=False, mode=0o600):
        return self._call('_atomic', {'relative': relative, 'payload': payload, 'internal': internal, 'mode': mode})

    def _commands(self, profile, path):
        commands, produced = self._call('_commands', {'profile': profile, 'path': path})
        return commands, produced

    def _lease_loopback_listener(self, ipv6=False):
        if type(ipv6) is not bool:
            raise WorkspaceError('invalid_loopback_lease')
        lease = _Lease(self, self._call('_lease_loopback_listener', {'ipv6': ipv6}))
        self._leases[lease._token] = lease
        return lease

    def _release_loopback_leases(self):
        return self._call('_release_loopback_leases', {})

    def _lease_snapshot(self):
        return tuple(self._call('_lease_snapshot', {}))

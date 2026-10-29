"""`FrontendPreview`, `OwnedAPI` and their `Workspace` backed by Rust (seam S4).

The Rust `Workspace` (earendel-sandbox), `FrontendPreview` (developer_preview.rs) and `OwnedApi`
(developer_api.rs) live together in one helper process, `earendel-preview-helper`
($EARENDEL_PREVIEW_HELPER): the lease's listener and the workspace's directory descriptors are
shared in process there, as in Python. This module installs proxies for the three classes:

- `RustPreviewWorkspace` is `rust_workspace.RustWorkspace` (every Workspace method) talking to
  that helper. Its leases are `RustLease` objects: `lease.listener` of a lease taken with
  `_lease_loopback_listener()` is a real socket, a duplicate of the Rust listener received over
  a Unix socket (SCM_RIGHTS), so Python test servers can accept on it. Closing it closes the Rust
  socket too (`lease.listener.close()` in Python closes the capability's own socket), and when
  Rust closes a lease the duplicate is closed as well, so ports are released as in Python.
  Leases a preview or an API owns are views: `fileno()` and `close()` reach the Rust sockets.
- `RustFrontendPreview` and `RustOwnedAPI` call the Rust objects. A capability is passed to Rust
  only when it is the very lease object this proxy handed out (identity, as Python's
  `ws._loopback_leases.get(token) is lease`); anything else is not a lease
  (`invalid_preview_capability`). `OwnedAPI.start()` passes the module limits
  `developer_api._STARTUP_SECONDS` and `_LIFETIME_SECONDS` as they are when it is called, so
  tests that patch them run unchanged.

Errors come back as `developer_preview.PreviewError`, `developer_api.OwnedAPIError`,
`developer_workspace.WorkspaceError` and `OSError`, with Python's messages.
"""
import itertools
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(HERE.parent / 'sandbox'))
import rust_workspace  # noqa: E402
from rust_workspace import RustWorkspace, _Helper, _raise  # noqa: E402
import developer_workspace  # noqa: E402
from developer_workspace import WorkspaceError  # noqa: E402
import developer_preview  # noqa: E402
import developer_api  # noqa: E402


class _PreviewHelper(_Helper):
    """`_Helper` for earendel-preview-helper, with a descriptor channel."""

    def __init__(self):
        path = os.environ.get('EARENDEL_PREVIEW_HELPER')
        if not path:
            raise RuntimeError('EARENDEL_PREVIEW_HELPER is not set')
        ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        env = dict(os.environ, EARENDEL_PREVIEW_FD_CHANNEL=str(theirs.fileno()))
        self._process = subprocess.Popen([path], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0,
                                         close_fds=True, pass_fds=(theirs.fileno(),), env=env)
        theirs.close()
        self._channel = ours
        self._channel_lock = threading.Lock()
        self._ids = itertools.count(1)
        self._write = threading.Lock()
        self._pending = {}
        self._contexts = {}
        self._lock = threading.Lock()
        threading.Thread(target=self._read, daemon=True, name='rust-preview-reader').start()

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
            error = answer['error']
            if error.get('type') == 'PreviewError':
                raise developer_preview.PreviewError(error['message'])
            if error.get('type') == 'OwnedAPIError':
                raise developer_api.OwnedAPIError(error['message'])
            _raise(error)
        return rust_workspace._decode(answer.get('ok'))

    def listener_fd(self, handle, token):
        """A duplicate of the lease's listener, or None when it is closed."""
        with self._channel_lock:
            if not self.request('lease_fds', handle=handle, token=token):
                return None
            _, fds, _, _ = socket.recv_fds(self._channel, 1, 1)
            return fds[0]


def _helper():
    helper = _Helper.get()
    if not isinstance(helper, _PreviewHelper):
        raise RuntimeError('install() first')
    return helper


# Lease objects this proxy handed out, by identity: id(lease) -> lease.
_LEASES = {}


def _reference(lease):
    held = _LEASES.get(id(lease))
    if held is None or held is not lease:
        return {'not_a_lease': True}
    return {'handle': lease._workspace._handle, 'token': lease._token}


class _LeaseSocket(socket.socket):
    """The duplicate listener: closing it closes the Rust listener too."""

    def close(self):
        owner = self.__dict__.pop('_owner', None)
        super().close()
        if owner is not None:
            owner._workspace._helper.request('lease_close_listener', handle=owner._workspace._handle, token=owner._token)

    def _close_local(self):
        self.__dict__.pop('_owner', None)
        socket.socket.close(self)


class _SocketView:
    """`lease.listener` / `lease._guard` of a lease whose socket stays in Rust."""

    def __init__(self, lease, field):
        self._lease, self._field = lease, field

    def fileno(self):
        return self._lease._info().get(self._field, -1)

    def getsockname(self):
        return self._lease._endpoint

    def close(self):
        op = 'lease_close_listener' if self._field == 'fileno' else 'lease_close_guard'
        self._lease._workspace._helper.request(op, handle=self._lease._workspace._handle, token=self._lease._token)


class RustLease:
    """`_LoopbackLease`"""

    def __init__(self, workspace, info, listener_fd=None):
        self._workspace = workspace
        self._token = info['token']
        self._endpoint = tuple(info['endpoint'])
        if listener_fd is not None:
            self.listener = _LeaseSocket(fileno=listener_fd)
            self.listener._owner = self
        else:
            self.listener = _SocketView(self, 'fileno')
        self._guard = _SocketView(self, 'guard_fileno')
        _LEASES[id(self)] = self

    def _info(self):
        return self._workspace._helper.request('lease_info', handle=self._workspace._handle, token=self._token) or {}

    @property
    def _revoked(self):
        return bool(self._info().get('revoked'))

    def fileno(self):
        return self._info().get('fileno', -1)

    def close(self):
        self._workspace._helper.request('lease_close', handle=self._workspace._handle, token=self._token)
        self._sync()

    def _sync(self):
        """Close the local duplicate once Rust closed the listener."""
        if isinstance(self.listener, _LeaseSocket) and self.listener.fileno() >= 0 and self.fileno() < 0:
            self.listener._close_local()


class RustPreviewWorkspace(RustWorkspace):
    """`developer_workspace.Workspace` in the preview helper."""

    def __init__(self, root):
        if not isinstance(_Helper.get(), _PreviewHelper):
            raise RuntimeError('install() first')
        super().__init__(root)

    def _call(self, method, args, cancel=None, events=None):
        try:
            return super()._call(method, args, cancel, events)
        finally:
            self._sync_leases()

    def _sync_leases(self):
        for lease in list(self._leases.values()):
            try:
                lease._sync()
            except Exception:  # noqa: BLE001 - interpreter shutdown
                pass

    def _lease_loopback_listener(self, ipv6=False):
        if type(ipv6) is not bool:
            raise WorkspaceError('invalid_loopback_lease')
        info = self._call('_lease_loopback_listener', {'ipv6': ipv6})
        lease = RustLease(self, info, self._helper.listener_fd(self._handle, info['token']))
        self._leases[lease._token] = lease
        return lease

    def _held_lease(self, info):
        """The proxy of a lease Rust handed out (a preview's or an API's)."""
        if info is None:
            return None
        lease = self._leases.get(info['token'])
        if lease is None:
            lease = self._leases[info['token']] = RustLease(self, info)
        return lease

    @property
    def _loopback_leases(self):
        tokens = self._helper.request('lease_tokens', handle=self._handle)
        return {token: self._leases.get(token, token) for token in tokens}


class _ThreadView:
    def __init__(self, thread_id):
        self._id = thread_id

    def is_alive(self):
        return _helper().request('thread_alive', thread=self._id)

    def join(self, timeout=None):
        _helper().request('thread_join', thread=self._id, timeout=3600.0 if timeout is None else float(timeout))


class RustFrontendPreview:
    """`developer_preview.FrontendPreview`"""

    def __init__(self, workspace, *, api=None):
        helper = _helper()
        handle = workspace._handle if type(workspace) is RustPreviewWorkspace else None
        self.workspace = workspace
        self.api = api
        self._id = helper.request('preview_new', handle=handle, api=None if api is None else _reference(api))

    def __del__(self):
        try:
            _helper().send({'id': 0, 'op': 'object_drop', 'object': self._id})
        except Exception:  # noqa: BLE001 - interpreter shutdown, or never constructed
            pass

    def _do(self, method):
        return _helper().request('preview_call', preview=self._id, method=method)

    @property
    def busy(self):
        return self._do('busy')

    def start(self):
        return self._do('start')

    def stop(self):
        self._do('stop')
        self.workspace._sync_leases()

    @property
    def _lease(self):
        return self.workspace._held_lease(self._do('_lease'))

    @property
    def _thread(self):
        thread = self._do('_thread')
        return None if thread is None else _ThreadView(thread)

    @property
    def _connections(self):
        return set(range(self._do('_connections')))


class _Process:
    def __init__(self, info):
        self.pid = info['pid']
        self.returncode = 0 if info['exited'] else None


class RustOwnedAPI:
    """`developer_api.OwnedAPI`"""

    def __init__(self, workspace):
        helper = _helper()
        handle = workspace._handle if type(workspace) is RustPreviewWorkspace else None
        self.workspace = workspace
        self._id = helper.request('api_new', handle=handle)

    def __del__(self):
        try:
            _helper().send({'id': 0, 'op': 'object_drop', 'object': self._id})
        except Exception:  # noqa: BLE001
            pass

    def _do(self, method, **fields):
        return _helper().request('api_call', api=self._id, method=method, **fields)

    @property
    def busy(self):
        return self._do('busy')

    @property
    def lease(self):
        return self.workspace._held_lease(self._do('lease'))

    def start(self):
        info = self._do('start', startup=float(developer_api._STARTUP_SECONDS),
                        lifetime=float(developer_api._LIFETIME_SECONDS))
        return self.workspace._held_lease(info)

    def stop(self):
        self._do('stop')
        self.workspace._sync_leases()

    @property
    def _process(self):
        info = self._do('_process')
        return None if info is None else _Process(info)

    @property
    def _reason(self):
        return self._do('_reason')

    @property
    def result(self):
        return self._do('result')

    @property
    def source_fingerprint(self):
        return self._do('source_fingerprint')

    @property
    def _ready_reader(self):
        return self._do('_ready')['reader']

    @property
    def _ready_writer(self):
        return self._do('_ready')['writer']


def install():
    """Replace the Python classes before the test modules import them."""
    originals = {'Workspace': developer_workspace.Workspace, '_LoopbackLease': developer_workspace._LoopbackLease,
                 'FrontendPreview': developer_preview.FrontendPreview, 'OwnedAPI': developer_api.OwnedAPI}
    proxies = {'Workspace': RustPreviewWorkspace, '_LoopbackLease': RustLease,
               'FrontendPreview': RustFrontendPreview, 'OwnedAPI': RustOwnedAPI}
    _Helper._instance = _PreviewHelper()
    # Every loaded module that imported a class by name sees the proxy (developer_sessions).
    for module in list(sys.modules.values()):
        for name, original in originals.items():
            if getattr(module, name, None) is original:
                setattr(module, name, proxies[name])

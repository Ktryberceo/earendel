"""Python proxy of the Rust `ProjectSessions` (host/crates/host/src/developer_sessions/bridge.rs).

    install()   # developer_sessions.ProjectSessions becomes RustProjectSessions

Every method of the Python class keeps its signature and calls the Rust object through the
bridge, with an adapter (tests/rust_port/jobs/adapter.py) for the Python collaborators. The
Python objects Rust keeps between calls (the owned preview and API, or a test's Mocks put into
`_previews`) are references of this proxy's codec, which keeps them alive.

Until the Rust preview and API ports are wired in, the owned resources are the Python
`developer_preview.FrontendPreview` and `developer_api.OwnedAPI` on a `Workspace(root)` of
`developer_preview`; the controller logic around them (registration, cleanup, retries, stop by
window/project/all) is Rust's.

`_project` returns `(developer_workspace.Workspace(root), metadata)`: Rust validates the copy;
the caller gets a workspace object of the class it uses.
"""
import collections
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / 'jobs'))
sys.path.insert(0, str(ROOT / 'scripts'))
import bridge  # noqa: E402
import adapter as ad  # noqa: E402

CALLS = collections.Counter()
ORIGINALS = {}
OWN_ERRORS = ('ProjectSessionError', 'ProjectImportError', 'OwnedAPIError', 'PreviewError')


def result(codec, value):
    """A Rust reply as Python returns or raises it (the module's own exception classes too)."""
    if isinstance(value, dict) and ad.RAISE in value and value.get('id') is None:
        kind = value[ad.RAISE]
        message = codec.decode(value.get('msg', ''))
        if kind in OWN_ERRORS:
            module = {'ProjectSessionError': 'developer_sessions', 'ProjectImportError': 'developer_projects',
                      'OwnedAPIError': 'developer_api', 'PreviewError': 'developer_preview'}[kind]
            __import__(module)
            raise getattr(sys.modules[module], kind)(message)
        if kind.endswith('Error') and kind in OS_ERRORS:
            raise OS_ERRORS[kind](message)
    return ad.result(codec, value)


OS_ERRORS = {cls.__name__: cls for cls in (FileNotFoundError, FileExistsError, PermissionError, NotADirectoryError,
                                           IsADirectoryError, BlockingIOError, InterruptedError, ChildProcessError,
                                           ProcessLookupError, BrokenPipeError, ConnectionAbortedError,
                                           ConnectionRefusedError, ConnectionResetError)}


def classes(codec):
    import developer_api
    import developer_preview
    return {'workspace': codec.encode(developer_preview.Workspace), 'api': codec.encode(developer_api.OwnedAPI),
            'preview': codec.encode(developer_preview.FrontendPreview)}


class Previews(dict):
    """`controller._previews` as a dict; assignments and deletions reach the Rust table."""

    def __init__(self, owner, items):
        super().__init__(items)
        self._owner = owner

    def __setitem__(self, key, value):
        root, preview, api = value
        self._owner._call('__previews_set', user=key[0], window=key[1], root=os.fspath(root),
                          preview=preview, api=api)
        super().__setitem__(key, value)

    def __delitem__(self, key):
        self._owner._call('__previews_del', user=key[0], window=key[1])
        super().__delitem__(key)


class RustProjectSessions:
    """developer_sessions.ProjectSessions in Rust."""

    def __init__(self, base, key_path):
        codec = ad.Codec()
        object.__setattr__(self, '_codec', codec)
        object.__setattr__(self, '_adapter', ad.Adapter(codec))
        handle = bridge.shared().call('obj.new', {'class': 'developer_sessions.ProjectSessions', 'params': {
            'args': {'base': os.fspath(base), 'key_path': os.fspath(key_path)},
            'host': {'python': sys.executable, 'support_dir': str(ROOT / 'scripts' / 'developer-support')}}})
        object.__setattr__(self, '_rust_id', handle['__rust_object__'])

    def _call(self, method, **args):
        CALLS[method] += 1
        codec = self._codec
        params = {'args': {key: codec.encode(value) for key, value in args.items()},
                  '__objects__': {'adapter': self._adapter, 'classes': classes(codec)}}
        reply = bridge.shared().call('obj.call', {'id': self._rust_id, 'method': method, 'params': params})
        return result(codec, reply)

    def _attr(self, name):
        reply = bridge.shared().call('obj.call', {'id': self._rust_id, 'method': '__getattr__', 'params': {'name': name}})
        return result(self._codec, reply)

    @property
    def base(self):
        return Path(self._attr('base'))

    @property
    def key_path(self):
        return Path(self._attr('key_path'))

    @property
    def _key(self):
        return self._attr('_key')

    @property
    def _previews(self):
        decode = self._codec.decode
        return Previews(self, {(user, window): (Path(root), decode(preview), decode(api))
                               for user, window, root, preview, api in self._attr('_previews')})

    def prepare(self):
        return self._call('prepare')

    def authorize(self, user, window, native_key):
        return self._call('authorize', user=user, window=window, native_key=native_key)

    def _owner(self, user):
        return Path(self._call('_owner', user=user))

    def _project(self, user, project_id):
        import developer_workspace
        found = self._call('_project', user=user, project_id=project_id)
        return developer_workspace.Workspace(Path(found['root'])), found['value']

    def list_projects(self, user):
        return self._call('list_projects', user=user)

    def _selected_data_binding(self, workspace):
        return self._call('_selected_data_binding', root=str(workspace.root))

    def migration_binding(self, user, project_id):
        return self._call('migration_binding', user=user, project_id=project_id)

    def import_selected_data(self, user, window, project_id, path, closed_confirmed):
        return self._call('import_selected_data', user=user, window=window, project_id=project_id, path=path,
                          closed_confirmed=closed_confirmed)

    def inspect_selected_data(self, user, project_id):
        return self._call('inspect_selected_data', user=user, project_id=project_id)

    def rollback_selected_data(self, user, window, project_id):
        return self._call('rollback_selected_data', user=user, window=window, project_id=project_id)

    def import_selected(self, user, window, path):
        return self._call('import_selected', user=user, window=window, path=path)

    def start_preview(self, user, window, project_id):
        return self._call('start_preview', user=user, window=window, project_id=project_id)

    def _stop_resources(self, preview, api):
        return self._call('_stop_resources', preview=preview, api=api)

    def stop_window(self, window, user=None):
        return self._call('stop_window', window=window, user=user)

    def stop_project(self, root):
        return self._call('stop_project', root=os.fspath(root))

    def stop_all(self):
        return self._call('stop_all')

    def __del__(self):
        if sys.is_finalizing():
            return
        try:
            bridge.shared().call('obj.drop', {'id': self._rust_id})
        except Exception:  # noqa: BLE001 - interpreter shutdown
            pass


def install():
    """Replace developer_sessions.ProjectSessions (idempotent). Returns {original id: proxy}."""
    import developer_sessions
    if 'ProjectSessions' not in ORIGINALS:
        ORIGINALS['ProjectSessions'] = developer_sessions.ProjectSessions
        RustProjectSessions.__name__ = RustProjectSessions.__qualname__ = 'ProjectSessions'
        RustProjectSessions.__module__ = 'developer_sessions'
        developer_sessions.ProjectSessions = RustProjectSessions
    return {id(ORIGINALS['ProjectSessions']): RustProjectSessions}

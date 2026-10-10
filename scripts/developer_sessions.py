"""Native-authorized project copies and owned frontend preview lifecycle.

The private native key never enters the chat page or a generated preview.
Account authentication is performed by the existing local host before this
controller accepts a selected folder. Model plans cannot select external roots.
"""
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import stat
import threading
import uuid

from developer_workspace import Workspace, WorkspaceError
from developer_api import OwnedAPI, OwnedAPIError
from developer_data import DataError


class ProjectSessionError(ValueError):
    pass


def _safe_directory(path):
    path = Path(path).absolute()
    if any(parent.is_symlink() for parent in (path, *path.parents)):
        raise ProjectSessionError('unsafe_project_directory')
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    if not path.is_dir() or path.stat().st_uid != os.getuid():
        raise ProjectSessionError('unsafe_project_directory')
    return path


def _private_json(path, value):
    payload = json.dumps(value, ensure_ascii=False).encode('utf-8')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(payload)


class ProjectSessions:
    def __init__(self, base, key_path):
        self.base = Path(base).absolute()
        self.key_path = Path(key_path).absolute()
        self._key = None
        self._lock = threading.RLock()
        self._previews = {}

    def prepare(self):
        """Called at host startup, before the native picker can send requests."""
        with self._lock:
            _safe_directory(self.base)
            _safe_directory(self.key_path.parent)
            try:
                fd = os.open(self.key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            except FileExistsError:
                pass
            else:
                with os.fdopen(fd, 'wb') as output:
                    output.write(secrets.token_hex(32).encode('ascii'))
            fd = os.open(self.key_path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, 'rb') as source:
                info = os.fstat(source.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
                    raise ProjectSessionError('unsafe_native_access')
                key = source.read(65)
            if not re.fullmatch(b'[0-9a-f]{64}', key):
                raise ProjectSessionError('unsafe_native_access')
            self._key = key

    def authorize(self, user, window, native_key):
        if (not isinstance(user, str) or not user or len(user) > 128
                or not isinstance(window, str)
                or not re.fullmatch(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}', window)
                or not isinstance(native_key, str) or not re.fullmatch(r'[0-9a-f]{64}', native_key)
                or self._key is None or not hmac.compare_digest(self._key, native_key.encode('ascii'))):
            raise ProjectSessionError('native_selection_required')

    def _owner(self, user):
        return _safe_directory(self.base / hashlib.sha256(user.encode()).hexdigest()[:24])

    def _project(self, user, project_id):
        if not isinstance(project_id, str) or not re.fullmatch(r'progetto-[0-9a-f]{12}', project_id):
            raise ProjectSessionError('invalid_project')
        root = self._owner(user) / project_id
        if root.is_symlink() or not root.is_dir():
            raise ProjectSessionError('project_not_found')
        workspace = Workspace(root)
        try:
            raw = workspace._bytes('.earendel/import.json', internal=True)
            value = json.loads(raw)
            if (not isinstance(value, dict) or value.get('project_id') != project_id
                    or value.get('owner') != hashlib.sha256(user.encode()).hexdigest()):
                raise ValueError()
        except (ValueError, OSError):
            raise ProjectSessionError('project_not_found') from None
        return workspace, value

    def list_projects(self, user):
        with self._lock:
            projects = []
            for path in sorted(self._owner(user).iterdir()):
                if not re.fullmatch(r'progetto-[0-9a-f]{12}', path.name):
                    continue
                try:
                    workspace, value = self._project(user, path.name)
                    rows = workspace.list_files()
                except (ProjectSessionError, ValueError, OSError):
                    continue
                project = {'project_id': value['project_id'], 'name': value['name'],
                           'file_count': len(rows), 'excluded_count': value['excluded_count']}
                binding = self._selected_data_binding(workspace)
                if binding is not None:
                    project['selected_data'] = binding
                projects.append(project)
            return {'projects': projects}

    @staticmethod
    def _selected_data_binding(workspace):
        """Resolve the private selection and validate its actual current receipt."""
        try:
            with workspace._parent('.earendel/selected-data.json', internal=True) as (parent, name):
                try:
                    descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                                         dir_fd=parent)
                except FileNotFoundError:
                    return None
                with os.fdopen(descriptor, 'rb') as source:
                    info = os.fstat(source.fileno())
                    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                            or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600):
                        raise ValueError()
                    raw = source.read(1025)
            reference = json.loads(raw)
            if (len(raw) > 1024 or not isinstance(reference, dict)
                    or set(reference) != {'format', 'data_id', 'original_sha256'}
                    or type(reference['format']) is not int or reference['format'] != 1
                    or not isinstance(reference['data_id'], str)
                    or not re.fullmatch(r'data-[0-9a-f]{32}', reference['data_id'])
                    or not isinstance(reference['original_sha256'], str)
                    or not re.fullmatch(r'[0-9a-f]{64}', reference['original_sha256'])):
                raise ValueError()
        except (ValueError, OSError, WorkspaceError):
            raise DataError('invalid_selected_data') from None
        # inspect re-reads the protected receipt and immutable SQLite version;
        # stale/corrupt selections remain errors, never "no data selected".
        actual = workspace.data_store().inspect(reference['data_id'])
        if actual['original_sha256'] != reference['original_sha256']:
            raise DataError('invalid_selected_data')
        return {key: actual[key] for key in ('data_id', 'generation', 'original_sha256', 'current')}

    def migration_binding(self, user, project_id):
        """Host-only frozen job input: metadata only, no binary path capability."""
        with self._lock:
            workspace, _ = self._project(user, project_id)
            return self._selected_data_binding(workspace)

    def import_selected_data(self, user, window, project_id, path, closed_confirmed):
        if closed_confirmed is not True:
            raise DataError('closed_source_required')
        if (not isinstance(path, str) or not path or len(path.encode('utf-8')) > 4096
                or not Path(path).is_absolute()):
            raise ProjectSessionError('invalid_selected_data')
        with self._lock:
            workspace, _ = self._project(user, project_id)
            self.stop_project(workspace.root)
            actual = workspace.import_copied_data(Path(path), closed_confirmed=True)
            reference = {key: actual[key] for key in ('data_id', 'original_sha256')}
            reference = dict(format=1, **reference)
            workspace._atomic('.earendel/selected-data.json',
                              json.dumps(reference, sort_keys=True, separators=(',', ':')).encode(),
                              internal=True)
            return {'project_id': project_id, 'selected_data': self._selected_data_binding(workspace)}

    def inspect_selected_data(self, user, project_id):
        return {'project_id': project_id, 'selected_data': self.migration_binding(user, project_id)}

    def rollback_selected_data(self, user, window, project_id):
        with self._lock:
            workspace, _ = self._project(user, project_id)
            self.stop_project(workspace.root)
            binding = self._selected_data_binding(workspace)
            if binding is None:
                raise ProjectSessionError('selected_data_required')
            workspace.rollback_copied_data(binding['data_id'])
            return {'project_id': project_id, 'selected_data': self._selected_data_binding(workspace)}

    def import_selected(self, user, window, path):
        from developer_projects import import_project
        if not isinstance(path, str) or not path or len(path.encode('utf-8')) > 4096 or not Path(path).is_absolute():
            raise ProjectSessionError('invalid_selected_project')
        with self._lock:
            project_id = 'progetto-' + uuid.uuid4().hex[:12]
            destination = self._owner(user) / project_id
            receipt = import_project(Path(path), destination)
            workspace = Workspace(destination)
            name = Path(path).name[:128] or 'Progetto locale'
            excluded = receipt['excluded']
            excluded_count = sum(excluded['counts'].values())
            value = {'project_id': project_id, 'name': name, 'owner': hashlib.sha256(user.encode()).hexdigest(),
                     'file_count': len(receipt['files']), 'excluded_count': excluded_count,
                     'source_fingerprint': receipt['source_fingerprint'], 'import_receipt': receipt}
            _private_json(destination / '.earendel/import.json', value)
            return {key: value[key] for key in ('project_id', 'name', 'file_count', 'excluded_count')}

    def start_preview(self, user, window, project_id):
        from developer_preview import FrontendPreview
        with self._lock:
            self.stop_window(window, user)
            workspace, _ = self._project(user, project_id)
            # Editing/checking the same copy must stop its preview first.
            self.stop_project(workspace.root)
            api = OwnedAPI(workspace) if any(row['path'] == 'server.mjs' for row in workspace.list_files()) else None
            preview = None
            try:
                lease = api.start() if api is not None else None
                preview = FrontendPreview(workspace, api=lease)
                result = preview.start()
            except BaseException:
                # Preserve cleanup authority if a startup failure cannot yet be
                # reaped, so native Stop can retry the exact owned resources.
                self._previews[(user, window)] = (workspace.root, preview, api)
                self._stop_resources(preview, api)
                del self._previews[(user, window)]
                raise
            self._previews[(user, window)] = (workspace.root, preview, api)
            return {**result, 'api_connected': api is not None}

    @staticmethod
    def _stop_resources(preview, api):
        # Attempt both cleanups even when one is pending; retain the session on
        # failure so the next explicit Stop can retry rather than hide a leak.
        error = None
        for resource in (preview, api):
            if resource is not None:
                try:
                    resource.stop()
                except Exception as failure:
                    error = error or failure
        if error is not None:
            raise error

    def stop_window(self, window, user=None):
        with self._lock:
            for key, (_, preview, api) in list(self._previews.items()):
                if key[1] == window and (user is None or key[0] == user):
                    self._stop_resources(preview, api)
                    del self._previews[key]
            return {'stopped': True}

    def stop_project(self, root):
        with self._lock:
            for key, (owned_root, preview, api) in list(self._previews.items()):
                if Path(root).absolute() == owned_root:
                    self._stop_resources(preview, api)
                    del self._previews[key]

    def stop_all(self):
        with self._lock:
            error = None
            for key, (_, preview, api) in list(self._previews.items()):
                try:
                    self._stop_resources(preview, api)
                except Exception as failure:
                    error = error or failure
                else:
                    del self._previews[key]
            if error is not None:
                raise error


_sessions = None


def sessions():
    global _sessions
    if _sessions is None:
        support = Path.home() / 'Library/Application Support/Earendel'
        _sessions = ProjectSessions(os.environ.get('EARENDEL_PROJECTS_DIR', str(support / 'Projects')),
                                    os.environ.get('EARENDEL_NATIVE_PROJECT_ACCESS', str(support / 'native-project-access')))
    return _sessions


async def handle_control(loop, reader, writer, method, route, headers, rest):
    """Only exact native control routes; never forward them to the chat server."""
    import asyncio
    routes = {'/earendel/projects', '/earendel/projects/import', '/earendel/projects/preview',
              '/earendel/projects/preview/stop', '/earendel/projects/data/import',
              '/earendel/projects/data/inspect', '/earendel/projects/data/rollback'}
    if route not in routes:
        writer.write(loop.reply(404, '{}'))
        await writer.drain()
        return
    try:
        auth = loop.auth_from(headers)
        status, _, raw = await loop.exchange('GET', '/api/v1/auths/', auth, None, timeout=3)
        user = json.loads(raw).get('id') if status == 200 else None
        window = headers.get(loop.WINDOW_HEADER, '')
        controller = sessions()
        controller.authorize(user, window, headers.get('x-earendel-native', ''))
        body = {}
        if method == 'POST':
            length = headers.get('content-length', '0')
            if not length.isdecimal() or int(length) > 8192:
                raise ProjectSessionError('invalid_project_request')
            payload = await loop.read_body(reader, headers, rest)
            if len(payload) > 8192:
                raise ProjectSessionError('invalid_project_request')
            body = json.loads(payload or b'{}')
            if not isinstance(body, dict):
                raise ProjectSessionError('invalid_project_request')
        if method == 'GET' and route == '/earendel/projects':
            result = await asyncio.to_thread(controller.list_projects, user)
        elif method == 'POST' and route == '/earendel/projects/import' and set(body) == {'path'}:
            result = await asyncio.to_thread(controller.import_selected, user, window, body['path'])
        elif method == 'POST' and route == '/earendel/projects/preview' and set(body) == {'project_id'}:
            if loop.developer_runtime.ADMISSION.locked() or any(loop.turn_busy(turn) and turn.get('developer_contract') for turn in loop.ACTIVE.values()):
                raise ProjectSessionError('project_busy')
            # Serialize preview startup with admitted edits: the busy check and
            # lock acquisition have no intervening yield. A later developer job
            # stops this completed startup before touching the copied sources.
            async with loop.developer_runtime.ADMISSION:
                result = await asyncio.to_thread(controller.start_preview, user, window, body['project_id'])
        elif method == 'POST' and route == '/earendel/projects/preview/stop' and not body:
            result = await asyncio.to_thread(controller.stop_window, window, user)
        elif method == 'POST' and route == '/earendel/projects/data/inspect' and set(body) == {'project_id'}:
            result = await asyncio.to_thread(controller.inspect_selected_data, user, body['project_id'])
        elif method == 'POST' and ((route == '/earendel/projects/data/import'
                and set(body) == {'project_id', 'path', 'closed_confirmed'}) or
                (route == '/earendel/projects/data/rollback' and set(body) == {'project_id'})):
            if (loop.developer_runtime.ADMISSION.locked() or any(loop.turn_busy(turn)
                    and turn.get('developer_contract') for turn in loop.ACTIVE.values())):
                raise ProjectSessionError('project_busy')
            async with loop.developer_runtime.ADMISSION:
                if route == '/earendel/projects/data/import':
                    call = asyncio.to_thread(controller.import_selected_data, user, window,
                                             body['project_id'], body['path'], body['closed_confirmed'])
                else:
                    call = asyncio.to_thread(controller.rollback_selected_data, user, window, body['project_id'])
                operation = asyncio.create_task(call)
                try:
                    result = await asyncio.shield(operation)
                except asyncio.CancelledError as cancelled:
                    # A synchronous pointer mutation retains admission until its
                    # worker finishes, even if the native request goes away.
                    while not operation.done():
                        try:
                            await asyncio.shield(operation)
                        except asyncio.CancelledError:
                            continue
                        except Exception:
                            break
                    if operation.done() and not operation.cancelled():
                        operation.exception()
                    raise cancelled
        else:
            raise ProjectSessionError('invalid_project_request')
        code = 200
    except OwnedAPIError as error:
        code, result = 400, {'reason': str(error),
                             'detail': 'API locale non avviata. Controlla server.mjs e le dipendenze locali, poi riprova.'}
    except ProjectSessionError as error:
        code = 403 if str(error) == 'native_selection_required' else 409 if str(error) == 'project_busy' else 400
        result = {'reason': str(error),
                  'detail': 'Operazione non completata. Seleziona un progetto locale valido e riprova.'}
    except (DataError, WorkspaceError) as error:
        code = 409 if str(error) in ('data_busy', 'workspace_busy') else 400
        result = {'reason': str(error),
                  'detail': 'Operazione sui dati non completata. Seleziona un database locale chiuso e riprova.'}
    except (ValueError, OSError):
        # Closed product errors; no provider exception, absolute path or secret.
        code, result = 400, {'reason': 'project_operation_failed',
                             'detail': 'Operazione non completata. Seleziona un progetto locale valido e riprova.'}
    writer.write(loop.reply(code, json.dumps(result, ensure_ascii=False)))
    await writer.drain()

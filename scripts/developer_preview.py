"""Host-only frontend snapshot preview over retained Workspace capabilities.

This module serves admitted text, never executes a project server or accepts a
caller-selected network target. A backend capability must belong to the same
Workspace; cross-workspace authority requires a separate host session contract.
"""
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import PurePosixPath
import re
import socket
import threading
from urllib.parse import unquote, urlsplit

from developer_workspace import Workspace, WorkspaceError, _LoopbackLease


_TYPES = {'.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8',
          '.js': 'text/javascript; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8',
          '.json': 'application/json; charset=utf-8', '.txt': 'text/plain; charset=utf-8',
          '.svg': 'image/svg+xml'}
_MAX_REQUEST = 64 * 1024
_MAX_RESPONSE = 1024 * 1024
_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; "
        "object-src 'none'; frame-src 'none'; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'self'; worker-src 'none'")


def _close_connection(connection):
    try:
        connection.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    connection.close()


class PreviewError(WorkspaceError):
    """Bounded, content-free host preview failure."""


class _PreviewServer(HTTPServer):
    allow_reuse_address = False

    def server_close(self):
        # The capability owns both listening descriptors; closing its socket
        # through TCPServer would bypass the Workspace lifetime guard.
        pass


class FrontendPreview:
    def __init__(self, workspace, *, api=None):
        if type(workspace) is not Workspace:
            raise PreviewError('invalid_preview_workspace')
        self.workspace = workspace
        self.api = api
        self._lease = None
        self._server = None
        self._thread = None
        self._state_lock = threading.RLock()
        self._stop_event = threading.Event()
        self._snapshot = None
        self._rows = None
        self._fingerprint = None
        self._url = None
        self._changed = False
        self._io_lock = threading.Lock()
        self._connections = set()
        self._api_binding = None
        if api is not None:
            with workspace._lock:
                self._validate_lease(api)
                self._api_binding = self._binding(api)

    @staticmethod
    def _binding(lease):
        descriptors = [os.fstat(sock.fileno()) for sock in (lease.listener, lease._guard)]
        return (lease._token, lease.fileno(), lease._guard.fileno(), *lease._endpoint,
                *((info.st_dev, info.st_ino) for info in descriptors))

    def _validate_lease(self, lease):
        ws = self.workspace
        try:
            if (type(lease) is not _LoopbackLease or lease._workspace is not ws
                    or ws._loopback_leases.get(lease._token) is not lease or lease._revoked):
                raise PreviewError('invalid_preview_capability')
            expected = (lease._token, lease.fileno(), lease._guard.fileno(), *lease._endpoint)
            if expected not in ws._lease_snapshot():
                raise PreviewError('invalid_preview_capability')
            if lease is self.api and self._api_binding is not None and self._binding(lease) != self._api_binding:
                raise PreviewError('invalid_preview_capability')
        except (AttributeError, OSError, ValueError):
            raise PreviewError('invalid_preview_capability')
        return lease._endpoint

    @property
    def busy(self):
        with self._state_lock:
            return self._thread is not None and self._thread.is_alive()

    def start(self):
        with self._state_lock, self.workspace._lock:
            if self.busy:
                raise PreviewError('preview_busy')
            if self.workspace._running:
                raise PreviewError('workspace_busy')
            if self.api is not None:
                self._validate_lease(self.api)
            rows = self.workspace.list_files()
            snapshot = {}
            for row in rows:
                payload = self.workspace._bytes(row['path'])
                if hashlib.sha256(payload).hexdigest() != row['sha256']:
                    raise PreviewError('preview_source_changed')
                if PurePosixPath(row['path']).suffix.lower() in _TYPES:
                    snapshot[row['path']] = payload
            if 'index.html' not in snapshot:
                raise PreviewError('preview_index_missing')
            if self.workspace.list_files() != rows:
                raise PreviewError('preview_source_changed')
            fingerprint = hashlib.sha256(json.dumps(rows, sort_keys=True,
                separators=(',', ':')).encode('utf-8')).hexdigest()
            lease = self.workspace._lease_loopback_listener()
            try:
                server = _PreviewServer(('127.0.0.1', lease._endpoint[1]),
                                        self._handler(), bind_and_activate=False)
                server.socket.close()
                server.socket = lease.listener
                server.server_address = lease._endpoint
                server.timeout = 0.1
                self._snapshot, self._rows = snapshot, rows
                self._fingerprint = fingerprint
                self._url = 'http://127.0.0.1:' + str(lease._endpoint[1])
                self._changed = False
                self._stop_event.clear()
                self._server, self._lease = server, lease
                self._thread = threading.Thread(target=self._serve, name='earendel-preview', daemon=True)
                self._thread.start()
                return {'url': self._url + '/', 'source_fingerprint': fingerprint}
            except Exception:
                lease.close()
                self._server = self._lease = self._thread = None
                raise

    def _serve(self):
        try:
            while not self._stop_event.is_set():
                with self.workspace._lock:
                    self._validate_lease(self._lease)
                self._server.handle_request()
        except (OSError, ValueError, PreviewError):
            pass
        finally:
            self._stop_event.set()
            self._lease.close()

    def stop(self):
        with self._state_lock:
            self._stop_event.set()
            thread = self._thread
        with self._io_lock:
            for connection in tuple(self._connections):
                _close_connection(connection)
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=4)
            if thread.is_alive():
                raise PreviewError('preview_stop_pending')
        with self._state_lock:
            if self._lease is not None:
                self._lease.close()
            self._server = self._lease = self._thread = None
            self._snapshot = self._rows = None

    def _check_source(self):
        try:
            if self._changed or self.workspace.list_files() != self._rows:
                raise PreviewError('preview_source_changed')
        except WorkspaceError:
            self._changed = True
            raise PreviewError('preview_source_changed') from None

    def _path(self, target):
        if not isinstance(target, str) or len(target) > 2048 or not target.startswith('/'):
            raise PreviewError('invalid_preview_path')
        parsed = urlsplit(target)
        if parsed.scheme or parsed.netloc or parsed.fragment:
            raise PreviewError('invalid_preview_path')
        try:
            path = unquote(parsed.path, encoding='utf-8', errors='strict')
        except UnicodeError:
            raise PreviewError('invalid_preview_path') from None
        if '%' in path or '\\' in path or any(ord(char) < 32 or ord(char) == 127 for char in path):
            raise PreviewError('invalid_preview_path')
        relative = path[1:] if path != '/' else 'index.html'
        try:
            self.workspace._parts(relative)
        except WorkspaceError:
            raise PreviewError('invalid_preview_path') from None
        return relative, '/' + relative + ('?' + parsed.query if parsed.query else '')

    def _proxy(self, method, path, body, content_type):
        if self.api is None:
            raise PreviewError('preview_api_unavailable')
        # Hold the owner's lifetime lock through connect/read: an authorized
        # lease cannot be released and its port rebound between these steps.
        with self.workspace._lock:
            host, port = self._validate_lease(self.api)
            connection = http.client.HTTPConnection(host, port, timeout=2)
            try:
                connection.connect()
                if self._stop_event.is_set():
                    raise PreviewError('preview_api_failed')
                sock = connection.sock
                with self._io_lock:
                    self._connections.add(sock)
                expired = threading.Event()
                def expire():
                    expired.set()
                    _close_connection(sock)
                timer = threading.Timer(2, expire)
                timer.daemon = True
                timer.start()
                headers = {'Connection': 'close'}
                if content_type:
                    headers['Content-Type'] = content_type
                connection.request(method, path, body=body, headers=headers)
                response = connection.getresponse()
                payload = response.read(_MAX_RESPONSE + 1)
                if expired.is_set() or self._stop_event.is_set() or response.length not in (None, 0):
                    raise PreviewError('preview_api_failed')
                if len(payload) > _MAX_RESPONSE:
                    raise PreviewError('preview_api_response_limit')
                self._validate_lease(self.api)
                self._check_source()
                content_type = response.getheader('Content-Type', 'application/octet-stream')
                if not self._content_type(content_type):
                    raise PreviewError('preview_api_failed')
                return response.status, content_type, payload
            except (OSError, http.client.HTTPException):
                raise PreviewError('preview_api_failed') from None
            finally:
                if 'timer' in locals():
                    timer.cancel()
                    with self._io_lock:
                        self._connections.discard(sock)
                connection.close()

    @staticmethod
    def _content_type(value):
        return (isinstance(value, str) and len(value) <= 256
                and re.fullmatch(r'[A-Za-z0-9!#$&^_.+*/;= "-]+', value) is not None)

    def _handler(self):
        preview = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.0'

            def setup(self):
                self.request.settimeout(2)
                with preview._io_lock:
                    preview._connections.add(self.request)
                self._deadline = threading.Timer(3, _close_connection, args=(self.request,))
                self._deadline.daemon = True
                self._deadline.start()
                super().setup()

            def finish(self):
                try:
                    super().finish()
                finally:
                    self._deadline.cancel()
                    with preview._io_lock:
                        preview._connections.discard(self.request)

            def handle(self):
                try:
                    super().handle()
                except (OSError, ValueError):
                    self.close_connection = True

            def log_message(self, *_args):
                pass

            def send_error(self, code, message=None, explain=None):
                self._reply(code, b'preview_request_invalid')

            def _reply(self, status, payload, content_type='text/plain; charset=utf-8'):
                self.send_response(status)
                self.send_header('Content-Type', content_type)
                self.send_header('Content-Length', str(len(payload)))
                self.send_header('Content-Security-Policy', _CSP)
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Referrer-Policy', 'no-referrer')
                self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
                self.send_header('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
                self.send_header('Connection', 'close')
                self.end_headers()
                if self.command != 'HEAD':
                    self.wfile.write(payload)

            def _request(self):
                try:
                    if (self.headers.get_all('Host') != [preview._url.removeprefix('http://')]
                            or self.headers.get('Origin', preview._url) != preview._url
                            or self.headers.get('Sec-Fetch-Site') == 'cross-site'):
                        self._reply(403, b'preview_origin_denied')
                        return
                    if self.headers.get('Transfer-Encoding') is not None:
                        self._reply(400, b'preview_body_invalid')
                        return
                    lengths = self.headers.get_all('Content-Length', [])
                    if len(lengths) > 1 or (lengths and not lengths[0].isdigit()):
                        self._reply(400, b'preview_body_invalid')
                        return
                    length = int(lengths[0]) if lengths else 0
                    if length > _MAX_REQUEST:
                        self._reply(413, b'preview_body_limit')
                        return
                    content_type = self.headers.get('Content-Type')
                    if content_type is not None and not preview._content_type(content_type):
                        self._reply(400, b'preview_body_invalid')
                        return
                    relative, target = preview._path(self.path)
                    with preview.workspace._lock:
                        preview._validate_lease(preview._lease)
                        preview._check_source()
                    if relative.startswith('api/'):
                        body = self.rfile.read(length)
                        if len(body) != length:
                            self._reply(400, b'preview_body_invalid')
                            return
                        status, content_type, payload = preview._proxy(self.command, target, body,
                            self.headers.get('Content-Type'))
                        with preview.workspace._lock:
                            preview._check_source()
                            self._reply(status, payload, content_type)
                    elif self.command not in ('GET', 'HEAD'):
                        self._reply(405, b'preview_method_denied')
                    elif relative not in preview._snapshot:
                        self._reply(404, b'preview_file_not_found')
                    else:
                        with preview.workspace._lock:
                            preview._check_source()
                            self._reply(200, preview._snapshot[relative],
                                _TYPES[PurePosixPath(relative).suffix.lower()])
                except PreviewError as exc:
                    code = str(exc)
                    status = 409 if code == 'preview_source_changed' else (
                        400 if code == 'invalid_preview_path' else 502)
                    self._reply(status, code.encode('ascii'))
                except (OSError, ValueError, OverflowError):
                    # Broken clients, oversized numeric headers, invalid URL syntax.
                    self.close_connection = True

            do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _request

        return Handler

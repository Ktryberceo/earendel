"""Real owned HTTP listeners; no inference, GUI or shared service."""
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from developer_workspace import Workspace, _LoopbackLease
from developer_preview import FrontendPreview, PreviewError, _MAX_RESPONSE


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='earendel-preview-test-')
        self.addCleanup(self.temp.cleanup)
        self.workspace = Workspace(Path(self.temp.name) / 'project')
        self.addCleanup(self.workspace._release_loopback_leases)
        self.workspace.write_file('index.html', '<!doctype html><h1>Anteprima è locale</h1>')
        self.workspace.write_file('style.css', 'body { color: blue; }')
        self.workspace.write_file('app.js', 'document.title = "Local";')
        self.workspace.write_file('private.py', 'print("never served")')
        self.api_requests = []

    def start(self, api=None):
        preview = FrontendPreview(self.workspace, api=api)
        self.addCleanup(preview.stop)
        receipt = preview.start()
        return preview, receipt

    def request(self, receipt, target='/', method='GET', body=None, headers=None):
        address = urlsplit(receipt['url'])
        connection = http.client.HTTPConnection(address.hostname, address.port, timeout=4)
        self.addCleanup(connection.close)
        connection.request(method, target, body=body, headers=headers or {})
        result = connection.getresponse()
        return result.status, dict(result.getheaders()), result.read()

    def backend(self):
        lease = self.workspace._lease_loopback_listener()
        requests = self.api_requests

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                self.answer()

            def do_POST(self):
                self.answer()

            def answer(self):
                body = self.rfile.read(int(self.headers.get('Content-Length', '0')))
                requests.append({'path': self.path, 'body': body,
                                 'cookie': self.headers.get('Cookie'),
                                 'authorization': self.headers.get('Authorization')})
                payload = json.dumps({'ok': True, 'path': self.path}).encode()
                status = 422 if self.path == '/api/error' else 200
                if self.path == '/api/large':
                    payload = b'x' * (_MAX_RESPONSE + 1)
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Set-Cookie', 'not-forwarded=yes')
                self.send_header('Location', 'https://external.invalid/')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                try:
                    self.wfile.write(payload)
                except BrokenPipeError:
                    pass

        server = HTTPServer(lease._endpoint, Handler, bind_and_activate=False)
        server.socket.close()
        server.socket = lease.listener
        server.server_address = lease._endpoint
        thread = threading.Thread(target=server.serve_forever,
                                  kwargs={'poll_interval': 0.05}, daemon=True)
        thread.start()

        def cleanup():
            server.shutdown()
            thread.join(3)
            lease.close()
        self.addCleanup(cleanup)
        return lease, server, thread

    def test_static_snapshot_mime_csp_head_and_repeated_start(self):
        preview, receipt = self.start()
        self.assertTrue(preview.busy)
        self.assertEqual(len(receipt['source_fingerprint']), 64)
        for target, expected in (('/', 'text/html'), ('/style.css', 'text/css'),
                                 ('/app.js', 'text/javascript')):
            status, headers, payload = self.request(receipt, target)
            self.assertEqual(status, 200)
            self.assertTrue(headers['Content-Type'].startswith(expected))
            self.assertTrue(payload)
            self.assertIn("connect-src 'self'", headers['Content-Security-Policy'])
            self.assertIn("frame-ancestors 'none'", headers['Content-Security-Policy'])
            self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')
            self.assertEqual(headers['Cache-Control'], 'no-store')
        status, headers, payload = self.request(receipt, method='HEAD')
        self.assertEqual(status, 200)
        self.assertEqual(payload, b'')
        self.assertGreater(int(headers['Content-Length']), 0)
        self.assertEqual(self.request(receipt, '/private.py')[0], 404)
        self.assertEqual(self.request(receipt, '/', method='POST')[0], 405)
        with self.assertRaisesRegex(PreviewError, 'preview_busy'):
            preview.start()

    def test_real_api_success_error_body_and_no_credentials_forwarded(self):
        lease, _, _ = self.backend()
        _, receipt = self.start(lease)
        status, headers, payload = self.request(receipt, '/api/items?limit=2', method='POST',
            body=b'{"name":"local"}', headers={'Content-Type': 'application/json',
                                              'Cookie': 'webui-secret=x', 'Authorization': 'Bearer fixture'})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload)['path'], '/api/items?limit=2')
        self.assertEqual(self.api_requests[-1]['body'], b'{"name":"local"}')
        self.assertIsNone(self.api_requests[-1]['cookie'])
        self.assertIsNone(self.api_requests[-1]['authorization'])
        self.assertNotIn('Set-Cookie', headers)
        self.assertNotIn('Location', headers)
        self.assertEqual(self.request(receipt, '/api/error')[0], 422)
        self.assertEqual(self.request(receipt, '/api/large')[0:1], (502,))

    def test_api_is_capability_not_url_port_foreign_or_forged(self):
        foreign = Workspace(Path(self.temp.name) / 'foreign')
        self.addCleanup(foreign._release_loopback_leases)
        foreign_lease = foreign._lease_loopback_listener()
        lease = self.workspace._lease_loopback_listener()
        forged = object.__new__(_LoopbackLease)
        forged.__dict__.update(lease.__dict__)
        for bad in ('http://127.0.0.1:47321', 47321, foreign_lease, forged):
            with self.subTest(type=type(bad).__name__), self.assertRaises(PreviewError):
                FrontendPreview(self.workspace, api=bad)
        lease.close()
        with self.assertRaisesRegex(PreviewError, 'invalid_preview_capability'):
            FrontendPreview(self.workspace, api=lease)

    def test_stale_backend_port_rebound_to_canary_is_never_contacted(self):
        lease = self.workspace._lease_loopback_listener()
        _, receipt = self.start(lease)
        endpoint = lease._endpoint
        lease.close()
        canary = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(canary.close)
        canary.bind(endpoint)
        canary.listen(1)
        canary.settimeout(0.2)
        status, _, payload = self.request(receipt, '/api/items')
        self.assertEqual(status, 502)
        self.assertEqual(payload, b'invalid_preview_capability')
        with self.assertRaises(socket.timeout):
            canary.accept()

    def test_missing_backend_and_unserved_targets_do_not_touch_other_listener(self):
        _, receipt = self.start()
        self.assertEqual(self.request(receipt, '/api/items')[0], 502)
        for target in ('http://127.0.0.1:47321/api/items', '//127.0.0.1:47321/api/items',
                       '/http://127.0.0.1:47321/api/items'):
            self.assertEqual(self.request(receipt, target, headers={
                'Host': receipt['url'].removeprefix('http://').rstrip('/')})[0], 400)

    def test_traversal_encoding_secrets_and_internal_paths_denied(self):
        _, receipt = self.start()
        for target in ('/../index.html', '/%2e%2e/index.html', '/%252e%252e/index.html',
                       '/%2eenv', '/build/app', '/.earendel/history/a', '/id_rsa',
                       '/secrets.json', '/folder%2f..%2findex.html', '/%00.html',
                       '/a%5cb', '/api/../private.py', '/api/%252e%252e/', '/api/id_rsa'):
            with self.subTest(target=target):
                self.assertEqual(self.request(receipt, target)[0], 400)

    def test_host_and_origin_prevent_foreign_browser_requests(self):
        _, receipt = self.start()
        for headers in ({'Host': 'attacker.invalid'}, {'Origin': 'https://attacker.invalid'},
                        {'Origin': 'null'}, {'Sec-Fetch-Site': 'cross-site'}):
            self.assertEqual(self.request(receipt, headers=headers)[0], 403)

    def test_changed_source_refuses_snapshot_and_first_recovery_succeeds(self):
        preview, receipt = self.start()
        self.workspace.write_file('index.html', '<h1>Updated</h1>')
        self.assertEqual(self.request(receipt)[0:1], (409,))
        # Refusal is latched, even if bytes are restored before Stop.
        self.workspace.rollback_file('index.html')
        self.assertEqual(self.request(receipt)[0], 409)
        preview.stop()
        self.workspace.write_file('index.html', '<h1>First recovery</h1>')
        next_receipt = preview.start()
        status, _, payload = self.request(next_receipt)
        self.assertEqual(status, 200)
        self.assertEqual(payload, b'<h1>First recovery</h1>')
        self.assertNotEqual(next_receipt['source_fingerprint'], receipt['source_fingerprint'])

    def test_source_addition_symlink_and_unrelated_source_change_invalidate(self):
        for change in ('addition', 'symlink', 'nonfrontend'):
            with self.subTest(change=change):
                preview, receipt = self.start()
                if change == 'addition':
                    self.workspace.write_file('new.css', 'new')
                elif change == 'symlink':
                    (self.workspace.root / 'link.html').symlink_to('/etc/hosts')
                else:
                    self.workspace.write_file('private.py', 'changed')
                self.assertEqual(self.request(receipt)[0], 409)
                preview.stop()
                if change == 'symlink':
                    (self.workspace.root / 'link.html').unlink()

    def test_stop_releases_both_ports_thread_and_idempotent(self):
        preview, receipt = self.start()
        lease = preview._lease
        endpoint = lease._endpoint
        thread = preview._thread
        preview.stop()
        preview.stop()
        self.assertFalse(preview.busy)
        self.assertFalse(thread.is_alive())
        self.assertEqual(lease.listener.fileno(), -1)
        self.assertEqual(lease._guard.fileno(), -1)
        for family, host in ((socket.AF_INET, '127.0.0.1'), (socket.AF_INET6, '::1')):
            sock = socket.socket(family, socket.SOCK_STREAM)
            self.addCleanup(sock.close)
            if family == socket.AF_INET6:
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            sock.bind((host, endpoint[1]))
        with self.assertRaises(OSError):
            socket.create_connection(endpoint, timeout=0.2)

    def test_workspace_release_revokes_preview_no_open_listener(self):
        preview, _ = self.start()
        thread = preview._thread
        self.workspace._release_loopback_leases()
        thread.join(1)
        self.assertFalse(thread.is_alive())
        self.assertFalse(preview.busy)
        preview.stop()

    def test_stop_interrupts_incomplete_client_body_and_retains_backend_owner(self):
        lease, _, _ = self.backend()
        preview, receipt = self.start(lease)
        endpoint = urlsplit(receipt['url'])
        client = socket.create_connection((endpoint.hostname, endpoint.port), timeout=1)
        self.addCleanup(client.close)
        client.sendall((f'POST /api/items HTTP/1.0\r\nHost: {endpoint.netloc}\r\n'
                        'Content-Length: 100\r\n\r\n{').encode())
        deadline = time.monotonic() + 1
        while not preview._connections and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(preview._connections)
        thread = preview._thread
        started = time.monotonic()
        preview.stop()
        self.assertLess(time.monotonic() - started, 1)
        self.assertFalse(thread.is_alive())
        self.assertIn(lease._token, self.workspace._loopback_leases)
        self.assertEqual(self.api_requests, [])

    def test_request_limits_and_unknown_method_fail_with_security_headers(self):
        _, receipt = self.start()
        for kwargs, expected in (({'method': 'POST', 'headers': {'Content-Length': '65537'}}, 413),
                                  ({'method': 'POST', 'headers': {'Transfer-Encoding': 'chunked'}}, 400),
                                  ({'method': 'TRACE'}, 501)):
            status, headers, _ = self.request(receipt, **kwargs)
            self.assertEqual(status, expected)
            self.assertIn('Content-Security-Policy', headers)

    def test_partial_backend_cannot_return_truncated_success(self):
        lease = self.workspace._lease_loopback_listener()
        finished = threading.Event()

        def respond():
            client, _ = lease.listener.accept()
            try:
                client.recv(4096)
                client.sendall(b'HTTP/1.0 200 OK\r\nContent-Length: 100\r\n\r\nx')
            finally:
                client.close()
                finished.set()
        thread = threading.Thread(target=respond, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        _, receipt = self.start(lease)
        status, _, payload = self.request(receipt, '/api/items')
        self.assertEqual(status, 502)
        self.assertEqual(payload, b'preview_api_failed')
        self.assertTrue(finished.wait(1))

    def test_closed_descriptor_without_revoke_does_not_contact_rebound_port(self):
        lease = self.workspace._lease_loopback_listener()
        _, receipt = self.start(lease)
        endpoint = lease._endpoint
        lease.listener.close()
        lease._guard.close()
        canary = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(canary.close)
        canary.bind(endpoint)
        canary.listen(1)
        canary.settimeout(0.2)
        self.assertEqual(self.request(receipt, '/api/items')[0], 502)
        with self.assertRaises(socket.timeout):
            canary.accept()

    def test_dribbling_api_has_total_deadline_and_stop_cleanup(self):
        lease = self.workspace._lease_loopback_listener()
        finished = threading.Event()

        def respond():
            client, _ = lease.listener.accept()
            try:
                client.recv(4096)
                client.sendall(b'HTTP/1.0 200 OK\r\nContent-Length: 100\r\n\r\n')
                for _ in range(100):
                    client.sendall(b'x')
                    time.sleep(0.05)
            except OSError:
                pass
            finally:
                client.close()
                finished.set()
        thread = threading.Thread(target=respond, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        preview, receipt = self.start(lease)
        started = time.monotonic()
        status, _, _ = self.request(receipt, '/api/items')
        self.assertEqual(status, 502)
        self.assertLess(time.monotonic() - started, 3)
        self.assertTrue(finished.wait(1))
        preview.stop()
        self.assertEqual(preview._connections, set())

    def test_no_index_and_invalid_snapshot_do_not_allocate_leases(self):
        root = Workspace(Path(self.temp.name) / 'noindex')
        preview = FrontendPreview(root)
        with self.assertRaisesRegex(PreviewError, 'preview_index_missing'):
            preview.start()
        self.assertEqual(root._lease_snapshot(), ())
        (root.root / 'index.html').symlink_to('/etc/hosts')
        with self.assertRaises(ValueError):
            preview.start()
        self.assertEqual(root._lease_snapshot(), ())


if __name__ == '__main__':
    unittest.main()

"""Native authorization, account boundaries and imported-source lifecycle."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from developer_sessions import ProjectSessions, ProjectSessionError, handle_control

WINDOW = '11111111-1111-4111-8111-111111111111'
OTHER_WINDOW = '22222222-2222-4222-8222-222222222222'


class SessionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name).resolve()
        self.controller = ProjectSessions(self.root / 'copies', self.root / 'native-access')
        self.controller.prepare()
        self.key = (self.root / 'native-access').read_text()
        self.original = self.root / 'original'
        self.original.mkdir()
        (self.original / 'index.html').write_text('<html><title>Original</title><script src="app.mjs"></script></html>')
        (self.original / 'app.mjs').write_text('export const title = "Original";')
        (self.original / '.env').write_text('UNREAD_SECRET_FIXTURE=1')

    def tearDown(self):
        self.controller.stop_window(WINDOW)
        self.controller.stop_window(OTHER_WINDOW)
        self.temporary.cleanup()

    def test_native_authority_rejects_account_window_and_browser_only_requests(self):
        self.controller.authorize('account', WINDOW, self.key)
        for user, window, key in [('account', WINDOW, ''), ('account', WINDOW, '0' * 64),
                                   ('account', 'other-window', self.key), ('', WINDOW, self.key),
                                   (None, WINDOW, self.key)]:
            with self.subTest(user=user, window=window), self.assertRaises(ProjectSessionError):
                self.controller.authorize(user, window, key)
        mode = (self.root / 'native-access').stat().st_mode & 0o777
        self.assertEqual(mode, 0o600)
        (self.root / 'native-access').chmod(0o644)
        with self.assertRaises(ProjectSessionError):
            ProjectSessions(self.root / 'copies', self.root / 'native-access').prepare()

    def test_imported_copy_is_real_account_bound_and_originals_remain_unchanged(self):
        before = {path.name: path.read_bytes() for path in self.original.iterdir()}
        project = self.controller.import_selected('account', WINDOW, str(self.original))
        self.assertEqual((project['file_count'], project['excluded_count']), (2, 1))
        self.assertEqual(self.controller.list_projects('account')['projects'], [project])
        self.assertEqual(self.controller.list_projects('other-account'), {'projects': []})
        with self.assertRaises(ProjectSessionError):
            self.controller.start_preview('other-account', WINDOW, project['project_id'])
        workspace, metadata = self.controller._project('account', project['project_id'])
        self.assertTrue(metadata['import_receipt']['original_unchanged'])
        self.assertEqual(workspace.read_file('app.mjs'), before['app.mjs'].decode())
        self.assertFalse((workspace.root / '.env').exists())
        workspace.write_file('app.mjs', 'export const title = "Edited copy";')
        self.assertEqual({path.name: path.read_bytes() for path in self.original.iterdir()}, before)

    def test_real_preview_revoked_before_edit_and_first_preview_recovery(self):
        import urllib.request
        project = self.controller.import_selected('account', WINDOW, str(self.original))
        first = self.controller.start_preview('account', WINDOW, project['project_id'])
        self.assertIs(first['api_connected'], False)
        with urllib.request.urlopen(first['url'], timeout=2) as response:
            self.assertIn(b'<title>Original</title>', response.read())
        workspace, _ = self.controller._project('account', project['project_id'])
        self.controller.stop_project(workspace.root)
        with self.assertRaises(OSError):
            urllib.request.urlopen(first['url'], timeout=.5)
        workspace.write_file('index.html', '<html><title>Edited copy</title></html>')
        next_preview = self.controller.start_preview('account', WINDOW, project['project_id'])
        self.assertIs(next_preview['api_connected'], False)
        self.assertNotEqual(first['source_fingerprint'], next_preview['source_fingerprint'])
        with urllib.request.urlopen(next_preview['url'], timeout=2) as response:
            self.assertIn(b'<title>Edited copy</title>', response.read())
        self.assertEqual(self.controller.stop_window(WINDOW, 'different-account'), {'stopped': True})
        self.assertTrue(self.controller._previews[('account', WINDOW)][1].busy)
        self.controller.stop_window(WINDOW, 'account')
        self.assertFalse(self.controller._previews)

    def test_selected_real_node_backend_is_proxied_stopped_and_recovered(self):
        import urllib.request
        import urllib.error
        server = """let items = [];
export function handleRequest(req, res) {
  res.setHeader('Content-Type', 'application/json');
  if (req.method === 'GET' && req.url === '/api/items') {
    res.end(JSON.stringify(items)); return;
  }
  if (req.method === 'POST' && req.url === '/api/items') {
    let data = '';
    req.on('data', chunk => data += chunk);
    req.on('end', () => {
      let value;
      try { value = JSON.parse(data); } catch { value = {}; }
      if (typeof value.name !== 'string' || !value.name.trim()) {
        res.statusCode = 422; res.end(JSON.stringify({error:'name_required'})); return;
      }
      items.push({name:value.name.trim()});
      res.statusCode = 201; res.end(JSON.stringify(items.at(-1)));
    }); return;
  }
  res.statusCode = 404; res.end(JSON.stringify({error:'not_found'}));
}
"""
        (self.original / 'server.mjs').write_text(server)
        before = {path.name: path.read_bytes() for path in self.original.iterdir()}
        project = self.controller.import_selected('account', WINDOW, str(self.original))
        first = self.controller.start_preview('account', WINDOW, project['project_id'])
        self.assertIs(first['api_connected'], True)
        def get(receipt):
            with urllib.request.urlopen(receipt['url'] + 'api/items', timeout=3) as response:
                return response.status, json.loads(response.read())
        self.assertEqual(get(first), (200, []))
        request = urllib.request.Request(first['url'] + 'api/items',
            data=b'{"name":"  Locale  "}', headers={'Content-Type':'application/json'})
        with urllib.request.urlopen(request, timeout=3) as response:
            self.assertEqual((response.status, json.loads(response.read())), (201, {'name':'Locale'}))
        bad = urllib.request.Request(first['url'] + 'api/items',
            data=b'{"name":" "}', headers={'Content-Type':'application/json'})
        with self.assertRaises(urllib.error.HTTPError) as result:
            urllib.request.urlopen(bad, timeout=3)
        self.assertEqual(result.exception.code, 422)
        self.assertEqual(json.loads(result.exception.read()), {'error':'name_required'})
        result.exception.close()
        self.assertEqual(get(first), (200, [{'name':'Locale'}]))
        original_api = self.controller._previews[('account', WINDOW)][2]
        self.controller.stop_window(WINDOW, 'account')
        self.assertFalse(original_api.busy)
        with self.assertRaises(OSError):
            get(first)
        recovered = self.controller.start_preview('account', WINDOW, project['project_id'])
        self.assertEqual(get(recovered), (200, []))
        self.assertEqual({path.name:path.read_bytes() for path in self.original.iterdir()}, before)

    def test_shutdown_attempts_every_owned_api_and_retains_failed_cleanup_for_retry(self):
        (self.original / 'server.mjs').write_text(
            'export function handleRequest(req,res) { res.end("ok"); }')
        first = self.controller.import_selected('account', WINDOW, str(self.original))
        second = self.controller.import_selected('account', OTHER_WINDOW, str(self.original))
        self.controller.start_preview('account', WINDOW, first['project_id'])
        self.controller.start_preview('account', OTHER_WINDOW, second['project_id'])
        first_api = self.controller._previews[('account', WINDOW)][2]
        second_api = self.controller._previews[('account', OTHER_WINDOW)][2]
        with patch.object(first_api, 'stop', side_effect=RuntimeError('owned_stop_failure')):
            with self.assertRaisesRegex(RuntimeError,'owned_stop_failure'):
                self.controller.stop_all()
        self.assertTrue(first_api.busy)
        self.assertFalse(second_api.busy)
        self.assertEqual(list(self.controller._previews), [('account', WINDOW)])
        self.controller.stop_all()
        self.assertFalse(first_api.busy)
        self.assertFalse(self.controller._previews)

    async def test_preview_admission_serializes_actual_start_before_next_edit_stop(self):
        import threading
        project = self.controller.import_selected('account', WINDOW, str(self.original))
        admission = asyncio.Lock()
        entered, release = threading.Event(), threading.Event()
        order = []
        original_start = self.controller.start_preview
        def delayed_start(*args):
            entered.set()
            if not release.wait(3):
                raise RuntimeError('test_release_missing')
            receipt = original_start(*args)
            order.append('preview_started')
            return receipt
        class Writer:
            value = b''
            def write(self, value): self.value += value
            async def drain(self): pass
        async def exchange(*args, **kwargs):
            return 200, {}, b'{"id":"account"}'
        async def read_body(*args):
            return json.dumps({'project_id':project['project_id']}).encode()
        loop = types.SimpleNamespace(auth_from=lambda headers:{}, exchange=exchange,
            WINDOW_HEADER='x-earendel-window', read_body=read_body,
            developer_runtime=types.SimpleNamespace(ADMISSION=admission), ACTIVE={},
            turn_busy=lambda turn:False,
            reply=lambda code,body:json.dumps({'code':code,'body':json.loads(body)}).encode())
        writer = Writer()
        headers = {'x-earendel-window':WINDOW, 'x-earendel-native':self.key}
        async def admitted_edit():
            async with admission:
                workspace, _ = self.controller._project('account', project['project_id'])
                await asyncio.to_thread(self.controller.stop_project, workspace.root)
                workspace.write_file('index.html','<title>Next edit</title>')
                order.append('next_edit')
        with patch('developer_sessions.sessions', return_value=self.controller), patch.object(
                self.controller,'start_preview',side_effect=delayed_start):
            control = asyncio.create_task(handle_control(loop,None,writer,'POST',
                '/earendel/projects/preview',headers,b''))
            edit = None
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait,1))
                self.assertTrue(admission.locked())
                edit = asyncio.create_task(admitted_edit())
                await asyncio.sleep(.02)
                self.assertEqual(order,[])
            finally:
                release.set()
                await control
                if edit is not None: await edit
        self.assertEqual(json.loads(writer.value)['code'],200)
        self.assertEqual(order,['preview_started','next_edit'])
        self.assertFalse(self.controller._previews)

    async def test_actual_control_route_rejects_missing_native_key_before_folder_read(self):
        class Writer:
            value = b''
            def write(self, value): self.value += value
            async def drain(self): pass
        calls = []
        async def exchange(*args, **kwargs):
            return 200, {}, b'{"id":"account"}'
        async def read_body(*args):
            calls.append('read_body')
            return json.dumps({'path': str(self.original)}).encode()
        loop = types.SimpleNamespace(auth_from=lambda headers: {}, exchange=exchange,
            WINDOW_HEADER='x-earendel-window', read_body=read_body,
            reply=lambda code, body: json.dumps({'code': code, 'body': json.loads(body)}).encode())
        writer = Writer()
        with patch('developer_sessions.sessions', return_value=self.controller):
            await handle_control(loop, None, writer, 'POST', '/earendel/projects/import',
                                 {'x-earendel-window': WINDOW}, b'')
        result = json.loads(writer.value)
        self.assertGreaterEqual(result['code'], 400)
        self.assertEqual(calls, [])
        self.assertEqual(self.controller.list_projects('account'), {'projects': []})
        self.assertNotIn(str(self.original), writer.value.decode())
        self.assertNotIn(self.key, writer.value.decode())

    async def test_authorized_import_uses_same_copy_and_oversized_body_is_rejected_before_read(self):
        class Writer:
            value = b''
            def write(self, value): self.value += value
            async def drain(self): pass
        async def exchange(*args, **kwargs):
            return 200, {}, b'{"id":"account"}'
        calls = []
        async def read_body(*args):
            calls.append('read')
            return json.dumps({'path': str(self.original)}).encode()
        loop = types.SimpleNamespace(auth_from=lambda headers: {}, exchange=exchange,
            WINDOW_HEADER='x-earendel-window', read_body=read_body,
            reply=lambda code, body: json.dumps({'code': code, 'body': json.loads(body)}).encode())
        headers = {'x-earendel-window': WINDOW, 'x-earendel-native': self.key}
        with patch('developer_sessions.sessions', return_value=self.controller):
            writer = Writer()
            await handle_control(loop, None, writer, 'POST', '/earendel/projects/import', headers, b'')
            result = json.loads(writer.value)
            self.assertEqual(result['code'], 200)
            self.assertEqual(self.controller.list_projects('account')['projects'], [result['body']])
            writer = Writer()
            await handle_control(loop, None, writer, 'POST', '/earendel/projects/import',
                                 {**headers, 'content-length': '8193'}, b'')
            self.assertEqual(json.loads(writer.value)['code'], 400)
            self.assertEqual(calls, ['read'])


if __name__ == '__main__':
    unittest.main()

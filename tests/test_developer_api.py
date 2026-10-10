"""Actual sandboxed Node/API listeners; synthetic owned fixtures only."""
import asyncio
import http.client
import json
import os
from pathlib import Path
import platform
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from developer_api import OwnedAPI, OwnedAPIError
from developer_workspace import Workspace, WorkspaceError
from developer_preview import FrontendPreview


@unittest.skipUnless(platform.system() == 'Darwin', 'real macOS sandbox required')
class APITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='earendel-api-test-')
        self.addCleanup(self.temp.cleanup)
        self.ws = Workspace(Path(self.temp.name).resolve() / 'project')
        if not self.ws._tools['node'] or not self.ws._tools['sandbox-exec']:
            self.skipTest('installed Node and sandbox required')
        self.api = OwnedAPI(self.ws)
        self.addCleanup(self.api.stop)
        self.addCleanup(self.ws._release_loopback_leases)
        self.ws.write_file('index.html', '<h1>Frontend</h1>')
        self.ws.write_file('server.mjs', '''export async function handleRequest(req,res) {
          let text=''; for await(const chunk of req) text+=chunk;
          res.writeHead(req.url==='/api/error'?422:200,{'content-type':'application/json'});
          res.end(JSON.stringify({path:req.url,body:text,method:req.method}));
        }''')

    def request(self, lease, path='/api/test', method='GET', body=None):
        conn = http.client.HTTPConnection(*lease._endpoint, timeout=4)
        try:
            conn.request(method, path, body=body)
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    def wait_stopped(self):
        deadline=time.monotonic()+4
        while self.api.busy and time.monotonic()<deadline: time.sleep(.05)
        self.assertFalse(self.api.busy)

    def assert_cleanup(self, pid):
        self.assertFalse(self.ws._api_sessions)
        self.assertEqual(list((self.ws.root/'.earendel-tmp').iterdir()), [])
        self.assertEqual(list((self.ws.root/'.earendel').glob('policy-*')), [])
        with self.assertRaises(ProcessLookupError): os.kill(pid,0)
        with self.assertRaises(ProcessLookupError): os.killpg(pid,0)

    def test_real_http_error_and_paired_preview_stop_recovery(self):
        lease = self.api.start()
        pid=self.api._process.pid
        self.assertEqual(self.request(lease)[0],200)
        status,body=self.request(lease,'/api/error','POST','hello')
        self.assertEqual(status,422)
        self.assertEqual(json.loads(body)['body'],'hello')
        self.assertEqual(self.request(lease,'/unrelated')[0],404)
        preview=FrontendPreview(self.ws,api=lease)
        self.addCleanup(preview.stop)
        receipt=preview.start()
        port=int(receipt['url'].split(':')[2].strip('/'))
        conn=http.client.HTTPConnection('127.0.0.1',port,timeout=4)
        conn.request('GET','/api/test');r=conn.getresponse()
        self.assertEqual(r.status,200); self.assertEqual(json.loads(r.read())['path'],'/api/test');conn.close()
        with self.assertRaisesRegex(WorkspaceError,'workspace_busy'): self.ws.write_file('new.txt','x')
        self.assertEqual(asyncio.run(self.ws.run('node_check','server.mjs'))['reason'],'workspace_busy')
        preview.stop();self.api.stop();self.assert_cleanup(pid)
        self.ws.write_file('new.txt','changed')
        recovered=self.api.start();self.assertEqual(self.request(recovered)[0],200)
        pid=self.api._process.pid;self.api.stop();self.assert_cleanup(pid)

    def test_source_change_revokes_process_without_touching_other_lease(self):
        lease=self.api.start();pid=self.api._process.pid
        other=self.ws._lease_loopback_listener()
        (self.ws.root/'server.mjs').write_text('export function handleRequest(req,res){res.end("changed")}')
        self.wait_stopped();self.assert_cleanup(pid)
        self.assertFalse(other._revoked)
        self.assertGreaterEqual(other.fileno(),0)
        self.assertTrue(lease._revoked)
        other.close()
        self.assertEqual(self.request(self.api.start())[1],b'changed')

    def test_identical_bytes_replaced_inode_revokes_source_identity(self):
        self.api.start();pid=self.api._process.pid
        original=self.ws.root/'server.mjs'
        temporary=self.ws.root/'.earendel-tmp'/'replacement'
        temporary.write_bytes(original.read_bytes())
        os.replace(temporary,original)
        self.wait_stopped();self.assert_cleanup(pid)
        self.assertEqual(self.api._reason,'api_source_changed')

    def test_capability_close_and_workspace_release_stop_actual_child(self):
        lease=self.api.start();pid=self.api._process.pid
        lease.close();self.wait_stopped();self.assert_cleanup(pid)
        self.api.start();pid=self.api._process.pid
        self.ws._release_loopback_leases();self.wait_stopped();self.assert_cleanup(pid)

    def test_allocation_failure_cleanup_and_first_recovery(self):
        for target in ['developer_api.os.pipe','developer_api.os.set_blocking',
                       'developer_api.threading.Thread.start']:
            with self.subTest(target=target):
                with patch(target,side_effect=OSError('owned injected failure')):
                    with self.assertRaisesRegex(OwnedAPIError,'api_allocation_failed'): self.api.start()
                self.api.stop()
                self.assertFalse(self.api.busy)
                self.assertFalse(self.ws._api_sessions)
                self.assertFalse(self.ws._loopback_leases)
                self.assertIsNone(self.api._ready_reader)
                self.assertIsNone(self.api._ready_writer)
                self.assertEqual(list((self.ws.root/'.earendel-tmp').iterdir()),[])
                self.assertEqual(self.request(self.api.start())[0],200)
                self.api.stop()

    def test_spawn_callback_failure_kills_and_reaps_actual_noisy_process(self):
        for exception in [OSError, RuntimeError]:
            private=self.ws.root/'.earendel-tmp'/('callback-'+exception.__name__);private.mkdir()
            self.addCleanup(__import__('shutil').rmtree,private)
            with self.subTest(exception=exception):
                pids=[]
                def failed(process):
                    pids.append(process.pid)
                    time.sleep(.15)  # child can fill its stdout before callback failure
                    raise exception('owned callback failure')
                async def execute():
                    return await asyncio.wait_for(self.ws._execute([
                        self.ws._tools['python'],'-I','-B','-c',
                        'import sys,time;sys.stdout.write("x"*1000000);sys.stdout.flush();time.sleep(30)'],
                        self.ws._policy(private),private,40,_on_spawn=failed),timeout=4)
                if exception is OSError:
                    self.assertEqual(asyncio.run(execute())['reason'],'process_unavailable')
                else:
                    with self.assertRaises(RuntimeError):asyncio.run(execute())
                self.assertEqual(len(pids),1)
                with self.assertRaises(ProcessLookupError):os.kill(pids[0],0)
                with self.assertRaises(ProcessLookupError):os.killpg(pids[0],0)
                self.assertEqual(list((self.ws.root/'.earendel').glob('policy-*')),[])

    def test_startup_errors_cleanup_and_first_success(self):
        self.ws.write_file('server.mjs','export const something = 1;')
        with self.assertRaisesRegex(OwnedAPIError,'api_'): self.api.start()
        self.assertFalse(self.api.busy)
        self.assertEqual(list((self.ws.root/'.earendel-tmp').iterdir()),[])
        self.ws.write_file('server.mjs','import missing from "definitely-uninstalled-dependency";')
        with self.assertRaisesRegex(OwnedAPIError,'api_'): self.api.start()
        self.ws.write_file('server.mjs','export function handleRequest(req,res){res.end("recovered")}')
        self.assertEqual(self.request(self.api.start())[1],b'recovered')

    def test_missing_node_and_entry_reported_before_launch(self):
        with patch.dict(self.ws._tools,{'node':None}):
            with self.assertRaisesRegex(OwnedAPIError,'missing_node'): self.api.start()
        (self.ws.root/'server.mjs').unlink()
        with self.assertRaisesRegex(OwnedAPIError,'api_entry_missing'): self.api.start()
        self.assertIsNone(self.api._process)

    def test_real_confinement_canaries_read_write_fork_network(self):
        outside=Path(self.temp.name).resolve()/'canary.txt';outside.write_text('owned')
        listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen()
        self.addCleanup(listener.close)
        internal=self.ws.root/'.earendel'/'private-test';internal.write_text('host only')
        code='''import fs from 'node:fs';import net from 'node:net';import {spawnSync} from 'node:child_process';
        export async function handleRequest(req,res){
          const result={};
          for(const [label,path,write] of %s){
            try{write?fs.writeFileSync(path,'bad'):fs.readFileSync(path);result[label]=false;}
            catch(e){result[label]=['EPERM','EACCES'].includes(e.code);}
          }
          const child=spawnSync(process.execPath,['-e','process.exit(0)']);result.fork=!!child.error;
          for(const [label,host,port] of %s){
            result[label]=await new Promise(resolve=>{const s=net.connect({host,port});
              s.setTimeout(500,()=>{s.destroy();resolve(false)});
              s.on('error',e=>resolve(['EPERM','EACCES'].includes(e.code)));
              s.on('connect',()=>{s.destroy();resolve(false)});});
          }
          res.end(JSON.stringify(result));
        }'''%(json.dumps([['read',str(outside),False],['write',str(outside),True],
                          ['internal',str(internal),False],['source_write',str(self.ws.root/'index.html'),True]]),
               json.dumps([['unrelated','127.0.0.1',listener.getsockname()[1]],['external','1.1.1.1',443]]))
        self.ws.write_file('server.mjs',code)
        result=json.loads(self.request(self.api.start())[1])
        self.assertEqual(result,{name:True for name in ['read','write','internal','source_write','fork','unrelated','external']})
        self.assertEqual(outside.read_text(),'owned')
        self.assertEqual(internal.read_text(),'host only')
        self.assertEqual(self.ws.read_file('index.html'),'<h1>Frontend</h1>')

    def test_response_and_request_limits_and_hung_handler_recovery(self):
        self.ws.write_file('server.mjs','''export async function handleRequest(req,res){
          if(req.url==='/api/large')res.end('x'.repeat(1048577));
          else if(req.url==='/api/hang')await new Promise(()=>{});
          else res.end('ok');
        }''')
        lease=self.api.start()
        self.assertEqual(self.request(lease,method='POST',body='x'*65537)[0],413)
        with self.assertRaises((http.client.HTTPException,OSError)):self.request(lease,'/api/large')
        started=time.monotonic()
        with self.assertRaises((http.client.HTTPException,OSError)):self.request(lease,'/api/hang')
        self.assertLess(time.monotonic()-started,3)
        self.assertEqual(self.request(lease)[1],b'ok')

    def test_stop_during_actual_startup_and_first_recovery(self):
        self.ws.write_file('server.mjs','await new Promise(()=>{});export function handleRequest(){}')
        failures=[]
        def start():
            try:self.api.start()
            except OwnedAPIError as exc:failures.append(str(exc))
        starter=threading.Thread(target=start)
        starter.start()
        deadline=time.monotonic()+4
        while self.api._process is None and time.monotonic()<deadline:time.sleep(.02)
        self.assertIsNotNone(self.api._process)
        pid=self.api._process.pid
        self.api.stop();starter.join(timeout=3)
        self.assertFalse(starter.is_alive());self.assertTrue(failures)
        self.assert_cleanup(pid)
        self.ws.write_file('server.mjs','export function handleRequest(req,res){res.end("recovery")}')
        self.assertEqual(self.request(self.api.start())[1],b'recovery')

    def test_startup_and_total_lifetime_are_bounded(self):
        self.ws.write_file('server.mjs','await new Promise(()=>{});export function handleRequest(){}')
        with patch('developer_api._STARTUP_SECONDS',.5):
            with self.assertRaisesRegex(OwnedAPIError,'api_startup_'): self.api.start()
        self.assertFalse(self.api.busy)
        self.ws.write_file('server.mjs','export function handleRequest(req,res){res.end("ok")}')
        with patch('developer_api._LIFETIME_SECONDS',.5):
            self.api.start();pid=self.api._process.pid;self.wait_stopped();self.assert_cleanup(pid)
        self.assertEqual(self.api._reason,'api_lifetime_expired')


if __name__=='__main__':unittest.main()

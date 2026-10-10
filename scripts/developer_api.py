"""Host-owned, bounded Node API execution over a retained Workspace listener.

Only an admitted server.mjs exporting handleRequest(req,res) is executed. The
application owns endpoint logic; this immutable runner owns socket/lifetime and
sandbox limits. No model argv, network target, dependency installation or port.
"""
import asyncio
import hashlib
import http.client
import json
import os
from pathlib import Path
import platform
import select
import shutil
import stat
import threading
import time
import uuid

from developer_workspace import Workspace, WorkspaceError, _quote

_STARTUP_SECONDS = 10
_LIFETIME_SECONDS = 300
_RUNNER = r'''
import http from 'node:http';
import fs from 'node:fs';
import {pathToFileURL} from 'node:url';
const [fd, source, ready, nonce] = process.argv.slice(1);
// Entrypoint arguments describe host capabilities, not application configuration.
process.argv = [process.execPath, source];
const module = await import(pathToFileURL(source).href);
if (typeof module.handleRequest !== 'function') process.exit(65);
const server = http.createServer(async (req,res) => {
  if(req.method==='GET' && req.url==='/_earendel/ready/'+nonce){
    res.writeHead(200,{'content-type':'text/plain','content-length':String(nonce.length)});
    res.end(nonce);return;
  }
  if (!req.url.startsWith('/api/') || req.url.includes('\\')) {
    res.writeHead(404); res.end(); return;
  }
  let input=0, output=0;
  const timer=setTimeout(() => { req.destroy(); res.destroy(); },2000);
  timer.unref(); res.once('close',()=>clearTimeout(timer));
  req.on('data', chunk => { input+=chunk.length; if(input>65536) req.destroy(); });
  const length=req.headers['content-length'];
  if(length && (!/^\d+$/.test(length) || Number(length)>65536)) {
    res.writeHead(413);res.end();return;
  }
  const write=res.write.bind(res), end=res.end.bind(res);
  const size=(chunk,encoding)=>chunk==null?0:Buffer.isBuffer(chunk)?chunk.length:Buffer.byteLength(String(chunk),encoding);
  res.write=(chunk,encoding,callback)=> {
    output+=size(chunk,encoding); if(output>1048576){res.destroy();return false;}
    return write(chunk,encoding,callback);
  };
  res.end=(chunk,encoding,callback)=> {
    output+=size(chunk,encoding); if(output>1048576){res.destroy();return res;}
    return end(chunk,encoding,callback);
  };
  try { await module.handleRequest(req,res); }
  catch { if(!res.headersSent){res.writeHead(500);res.end();}else res.destroy(); }
});
server.requestTimeout=2000;server.headersTimeout=2000;server.keepAliveTimeout=1;
server.maxHeadersCount=64;server.maxConnections=8;
server.listen({fd:Number(fd)},()=>{fs.writeSync(Number(ready),'READY\n');fs.closeSync(Number(ready));});
'''


class OwnedAPIError(WorkspaceError):
    """Closed host API failure; never forwards source paths/provider details."""


class OwnedAPI:
    def __init__(self, workspace):
        if type(workspace) is not Workspace:
            raise OwnedAPIError('invalid_api_workspace')
        self.workspace = workspace
        self._lock = threading.RLock()
        self._thread = None
        self._loop = self._cancel = None
        self._stop = threading.Event()
        self._finished = threading.Event()
        self._ready_reader = self._ready_writer = None
        self._lease = self._private = None
        self._rows = self._identities = None
        self._process = None
        self._reason = None
        self.result = None
        self.source_fingerprint = None
        self._readiness_nonce = None

    @property
    def busy(self):
        return self._thread is not None and self._thread.is_alive()

    @property
    def lease(self):
        if (not self.busy or self._lease is None or self._lease._revoked
                or self._process is None or self._process.returncode is not None):
            raise OwnedAPIError('api_not_running')
        return self._lease

    def _cancel_run(self):
        self._stop.set()
        if self._loop is not None and self._cancel is not None:
            try:
                self._loop.call_soon_threadsafe(self._cancel.set)
            except RuntimeError:
                pass

    def _source_identities(self):
        result = []
        for row in self._rows:
            with self.workspace._parent(row['path']) as (parent, name):
                descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
                try:
                    info = os.fstat(descriptor)
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                        raise WorkspaceError('unsafe_path')
                    result.append((row['path'], info.st_dev, info.st_ino, info.st_size,
                                   info.st_mtime_ns, info.st_ctime_ns, info.st_mode))
                finally:
                    os.close(descriptor)
        return result

    def _source_changed(self):
        try:
            return (self.workspace.list_files() != self._rows
                    or self._source_identities() != self._identities)
        except (WorkspaceError, OSError):
            return True

    def start(self):
        with self._lock, self.workspace._lock:
            if self.busy:
                raise OwnedAPIError('api_busy')
            ws = self.workspace
            if ws._running or ws._api_sessions:
                raise OwnedAPIError('workspace_busy')
            if platform.system() != 'Darwin' or not ws._tools['sandbox-exec']:
                raise OwnedAPIError('sandbox_unavailable')
            if not ws._tools['node']:
                raise OwnedAPIError('missing_node')
            self._rows = ws.list_files()
            if not any(row['path'] == 'server.mjs' for row in self._rows):
                raise OwnedAPIError('api_entry_missing')
            self._identities = self._source_identities()
            self._process = None
            self._readiness_nonce = uuid.uuid4().hex
            self._lease = self._private = None
            self.source_fingerprint = hashlib.sha256(json.dumps(self._rows, sort_keys=True,
                separators=(',', ':')).encode()).hexdigest()
            try:
                self._private = ws.root / '.earendel-tmp' / ('api-' + uuid.uuid4().hex)
                ws._mkdir(self._private.relative_to(ws.root).as_posix())
                self._lease = ws._lease_loopback_listener()
                ws._api_sessions[self._lease._token] = self._cancel_run
                self._ready_reader, self._ready_writer = os.pipe()
                os.set_blocking(self._ready_reader, False)
                self._stop.clear(); self._finished.clear()
                self._reason = self.result = None
                self._thread = threading.Thread(target=self._run, name='earendel-owned-api', daemon=True)
                self._thread.start()
            except BaseException:
                self._thread = None
                self._rollback_allocation()
                raise OwnedAPIError('api_allocation_failed') from None
        deadline = time.monotonic() + _STARTUP_SECONDS
        payload = b''
        try:
            while time.monotonic() < deadline and not self._finished.is_set():
                readable, _, _ = select.select([self._ready_reader], [], [], .05)
                if readable:
                    chunk = os.read(self._ready_reader, 32)
                    payload += chunk
                    if payload == b'READY\n':
                        connection = http.client.HTTPConnection(*self._lease._endpoint,
                            timeout=min(1, max(.01, deadline-time.monotonic())))
                        try:
                            connection.request('GET','/_earendel/ready/'+self._readiness_nonce)
                            response = connection.getresponse()
                            if response.status != 200 or response.read(33) != self._readiness_nonce.encode():
                                raise OwnedAPIError('api_startup_failed')
                        except (OSError, http.client.HTTPException):
                            raise OwnedAPIError('api_startup_failed') from None
                        finally:
                            connection.close()
                        with ws._lock:
                            if self._source_changed() or self._stop.is_set():
                                raise OwnedAPIError('api_source_changed')
                        return self.lease
                    if not chunk or len(payload) > 32:
                        break
            reason = self._reason or ('api_startup_failed' if self._finished.is_set() else 'api_startup_timeout')
            raise OwnedAPIError(reason)
        except BaseException:
            self.stop()
            raise
        finally:
            if self._ready_reader is not None:
                os.close(self._ready_reader)
                self._ready_reader = None

    def _rollback_allocation(self):
        # Called only before Thread.start succeeds: there is no child to reap.
        ws = self.workspace
        for name in ('_ready_reader', '_ready_writer'):
            descriptor = getattr(self, name)
            if descriptor is not None:
                os.close(descriptor)
                setattr(self, name, None)
        if self._lease is not None:
            lease = self._lease
            lease._revoked = True
            lease.listener.close(); lease._guard.close()
            ws._api_sessions.pop(lease._token, None)
            ws._loopback_leases.pop(lease._token, None)
            ws._probe_cache.clear()
            self._lease = None
        if self._private is not None:
            shutil.rmtree(self._private, ignore_errors=True)
            self._private = None

    def _run(self):
        try:
            asyncio.run(self._serve())
        except Exception:
            self._reason = self._reason or 'api_execution_failed'
        finally:
            ws = self.workspace
            with ws._lock:
                if self._lease is not None:
                    lease = self._lease
                    lease._revoked = True
                    lease.listener.close(); lease._guard.close()
                    ws._api_sessions.pop(lease._token, None)
                    ws._loopback_leases.pop(lease._token, None)
                    ws._probe_cache.clear()
            if self._ready_writer is not None:
                os.close(self._ready_writer)
                self._ready_writer = None
            if self._private is not None:
                shutil.rmtree(self._private, ignore_errors=True)
            self._loop = self._cancel = None
            self._finished.set()

    async def _serve(self):
        ws = self.workspace
        self._loop = asyncio.get_running_loop()
        self._cancel = asyncio.Event()
        if self._stop.is_set():
            self._cancel.set()
        # Existing real canaries verify outside-file/external/fork denial.
        if not await ws._probe(self._private, True, False):
            self._reason = 'sandbox_probe_failed'
            return
        if self._stop.is_set():
            return
        policy = ws._policy(self._private, True, False)
        # Runtime sources and host receipts stay read-only/inaccessible. Private
        # HOME/TMP writes remain available without granting other project data.
        policy += '\n(deny file-write* (subpath ' + _quote(ws.root) + '))'
        policy += '\n(allow file-write* (subpath ' + _quote(self._private) + '))'
        policy += '\n(deny file-read* (subpath ' + _quote(ws.root / '.earendel') + '))'
        policy += '\n(deny file-read* (subpath ' + _quote(ws.root / 'build') + '))'
        policy += '\n(deny file-read* (subpath ' + _quote(ws.root / '.earendel-tmp') + '))'
        policy += '\n(allow file-read* (subpath ' + _quote(self._private) + '))'
        async def monitor():
            while not self._cancel.is_set():
                await asyncio.sleep(.1)
                with ws._lock:
                    changed = self._source_changed()
                    revoked = self._lease._revoked
                if changed or revoked:
                    self._reason = 'api_source_changed' if changed else 'api_capability_revoked'
                    self._cancel.set()
        monitor_task = asyncio.create_task(monitor())
        def spawned(process):
            self._process = process
            os.close(self._ready_writer)
            self._ready_writer = None
        try:
            # Pass retained listener directly. The host never relinquishes or
            # rebinds its paired IPv4/IPv6 reservation while the child runs.
            writer = self._ready_writer
            self.result = await ws._execute([ws._tools['node'], '--input-type=module', '-e', _RUNNER,
                '--', str(self._lease.fileno()), str(ws.root / 'server.mjs'), str(writer), self._readiness_nonce],
                policy, self._private, _LIFETIME_SECONDS, self._cancel,
                _inherited_fds=(self._lease.fileno(), writer), _on_spawn=spawned)
            if not self._stop.is_set() and not self._reason:
                self._reason = 'api_lifetime_expired' if self.result['timed_out'] else 'api_process_exited'
        finally:
            monitor_task.cancel()
            await asyncio.gather(monitor_task, return_exceptions=True)

    def stop(self):
        with self._lock:
            self._cancel_run()
            thread = self._thread
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=12)
                if thread.is_alive():
                    raise OwnedAPIError('api_stop_pending')
            # _execute has killed and reaped the actual process group before
            # _run releases its capability and private policy/temp files.
            if self._process is not None and self._process.returncode is None:
                raise OwnedAPIError('api_stop_pending')
            self._thread = None

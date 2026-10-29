"""Differential of the owned API: scripted Node programs under the Python `OwnedAPI` (Python
Workspace) and under the Rust one (earendel-preview-helper), one after the other.

Compared per scenario: what `start()` returns or raises, the raw bytes of each HTTP exchange
with the running server (`Date` and ports normalized), the end `_reason`, and `result`
(`ok`, `exit_code`, `timed_out`, `cancelled`, `reason`, stdout and stderr with the workspace
root normalized). Scenarios cover startup timeout, a runner that never becomes ready, a module
without `handleRequest`, syntax and import errors, the lifetime timeout, a process that exits,
request and response size bounds, a hung handler, errors in handlers, output capture, a source
change and a closed capability. Where Python itself races (a runner that dies before READY ends
`api_startup_failed` or `api_startup_timeout` depending on which thread wins), only the
`api_startup_` prefix is compared and the exact reasons are printed; after a closed capability
the end reason is `None` or `api_capability_revoked` in both (the monitor races the cancel).

    EARENDEL_PREVIEW_HELPER=<target>/release/earendel-preview-helper \\
        python3 -B tests/rust_port/preview/api_diff.py [--rounds N]
"""
import argparse
import json
import os
from pathlib import Path
import re
import socket
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rust_preview  # noqa: E402
from rust_preview import RustOwnedAPI, RustPreviewWorkspace, _PreviewHelper  # noqa: E402
import developer_workspace  # noqa: E402
import developer_api  # noqa: E402

ECHO = '''export async function handleRequest(req,res) {
  let text=''; for await(const chunk of req) text+=chunk;
  res.writeHead(req.url==='/api/error'?422:200,{'content-type':'application/json'});
  res.end(JSON.stringify({path:req.url,body:text,method:req.method}));
}'''
BOUNDS = '''export async function handleRequest(req,res){
  if(req.url==='/api/large')res.end('x'.repeat(1048577));
  else if(req.url==='/api/exact')res.end('y'.repeat(1048576));
  else if(req.url==='/api/stream'){for(let i=0;i<20;i++)res.write('z'.repeat(65536));res.end();}
  else if(req.url==='/api/hang')await new Promise(()=>{});
  else if(req.url==='/api/throw')throw new Error('boom');
  else if(req.url==='/api/late'){res.writeHead(200);res.write('partial');throw new Error('late');}
  else if(req.url==='/api/buffer')res.end(Buffer.from([0,255,1]));
  else res.end('ok');
}'''


def request(port, method, path, body=b'', headers=()):
    head = f'{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n'
    for name, value in headers:
        head += f'{name}: {value}\r\n'
    if body or method in ('POST', 'PUT', 'PATCH'):
        head += f'Content-Length: {len(body)}\r\n'
    raw = head.encode() + b'\r\n' + body
    data, ending = b'', 'eof'
    sock = socket.create_connection(('127.0.0.1', port), timeout=5)
    try:
        sock.sendall(raw)
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            data += chunk
    except socket.timeout:
        ending = 'timeout'
    except ConnectionResetError:
        ending = 'reset'
    except OSError as error:
        ending = 'os:' + type(error).__name__
    finally:
        sock.close()
    data = re.sub(rb'\r\nDate: [^\r]*\r\n', b'\r\nDate: DATE\r\n', data, flags=re.I)
    data = re.sub(rb'\r\ndate: [^\r]*\r\n', b'\r\ndate: DATE\r\n', data)
    # A destroyed response may end after any number of bytes: keep the head and the size.
    head, sep, rest = data.partition(b'\r\n\r\n')
    if ending == 'reset' or (len(rest) > 4096):
        data = head + sep + b'<%d body bytes>' % len(rest)
    return ending, data


SCENARIOS = [
    # name, server.mjs, startup, lifetime, requests, action after the requests
    ('echo', ECHO, 10, 300, [('GET', '/api/test', b''), ('POST', '/api/error', b'hello'), ('GET', '/unrelated', b''),
                             ('GET', '/api/a\\b', b''), ('HEAD', '/api/test', b''), ('DELETE', '/api/item/1', b''),
                             ('POST', '/api/body', 'é ☃'.encode()), ('POST', '/api/big', b'x' * 65537),
                             ('POST', '/api/edge', b'x' * 65536), ('GET', '/api/q?x=1&y=%2f', b'')], 'stop'),
    ('bounds', BOUNDS, 10, 300, [('POST', '/api/test', b'x' * 65537), ('GET', '/api/large', b''), ('GET', '/api/exact', b''),
                                 ('GET', '/api/stream', b''), ('GET', '/api/hang', b''), ('GET', '/api/throw', b''),
                                 ('GET', '/api/late', b''), ('GET', '/api/buffer', b''), ('GET', '/api/test', b'')], 'stop'),
    ('never-ready', 'await new Promise(()=>{});export function handleRequest(){}', 2, 300, [], None),
    ('no-handler', 'export const something = 1;', 10, 300, [], None),
    ('syntax-error', 'export function handleRequest(req,res) {', 10, 300, [], None),
    ('missing-import', 'import missing from "definitely-uninstalled-dependency";', 10, 300, [], None),
    ('lifetime', 'export function handleRequest(req,res){res.end("ok")}', 10, 3, [('GET', '/api/x', b'')], 'wait'),
    ('exits', 'setTimeout(()=>process.exit(3),1500);export function handleRequest(req,res){res.end("ok")}', 10, 300, [], 'wait'),
    ('noisy', 'process.stdout.write("o".repeat(100000)+"\\nEND\\n");process.stderr.write("e\\u00e9\\n");'
              'export function handleRequest(req,res){res.end("ok")}', 10, 300, [('GET', '/api/x', b'')], 'stop'),
    ('source-change', ECHO, 10, 300, [('GET', '/api/x', b'')], 'change'),
    ('capability-closed', ECHO, 10, 300, [('GET', '/api/x', b'')], 'close'),
]


def run_scenario(make_workspace, make_api, root, scenario):
    name, code, startup, lifetime, requests, action = scenario
    ws = make_workspace(root)
    ws.write_file('index.html', '<h1>Frontend</h1>')
    ws.write_file('server.mjs', code)
    api = make_api(ws)
    developer_api._STARTUP_SECONDS, developer_api._LIFETIME_SECONDS = startup, lifetime
    record = {}
    try:
        try:
            lease = api.start()
            record['start'] = 'lease'
        except developer_api.OwnedAPIError as error:
            message = str(error)
            record['start'] = 'OwnedAPIError:' + (message if not message.startswith('api_startup_') else 'api_startup_*')
            record['start_exact'] = message
            lease = None
        if lease is not None:
            port = lease._endpoint[1]
            record['exchanges'] = [request(port, *item) for item in requests]
            if action == 'change':
                (ws.root / 'server.mjs').write_text('export function handleRequest(req,res){res.end("changed")}')
            elif action == 'close':
                lease.close()
            if action in ('wait', 'change', 'close'):
                deadline = time.monotonic() + 20
                while api.busy and time.monotonic() < deadline:
                    time.sleep(0.05)
                record['busy_after_wait'] = api.busy
        try:
            api.stop()
            record['stop'] = 'ok'
        except developer_api.OwnedAPIError as error:
            record['stop'] = 'OwnedAPIError:' + str(error)
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                try:
                    api.stop()
                    break
                except developer_api.OwnedAPIError:
                    time.sleep(0.2)
        record['reason'] = api._reason
        if action == 'close' and record['reason'] in (None, 'api_capability_revoked'):
            # Race in both: the monitor may observe the revoked lease in the moment between the
            # cancel and the end of the run (Python 1/12, Rust 4/12 measured).
            record['reason'] = 'None|api_capability_revoked'
        result = api.result
        if result is not None:
            result = {key: result.get(key) for key in ('ok', 'exit_code', 'timed_out', 'cancelled', 'reason', 'stdout', 'stderr')}
            for key in ('stdout', 'stderr'):
                result[key] = (result[key] or '').replace(str(ws.root), '<ROOT>')
                # Node's stack traces name its internal modules with line numbers only.
                result[key] = re.sub(r'node:internal/[\w/]+:\d+:\d+', 'node:internal', result[key])
        record['result'] = result
        record['leftovers'] = sorted(p.name for p in (ws.root / '.earendel-tmp').iterdir())
        record['policies'] = sorted(p.name for p in (ws.root / '.earendel').glob('policy-*'))
    finally:
        ws._release_loopback_leases()
    return record


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--rounds', type=int, default=1)
    parser.add_argument('--only', nargs='*')
    args = parser.parse_args()
    rust_preview._Helper._instance = _PreviewHelper()
    differences, compared = [], 0
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix='earendel-api-diff-') as temp:
        temp = Path(temp).resolve()
        for round_ in range(args.rounds):
            for scenario in SCENARIOS:
                if args.only and scenario[0] not in args.only:
                    continue
                python = run_scenario(developer_workspace.Workspace, developer_api.OwnedAPI, temp / f'p{round_}-{scenario[0]}', scenario)
                rust = run_scenario(RustPreviewWorkspace, RustOwnedAPI, temp / f'r{round_}-{scenario[0]}', scenario)
                compared += 1
                exact = (python.pop('start_exact', None), rust.pop('start_exact', None))
                same = python == rust
                print(f"{scenario[0]}: {'same' if same else 'DIFFERENT'}"
                      + (f' (startup reasons python {exact[0]}, rust {exact[1]})' if exact[0] or exact[1] else ''), flush=True)
                if not same:
                    differences.append(scenario[0])
                    for key in sorted(set(python) | set(rust)):
                        if python.get(key) != rust.get(key):
                            print(f'  {key}:\n    python {json.dumps(python.get(key), default=repr)[:600]}\n'
                                  f'    rust   {json.dumps(rust.get(key), default=repr)[:600]}')
    print(f'{compared} scenario runs, {len(differences)} different, {time.monotonic() - started:.0f} s, '
          f'Python {sys.version.split()[0]}, load {os.getloadavg()[0]:.0f}')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())

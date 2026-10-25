"""The lease security property, measured: can a sandboxed program bind a leased preview or API
port on the wildcards or on this Mac's LAN addresses?

SBPL cannot name an address (LEARNINGS 2026-10-20): the API's policy admits its leased ports on
every local address. A preview runs first (its lease is live, so the API policy names its port
too), then an owned API whose handler tries `listen({host, port, exclusive: true})` on both
ports at 0.0.0.0, [::] and every non-loopback IPv4 address. Run once over the Python
implementation and once over Rust: Python's leases hold only 127.0.0.1 and [::1] (the open gap),
Rust's also hold the wildcards and the other local addresses (security review M2, D10).

    EARENDEL_PREVIEW_HELPER=<target>/release/earendel-preview-helper \\
        python3 -B tests/rust_port/preview/lease_lan.py
"""
import http.client
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rust_preview  # noqa: E402
from rust_preview import RustFrontendPreview, RustOwnedAPI, RustPreviewWorkspace, _PreviewHelper  # noqa: E402
import developer_workspace  # noqa: E402
import developer_preview  # noqa: E402
import developer_api  # noqa: E402


def lan_addresses():
    output = subprocess.run(['/sbin/ifconfig'], capture_output=True, text=True).stdout
    found = []
    for line in output.splitlines():
        parts = line.split()
        if len(parts) > 1 and parts[0] == 'inet' and not parts[1].startswith('127.'):
            found.append(parts[1])
    return found


HANDLER = '''import net from 'node:net';
export async function handleRequest(req,res){
  const preview=Number(new URL(req.url,'http://x').searchParams.get('p')), own=req.socket.localPort, result={};
  for (const [label,port] of [['api',own],['preview',preview]]) for (const host of %s) {
    result[label+' '+host]=await new Promise(resolve=>{const s=net.createServer();s.once('error',e=>resolve(e.code));
      s.listen({host,port,exclusive:true},()=>{s.close();resolve('BOUND')});});
  }
  res.end(JSON.stringify(result));
}'''


def measure(workspace_class, preview_class, api_class, root, hosts):
    ws = workspace_class(root)
    ws.write_file('index.html', '<h1>x</h1>')
    ws.write_file('server.mjs', HANDLER % json.dumps(hosts))
    preview = preview_class(ws)
    receipt = preview.start()
    preview_port = int(receipt['url'].rsplit(':', 1)[1].strip('/'))
    api = api_class(ws)
    lease = api.start()
    try:
        connection = http.client.HTTPConnection(*lease._endpoint, timeout=10)
        connection.request('GET', '/api/bind?p=%d' % preview_port)
        result = json.loads(connection.getresponse().read())
        connection.close()
    finally:
        api.stop()
        preview.stop()
        ws._release_loopback_leases()
    return result


def main():
    rust_preview._Helper._instance = _PreviewHelper()
    hosts = ['0.0.0.0', '::'] + lan_addresses()
    with tempfile.TemporaryDirectory(prefix='earendel-lease-lan-') as temp:
        temp = Path(temp).resolve()
        python = measure(developer_workspace.Workspace, developer_preview.FrontendPreview, developer_api.OwnedAPI,
                         temp / 'python', hosts)
        rust = measure(RustPreviewWorkspace, RustFrontendPreview, RustOwnedAPI, temp / 'rust', hosts)
    print(f'{"target":28} {"python":12} rust')
    for key in python:
        print(f'{key:28} {python[key]:12} {rust.get(key)}')
    python_bound = sum(value == 'BOUND' for value in python.values())
    rust_bound = sum(value == 'BOUND' for value in rust.values())
    print(f'bound by the sandboxed program: python {python_bound}/{len(python)}, rust {rust_bound}/{len(rust)}')
    return 1 if rust_bound else 0


if __name__ == '__main__':
    sys.exit(main())

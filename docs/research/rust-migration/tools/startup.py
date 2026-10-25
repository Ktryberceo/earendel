"""Start task_loop.py on a free port with HOME in a scratch dir; time to first health reply; RSS."""
import os, socket, subprocess, sys, time, json, statistics, http.client, tempfile, threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
py, scripts, scratch, runs = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
def free():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p
BIG = b'x' * (1024 * 1024)
class Up(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *a): pass
    def do_GET(self):
        body = b'{"version":"0.11.4"}' if self.path in ('/api/version', '/small') else BIG
        self.send_response(200); self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
up_port = free(); up = ThreadingHTTPServer(('127.0.0.1', up_port), Up)
threading.Thread(target=up.serve_forever, daemon=True).start()
def rss(pid):
    return int(subprocess.check_output(['ps', '-o', 'rss=', '-p', str(pid)]).decode().strip())
def get(port, path):
    c = http.client.HTTPConnection('127.0.0.1', port, timeout=10); c.request('GET', path); r = c.getresponse(); b = r.read(); c.close(); return r.status, len(b)
starts, rss0, rss1 = [], [], []
lat = {'direct_small': [], 'proxy_small': [], 'direct_1mb': [], 'proxy_1mb': []}
for i in range(runs):
    port = free(); home = tempfile.mkdtemp(dir=scratch)
    code = (f"import sys,asyncio; sys.path.insert(0,{scripts!r}); import task_loop; "
            f"task_loop.LISTEN=('127.0.0.1',{port}); asyncio.run(task_loop.serve())")
    env = {'HOME': home, 'PATH': '/usr/bin:/bin', 'PYTHONDONTWRITEBYTECODE': '1',
           'EARENDEL_CHAT_UPSTREAM': f'http://127.0.0.1:{up_port}', 'EARENDEL_AGENT_OFF': '1', **({'PYTHONPYCACHEPREFIX': os.environ['PYC']} if os.environ.get('PYC') else {})}
    t0 = time.monotonic()
    p = subprocess.Popen([py] + ([] if os.environ.get('PYC') else ['-B']) + ['-c', code], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    while True:
        try:
            st, _ = get(port, '/earendel/task-loop')
            break
        except OSError:
            if p.poll() is not None: raise SystemExit(p.stderr.read().decode()[-2000:])
            time.sleep(0.005)
    starts.append(time.monotonic() - t0); rss0.append(rss(p.pid))
    if i == 0:
        for _ in range(3): get(port, '/small'); get(port, '/big')
        for _ in range(100):
            for name, prt, path in (('direct_small', up_port, '/small'), ('proxy_small', port, '/small'),
                                    ('direct_1mb', up_port, '/big'), ('proxy_1mb', port, '/big')):
                t = time.perf_counter(); s, n = get(prt, path); lat[name].append(time.perf_counter() - t)
                assert s == 200, (name, s)
        rss1.append(rss(p.pid))
    p.terminate(); p.wait()
def ms(v): return {'min_ms': round(min(v)*1000, 2), 'median_ms': round(statistics.median(v)*1000, 2), 'n': len(v)}
print(json.dumps({'python': py, 'start_to_health': ms(starts), 'rss_after_start_kb': {'min': min(rss0), 'median': statistics.median(rss0)},
                  'rss_after_400_requests_kb': rss1, 'latency': {k: ms(v) for k, v in lat.items()},
                  'load': os.getloadavg()}, indent=1))

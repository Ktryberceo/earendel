import sys, time, asyncio, statistics, json, os, subprocess, tempfile
sys.path.insert(0, sys.argv[1]); scratch = sys.argv[2]; N = int(sys.argv[3])
import developer_workspace as dw
def ms(v): return {'min_ms': round(min(v)*1000, 1), 'median_ms': round(statistics.median(v)*1000, 1), 'n': len(v)}
out = {}
t = time.perf_counter(); root = tempfile.mkdtemp(dir=scratch); ws = dw.Workspace(root); out['workspace_ctor'] = ms([time.perf_counter() - t])
ws.write_file('main.py', 'print("hi")\n')
async def runs():
    first = time.perf_counter(); r = await ws.run_command(['python3', '-c', 'pass']); f = time.perf_counter() - first
    assert r['ok'], r
    v = []
    for _ in range(N):
        t = time.perf_counter(); r = await ws.run_command(['python3', 'main.py']); v.append(time.perf_counter() - t); assert r['ok'] and 'hi' in r['stdout'], r
    return f, v
f, v = asyncio.run(runs()); out['run_command_first_incl_probe'] = ms([f]); out['run_command_python_print'] = ms(v)
v = []
for _ in range(N):
    t = time.perf_counter(); ws._sweep(); v.append(time.perf_counter() - t)
out['sweep'] = ms(v)
v = []
for _ in range(N):
    t = time.perf_counter(); dw._working_directories(); v.append(time.perf_counter() - t)
out['libproc_cwd_scan'] = ms(v); out['user_processes'] = len(dw._working_directories() or {})
v = []
for _ in range(N):
    t = time.perf_counter(); ws._sources(); v.append(time.perf_counter() - t)
out['sources_snapshot'] = ms(v)
# raw process costs
priv = tempfile.mkdtemp(dir=root + '/.earendel-tmp')
pol = os.path.join(scratch, 'p.sb'); open(pol, 'w').write(ws._policy(dw.Path(priv), children=True, writes='build'))
py = ws._tools['python']; env = {'PATH': '/usr/bin:/bin', 'HOME': priv}
def timeit(argv):
    v = []
    for _ in range(N):
        t = time.perf_counter(); subprocess.run(argv, env=env, cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True); v.append(time.perf_counter() - t)
    return ms(v)
out['raw_true'] = timeit(['/usr/bin/true'])
open(pol + '.min', 'w').write('(version 1)(allow default)')
out['raw_sandbox_allow_default_true'] = timeit(['/usr/bin/sandbox-exec', '-f', pol + '.min', '/usr/bin/true'])
out['raw_python_pass'] = timeit([py, '-I', '-c', 'pass'])
out['raw_sandbox_python_pass'] = timeit(['/usr/bin/sandbox-exec', '-f', pol, py, '-I', '-c', 'pass'])
out['load'] = os.getloadavg()
print(json.dumps(out, indent=1))

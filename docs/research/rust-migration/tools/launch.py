"""CPU of a real task-module launch: `python3 -B <app>/task_loop.py` as the app runs it.

The main script is compiled from source as Python does for __main__ (its own .pyc is never used);
its imports load the app's shipped bytecode. Only the port changes, so a live Earendel on 47321 is
left alone. Usage: python3 launch.py <app-python3> <app-resources> [runs]; set HOME to a scratch folder.
"""
import http.client, os, resource, socket, statistics, subprocess, sys, time

CHILD = r'''
import asyncio, sys
port, script = int(sys.argv[1]), sys.argv[2]
real = asyncio.start_server
asyncio.start_server = lambda handle, host, _port, **kw: real(handle, host, port, **kw)
sys.argv, sys.path[0] = [script], script.rsplit('/', 1)[0]
code = compile(open(script, 'rb').read(), script, 'exec')
exec(code, {'__name__': '__main__', '__file__': script, '__builtins__': __builtins__})
'''

python, resources, runs = sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 10
script = os.path.join(resources, 'task_loop.py')
env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
cpu, wall = [], []
for _ in range(runs):
    s = socket.socket(); s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]; s.close()
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    start = time.monotonic()
    child = subprocess.Popen([python, '-B', '-c', CHILD, str(port), script], env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    while True:
        try:
            c = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
            c.request('GET', '/earendel/task-loop'); c.getresponse().read(); break
        except OSError:
            time.sleep(0.002)
    wall.append(time.monotonic() - start)
    child.terminate(); child.wait()
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    cpu.append(after.ru_utime - before.ru_utime)
print('user cpu s min %.3f median %.3f max %.3f; start to first reply ms min %.0f median %.0f; n=%d; load %s'
      % (min(cpu), statistics.median(cpu), max(cpu), min(wall) * 1000, statistics.median(wall) * 1000,
         runs, tuple(round(x, 1) for x in os.getloadavg())))

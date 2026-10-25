import socket, subprocess, sys, time, statistics, http.client, json, os
exes, n = sys.argv[2:], int(sys.argv[1]); res = {e: ([], []) for e in exes}
for _ in range(n):
    for exe in exes:
        s = socket.socket(); s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]; s.close()
        t = time.monotonic(); p = subprocess.Popen([exe, str(port)], stderr=subprocess.DEVNULL)
        while True:
            try:
                c = http.client.HTTPConnection('127.0.0.1', port, timeout=5); c.request('GET', '/earendel/task-loop'); c.getresponse().read(); break
            except OSError: time.sleep(0.002)
        res[exe][0].append(time.monotonic() - t)
        time.sleep(0.3)
        res[exe][1].append(int(subprocess.check_output(['ps','-o','rss=','-p',str(p.pid)]))); p.kill(); p.wait()
for e,(st,rs) in res.items():
    print(os.path.basename(e), 'start_to_health ms min %.0f median %.0f; rss KB min %d median %d' % (min(st)*1000, statistics.median(st)*1000, min(rs), statistics.median(rs)))
print('load', os.getloadavg())

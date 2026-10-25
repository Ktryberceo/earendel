import time, sys, os, asyncio, json, socket
t0 = time.perf_counter()
sys.path.insert(0, sys.argv[1])
import task_loop
t1 = time.perf_counter()
s = socket.socket(); s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]; s.close()
task_loop.LISTEN = ('127.0.0.1', port)
async def main():
    task = asyncio.create_task(task_loop.serve())
    while True:
        try:
            r, w = await asyncio.open_connection('127.0.0.1', port); break
        except OSError:
            await asyncio.sleep(0.002)
    t2 = time.perf_counter()
    w.write(b'GET /earendel/task-loop HTTP/1.1\r\nHost: x\r\n\r\n'); await w.drain(); await r.read(); t3 = time.perf_counter()
    task.cancel()
    return t2, t3
t2, t3 = asyncio.run(main())
print(json.dumps({'import_s': round(t1-t0,3), 'serve_to_listen_s': round(t2-t1,3), 'first_health_s': round(t3-t2,3)}))

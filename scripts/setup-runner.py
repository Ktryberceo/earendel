"""Own setup, stream progress and export diagnostics automatically on failure."""
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from setup_diagnostics import Diagnostics, redact


def emit(prefix, body):
    try: print(prefix + ' ' + json.dumps(body, ensure_ascii=False), flush=True)
    except BrokenPipeError: pass


def main():
    parent, stopping = os.getppid(), False
    diagnostics = Diagnostics(os.environ.get("EARENDEL_DIAGNOSTIC_ROOT"))
    def stop(*_):
        nonlocal stopping
        stopping = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    emit('EARENDEL_SESSION', {'run_id': diagnostics.run_id, 'path': str(diagnostics.directory)})
    diagnostics.event({'kind': 'start', 'stage': 'check', 'phase': 'starting'})
    code = 1
    child = None
    try:
        child = subprocess.Popen(['/bin/bash', *sys.argv[1:]], start_new_session=True,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        selector = selectors.DefaultSelector()
        selector.register(child.stdout, selectors.EVENT_READ)
        pending, tick = b'', 0.0
        def line_received(raw):
            line = redact(raw.decode('utf-8', errors='replace').strip())
            if not line: return
            if line.startswith('EARENDEL_STAGE\t'):
                _, stage, message = line.split('\t', 2)
                body = diagnostics.event({'stage': stage, 'phase': 'active', 'message': message, 'detail': ''})
                emit('EARENDEL_SETUP', body)
            elif line.startswith('EARENDEL_FAILURE\t'):
                body = diagnostics.event({'stage': diagnostics.stage, 'phase': 'error',
                    'message': line.split('\t', 1)[1], 'detail': ''})
                emit('EARENDEL_SETUP', body)
            elif line.startswith(('EARENDEL_MODEL ', 'EARENDEL_SETUP ')):
                prefix, data = line.split(' ', 1)
                try:
                    body = json.loads(data)
                    if not isinstance(body, dict): raise ValueError('Progress event must be an object')
                    body.setdefault('stage', 'models')
                    body = diagnostics.event(body)
                    emit('EARENDEL_SETUP', body)
                except ValueError:
                    diagnostics.event({'kind': 'output', 'text': line})
            else:
                diagnostics.event({'kind': 'output', 'text': line})
                emit('EARENDEL_DETAIL', {'text': line})
        while selector.get_map():
            if stopping or os.getppid() != parent:
                try: os.killpg(child.pid, signal.SIGTERM)
                except ProcessLookupError: pass
                try: child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid, signal.SIGKILL)
                    child.wait()
                code = 130
                break
            for key, _ in selector.select(timeout=0.2):
                chunk = os.read(key.fd, 65536)
                if not chunk:
                    selector.unregister(key.fileobj)
                    continue
                pending += chunk.replace(b'\r', b'\n')
                while b'\n' in pending:
                    line, pending = pending.split(b'\n', 1)
                    line_received(line)
                if len(pending) > 65536:
                    line_received(pending)
                    pending = b''
            now = time.monotonic()
            if now - tick >= 1:
                emit('EARENDEL_HEARTBEAT', {'elapsed_s': round(now - diagnostics.started),
                     'quiet_s': round(now - diagnostics.last_activity)})
                tick = now
        if pending: line_received(pending)
        selector.close()
        child.stdout.close()
        if code != 130: code = child.wait()
    except Exception as error:
        if child is not None and child.poll() is None:
            try: os.killpg(child.pid, signal.SIGTERM)
            except ProcessLookupError: pass
            try: child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL); child.wait()
        diagnostics.event({'kind': 'error', 'text': str(error)})
    diagnostics.event({'kind': 'exit', 'exit_code': code})
    diagnostics.finish(code)
    if code:
        try:
            archive = diagnostics.export_failure(os.environ.get("EARENDEL_DIAGNOSTIC_EXPORT_DIR"))
            emit('EARENDEL_DIAGNOSTIC', {'path': str(archive), 'run_id': diagnostics.run_id,
                                       'stage': diagnostics.stage, 'exit_code': code})
        except OSError:
            emit('EARENDEL_DIAGNOSTIC', {'path': str(diagnostics.directory), 'run_id': diagnostics.run_id,
                                       'stage': diagnostics.stage, 'exit_code': code, 'uncompressed': True})
    return code


if __name__ == '__main__':
    raise SystemExit(main())

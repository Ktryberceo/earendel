"""A scripted fake Ollama for the bench parity run (no GPU, never the real engine).

    python3 -B tests/rust_port/bench/fake_ollama.py --task-dir bench/tasks/<id> --log <file> --port-file <file>

Serves on a free loopback port (written to --port-file): GET /api/tags, /api/version, /api/ps,
POST /api/show and a streamed POST /api/chat (chunked NDJSON, as Ollama sends it). Every request
is logged as one JSON line (method, path, raw head, raw body) so two runs can be compared byte for
byte. The answers are a deterministic script built from the task's reference solution, so the job
goes through the real path (brief, actor tool calls, host checks, acceptance, review v2) and the
hidden verifier has something real to judge:

- a request with `format` is a structured step, recognised by its schema's properties: the brief,
  the acceptance spec (an example per task where one is known, else not applicable), and the
  review v2 steps (one requirement, met, quoting a line of the reference source; no difference;
  no verdicts);
- a request with `tools` is an actor turn, answered by turn number: write the reference files,
  run the host check of the runtime, (python CLI tasks) run the program once, then finish;
- anything else gets a short text.
"""
import argparse
import json
import socketserver
import sys
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path

HEAVY = 'qwen3.6:35b-coding'
CHECK = {'python': 'python_check', 'node': 'node_check', 'rust': 'rust_build'}
# Acceptance examples the reference solutions satisfy (from the task's own request text).
EXAMPLES = {
    'sys-hexdump-rust': {'applicable': True, 'command': ['{program}'], 'oracle': '', 'examples': [
        {'args': [], 'stdin': 'Hi\n', 'stdout': '00000000: 4869 0a                                  Hi.\n', 'exit_code': 0}]},
    'hw-cobs-rust': {'applicable': True, 'command': ['{program}'], 'oracle': '', 'examples': [
        {'args': ['encode'], 'stdin': '11 22 00 33', 'stdout': '0311220233\n', 'exit_code': 0}]},
}
RUN_ONCE = {'hw-sensor-frames-python': 'python3 decoder.py'}


class Script:
    def __init__(self, task_dir):
        self.task_dir = Path(task_dir)
        self.task = json.loads((self.task_dir / 'task.json').read_text())
        good = self.task_dir / 'reference' / 'good'
        self.files = {str(p.relative_to(good)): p.read_text() for p in sorted(good.rglob('*')) if p.is_file()}
        main = max(self.files, key=lambda name: len(self.files[name]))
        lines = [line.strip() for line in self.files[main].splitlines() if len(line.strip()) >= 20]
        self.quote = max(lines, key=len)[:200] if lines else ''
        self.turn = 0
        self.lock = threading.Lock()

    def actor(self):
        with self.lock:
            self.turn += 1
            turn = self.turn
        runtime = self.task.get('language')
        main = next((name for name in self.files if '/' not in name), next(iter(self.files)))
        steps = [[{'function': {'name': 'write_file', 'arguments': {'path': name, 'content': text}}}
                  for name, text in self.files.items()],
                 [{'function': {'name': 'run_check', 'arguments': {'profile': CHECK.get(runtime, 'python_check'),
                                                                   **({'path': main} if runtime != 'rust' else {})}}}]]
        if self.task['id'] in RUN_ONCE:
            steps.append([{'function': {'name': 'run_command', 'arguments': {'command': RUN_ONCE[self.task['id']],
                                                                             'stdin': ''}}}])
        if turn <= len(steps):
            return {'content': '', 'thinking': f'Step {turn}.', 'tool_calls': steps[turn - 1]}
        return {'content': '', 'thinking': 'Done.', 'tool_calls': [
            {'function': {'name': 'finish', 'arguments': {'summary': 'Implemented the request and checked it.'}}}]}

    def structured(self, schema):
        keys = set((schema or {}).get('properties', {}))
        if {'goal', 'requirements'} <= keys:
            value = {'goal': 'Build what the request asks.', 'requirements': ['Follow the request exactly.'],
                     'interfaces': [], 'constraints': ['Standard library only.'], 'acceptance': [],
                     'open_questions': []}
        elif 'applicable' in keys:
            value = EXAMPLES.get(self.task['id'], {'applicable': False, 'command': [], 'examples': [], 'oracle': ''})
        elif keys == {'requirements'}:
            value = {'requirements': [{'requirement': 'The program does what the request asks.',
                                       'expected': 'The behaviour the request describes.'}]}
        elif 'traces' in keys:
            value = {'traces': [{'number': 1, 'actual': 'The source implements it.', 'status': 'met',
                                 'quote': self.quote}], 'defects': []}
        elif 'difference_found' in keys:
            value = {'difference_found': False, 'difference': '', 'quote': ''}
        elif 'verdicts' in keys:
            value = {'verdicts': []}
        else:
            value = {}
        return {'content': json.dumps(value, ensure_ascii=False), 'thinking': '', 'tool_calls': []}


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def _record(self, body):
        head = self.requestline + '\r\n' + ''.join(f'{k}: {v}\r\n' for k, v in self.headers.items())
        entry = {'method': self.command, 'path': self.path, 'head': head,
                 'body': body.decode('utf-8', 'surrogateescape') if body else ''}
        with self.server.log_lock:
            with open(self.server.log_path, 'a', encoding='utf-8', errors='surrogateescape') as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + '\n')

    def _send_json(self, value, status=200):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Connection', 'close')
        self.end_headers()
        self.wfile.write(data)
        self.close_connection = True

    def _body(self):
        length = int(self.headers.get('Content-Length') or 0)
        return self.rfile.read(length) if length else b''

    def do_GET(self):  # noqa: N802
        self._record(b'')
        if self.path == '/api/tags':
            names = sorted({self.server.model, HEAVY})
            return self._send_json({'models': [{'name': n, 'model': n, 'digest': 'f' * 64} for n in names]})
        if self.path == '/api/version':
            return self._send_json({'version': '0.0.0-fake'})
        if self.path == '/api/ps':
            return self._send_json({'models': []})
        return self._send_json({'error': 'not found'}, 404)

    def do_POST(self):  # noqa: N802
        body = self._body()
        self._record(body)
        if self.path == '/api/show':
            return self._send_json({'capabilities': ['completion', 'tools', 'thinking']})
        if self.path != '/api/chat':
            return self._send_json({'error': 'not found'}, 404)
        request = json.loads(body)
        script = self.server.script
        if request.get('format') is not None:
            reply = script.structured(request['format'])
        elif request.get('tools'):
            reply = script.actor()
        else:
            reply = {'content': 'ok', 'thinking': '', 'tool_calls': []}
        model = request['model']
        frames = []
        if reply['thinking'] and request.get('think'):
            frames.append({'model': model, 'created_at': '2026-10-25T00:00:00Z',
                           'message': {'role': 'assistant', 'content': '', 'thinking': reply['thinking']}, 'done': False})
        message = {'role': 'assistant', 'content': reply['content']}
        if reply['tool_calls']:
            message['tool_calls'] = reply['tool_calls']
        frames.append({'model': model, 'created_at': '2026-10-25T00:00:01Z', 'message': message, 'done': False})
        frames.append({'model': model, 'created_at': '2026-10-25T00:00:02Z', 'message': {'role': 'assistant', 'content': ''},
                       'done': True, 'done_reason': 'stop', 'total_duration': 2_000_000_000, 'load_duration': 1_000_000,
                       'prompt_eval_count': 1000, 'prompt_eval_duration': 500_000_000, 'eval_count': 200,
                       'eval_duration': 1_000_000_000})
        self.send_response(200)
        self.send_header('Content-Type', 'application/x-ndjson')
        self.send_header('Transfer-Encoding', 'chunked')
        self.send_header('Connection', 'close')
        self.end_headers()
        for frame in frames:
            data = (json.dumps(frame, ensure_ascii=False) + '\n').encode()
            self.wfile.write(f'{len(data):x}\r\n'.encode() + data + b'\r\n')
            self.wfile.flush()
        self.wfile.write(b'0\r\n\r\n')
        self.close_connection = True


class Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve(task_dir, log_path, model, port=0):
    """Start the fake in a thread; returns the server (`server.server_address[1]` is the port)."""
    server = Server(('127.0.0.1', port), Handler)
    if server.server_address[1] == 11434:
        server.server_close()
        raise SystemExit('refusing to serve on 11434 (the real Ollama port)')
    server.script, server.log_path, server.model = Script(task_dir), str(log_path), model
    server.log_lock = threading.Lock()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--task-dir', required=True)
    parser.add_argument('--log', required=True)
    parser.add_argument('--model', required=True)
    parser.add_argument('--port-file', required=True)
    args = parser.parse_args()
    server = serve(args.task_dir, args.log, args.model)
    Path(args.port_file).write_text(str(server.server_address[1]))
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        return 0


if __name__ == '__main__':
    sys.exit(main())

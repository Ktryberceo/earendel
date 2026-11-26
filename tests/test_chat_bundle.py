"""The built chat bundle starts and answers what Earendel uses, with no model (2026-11-26).

Proves that a slimmer `Contents/Resources/open-webui` still works: it starts the bundled Open WebUI
the way earendel-host does (chat_server.rs: `python3 -I -B serve.py <site-packages> --port N`, an
environment built from nothing), against a stub Ollama on this Mac that answers one fixed sentence
and fixed embeddings, then calls the endpoints the host and packaging/loader.js call: health, the
page and loader.js, sign-in, models, a chat completion (plain and streamed), an upload of a text, a
CSV, a workbook and a PDF processed into the vector store, a completion that retrieves from the
uploaded text, a saved chat found by the history search, a filter function created and listed, the
retrieval config. HOME and the data folder are temporary: the real support folder is never touched.

    EARENDEL_TEST_CHAT_BUNDLE=<…/Earendel.app/Contents/Resources, or a folder holding open-webui/
    and python/> python3 -m unittest tests.test_chat_bundle

Skipped, with a line saying so, when the variable is not set. Run as a script with
`--trace-imports <file>` it also writes every module the chat imported (used to find what a
slimmer bundle can leave out: scripts/bundle-open-webui.sh)."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUNDLE_ENV = 'EARENDEL_TEST_CHAT_BUNDLE'
SENTENCE = 'The stub engine answers this fixed sentence.'
MODEL = 'qwen3.5:9b'
EMBED_DIM = 16
START_S = 240

TRACER = r'''
import runpy, sys, threading, time
out = sys.argv.pop(1)
def dump():
    while True:
        rows = []
        for name, module in list(sys.modules.items()):
            rows.append(f"{name}\t{getattr(module, '__file__', None) or ''}")
        with open(out + '.tmp', 'w') as f:
            f.write('\n'.join(sorted(rows)) + '\n')
        import os; os.replace(out + '.tmp', out)
        time.sleep(1)
threading.Thread(target=dump, daemon=True).start()
serve = sys.argv[1]
sys.argv = sys.argv[1:]
runpy.run_path(serve, run_name='__main__')
'''


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class StubOllama(BaseHTTPRequestHandler):
    """The Ollama endpoints Open WebUI calls, with fixed answers."""
    seen = []

    def log_message(self, *args):
        pass

    def reply(self, body, status=200):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        length = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(length) if length else b''
        try:
            return json.loads(raw or b'{}')
        except ValueError:
            return {}

    def model(self):
        return {'name': MODEL, 'model': MODEL, 'modified_at': '2026-11-26T00:00:00Z', 'size': 1,
                'digest': '0' * 64, 'details': {'format': 'gguf', 'family': 'qwen', 'parameter_size': '4B',
                                                'quantization_level': 'Q8_0'}}

    def do_GET(self):
        self.seen.append(('GET', self.path))
        if self.path.startswith('/api/version'):
            return self.reply({'version': '0.12.0'})
        if self.path.startswith('/api/tags'):
            return self.reply({'models': [self.model()]})
        if self.path.startswith('/api/ps'):
            return self.reply({'models': []})
        if self.path == '/':
            return self.reply('Ollama is running')
        self.reply({'error': 'not found'}, 404)

    def do_POST(self):
        body = self.body()
        self.seen.append(('POST', self.path))
        if self.path.startswith('/api/show'):
            return self.reply({'modelfile': '', 'parameters': '', 'template': '', 'details': self.model()['details'],
                               'model_info': {}, 'capabilities': ['completion', 'tools', 'vision']})
        if self.path.startswith('/api/embed'):
            given = body.get('input', body.get('prompt', ''))
            count = len(given) if isinstance(given, list) else 1
            vector = [1.0 / EMBED_DIM] * EMBED_DIM
            if self.path.startswith('/api/embeddings'):
                return self.reply({'embedding': vector})
            return self.reply({'model': body.get('model'), 'embeddings': [vector] * count})
        if self.path.startswith('/api/chat') or self.path.startswith('/api/generate'):
            chat = self.path.startswith('/api/chat')
            done = {'model': body.get('model', MODEL), 'created_at': '2026-11-26T00:00:00Z', 'done': True,
                    'done_reason': 'stop', 'total_duration': 1, 'eval_count': 8, 'prompt_eval_count': 8}
            part = {'model': body.get('model', MODEL), 'created_at': '2026-11-26T00:00:00Z', 'done': False}
            if chat:
                part['message'] = {'role': 'assistant', 'content': SENTENCE}
                done['message'] = {'role': 'assistant', 'content': ''}
            else:
                part['response'] = SENTENCE
                done['response'] = ''
            if body.get('stream', True) is False:
                return self.reply({**done, **({'message': part['message']} if chat else {'response': SENTENCE})})
            self.send_response(200)
            self.send_header('Content-Type', 'application/x-ndjson')
            self.end_headers()
            for row in (part, done):
                self.wfile.write(json.dumps(row).encode() + b'\n')
                self.wfile.flush()
            return None
        self.reply({'error': 'not found'}, 404)


def child_env(home, data, ollama):
    """What chat_server.rs `child_env` sets, with the voice and without search or connectors."""
    env = {'PATH': '/usr/bin:/bin:/usr/sbin:/sbin', 'HOME': home, 'USER': os.environ.get('USER', 'earendel'), 'TMPDIR': home, 'LANG': 'en_US.UTF-8',
           'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONUNBUFFERED': '1', 'DATA_DIR': data,
           'STATIC_DIR': f'{data}/static', 'DATABASE_URL': f'sqlite:///{data}/webui.db', 'VECTOR_DB': 'chroma',
           'HF_HOME': f'{data}/cache/embedding/models', 'SENTENCE_TRANSFORMERS_HOME': f'{data}/cache/embedding/models',
           'TIKTOKEN_CACHE_DIR': f'{data}/cache/tiktoken', 'OFFLINE_MODE': 'true',
           'ENABLE_VERSION_UPDATE_CHECK': 'false', 'SCARF_NO_ANALYTICS': 'true', 'DO_NOT_TRACK': 'true',
           'ANONYMIZED_TELEMETRY': 'false', 'OLLAMA_BASE_URL': ollama, 'RAG_EMBEDDING_ENGINE': 'ollama',
           'RAG_EMBEDDING_MODEL': 'qwen3-embedding:4b', 'RAG_OLLAMA_BASE_URL': ollama,
           'RAG_EMBEDDING_MODEL_AUTO_UPDATE': 'false', 'RAG_SYSTEM_CONTEXT': 'true', 'ENABLE_MEMORIES': 'false',
           'ENABLE_OPENAI_API': 'false', 'WEBUI_NAME': 'Earendel', 'WEBUI_AUTH': 'true', 'DEFAULT_MODELS': MODEL,
           'ENABLE_EVALUATION_ARENA_MODELS': 'false', 'ENABLE_COMMUNITY_SHARING': 'false',
           'CHAT_RESPONSE_MAX_TOOL_CALL_ITERATIONS': '6', 'ENABLE_WEB_SEARCH': 'false',
           'WEBUI_SECRET_KEY': uuid.uuid4().hex * 2, 'WEBUI_ADMIN_EMAIL': 'admin@earendel.test',
           'WEBUI_ADMIN_PASSWORD': uuid.uuid4().hex, 'WEBUI_ADMIN_NAME': 'Earendel'}
    # The voice as the host sets it when the app has it: Open WebUI's "openai" engines on the engine.
    for side in ('STT', 'TTS'):
        env.update({f'AUDIO_{side}_ENGINE': 'openai', f'AUDIO_{side}_OPENAI_API_BASE_URL': f'{ollama}/v1',
                    f'AUDIO_{side}_OPENAI_API_KEY': 'earendel', f'AUDIO_{side}_MODEL': 'earendel-voice'})
    env.update({'AUDIO_TTS_VOICE': 'default', 'BYPASS_PYDUB_PREPROCESSING': 'true'})
    return env


def xlsx_bytes():
    """A one-sheet workbook written with the standard library (the reader is openpyxl in the bundle)."""
    import io
    import zipfile
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr('_rels/.rels', '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr('xl/workbook.xml', '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr('xl/worksheets/sheet1.xml', '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>city</t></is></c><c r="B1" t="inlineStr"><is><t>people</t></is></c></row><row r="2"><c r="A2" t="inlineStr"><is><t>Turin</t></is></c><c r="B2"><v>850000</v></c></row></sheetData></worksheet>')
    return out.getvalue()


def pdf_bytes(text):
    """A one-page PDF with a text layer."""
    stream = f'BT /F1 18 Tf 72 720 Td ({text}) Tj ET'.encode()
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
               b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>',
               b'<< /Length %d >>\nstream\n' % len(stream) + stream + b'\nendstream',
               b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    out, offsets = bytearray(b'%PDF-1.4\n'), []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b'%d 0 obj\n' % number + body + b'\nendobj\n'
    xref = len(out)
    out += b'xref\n0 %d\n0000000000 65535 f \n' % (len(objects) + 1)
    out += b''.join(b'%010d 00000 n \n' % o for o in offsets)
    out += b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(objects) + 1, xref)
    return bytes(out)


class Chat:
    """A running bundled chat with its stub engine, in temporary folders."""

    def __init__(self, resources, trace=None):
        resources = Path(resources)
        self.bundle = resources / 'open-webui'
        self.python = resources / 'python' / 'bin' / 'python3'
        for path in (self.bundle / 'serve.py', self.bundle / 'site-packages' / 'open_webui' / '__init__.py', self.python):
            if not path.exists():
                raise FileNotFoundError(path)
        self.trace = trace
        self.home = tempfile.mkdtemp(prefix='earendel-chat-bundle-')
        self.data = os.path.join(self.home, 'Library/Application Support/Earendel/open-webui')
        os.makedirs(self.data)
        self.stub = ThreadingHTTPServer(('127.0.0.1', 0), StubOllama)
        threading.Thread(target=self.stub.serve_forever, daemon=True).start()
        self.port = free_port()
        self.url = f'http://127.0.0.1:{self.port}'
        self.env = child_env(self.home, self.data, f'http://127.0.0.1:{self.stub.server_port}')
        self.log_path = os.path.join(self.home, 'open-webui.log')
        self.token = None

    def start(self):
        args = [str(self.python), '-I', '-B']
        if self.trace:
            tracer = os.path.join(self.home, 'trace_imports.py')
            Path(tracer).write_text(TRACER)
            args += [tracer, str(self.trace)]
        args += [str(self.bundle / 'serve.py'), str(self.bundle / 'site-packages'), '--port', str(self.port)]
        self.log = open(self.log_path, 'wb')
        self.started = time.monotonic()
        self.process = subprocess.Popen(args, env=self.env, cwd=self.data, stdout=self.log, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + START_S
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(f'the chat exited with {self.process.returncode}:\n{self.tail()}')
            try:
                status, _ = self.call('GET', '/health', timeout=2)
                if status == 200:
                    self.ready_s = time.monotonic() - self.started
                    return
            except OSError:
                pass
            time.sleep(0.5)
        raise RuntimeError(f'the chat did not answer /health within {START_S} s:\n{self.tail()}')

    def tail(self, lines=40):
        try:
            return '\n'.join(Path(self.log_path).read_text(errors='replace').splitlines()[-lines:])
        except OSError:
            return ''

    def stop(self):
        process = getattr(self, 'process', None)
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if getattr(self, 'log', None):
            self.log.close()
        self.stub.shutdown()
        shutil.rmtree(self.home, ignore_errors=True)

    def call(self, method, path, body=None, timeout=60, raw=None, headers=None):
        data, sent = None, dict(headers or {})
        if body is not None:
            data = json.dumps(body).encode()
            sent['Content-Type'] = 'application/json'
        if raw is not None:
            data = raw
        if self.token:
            sent['Authorization'] = f'Bearer {self.token}'
        request = urllib.request.Request(self.url + path, data=data, method=method, headers=sent)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = response.read()
                status = response.status
        except urllib.error.HTTPError as e:
            payload, status = e.read(), e.code
        try:
            return status, json.loads(payload)
        except ValueError:
            return status, payload

    def upload(self, name, content, mime):
        boundary = uuid.uuid4().hex
        raw = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
               f'Content-Type: {mime}\r\n\r\n').encode() + content + f'\r\n--{boundary}--\r\n'.encode()
        return self.call('POST', '/api/v1/files/?process=true&process_in_background=false', raw=raw,
                         headers={'Content-Type': f'multipart/form-data; boundary={boundary}'}, timeout=120)


def exercise(chat, check):
    """Every call Earendel makes, in order; `check(condition, message)` records each result."""
    status, page = chat.call('GET', '/')
    check(status == 200 and b'<html' in (page if isinstance(page, bytes) else b''), f'the page: {status}')
    status, loader = chat.call('GET', '/static/loader.js')
    check(status == 200, f'loader.js: {status}')
    status, body = chat.call('POST', '/api/v1/auths/signin',
                             {'email': chat.env['WEBUI_ADMIN_EMAIL'], 'password': chat.env['WEBUI_ADMIN_PASSWORD']})
    check(status == 200 and isinstance(body, dict) and body.get('token'), f'sign-in: {status} {str(body)[:200]}')
    if not (isinstance(body, dict) and body.get('token')):
        return
    chat.token = body['token']
    status, body = chat.call('GET', '/api/models')
    ids = [m.get('id') for m in body.get('data', [])] if isinstance(body, dict) else []
    check(status == 200 and MODEL in ids, f'models: {status} {ids}')
    status, body = chat.call('GET', '/api/config')
    check(status == 200 and isinstance(body, dict), f'config: {status}')
    messages = [{'role': 'user', 'content': 'Say the sentence.'}]
    status, body = chat.call('POST', '/api/chat/completions', {'model': MODEL, 'messages': messages, 'stream': False})
    text = json.dumps(body) if isinstance(body, dict) else str(body)
    check(status == 200 and SENTENCE in text, f'chat completion: {status} {text[:300]}')
    status, body = chat.call('POST', '/api/chat/completions', {'model': MODEL, 'messages': messages, 'stream': True})
    text = body.decode(errors='replace') if isinstance(body, bytes) else json.dumps(body)
    check(status == 200 and 'stub engine' in text, f'streamed completion: {status} {text[:300]}')
    uploads = {
        'notes.txt': (b'Earendel keeps the bundled chat lean. The harbour code is 4417.', 'text/plain'),
        'cities.csv': (b'city,people\nTurin,850000\nMilan,1350000\n', 'text/csv'),
        'cities.xlsx': (xlsx_bytes(), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
        'page.pdf': (pdf_bytes('The bundled chat reads this page.'), 'application/pdf'),
    }
    files = {}
    for name, (content, mime) in uploads.items():
        status, body = chat.upload(name, content, mime)
        ok = status == 200 and isinstance(body, dict) and body.get('id')
        check(ok, f'upload {name}: {status} {str(body)[:300]}')
        if not ok:
            continue
        files[name] = body['id']
        status, body = chat.call('GET', f"/api/v1/files/{body['id']}")
        data = body.get('data') or {} if isinstance(body, dict) else {}
        check(status == 200 and data.get('status') != 'failed' and (data.get('content') or ''),
              f"processed {name}: {status} {str(data)[:300]}")
        status, body = chat.call('GET', f"/api/v1/files/{files[name]}/content")
        check(status == 200, f'content of {name}: {status}')
    if 'notes.txt' in files:
        body = {'model': MODEL, 'stream': False, 'messages': [{'role': 'user', 'content': 'What is the harbour code?'}],
                'files': [{'type': 'file', 'id': files['notes.txt'], 'name': 'notes.txt'}]}
        status, body = chat.call('POST', '/api/chat/completions', body, timeout=120)
        text = json.dumps(body) if isinstance(body, dict) else str(body)
        check(status == 200 and SENTENCE in text, f'completion with a file: {status} {text[:300]}')
        embeds = [p for m, p in StubOllama.seen if p.startswith('/api/embed')]
        check(len(embeds) >= 2, f'the upload and the question were embedded by the engine: {embeds}')
    title = f'Lean bundle {uuid.uuid4().hex[:6]}'
    chat_body = {'chat': {'title': title, 'models': [MODEL], 'messages': [
        {'id': 'u1', 'role': 'user', 'content': 'harbour code'},
        {'id': 'a1', 'parentId': 'u1', 'role': 'assistant', 'content': SENTENCE}]}}
    status, body = chat.call('POST', '/api/v1/chats/new', chat_body)
    check(status == 200 and isinstance(body, dict) and body.get('id'), f'save a chat: {status} {str(body)[:200]}')
    status, body = chat.call('GET', '/api/v1/chats/search?text=Lean%20bundle')
    titles = [c.get('title') for c in body] if isinstance(body, list) else []
    check(status == 200 and title in titles, f'history search: {status} {titles}')
    status, body = chat.call('GET', '/api/v1/chats/?page=1')
    check(status == 200 and isinstance(body, list), f'chat list: {status}')
    source = (ROOT / 'scripts' / 'see_image_filter.py').read_text()
    function = {'id': 'bundle_check_filter', 'name': 'Bundle check filter', 'content': source,
                'meta': {'description': 'test_chat_bundle'}}
    status, body = chat.call('POST', '/api/v1/functions/create', function)
    check(status == 200 and isinstance(body, dict) and body.get('id') == 'bundle_check_filter',
          f'create a filter function: {status} {str(body)[:300]}')
    status, body = chat.call('GET', '/api/v1/functions/')
    check(status == 200 and any(f.get('id') == 'bundle_check_filter' for f in body or []), f'functions: {status}')
    status, body = chat.call('GET', '/api/v1/retrieval/config')
    check(status == 200 and isinstance(body, dict), f'retrieval config: {status}')
    status, body = chat.call('GET', '/api/v1/users/user/settings')
    check(status == 200, f'user settings: {status}')


class ChatBundle(unittest.TestCase):
    def test_the_bundled_chat_answers_what_earendel_uses(self):
        resources = os.environ.get(BUNDLE_ENV)
        if not resources:
            self.skipTest(f'{BUNDLE_ENV} is not set: no built chat bundle to start')
        chat = Chat(resources)
        try:
            chat.start()
            failures = []
            exercise(chat, lambda ok, message: ok or failures.append(message))
            self.assertEqual(failures, [], chat.tail())
        finally:
            chat.stop()


def main(argv):
    """`test_chat_bundle.py <Resources> [--trace-imports <file>]`: one run, each check printed."""
    resources = argv[1]
    trace = argv[argv.index('--trace-imports') + 1] if '--trace-imports' in argv else None
    chat = Chat(resources, trace=os.path.abspath(trace) if trace else None)
    failures = []

    def check(ok, message):
        print(('ok    ' if ok else 'FAIL  ') + message.splitlines()[0][:200])
        if not ok:
            failures.append(message)

    try:
        chat.start()
        print(f'ready in {chat.ready_s:.1f} s')
        exercise(chat, check)
        time.sleep(2 if trace else 0)
    finally:
        if failures:
            print(chat.tail())
        chat.stop()
    print(f'{len(failures)} failure(s)')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))

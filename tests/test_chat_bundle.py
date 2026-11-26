"""The built chat bundle starts and answers what Earendel uses, with no model (2026-11-26).

Proves that a slimmer `Contents/Resources/open-webui` still works. It starts the bundled Open WebUI
the way earendel-host does (chat_server.rs: `python3 -I -B serve.py <site-packages> --port N`, an
environment built from nothing, the built-in web search on), against a stub on this Mac that stands
for the engine (Ollama's API: one fixed sentence, fixed embeddings, native tool calls to
search_web, fetch_url and write_file) and for the host's search route. It pins the chat with the
app's own `earendel-setup pin-chat-models` (tools, filters, models), then calls what the host and
packaging/loader.js call: health, the page and loader.js, sign-in, models, completions (plain,
streamed, with tools and web search, with an attached file retrieved from the vector store),
uploads of txt, md, html, csv, xlsx, docx, pptx, pdf and png, a saved chat found by the history
search, tools, functions and the retrieval config. Twice: with the voice and without it.
HOME and the data folder are temporary: the real support folder is never touched.

    EARENDEL_TEST_CHAT_BUNDLE=<…/Earendel.app/Contents/Resources, or a folder holding open-webui/,
    python/, earendel-setup and the plug-in sources> python3 -m unittest tests.test_chat_bundle

Skipped, with a line saying so, when the variable is not set. As a script,
`python3 tests/test_chat_bundle.py <Resources> [--trace-imports <prefix>]` prints each check and
writes every module the chat imported (<prefix>-voice.tsv, <prefix>-novoice.tsv): the evidence
scripts/bundle-open-webui.sh's exclusions are chosen by."""
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUNDLE_ENV = 'EARENDEL_TEST_CHAT_BUNDLE'
SETUP_ENV = 'EARENDEL_TEST_SETUP_BIN'
SENTENCE = 'The stub engine answers this fixed sentence.'
PAGE_TEXT = 'The stub page says the harbour opens at dawn.'
VOICE_TEXT = 'The stub voice heard this.'
MODEL = 'qwen3.5:9b'
EMBED_DIM = 16
START_S = 240
SEARCH_KEY = 'k' * 64
# Literals chat_server.rs sets that this harness leaves out, and why.
NOT_SET_HERE = {
    'TOOL_SERVER_CONNECTIONS': "the host's MCP servers (connectors, session search) are not running here",
    'SEARXNG_QUERY_URL': 'the other web search branch (a SearXNG the person configures)',
    'SEARXNG_LANGUAGE': 'the other web search branch',
}
# Native tool calls the stub makes, in order, when the request offers them.
TOOL_PLAN = (('search_web', {'query': 'lean chat bundle'}), ('fetch_url', {'url': None}),
             ('write_file', {'path': 'note.txt', 'content': SENTENCE}))

TRACER = r'''
import os, runpy, sys, threading, time
out = sys.argv.pop(1)
def dump():
    while True:
        rows = [f"{n}\t{getattr(m, '__file__', None) or ''}" for n, m in list(sys.modules.items())]
        with open(out + '.tmp', 'w') as f:
            f.write('\n'.join(sorted(rows)) + '\n')
        os.replace(out + '.tmp', out)
        time.sleep(1)
threading.Thread(target=dump, daemon=True).start()
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
'''


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class Stub(BaseHTTPRequestHandler):
    """Ollama's endpoints with fixed answers, and the host's web search route."""
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def reply(self, body, status=200, kind='application/json'):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', kind)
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

    def model(self, name=MODEL):
        return {'name': name, 'model': name, 'modified_at': '2026-11-26T00:00:00Z', 'size': 1, 'digest': '0' * 64,
                'details': {'format': 'gguf', 'family': 'qwen', 'parameter_size': '4B', 'quantization_level': 'Q8_0'}}

    def do_GET(self):
        self.server.seen.append(('GET', self.path, None))
        if self.path.startswith('/api/version'):
            return self.reply({'version': '0.12.0'})
        if self.path.startswith('/api/tags'):
            return self.reply({'models': [self.model(), self.model('qwen3-embedding:4b')]})
        if self.path.startswith('/api/ps'):
            return self.reply({'models': []})
        if self.path.startswith('/page.html'):
            return self.reply(f'<html><head><title>Stub page</title></head><body><p>{PAGE_TEXT}</p></body></html>'.encode(),
                              kind='text/html; charset=utf-8')
        self.reply({'error': 'not found'}, 404)

    def do_POST(self):
        body = self.body()
        self.server.seen.append(('POST', self.path, None))
        if self.path.startswith('/earendel/web/search'):
            ok = self.headers.get('Authorization') == f'Bearer {SEARCH_KEY}'
            hits = [{'link': f'http://127.0.0.1:{self.server.server_port}/page.html', 'title': 'Stub page',
                     'snippet': PAGE_TEXT}]
            return self.reply(hits if ok else {'error': 'key'}, 200 if ok else 401)
        if self.path.startswith('/v1/audio/transcriptions'):
            return self.reply({'text': VOICE_TEXT})
        if self.path.startswith('/v1/audio/speech'):
            return self.reply(wav_bytes(), kind='audio/wav')
        if self.path.startswith('/api/show'):
            return self.reply({'modelfile': '', 'parameters': '', 'template': '', 'details': self.model()['details'],
                               'model_info': {}, 'capabilities': ['completion', 'tools', 'vision']})
        if self.path.startswith('/api/embed'):
            given = body.get('input', body.get('prompt', ''))
            vector = [1.0 / EMBED_DIM] * EMBED_DIM
            if self.path.startswith('/api/embeddings'):
                return self.reply({'embedding': vector})
            return self.reply({'model': body.get('model'), 'embeddings': [vector] * (len(given) if isinstance(given, list) else 1)})
        if self.path.startswith('/api/chat') or self.path.startswith('/api/generate'):
            return self.answer(body, chat=self.path.startswith('/api/chat'))
        self.reply({'error': 'not found'}, 404)

    def answer(self, body, chat):
        message = {'role': 'assistant', 'content': SENTENCE}
        offered = [t.get('function', {}).get('name') for t in body.get('tools') or []]
        done_tools = sum(1 for m in body.get('messages') or [] if m.get('role') == 'tool')
        plan = [(name, args) for name, args in TOOL_PLAN if name in offered]
        if chat and done_tools < len(plan):
            name, args = plan[done_tools]
            if name == 'fetch_url':
                args = {'url': f'http://127.0.0.1:{self.server.server_port}/page.html'}
            self.server.seen.append(('TOOL', name, None))
            message = {'role': 'assistant', 'content': '', 'tool_calls': [{'function': {'name': name, 'arguments': args}}]}
        base = {'model': body.get('model', MODEL), 'created_at': '2026-11-26T00:00:00Z'}
        done = {**base, 'done': True, 'done_reason': 'stop', 'total_duration': 1, 'eval_count': 8, 'prompt_eval_count': 8}
        if body.get('stream', True) is False:
            return self.reply({**done, 'message': message} if chat else {**done, 'response': SENTENCE})
        part = {**base, 'done': False, **({'message': message} if chat else {'response': SENTENCE})}
        tail = {**done, **({'message': {'role': 'assistant', 'content': ''}} if chat else {'response': ''})}
        data = b''.join(json.dumps(row).encode() + b'\n' for row in (part, tail))
        self.reply(data, kind='application/x-ndjson')


class StubServer(ThreadingHTTPServer):
    # Open WebUI embeds a large file with many requests at once: the default backlog (5) refused
    # some, and the file was stored as failed (seen 2026-11-26).
    request_queue_size = 256
    daemon_threads = True


def child_env(home, data, site, stub, voice):
    """What chat_server.rs `child_env` sets (the built-in search on), with or without the voice."""
    env = {'PATH': '/usr/bin:/bin:/usr/sbin:/sbin', 'HOME': home, 'USER': os.environ.get('USER', 'earendel'),
           'TMPDIR': home, 'LANG': 'en_US.UTF-8', 'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONUNBUFFERED': '1',
           'DATA_DIR': data, 'STATIC_DIR': f'{data}/static', 'FRONTEND_BUILD_DIR': f'{site}/open_webui/frontend',
           'DATABASE_URL': f'sqlite:///{data}/webui.db', 'VECTOR_DB': 'chroma',
           'HF_HOME': f'{data}/cache/embedding/models', 'SENTENCE_TRANSFORMERS_HOME': f'{data}/cache/embedding/models',
           'TIKTOKEN_CACHE_DIR': f'{data}/cache/tiktoken', 'OFFLINE_MODE': 'true', 'ENABLE_VERSION_UPDATE_CHECK': 'false',
           'SCARF_NO_ANALYTICS': 'true', 'DO_NOT_TRACK': 'true', 'ANONYMIZED_TELEMETRY': 'false', 'ENV': 'prod',
           'OLLAMA_BASE_URL': stub, 'RAG_EMBEDDING_ENGINE': 'ollama', 'RAG_EMBEDDING_MODEL': 'qwen3-embedding:4b',
           'RAG_OLLAMA_BASE_URL': stub, 'RAG_EMBEDDING_MODEL_AUTO_UPDATE': 'false', 'RAG_SYSTEM_CONTEXT': 'true',
           'ENABLE_MEMORIES': 'false', 'ENABLE_OPENAI_API': 'false', 'WEBUI_NAME': 'Earendel', 'WEBUI_AUTH': 'true',
           'DEFAULT_MODELS': MODEL, 'ENABLE_EVALUATION_ARENA_MODELS': 'false', 'ENABLE_COMMUNITY_SHARING': 'false',
           'AUDIO_STT_SUPPORTED_CONTENT_TYPES': 'audio/*,video/mp4,video/quicktime,video/x-m4v,video/webm',
           'CHAT_RESPONSE_MAX_TOOL_CALL_ITERATIONS': '6',
           'WEB_SEARCH_ENGINE': 'external', 'EXTERNAL_WEB_SEARCH_URL': f'{stub}/earendel/web/search',
           'EXTERNAL_WEB_SEARCH_API_KEY': SEARCH_KEY, 'ENABLE_WEB_SEARCH': 'true',
           'BYPASS_WEB_SEARCH_WEB_LOADER': 'true', 'BYPASS_WEB_SEARCH_EMBEDDING_AND_RETRIEVAL': 'true',
           'WEB_FETCH_MAX_CONTENT_LENGTH': '4000',
           # Not the host's: lets fetch_url load the stub page on 127.0.0.1 (real pages are elsewhere).
           'ENABLE_RAG_LOCAL_WEB_FETCH': 'true',
           'WEBUI_SECRET_KEY': uuid.uuid4().hex * 2, 'WEBUI_ADMIN_EMAIL': 'admin@earendel.test',
           'WEBUI_ADMIN_PASSWORD': uuid.uuid4().hex, 'WEBUI_ADMIN_NAME': 'Earendel'}
    if voice:
        for side in ('STT', 'TTS'):
            env.update({f'AUDIO_{side}_ENGINE': 'openai', f'AUDIO_{side}_OPENAI_API_BASE_URL': f'{stub}/v1',
                        f'AUDIO_{side}_OPENAI_API_KEY': 'earendel', f'AUDIO_{side}_MODEL': 'earendel-voice'})
        env.update({'AUDIO_TTS_VOICE': 'default', 'BYPASS_PYDUB_PREPROCESSING': 'true',
                    'DEFAULT_INTERFACE_SETTINGS': json.dumps({'voiceInterruption': True})})
    else:
        env.update({'USER_PERMISSIONS_CHAT_STT': 'false', 'USER_PERMISSIONS_CHAT_TTS': 'false',
                    'USER_PERMISSIONS_CHAT_CALL': 'false'})
    return env


def wav_bytes(seconds=0.5):
    import io
    import wave
    out = io.BytesIO()
    with wave.open(out, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b'\x00\x00' * int(16000 * seconds))
    return out.getvalue()


def png_bytes():
    raw = b'\x00\xff\x00\x00'
    chunk = lambda kind, data: struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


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


def xls_bytes(rows):
    """A one-sheet BIFF8 workbook in an OLE2 container (what xlrd reads), from rows of str/float."""
    rec = lambda kind, data: struct.pack('<HH', kind, len(data)) + data
    bof = lambda kind: rec(0x0809, struct.pack('<HHHHII', 0x0600, kind, 0x0DBB, 0x07CC, 0, 0x06))
    def label(r, c, text):
        raw = text.encode('utf-16-le')
        return rec(0x0204, struct.pack('<HHHHB', r, c, 0, len(text), 1) + raw)
    def number(r, c, value):
        return rec(0x0203, struct.pack('<HHHd', r, c, 0, float(value)))
    name = 'Sheet1'
    sheet = bof(0x10) + rec(0x0200, struct.pack('<IIHHH', 0, len(rows), 0, max(len(r) for r in rows), 0))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            sheet += label(r, c, value) if isinstance(value, str) else number(r, c, value)
    sheet += rec(0x000A, b'')
    def globals_(offset):
        return (bof(0x05) + rec(0x0042, struct.pack('<H', 1200))
                + rec(0x0085, struct.pack('<IBBBB', offset, 0, 0, len(name), 0) + name.encode('latin-1'))
                + rec(0x000A, b''))
    head = globals_(0)
    stream = globals_(len(head)) + sheet
    stream += b'\x00' * (max(4096, -(-len(stream) // 512) * 512) - len(stream))
    sectors = len(stream) // 512
    # Sector 0: FAT, sector 1: directory, sectors 2..: the Workbook stream.
    fat = [0xFFFFFFFD, 0xFFFFFFFE] + [3 + i for i in range(sectors - 1)] + [0xFFFFFFFE]
    fat += [0xFFFFFFFF] * (128 - len(fat))
    def entry(name, kind, start, size, child=0xFFFFFFFF):
        raw = name.encode('utf-16-le') + b'\x00\x00'
        return (raw.ljust(64, b'\x00') + struct.pack('<HBB', len(raw), kind, 1)
                + struct.pack('<III', 0xFFFFFFFF, 0xFFFFFFFF, child) + b'\x00' * 36
                + struct.pack('<III', start, size, 0))
    directory = (entry('Root Entry', 5, 0xFFFFFFFE, 0, child=1) + entry('Workbook', 2, 2, len(stream))).ljust(512, b'\x00')
    header = (b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + b'\x00' * 16 + struct.pack('<HHHHH', 0x3E, 3, 0xFFFE, 9, 6)
              + b'\x00' * 6 + struct.pack('<IIIIIIIII', 0, 1, 1, 0, 4096, 0xFFFFFFFE, 0, 0xFFFFFFFE, 0)
              + struct.pack('<I', 0) + struct.pack('<I', 0xFFFFFFFF) * 108)
    return header + struct.pack('<128I', *fat) + directory + stream

def docx_bytes(text):
    """The smallest Word document docx2txt reads."""
    import io
    import zipfile
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr('_rels/.rels', '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr('word/document.xml', f'<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>')
    return out.getvalue()


def pptx_bytes(python, site, text):
    """A one-slide presentation, written by the python-pptx the bundle ships (the reader is the same)."""
    code = ('import sys; sys.path.insert(0, sys.argv[1]); from pptx import Presentation; p = Presentation(); '
            's = p.slides.add_slide(p.slide_layouts[1]); s.shapes.title.text = sys.argv[2]; p.save(sys.stdout.buffer)')
    run = subprocess.run([str(python), '-I', '-B', '-c', code, str(site), text], capture_output=True, timeout=60)
    return run.stdout if run.returncode == 0 else None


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


def setup_binary(resources):
    given = os.environ.get(SETUP_ENV)
    path = Path(given) if given else Path(resources) / 'earendel-setup'
    return path if path.is_file() else None


class Chat:
    """A running bundled chat with its stub, in temporary folders."""

    def __init__(self, resources, voice, trace=None):
        resources = Path(resources)
        self.resources = resources
        self.bundle = resources / 'open-webui'
        self.site = self.bundle / 'site-packages'
        self.python = resources / 'python' / 'bin' / 'python3'
        for path in (self.bundle / 'serve.py', self.site / 'open_webui' / '__init__.py', self.python):
            if not path.exists():
                raise FileNotFoundError(path)
        self.setup = setup_binary(resources)
        if self.setup is None:
            raise FileNotFoundError(f'earendel-setup: not in {resources} and {SETUP_ENV} is not set')
        self.scripts = resources if (resources / 'write_file_tool.py').is_file() else ROOT / 'scripts'
        self.voice, self.trace = voice, trace
        self.home = tempfile.mkdtemp(prefix='earendel-chat-bundle-')
        self.data = os.path.join(self.home, 'Library/Application Support/Earendel/open-webui')
        os.makedirs(self.data)
        self.stub = StubServer(('127.0.0.1', 0), Stub)
        self.stub.seen = []
        threading.Thread(target=self.stub.serve_forever, daemon=True).start()
        self.stub_url = f'http://127.0.0.1:{self.stub.server_port}'
        self.port = free_port()
        self.url = f'http://127.0.0.1:{self.port}'
        self.env = child_env(self.home, self.data, self.site, self.stub_url, voice)
        self.log_path = os.path.join(self.home, 'open-webui.log')
        self.token = None

    def start(self):
        args = [str(self.python), '-I', '-B']
        if self.trace:
            tracer = os.path.join(self.home, 'trace_imports.py')
            Path(tracer).write_text(TRACER)
            args += [tracer, str(self.trace)]
        args += [str(self.bundle / 'serve.py'), str(self.site), '--port', str(self.port)]
        self.log = open(self.log_path, 'wb')
        started = time.monotonic()
        self.process = subprocess.Popen(args, env=self.env, cwd=self.data, stdout=self.log, stderr=subprocess.STDOUT)
        while time.monotonic() < started + START_S:
            if self.process.poll() is not None:
                raise RuntimeError(f'the chat exited with {self.process.returncode}:\n{self.tail()}')
            try:
                if self.call('GET', '/health', timeout=2)[0] == 200:
                    self.ready_s = time.monotonic() - started
                    return
            except OSError:
                pass
            time.sleep(0.5)
        raise RuntimeError(f'the chat did not answer /health within {START_S} s:\n{self.tail()}')

    def pin(self):
        """The app's own pinning (earendel-setup pin-chat-models), with everything in the temporary HOME."""
        env = {'PATH': '/usr/bin:/bin:/usr/sbin:/sbin', 'HOME': self.home, 'LANG': 'en_US.UTF-8',
               'CHAT_URL': self.url, 'OLLAMA_URL': self.stub_url, 'EARENDEL_EMAIL': self.env['WEBUI_ADMIN_EMAIL'],
               'EARENDEL_PASSWORD': self.env['WEBUI_ADMIN_PASSWORD'], 'EARENDEL_SCRIPTS_DIR': str(self.scripts),
               'EARENDEL_CHAT_DB': os.path.join(self.data, 'webui.db'), 'EARENDEL_TEST_ISOLATION': '1',
               'EARENDEL_SUPPORT_DIR': os.path.join(self.home, 'Library/Application Support/Earendel')}
        run = subprocess.run([str(self.setup), 'pin-chat-models'], env=env, capture_output=True, text=True, timeout=300)
        return run.returncode, (run.stdout + run.stderr).strip()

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
                payload, status = response.read(), response.status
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

    def seen(self, kind, prefix):
        return [p for k, p, _ in self.stub.seen if k == kind and p.startswith(prefix)]


def text_of(body):
    return body.decode(errors='replace') if isinstance(body, bytes) else json.dumps(body)


def tools_chat(chat, check, prompt, expected, answered=True):
    """A message sent the way the page sends it (a saved chat, a message id, a socket session): the
    chat offers its tools natively, runs the stub's calls in the background and saves the answer."""
    user, answer = str(uuid.uuid4()), str(uuid.uuid4())
    question = {'id': user, 'parentId': None, 'childrenIds': [answer], 'role': 'user', 'content': prompt,
                'timestamp': int(time.time())}
    reply = {'id': answer, 'parentId': user, 'childrenIds': [], 'role': 'assistant', 'content': '', 'model': MODEL,
             'timestamp': int(time.time())}
    status, body = chat.call('POST', '/api/v1/chats/new', {'chat': {
        'title': prompt, 'models': [MODEL], 'messages': [question, reply],
        'history': {'messages': {user: question, answer: reply}, 'currentId': answer}}})
    chat_id = body.get('id') if isinstance(body, dict) else None
    check(status == 200 and chat_id, f'a chat for {expected}: {status} {text_of(body)[:200]}')
    if not chat_id:
        return
    before = len([p for k, p, _ in chat.stub.seen if k == 'TOOL'])
    asked = {'model': MODEL, 'stream': True, 'chat_id': chat_id, 'id': answer, 'session_id': 'test-chat-bundle',
             'features': {'web_search': True}, 'params': {}, 'tool_ids': ['write_file'],
             'messages': [{'role': 'user', 'content': prompt}],
             'background_tasks': {'title_generation': True, 'tags_generation': True, 'follow_up_generation': True}}
    status, body = chat.call('POST', '/api/chat/completions', asked, timeout=180)
    check(status == 200 and isinstance(body, dict) and body.get('status'), f'{prompt!r}: {status} {text_of(body)[:300]}')
    content, done = '', False
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline and not done:
        time.sleep(0.5)
        status, body = chat.call('GET', f'/api/v1/chats/{chat_id}')
        saved = ((body.get('chat') or {}).get('history') or {}).get('messages', {}) if isinstance(body, dict) else {}
        message = saved.get(answer) or {}
        content, done = message.get('content') or '', bool(message.get('done'))
    called = [p for k, p, _ in chat.stub.seen if k == 'TOOL'][before:]
    check(called[:len(expected)] == list(expected), f'{prompt!r}: native tool calls run {called}, expected {list(expected)} first')
    check(done and (SENTENCE in content or not answered), f'{prompt!r}: the answer was saved: {done} {content[-300:]!r}')


def exercise(chat, check):
    """Every call Earendel makes, in order; `check(condition, message)` records each result."""
    status, page = chat.call('GET', '/')
    check(status == 200 and b'<html' in (page if isinstance(page, bytes) else b''), f'the page: {status}')
    check(chat.call('GET', '/static/loader.js')[0] == 200, 'loader.js')
    status, body = chat.call('POST', '/api/v1/auths/signin',
                             {'email': chat.env['WEBUI_ADMIN_EMAIL'], 'password': chat.env['WEBUI_ADMIN_PASSWORD']})
    token = body.get('token') if isinstance(body, dict) else None
    check(status == 200 and token, f'sign-in: {status} {str(body)[:200]}')
    if not token:
        return
    chat.token = token
    code, output = chat.pin()
    check(code == 0, f'earendel-setup pin-chat-models: exit {code} {output[-600:]}')
    status, body = chat.call('GET', '/api/models')
    ids = [m.get('id') for m in body.get('data', [])] if isinstance(body, dict) else []
    check(status == 200 and MODEL in ids, f'models: {status} {ids}')
    status, body = chat.call('GET', '/api/v1/tools/')
    tools = [t.get('id') for t in body] if isinstance(body, list) else []
    check(status == 200 and tools, f'tools pinned: {status} {tools}')
    status, body = chat.call('GET', '/api/v1/functions/')
    functions = [f.get('id') for f in body] if isinstance(body, list) else []
    check(status == 200 and len(functions) >= 2, f'filters pinned: {status} {functions}')
    for path in ('/api/config', '/api/v1/retrieval/config', '/api/v1/users/user/settings', '/api/v1/auths/admin/config',
                 '/api/v1/models/all', '/api/v1/audio/config', '/api/v1/chats/pinned', '/api/v1/chats/archived'):
        status, body = chat.call('GET', path)
        check(status == 200, f'{path}: {status} {text_of(body)[:200]}')
    messages = [{'role': 'user', 'content': 'Say the sentence.'}]
    status, body = chat.call('POST', '/api/chat/completions', {'model': MODEL, 'messages': messages, 'stream': False})
    check(status == 200 and SENTENCE in text_of(body), f'chat completion: {status} {text_of(body)[:300]}')
    status, body = chat.call('POST', '/api/chat/completions', {'model': MODEL, 'messages': messages, 'stream': True})
    check(status == 200 and 'stub engine' in text_of(body), f'streamed completion: {status} {text_of(body)[:300]}')
    tools_chat(chat, check, 'Search the web for the harbour opening hours.', ('search_web', 'fetch_url'))
    check(chat.seen('POST', '/earendel/web/search'), "the host's web search route was called")
    check(chat.seen('GET', '/page.html'), 'fetch_url loaded the page')
    tools_chat(chat, check, 'Create a file note.txt that says the harbour opens at dawn.', ('write_file',), answered=False)
    status, body = chat.call('GET', '/api/v1/files/?content=false')
    items = body.get('items', []) if isinstance(body, dict) else []
    names = [f.get('filename') or (f.get('meta') or {}).get('name') for f in items]
    check(status == 200 and any(n and n.endswith('note.txt') for n in names), f'write_file stored the file: {status} {names}')
    uploads = {
        'notes.txt': (b'Earendel keeps the bundled chat lean. The harbour code is 4417.', 'text/plain'),
        'readme.md': (b'# Lean\n\nThe chat reads **Markdown**.\n', 'text/markdown'),
        'page.html': (f'<html><body><p>{PAGE_TEXT}</p></body></html>'.encode(), 'text/html'),
        'cities.csv': (b'city,people\nTurin,850000\nMilan,1350000\n', 'text/csv'),
        'cities.xlsx': (xlsx_bytes(), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
        'cities.xls': (xls_bytes([['city', 'people'], ['Turin', 850000]]), 'application/vnd.ms-excel'),
        'letter.docx': (docx_bytes('The bundled chat reads this letter.'),
                        'application/vnd.openxmlformats-officedocument.wordprocessingml.document'),
        'slides.pptx': (pptx_bytes(chat.python, chat.site, 'The bundled chat reads this slide.'),
                        'application/vnd.openxmlformats-officedocument.presentationml.presentation'),
        'page.pdf': (pdf_bytes('The bundled chat reads this page.'), 'application/pdf'),
    }
    files = {}
    for name, (content, mime) in uploads.items():
        if content is None:
            check(False, f'{name}: the bundle could not write the fixture')
            continue
        status, body = chat.upload(name, content, mime)
        if not (status == 200 and isinstance(body, dict) and body.get('id')):
            check(False, f'upload {name}: {status} {text_of(body)[:300]}')
            continue
        files[name] = body['id']
        status, body = chat.call('GET', f"/api/v1/files/{files[name]}")
        data = (body.get('data') or {}) if isinstance(body, dict) else {}
        check(status == 200 and data.get('status') == 'completed' and (data.get('content') or '').strip(),
              f"upload and read {name}: {status} {str(data)[:300]}")
    status, body = chat.upload('pixel.png', png_bytes(), 'image/png')
    check(status == 200 and isinstance(body, dict) and body.get('id'), f'upload an image: {status} {text_of(body)[:300]}')
    if isinstance(body, dict) and body.get('id'):
        check(chat.call('GET', f"/api/v1/files/{body['id']}/content")[0] == 200, 'the image is served back')
    if 'notes.txt' in files:
        asked = {'model': MODEL, 'stream': False, 'messages': [{'role': 'user', 'content': 'What is the harbour code?'}],
                 'files': [{'type': 'file', 'id': files['notes.txt'], 'name': 'notes.txt'}]}
        status, body = chat.call('POST', '/api/chat/completions', asked, timeout=180)
        check(status == 200 and '4417' in text_of(body), f'completion with a small file, whole: {status} {text_of(body)[:300]}')
    # Past WHOLE_FILE_CHARS (context_budget.py) a file is searched: the question is embedded by the
    # engine and Chroma returns the pieces.
    big = ''.join(f'Paragraph {n}: the ledger of the harbour, page {n}. The harbour code is 4417.\n\n' for n in range(2600))
    status, body = chat.upload('ledger.txt', big.encode(), 'text/plain')
    ledger = body.get('id') if isinstance(body, dict) else None
    check(status == 200 and ledger and len(big) > 160_000, f'upload a large file: {status} {len(big)} chars')
    if ledger:
        before = len(chat.seen('POST', '/api/embed'))
        asked = {'model': MODEL, 'stream': False, 'messages': [{'role': 'user', 'content': 'What is the harbour code?'}],
                 'files': [{'type': 'file', 'id': ledger, 'name': 'ledger.txt'}]}
        status, body = chat.call('POST', '/api/chat/completions', asked, timeout=300)
        text = text_of(body)
        check(status == 200 and '4417' in text and '"distances"' in text,
              f'completion with a large file, searched in the vector store: {status} {text[:300]}')
        check(len(chat.seen('POST', '/api/embed')) > before, 'the question was embedded by the engine')
    title = f'Lean bundle {uuid.uuid4().hex[:6]}'
    saved = {'chat': {'title': title, 'models': [MODEL], 'messages': [
        {'id': 'u1', 'role': 'user', 'content': 'harbour code'},
        {'id': 'a1', 'parentId': 'u1', 'role': 'assistant', 'content': SENTENCE}]}}
    status, body = chat.call('POST', '/api/v1/chats/new', saved)
    check(status == 200 and isinstance(body, dict) and body.get('id'), f'save a chat: {status} {text_of(body)[:200]}')
    if isinstance(body, dict) and body.get('id'):
        check(chat.call('GET', f"/api/v1/chats/{body['id']}")[0] == 200, 'open the saved chat')
    status, body = chat.call('GET', '/api/v1/chats/search?text=Lean%20bundle')
    titles = [c.get('title') for c in body] if isinstance(body, list) else []
    check(status == 200 and title in titles, f'history search: {status} {titles}')
    status, body = chat.call('GET', '/api/v1/chats/?page=1')
    check(status == 200 and isinstance(body, list), f'chat list: {status}')
    if chat.voice:
        boundary = uuid.uuid4().hex
        raw = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="speech.wav"\r\n'
               f'Content-Type: audio/wav\r\n\r\n').encode() + wav_bytes() + f'\r\n--{boundary}--\r\n'.encode()
        status, body = chat.call('POST', '/api/v1/audio/transcriptions', raw=raw, timeout=120,
                                 headers={'Content-Type': f'multipart/form-data; boundary={boundary}'})
        check(status == 200 and VOICE_TEXT in text_of(body), f'dictation through the engine: {status} {text_of(body)[:300]}')
        status, body = chat.call('POST', '/api/v1/audio/speech', {'input': 'Read this aloud.', 'voice': 'default'}, timeout=120)
        check(status == 200 and isinstance(body, bytes) and body[:4] == b'RIFF', f'speech through the engine: {status} {text_of(body)[:200]}')


def host_env_keys():
    """Every literal key chat_server.rs's child_env sets."""
    source = (ROOT / 'host/crates/host/src/chat_server.rs').read_text()
    body = source[source.index('pub fn child_env'):source.index('pub fn pin_saved_settings')]
    return set(re.findall(r'set\("([A-Z_]+)"', body))


class ChatBundle(unittest.TestCase):
    def test_the_harness_sets_what_the_host_sets(self):
        """The harness is only proof while its environment is the host's (it lacked PATH once)."""
        site = '/b/site-packages'
        ours = set(child_env('/h', '/d', site, 'http://s', True)) | set(child_env('/h', '/d', site, 'http://s', False))
        missing = host_env_keys() - ours - set(NOT_SET_HERE)
        self.assertEqual(missing, set(), 'chat_server.rs sets these and tests/test_chat_bundle.py does not')

    def run_bundle(self, voice):
        resources = os.environ.get(BUNDLE_ENV)
        if not resources:
            self.skipTest(f'{BUNDLE_ENV} is not set: no built chat bundle to start')
        chat = Chat(resources, voice)
        try:
            chat.start()
            failures = []
            exercise(chat, lambda ok, message: ok or failures.append(message))
            self.assertEqual(failures, [], chat.tail())
        finally:
            chat.stop()

    def test_the_bundled_chat_answers_what_earendel_uses_with_the_voice(self):
        self.run_bundle(voice=True)

    def test_the_bundled_chat_answers_what_earendel_uses_without_the_voice(self):
        self.run_bundle(voice=False)


def main(argv):
    """`test_chat_bundle.py <Resources> [--trace-imports <prefix>]`: both runs, each check printed."""
    resources = argv[1]
    prefix = argv[argv.index('--trace-imports') + 1] if '--trace-imports' in argv else None
    failed = 0
    for voice in (True, False):
        name = 'voice' if voice else 'novoice'
        trace = os.path.abspath(f'{prefix}-{name}.tsv') if prefix else None
        chat = Chat(resources, voice, trace=trace)
        failures = []

        def check(ok, message):
            print(('ok    ' if ok else 'FAIL  ') + message.splitlines()[0][:220])
            if not ok:
                failures.append(message)

        try:
            chat.start()
            print(f'[{name}] ready in {chat.ready_s:.1f} s')
            exercise(chat, check)
            time.sleep(2 if trace else 0)
        finally:
            if failures:
                print(chat.tail())
            chat.stop()
        print(f'[{name}] {len(failures)} failure(s)')
        failed += len(failures)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))

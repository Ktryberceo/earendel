"""EAR-003/004 portable runner. Synthetic inputs only; no automatic remote transfer.

Owned by the task-loop event loop. Backend uses the production completion,
context, tool, artifact and cancellation path, never a separate inference API.
"""
import argparse
import asyncio
import base64
from collections import Counter
import csv
import datetime
import hashlib
import io
import json
import math
import os
import platform
from pathlib import Path
import re
import statistics
import struct
import subprocess
import tempfile
import time
import uuid
import urllib.request
import zipfile
import zlib

import runtime_diagnostics as diagnostics
from chat_context import CHAT_MODELS

FIXTURES = Path(__file__).with_name('verification-fixtures')
SUITE = json.loads((FIXTURES / 'quick-v1.json').read_text())
SUITES = {'quick': SUITE, 'extended': json.loads((FIXTURES / 'extended-v1.json').read_text())}
OUTCOMES = ('passed', 'failed', 'skipped', 'cancelled', 'timed_out', 'unobservable')
LIMITS = ['backend integration only', 'native rendering unobservable',
          'native download dialogs unobservable', 'other Mac unobservable',
          'background startup blank window not diagnosed', 'sleep/restart/login not tested',
          'idle samples establish only the observed intervals, not sleep/wake',
          'external Ollama clients are not observable by the Earendel task registry']


def directory():
    return Path.home() / 'Library/Application Support/Earendel/Verification'


def atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.parent.is_symlink() or path.is_symlink(): raise OSError('unsafe destination')
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.verification-')
    try:
        with os.fdopen(fd, 'wb') as out: out.write(data)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def memory_admission():
    """Conservative macOS observation, fail closed when unavailable. No eviction."""
    try:
        pressure = int(subprocess.check_output(['sysctl', '-n', 'kern.memorystatus_vm_pressure_level'], timeout=2))
        stats = subprocess.check_output(['vm_stat'], text=True, timeout=2)
        page = int(re.search(r'page size of (\d+) bytes', stats)[1])
        available = page * sum(int(re.search(r'Pages '+n+r':\s+(\d+)', stats)[1])
                               for n in ('free', 'inactive', 'speculative'))
        return {'allowed': pressure == 1 and available >= 2 * 1024**3,
                'pressure_level': pressure, 'reclaimable_bytes': available}
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return {'allowed': False, 'pressure_level': None, 'reclaimable_bytes': None}


def red_png():
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 128, 128, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress((b'\0'+b'\xff\0\0'*128)*128)) + chunk(b'IEND', b'')


def pdf_text(payload):
    """Validate Earendel's uncompressed PDF writer format, including xref/streams.

    Intentionally narrow: unsupported formats fail, never pass on a magic header.
    """
    if not payload.startswith(b'%PDF-1.4\n') or not payload.rstrip().endswith(b'%%EOF'): raise ValueError('pdf')
    start = re.search(rb'startxref\s+(\d+)\s+%%EOF\s*$', payload)
    if not start: raise ValueError('xref')
    table = payload[int(start[1]):]
    head = re.match(rb'xref\n0 (\d+)\n0000000000 65535 f \n', table)
    if not head: raise ValueError('xref')
    entries = table[head.end():].split(b'\n')
    objects = {}
    for number, entry in enumerate(entries[:int(head[1])-1], 1):
        if not re.fullmatch(rb'\d{10} 00000 n ', entry): raise ValueError('xref')
        offset = int(entry[:10]); prefix = f'{number} 0 obj\n'.encode()
        if not payload[offset:].startswith(prefix): raise ValueError('object')
        objects[number] = payload[offset+len(prefix):].split(b'\nendobj', 1)[0]
    trailer = re.search(rb'trailer\n<< /Size (\d+) /Root (\d+) 0 R >>\nstartxref', table)
    if not trailer or int(trailer[1]) != len(objects)+1 or int(trailer[2]) != 1: raise ValueError('trailer')
    if b'/Type /Catalog' not in objects.get(1, b'') or b'/Type /Pages' not in objects.get(2, b''): raise ValueError('pages')
    if b'/Pages 2 0 R' not in objects[1]: raise ValueError('catalog')
    kids = re.search(rb'/Kids \[(.*?)\]', objects[2])
    page_ids = {number for number,obj in objects.items() if b'/Type /Page ' in obj}
    if not kids or {int(n) for n in re.findall(rb'(\d+) 0 R', kids[1])} != page_ids: raise ValueError('page tree')
    pages = [o for o in objects.values() if b'/Type /Page ' in o]
    count = re.search(rb'/Count (\d+)', objects[2])
    if not pages or not count or int(count[1]) != len(pages): raise ValueError('pages')
    text = []
    for page in pages:
        font = re.search(rb'/F1 (\d+) 0 R', page)
        if b'/Parent 2 0 R' not in page or not font or b'/Type /Font' not in objects.get(int(font[1]),b''): raise ValueError('page resources')
        content = re.search(rb'/Contents (\d+) 0 R', page)
        stream = objects.get(int(content[1]), b'') if content else b''
        match = re.fullmatch(rb'<< /Length (\d+) >>\nstream\n(.*)\nendstream', stream, re.S)
        if not match or len(match[2]) != int(match[1]): raise ValueError('stream')
        if not match[2].startswith(b'BT\n') or not match[2].endswith(b'\nET'): raise ValueError('text')
        for literal in re.findall(rb'\(((?:\\.|[^()\\])*)\) Tj', match[2]):
            text.append(re.sub(rb'\\([\\()])', rb'\1', literal).decode('latin-1'))
    return '\n'.join(text)


def normalized(text):
    text = text.strip()
    if text.startswith('```'):
        text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text)
    return text.strip().rstrip('.')


def timing(values):
    return {'n': len(values), 'median_ms': statistics.median(values) if values else None,
            'min_ms': min(values) if values else None, 'max_ms': max(values) if values else None,
            'stdev_ms': statistics.stdev(values) if len(values) > 1 else None}


def suite_for(raw):
    return next((s for s in SUITES.values() if s['version'] == raw.get('suite')), SUITE)


def plan(suite):
    return {'total_cases': len(suite['cases']), 'repetitions': suite.get('repetitions', 1),
            'timeout_sum_seconds': sum(c['timeout'] for c in suite['cases']),
            'idle_seconds': [c.get('idle_seconds', 3) for c in suite['cases'] if c.get('idle')],
            'suite_sha256': hashlib.sha256(json.dumps(suite, sort_keys=True).encode()).hexdigest()}


def grouped_timings(rows):
    # Never combine unlike cases, models or outcomes. Each group retains raw samples.
    groups = {}
    for r in rows:
        key = (r.get('case_id', r['id']), r.get('model', 'unobservable'), r['outcome'], r.get('planned_idle_seconds',0))
        group = groups.setdefault(key, {'case_id':key[0], 'model':key[1], 'outcome':key[2],
                                       'planned_idle_seconds':key[3], 'samples':[]})
        if r.get('elapsed_ms') is not None:
            group['samples'].append({'repetition':r.get('repetition',1), 'elapsed_ms':r['elapsed_ms']})
    return [{**g, **timing([s['elapsed_ms'] for s in g['samples']])} for g in groups.values()]


def clean_report(raw):
    """Second privacy boundary on export: never trust extra fields in a saved file."""
    suite = suite_for(raw)
    definitions = {c['id']:c for c in suite['cases']}
    allowed_ids = set(definitions)
    reasons = {'deterministic_match','stop','user_activity','window_closed','run_budget','case_timeout',
        'backend_error','runner_error','cleanup_error','stop_unacknowledged','interrupted',
        'not_completed_at_export','memory_unavailable','model_unavailable','tool_unavailable',
        'residency_unavailable','completed_before_stop','message_unavailable','backend_not_succeeded',
        'artifact_receipt_or_bytes','artifact_retrieval','artifact_changed','artifact_content',
        'duplicate_replay','deterministic_mismatch','resource_release_failed'}
    def number(value):
        return value if type(value) in (int,float) and math.isfinite(value) and 0 <= value < 1e18 else None
    run = raw.get('run_id')
    if not isinstance(run,str) or not re.fullmatch('[a-f0-9]{32}',run): raise ValueError('run')
    result = {'schema':2,'suite':suite['version'], 'profile':suite.get('profile','quick'), 'plan':plan(suite),'run_id':run,
        'state':raw.get('state') if raw.get('state') in ('running','finished','cancelled','error') else 'error',
        'coverage':LIMITS, 'configuration':diagnostics.clean(raw.get('configuration',{})),
        'budget_seconds':suite['budget_seconds'],'active_case':raw.get('active_case') if raw.get('active_case') in allowed_ids else None,
        'cases':[], 'total_cases':len(suite['cases'])}
    for key in ('started_at','finished_at','elapsed_ms'): result[key] = number(raw.get(key))
    memory = raw.get('memory_admission',{})
    result['memory_admission'] = {k:number(memory.get(k)) for k in ('pressure_level','reclaimable_bytes')}
    result['memory_admission']['allowed'] = memory.get('allowed') is True
    result['cleanup'] = raw.get('cleanup') if raw.get('cleanup') in ('released','runner_error','cleanup_error','stop_unacknowledged','resource_release_failed') else 'unobservable'
    comparison = raw.get('comparison', {})
    result['comparison'] = {k:v for k,v in comparison.items() if
        (k == 'architecture' and v in ('arm64','x86_64')) or
        (k in ('physical_memory_bytes','cpu_count') and number(v) is not None) or
        (k == 'ollama_version' and isinstance(v,str) and re.fullmatch(r'\d+(?:\.\d+){1,3}',v))}
    result['comparison']['model_digests'] = {k:v for k,v in comparison.get('model_digests',{}).items()
        if k in CHAT_MODELS[:2] and isinstance(v,str) and re.fullmatch(r'(?:sha256:)?[a-f0-9]{64}',v)}
    for row in raw.get('cases',[]):
        case = {'id':row.get('id') if row.get('id') in allowed_ids else 'unknown',
            'outcome':row.get('outcome') if row.get('outcome') in OUTCOMES else 'unobservable',
            'reason':row.get('reason') if row.get('reason') in reasons else 'interrupted',
            'elapsed_ms':number(row.get('elapsed_ms')), 'timeout_seconds':number(row.get('timeout_seconds'))}
        definition = definitions.get(case['id'], {})
        case.update(case_id=definition.get('case_id',case['id']), repetition=definition.get('repetition',1),
                    planned_idle_seconds=definition.get('idle_seconds',3) if definition.get('idle') else 0,
                    model=CHAT_MODELS[1] if definition.get('medium') else CHAT_MODELS[0])
        evidence = row.get('evidence',{}); clean = {}
        for key in ('bytes','artifacts','fixture_bytes','sample_count','idle_seconds','stop_ms'):
            if number(evidence.get(key)) is not None: clean[key] = number(evidence[key])
        for key in ('matched','duplicate_replay','resident_before','resident_after','stop_acknowledged'):
            if type(evidence.get(key)) is bool: clean[key] = evidence[key]
        for key,size in (('sha256',64),('fixture_sha256',64),('request_id',32)):
            if isinstance(evidence.get(key),str) and re.fullmatch('[a-f0-9]{'+str(size)+'}',evidence[key]): clean[key] = evidence[key]
        if evidence.get('model') in CHAT_MODELS[:2]: clean['model'] = evidence['model']
        case['evidence'] = clean
        case['resource_samples'] = [diagnostics.clean(sample) for sample in row.get('resource_samples', [])[:100]]
        result['cases'].append(case)
    result['active_resource_samples'] = [diagnostics.clean(s) for s in raw.get('active_resource_samples',[])[:100]]
    result['active_repetition'] = number(raw.get('active_repetition'))
    result['timing_groups'] = grouped_timings(result['cases'])
    result['counts'] = dict(Counter(r['outcome'] for r in result['cases']))
    return result


def export_run(run_id, destination, root=None, store=None):
    if not re.fullmatch('[a-f0-9]{32}', run_id): raise ValueError('run')
    root = Path(root) if root else directory()
    source = root / run_id / 'report.json'
    if source.is_symlink(): raise OSError('unsafe report')
    report = clean_report(json.loads(source.read_text()))
    seen = {r['id'] for r in report['cases']}
    for case in suite_for(report)['cases']:
        if case['id'] not in seen:
            report['cases'].append(Runner.row(case, 'unobservable', 'not_completed_at_export'))
    report['counts'] = dict(Counter(r['outcome'] for r in report['cases']))
    report['timing_groups'] = grouped_timings(report['cases'])
    # Export only the generated allowlisted report and EAR-002's filtered events.
    # Synthetic artifacts stay in the test workspace, never in diagnostics exports.
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        diag = Path(tmp) / 'diagnostics.zip'
        (store or diagnostics.STORE).export(diag, run_id)
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as archive:
            with zipfile.ZipFile(diag) as incoming:
                for name in incoming.namelist(): archive.writestr('diagnostics/'+name, incoming.read(name))
            archive.writestr('report.json', json.dumps(report, indent=2))
            rows = io.StringIO(); writer = csv.DictWriter(rows, fieldnames=['id','case_id','model','repetition','planned_idle_seconds','outcome','reason','elapsed_ms','timeout_seconds'])
            writer.writeheader(); writer.writerows({k:r.get(k) for k in writer.fieldnames} for r in report['cases'])
            archive.writestr('cases.csv', rows.getvalue())
            archive.writestr('LEGGIMI.txt', readable(report))
        atomic(destination, out.getvalue())


def readable(report):
    return ('Verifica Earendel — profilo ' + report.get('profile','quick') + '\n' + report['suite'] + '\n' +
            f"Stato: {report['state']}; run: {report['run_id']}\n" +
            '\n'.join(f"{r['id']}: {r['outcome']} ({r['reason']}); ms={r.get('elapsed_ms')}" for r in report['cases']) +
            '\n\nTempi osservati (n, mediana, min, max, deviazione campionaria):\n' + json.dumps(report.get('timing_groups', []), indent=2) +
            '\n\n' + '\n'.join(LIMITS) + '\nNessun invio automatico. Nessun testo di chat o documento nel report.\n')


class CaseResult(Exception):
    def __init__(self, outcome, reason): self.outcome, self.reason = outcome, reason


class Runner:
    def __init__(self, backend, root=None, suite=None):
        self.backend = backend
        self.root = Path(root) if root else directory()
        self.suite = suite or SUITE
        self.task = None; self.report = None; self.stop_reason = None
        self.owner = None; self.starting = False

    @property
    def busy(self): return self.starting or (self.task is not None and not self.task.done())

    async def start(self, auth, owner, profile=None):
        if profile is not None and (not isinstance(profile, str) or profile not in SUITES): return 400, {'reason':'invalid_profile'}
        if self.busy or self.backend.busy(): return 409, {'reason':'runtime_busy'}
        if profile is not None: self.suite = SUITES[profile]
        self.starting = True
        self.stop_reason = None
        try:
            memory = await asyncio.to_thread(memory_admission)
            if not memory['allowed']: return 409, {'reason':'memory_unavailable'}
            if not await self.backend.available(auth): return 409, {'reason':'runtime_busy_or_unobservable'}
            if self.backend.busy() or self.stop_reason == 'user_activity': return 409, {'reason':'runtime_busy'}
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            if self.root.is_symlink(): raise OSError('unsafe workspace')
            self.root.chmod(0o700)
            self.owner = owner; self.stop_reason = None
            run_id = uuid.uuid4().hex
            self.report = {'schema':2, 'suite':self.suite['version'], 'run_id':run_id,
                           'profile':self.suite.get('profile','quick'), 'plan':plan(self.suite),
                           'total_cases':len(self.suite['cases']), 'active_repetition':None,
                           'state':'running', 'started_at':time.time(), 'elapsed_ms':0,
                           'active_case':None, 'budget_seconds':self.suite['budget_seconds'],
                           'configuration':diagnostics.identifiers(), 'memory_admission':memory,
                           'coverage':LIMITS, 'cases':[], 'timing_groups':[]}
            self.started = time.monotonic()
            self.save()
            self.backend.defer_lease = False
            self.task = asyncio.create_task(self.run(auth))
            return 202, self.status()
        finally: self.starting = False

    def status(self):
        if not self.report: return {'state':'idle'}
        result = dict(self.report)
        result['cleanup_pending'] = self.backend.unsafe
        if self.busy: result['elapsed_ms'] = round((time.monotonic()-self.started)*1000, 3)
        return result

    def save(self):
        self.report['elapsed_ms'] = round((time.monotonic()-self.started)*1000, 3)
        self.report['counts'] = dict(Counter(r['outcome'] for r in self.report['cases']))
        self.report['timing_groups'] = grouped_timings(self.report['cases'])
        folder = self.root / self.report['run_id']
        atomic(folder / 'report.json', json.dumps(self.report, indent=2).encode())
        atomic(folder / 'LEGGIMI.txt', readable(self.report).encode())

    def sample(self, observation):
        self.samples.append({**diagnostics.clean(observation), 'elapsed_ms':round((time.monotonic()-self.started)*1000,3)})
        diagnostics.STORE.emit({**observation, 'validation_run_id':self.report['run_id'], 'session_id':diagnostics.SESSION})
        self.report['active_resource_samples'] = self.samples
        self.save()

    async def stop(self, reason='stop'):
        if not self.busy:
            return await self.backend.stop() if self.backend.unsafe else True
        self.stop_reason = reason
        if reason == 'user_activity': self.backend.defer_lease = True
        if self.starting: return True
        return await self.backend.stop()

    async def run(self, auth):
        failure = None
        try:
            if hasattr(self.backend, 'comparison'):
                self.report['comparison'] = await asyncio.to_thread(self.backend.comparison)
            await self.backend.open(auth, self.report['run_id'])
            deadline = self.started + self.suite['budget_seconds']
            for case in self.suite['cases']:
                if self.stop_reason:
                    self.report['cases'].append(self.row(case, 'unobservable' if failure else 'cancelled', self.stop_reason)); continue
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self.report['cases'].append(self.row(case, 'timed_out', 'run_budget')); continue
                self.report['active_case'] = case['id']
                self.report['active_repetition'] = case.get('repetition',1)
                self.samples = []; self.report['active_resource_samples'] = []; self.save()
                started = time.monotonic(); evidence = {}
                try:
                    evidence = await asyncio.wait_for(self.backend.execute(case, self), min(case['timeout'], remaining))
                    outcome, reason = 'passed', 'deterministic_match'
                except CaseResult as result:
                    outcome, reason = result.outcome, result.reason
                    if outcome == 'cancelled' and not await self.backend.stop():
                        reason = 'stop_unacknowledged'
                        outcome = 'failed'
                    if reason == 'stop_unacknowledged':
                        failure = reason
                        self.stop_reason = reason
                except asyncio.TimeoutError:
                    outcome, reason = 'timed_out', 'case_timeout'
                    if not await self.backend.stop():
                        self.stop_reason = failure = 'stop_unacknowledged'
                except Exception:
                    outcome, reason = 'failed', 'backend_error'
                    if not await self.backend.stop():
                        self.stop_reason = failure = 'stop_unacknowledged'
                if not failure and not await self.backend.release_resources():
                    outcome, reason = 'failed', 'resource_release_failed'
                    failure = 'resource_release_failed'
                    self.stop_reason = 'resource_release_failed'
                if self.stop_reason and not failure: outcome, reason = 'cancelled', self.stop_reason
                row = self.row(case, outcome, reason, round((time.monotonic()-started)*1000, 3))
                row['evidence'] = evidence
                row['resource_samples'] = self.samples
                self.report['cases'].append(row); self.save()
        except Exception:
            failure = 'runner_error'
        finally:
            try:
                stopped = await self.backend.close()
                if not stopped: failure = 'stop_unacknowledged'
            except Exception: failure = 'cleanup_error'
            seen = {r['id'] for r in self.report['cases']}
            for case in self.suite['cases']:
                if case['id'] not in seen: self.report['cases'].append(self.row(case, 'cancelled' if self.stop_reason else 'unobservable', self.stop_reason or failure or 'interrupted'))
            self.report['active_case'] = None
            self.report['active_repetition'] = None
            self.report['state'] = 'error' if failure else ('cancelled' if self.stop_reason else 'finished')
            self.report['cleanup'] = failure or 'released'
            self.report['finished_at'] = time.time()
            self.save()
            self.owner = None

    @staticmethod
    def row(case, outcome, reason, elapsed=None):
        return {'id':case['id'], 'case_id':case.get('case_id',case['id']), 'repetition':case.get('repetition',1),
                'planned_idle_seconds':case.get('idle_seconds',3) if case.get('idle') else 0,
                'model':CHAT_MODELS[1] if case.get('medium') else CHAT_MODELS[0], 'outcome':outcome, 'reason':reason, 'elapsed_ms':elapsed, 'timeout_seconds':case['timeout']}


class LocalSocket:
    """Small bounded Socket.IO receiver for the installed websocket-only backend.

    Same Engine.IO handshake as the existing delivery probe; no dependency,
    browser, Accessibility access or stored token required.
    """
    async def open(self, upstream, token):
        self.reader, self.writer = await asyncio.open_connection(*upstream)
        key = base64.b64encode(os.urandom(16)).decode()
        self.writer.write((f'GET /ws/socket.io/?EIO=4&transport=websocket HTTP/1.1\r\n'
            f'Host: {upstream[0]}:{upstream[1]}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
            f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n').encode())
        await self.writer.drain()
        head = await self.reader.readuntil(b'\r\n\r\n')
        accept = base64.b64encode(hashlib.sha1((key+'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest())
        if b' 101 ' not in head.split(b'\r\n')[0] or accept not in head: raise RuntimeError('handshake')
        if not (await self.receive()).startswith('0'): raise RuntimeError('engine')
        await self.send('40'+json.dumps({'token':token}))
        while True:
            packet = await self.receive()
            if packet == '2': await self.send('3')
            elif packet.startswith('40'): return json.loads(packet[2:])['sid']
            elif packet.startswith('44'): raise RuntimeError('auth')

    async def send(self, text, opcode=1):
        payload = text.encode() if isinstance(text, str) else text
        mask = os.urandom(4); size = len(payload)
        header = bytes([0x80 | opcode])
        header += (bytes([0x80 | size]) if size < 126 else bytes([0xfe])+struct.pack('>H',size)
                   if size < 65536 else bytes([0xff])+struct.pack('>Q',size))
        self.writer.write(header + mask + bytes(v ^ mask[i%4] for i,v in enumerate(payload)))
        await self.writer.drain()

    async def receive(self):
        chunks = bytearray()
        while True:
            a,b = await self.reader.readexactly(2)
            size = b & 127
            if size == 126: size = struct.unpack('>H',await self.reader.readexactly(2))[0]
            elif size == 127: size = struct.unpack('>Q',await self.reader.readexactly(8))[0]
            if b & 128 or size + len(chunks) > 16*1024*1024: raise RuntimeError('frame')
            payload = await self.reader.readexactly(size)
            opcode = a & 15
            if opcode == 8: raise RuntimeError('closed')
            if opcode == 9:
                await self.send(payload, 10); continue
            if opcode == 10: continue
            if opcode not in (0,1,2): raise RuntimeError('opcode')
            chunks.extend(payload)
            if a & 128: return chunks.decode()

    async def drain(self):
        while True:
            packet = await self.receive()
            if packet == '2': await self.send('3')

    async def close(self):
        if getattr(self, 'writer', None):
            self.writer.close()
            await self.writer.wait_closed()


def prototype_fixture_matches(payload, contract, expected):
    """Independent semantic oracle for frozen synthetic frontend briefs."""
    from frontend_prototype import verify_prototype
    if not verify_prototype(payload, contract) or not isinstance(expected, dict):
        return False
    try:
        data = json.loads(re.search(r'<script id="earendel-prototype" type="application/json">(.*?)</script>', payload.decode(), re.S).group(1))['spec']
        if data['title'] != expected['title'] or data['layout'] != expected['layout'] or len(data['items']) != len(expected['items']):
            return False
        return all(all(actual.get(key) == value for key, value in wanted.items())
                   for actual, wanted in zip(data['items'], expected['items']))
    except (ValueError, TypeError, KeyError, AttributeError, UnicodeError):
        return False


class Backend:
    def __init__(self, loop):
        self.loop = loop
        self.headers = {}; self.run_id = None; self.chat_id = None
        self.window = str(uuid.uuid4()); self.forward = None; self.turn = None
        self.poll_task = None; self.engine_sid = None; self.sid = None
        self.history = []; self.parent = None; self.unsafe = False; self.touched = set(); self.defer_lease = False
        self.stop_lock = asyncio.Lock()

    def busy(self):
        return self.unsafe or any(self.loop.turn_busy(t) for t in self.loop.ACTIVE.values())

    @staticmethod
    def comparison():
        result = {'architecture':platform.machine(), 'cpu_count':os.cpu_count(), 'model_digests':{}}
        try: result['physical_memory_bytes'] = int(subprocess.check_output(['sysctl','-n','hw.memsize'], timeout=2))
        except (OSError, ValueError, subprocess.SubprocessError): pass
        for endpoint in ('version','tags'):
            try:
                with urllib.request.urlopen('http://127.0.0.1:11434/api/'+endpoint, timeout=2) as response: data=json.load(response)
                if endpoint == 'version':
                    version=data.get('version','')
                    if re.fullmatch(r'\d+(?:\.\d+){1,3}', version): result['ollama_version']=version
                else:
                    result['model_digests']={m['name']:m['digest'] for m in data.get('models',[]) if m.get('name') in CHAT_MODELS[:2]
                        and re.fullmatch(r'(?:sha256:)?[a-f0-9]{64}',m.get('digest',''))}
            except (OSError, ValueError, KeyError, TypeError): pass
        return result

    async def request(self, method, path, body=None):
        status, _, data = await self.loop.exchange(method, path, self.headers,
            None if body is None else json.dumps(body).encode())
        if status != 200: raise RuntimeError('backend')
        return json.loads(data) if data else {}

    async def available(self, auth):
        status, _, raw = await self.loop.exchange('GET', '/api/tasks', auth, None, timeout=3)
        if status != 200: return False
        try: return json.loads(raw).get('tasks') == []
        except ValueError: return False

    async def open(self, auth, run_id):
        self.headers = {**auth, 'content-type':'application/json', self.loop.WINDOW_HEADER:self.window}
        self.run_id = run_id; self.chat_id = None; self.history = []; self.parent = None; self.touched = set()
        self.turn = None; self.forward = None
        self.socket = LocalSocket()
        token = auth.get('authorization', '').removeprefix('Bearer ')
        self.sid = await asyncio.wait_for(self.socket.open(self.loop.upstream(), token), 10)
        self.poll_task = asyncio.create_task(self.socket.drain())
        # A dedicated archived synthetic chat: no personal chat/document reads.
        result = await self.request('POST', '/api/v1/chats/new', {'chat':{
            'title':'Verifica Earendel — '+run_id[:8], 'models':[CHAT_MODELS[0]],
            'messages':[], 'history':{'currentId':None,'messages':{}}, 'tags':[], 'timestamp':int(time.time()*1000)}})
        self.chat_id = result['id']
        await self.request('POST', f'/api/v1/chats/{self.chat_id}/archive')

    async def stop(self):
        async with self.stop_lock:
            return await self._stop()

    async def _stop(self):
        if not self.chat_id: return True
        self.unsafe = True
        # An upstream task ID can be returned before its coroutine has opened
        # the response stream. Stopping in that gap can leave cancellation in
        # the provider's initialization path. Wait briefly for an observable
        # response before cancelling; the native control already says stopping.
        owned = [t for t in self.loop.ACTIVE.values() if t.get('window_id') == self.window]
        if owned and not any(t.get('pending_forward') for t in owned):
            until = time.monotonic() + 5
            while time.monotonic() < until:
                if not any(self.loop.turn_busy(t) for t in owned): break
                message = await self.loop.fetch_message(self.chat_id, owned[0]['message_id'], self.headers)
                if message and (message.get('content') or message.get('output')): break
                await asyncio.sleep(.1)
        result = await self.loop.stop_window(self.window)
        # A late forward remains shielded so its provider IDs can still be stopped.
        if self.forward and not self.forward.done():
            try: await asyncio.wait_for(asyncio.shield(self.forward), 8)
            except Exception:
                self.unsafe = True
                return False
        try:
            tasks = await self.request('GET', f'/api/tasks/chat/{self.chat_id}')
            if tasks.get('task_ids'):
                await self.request('POST', f'/api/tasks/chat/{self.chat_id}/stop', {})
            for _ in range(50):
                tasks = await self.request('GET', f'/api/tasks/chat/{self.chat_id}')
                if not tasks.get('task_ids'):
                    self.unsafe = False
                    return True
                await asyncio.sleep(.1)
        except Exception: pass
        self.unsafe = True
        return False

    async def release_resources(self):
        async with self.stop_lock:
            return await self._release_resources()

    async def _release_resources(self):
        # Open WebUI's installed Ollama adapter overrides per-request keep_alive
        # with the saved model policy. Use the same empty-request lease operation
        # as Earendel's resident manager, only after owned tasks have stopped.
        if self.unsafe: return False
        if not self.touched or self.defer_lease: return True
        if not await self.available(self.headers): return False
        def adjust():
            with urllib.request.urlopen('http://127.0.0.1:11434/api/ps', timeout=2) as response:
                resident = {m['name'] for m in json.load(response).get('models', [])}
            for model in self.touched & resident:
                request = urllib.request.Request('http://127.0.0.1:11434/api/generate',
                    data=json.dumps({'model':model, 'keep_alive':'5s', 'stream':False}).encode(),
                    headers={'Content-Type':'application/json'})
                with urllib.request.urlopen(request, timeout=3) as response:
                    if json.load(response).get('done') is not True: return False
            with urllib.request.urlopen('http://127.0.0.1:11434/api/ps', timeout=2) as response:
                models = json.load(response).get('models', [])
            for model in models:
                if model.get('name') in self.touched:
                    expiry = datetime.datetime.fromisoformat(model['expires_at'].replace('Z','+00:00')).timestamp()
                    if expiry > time.time() + 15: return False
            return True
        try: return await asyncio.to_thread(adjust)
        except (OSError, ValueError, KeyError): return False

    async def close(self):
        ok = await self.stop()
        if ok: ok = await self.release_resources()
        if self.poll_task:
            self.poll_task.cancel()
            await asyncio.gather(self.poll_task, return_exceptions=True)
            self.poll_task = None
        if getattr(self, 'socket', None): await self.socket.close()
        if ok: self.headers = {}
        return ok

    async def execute(self, case, runner):
        if runner.stop_reason: raise CaseResult('cancelled', runner.stop_reason)
        memory = await asyncio.to_thread(memory_admission)
        # A runner-loaded model has a five-second lease. Give macOS a bounded
        # chance to reclaim it before attempting the next case; never force evict.
        until = time.monotonic() + min(15, case['timeout'] / 2)
        while not memory['allowed'] and not case.get('idle') and time.monotonic() < until:
            if runner.stop_reason: raise CaseResult('cancelled', runner.stop_reason)
            await asyncio.sleep(.5)
            memory = await asyncio.to_thread(memory_admission)
        if not memory['allowed'] and not case.get('idle'): raise CaseResult('skipped', 'memory_unavailable')
        # Detect user tasks arriving directly at Open WebUI too, before every dispatch.
        if not await self.available(self.headers):
            runner.stop_reason = 'user_activity'
            raise CaseResult('cancelled', 'user_activity')
        model = CHAT_MODELS[1] if case.get('medium') else CHAT_MODELS[0]
        observation = await asyncio.to_thread(diagnostics.sample, model)
        runner.sample(observation)
        if case.get('idle'):
            idle = case.get('idle_seconds',3); interval = case.get('sample_interval_seconds',3)
            until = time.monotonic() + idle
            after = observation; count = 1
            while time.monotonic() < until:
                next_sample = min(until, time.monotonic() + interval)
                while time.monotonic() < next_sample:
                    if runner.stop_reason: raise CaseResult('cancelled',runner.stop_reason)
                    await asyncio.sleep(min(.2, max(0,next_sample-time.monotonic())))
                if not await self.available(self.headers):
                    runner.stop_reason = 'user_activity'
                    raise CaseResult('cancelled','user_activity')
                after = await asyncio.to_thread(diagnostics.sample, model)
                runner.sample(after); count += 1
            if any(s.get('model_resident') is None for s in runner.samples):
                raise CaseResult('unobservable', 'residency_unavailable')
            return {'sample_count':count, 'resident_before':observation['model_resident'], 'resident_after':after['model_resident'], 'idle_seconds':idle}
        if observation.get('model_downloaded') is not True: raise CaseResult('skipped', 'model_unavailable')
        if case.get('artifact'):
            tools = await self.request('GET', '/api/v1/tools/')
            if not any(t.get('id') == 'write_file' for t in tools): raise CaseResult('skipped', 'tool_unavailable')
        prompt = case['prompt']
        if case.get('repeat'): prompt += '\n' + ('Nota sintetica senza dati personali.\n'*case['repeat']) + '\nCodice finale: FINE-307.'
        user_id, assistant_id = str(uuid.uuid4()), str(uuid.uuid4())
        content = prompt
        if case.get('image'):
            content = [{'type':'text','text':prompt}, {'type':'image_url','image_url':{
                'url':'data:image/png;base64,'+base64.b64encode(red_png()).decode()}}]
        prior = self.history if case.get('followup') else []
        messages = prior + [{'role':'user','content':content}]
        user = {'id':user_id, 'role':'user', 'content':content, 'parentId':self.parent if case.get('followup') else None,
                'childrenIds':[assistant_id], 'timestamp':int(time.time())}
        body = {'model':model, 'messages':messages, 'stream':True, 'chat_id':self.chat_id,
                'id':assistant_id, 'assistant_message_id':assistant_id, 'session_id':self.sid,
                'user_message':user, 'features':{'web_search':False,'memory':False,'image_generation':False,'code_interpreter':False},
                'params':{'temperature':0}, 'tool_ids':['write_file'] if case.get('artifact') else []}
        self.touched.add(model)
        raw = json.dumps(body).encode()
        if runner.stop_reason: raise CaseResult('cancelled', runner.stop_reason)
        class Sink:
            def __init__(self): self.data = b''
            def write(self, data): self.data += data
            async def drain(self): pass
        sink = Sink()
        trace = diagnostics.Trace(body, validation_run_id=self.run_id)
        self.forward = asyncio.create_task(self.loop.complete_traced(sink, '/api/chat/completions', self.headers, raw, trace))
        await asyncio.shield(self.forward)
        if not sink.data.startswith(b'HTTP/1.1 200'): raise RuntimeError('forward')
        self.turn = self.loop.ACTIVE.get(assistant_id)
        if case.get('cancel'):
            if self.turn is None or not self.loop.turn_busy(self.turn): raise CaseResult('unobservable', 'completed_before_stop')
            started = time.monotonic()
            if not await self.stop(): raise CaseResult('failed', 'stop_unacknowledged')
            if self.turn.get('outcome') != 'annullata': raise CaseResult('unobservable', 'completed_before_stop')
            runner.sample(await asyncio.to_thread(diagnostics.sample, model))
            return {'request_id':trace.request_id, 'stop_acknowledged':True, 'stop_ms':round((time.monotonic()-started)*1000,3)}
        while self.turn and self.loop.turn_busy(self.turn):
            if runner.stop_reason: raise CaseResult('cancelled', runner.stop_reason)
            await asyncio.sleep(.15)
        if runner.stop_reason: raise CaseResult('cancelled', runner.stop_reason)
        message = await self.loop.fetch_message(self.chat_id, assistant_id, self.headers)
        if not message: raise CaseResult('unobservable', 'message_unavailable')
        if not self.turn or self.turn.get('outcome') != 'risposta': raise CaseResult('failed', 'backend_not_succeeded')
        text = self.loop.prose_of(message)[0]
        self.history = messages + [{'role':'assistant','content':text}]; self.parent = assistant_id
        evidence = {'request_id':trace.request_id, 'model':model}
        if case.get('image'):
            evidence.update(fixture_sha256=hashlib.sha256(red_png()).hexdigest(), fixture_bytes=len(red_png()))
        if case.get('artifact'):
            artifact_contract = self.loop.requested_file(body) if case.get('skill') else {'suffix':case['artifact']}
            cards = await self.loop.verify_file_message(message, artifact_contract, self.headers)
            if not cards or len(cards) != 1: raise CaseResult('failed', 'artifact_receipt_or_bytes')
            card = cards[0]
            status, _, payload = await self.loop.exchange('GET', f"/api/v1/files/{card['id']}/content", self.headers, None)
            if status != 200: raise CaseResult('failed', 'artifact_retrieval')
            # Verify the second retrieval too, not merely the earlier verifier result.
            proof = self.loop.receipts(message)[0]
            if len(payload) != card['size'] or hashlib.sha256(payload).hexdigest() != proof['sha256']: raise CaseResult('failed', 'artifact_changed')
            try:
                if case['artifact'] == '.pdf': valid = all(s in pdf_text(payload) for s in case['expected'])
                elif case['artifact'] == '.csv': valid = list(csv.reader(io.StringIO(payload.decode('utf-8-sig')))) == case['expected']
                elif case.get('skill') and artifact_contract.get('skill_id') == 'frontend.prototype.create':
                    from frontend_prototype import verify_prototype
                    from html import unescape
                    visible = unescape(re.sub(r'<script.*?</script>|<style.*?</style>|<[^>]*>', ' ', payload.decode(), flags=re.S))
                    valid = (prototype_fixture_matches(payload, artifact_contract, case.get('prototype_expect'))
                             and all(s in visible for s in case['expected']))
                elif case.get('skill'): valid = payload == case['expected'].encode('utf-8')
                else: valid = payload.decode().strip() == case['expected']
            except (ValueError, KeyError, UnicodeError): valid = False
            if not valid: raise CaseResult('failed', 'artifact_content')
            atomic(runner.root / self.run_id / ('fixture-'+case['id']+case['artifact']), payload)
            # Replay identical action through production idempotency path.
            replay = Sink()
            await self.loop.complete_traced(replay, '/api/chat/completions', self.headers, raw,
                diagnostics.Trace(body, validation_run_id=self.run_id))
            after = await self.loop.fetch_message(self.chat_id, assistant_id, self.headers)
            if not replay.data.startswith(b'HTTP/1.1 200') or self.loop.receipts(after) != self.loop.receipts(message) or self.loop.turn_busy(self.loop.ACTIVE.get(assistant_id)):
                raise CaseResult('failed', 'duplicate_replay')
            evidence.update(bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest(), artifacts=1, duplicate_replay=True)
        else:
            expected = case['expected']
            try: actual = json.loads(normalized(text)) if isinstance(expected, dict) else normalized(text)
            except ValueError: actual = None
            if actual != expected: raise CaseResult('failed', 'deterministic_mismatch')
            evidence['matched'] = True
        runner.sample(await asyncio.to_thread(diagnostics.sample, model))
        return evidence


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['export'])
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--destination', required=True)
    args = parser.parse_args()
    try: export_run(args.run_id, args.destination)
    except (OSError, ValueError, KeyError): return 1
    return 0


if __name__ == '__main__': raise SystemExit(main())

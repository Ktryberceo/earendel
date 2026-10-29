"""Bounded, local-only runtime evidence. No free-form user/service strings on disk.

The native exporter is a separate bundled process, so it works when chat is down.
Only this allowlisted event store is exported; legacy/setup logs are never copied.
"""
import argparse
from collections import Counter
from contextlib import contextmanager
import csv
import fcntl
import hashlib
import io
import json
import math
import os
from pathlib import Path
import platform
import plistlib
import pwd
import re
import resource
import shutil
import sys
import tempfile
import time
import urllib.request
import uuid
import zipfile

from chat_context import CHAT_MODELS, CHAT_NUM_CTX

AGE = 24 * 3600
MAX_BYTES = 4 * 1024 * 1024
MAX_LINE = 4096
EVENTS = {'request', 'phase', 'first_content', 'tool', 'artifact', 'forward', 'terminal',
          'duplicate', 'stop', 'sample', 'runtime', 'error', 'step', 'route'}
ENUMS = {
    'event': EVENTS,
    'phase': {'forwarding', 'waiting', 'thinking', 'tool', 'calculation', 'response'},
    'job_phase': {'preparing', 'generation', 'check', 'review', 'export'},
    'operation': {'chat', 'calculation', 'tool', 'developer', 'extraction', 'writing', 'reasoning', 'analysis', 'file', 'unknown'},
    'outcome': {'succeeded', 'failed', 'cancelled', 'timed_out', 'partial', 'unobservable', 'replayed'},
    'tool': {'write_file', 'see_image', 'project_runner', 'rea_static', 'other'},
    'tool_outcome': {'started', 'completed', 'failed', 'verified', 'unobservable'},
    'error': {'io', 'timeout', 'upstream', 'invalid_request', 'verification', 'internal'},
    'model': set(CHAT_MODELS) | {'other', 'unknown'},
    'runtime': {'python'},
    'skill_id': {'document.text.export', 'frontend.prototype.create', 'developer.project', 'rea.static.feature'},
    'skill_version': {'1.0.0'},
    'route': {'develop', 'file', 'chat', 'command'},
    'route_source': {'model', 'unavailable', 'project', 'project_unavailable', 'clarification'},
    'keyword_route': {'develop', 'file', 'chat'},
    'skill_reason': {'input_invalid', 'prerequisite_unavailable', 'permission_denied',
                     'input_mismatch', 'missing_artifact', 'storage_failed', 'invalid_design',
                     'verification_failed', 'publication_failed', 'interrupted'},
}
BOOLS = {'service_available', 'model_downloaded', 'model_resident', 'response_verified', 'stop_acknowledged'}
NUMBERS = {'timestamp', 'elapsed_ms', 'http_status', 'step', 'context_tokens', 'rss_peak_bytes',
           'process_cpu_seconds', 'disk_free_bytes', 'model_memory_bytes', 'model_context_tokens', 'round', 'round_limit', 'output_bytes', 'thinking_bytes',
           'checks_started', 'checks_completed', 'checks_passed', 'checks_failed',
           'phase_elapsed_ms', 'last_event_age_ms', 'last_fragment_age_ms'}
IDS = {'request_id', 'session_id', 'validation_run_id'}
VERSIONS = {'app_version', 'python_version', 'os_version'}


JOB_PHASES = {'preparing', 'generation', 'check', 'review', 'export'}
# round/round_limit: the tool loop allows 80 turns (developer_tools.MAX_TURNS); 12 hid them (2026-10-29).
JOB_COUNTS = {'round': 1000, 'round_limit': 1000, 'output_bytes': 64 * 1024 * 1024,
              'thinking_bytes': 64 * 1024 * 1024, 'checks_started': 1000000,
              'checks_completed': 1000000, 'checks_passed': 1000000, 'checks_failed': 1000000}
JOB_AGES = {'phase_elapsed_ms', 'last_event_age_ms', 'last_fragment_age_ms'}


def clean_job_progress(value):
    """A separate bounded metadata schema, never model text, paths or identifiers."""
    if (not isinstance(value, dict) or not isinstance(value.get('phase'), str)
            or value['phase'] not in JOB_PHASES):
        return {}
    result = {'phase': value['phase']}
    for key, limit in {**JOB_COUNTS, **dict.fromkeys(JOB_AGES, 3600000)}.items():
        number = value.get(key)
        if type(number) is int and 0 <= number <= limit:
            result[key] = number
        elif key == 'last_fragment_age_ms' and number is None:
            result[key] = None
    return result


def clean(event):
    """Reject unknown keys AND values, at ingestion and export. No regex redaction of prose."""
    result = {}
    for key, value in event.items():
        if key in ENUMS and isinstance(value, str) and value in ENUMS[key]: result[key] = value
        elif key in BOOLS and (type(value) is bool or value is None): result[key] = value
        elif key in JOB_COUNTS or key in JOB_AGES:
            limit = JOB_COUNTS.get(key, 3600000)
            if type(value) is int and 0 <= value <= limit: result[key] = value
        elif key in NUMBERS and type(value) in (int, float) and 0 <= value <= 1e18 and math.isfinite(value): result[key] = value
        elif key in IDS and isinstance(value, str) and re.fullmatch('[a-f0-9]{32}', value): result[key] = value
        elif key in VERSIONS and isinstance(value, str) and re.fullmatch(r'\d{1,4}(?:\.\d{1,4}){1,3}', value): result[key] = value
        elif key == 'build' and isinstance(value, str) and re.fullmatch('[a-f0-9]{64}', value): result[key] = value
    return result


def identifiers():
    here = Path(__file__).resolve().parent
    try:
        plist = here.parent / 'Info.plist'
        version = plistlib.loads(plist.read_bytes())['CFBundleShortVersionString'] if plist.exists() else (here.parent / 'VERSION').read_text().strip()
    except (OSError, ValueError, KeyError): version = '0.0'
    names = ('runtime_diagnostics.py', 'task_loop.py','literal_input.py', 'reasoning.py', 'file_contract.py', 'frontend_prototype.py', 'rea_intent.py', 'rea_contract.py', 'rea_adapter.py', 'rea_job.py', 'developer_intent.py', 'developer_brief.py', 'chat_agent.py', 'chat_commands.py', 'developer_data.py', 'developer_workspace.py', 'developer_jobs.py', 'developer_context.py', 'developer_python_diagnostics.py', 'developer_review.py', 'developer_review_v2.py', 'developer_tools.py', 'developer_settings.py', 'developer_runtime.py', 'developer_projects.py', 'developer_preview.py', 'developer_sessions.py', 'developer_api.py', 'developer-support/earendel_macos.rs', 'write_file_tool.py', 'context_budget.py', 'pin-chat-models.py', 'chat_context.py', 'portable_verification.py', 'verification-fixtures/quick-v1.json', 'verification-fixtures/extended-v1.json')
    digest = hashlib.sha256()
    for name in names:
        try: digest.update((here / name).read_bytes())
        except OSError: pass
    return clean({'app_version': version, 'build': digest.hexdigest(), 'runtime': 'python',
                  'python_version': platform.python_version(), 'os_version': platform.mac_ver()[0],
                  'context_tokens': CHAT_NUM_CTX})


def sample(model='unknown'):
    """Only loopback reads; downloaded/resident/available are independent observations."""
    data = {'event': 'sample', 'model': model, 'service_available': False,
            'model_downloaded': None, 'model_resident': None}
    for endpoint, field in (('version', 'service_available'), ('tags', 'model_downloaded'), ('ps', 'model_resident')):
        try:
            with urllib.request.urlopen('http://127.0.0.1:11434/api/' + endpoint, timeout=.7) as response:
                payload = json.loads(response.read(1024 * 1024))
            if endpoint == 'version': data[field] = isinstance(payload, dict) and isinstance(payload.get('version'), str)
            elif model in CHAT_MODELS:
                models = payload['models']
                if not isinstance(models, list): continue
                matches = [m for m in models if isinstance(m, dict) and m.get('name') == model]
                data[field] = bool(matches)
                if endpoint == 'ps' and matches:
                    data['model_memory_bytes'] = matches[0].get('size_vram')
                    data['model_context_tokens'] = matches[0].get('context_length')
        except (OSError, ValueError, KeyError, TypeError): pass
    usage = resource.getrusage(resource.RUSAGE_SELF)
    data.update(rss_peak_bytes=usage.ru_maxrss * (1 if sys.platform == 'darwin' else 1024),
                process_cpu_seconds=round(usage.ru_utime + usage.ru_stime, 6))
    try: data['disk_free_bytes'] = shutil.disk_usage(Path.home()).free
    except OSError: pass
    return clean(data)


def account_home():
    """The account's real home from the password database, whatever HOME says."""
    try: return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (KeyError, OSError): return None


def test_isolation():
    """Test tooling: EARENDEL_TEST_ISOLATION=1 (scripts/check.sh) or a unittest/pytest process.
    EARENDEL_BRIDGE_ALLOW_HOME=1 lifts it. The app never sets either, nor imports a test runner.
    Same intent as the Rust host's pycompat::isolation (branch rust/migration)."""
    if os.environ.get('EARENDEL_BRIDGE_ALLOW_HOME') == '1': return False
    return (os.environ.get('EARENDEL_TEST_ISOLATION') == '1'
            or 'unittest' in sys.modules or 'pytest' in sys.modules)


def _comparable(path, resolve):
    path = Path(os.path.abspath(path))  # lexical: '.' and '..' removed
    if resolve:
        existing, rest = path, []
        while not os.path.lexists(existing) and existing != existing.parent:
            rest.insert(0, existing.name); existing = existing.parent
        path = Path(os.path.realpath(existing)).joinpath(*rest)
    return str(path).lower()  # APFS is case-insensitive


def in_real_support(path):
    """Whether `path` is the account's real Earendel support folder or inside it."""
    home = account_home()
    if home is None: return False
    real = home / 'Library/Application Support/Earendel'
    for resolve in (False, True):
        folder, candidate = _comparable(real, resolve), _comparable(path, resolve)
        if candidate == folder or candidate.startswith(folder + '/'): return True
    return False


def refuse_real_support(path):
    """Under test isolation, never read or write the founder's real Earendel data."""
    if test_isolation() and in_real_support(path):
        raise PermissionError(f'Test isolation: refusing the real Earendel support folder ({path})')


class Store:
    def __init__(self, directory=None, max_bytes=MAX_BYTES, age=AGE, clock=time.time):
        self.directory = Path(directory) if directory else Path.home() / 'Library/Application Support/Earendel/RuntimeDiagnostics'
        self.max_bytes, self.age, self.clock = max_bytes, age, clock
        self.errors = 0
        self.last_prune = 0

    @contextmanager
    def locked(self):
        refuse_real_support(self.directory)
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.directory.is_symlink(): raise OSError('Unsafe diagnostics directory')
        self.directory.chmod(0o700)
        fd = os.open(self.directory / 'store.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'a') as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def read(self):
        refuse_real_support(self.directory)
        path = self.directory / 'events.jsonl'
        if not path.exists(): return [], 0
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        events, invalid = [], 0
        with os.fdopen(fd, 'rb') as source:
            # Bound reads even if another program corrupts/enlarges the file.
            size = os.fstat(source.fileno()).st_size
            if size > self.max_bytes:
                source.seek(size - self.max_bytes)
                source.readline(MAX_LINE)
                invalid += 1
            while True:
                line = source.readline(MAX_LINE + 1)
                if not line: break
                try:
                    if len(line) > MAX_LINE: raise ValueError()
                    raw = json.loads(line)
                    event = clean(raw)
                    if not event.get('event') or 'timestamp' not in event: raise ValueError()
                    if event != raw: invalid += 1
                    if self.clock() - self.age <= event['timestamp'] <= self.clock(): events.append(event)
                except (ValueError, TypeError, AttributeError): invalid += 1
        return events, invalid

    def rewrite(self, events):
        lines = [json.dumps(e, separators=(',', ':')).encode() + b'\n' for e in events]
        total = 0; kept = []
        for line in reversed(lines):
            if total + len(line) > self.max_bytes: break
            kept.append(line); total += len(line)
        fd, temporary = tempfile.mkstemp(dir=self.directory, prefix='.rotate-')
        try:
            with os.fdopen(fd, 'wb') as out:
                out.writelines(reversed(kept))
            os.replace(temporary, self.directory / 'events.jsonl')
        finally:
            if os.path.exists(temporary): os.unlink(temporary)

    def emit(self, event):
        try:
            event = clean({**event, 'timestamp': self.clock()})
            if not event.get('event'): return False
            line = json.dumps(event, separators=(',', ':')).encode() + b'\n'
            with self.locked():
                path = self.directory / 'events.jsonl'
                size = path.lstat().st_size if path.exists() else 0
                if self.clock() - self.last_prune >= 60 or size + len(line) > self.max_bytes:
                    events, _ = self.read()
                    self.rewrite(events + [event])
                    self.last_prune = self.clock()
                else:
                    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
                    with os.fdopen(fd, 'ab') as out: out.write(line)
            return True
        except (OSError, ValueError):
            self.errors += 1
            return False  # Diagnostics failures must never fail chat.

    def prune(self):
        try:
            with self.locked():
                events, _ = self.read(); self.rewrite(events)
            return True
        except OSError:
            self.errors += 1
            return False

    def export(self, destination, validation_run_id=None):
        # Read errors are explicit; do not manufacture an empty successful report.
        with self.locked():
            events, invalid = self.read()
            self.rewrite(events)
        if validation_run_id:
            if not re.fullmatch('[a-f0-9]{32}', validation_run_id): raise ValueError('Invalid validation ID')
            events = [e for e in events if e.get('validation_run_id') == validation_run_id]
        requests = {}
        for e in events:
            if e.get('request_id'):
                row = requests.setdefault(e['request_id'], {'request_id': e['request_id'], 'outcome': 'partial', 'response_verified': False, 'start_observed': False})
                if e['event'] == 'request': row['start_observed'] = True
                if e['event'] == 'terminal': row.update(outcome=e['outcome'], response_verified=e.get('response_verified', False), elapsed_ms=e.get('elapsed_ms'))
        counts = Counter(row['outcome'] for row in requests.values())
        summary = {'schema': 1, 'exported_at': self.clock(), 'window_hours': 24, 'retention_bytes': self.max_bytes,
                   'configuration': identifiers(), 'event_count': len(events), 'request_count': len(requests),
                   'sample_count': sum(e['event'] == 'sample' for e in events), 'outcomes': dict(counts),
                   'invalid_records': invalid, 'exporter_storage_errors': self.errors,
                   'validation_run_id': validation_run_id,
                   'coverage': 'Observed runtime events only; no automated validation suite was executed by export.',
                   'unobservable': ['native_rendered_content_ms', 'token_count', 'reasoning_tokens', 'tokens_per_second', 'semantic_answer_correctness'],
                   'limits': 'Size/age rotation or interrupted sessions can omit starts/ends. Partial is not success. Empty is not a passed test. Legacy/setup logs excluded.'}
        readable = ('Earendel — diagnostica runtime locale, ultime 24 ore\n\n'
                    f'Eventi: {len(events)}; richieste: {len(requests)}; campioni: {summary["sample_count"]}\n'
                    f'Esiti osservati: {json.dumps(dict(counts), sort_keys=True)}\n'
                    f'Record invalidi/scartati: {invalid}\n\n'
                    'events.json e events.csv: campi ammessi, senza conversazioni, documenti, percorsi, account o credenziali.\n'
                    'requests.json: richieste correlate, incluse parziali e annullate.\n'
                    'summary.json: configurazione, conteggi e limiti. Nessun invio automatico.\n'
                    'Tempi: millisecondi monotoni dalla ricezione nel modulo. first_content = prima osservazione nel polling backend, non rendering nativo.\n'
                    'service_available = endpoint versione Ollama raggiunto; downloaded = elenco modelli; resident = api/ps.\n'
                    'response_verified = conclusione accettata dalla policy esistente, non verifica semantica universale.\n'
                    'Strumenti: completed/failed sono stati strutturati; artifact verified richiede metadati e byte verificati.\n'
                    'Risorse: RSS di picco e CPU cumulativa del processo campionante; non RAM/CPU totali del Mac.\n'
                    'Non osservabili: rendering nativo, conteggi token/ragionamento, token/s, correttezza semantica.\n'
                    'Non è una suite di test: nessun caso è implicitamente passed o skipped. Run non eseguiti sono non osservati.\n'
                    'La rotazione (24 ore, massimo 4 MiB) può troncare una richiesta; partial non significa riuscita.\n')
        columns = sorted(set().union(*(e.keys() for e in events))) if events else ['event', 'timestamp']
        csv_out = io.StringIO(); writer = csv.DictWriter(csv_out, fieldnames=columns); writer.writeheader(); writer.writerows(events)
        destination = Path(destination)
        # The native save panel chooses the exact target. Atomic replacement preserves
        # an existing file on failure and never follows a destination symlink.
        if destination.is_symlink(): raise OSError('Unsafe export destination')
        fd, temporary = tempfile.mkstemp(dir=destination.parent, prefix='.earendel-diagnostics-')
        try:
            os.close(fd)
            with zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED) as bundle:
                for name, value in [('events.json', events), ('requests.json', list(requests.values())), ('summary.json', summary)]:
                    bundle.writestr(name, json.dumps(value, ensure_ascii=False, indent=2))
                bundle.writestr('events.csv', csv_out.getvalue()); bundle.writestr('LEGGIMI.txt', readable)
            os.replace(temporary, destination)
        finally:
            if os.path.exists(temporary): os.unlink(temporary)
        return destination


SESSION = uuid.uuid4().hex
STORE = Store(os.environ.get("EARENDEL_DIAGNOSTICS_DIR"))


class Trace:
    def __init__(self, body=None, store=None, validation_run_id=None):
        self.store = store or STORE
        self.validation_run_id = validation_run_id
        self.request_id = uuid.uuid4().hex
        self.started = time.monotonic()
        self.ended = False; self.first = False; self.phase = None; self.tools = {}
        body = body or {}
        self.skill = {}
        self.model = body.get('model') if body.get('model') in CHAT_MODELS else 'other'
        self.emit('request', **identifiers(), model=self.model)

    def emit(self, event, **fields):
        self.store.emit({**self.skill, **fields, 'event': event, 'request_id': self.request_id, 'session_id': SESSION,
                         'validation_run_id': self.validation_run_id,
                         'elapsed_ms': round((time.monotonic() - self.started) * 1000, 3)})

    def finish(self, outcome, **fields):
        if self.ended: return
        self.ended = True
        self.emit('terminal', outcome=outcome, response_verified=outcome == 'succeeded', **fields)

    def observe(self, phase, message, prose):
        mapped = {'inoltro':'forwarding', 'attesa':'waiting', 'pensiero':'thinking', 'strumento':'tool', 'calcolo':'calculation', 'risposta':'response'}.get(phase, 'waiting')
        if mapped != self.phase:
            self.phase = mapped; self.emit('phase', phase=mapped)
        if prose and not self.first:
            self.first = True; self.emit('first_content')
        calls = {i.get('call_id'): i.get('name') for i in message.get('output') or [] if isinstance(i, dict) and i.get('type') == 'function_call'}
        for item in message.get('output') or []:
            if not isinstance(item, dict): continue
            kind = item.get('type'); call = item.get('call_id')
            if not isinstance(call, str): continue
            status = ('started' if kind == 'function_call' else item.get('status'))
            if kind not in ('function_call', 'function_call_output') or status not in ('started', 'completed', 'failed'): continue
            key = (call, status)
            if key in self.tools: continue
            self.tools[key] = True
            name = calls.get(call)
            self.emit('tool', tool=name if name in ('write_file', 'see_image') else 'other', tool_outcome=status)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['export'])
    parser.add_argument('--destination', required=True)
    parser.add_argument('--validation-run-id')
    args = parser.parse_args()
    try:
        STORE.export(args.destination, args.validation_run_id)
    except (OSError, ValueError):
        print('Impossibile esportare la diagnostica locale. Scegli una cartella scrivibile e riprova.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__': sys.exit(main())

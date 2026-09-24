"""Local-only setup diagnostics. Never collect environment, chats or credentials."""
import datetime
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import time
import urllib.request
import uuid
import zipfile


def redact(text):
    text = str(text).replace(str(Path.home()), '~')
    text = re.sub(r'/Users/[^/\s"\']+', '/Users/<user>', text)
    text = re.sub(r'(?i)(bearer\s+)\S+', r'\1[redacted]', text)
    text = re.sub(r'(?i)((?:[\w-]*(?:password|passwd|secret|token|api[_-]?key)[\w-]*|authorization|cookie)'
                  r'["\']?\s*[:=]\s*)(["\'])(.*?)(\2)', r'\1"[redacted]"', text)
    text = re.sub(r'(?i)((?:[\w-]*(?:password|passwd|secret|token|api[_-]?key)[\w-]*|authorization|cookie)'
                  r'["\']?\s*[:=]\s*)(?!\[redacted\]|"\[redacted\]")[^\s,;}]+', r'\1[redacted]', text)
    text = re.sub(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}', '[email]', text)
    text = re.sub(r'(?i)(https?://)[^/\s:@]+:[^/\s@]+@', r'\1[redacted]@', text)
    return text


def safe_data(value):
    if isinstance(value, dict):
        return {k: ('[redacted]' if re.search(r'(?i)password|secret|token|authorization|cookie|api.?key', k)
                    else safe_data(v)) for k, v in value.items()}
    if isinstance(value, list): return [safe_data(v) for v in value]
    return redact(value) if isinstance(value, str) else value


def machine():
    result = {'macOS': platform.mac_ver()[0], 'architecture': platform.machine(),
              'python': platform.python_version(), 'disk_free_bytes': shutil.disk_usage(Path.home()).free}
    try:
        result['memory_bytes'] = int(subprocess.check_output(['sysctl', '-n', 'hw.memsize'], timeout=2))
    except (OSError, ValueError, subprocess.SubprocessError): pass
    return result


def service_snapshot():
    result = {}
    for name, url in [('ollama', 'http://127.0.0.1:11434/api/version'),
                      ('resident_models', 'http://127.0.0.1:11434/api/ps'),
                      ('chat', 'http://127.0.0.1:47321/earendel/task-loop')]:
        try:
            with urllib.request.urlopen(url, timeout=0.7) as response:
                body = json.load(response)
            if name == 'chat': body = {key: body.get(key) for key in ('upstream', 'revision')}
            result[name] = body
        except Exception as error:
            result[name] = {'available': False, 'error_type': type(error).__name__}
    return result


class Diagnostics:
    def __init__(self, directory=None):
        self.run_id = datetime.datetime.now().strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:8]
        base = Path(directory) if directory else Path.home() / 'Library/Logs/Earendel/Setup'
        self.directory = base / self.run_id
        self.directory.mkdir(parents=True, mode=0o700)
        self.started = time.monotonic()
        self.stage = 'check'
        self.phase = 'starting'
        self.last_activity = self.started
        self.total_bytes = 0
        self.summary = {'run_id': self.run_id, 'started_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                        'version': os.environ.get('EARENDEL_APP_VERSION', 'development'),
                        'machine': machine(), 'collection': 'local setup events only; no chats, files or environment'}

    def event(self, event):
        event = safe_data(event)
        event['elapsed_s'] = round(time.monotonic() - self.started, 2)
        if event.get('stage'): self.stage = event['stage']
        if event.get('phase'): self.phase = event['phase']
        self.last_activity = time.monotonic()
        line = json.dumps(event, ensure_ascii=False) + '\n'
        if self.total_bytes < 2_000_000 or event.get('kind') != 'output':
            with (self.directory / 'events.jsonl').open('a', encoding='utf-8') as out: out.write(line)
            self.total_bytes += len(line.encode())
        return event

    def finish(self, code):
        self.summary.update(exit_code=code, failed_stage=self.stage if code else None,
                            last_phase=self.phase, elapsed_s=round(time.monotonic() - self.started, 2),
                            services=service_snapshot())
        (self.directory / 'summary.json').write_text(json.dumps(safe_data(self.summary), ensure_ascii=False, indent=2))
        (self.directory / 'LEGGIMI.txt').write_text(
            'Diagnostica locale Earendel\n\nsummary.json: sistema, fase, durata, esito e stato dei servizi.\n'
            'events.jsonl: eventi e output tecnico oscurato della preparazione.\n'
            'Non include chat, documenti, file .env o credenziali. Non viene inviato automaticamente.\n')
        for file in self.directory.iterdir(): file.chmod(0o600)
        return self.directory

    def export_failure(self, destination=None):
        targets = ([Path(destination)] if destination else
                   [Path.home() / 'Downloads', Path.home() / 'Library/Application Support/Earendel/Diagnostics'])
        for target in targets:
            try:
                target.mkdir(parents=True, exist_ok=True)
                archive = target / f'Earendel-diagnostica-{self.run_id}.zip'
                with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as bundle:
                    for name in ('summary.json', 'events.jsonl', 'LEGGIMI.txt'):
                        path = self.directory / name
                        if path.is_file(): bundle.write(path, name)
                archive.chmod(0o600)
                return archive
            except OSError: continue
        raise OSError('Impossibile esportare il rapporto diagnostico')

"""Which skills Arc reads, and whether the jobs that read them were verified (after Hermes Agent).

Hermes keeps per-skill telemetry (views, uses, patches) and a curator that archives skills unused
for 30 days (tools/skill_usage.py, agent/curator.py, MIT). Idleness is a weak signal; Earendel has
a better one, the host's verdict. So each job records the skills it read (`record_read`) and, at
the end, its verified outcome (`record_outcome`: True only when the host accepted the program).
`report()` gives per skill: reads, verified passes and failures among the jobs that read it, last
use. `archive_suggestions()` names skills that are never read or that keep appearing in failed
jobs: suggestions for a person or the promotion rule, never an automatic move or delete.

The host owns the file (JSON, small, rewritten atomically); the model never writes it.
"""
import json
import os
from pathlib import Path
import tempfile
import threading
import time

DEFAULT_FILE = Path.home() / 'Library/Application Support/Earendel/SkillUsage/usage.json'
MAX_JOBS = 500  # oldest jobs are dropped; the report covers recent work
_LOCK = threading.Lock()


def _load(path):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        return data if isinstance(data, dict) and isinstance(data.get('jobs'), dict) else {'jobs': {}}
    except (OSError, ValueError):
        return {'jobs': {}}


def _save(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    jobs = sorted(data['jobs'].items(), key=lambda item: item[1].get('at', 0))[-MAX_JOBS:]
    data = {'jobs': dict(jobs)}
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.usage-')
    with os.fdopen(fd, 'w', encoding='utf-8') as handle:
        json.dump(data, handle)
    os.replace(temporary, path)


def record_read(job_id, skill, path=DEFAULT_FILE, now=None):
    with _LOCK:
        data = _load(path)
        job = data['jobs'].setdefault(str(job_id), {'skills': [], 'ok': None, 'at': now or time.time()})
        if skill not in job['skills']:
            job['skills'].append(skill)
        _save(path, data)


def record_outcome(job_id, ok, path=DEFAULT_FILE, now=None):
    """`ok` is the host's verdict (acceptance, checks, review), never the model's claim."""
    with _LOCK:
        data = _load(path)
        job = data['jobs'].setdefault(str(job_id), {'skills': [], 'ok': None, 'at': now or time.time()})
        job['ok'] = bool(ok)
        job['at'] = now or time.time()
        _save(path, data)


def report(path=DEFAULT_FILE, skills=()):
    """{skill: {reads, passed, failed, last}} for every skill read, plus `skills` with zeros."""
    table = {name: {'reads': 0, 'passed': 0, 'failed': 0, 'last': None} for name in skills}
    for job in _load(path)['jobs'].values():
        for name in job.get('skills', []):
            row = table.setdefault(name, {'reads': 0, 'passed': 0, 'failed': 0, 'last': None})
            row['reads'] += 1
            if job.get('ok') is True:
                row['passed'] += 1
            elif job.get('ok') is False:
                row['failed'] += 1
            row['last'] = max(row['last'] or 0, job.get('at', 0))
    return table


def archive_suggestions(path=DEFAULT_FILE, skills=(), min_reads=5, now=None, idle_days=30):
    """[(skill, reason)]: never read in the recorded window, idle for `idle_days`, or read by at
    least `min_reads` finished jobs of which none passed."""
    now = now or time.time()
    suggestions = []
    for name, row in sorted(report(path, skills).items()):
        finished = row['passed'] + row['failed']
        if row['reads'] == 0:
            suggestions.append((name, 'never read'))
        elif row['last'] and now - row['last'] > idle_days * 86400:
            suggestions.append((name, f'not read for {idle_days} days'))
        elif finished >= min_reads and row['passed'] == 0:
            suggestions.append((name, f'read by {finished} finished jobs, none verified'))
    return suggestions

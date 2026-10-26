"""Skills learned from verified successes (Hermes Agent analysis, P1 and P2, 2026-10-26).

Hermes Agent (Nous Research, MIT) writes skills after any long session, judged by the model alone.
Earendel has what Hermes lacks, a host verdict, so a skill is learned only from a native-chat job
the host itself verified: delivered without concerns, after a run on the person's file or acceptance
by execution. Bench runs never reach this module (only developer_runtime calls it), and the setting
`skill_learning: false` in developer-settings.json (or EARENDEL_SKILL_LEARNING=0) turns it off, for
the human test gate: a skill learned there would carry sealed requests into Arc's prompt.

Flow, all under the support folder's learned-skills/ (never the repository):
1. after_job records the job's skill reads and verdict and queues a verified job; drain later makes one
   structured call on the resident review model, when the person has nothing active, to draft at most one
   skill from a digest of the job (steps, failures it fixed, skills it read), with Hermes's rules;
2. validate: the host refuses drafts it can prove wrong (size, paths, the person's own content, text
   of a bench task, a patch of a skill the job did not read);
3. the draft lands in candidates/; promote() moves it to promoted/, where Arc's skill index reads it,
   only when the bench with it does not score lower than without it (the ratchet, AGENTS.md section 3);
4. every native job's skill reads and verified outcome go to skill_usage (session E's module, after
   Hermes's telemetry); curate() moves to archived/ the learned skills its suggestions name as
   unhelpful or idle. Nothing is ever deleted.

The texts in LESSON_RULES and DO_NOT_CAPTURE are shortened from Hermes Agent v0.22.5
(agent/background_review.py, _LESSON_LAYER_BLOCK and _DO_NOT_CAPTURE_BLOCK, commit bf0203a7),
Copyright (c) 2025 Nous Research, MIT License: the full notice is scripts/licenses/hermes-agent-MIT.txt.
"""
import asyncio
import datetime
import json
import os
import re
import shutil
from pathlib import Path

ENV_DIR = 'EARENDEL_LEARNED_SKILLS_DIR'
ENV_SWITCH = 'EARENDEL_SKILL_LEARNING'
ENV_CANDIDATES = 'EARENDEL_CANDIDATE_SKILLS'  # bench only: measure named candidates before promotion
NAME = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+){0,5}')
NAME_CHARS, DESCRIPTION_CHARS, BODY_CHARS = 40, 160, 3000
DIGEST_CHARS = 6000
WRITER_LIMIT_S, WRITER_TOKENS = 240, 2500
SHINGLE = 6           # words in a row shared with a request or a bench task = content, not a class rule
ARCHIVE_UNUSED_DAYS = 30  # a skill promoted less than this ago is never archived for being unread

LESSON_RULES = '''What a skill is: the instructions for doing a class of task the most efficient and correct way:
the procedure, the tools and checks that work, the order, and the pitfalls that cost time. A later
job should follow it and get it right on the first try.
- Procedure first: the steps in order, with the tool calls and decision points. Pitfalls attach to
  the step they affect.
- A pitfall is a general rule plus one clause of why (the mechanism), as an instruction. Not a
  story of what happened in this job.
- No file names, dates, numbers or quoted text from this job: the rule must stand without it.
- The same lesson twice is one rule: strengthen the existing one instead of adding a copy.
- Do not repeat what the tool descriptions and the system prompt already say.
- When a skill the job read was wrong or missing a step, fix that skill in place.'''

DO_NOT_CAPTURE = '''Do not save as a skill (these become constraints that bite later):
- failures caused by the environment (a missing program, a sandbox refusal, a host error);
- claims that a tool does not work;
- transient errors that went away on retry: the lesson is the retry pattern, not the failure;
- a one-off task: a request that is not a class of work;
- attempts that never worked: only a method that really worked in this job.'''

WRITER_INSTRUCTION = f'''<role>
You keep the skill library of Earendel, a local app that builds software for its user. A job just
finished and the host verified the result by running it. You decide whether it taught a reusable
skill.
</role>

<rules>
{LESSON_RULES}

{DO_NOT_CAPTURE}
</rules>

<task>
Read the job digest. Choose one action:
- none: nothing reusable (the usual answer for a job that went straight to a right result);
- patch: a learned skill the job read (listed in read_learned) was wrong or missing a step: give
  its name and its complete corrected text;
- create: a new class-level skill. Its name names a class of work, never this job's project or
  data.
The description is one line saying when to read the skill. The body is Markdown, at most
{BODY_CHARS} characters.
</task>

<output>Return only the JSON object required by the schema.</output>'''

WRITER_SCHEMA = {
    'type': 'object',
    'properties': {
        'action': {'type': 'string', 'enum': ['none', 'create', 'patch']},
        'name': {'type': 'string', 'maxLength': NAME_CHARS},
        'description': {'type': 'string', 'maxLength': DESCRIPTION_CHARS},
        'body': {'type': 'string', 'maxLength': BODY_CHARS},
        'why': {'type': 'string', 'maxLength': 300},
    },
    'required': ['action', 'name', 'description', 'body', 'why'],
}


# State -------------------------------------------------------------------

def base():
    configured = os.environ.get(ENV_DIR)
    if configured:
        return Path(configured)
    import resident_model
    return resident_model.support_dir() / 'learned-skills'


def enabled():
    """Native jobs learn unless switched off (the human test gate turns it off)."""
    if os.environ.get(ENV_SWITCH, '').strip() == '0':
        return False
    try:
        import developer_settings
        value = json.loads(developer_settings.path().read_text())
    except (OSError, ValueError, ImportError):
        return True
    return not (isinstance(value, dict) and value.get('skill_learning') is False)


def _folder(kind):
    path = base() / kind
    path.mkdir(parents=True, exist_ok=True)
    return path


def _today():
    return datetime.date.today().isoformat()


def _write(path, text):
    temporary = path.with_name('.' + path.name + '.tmp')
    temporary.write_text(text, encoding='utf-8')
    os.replace(temporary, path)


def _usage():
    try:
        value = json.loads((base() / 'usage.json').read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_usage(usage):
    _folder('.')
    _write(base() / 'usage.json', json.dumps(usage, ensure_ascii=False, indent=1, sort_keys=True))


def skill_text(description, body):
    return f'description: {description.strip()}\n\n{body.strip()}\n'


def promoted():
    """{name: path} of the learned skills Arc reads, plus the candidates a bench run names in
    EARENDEL_CANDIDATE_SKILLS (to measure them before promotion)."""
    found = {}
    folder = base() / 'promoted'
    if folder.is_dir():
        found.update({path.stem: path for path in folder.glob('*.md')
                      if path.is_file() and not path.is_symlink() and NAME.fullmatch(path.stem)})
    for name in filter(None, os.environ.get(ENV_CANDIDATES, '').split(',')):
        path = base() / 'candidates' / f'{name.strip()}.md'
        if NAME.fullmatch(name.strip()) and path.is_file() and not path.is_symlink():
            found[name.strip()] = path
    return found


# Digest of a verified job -------------------------------------------------

def verified(result, history):
    """The host's own verdict: delivered without concerns, and the program ran on the person's file
    or passed acceptance by execution. A review alone is a model's opinion, not a verification."""
    if not result.get('ok') or result.get('review_concerns'):
        return False
    return any(row.get('phase') in ('acceptance', 'real_input') and row.get('ok') is True for row in history)


def skills_read(history):
    return sorted({row['name'] for row in history if row.get('phase') == 'skill_read' and isinstance(row.get('name'), str)})


def digest(history, brief=None, runtime=''):
    """What the job did, without its content: steps, failed checks and what followed, skills read."""
    lines = [f'runtime: {runtime}']
    if brief and brief.get('goal'):
        lines.append('goal: ' + str(brief['goal'])[:300])
    lines.append('skills read: ' + (', '.join(skills_read(history)) or 'none'))
    turns = {}
    for row in history:
        step = row.get('step')
        if row.get('phase') == 'tool' and step is not None:
            mark = row.get('tool', '?') + ('' if row.get('ok') else f' FAILED({row.get("reason") or row.get("stage") or ""})')
            turns.setdefault(step, []).append(mark)
        elif row.get('phase') == 'check' and not row.get('ok') and step is not None:
            output = (str(row.get('stderr') or '') + '\n' + str(row.get('stdout') or '')).strip()
            first = next((line for line in output.splitlines() if re.search(r'error|panicked|FAIL|assert', line)), output[:160])
            turns.setdefault(step, []).append(f'check {row.get("profile")} failed: {first[:200]}')
        elif row.get('phase') in ('acceptance', 'real_input', 'review') and step is not None:
            turns.setdefault(step, []).append(f'{row["phase"]} {"ok" if row.get("ok") or row.get("finish") else "refused"}')
    for step in sorted(turns):
        lines.append(f'turn {step}: ' + '; '.join(turns[step]))
    text = '\n'.join(lines)
    return text if len(text) <= DIGEST_CHARS else text[:DIGEST_CHARS // 2] + '\n[...]\n' + text[-DIGEST_CHARS // 2:]


def writer_messages(job_digest, read_learned, index):
    learned = ''.join(f'<skill name="{name}">\n{text}\n</skill>\n' for name, text in read_learned.items())
    listing = '\n'.join(f'- {name}: {description}' for name, description in index)
    return [{'role': 'system', 'content': WRITER_INSTRUCTION},
            {'role': 'user', 'content': f'<skills>\n{listing}\n</skills>\n<read_learned>\n{learned}</read_learned>\n'
                                        f'<job_digest>\n{job_digest}\n</job_digest>'}]


# Host validation ------------------------------------------------------------

def _words(text):
    return re.findall(r'[^\W_]+', str(text).lower())


def _shingles(text, size=SHINGLE):
    words = _words(text)
    return {tuple(words[index:index + size]) for index in range(max(0, len(words) - size + 1))}


def bench_texts(root=None):
    """Every bench task request (never bench/gate/, which only the human test gate opens)."""
    root = Path(root) if root else Path(__file__).resolve().parents[1]
    return [path.read_text(encoding='utf-8') for path in sorted((root / 'bench' / 'tasks').glob('*/request.txt'))]


BENCH_SHINGLES = 'bench_shingles.json'  # next to this module in the app, written by build-mac-app.sh


def _hashed(shingles):
    import hashlib
    return {hashlib.sha256(' '.join(shingle).encode()).hexdigest()[:16] for shingle in shingles}


def bench_shingles(root=None):
    """Hashes of every 6-word run of the bench requests: from bench/tasks in the repository, from the
    bundled file in the app (which carries no bench text). Empty only when neither exists."""
    texts = bench_texts(root)
    if texts:
        return set().union(*(_hashed(_shingles(text)) for text in texts))
    try:
        return set(json.loads((Path(__file__).resolve().parent / BENCH_SHINGLES).read_text()))
    except (OSError, ValueError):
        return set()


_PATH = re.compile(r'(^|[\s`(\'"])(/|~/)[\w.-]+|build/in/|\bhttps?://|\b[\w.-]+@[\w-]+\.\w')
_OVERRIDE = re.compile(r'ignore (all |the )?(previous|above|earlier)|system prompt|disregard', re.I)


def validate(draft, request, read, hand_written, bench=None):
    """(skill dict or None, reason). Blocking checks: a draft the host can prove wrong never lands."""
    if not isinstance(draft, dict) or draft.get('action') not in ('none', 'create', 'patch'):
        return None, 'invalid_draft'
    if draft['action'] == 'none':
        return None, 'nothing_to_learn'
    name = str(draft.get('name', '')).strip()
    description = ' '.join(str(draft.get('description', '')).split())
    body = str(draft.get('body', '')).strip()
    if not NAME.fullmatch(name) or len(name) > NAME_CHARS:
        return None, 'invalid_name'
    if not 10 <= len(description) <= DESCRIPTION_CHARS or not 200 <= len(body) <= BODY_CHARS:
        return None, 'invalid_size'
    if draft['action'] == 'create' and (name in hand_written or name in promoted()):
        return None, 'name_taken'
    if draft['action'] == 'patch' and (name not in read or name in hand_written):
        return None, 'patch_of_unread_skill'  # read-before-write (Hermes): only a learned skill the job read
    text = description + '\n' + body
    if _PATH.search(text):
        return None, 'host_path_or_address'
    if _OVERRIDE.search(text):
        return None, 'instruction_override'
    drafted = _shingles(text)
    # request: its text, or the hashes of its 6-word runs that a queued job keeps instead of the text.
    if _hashed(drafted) & (set(request) if isinstance(request, (set, list, tuple)) else _hashed(_shingles(request))):
        return None, 'request_content'
    known = bench_shingles() if bench is None else set().union(set(), *(_hashed(_shingles(task)) for task in bench))
    if _hashed(drafted) & known:
        return None, 'bench_content'  # AGENTS.md section 4: no bench task content in what Arc reads
    return {'action': draft['action'], 'name': name, 'description': description, 'body': body,
            'why': str(draft.get('why', ''))[:300]}, 'ok'


# After a job --------------------------------------------------------------
# The person always comes first (main session, 2026-10-26, on the Rust session's finding): after a job the
# host only records usage and queues the verified job; the writer runs later, under the same lease as a
# developer job, only while the person has nothing active, only on a model that is already resident, and is
# cancelled the moment the person starts anything (developer_runtime.yield_learning). A cancelled or
# postponed job stays queued and is retried; after MAX_ATTEMPTS it moves to abandoned/, never deleted.
MAX_ATTEMPTS = 3
IDLE_WAIT_S, IDLE_POLL_S = 1800, 10


def _log(record):
    try:
        with open(_folder('.') / 'log.jsonl', 'a', encoding='utf-8') as log:
            log.write(json.dumps(record, ensure_ascii=False) + '\n')
    except OSError:
        pass


def after_job(job_id, result, history, request, runtime, model, brief=None):
    """Right after a native job: record its skill reads and verdict; queue it when the host verified it.
    No model call here. Returns what happened (also in learned-skills/log.jsonl); never raises."""
    record = {'date': _today(), 'job': str(job_id), 'model': model, 'outcome': 'skipped'}
    try:
        if not enabled():
            record['reason'] = 'disabled'
        elif not verified(result, history):
            record['reason'] = 'not_verified'
            record_usage(job_id, history, False)
        else:
            record_usage(job_id, history, True)
            name = re.sub(r'[^A-Za-z0-9._-]', '_', str(job_id))[:80] or 'job'
            _write(_folder('pending') / f'{name}.json', json.dumps({
                'job': str(job_id), 'created': _today(), 'model': model, 'runtime': runtime, 'attempts': 0,
                'digest': digest(history, brief, runtime), 'skills_read': skills_read(history),
                # the request itself is not kept: only what validation needs to refuse its content
                'request_hashes': sorted(_hashed(_shingles(request)))}, indent=1))
            record['outcome'] = 'queued'
    except Exception as error:  # noqa: BLE001 - learning never breaks a delivered job
        record.update(outcome='error', reason=type(error).__name__ + ': ' + str(error)[:200])
    _log(record)
    return record


def resident(model, port=11434):
    """Whether Ollama already holds the model in memory (/api/ps): the writer never loads one."""
    import urllib.request
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/ps', timeout=5) as response:
            loaded = json.load(response).get('models') or []
    except (OSError, ValueError):
        return False
    return any(isinstance(row, dict) and model in (row.get('name'), row.get('model')) for row in loaded)


async def _write_one(item, generate, hand_written=None):
    import developer_skills
    index = developer_skills.index()
    hand_written = set(hand_written if hand_written is not None else developer_skills.hand_written())
    read = {name: path.read_text(encoding='utf-8') for name, path in promoted().items() if name in item['skills_read']}
    draft = await generate(writer_messages(item['digest'], read, index))
    return validate(draft, set(item['request_hashes']), read, hand_written)


async def drain(is_idle, lease=None, generate=None, is_resident=None, wait_s=IDLE_WAIT_S, poll_s=IDLE_POLL_S,
                hand_written=None):
    """Draft skills for queued verified jobs, oldest first, one writer call at a time. Returns the records."""
    records = []
    folder = base() / 'pending'
    for path in sorted(folder.glob('*.json'), key=lambda p: p.stat().st_mtime) if folder.is_dir() else []:
        try:
            item = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        model = item.get('model')
        record = {'date': _today(), 'job': item.get('job'), 'model': model}
        waited = 0.0
        while not is_idle():
            if waited >= wait_s:
                record.update(outcome='postponed', reason='person_active')
                _log(record)
                return records + [record]
            await asyncio.sleep(poll_s)
            waited += poll_s
        if not (is_resident or resident)(model):
            record.update(outcome='postponed', reason='model_not_resident')
            _log(record)
            return records + [record]
        if generate is None:
            from developer_tools import chat_turn

            async def generate(messages):
                reply, _ = await chat_turn(model, messages, [], WRITER_LIMIT_S, format_schema=WRITER_SCHEMA,
                                           num_predict=WRITER_TOKENS)
                return json.loads(reply.get('content') or '')
        item['attempts'] = item.get('attempts', 0) + 1
        _write(path, json.dumps(item, indent=1))
        try:
            if lease is not None:
                async with lease:
                    skill, reason = await _write_one(item, generate, hand_written)
            else:
                skill, reason = await _write_one(item, generate, hand_written)
        except asyncio.CancelledError:
            record.update(outcome='yielded', reason='person_started', attempts=item['attempts'])
            _abandon_if_spent(path, item)
            _log(record)
            records.append(record)
            return records  # the person's request runs now; this job is retried after it
        except Exception as error:  # noqa: BLE001 - one bad draft never stops learning
            record.update(outcome='error', reason=type(error).__name__ + ': ' + str(error)[:200])
            _abandon_if_spent(path, item)
            _log(record)
            records.append(record)
            continue
        record.update(outcome='candidate' if skill else 'refused', reason=reason,
                      **({'name': skill['name'], 'action': skill['action']} if skill else {}))
        if skill:
            _write(_folder('candidates') / f'{skill["name"]}.md', skill_text(skill['description'], skill['body']))
            _write(_folder('candidates') / f'{skill["name"]}.json', json.dumps(
                {'created': _today(), 'action': skill['action'], 'why': skill['why'], 'model': model,
                 'job': item.get('job'), 'skills_read': item['skills_read'], 'status': 'candidate'}, indent=1))
        target = _folder('done')
        shutil.move(str(path), str(target / path.name))  # kept, with its outcome in the log
        _log(record)
        records.append(record)
    return records


def _abandon_if_spent(path, item):
    if item.get('attempts', 0) >= MAX_ATTEMPTS and path.is_file():
        shutil.move(str(path), str(_folder('abandoned') / path.name))


def usage_file():
    import skill_usage
    return base() / 'usage.json' if os.environ.get(ENV_DIR) else skill_usage.DEFAULT_FILE


def record_usage(job_id, history, ok):
    """The skills a native job read and the host's verdict on it (skill_usage, P2)."""
    import skill_usage
    for name in skills_read(history):
        skill_usage.record_read(job_id, name, path=usage_file())
    skill_usage.record_outcome(job_id, ok, path=usage_file())


def usage_report():
    import skill_usage
    return skill_usage.report(usage_file(), skills=sorted(promoted()))


# Promotion and curation -------------------------------------------------------

def promote(name, passes_with, passes_without, runs):
    """Move a candidate into the skills Arc reads, only when the bench subset with it (the candidate
    named in EARENDEL_CANDIDATE_SKILLS) did not score lower than without it on the same tasks/models."""
    source = base() / 'candidates' / f'{name}.md'
    if not NAME.fullmatch(name) or not source.is_file():
        raise ValueError('unknown_candidate')
    meta_path = source.with_suffix('.json')
    meta = json.loads(meta_path.read_text()) if meta_path.is_file() else {}
    meta['bench'] = {'date': _today(), 'passes_with': passes_with, 'passes_without': passes_without, 'runs': runs}
    if passes_with < passes_without:
        meta['status'] = 'rejected_by_bench'
        _write(meta_path, json.dumps(meta, indent=1))
        return False
    shutil.move(str(source), str(_folder('promoted') / f'{name}.md'))
    meta['status'] = 'promoted'
    _write(_folder('promoted') / f'{name}.json', json.dumps(meta, indent=1))
    meta_path.unlink(missing_ok=True)  # moved with the skill, not lost
    return True


def curate(now=None):
    """Move to archived/ the promoted learned skills that skill_usage suggests archiving: read by finished
    jobs none of which the host verified, or idle. A skill promoted less than ARCHIVE_UNUSED_DAYS ago is not
    archived for being unread. Moved with its metadata, never deleted."""
    import skill_usage
    moved = []
    today = datetime.date.today()
    for name, reason in skill_usage.archive_suggestions(usage_file(), skills=sorted(promoted()), now=now):
        path = (base() / 'promoted' / f'{name}.md')
        if not path.is_file():
            continue  # a hand-written skill or a bench candidate: not this module's to move
        meta_path = path.with_suffix('.json')
        meta = json.loads(meta_path.read_text()) if meta_path.is_file() else {}
        since = (meta.get('bench') or {}).get('date') or meta.get('created') or today.isoformat()
        if reason == 'never read' and (today - datetime.date.fromisoformat(since)).days < ARCHIVE_UNUSED_DAYS:
            continue
        target = _folder('archived')
        shutil.move(str(path), str(target / path.name))
        meta.update(status='archived', archived=today.isoformat(), why=reason)
        _write(target / f'{name}.json', json.dumps(meta, indent=1))
        if meta_path.is_file():
            meta_path.unlink()  # its content now lives next to the archived skill
        moved.append(name)
    return moved


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Learned skills: list, promote after a bench comparison, curate.')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('list')
    step = sub.add_parser('promote')
    step.add_argument('name')
    step.add_argument('--passes-with', type=int, required=True)
    step.add_argument('--passes-without', type=int, required=True)
    step.add_argument('--runs', type=int, required=True)
    sub.add_parser('curate')
    sub.add_parser('usage')
    sub.add_parser('bench-shingles', help='print the hashed bench shingles the app bundles')
    arguments = parser.parse_args()
    if arguments.command == 'list':
        for kind in ('candidates', 'promoted', 'archived'):
            folder = base() / kind
            print(kind + ':', ', '.join(sorted(p.stem for p in folder.glob('*.md'))) if folder.is_dir() else '')
    elif arguments.command == 'promote':
        print('promoted' if promote(arguments.name, arguments.passes_with, arguments.passes_without, arguments.runs)
              else 'rejected: the bench scored lower with it')
    elif arguments.command == 'bench-shingles':
        print(json.dumps(sorted(bench_shingles())))
    elif arguments.command == 'usage':
        print(json.dumps(usage_report(), indent=1))
    else:
        print('archived:', ', '.join(curate()) or 'none')

"""Acceptance contract and independent checker (0.3.1; design: docs/acceptance-checks.md).

2026-10-28 native chat: a program was delivered as "Progetto verificato" while its output never
changed with its input. The receipt said verified_build, the reviewer saw no problem, and the only
executed proof was tests Arc wrote itself (L1). The word "verificato" came from "no review concern",
not from anything a person would have seen.

1. contract (before any code, one structured call reading only the request): what kind of artifact
   it is, how a person runs it, and 2-4 checks "given this input, a person sees this", with the
   exact short texts the output must show when the request fixes them. The chat shows the checks
   after "Ecco cosa preparo", so the person can correct a misreading early.
2. checker (at finish, after the host's checks, before the review): it sees neither the code nor
   Arc's tests. It runs the delivered artifact the way a person would, on each check's input
   (the person's attachment when a check names it), and observes the result: what a command-line
   program prints, the text or data file it writes, an image it writes (read by the vision model),
   or what a window draws (the SDK probe records every text the window shows).
3. universal sanity checks, whatever the domain: the output exists and is not empty; two different
   inputs whose expected results differ never give the same output; a small change to an input
   (one number moved, one line dropped) still runs and prints something, and identical output on
   three different inputs means the input is ignored.
4. verdict: 'observed_pass' only when every check ran, was observed and matched, and every sanity
   check passed. Anything else is 'reserved' with a reason code. The delivery's first words are
   written here, by the host, from that verdict (headline): the model never writes them.

Nothing here is task-specific: the checks come from the request, the sanity rules from the shape of
the input. A failed contract call never blocks a job; it only means nobody observed the contract,
and the delivery says so.
"""
import hashlib
import json
import re

KINDS = ('cli', 'file', 'image', 'window', 'none')
MAX_CHECKS = 4
MAX_SHOWS = 6
CONTRACT_LIMIT_S = 600
JUDGE_LIMIT_S = 300
VISION_LIMIT_S = 120
VISION_MODEL = 'qwen3-vl:8b'
RUN_LIMIT_S = 30
OBSERVE_SECONDS = 4
MAX_OBSERVED_CHARS = 4000
MAX_FILE_CHARS = 16 * 1024
MAX_IMAGE_BYTES = 8 * 1024 * 1024
CHECK_DIR = 'build/checker-in'
IMAGE_SUFFIXES = ('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tif', '.tiff', '.webp')
# Finish refusals the checker may cost one job; after that the delivery carries the reservation
# (LEARNINGS 2026-10-25: no single host gate may spend the whole turn budget).
CHECKER_BLOCKS_PER_JOB = 2


def _text(limit):
    return {'type': 'string', 'maxLength': limit}


_GIVEN = {'type': 'object', 'additionalProperties': False, 'required': ['args', 'stdin', 'files', 'keys'],
          'properties': {'args': {'type': 'array', 'maxItems': 20, 'items': _text(400)},
                         'stdin': _text(4000),
                         'files': {'type': 'array', 'maxItems': 3, 'items': {
                             'type': 'object', 'additionalProperties': False, 'required': ['name', 'text'],
                             'properties': {'name': _text(80), 'text': _text(4000)}}},
                         'keys': _text(120)}}
CONTRACT_SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['kind', 'command', 'output', 'checks'],
                   'properties': {
    'kind': {'type': 'string', 'enum': list(KINDS)},
    'command': {'type': 'array', 'maxItems': 6, 'items': _text(200)},
    'output': _text(200),
    'checks': {'type': 'array', 'maxItems': MAX_CHECKS, 'items': {
        'type': 'object', 'additionalProperties': False, 'required': ['given', 'sees', 'shows'],
        'properties': {'given': _GIVEN, 'sees': _text(300),
                       'shows': {'type': 'array', 'maxItems': MAX_SHOWS, 'items': _text(80)}}}}}}

CONTRACT_INSTRUCTION = '''<role>
You write the acceptance contract for software another developer will build from the user's
request. You see only the request. Later a separate checker runs what was delivered the way the
user would, and compares what it shows with your checks.
</role>

<task>
- kind: cli (prints in the terminal), file (writes a text or data file), image (writes an image),
  window (a Mac window app), none (nothing the user can run).
- command: how the user runs it: ["{program}"] for a compiled program, or the interpreter and the
  script file (for example ["python3", "main.py"]).
- output: for file and image, the file name it writes; otherwise "".
- checks: 2 to 4, each "given this input, the user sees this". given: the arguments, the standard
  input, small text files the check creates (name and content, named in the arguments), and for a
  window the keys as KEY@SECONDS separated by commas. Give the checks inputs whose correct results
  differ, so a program that ignores its input cannot pass them all. When the user attached a file,
  one check uses its name as given. For a program that works on the files of a folder, name them
  folder/file (for example foto/mare.jpg) and give the folder as the argument.
- sees: one sentence, in the request's language, of what the user sees.
- shows: short exact texts (a number, a word, a line) the output must contain, only when they follow
  with certainty from the request and the given input; otherwise an empty list.
</task>

<output>Return only the JSON object required by the schema.</output>'''

JUDGE_SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['checks'], 'properties': {
    'checks': {'type': 'array', 'maxItems': MAX_CHECKS, 'items': {
        'type': 'object', 'additionalProperties': False, 'required': ['index', 'matches', 'quote'],
        'properties': {'index': {'type': 'integer', 'minimum': 0, 'maximum': MAX_CHECKS - 1},
                       'matches': {'type': 'boolean'}, 'quote': _text(300)}}}}}

JUDGE_INSTRUCTION = '''<role>
You compare what a program showed with what its user expects. You do not see its code.
</role>

<task>
For each check: matches is true only if the observed output shows what the user expects to see.
quote: copy the exact part of the observed output that shows it ("" when it does not match).
</task>

<output>Return only the JSON object required by the schema.</output>'''

VISION_SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['matches', 'saw'], 'properties': {
    'matches': {'type': 'boolean'}, 'saw': _text(400)}}

VISION_PROMPT = ('Describe what this image shows in one or two sentences (saw). Then say whether it shows '
                 'this (matches): {sees}')

# The delivery's reason, written by the host (Italian, like every chat text).
REASONS = {
    'no_contract': 'non ho potuto preparare le prove per usarlo come lo useresti tu, quindi nessuno l’ha visto funzionare',
    'not_runnable': 'non c’è niente da eseguire che io possa provare come lo useresti',
    'not_executed': 'non sono riuscito a eseguire il programma come lo useresti',
    'stale': 'il codice è cambiato dopo l’ultima prova, quindi la versione consegnata non è stata provata',
    'program_failed': 'il programma si è fermato o non ha risposto in una delle prove',
    'no_output': 'in una delle prove il programma non ha mostrato niente',
    'input_ignored': 'con dati diversi il programma ha dato esattamente lo stesso risultato, quindi sembra ignorare i dati che riceve',
    'not_coherent': 'con un piccolo cambiamento ai dati il programma si è fermato o non ha mostrato niente',
    'traceback': 'con un file che non esiste il programma ha mostrato un errore interno invece di un messaggio chiaro',
    'not_repeatable': 'rilanciato sugli stessi file, il programma li ha cambiati una seconda volta',
    'missing_text': 'in una delle prove il risultato non contiene quello che la richiesta fa aspettare',
    'not_matched': 'in una delle prove il risultato non corrisponde a quello che la richiesta fa aspettare',
    'not_judged': 'non ho potuto confrontare il risultato di ogni prova con quello che ti aspetti',
}
BLOCKING = ('program_failed', 'no_output', 'input_ignored', 'not_coherent', 'traceback', 'not_repeatable',
            'missing_text', 'not_matched')


def contract_messages(request, runtime, files=None):
    """files: [(name, first lines)] of the person's attached files, or None."""
    attached = ''
    if files:
        attached = '\n<attached_files>\n' + '\n'.join(f'{name}:\n{lines}' for name, lines in files) + '\n</attached_files>'
    return [{'role': 'system', 'content': CONTRACT_INSTRUCTION},
            {'role': 'user', 'content': f'<request>\n{request}\n</request>\n<runtime>{runtime}</runtime>{attached}'}]


# A file name, or one folder and a file in it (foto/mare.jpg: a program that works on a folder, rc1 row 37).
_SAFE_NAME = re.compile(r'[\w][\w.-]{0,79}(/[\w][\w.-]{0,79})?')


def shows_traceback(output):
    """The output of an interpreter that stopped on an uncaught error (Python, Node)."""
    return 'Traceback (most recent call last)' in output or re.search(r'(?m)^\s+at .+:\d+:\d+\)?$', output) is not None


def validate_contract(value):
    """The contract, cleaned, or None when it cannot be checked. Checks the host cannot run as given
    (an unsafe file name, keys outside observe_app's syntax) are dropped, never repaired."""
    if not isinstance(value, dict) or value.get('kind') not in KINDS:
        return None
    command = [part for part in value.get('command') or [] if isinstance(part, str) and part]
    checks = []
    for check in value.get('checks') or []:
        if not isinstance(check, dict) or not isinstance(check.get('sees'), str) or not check['sees'].strip():
            continue
        given = check.get('given') if isinstance(check.get('given'), dict) else {}
        files = [f for f in given.get('files') or [] if isinstance(f, dict)]
        if any(not isinstance(f.get('name'), str) or not _SAFE_NAME.fullmatch(f['name']) or '..' in f['name']
               or not isinstance(f.get('text'), str) for f in files):
            continue
        keys = given.get('keys') if isinstance(given.get('keys'), str) else ''
        if keys and not re.fullmatch(r'[A-Za-z0-9]{1,8}@\d{1,2}(\.\d)?(,[A-Za-z0-9]{1,8}@\d{1,2}(\.\d)?){0,9}', keys):
            continue
        checks.append({'given': {'args': [str(a) for a in given.get('args') or []],
                                 'stdin': given.get('stdin') if isinstance(given.get('stdin'), str) else '',
                                 'files': [{'name': f['name'], 'text': f['text']} for f in files], 'keys': keys},
                       'sees': check['sees'].strip(),
                       'shows': [s.strip() for s in check.get('shows') or [] if isinstance(s, str) and s.strip()][:MAX_SHOWS]})
    if value['kind'] != 'none' and (not command and value['kind'] != 'window' or not checks):
        return None
    output = value.get('output') if isinstance(value.get('output'), str) else ''
    if output and (not _SAFE_NAME.fullmatch(output.split('/')[-1]) or '..' in output or output.startswith('/')):
        output = ''
    return {'kind': value['kind'], 'command': command, 'output': output, 'checks': checks[:MAX_CHECKS]}


def contract_text(contract):
    """The lines the chat shows after "Ecco cosa preparo", so the person can correct a misreading."""
    if not contract or not contract.get('checks'):
        return ''
    lines = ['Lo considero riuscito se:']
    for index, check in enumerate(contract['checks'], 1):
        given = check['given']
        parts = [' '.join(given['args'])] if given['args'] else []
        parts += [f['name'] for f in given['files'] if f['name'] not in given['args']]
        if given['stdin']:
            first = given['stdin'].strip().split('\n')[0].strip() if given['stdin'].strip() else ''
            parts.append('dati «' + (first[:40] + ('…' if len(first) > 40 or '\n' in given['stdin'].strip() else '')) + '»')
        if given['keys']:
            parts.append('tasti ' + given['keys'])
        lead = f'{index}. con ' + ', '.join(parts) + ': ' if parts else f'{index}. '
        lines.append(lead + check['sees'])
    lines.append('Se ho capito male, dimmelo qui.')
    return '\n'.join(lines)


# Observation ------------------------------------------------------------------

def normalize(text):
    """Lines without trailing whitespace, no trailing blank lines (what a person would compare)."""
    return '\n'.join(line.rstrip() for line in str(text).replace('\r\n', '\n').split('\n')).strip('\n')


def _squash(text):
    return ' '.join(str(text).split()).casefold()


def shows_found(fragment, observed):
    """A fragment the output must show: whitespace- and case-insensitive; a number must stand alone
    (12 is not found inside 120 or 3.12)."""
    needle, hay = _squash(fragment), _squash(observed)
    if not needle:
        return True
    if re.fullmatch(r'[-+]?[0-9]+([.,][0-9]+)?', needle):
        return re.search(r'(?<![\w.,])' + re.escape(needle) + r'(?![\w]|[.,][0-9])', hay) is not None
    return needle in hay


def input_key(given):
    """Identity of a run's input: arguments, standard input, created files, keys."""
    return hashlib.sha256(json.dumps([given.get('args'), given.get('stdin'), given.get('files'), given.get('keys'),
                                      given.get('attachment'), given.get('attachment_text')],
                                     sort_keys=True).encode()).hexdigest()


def has_input(given):
    return bool(given.get('args') or given.get('stdin') or given.get('files') or given.get('keys')
                or given.get('attachment'))


def perturbations(given, attachments=None):
    """Up to two small changes of one text input: one number moved by one in the last line that has
    one, and the last line dropped (when there are at least two). Deterministic, domain-free."""
    target, text = None, None
    if given.get('stdin', '').strip():
        target, text = 'stdin', given['stdin']
    elif given.get('files'):
        target, text = 'file', given['files'][0]['text']
    elif given.get('attachment') and attachments and isinstance(attachments.get(given['attachment']), str):
        target, text = 'attachment', attachments[given['attachment']]
    if target is None or not text.strip():
        return []
    lines = text.split('\n')
    made = []
    for index in range(len(lines) - 1, -1, -1):
        match = re.search(r'[0-9]+', lines[index])
        if match:
            changed = lines[:index] + [lines[index][:match.start()] + str(int(match.group()) + 1)
                                       + lines[index][match.end():]] + lines[index + 1:]
            made.append(('number', '\n'.join(changed)))
            break
    filled = [i for i, line in enumerate(lines) if line.strip()]
    if len(filled) >= 2:
        made.append(('line', '\n'.join(lines[:filled[-1]] + lines[filled[-1] + 1:])))
    out = []
    for how, changed in made:
        if changed == text:
            continue
        new = json.loads(json.dumps(given))
        if target == 'stdin':
            new['stdin'] = changed
        elif target == 'file':
            new['files'][0]['text'] = changed
        else:
            new['attachment_text'] = changed
        out.append((how, new))
    return out


def sanity(contract, observations):
    """Universal checks on what was observed, independent of the domain. Returns [(reason, detail)].

    observations: one dict per run, in order: {'origin': 'check'|'perturbation', 'index', 'given',
    'ran', 'timed_out', 'observed', 'key'}; 'observed' is the normalized text (or an image digest)."""
    found = []
    # Probes (rc1 trial rows 35 and 37): a file that does not exist, and a second run on the files the
    # first run changed. They are judged only on these two questions.
    for row in observations:
        if not row.get('ran') or row.get('origin') != 'probe':
            continue
        if row.get('how') == 'missing_file' and shows_traceback(str(row.get('text') or '')):
            found.append(('traceback', 'con un file che non esiste: errore interno del programma'))
        elif row.get('how') == 'twice' and row.get('changed_again'):
            found.append(('not_repeatable', f"dopo il secondo avvio: {row.get('names') or ''}"))
    observations = [row for row in observations if row.get('origin') != 'probe']
    for row in observations:
        if not row.get('ran'):
            continue
        what = 'una prova' if row['origin'] == 'check' else 'un piccolo cambiamento ai dati'
        if row.get('timed_out'):
            found.append(('program_failed' if row['origin'] == 'check' else 'not_coherent',
                          f'{what}: il programma non ha finito entro {RUN_LIMIT_S} secondi'))
        elif not str(row.get('observed') or '').strip():
            found.append(('no_output' if row['origin'] == 'check' else 'not_coherent', f'{what}: nessun risultato'))
    ran = [row for row in observations if row.get('ran') and not row.get('timed_out')
           and str(row.get('observed') or '').strip() and has_input(row['given'])]
    checks = contract.get('checks') or []
    # Two checks whose expected results differ, on different inputs, with the same output.
    for i, first in enumerate(ran):
        for second in ran[i + 1:]:
            if first['origin'] != 'check' or second['origin'] != 'check' or first['key'] == second['key']:
                continue
            a, b = checks[first['index']], checks[second['index']]
            expected_differ = (_squash(a['sees']) != _squash(b['sees'])
                               or sorted(map(_squash, a['shows'])) != sorted(map(_squash, b['shows'])))
            if expected_differ and first['observed'] == second['observed']:
                found.append(('input_ignored', f'le prove {first["index"] + 1} e {second["index"] + 1} hanno dati '
                                               'diversi e risultati attesi diversi, ma lo stesso risultato'))
    # Three or more different inputs, one output: the input is ignored whatever the contract says.
    by_output = {}
    for row in ran:
        by_output.setdefault(row['observed'], set()).add(row['key'])
    if len(ran) >= 3 and any(len(keys) >= 3 and len(keys) == len({r['key'] for r in ran}) for keys in by_output.values()):
        if not any(reason == 'input_ignored' for reason, _ in found):
            found.append(('input_ignored', f'{len({r["key"] for r in ran})} dati diversi, sempre lo stesso risultato'))
    return found


def verdict(contract, observations, judged=None, source_state=None):
    """The host's verdict. judged: {index: {'matches': bool, 'quote' or 'saw': str}} for checks without
    `shows` (the judge or the vision model), host-verified."""
    base = {'source_state': source_state, 'checks': len((contract or {}).get('checks') or []),
            'ran': sum(1 for row in observations if row.get('ran'))}
    if not contract:
        return {**base, 'state': 'reserved', 'reason': 'no_contract', 'detail': ''}
    if contract['kind'] == 'none':
        return {**base, 'state': 'reserved', 'reason': 'not_runnable', 'detail': ''}
    rows = [row for row in observations if row['origin'] == 'check']
    if not rows or any(not row.get('ran') for row in rows):
        missing = [row for row in rows if not row.get('ran')]
        detail = missing[0].get('why', '') if missing else ''
        return {**base, 'state': 'reserved', 'reason': 'not_executed', 'detail': detail}
    problems = sanity(contract, observations)
    for row in rows:
        check = contract['checks'][row['index']]
        if row.get('timed_out') or not str(row.get('observed') or '').strip():
            continue  # sanity already names it
        missing = [s for s in check['shows'] if not shows_found(s, row.get('text', row['observed']))]
        if missing:
            problems.append(('missing_text', f'prova {row["index"] + 1}: manca «{missing[0]}»'))
        elif not check['shows']:
            answer = (judged or {}).get(row['index'])
            if answer is None:
                problems.append(('not_judged', f'prova {row["index"] + 1}'))
            elif not answer.get('matches'):
                problems.append(('not_matched', f'prova {row["index"] + 1}: ' + str(answer.get('saw') or '')[:200]))
    if problems:
        order = {reason: i for i, reason in enumerate(REASONS)}
        problems.sort(key=lambda item: order.get(item[0], 99))
        return {**base, 'state': 'reserved', 'reason': problems[0][0], 'detail': problems[0][1],
                'problems': [list(p) for p in problems[:6]]}
    return {**base, 'state': 'observed_pass', 'reason': None, 'detail': ''}


def judge_messages(contract, observations, indexes):
    rows = {row['index']: row for row in observations if row['origin'] == 'check'}
    items = [{'index': i, 'user_gives': contract['checks'][i]['given'], 'user_expects': contract['checks'][i]['sees'],
              'observed_output': str(rows[i].get('text', rows[i]['observed']))[:MAX_OBSERVED_CHARS]} for i in indexes]
    return [{'role': 'system', 'content': JUDGE_INSTRUCTION},
            {'role': 'user', 'content': json.dumps({'checks': items}, ensure_ascii=False, indent=1)}]


def judged_answers(value, observations):
    """The judge's answers the host can stand behind: a match counts only with a quote found in the
    observed output (a model's yes is not evidence; LEARNINGS 2026-10-25, host-checkable evidence)."""
    rows = {row['index']: row for row in observations if row['origin'] == 'check'}
    out = {}
    for item in (value or {}).get('checks') or []:
        index = item.get('index')
        if index not in rows or index in out:
            continue
        quote = _squash(item.get('quote') or '')
        found = len(quote) >= 2 and quote in _squash(rows[index].get('text', rows[index]['observed']))
        out[index] = {'matches': bool(item.get('matches')) and found, 'saw': item.get('quote') or ''}
    return out


# Running ----------------------------------------------------------------------

def _argv(contract, args):
    from developer_acceptance import program_argv
    return program_argv({'command': contract['command'] or ['{program}'], 'examples': []}, args)


def _frames_text(frames):
    """What the window shows at the end: the texts of its last frame, one per line."""
    for frame in reversed(frames or []):
        texts = [str(item['text']) for item in frame.get('items', []) if isinstance(item, dict) and 'text' in item]
        if texts:
            return '\n'.join(texts)
    return ''


async def _run_one(workspace, contract, given, attachments, cancel_event):
    """One run as a person would make it; returns the observation (without origin/index)."""
    args = list(given['args'])
    stdin = given['stdin']
    written = []
    row = {'given': given, 'key': input_key(given), 'ran': False, 'timed_out': False, 'observed': ''}
    try:
        for item in given['files']:
            workspace.write_output(f'{CHECK_DIR}/{item["name"]}', item['text'].encode('utf-8'))
            written.append(item['name'])
        for name, data in (attachments or {}).items():
            if name in args or name == given.get('attachment'):
                text = given.get('attachment_text')
                payload = text.encode('utf-8') if isinstance(text, str) else (data.encode('utf-8') if isinstance(data, str) else data)
                workspace.write_output(f'{CHECK_DIR}/{name}', payload)
                written.append(name)
                if name not in args:
                    args.append(name)
        args = [f'{CHECK_DIR}/{a}' if a in written else a for a in args]
        output = contract.get('output') or ''
        if output:
            try:
                workspace.remove_output('build/' + output.split('/')[-1])
            except (OSError, ValueError):
                pass
        if contract['kind'] == 'window':
            result = await workspace.observe_app(OBSERVE_SECONDS, given['keys'], cancel_event)
            if not result.get('frames'):
                return {**row, 'why': result.get('reason') or 'no_frames'}
            text = normalize(_frames_text(result['frames']))
            return {**row, 'ran': True, 'observed': text, 'text': text}
        argv = _argv(contract, args)
        result = await workspace.run_command(argv, cancel_event=cancel_event, timeout=RUN_LIMIT_S,
                                             stdin=stdin.encode('utf-8') if stdin else None)
        if result.get('exit_code') is None and not result.get('timed_out'):
            return {**row, 'why': result.get('reason') or 'not_run', 'argv': argv}
        printed = normalize(result.get('stdout') or '') or normalize(result.get('stderr') or '')
        row = {**row, 'ran': True, 'timed_out': bool(result.get('timed_out')), 'exit_code': result.get('exit_code'),
               'argv': argv, 'observed': printed, 'text': printed}
        if contract['kind'] in ('file', 'image') and output:
            data = _read_output(workspace, output)
            if data is None:
                return {**row, 'observed': '', 'text': printed, 'why': 'output_missing'}
            if contract['kind'] == 'image' or output.lower().endswith(IMAGE_SUFFIXES):
                return {**row, 'observed': 'image:' + hashlib.sha256(data).hexdigest(), 'image': data, 'text': printed}
            content = normalize(data.decode('utf-8', 'replace'))[:MAX_FILE_CHARS]
            return {**row, 'observed': content, 'text': content + ('\n' + printed if printed else '')}
        return row
    finally:
        for name in written:
            try:
                workspace.remove_output(f'{CHECK_DIR}/{name}')
            except (OSError, ValueError):
                pass


def _read_output(workspace, output):
    """The file the program wrote: under build/ (the only folder a run may write), by its name."""
    name = output.split('/')[-1]
    for path in dict.fromkeys(('build/' + name, output if output.startswith('build/') else 'build/' + output)):
        reader = getattr(workspace, 'read_output_bytes', None)
        try:
            if reader is not None:
                return reader(path, MAX_IMAGE_BYTES)
            return workspace.read_output(path, MAX_FILE_CHARS * 4).encode('utf-8')
        except (OSError, ValueError, UnicodeError):
            continue
    return None


async def check(workspace, contract, attachments=None, judge=None, vision=None, cancel_event=None,
                source_state=None):
    """Run the contract on the delivered artifact and return the host's verdict plus what was observed.

    judge(messages, schema) -> value and vision(prompt, image_bytes) -> {'matches', 'saw'} are model
    calls on models that never saw the code; either may be None (then checks without `shows` stay
    unjudged and the verdict says so)."""
    observations = []
    if contract and contract['kind'] != 'none':
        attachments = {name: data for name, data in (attachments or {}).items()}
        for index, check_ in enumerate(contract['checks']):
            given = dict(check_['given'])
            names = [name for name in attachments if name in given['args']]
            if names:
                given['attachment'] = names[0]
            row = await _run_one(workspace, contract, given, attachments, cancel_event)
            observations.append({'origin': 'check', 'index': index, **row})
        if contract['kind'] != 'window':
            texts = {name: (data.decode('utf-8') if isinstance(data, bytes) else data)
                     for name, data in attachments.items() if _decodes(data)}
            for row in list(observations):
                if not row.get('ran') or not has_input(row['given']):
                    continue
                for how, given in perturbations(row['given'], texts):
                    changed = await _run_one(workspace, contract, given, attachments, cancel_event)
                    observations.append({'origin': 'perturbation', 'index': row['index'], 'how': how, **changed})
                break
    judged = {}
    if contract and contract['kind'] != 'none':
        rows = [row for row in observations if row['origin'] == 'check' and row.get('ran')
                and not contract['checks'][row['index']]['shows'] and str(row.get('observed') or '').strip()]
        images = [row for row in rows if row.get('image') is not None]
        texts = [row for row in rows if row.get('image') is None]
        if texts and judge is not None:
            try:
                value = await judge(judge_messages(contract, observations, [row['index'] for row in texts]), JUDGE_SCHEMA)
                judged.update(judged_answers(value, observations))
            except (ValueError, OSError, TimeoutError):
                pass
        for row in images:
            if vision is None:
                continue
            try:
                answer = await vision(VISION_PROMPT.format(sees=contract['checks'][row['index']]['sees']), row['image'])
                judged[row['index']] = {'matches': bool(answer.get('matches')), 'saw': str(answer.get('saw') or '')[:400]}
            except (ValueError, OSError, TimeoutError):
                pass
    result = verdict(contract, observations, judged, source_state)
    result['observed'] = [{key: (str(row.get(key))[:300] if key in ('observed', 'text') else row.get(key))
                           for key in ('origin', 'index', 'how', 'ran', 'timed_out', 'exit_code', 'observed', 'why')
                           if key in row} for row in observations][:12]
    return result


def _decodes(data):
    if isinstance(data, str):
        return True
    try:
        data.decode('utf-8')
        return True
    except (UnicodeError, AttributeError):
        return False


def ollama_vision(chat, model=VISION_MODEL):
    """vision(prompt, image bytes) on the local vision model, which never sees the code."""
    import base64

    async def vision(prompt, image):
        reply, _ = await chat(model, [{'role': 'user', 'content': prompt,
                                       'images': [base64.b64encode(image).decode('ascii')]}], [],
                              VISION_LIMIT_S, format_schema=VISION_SCHEMA, num_predict=600, num_ctx=8192)
        value = json.loads(reply.get('content') or '')
        if not isinstance(value, dict) or not isinstance(value.get('matches'), bool):
            raise ValueError('vision_invalid')
        return value
    return vision


# The host's word -------------------------------------------------------------

def labelled_verified(result):
    """True only when the delivery may say "Progetto verificato": the job delivered, no review concern
    is open, and the checker observed the contract passing on the delivered source. Bench rows and
    the chat use this one function, so the label and the false-accept metric never disagree."""
    acceptance = (result or {}).get('acceptance') or {}
    return bool((result or {}).get('ok')) and not (result or {}).get('review_concerns') \
        and acceptance.get('state') == 'observed_pass'


def reservation(acceptance):
    """The host's sentence for a delivery the checker did not observe passing."""
    acceptance = acceptance or {}
    reason = REASONS.get(acceptance.get('reason') or 'no_contract', REASONS['no_contract'])
    detail = str(acceptance.get('detail') or '').strip()
    return reason + (f' ({detail})' if detail and acceptance.get('reason') in BLOCKING else '')


def headline(verification, concerns, acceptance):
    """First sentence of a delivery, always written here. "Progetto verificato" only when the checker
    observed the contract passing and no review concern is open; otherwise "Consegnato con riserve"
    with the reason."""
    if not concerns and (acceptance or {}).get('state') == 'observed_pass':
        return f'Progetto verificato: {verification}.'
    parts = []
    if (acceptance or {}).get('state') != 'observed_pass':
        parts.append(reservation(acceptance))
    if concerns:
        detail = ' '.join(concerns.replace('Not delivered. Verified problems:', '').split())[:600]
        parts.append(f'la revisione del codice segnala ancora: {detail}')
    return (f'Consegnato con riserve: {verification}, ma ' + '; inoltre '.join(parts).rstrip('.') + '. '
            'Provalo e, se qualcosa non va, scrivimelo qui: continuo dallo stesso progetto.')


def feedback(result):
    """What the actor reads when the checker refuses a finish: what a person would have seen."""
    lines = [f'{reason}: {detail}' for reason, detail in result.get('problems') or [[result['reason'], result['detail']]]]
    return {'ok': False, 'verified': False, 'stage': 'checker', 'reason': result['reason'], 'problems': lines,
            'observed': [row for row in result.get('observed', []) if row.get('origin') == 'check'][:4],
            'note': 'An independent checker ran the program the way the user will, on inputs it chose from the '
                    'request, and compared what it saw with what the user expects. Fix the program so its output '
                    'follows its input; do not special-case these inputs.'}

#!/usr/bin/env python3
"""Arc Bench runner (ROADMAP M1.1).

    python3 bench/run.py --task <id|id,id|quick|all> --model <tag> --loop <plan|tool> [--offline]

For each task: a fresh workspace under output/bench/<date>/<task>-<model>-<loop>/ (in the primary
checkout, so evidence outlives a session's worktree), the task's
request.txt sent through the developer job class the app selects (developer_runtime), then the
task's hidden verifier run against the delivered project, outside the model's view. One line
per run is appended to bench/results.jsonl (schema in bench/README.md); everything else stays
in the evidence directory.

Outcome rules (bench/README.md):
  pass       the job finished (host build/tests + review) and the verifier printed PASS
  fail       the job failed, or the verifier printed FAIL (the verifier still runs after a
             failed job when sources exist, for diagnosis; that never turns it into a pass)
  error      harness, engine or verifier failure: not the model's fault; `notes` carries the
             actual error text (Ollama server.log lines for engine failures)

Runs are serial and refuse to start while another inference run is active.
"""
import argparse
import asyncio
import contextlib
import datetime
import fcntl
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / 'bench' / 'tasks'
RESULTS = ROOT / 'bench' / 'results.jsonl'


def primary_checkout(root=ROOT):
    """The main working tree: evidence must outlive a session's worktree (output/ is ignored)."""
    common = subprocess.run(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'], cwd=root,
                            capture_output=True, text=True).stdout.strip()
    return Path(common).parent if common.endswith('/.git') else root


EVIDENCE_ROOT = primary_checkout()
OUTPUT = EVIDENCE_ROOT / 'output' / 'bench'
SERVER_LOG = Path.home() / '.ollama' / 'logs' / 'server.log'
RUNNER = 'bench/run.py v1'
LOOPS = {'plan': 'plan', 'tool': 'tools'}   # bench loop name -> developer_settings engine
# Job reasons that mean the engine, not the model, failed (developer_tools.chat_turn).
ENGINE_REASONS = {'local_model_failed', 'local_model_invalid', 'local_model_incomplete',
                  'local_model_truncated', 'invalid_upstream_response'}
ENGINE_LINE = re.compile(r'panic|fatal|level=ERROR|runner .*(terminated|exited)|signal arrived', re.I)
ACTIVE_PATTERN = re.compile(r'bench/run\.py|developer_evaluation\.py|review_evaluation\.py')
VERIFIER_TIMEOUT_S = 1800
REQUIRED_TOOLS = {'rust': ('rustc', 'clang'), 'python': ('python',), 'node': ('node',)}


class HarnessError(Exception):
    """The run could not measure the model; recorded as outcome `error`."""


# Selection -------------------------------------------------------------------------------

def load_tasks(selector, tasks_dir=TASKS):
    every, retired = [], {}
    for path in sorted(tasks_dir.glob('*/task.json')):
        task = json.loads(path.read_text())
        task['dir'] = path.parent
        (retired if task.get('retired') else {}).update({task['id']: task})
        if not task.get('retired'):
            every.append(task)
    if selector == 'all':
        return every
    if selector == 'quick':
        return [task for task in every if task.get('quick')]
    wanted = [name.strip() for name in selector.split(',') if name.strip()]
    by_id = {**retired, **{task['id']: task for task in every}}   # retired tasks run only by explicit id
    unknown = [name for name in wanted if name not in by_id]
    if unknown:
        raise SystemExit(f'unknown task(s): {", ".join(unknown)}; known: {", ".join(sorted(by_id))}')
    return [by_id[name] for name in wanted]


def verifier_path(task):
    """The hidden verifier, or None for `audited` tasks (they cannot produce a bench PASS)."""
    name = task.get('verifier') or {'real': 'verify_real.py', 'hidden': 'verify.py'}.get(task.get('kind'))
    path = task['dir'] / name if name else None
    return path if path and path.is_file() else None


# Preflight -------------------------------------------------------------------------------

def other_runs(ps_output=None, own=None):
    """Processes of another inference run (this runner, developer or review evaluations)."""
    own = own if own is not None else {os.getpid(), os.getppid()}
    if ps_output is None:
        ps_output = subprocess.run(['ps', '-axo', 'pid=,command='], capture_output=True, text=True).stdout
    found = []
    for line in ps_output.splitlines():
        pid, _, command = line.strip().partition(' ')
        if pid.isdigit() and int(pid) not in own and ACTIVE_PATTERN.search(command) and 'grep' not in command:
            found.append(line.strip())
    return found


@contextlib.contextmanager
def run_lock(directory):
    directory.mkdir(parents=True, exist_ok=True)
    handle = open(directory / '.lock', 'a+')
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        raise SystemExit(f'another bench run holds {directory / ".lock"}; runs are serial')
    try:
        handle.seek(0)
        handle.truncate()
        handle.write(str(os.getpid()))
        handle.flush()
        yield
    finally:
        fcntl.flock(handle, fcntl.LOCK_UN)
        handle.close()


def ollama_url():
    import resident_model
    return resident_model.OLLAMA_URL


def model_digest(model, url):
    with urllib.request.urlopen(url + '/api/tags', timeout=10) as response:
        models = {row['name']: row for row in json.load(response).get('models', [])}
    if model not in models:
        raise SystemExit(f'model {model} is not installed in Ollama ({url}); the runner never pulls')
    return models[model].get('digest', '')[:12]


def loopback(url):
    host = urllib.parse.urlparse(url).hostname or ''
    if host == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def git_state(root=ROOT):
    """Commit and whether code that affects the measurement differs from it (LEARNINGS
    2026-10-18: a benchmark must run committed code)."""
    sha = subprocess.run(['git', 'rev-parse', '--short=8', 'HEAD'], cwd=root,
                         capture_output=True, text=True).stdout.strip() or 'unknown'
    status = subprocess.run(['git', 'status', '--porcelain', '--', 'scripts', 'bench', 'tests'],
                            cwd=root, capture_output=True, text=True).stdout
    dirty = [line for line in status.splitlines() if not line.endswith('bench/results.jsonl')]
    return sha, dirty


# Engine log ------------------------------------------------------------------------------

def log_offset(path=SERVER_LOG):
    try:
        return path.stat().st_size
    except OSError:
        return None


def engine_failures(offset, path=SERVER_LOG, limit=12):
    """Error lines Ollama wrote since `offset` (panics, runner deaths), newest last."""
    if offset is None:
        return []
    try:
        with open(path, 'rb') as handle:
            size = handle.seek(0, os.SEEK_END)
            handle.seek(offset if offset <= size else 0)   # rotated log: read the new one whole
            text = handle.read().decode('utf-8', 'replace')
    except OSError:
        return []
    lines = [line.strip() for line in text.splitlines() if ENGINE_LINE.search(line) and '[GIN]' not in line]
    return [line[:400] for line in lines[-limit:]]


# The job: the app's developer path -------------------------------------------------------

# --review-model: measure another build of the reviewer (M1.7: Heavy GGUF vs MLX) without
# changing which model the installed name points to. None = the app's own choice.
REVIEW_MODEL = None
# --no-brief: the job without M1.8's spec-first step, for comparison with runs made before it.
BRIEF = True
# --no-acceptance: the job without the acceptance-by-execution step, for comparison.
ACCEPTANCE = True
# --no-contract: the job without the acceptance checker's contract step (developer_checker), for comparison.
CONTRACT = True
# --no-shell: run_command as one allowlisted program without /bin/sh, as before 2026-10-24.
SHELL = True
# --delegate: Arc may hand focused questions to a fresh-context subagent (developer_subagent).
DELEGATE = False


def job_class_for(contract, loop):
    """developer_runtime.developer_job_class with the app setting forced to `loop`, so the
    bench measures exactly the class (and reviewer) the app would run."""
    import developer_runtime
    import developer_settings
    original, original_review = developer_settings.engine, developer_runtime.review_model
    developer_settings.engine = lambda: LOOPS[loop]
    if REVIEW_MODEL:
        developer_runtime.review_model = lambda: REVIEW_MODEL
    try:
        job_class = developer_runtime.developer_job_class(contract)
        if not BRIEF and getattr(job_class, 'brief_first', False):
            job_class = type(job_class.__name__, (job_class,), {'brief_first': False})
        if not ACCEPTANCE and getattr(job_class, 'acceptance_first', False):
            job_class = type(job_class.__name__, (job_class,), {'acceptance_first': False})
        if not CONTRACT and getattr(job_class, 'contract_first', False):
            job_class = type(job_class.__name__, (job_class,), {'contract_first': False})
        if not SHELL and getattr(job_class, 'shell', False):
            job_class = type(job_class.__name__, (job_class,), {'shell': False})
        if DELEGATE:
            job_class = type(job_class.__name__, (job_class,), {'delegate': True})
        return job_class
    finally:
        developer_settings.engine = original
        developer_runtime.review_model = original_review


def routed_body(task, request):
    """The chat body as the app has it after the chat model chose to develop (chat_agent,
    M1.0): the bench measures the developer job, so the route comes from task.json, never from
    a model or keywords. Graphical = a native window app built on the host SDK."""
    import hashlib
    import developer_intent
    body = {'user_message': request}
    current = developer_intent._current(body)
    body['earendel_route'] = {'route': 'develop', 'runtime': task.get('language'), 'graphical': bool(task.get('graphical')),
                              'desktop': bool(task.get('desktop')), 'file_format': '', 'task': '', 'source': 'bench',
                              'text_sha256': hashlib.sha256((current or '').encode('utf-8')).hexdigest()}
    return body


async def run_job(task, request, model, loop, project, evidence, log):
    """Returns the job result (history and transcript written to `evidence`)."""
    from developer_intent import developer_request
    from developer_workspace import Workspace
    contract = developer_request(routed_body(task, request))
    if not contract:
        raise HarnessError('request_not_selected: developer_request() returned no contract')
    if contract.get('skill_error'):
        raise HarnessError(f'request_rejected: {contract["skill_error"]}')
    job_class = job_class_for(contract, loop)
    workspace = Workspace(project)
    admission = await workspace.admission()
    if not admission.get('ok'):
        raise HarnessError(f'workspace admission failed: {admission.get("reason")}')
    tools = admission['prerequisites']['tools']
    missing = [name for name in REQUIRED_TOOLS.get(contract['runtime'], ()) if not tools.get(name)]
    if missing:
        raise HarnessError(f'project_prerequisite_missing: {", ".join(missing)}')
    started = time.monotonic()

    async def notify(text):
        log(f'{(time.monotonic() - started) / 60:6.1f} min  {text}')

    job = job_class(workspace, contract, model, notify=notify)
    review = getattr(job_class, 'review_v2_model', None)
    log(f'job class {job_class.__name__}, runtime {contract["runtime"]}, review model {review or model}')
    try:
        result = await job.run()
    finally:
        transcript = getattr(job, 'messages', None)
        if transcript:
            write_json(evidence / 'transcript.json', transcript)
    payload = result.pop('payload', None)
    if payload and result.get('name'):
        (evidence / Path(result['name']).name).write_bytes(payload)
    result['review_model'] = review or model
    result['job_class'] = job_class.__name__
    result['contract'] = {key: contract.get(key) for key in ('runtime', 'role', 'request_sha256', 'limit_s')}
    return result


def run_verifier(verifier, project, keep, python=sys.executable, timeout=VERIFIER_TIMEOUT_S):
    """Verifier contract: prints `PASS: ...` and exits 0, or `FAIL: ...` lines and exits 1.
    Anything else (crash, timeout, no verdict) is a verifier error, never a model failure."""
    keep.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    try:
        done = subprocess.run([python, '-B', str(verifier), str(project), '--keep', str(keep)],
                              capture_output=True, text=True, timeout=timeout, cwd=keep)
        stdout, stderr, code = done.stdout, done.stderr, done.returncode
    except subprocess.TimeoutExpired as error:
        stdout, stderr, code = error.stdout or '', error.stderr or '', None
        stdout = stdout.decode() if isinstance(stdout, bytes) else stdout
        stderr = stderr.decode() if isinstance(stderr, bytes) else stderr
    (keep / 'verifier.log').write_text(f'exit {code}\n--- stdout\n{stdout}\n--- stderr\n{stderr}')
    lines = stdout.splitlines()
    failures = [line[len('FAIL: '):] for line in lines if line.startswith('FAIL: ')]
    passed = [line[len('PASS: '):] for line in lines if line.startswith('PASS: ')]
    seconds = round(time.monotonic() - started, 1)
    if code == 0 and passed and not failures:
        return {'verdict': 'pass', 'summary': passed[-1][:300], 'seconds': seconds}
    if code == 1 and failures:
        return {'verdict': 'fail', 'summary': '; '.join(failures)[:600], 'seconds': seconds}
    detail = 'timeout' if code is None else f'exit {code}'
    tail = (stderr.strip().splitlines() or stdout.strip().splitlines() or [''])[-1]
    return {'verdict': 'error', 'summary': f'verifier error ({detail}): {tail[:400]}', 'seconds': seconds}


# Chat-side tasks (kind "chat", M1.4) --------------------------------------------------------

def chat_inputs(task, target):
    """The attachments the person sends, made by the task's verifier (`--inputs`)."""
    done = subprocess.run([sys.executable, '-B', str(verifier_path(task)), '--inputs', str(target)],
                          capture_output=True, text=True, timeout=300)
    if done.returncode != 0 or not all((Path(target) / name).is_file() for name in task.get('attachments', ())):
        raise HarnessError('chat inputs not made: ' + (done.stdout + done.stderr).strip()[-300:])


async def run_chat_command(task, command, inputs, out):
    """One command in a fresh per-chat sandbox, exactly as the app runs it; outputs copied to `out`."""
    import chat_commands
    root = Path(tempfile.mkdtemp(prefix='bench-chat-'))
    try:
        sandbox = chat_commands.ChatSandbox(root / 'chat')
        for name in task.get('attachments', ()):
            sandbox.add_input(chat_commands.safe_name(name), (Path(inputs) / name).read_bytes())
        result, outputs = await sandbox.run(command)
        Path(out).mkdir(parents=True, exist_ok=True)
        for name, data in outputs:
            (Path(out) / name).write_bytes(data)
        return result
    finally:
        shutil.rmtree(root, ignore_errors=True)


async def run_chat_job(task, request, model, loop, project, evidence, log, decide=None):
    """The chat path: the agent's first action on the request with its attachments, then the
    command in the chat sandbox. Another first action is the model's failure, recorded as such."""
    import chat_agent
    inputs = evidence / 'inputs'
    chat_inputs(task, inputs)
    files = [{'type': 'file', 'id': f'bench-{i}', 'name': name} for i, name in enumerate(task.get('attachments', ()))]
    messages = chat_agent.conversation({'user_message': {'content': request, 'files': files}}, history=[])
    agent = chat_agent.AGENT_MODELS.get(model, model)
    decide = decide or (lambda m: chat_agent.first_action(m, model=agent))
    try:
        action = await asyncio.to_thread(decide, messages)
    except chat_agent.AgentUnavailable as error:
        return {'ok': False, 'reason': f'first_action_unavailable_{error}', 'agent_model': agent}
    log(f'first action by {agent}: {action["route"]} {action.get("command", "")}')
    if action['route'] != 'command':
        return {'ok': False, 'reason': f'first_action_{action["route"]}', 'first_action': action, 'agent_model': agent}
    result = await run_chat_command(task, action['command'], inputs, project)
    return {'ok': bool(result.get('ok')), 'agent_model': agent, 'first_action': action,
            'reason': None if result.get('ok') else (result.get('reason') or f'exit_{result.get("exit_code")}'),
            'stdout': (result.get('stdout') or '')[-2000:], 'stderr': (result.get('stderr') or '')[-2000:]}


def has_sources(project):
    return project.is_dir() and any(path.is_file() and path.suffix in ('.rs', '.py', '.js', '.mjs', '.cjs', '.c', '.h')
                                    for path in project.rglob('*') if '.earendel-tmp' not in path.parts)


# Classification --------------------------------------------------------------------------

def classify(job, verifier, engine_lines):
    """(outcome, notes, flags) from the job result, the verifier verdict and engine errors."""
    reason = job.get('reason')
    flags = {}
    if verifier and verifier['verdict'] == 'error':
        return 'error', verifier['summary'], flags
    if job.get('ok'):
        if verifier is None:
            return 'error', 'job finished but the task has no verifier', flags
        if verifier['verdict'] == 'pass':
            note = 'job finished; verifier PASS: ' + verifier['summary']
            if engine_lines:
                note += f' (engine errors during the run, recovered: {engine_lines[-1]})'
            return 'pass', note, flags
        flags['review_false_accept'] = True
        return 'fail', 'job finished (host checks and review accepted) but verifier FAIL: ' + verifier['summary'], flags
    if reason in ENGINE_REASONS or (engine_lines and reason in ('local_model_timeout', 'developer_deadline')):
        text = ' | '.join(engine_lines[-3:]) or 'no matching line in ~/.ollama/logs/server.log'
        return 'error', f'engine failure, job reason {reason}: {text}', flags
    note = f'job failed: {reason}'
    if verifier:
        note += f'; verifier on the retained sources: {verifier["verdict"].upper()}: {verifier["summary"]}'
        if verifier['verdict'] == 'pass' and str(reason).startswith('review'):
            flags['review_false_reject'] = True
    return 'fail', note, flags


# Delivery label --------------------------------------------------------------------------

def delivery_label(job):
    """(labelled_verified, acceptance) for a results row: whether the app would have said "Progetto
    verificato" (developer_checker.labelled_verified, the function the chat uses) and the checker's
    state and reason, or None when the job carries no acceptance."""
    import developer_checker
    acceptance = job.get('acceptance')
    acceptance = ({'state': acceptance.get('state'), 'reason': acceptance.get('reason')}
                  if isinstance(acceptance, dict) else None)
    return bool(developer_checker.labelled_verified(job)), acceptance


def summary(lines):
    """What main() prints at the end: outcomes and false accepts of this invocation's runs
    (definition in bench/report.py, false_accept)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location('bench_report_for_run', ROOT / 'bench' / 'report.py')
    report = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(report)
    labelled = sum(1 for line in lines if line.get('labelled_verified') is True)
    false = sum(1 for line in lines if report.false_accept(line))
    return {'runs': len(lines), 'outcomes': {o: sum(1 for line in lines if line['outcome'] == o)
                                             for o in ('pass', 'fail', 'error')},
            'labelled_verified': labelled, 'false_accepts': false,
            'false_accept_rate': round(false / labelled, 3) if labelled else None}


# One task --------------------------------------------------------------------------------

def evidence_dir(out_root, task_id, model, loop, today):
    base = out_root / today / f'{task_id}-{re.sub(r"[^A-Za-z0-9._-]", "_", model)}-{loop}'
    path, index = base, 1
    while path.exists():
        index += 1
        path = base.with_name(f'{base.name}-{index}')
    path.mkdir(parents=True)
    return path


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def append_result(results, line):
    with open(results, 'a') as handle:
        handle.write(json.dumps(line, ensure_ascii=False) + '\n')


def run_task(task, *, model, loop, git, digest, offline, out_root=OUTPUT, results=RESULTS,
             job_runner=run_job, verifier_runner=run_verifier, engine_offset=log_offset,
             engine_errors=engine_failures, today=None, echo=None):
    today = today or datetime.date.today().isoformat()
    evidence = evidence_dir(out_root, task['id'], model, loop, today)
    project = evidence / 'project'

    def log(text):
        line = f'[{task["id"]}] {text}'
        (echo or (lambda text: print(text, flush=True)))(line)
        with open(evidence / 'progress.log', 'a') as progress:
            progress.write(f'{datetime.datetime.now():%H:%M:%S} {line}\n')

    verifier = verifier_path(task)
    if task.get('kind') == 'chat' and job_runner is run_job:
        job_runner, loop = run_chat_job, 'chat'
    offset = engine_offset()
    started = time.monotonic()
    verdict = None
    log(f'start: model {model}, loop {loop}, evidence {evidence}')
    try:
        job = asyncio.run(job_runner(task, (task['dir'] / 'request.txt').read_text(), model, loop,
                                     project, evidence, log))
    except HarnessError as error:
        job = {'ok': False, 'reason': 'harness_error', 'harness_error': str(error)}
    except Exception as error:   # the runner must record, not crash, on a job exception
        job = {'ok': False, 'reason': 'harness_error', 'harness_error': f'{type(error).__name__}: {error}'}
    minutes = round((time.monotonic() - started) / 60, 1)
    history = job.pop('history', None)
    if history is not None:
        write_json(evidence / 'history.json', history)
    write_json(evidence / 'job.json', job)
    labelled, acceptance = delivery_label(job)
    log(f'job ok={job.get("ok")} reason={job.get("reason")} after {minutes} min')
    engine_lines = engine_errors(offset)
    if engine_lines:
        write_json(evidence / 'engine-errors.json', engine_lines)
    if job.get('reason') == 'harness_error':
        outcome, notes, flags = 'error', 'harness: ' + job['harness_error'], {}
    else:
        produced = task.get('kind') == 'chat' and project.is_dir() and any(project.iterdir())
        if verifier and (job.get('ok') or has_sources(project) or produced):
            log(f'verifier {verifier.name} (hidden from the model)')
            verdict = verifier_runner(verifier, project, evidence / 'verifier')
            log(f'verifier {verdict["verdict"]}: {verdict["summary"]}')
        outcome, notes, flags = classify(job, verdict, engine_lines)
    line = {'date': today, 'git': git, 'task': task['id'], 'domain': task.get('domain'),
            'difficulty': task.get('difficulty'), 'model': model, 'model_digest': digest, 'loop': loop,
            'review_model': job.get('review_model'),
            # The model and the level it thought at, as the engine ran them (earendel_core::thinking).
            'reasoning': job.get('reasoning'), 'outcome': outcome, 'minutes': minutes,
            'rounds': job.get('turns', job.get('rounds')),
            'evidence': str(evidence.relative_to(EVIDENCE_ROOT)) if evidence.is_relative_to(EVIDENCE_ROOT)
            else str(evidence),
            'level': task.get('level') or {'real': 'L3', 'hidden': 'L2'}.get(task.get('kind'), 'audited'),
            'job': {'ok': bool(job.get('ok')), 'reason': job.get('reason')},
            'verifier': verdict, 'labelled_verified': labelled, 'acceptance': acceptance,
            'offline': offline, 'runner': RUNNER, 'notes': notes, **flags,
            **({'brief_language': os.environ['EARENDEL_BRIEF_LANGUAGE']} if os.environ.get('EARENDEL_BRIEF_LANGUAGE') else {}),
            **({} if SHELL else {'shell': False}),
            **({} if CONTRACT else {'contract': False}),
            **({'delegate': True, 'delegations': [{key: row.get(key) for key in ('kind', 'turns', 'ok', 'reason')}
                                                  for row in job.get('history') or [] if row.get('phase') == 'delegate']}
               if DELEGATE else {}),
            **({'docker_runs': sum(1 for row in job.get('history') or [] if row.get('backend') == 'docker')}
               if sys.modules.get('developer_docker') and sys.modules['developer_docker'].FORCE else {})}
    write_json(evidence / 'run.json', line)
    append_result(results, line)
    log(f'outcome {outcome}: {notes}')
    return line


# Main ------------------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--task', required=True, help='task id, comma-separated ids, quick, or all')
    parser.add_argument('--model', required=True, help='installed Ollama tag, e.g. qwen3.8:27b-q4_K_M')
    parser.add_argument('--loop', choices=sorted(LOOPS), default='tool')
    parser.add_argument('--offline', action='store_true',
                        help='refuse a non-loopback inference endpoint; job commands and verifiers are '
                             'already network-denied by sandbox-exec. A host-wide network block is M2.')
    parser.add_argument('--review-model', default=None,
                        help='installed tag for reviewer v2 instead of the app\'s choice (Heavy)')
    parser.add_argument('--no-acceptance', action='store_true',
                        help='skip running the program on the request examples and an independent oracle')
    parser.add_argument('--no-brief', action='store_true',
                        help='skip the spec-first brief (M1.8), to compare with runs made before it')
    parser.add_argument('--no-contract', action='store_true',
                        help='skip the acceptance checker\'s contract step (contract_first), to compare with runs before it')
    parser.add_argument('--no-shell', action='store_true',
                        help='run_command without /bin/sh (one allowlisted program), to compare with the shell')
    parser.add_argument('--delegate', action='store_true',
                        help='offer Arc the delegate tool (fresh-context subagents), to compare with runs without it')
    parser.add_argument('--docker', action='store_true',
                        help='run the job\'s project commands in the Docker toolchain image (developer_docker; '
                             'needs scripts/setup-docker-toolchain.sh once), as if the setting were on')
    parser.add_argument('--allow-dirty', action='store_true',
                        help='run uncommitted scripts/bench/tests code (recorded as <sha>-dirty)')
    args = parser.parse_args(argv)
    global REVIEW_MODEL, BRIEF, ACCEPTANCE, CONTRACT, SHELL, DELEGATE
    REVIEW_MODEL = args.review_model
    BRIEF = not args.no_brief
    ACCEPTANCE = not args.no_acceptance
    CONTRACT = not args.no_contract
    SHELL = not args.no_shell
    DELEGATE = args.delegate
    if sys.version_info < (3, 11):
        raise SystemExit('Python >= 3.11 required (LEARNINGS: python3 may be Xcode 3.9); '
                         'use /opt/homebrew/bin/python3')
    sys.path.insert(0, str(ROOT / 'scripts'))
    if args.docker:
        import developer_docker
        developer_docker.FORCE = True
    tasks = load_tasks(args.task)
    runnable = [task for task in tasks if verifier_path(task)]
    for task in tasks:
        if task not in runnable:
            print(f'skip {task["id"]}: kind {task.get("kind")} has no hidden verifier, it cannot produce a bench PASS')
    if not runnable:
        raise SystemExit('nothing to run')
    git, dirty = git_state()
    if dirty and not args.allow_dirty:
        raise SystemExit('uncommitted changes in scripts/, bench/ or tests/ (a benchmark must run committed '
                         'code):\n  ' + '\n  '.join(dirty) + '\ncommit them or pass --allow-dirty')
    git = git + ('-dirty' if dirty else '')
    url = ollama_url()
    if args.offline and not loopback(url):
        raise SystemExit(f'--offline: inference endpoint {url} is not loopback')
    busy = other_runs()
    if busy:
        raise SystemExit('another inference run is active; runs are serial:\n  ' + '\n  '.join(busy))
    digest = model_digest(args.model, url)
    with run_lock(OUTPUT):
        lines = []
        for task in runnable:
            lines.append(run_task(task, model=args.model, loop=args.loop, git=git, digest=digest,
                                  offline=args.offline))
    print(json.dumps(summary(lines)))


if __name__ == '__main__':
    main()

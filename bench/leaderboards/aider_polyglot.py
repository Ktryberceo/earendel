#!/usr/bin/env python3
"""Aider polyglot benchmark driven by Earendel's own developer job (docs/leaderboards.md).

    python3 -B bench/leaderboards/aider_polyglot.py run --exercises-dir <polyglot-benchmark> \
        --aider-dir <aider checkout> --out <run dir> --model <engine tag> --display-model "<name>" \
        [--languages python,javascript,rust] [--keywords k1,k2] [--num-tests N] [--tries 2] \
        [--sample N --seed S] [--budget-hours H --reserve-minutes M] \
        [--runner host/target/release/earendel-job-runner] [--test-prefix "docker exec -w {dir} aider-bench"]
    python3 -B bench/leaderboards/aider_polyglot.py stats <run dir>

What it measures: the product, not the model alone. Each exercise is one request to
`earendel-job-runner`, the developer job the app and Arc Bench run (brief, tool loop, acceptance by
execution, checks, review), offline (the runner gets no web tools). The request is exactly aider's
benchmark request: the exercise's .docs text plus aider's own `instructions_addendum`, read from the
aider checkout's `benchmark/prompts.py` so the framing never drifts. After a failed first try, the
second request is the first one followed by aider's correction (the test output plus `test_failures`),
on the same project: aider's model still has the instructions in its chat, and each job here starts
fresh. A runner or engine failure stops the run and scores nothing (exit 3); a continued run (same
dated --out folder) retries that exercise. Graded: whatever the job left in the project, accepted or
not, as a person would find it; the `earendel` extras separate what Earendel accepted.

What the job sees (rule: hidden checks stay hidden): the exercise folder without .meta/ (it holds
the reference solution), .docs/ (already in the request), the test files and the example files listed
in .meta/config.json. Tests are copied back from the pristine exercise only to grade, outside the
job, exactly as aider's `run_unit_tests` does, with the same commands and the same 3-minute limit.

Languages: polyglot has cpp, go, java, javascript, python, rust. Earendel's job supports python,
node and rust; for the others the job is not started and the untouched stub is graded, so the row
counts all 225 exercises as aider's does (`earendel.attempted: false`).

Output, per exercise, in aider's layout (<out>/<lang>/exercises/practice/<name>/):
  .aider.results.json   aider's schema (fields summarize_results reads) + an `earendel` object
  .earendel/try-N/      spec.json, runner.jsonl (every runner line), transcript.json, result.json,
                        journal/ (the job's per-turn journal), tests.txt (graded output)
`stats` prints the leaderboard row in polyglot_leaderboard.yml's field order, then Earendel's extras:
the rate among exercises Earendel accepted and its false accepts (accepted, tests failed).
"""
import argparse
import datetime
import importlib.util
import json
import os
import random
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RUNNER = ROOT / 'host' / 'target' / 'release' / 'earendel-job-runner'
# Polyglot language folder -> the job's runtime (task.json `language`); None = not supported.
LANGUAGES = {'python': 'python', 'javascript': 'node', 'rust': 'rust', 'cpp': None, 'go': None, 'java': None}
# aider benchmark.py run_unit_tests: TEST_COMMANDS and timeout (Apache-2.0, Aider-AI/aider).
TEST_COMMANDS = {
    '.py': ['pytest'],
    '.rs': ['cargo', 'test', '--', '--include-ignored'],
    '.go': ['go', 'test', './...'],
    '.js': ['/aider/benchmark/npm-test.sh'],
    '.cpp': ['/aider/benchmark/cpp-test.sh'],
    '.java': ['./gradlew', 'test'],
}
TEST_TIMEOUT_S = 60 * 3
# Files aider never gives the model to edit (benchmark.py run_test_real `ignore_files`).
NEVER_EDITED = {'CMakeLists.txt', 'Cargo.toml'}
# Leaderboard row fields, in polyglot_leaderboard.yml order (Qwen3 32B row, 2025-05-08).
ROW_FIELDS = ['dirname', 'test_cases', 'model', 'edit_format', 'commit_hash', 'pass_rate_1', 'pass_rate_2',
              'pass_num_1', 'pass_num_2', 'percent_cases_well_formed', 'error_outputs', 'num_malformed_responses',
              'num_with_malformed_responses', 'user_asks', 'lazy_comments', 'syntax_errors', 'indentation_errors',
              'exhausted_context_windows', 'prompt_tokens', 'completion_tokens', 'test_timeouts', 'total_tests',
              'command', 'date', 'versions', 'seconds_per_case', 'total_cost']
EDIT_FORMAT = 'earendel-job'
PY = '\x00py'


class HarnessAbort(Exception):
    """The runner or engine failed: the run stops, nothing is scored (bench/README.md: `error`, never the
    model's failure). The exercise gets no .aider.results.json, so a continued run retries it."""


# Exercises --------------------------------------------------------------------------------

def exercise_dirs(exercises_dir, languages=None, keywords=None, num_tests=-1, sample=0, seed=0):
    """Every <lang>/exercises/practice/<name> folder, sorted (aider shuffles; a fixed order lets a
    partial run be continued and compared)."""
    base = Path(exercises_dir)
    wanted = {lang.strip().lower() for lang in languages.split(',')} if languages else None
    found = []
    for lang_dir in sorted(p for p in base.iterdir() if p.is_dir()):
        if wanted and lang_dir.name.lower() not in wanted:
            continue
        practice = lang_dir / 'exercises' / 'practice'
        if practice.is_dir():
            found.extend(sorted(d for d in practice.iterdir() if d.is_dir()))
    if keywords:
        words = keywords.split(',')
        found = [d for d in found if any(w in str(d.relative_to(base)) for w in words)]
    if sample > 0:   # a fixed, seeded draw among the languages the job supports: no hand-picking
        supported = [d for d in found if LANGUAGES.get(d.parts[-4].lower())]
        found = sorted(random.Random(seed).sample(supported, min(sample, len(supported))))
    return found[:num_tests] if num_tests > 0 else found


def config_of(exercise):
    config = json.loads((exercise / '.meta' / 'config.json').read_text())
    files = config.get('files', {})
    return files.get('solution', []), files.get('test', []), files.get('example', [])


def solution_files(exercise):
    solution, tests, examples = config_of(exercise)
    hidden = set(tests) | set(examples) | NEVER_EDITED
    return [f for f in solution if f not in hidden and not f.startswith(('.meta/', '.docs/'))]


def instructions(exercise):
    """aider's text: introduction.md + instructions.md + instructions.append.md, in that order."""
    docs = exercise / '.docs'
    text = ''
    for name in ('introduction.md', 'instructions.md', 'instructions.append.md'):
        if (docs / name).exists():
            text += (docs / name).read_text()
    return text


def load_prompts(aider_dir):
    """aider's own benchmark/prompts.py, so the request framing is the leaderboard's, not ours."""
    path = Path(aider_dir) / 'benchmark' / 'prompts.py'
    spec = importlib.util.spec_from_file_location('aider_benchmark_prompts', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.instructions_addendum, module.test_failures


def stage_workspace(exercise, work):
    """The job's project: the exercise without .meta/, .docs/, test or example files, and without any
    hidden file (.eslintrc, .npmrc): Earendel's workspace refuses a tree with hidden names
    (sandbox paths.rs `restricted_piece`), and those files only configure aider's graders."""
    _, tests, examples = config_of(exercise)
    hidden = set(tests) | set(examples)
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    for path in sorted(exercise.rglob('*')):
        rel = path.relative_to(exercise).as_posix()
        if path.is_dir() or rel in hidden or any(part.startswith('.') for part in rel.split('/')):
            continue
        (work / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, work / rel)


OWN_TEST = re.compile(r'(^|/)(tests?/|test_[^/]*\.py$|[^/]*_test\.py$|[^/]*\.(spec|test)\.js$)')


def collect(work, testdir, exercise):
    """Copy back what the job wrote: every created or changed file except tests the job wrote for
    itself (aider's own tests replace them at grading; extra test files would change what pytest or
    cargo runs). Returns the copied paths."""
    _, tests, examples = config_of(exercise)
    copied = []
    for path in sorted(work.rglob('*')):
        rel = path.relative_to(work).as_posix()
        if path.is_dir() or rel.startswith('.') or '/.' in rel or rel in tests or rel in examples:
            continue
        if rel.split('/')[0] in ('target', 'node_modules', '__pycache__'):
            continue
        original = exercise / rel
        if original.exists() and original.read_bytes() == path.read_bytes():
            continue
        if OWN_TEST.search(rel) and not original.exists():
            continue
        if Path(rel).name in NEVER_EDITED and original.exists():   # aider never lets these change
            continue
        (testdir / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, testdir / rel)
        copied.append(rel)
    return copied


# Grading (aider's run_unit_tests, outside the job) ----------------------------------------------

def cleanup_test_output(output, testdir):
    output = re.sub(r'\bin \d+\.\d+s\b', '', output)
    return output.replace(str(testdir), str(testdir.name))


def run_unit_tests(exercise, testdir, test_commands=None, test_prefix=None):
    """(errors or '', timed_out). Copies the pristine test files in first, as aider does."""
    _, tests, _ = config_of(exercise)
    commands = {**TEST_COMMANDS, **(test_commands or {})}
    command = next((commands[ext] for ext in sorted({Path(f).suffix for f in tests}) if ext in commands), None)
    if not command:
        raise ValueError(f'no test command for {tests}')
    for rel in tests:
        src = exercise / rel
        if src.exists():
            (testdir / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(src, testdir / rel)
    for rel in tests:
        if rel.endswith('.java') and (testdir / rel).exists():
            text = (testdir / rel).read_text()
            (testdir / rel).write_text(re.sub(r'@Disabled\([^)]*\)\s*\n', '', text))
    argv = (shlex.split(test_prefix.format(dir=shlex.quote(str(testdir)))) if test_prefix else []) + command
    try:
        done = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                              timeout=TEST_TIMEOUT_S, cwd=testdir, encoding='utf-8', errors='replace')
    except subprocess.TimeoutExpired:
        return 'Tests timed out!', True
    if done.returncode == 0:
        return '', False
    # A failed run with no output must still count as a failure (aider's harness would read the
    # empty text as a pass).
    output = cleanup_test_output(done.stdout, testdir).strip()
    return output or f'Tests failed: exit status {done.returncode}, no output.', False


# The job --------------------------------------------------------------------------------------

def decode(value):
    """The runner's tagged values (earendel_core pyobj) as plain JSON (tests/rust_port/bench/run_rust.py)."""
    if isinstance(value, list):
        return [decode(v) for v in value]
    if not isinstance(value, dict):
        return value
    kind = value.get(PY)
    if kind is None:
        return {k: decode(v) for k, v in value.items()}
    if kind in ('tuple', 'set'):
        return [decode(v) for v in value['items']]
    if kind in ('bytes', 'bytearray'):
        return {'bytes': len(value['hex']) // 2}   # payloads are not kept as text
    if kind == 'float':
        return value['repr']                       # nan/inf stay readable strings
    if kind == 'str':
        return ''.join(map(chr, value['units']))
    if kind == 'dict':
        return {str(decode(k)): decode(v) for k, v in value['items']}
    return value.get('repr', '')


def job_spec(request, runtime, model, project, trace=None):
    """bench/run.py's job (tests/rust_port/bench/run_rust.py rust_job), defaults unchanged."""
    spec = {'request': request, 'task': {'language': runtime, 'graphical': False, 'desktop': False},
            'model': model, 'loop': 'tool', 'project': str(project), 'python': str(Path(sys.executable).resolve()),
            'scripts_dir': str(ROOT / 'scripts'), 'review_model': None, 'brief': True, 'acceptance': True,
            'shell': True, 'delegate': False}
    if os.environ.get('OLLAMA_URL'):
        spec['ollama_url'] = os.environ['OLLAMA_URL']
    if trace:
        spec['trace'] = str(trace)
    return spec


def run_job(runner, spec, evidence):
    """One runner process; every line kept. Returns {'event', 'ok', 'reason', 'minutes', 'transcript'}."""
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / 'spec.json').write_text(json.dumps(spec, ensure_ascii=False, indent=1))
    started, final = time.monotonic(), None
    with open(evidence / 'runner.jsonl', 'w') as lines, open(evidence / 'runner-stderr.log', 'wb') as stderr:
        with subprocess.Popen(shlex.split(runner) if isinstance(runner, str) else runner,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr, text=True) as process:
            process.stdin.write(json.dumps(spec))
            process.stdin.close()
            for line in process.stdout:
                lines.write(line)
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(event, dict) and event.get('event') in ('result', 'harness_error', 'exception'):
                    final = event
            code = process.wait()
    minutes = round((time.monotonic() - started) / 60, 2)
    if final is None:
        return {'event': 'harness_error', 'ok': False, 'reason': f'runner exited {code} without a result',
                'minutes': minutes}
    transcript = decode(final.get('transcript'))
    if transcript:
        (evidence / 'transcript.json').write_text(json.dumps(transcript, ensure_ascii=False, indent=1))
    if final['event'] != 'result':
        return {'event': final['event'], 'ok': False, 'reason': final.get('message', ''), 'minutes': minutes}
    result = decode(final.get('result')) or {}
    result.pop('payload', None)
    result.pop('history', None)
    (evidence / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    return {'event': 'result', 'ok': bool(result.get('ok')), 'reason': result.get('reason'), 'minutes': minutes,
            'usage': result.get('usage')}


def git_sha(root=ROOT):
    sha = subprocess.run(['git', 'rev-parse', '--short=7', 'HEAD'], cwd=root, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(['git', 'status', '--porcelain', '--', 'host', 'scripts', 'bench'], cwd=root,
                           capture_output=True, text=True).stdout.strip()
    return sha + ('-dirty' if dirty else '')


def run_exercise(exercise, testdir, args, prompts):
    """One exercise, aider's loop: up to `tries` requests, graded after each; stop at the first pass."""
    results_file = testdir / '.aider.results.json'
    if results_file.exists():
        return json.loads(results_file.read_text())
    addendum, failures = prompts
    runtime = LANGUAGES.get(testdir.parts[-4].lower())
    files = solution_files(exercise)
    file_list = ' '.join(Path(f).name for f in files)
    for rel in files:   # aider restores the stub before a run
        if (exercise / rel).exists():
            shutil.copy(exercise / rel, testdir / rel)
    first_request = instructions(exercise) + addendum.format(file_list=file_list)
    request = first_request
    work = Path(args.out) / '.work' / testdir.parts[-4] / testdir.name
    stage_workspace(exercise, work)
    outcomes, tries_meta, duration, timeouts, syntax, indentation = [], [], 0.0, 0, 0, 0
    tokens = {'prompt': 0, 'completion': 0}
    for attempt in range(1, args.tries + 1):
        evidence = testdir / '.earendel' / f'try-{attempt}'
        if runtime:
            job = run_job(args.runner, job_spec(request, runtime, args.model, work,
                                                evidence / 'trace.jsonl' if args.trace else None), evidence)
            if job['event'] != 'result':
                (evidence / 'harness-error.json').write_text(json.dumps(job, indent=1))
                raise HarnessAbort(f'{testdir.parts[-4]}/{testdir.name} try {attempt}: {job["event"]}: {job["reason"]}')
            duration += job['minutes'] * 60
            journal = work / '.earendel' / 'journal'   # the job's own per-turn journal (journal.rs)
            if journal.is_dir():
                shutil.copytree(journal, evidence / 'journal', dirs_exist_ok=True)
            for key in tokens:
                tokens[key] += int(((job.get('usage') or {}).get(f'{key}_tokens')) or 0)
            copied = collect(work, testdir, exercise)
        else:
            evidence.mkdir(parents=True, exist_ok=True)
            job, copied = {'event': 'not_attempted', 'ok': False, 'reason': f'language {testdir.parts[-4]} not supported by the job', 'minutes': 0}, []
        (evidence / 'request.txt').write_text(request)
        if args.no_unit_tests:
            errors, timed_out = None, False
        else:
            errors, timed_out = run_unit_tests(exercise, testdir, args.test_commands, args.test_prefix)
            (evidence / 'tests.txt').write_text(errors or 'PASS')
        timeouts += int(timed_out)
        tries_meta.append({'try': attempt, 'job_event': job['event'], 'accepted': job['ok'], 'reason': job['reason'],
                           'minutes': job['minutes'], 'files': copied, 'tests_passed': errors == ''})
        if errors is None:
            break
        outcomes.append(not errors)
        if not errors or not runtime:
            break
        lines = errors.splitlines()
        syntax += sum(1 for line in lines if line.startswith('SyntaxError'))
        indentation += sum(1 for line in lines if line.startswith('IndentationError'))
        # aider's model still has the instructions in its chat; each job here is a fresh process, so
        # the correction carries them too, as a person correcting a delivery would restate the task.
        request = first_request + '\n\n' + errors + failures.format(file_list=file_list)
    results = {
        'testdir': str(testdir), 'testcase': testdir.name, 'model': args.display_model, 'edit_format': EDIT_FORMAT,
        'tests_outcomes': outcomes, 'cost': 0.0, 'duration': round(duration, 1), 'test_timeouts': timeouts,
        'commit_hash': args.commit_hash, 'num_error_outputs': 0, 'num_user_asks': 0,
        'num_exhausted_context_windows': 0, 'num_malformed_responses': 0, 'syntax_errors': syntax,
        'indentation_errors': indentation, 'lazy_comments': 0, 'reasoning_effort': None,
        'prompt_tokens': tokens['prompt'], 'completion_tokens': tokens['completion'], 'thinking_tokens': None,
        'chat_hashes': [],
        'earendel': {'engine_model': args.model, 'runtime': runtime, 'attempted': bool(runtime), 'tries': tries_meta},
    }
    results_file.write_text(json.dumps(results, indent=4))
    return results


def command_run(args):
    if args.tries < 1:
        raise SystemExit('--tries must be at least 1')
    prompts = load_prompts(args.aider_dir)
    original = Path(args.exercises_dir).resolve()
    out = Path(args.out)
    if not re.match(r'\d{4}-\d\d-\d\d-', out.name):
        out = out.parent / (datetime.datetime.now().strftime('%Y-%m-%d-%H-%M-%S--') + out.name)
    args.out = str(out)
    if not out.exists():   # aider copies every practice folder, so total_tests counts the whole set
        for lang_dir in sorted(p for p in original.iterdir() if p.is_dir()):
            practice = lang_dir / 'exercises' / 'practice'
            if practice.is_dir():
                shutil.copytree(practice, out / lang_dir.name / 'exercises' / 'practice')
    args.commit_hash = args.commit_hash or git_sha()
    if isinstance(args.test_commands, str):
        args.test_commands = json.loads(args.test_commands)
    todo = exercise_dirs(original, args.languages, args.keywords, args.num_tests, args.sample, args.seed)
    print(f'{len(todo)} exercises -> {out}', flush=True)
    started = time.monotonic()
    for exercise in todo:
        testdir = out / exercise.relative_to(original)
        elapsed_h = (time.monotonic() - started) / 3600
        if args.budget_hours and elapsed_h > args.budget_hours - args.reserve_minutes / 60 \
                and not (testdir / '.aider.results.json').exists():
            print(f'budget: {elapsed_h:.2f} h used of {args.budget_hours} h; no new exercise started', flush=True)
            break
        try:
            results = run_exercise(exercise, testdir, args, prompts)
        except HarnessAbort as error:
            print(f'harness error, run stopped (nothing scored for this exercise): {error}', flush=True)
            return 3
        print(f'{exercise.relative_to(original)}: {results["tests_outcomes"]}', flush=True)
    print('\n'.join(format_row(summarize(out))))
    return 0


# Stats (aider benchmark.py summarize_results, same arithmetic) ----------------------------------

def summarize(dirname, command=None):
    dirname = Path(dirname)
    loaded = []
    for path in sorted(dirname.glob('*/exercises/practice/*/.aider.results.json')):
        try:
            loaded.append(json.loads(path.read_text()))
        except json.JSONDecodeError:
            continue
    total = len(list(dirname.glob('*/exercises/practice/*')))
    tries = max([len(r.get('tests_outcomes', [])) for r in loaded if r] or [0])
    passed = [0] * tries
    row = {k: 0 for k in ('completed', 'duration', 'cost', 'error_outputs', 'user_asks', 'test_timeouts',
                          'exhausted_context_windows', 'num_malformed_responses', 'num_with_malformed_responses',
                          'syntax_errors', 'indentation_errors', 'lazy_comments', 'prompt_tokens', 'completion_tokens')}
    variants = {'model': set(), 'edit_format': set(), 'commit_hash': set()}
    extra = {'attempted': 0, 'accepted': 0, 'accepted_passed': 0, 'false_accepts': 0, 'harness_errors': 0,
             'by_language': {}}
    for r in loaded:
        if not r:
            continue
        row['completed'] += 1
        outcomes = r.get('tests_outcomes', [])
        ok = bool(outcomes and outcomes[-1])
        if ok:
            for i in range(len(outcomes) - 1, tries):
                passed[i] += 1
        row['cost'] += r.get('cost', 0)
        row['duration'] += r.get('duration', 0)
        row['test_timeouts'] += r.get('test_timeouts', 0)
        row['error_outputs'] += r.get('num_error_outputs', 0)
        row['user_asks'] += r.get('num_user_asks', 0)
        row['exhausted_context_windows'] += r.get('num_exhausted_context_windows', 0)
        row['num_malformed_responses'] += r.get('num_malformed_responses', 0)
        row['num_with_malformed_responses'] += int(bool(r.get('num_malformed_responses')))
        for key in ('lazy_comments', 'syntax_errors', 'indentation_errors', 'prompt_tokens', 'completion_tokens'):
            row[key] += r.get(key, 0)
        for key in variants:
            if r.get(key):
                variants[key].add(r[key])
        meta = r.get('earendel') or {}
        lang = Path(r.get('testdir', '')).parts[-4] if r.get('testdir') else '?'
        per = extra['by_language'].setdefault(lang, [0, 0])
        per[0] += 1
        per[1] += int(ok)
        if meta.get('attempted'):
            extra['attempted'] += 1
            last = (meta.get('tries') or [{}])[-1]
            extra['harness_errors'] += sum(t.get('job_event') in ('harness_error', 'exception') for t in meta['tries'])
            if last.get('accepted'):
                extra['accepted'] += 1
                extra['accepted_passed'] += int(ok)
                extra['false_accepts'] += int(not ok)
    if not row['completed']:
        return None
    completed = row['completed']
    out = {'dirname': dirname.name, 'test_cases': completed,
           'model': ', '.join(sorted(map(str, variants['model']))),
           'edit_format': ', '.join(sorted(variants['edit_format'])),
           'commit_hash': ', '.join(sorted(variants['commit_hash']))}
    for i in range(tries):
        out[f'pass_rate_{i + 1}'] = f'{100 * passed[i] / completed:.1f}'
    for i in range(tries):
        out[f'pass_num_{i + 1}'] = passed[i]
    out['percent_cases_well_formed'] = f'{(1.0 - row["num_with_malformed_responses"] / completed) * 100:.1f}'
    for key in ('error_outputs', 'num_malformed_responses', 'num_with_malformed_responses', 'user_asks',
                'lazy_comments', 'syntax_errors', 'indentation_errors', 'exhausted_context_windows',
                'prompt_tokens', 'completion_tokens', 'test_timeouts'):
        out[key] = row[key]
    out['total_tests'] = total
    out['command'] = command or 'python3 bench/leaderboards/aider_polyglot.py run (Earendel developer job)'
    out['date'] = dirname.name[:10]
    out['versions'] = 'earendel ' + (ROOT / 'VERSION').read_text().strip() if (ROOT / 'VERSION').exists() else 'earendel'
    out['seconds_per_case'] = f'{row["duration"] / completed:.1f}'
    out['total_cost'] = f'{row["cost"]:.4f}'
    extra['accepted_pass_rate'] = (f'{100 * extra["accepted_passed"] / extra["accepted"]:.1f}'
                                   if extra['accepted'] else None)
    out['earendel'] = extra
    return out


def format_row(row):
    if not row:
        return ['no results']
    lines = [f'- dirname: {row["dirname"]}']
    lines += [f'  {key}: {row[key]}' for key in ROW_FIELDS[1:] if key in row]
    lines.append(f'  # earendel: {json.dumps(row["earendel"], sort_keys=True)}')
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='mode', required=True)
    run = sub.add_parser('run')
    run.add_argument('--exercises-dir', required=True, help='a polyglot-benchmark checkout')
    run.add_argument('--aider-dir', required=True, help='an aider checkout (benchmark/prompts.py)')
    run.add_argument('--out', required=True, help='run folder; a date prefix is added as aider does')
    run.add_argument('--model', required=True, help='engine tag the job runs (Heavy slot model)')
    run.add_argument('--display-model', required=True, help='leaderboard model name, e.g. "Earendel (Qwen3.6 35B-A3B Q8_0)"')
    run.add_argument('--runner', default=str(DEFAULT_RUNNER))
    run.add_argument('--languages')
    run.add_argument('--keywords')
    run.add_argument('--num-tests', type=int, default=-1)
    run.add_argument('--tries', type=int, default=2)
    run.add_argument('--sample', type=int, default=0, help='seeded draw of N supported exercises (pilot)')
    run.add_argument('--seed', type=int, default=20261124)
    run.add_argument('--budget-hours', type=float, default=0, help='start no new exercise after budget - reserve')
    run.add_argument('--reserve-minutes', type=float, default=60, help='room for the last exercise (job limit 60 min)')
    run.add_argument('--no-unit-tests', action='store_true')
    run.add_argument('--test-prefix', help='prefix for the graders, {dir} = exercise folder (aider\'s container)')
    run.add_argument('--test-commands', help='JSON {".py": [...]} overriding aider\'s TEST_COMMANDS (dry runs only)')
    run.add_argument('--commit-hash')
    run.add_argument('--trace', action='store_true', help='also log every workspace call (large)')
    stats = sub.add_parser('stats')
    stats.add_argument('dirname')
    stats.add_argument('--command')
    args = parser.parse_args(argv)
    if args.mode == 'run':
        return command_run(args)
    print('\n'.join(format_row(summarize(args.dirname, args.command))))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

"""Build a dataset of verified Arc trajectories in Earendel's exact tool format (ROADMAP M5/M6).

    /opt/homebrew/bin/python3 -B training/build_dataset.py [--evidence <primary>/output/bench]
                                                           [--out output/training/<date>]

A trajectory is the tool loop's complete actor transcript (`transcript.json`, the job's
`messages`: system prompt, opening request, every assistant turn with its reasoning and tool
calls, every tool result) of one bench run. It enters the dataset only if the quality filter
below accepts it; every rejection is counted with its reason in `manifest.json`.

Quality filter (all required):
  runner      run.json written by bench/run.py, loop `tool`, a local Ollama model
  harness     run on or after HARNESS_SINCE, the tool loop's rebuild (LEARNINGS 2026-10-20: thinking
              on, card sampling, 6 exchanges); earlier runs had thinking off and another context
  verified    job ok (the app's own finish pipeline delivered) AND hidden verifier PASS at L3,
              and no audit line in bench/results.jsonl turned it into a fail or false_pass
  not_agent   never a run where an outside agent (Claude through earendel_bridge) wrote the
              actor turns: the founder has not yet cleared those transcripts for training
  well_formed starts with system + user; every assistant tool call is answered by one tool
              result; the last call is `finish` and the host answered ok
  no_elided   no history placeholder ("[N bytes elided]") copied into an assistant turn
  known_tools every called tool exists in today's TOOLS schema (tools.json)
  loops       at most MAX_REFUSAL_SHARE of tool results are the host's repeat refusals
  length      at most MAX_APPROX_TOKENS (bytes / 3.5) so a 64k-context fine-tune can hold it
Duplicates (same task, same delivered sources) keep the shortest trajectory.

Split by task, never by run: HELDOUT_TASKS never enter `train.jsonl`. A model trained here may
be measured only on held-out tasks (and on the separate curriculum of M5); its scores on train
tasks are rehearsal, not capability.
"""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

SCHEMA_VERSION = 1
MAX_REFUSAL_SHARE = 0.10
HARNESS_SINCE = '2026-10-20'
MAX_APPROX_TOKENS = 60000
BYTES_PER_TOKEN = 3.5
ELIDED = re.compile(r'\[\d+ bytes elided\]')
# Fixed 2026-10-25 before any training, by hash so nobody picks them: every task whose
# sha256(id) is divisible by 3. Change only with a new dataset version.
HELDOUT_RULE = 'int(sha256(task_id).hexdigest(), 16) % 3 == 0'


def heldout(task_id):
    return int(hashlib.sha256(task_id.encode()).hexdigest(), 16) % 3 == 0


def primary_checkout(root=ROOT):
    """The checkout that owns output/ (bench/run.py writes evidence there)."""
    git = root / '.git'
    if git.is_file():  # a worktree: .git points into <primary>/.git/worktrees/<name>
        target = Path(git.read_text().split(':', 1)[1].strip())
        return target.parents[2]
    return root


def tool_names():
    # The Rust job's tool schemas (the Python developer_tools.TOOLS left with the frozen host, 2026-11-29).
    tools = json.loads((ROOT / 'host/crates/job/src/jobs_texts/tools_tools.json').read_text())
    return {tool['function']['name'] for tool in tools}, tools


def audited(results_path):
    """Evidence paths an audit line turned into something other than a pass."""
    demoted = set()
    if not results_path.is_file():
        return demoted
    lines = [json.loads(line) for line in results_path.read_text().splitlines() if line.strip()]
    for line in lines:
        if line.get('runner') == 'audit' and line.get('outcome') != 'pass':
            target = line.get('supersedes')
            if isinstance(target, int) and 0 < target <= len(lines):
                demoted.add(lines[target - 1].get('evidence'))
            if line.get('evidence'):
                demoted.add(line['evidence'])
        if line.get('outcome') == 'false_pass' and line.get('evidence'):
            demoted.add(line['evidence'])
    return demoted


def tool_calls(message):
    return [call.get('function', {}) for call in message.get('tool_calls') or []]


def well_formed(messages):
    if len(messages) < 4 or messages[0].get('role') != 'system' or messages[1].get('role') != 'user':
        return False
    index, last_call = 2, None
    while index < len(messages):
        message = messages[index]
        if message.get('role') != 'assistant':
            if message.get('role') == 'user':  # host notes ([host] …) between turns
                index += 1
                continue
            return False
        calls = tool_calls(message)
        index += 1
        answered = 0
        while index < len(messages) and messages[index].get('role') == 'tool':
            answered += 1
            index += 1
        if answered != len(calls):
            return False
        if calls:
            last_call = (calls[-1].get('name'), messages[index - 1].get('content'))
    if not last_call or last_call[0] != 'finish':
        return False
    try:
        return json.loads(last_call[1]).get('ok') is True
    except (TypeError, ValueError):
        return False


def stats(messages):
    calls = [call for message in messages if message.get('role') == 'assistant' for call in tool_calls(message)]
    results = [message for message in messages if message.get('role') == 'tool']
    refusals = 0
    for result in results:
        try:
            body = json.loads(result.get('content') or '{}')
        except ValueError:
            continue
        if isinstance(body, dict) and body.get('reason') in ('repeated_call', 'repeat_breaker'):
            refusals += 1
    size = len(json.dumps(messages, ensure_ascii=False).encode())
    return {'messages': len(messages),
            'assistant_turns': sum(1 for message in messages if message.get('role') == 'assistant'),
            'tool_calls': len(calls), 'repeat_refusals': refusals,
            'refusal_share': round(refusals / len(results), 3) if results else 0.0,
            'bytes': size, 'approx_tokens': int(size / BYTES_PER_TOKEN),
            'tools_used': sorted({call.get('name') for call in calls})}


def source_hash(project):
    digest = hashlib.sha256()
    if project.is_dir():
        for path in sorted(project.rglob('*')):
            parts = path.relative_to(project).parts
            if path.is_file() and not path.is_symlink() and parts[0] not in ('build', '.earendel'):
                digest.update(str(path.relative_to(project)).encode() + b'\0' + path.read_bytes() + b'\0')
    return digest.hexdigest()


def task_meta(task_id):
    for folder in (ROOT / 'bench' / 'tasks', ROOT / 'training' / 'curriculum' / 'tasks'):
        path = folder / task_id / 'task.json'
        if path.is_file():
            return json.loads(path.read_text())
    return {}


def split_of(task_id):
    """A curriculum task's split is pre-registered in its task.json; a bench task's follows HELDOUT_RULE."""
    return task_meta(task_id).get('split') or ('heldout' if heldout(task_id) else 'train')


def judge(run_dir, evidence_root, demoted, known):
    """(record or None, reason)."""
    if (run_dir / 'exchange').exists() or (run_dir / 'serve.log').exists():
        return None, 'outside_agent'
    try:
        run = json.loads((run_dir / 'run.json').read_text())
    except (OSError, ValueError):
        return None, 'no_run_json'
    if not run.get('runner') or run.get('loop') != 'tool':
        return None, 'not_tool_loop'
    if str(run.get('date') or '')[:10] < HARNESS_SINCE:
        return None, 'old_harness'
    model = run.get('model') or ''
    if model.startswith('claude') or 'bridge' in model:
        return None, 'outside_agent'
    verifier = run.get('verifier') or {}
    if not (run.get('job') or {}).get('ok'):
        return None, 'job_not_delivered'
    if verifier.get('verdict') != 'pass' or run.get('level') != 'L3':
        return None, 'verifier_not_pass'
    if run.get('evidence') in demoted:
        return None, 'audited_away'
    try:
        messages = json.loads((run_dir / 'transcript.json').read_text())
    except (OSError, ValueError):
        return None, 'no_transcript'
    if not well_formed(messages):
        return None, 'malformed'
    if any(ELIDED.search(json.dumps(tool_calls(m))) for m in messages if m.get('role') == 'assistant'):
        return None, 'elided_marker'
    numbers = stats(messages)
    if set(numbers['tools_used']) - known:
        return None, 'unknown_tool'
    if numbers['refusal_share'] > MAX_REFUSAL_SHARE:
        return None, 'repeat_loops'
    if numbers['approx_tokens'] > MAX_APPROX_TOKENS:
        return None, 'too_long'
    meta = task_meta(run['task'])
    evidence = run.get('evidence') or str(run_dir.relative_to(evidence_root))
    record = {
        'schema': SCHEMA_VERSION,
        'id': hashlib.sha256(evidence.encode()).hexdigest()[:16],
        'task': run['task'], 'domain': run.get('domain') or meta.get('domain'),
        'difficulty': run.get('difficulty') or meta.get('difficulty'), 'language': meta.get('language'),
        'split': split_of(run['task']),
        'source': {'evidence': evidence, 'git': run.get('git'), 'date': run.get('date'), 'model': model,
                   'model_digest': run.get('model_digest'), 'review_model': run.get('review_model'),
                   'minutes': run.get('minutes'), 'brief_language': run.get('brief_language')},
        'verification': {'job_ok': True, 'verifier': 'pass', 'level': run.get('level'),
                         'summary': (verifier.get('summary') or '')[:300]},
        'sources_sha256': source_hash(run_dir / 'project'),
        'stats': numbers,
        'messages': messages,
    }
    return record, 'accepted'


def build(evidence_roots, results_paths, out):
    """evidence_roots: output/bench and/or output/curriculum; results_paths: their results.jsonl
    (audit lines). A single path is accepted for either."""
    evidence_roots = [evidence_roots] if isinstance(evidence_roots, Path) else list(evidence_roots)
    results_paths = [results_paths] if isinstance(results_paths, Path) else list(results_paths)
    known, schemas = tool_names()
    demoted = set().union(*(audited(path) for path in results_paths))
    reasons, kept = {}, {}
    run_dirs = sorted((root, path.parent) for root in evidence_roots for path in root.glob('*/*/transcript.json'))
    for evidence_root, run_dir in run_dirs:
        record, reason = judge(run_dir, evidence_root.parents[1], demoted, known)
        reasons[reason] = reasons.get(reason, 0) + 1
        if record:
            key = (record['task'], record['sources_sha256'])
            if key in kept:
                reasons['duplicate'] = reasons.get('duplicate', 0) + 1
                if record['stats']['bytes'] >= kept[key]['stats']['bytes']:
                    continue
            kept[key] = record
    records = sorted(kept.values(), key=lambda r: (r['split'], r['task'], r['source']['evidence']))
    out.mkdir(parents=True, exist_ok=True)
    for split in ('train', 'heldout'):
        with open(out / f'{split}.jsonl', 'w') as handle:
            for record in records:
                if record['split'] == split:
                    handle.write(json.dumps(record, ensure_ascii=False) + '\n')
    (out / 'tools.json').write_text(json.dumps(schemas, indent=1, ensure_ascii=False))
    tasks = sorted({r['task'] for r in records})
    manifest = {
        'schema': SCHEMA_VERSION, 'built': datetime.datetime.now().isoformat(timespec='seconds'),
        'evidence_roots': [str(root) for root in evidence_roots], 'transcripts_seen': len(run_dirs),
        'reasons': dict(sorted(reasons.items())),
        'records': {split: sum(1 for r in records if r['split'] == split) for split in ('train', 'heldout')},
        'tasks': {task: {'split': split_of(task),
                         'records': sum(1 for r in records if r['task'] == task)} for task in tasks},
        'models': {m: sum(1 for r in records if r['source']['model'] == m)
                   for m in sorted({r['source']['model'] for r in records})},
        'approx_tokens': sum(r['stats']['approx_tokens'] for r in records),
        'heldout_rule': HELDOUT_RULE,
        'filter': {'max_refusal_share': MAX_REFUSAL_SHARE, 'max_approx_tokens': MAX_APPROX_TOKENS,
                   'harness_since': HARNESS_SINCE},
    }
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=1))
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    primary = primary_checkout()
    parser.add_argument('--evidence', type=Path, action='append',
                        help='evidence folder (repeatable); default output/bench and output/curriculum')
    parser.add_argument('--results', type=Path, action='append',
                        help='results.jsonl with audit lines (repeatable); default the bench\'s and the curriculum\'s')
    parser.add_argument('--out', type=Path,
                        default=primary / 'output' / 'training' / datetime.date.today().isoformat())
    args = parser.parse_args(argv)
    evidence = args.evidence or [root for root in (primary / 'output' / 'bench', primary / 'output' / 'curriculum')
                                 if root.is_dir()]
    results = args.results or [ROOT / 'bench' / 'results.jsonl', ROOT / 'training' / 'curriculum' / 'results.jsonl']
    manifest = build(evidence, results, args.out)
    print(json.dumps({k: manifest[k] for k in ('transcripts_seen', 'reasons', 'records', 'approx_tokens')}))


if __name__ == '__main__':
    main()

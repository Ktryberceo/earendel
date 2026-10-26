"""Static reviewer benchmark on labelled final sources of earlier runs (explicit invocation only).

Each item gets the same request, source, host tool contract and executed host checks
that the original run had; only the reviewer differs. No code is executed here.
"""
import argparse
import asyncio
import json
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
from developer_intent import developer_request
from developer_jobs import DeveloperJob, generate_review
from developer_review import build_review_messages, validate_review
from developer_review_v2 import run_review_v2, ollama_generate
from developer_workspace import Workspace
from developer_evaluation import CASES

SKIP_DIRS = {'build', '.earendel', '.earendel-tmp', 'target', '__pycache__'}


class _Memory:
    """In-memory files, enough for DeveloperJob to derive the host support definition."""
    root = Path('/benchmark/project')

    def __init__(self, files):
        self.files, self._lock, self._running = dict(files), threading.RLock(), False

    def list_files(self):
        return [{'path': p, 'bytes': len(t.encode())} for p, t in sorted(self.files.items())]

    def _parts(self, path):
        return Workspace._parts(None, path)

    def read_file(self, path):
        return self.files[path]

    def write_file(self, path, text):
        self.files[path] = text

    def prerequisites(self):
        return {}


def load_item(item, root=ROOT):
    project = root / item['project']
    source = {}
    for path in sorted(project.rglob('*')):
        relative = path.relative_to(project)
        if path.is_file() and not (set(relative.parts) & SKIP_DIRS) and relative.as_posix() != 'earendel_macos.rs':
            source[relative.as_posix()] = path.read_text()
    contract = developer_request({'user_message': CASES[item['case']]})
    support = None
    if contract['runtime'] == 'rust' and contract.get('needs_launch'):
        job = DeveloperJob(_Memory({}), contract, 'benchmark')
        job.prepare_support()  # the same definition the original run received
        support = job.support
    evidence = json.loads((project.parent / 'evidence.json').read_text())
    rows = [h for h in evidence['result']['history'] if h.get('phase') == 'check']
    last = max((h.get('step', 0) for h in rows), default=0)
    checks = [h for h in rows if h.get('step', 0) == last]
    return contract, source, support, checks


async def review_one(model, reviewer, contract, source, support, checks):
    started = time.monotonic()
    try:
        if reviewer == 'v1':
            messages = build_review_messages(contract['request'], contract['runtime'], contract['role'], source, support)
            plan, metrics = await generate_review(model, messages)
            verdict = validate_review(plan)
            return {'finish': verdict['finish'], 'summary': verdict['summary'], 'metrics': metrics,
                    'seconds': round(time.monotonic() - started, 1)}
        result = await run_review_v2(ollama_generate(model), contract['request'], contract['runtime'], contract['role'],
                                     source, support, checks, thinking=(reviewer == 'v2'))
        return {'finish': result['finish'], 'summary': result['summary'], 'reasons': result['reasons'],
                'dropped': result['dropped'], 'requirements': result['requirements'], 'defects': result['defects'],
                'searches': result['searches'], 'judge': result['judge'], 'metrics': result['metrics'],
                'seconds': round(time.monotonic() - started, 1)}
    except (ValueError, TimeoutError) as error:
        return {'finish': None, 'error': str(error) or type(error).__name__, 'seconds': round(time.monotonic() - started, 1)}


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', required=True, help='installed Ollama tag of the reviewer')
    parser.add_argument('--reviewer', required=True, choices=('v1', 'v2', 'v2-nothink'))
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--only', nargs='*', help='Substrings of project paths to include.')
    parser.add_argument('--evidence-root', type=Path, default=ROOT,
                        help='checkout holding output/ (a worktree has none: pass the primary checkout)')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    labels = json.loads((ROOT / 'tests/review-benchmark/labels.json').read_text())['items']
    if args.only:
        labels = [item for item in labels if any(key in item['project'] for key in args.only)]
    rows = []
    for item in labels:
        name = item['project'].split('/')[-2]
        target = args.output / f'{name}.json'
        if target.exists():
            rows.append(json.loads(target.read_text()))
            continue
        contract, source, support, checks = load_item(item, args.evidence_root)
        result = await review_one(args.model, args.reviewer, contract, source, support, checks)
        got = 'error' if result['finish'] is None else 'accept' if result['finish'] else 'reject'
        row = {'item': name, 'expected': item['expected'], 'got': got, **result}
        target.write_text(json.dumps(row, ensure_ascii=False, indent=1))
        rows.append(row)
        print(json.dumps({'item': name, 'expected': item['expected'], 'got': got, 'seconds': result['seconds']}),
              flush=True)
    scored = [r for r in rows if r['expected'] != 'borderline']
    summary = {'model': args.model, 'reviewer': args.reviewer, 'items': len(rows),
               'correct': sum(r['got'] == r['expected'] for r in scored), 'scored': len(scored),
               'false_reject': [r['item'] for r in scored if r['expected'] == 'accept' and r['got'] == 'reject'],
               'false_accept': [r['item'] for r in scored if r['expected'] == 'reject' and r['got'] == 'accept'],
               'errors': [r['item'] for r in rows if r['got'] == 'error'],
               'borderline': {r['item']: r['got'] for r in rows if r['expected'] == 'borderline'},
               'seconds_total': round(sum(r['seconds'] for r in rows), 1)}
    (args.output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    print(json.dumps(summary), flush=True)


if __name__ == '__main__':
    asyncio.run(main())

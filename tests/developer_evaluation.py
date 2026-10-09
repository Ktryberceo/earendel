"""Isolated developer.project campaign using the actual existing local model.

Explicit invocation only; no services are started or altered. This is backend
evidence, never proof of graphical interaction or save-to-Desktop.
"""
import argparse
import asyncio
import hashlib
import json
import signal
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from developer_intent import developer_request
from developer_jobs import DeveloperJob, generate_plan
from developer_workspace import Workspace

CASES = {
    'U01': 'costruiscimi un gioco giocabile di snake in rust e mettimi l eseguibile sul desktop',
    'U02': '*\n* costruiscimi un gioco giocabile di snake in rust e mettimi l eseguibile sul desktop\n*',
}


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--case', choices=CASES, required=True)
    parser.add_argument('--model', choices=('qwen3.5:9b', 'qwen3.8:27b'), required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit('Use a new output directory; previous attempts are preserved.')
    args.output.mkdir(parents=True, mode=0o700)
    manifest = {name: hashlib.sha256((ROOT / 'scripts' / name).read_bytes()).hexdigest()
        for name in ('developer_intent.py', 'developer_jobs.py', 'developer_workspace.py',
                     'developer-support/earendel_macos.rs')}
    snapshot = args.output / 'source-snapshot'
    snapshot.mkdir(mode=0o700)
    for name in manifest:
        (snapshot / name).parent.mkdir(parents=True, exist_ok=True)
        (snapshot / name).write_bytes((ROOT / 'scripts' / name).read_bytes())
    (snapshot / 'developer_evaluation.py').write_bytes(Path(__file__).read_bytes())
    workspace = Workspace(args.output / 'project')
    admission = await workspace.admission()
    if not admission['ok']:
        raise SystemExit('Sandbox admission failed; no inference started.')
    request = {'user_message': CASES[args.case]}
    contract = developer_request(request)
    async def notice(text):
        print(json.dumps({'elapsed_s': round(time.monotonic() - started, 3), 'phase': text}), flush=True)
    counter = 0
    async def generator(model, messages, timeout):
        nonlocal counter
        counter += 1
        before = args.output / ('input-' + str(counter) + '.json')
        before.write_text(json.dumps(messages, ensure_ascii=False, indent=2))
        before.chmod(0o600)
        plan, metrics = await generate_plan(model, messages, timeout=timeout)
        after = args.output / ('plan-' + str(counter) + '.json')
        after.write_text(json.dumps({'plan': plan, 'metrics': metrics}, ensure_ascii=False, indent=2))
        after.chmod(0o600)
        return plan, metrics
    started = time.monotonic()
    job = DeveloperJob(workspace, contract, args.model, notify=notice, generator=generator)
    task = asyncio.create_task(job.run())
    event_loop = asyncio.get_running_loop()
    event_loop.add_signal_handler(signal.SIGINT, task.cancel)
    try:
        result = await task
    except asyncio.CancelledError:
        result = {'ok': False, 'reason': 'cancelled', 'history': job.history}
    finally:
        event_loop.remove_signal_handler(signal.SIGINT)
    payload = result.pop('payload', None)
    if payload:
        (args.output / result['name']).write_bytes(payload)
    evidence = {'case': args.case, 'model': args.model, 'request_sha256': contract['request_sha256'],
        'source_modules': manifest,
        'admission': admission, 'elapsed_s': round(time.monotonic() - started, 3), 'result': result,
        'native_graphical_proof': False, 'desktop_save_proof': False}
    target = args.output / 'evidence.json'
    target.write_text(json.dumps(evidence, ensure_ascii=False, indent=2))
    target.chmod(0o600)
    print(json.dumps({'ok': result['ok'], 'reason': result.get('reason'), 'rounds':
        len([h for h in result['history'] if h['phase'] == 'generation']), 'evidence': str(target)}), flush=True)


if __name__ == '__main__':
    asyncio.run(main())

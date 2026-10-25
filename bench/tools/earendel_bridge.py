"""Claude inside Earendel: an outside agent takes the actor's place in a real developer job.

Experiment (founder, 2026-10-25): when Arc fails, is the model too weak or does the environment
lack something? The job here is the app's own (job class, workspace, sandbox, brief, finish
pipeline, review, all host steps on the local model). Only the actor's model call is replaced: the
job writes what the model would receive to an exchange folder and waits for the agent's reply, which
has the model's shape (text and tool calls with the job's own tool schemas).

    python3 -B bench/tools/earendel_bridge.py serve --task <id> --out <dir>   # runs the job
    python3 -B bench/tools/earendel_bridge.py show --out <dir> [--wait S]     # what the actor sees now
    python3 -B bench/tools/earendel_bridge.py reply --out <dir> --file reply.json
    python3 -B bench/tools/earendel_bridge.py status --out <dir>

A reply file is {"content": "...", "tool_calls": [{"name": "read_file", "arguments": {...}}]}.
Every exchange is kept in <dir>/exchange/ for the audit.
"""
import argparse
import asyncio
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'bench'))

POLL_S = 0.5


class Exchange:
    """File handshake: request-N.json from the job, reply-N.json from the agent."""

    def __init__(self, folder):
        self.folder = Path(folder) / 'exchange'
        self.folder.mkdir(parents=True, exist_ok=True)

    def turn(self):
        done = sorted(self.folder.glob('request-*.json'))
        return len(done)

    def pending(self):
        """(n, request) of the newest request without a reply, or None."""
        requests = sorted(self.folder.glob('request-*.json'), key=lambda p: int(p.stem.split('-')[1]))
        if not requests:
            return None
        newest = requests[-1]
        n = int(newest.stem.split('-')[1])
        if (self.folder / f'reply-{n}.json').exists():
            return None
        return n, json.loads(newest.read_text())

    def write_request(self, n, value):
        path = self.folder / f'request-{n}.json'
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1))
        tmp.replace(path)

    def write_reply(self, n, value):
        path = self.folder / f'reply-{n}.json'
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1))
        tmp.replace(path)

    async def wait_reply(self, n, timeout):
        path = self.folder / f'reply-{n}.json'
        deadline = time.monotonic() + timeout
        while not path.exists():
            if time.monotonic() > deadline:
                raise TimeoutError('local_model_timeout')
            await asyncio.sleep(POLL_S)
        return json.loads(path.read_text())


def valid_reply(reply, tool_names):
    """The model's reply shape; an unknown tool or a malformed call is passed on as the model's own
    mistake would be (the job answers it), never repaired here."""
    if not isinstance(reply, dict):
        raise ValueError('reply must be an object')
    calls = []
    for call in reply.get('tool_calls') or []:
        if not isinstance(call, dict) or not isinstance(call.get('name'), str):
            raise ValueError('each tool call needs a name')
        arguments = call.get('arguments') or {}
        if not isinstance(arguments, dict):
            raise ValueError('arguments must be an object')
        calls.append({'function': {'name': call['name'], 'arguments': arguments}})
    return {'content': str(reply.get('content') or ''), 'tool_calls': calls, 'thinking': '',
            'done_reason': 'stop'}


def agent_chat(exchange, turn_limit_s):
    """A drop-in for developer_tools.chat_turn: the actor's turns come from the agent."""
    seen = {'messages': 0}

    async def chat(model, messages, tools, timeout, **options):
        n = exchange.turn() + 1
        new = messages[seen['messages']:]
        request = {'turn': n, 'new_messages': new,
                   'tools': tools if n == 1 else [t['function']['name'] for t in tools],
                   'note': 'Reply with {"content": ..., "tool_calls": [{"name": ..., "arguments": {...}}]}.'}
        exchange.write_request(n, request)
        started = time.monotonic()
        reply = await exchange.wait_reply(n, turn_limit_s)
        seen['messages'] = len(messages)
        names = [t['function']['name'] for t in tools]
        shaped = valid_reply(reply, names)
        elapsed = (time.monotonic() - started) * 1000
        return shaped, {'firstcontent_ms': elapsed, 'outputbytes': len(json.dumps(reply)), 'thinkingbytes': 0,
                        'elapsed_ms': elapsed, 'agent': True}
    return chat


async def serve(task_id, out, model, turn_limit_s, wall_limit_s):
    import run as bench
    from developer_intent import developer_request
    from developer_workspace import Workspace
    task = next(t for t in bench.load_tasks(task_id) if t['id'] == task_id)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    request = (task['dir'] / 'request.txt').read_text()
    contract = developer_request(bench.routed_body(task, request))
    if not contract or contract.get('skill_error'):
        raise SystemExit(f'request not selected: {contract and contract.get("skill_error")}')
    contract = {**contract, 'limit_s': wall_limit_s}
    job_class = bench.job_class_for(contract, 'tool')
    workspace = Workspace(out / 'project')
    admission = await workspace.admission()
    if not admission.get('ok'):
        raise SystemExit(f'workspace admission failed: {admission.get("reason")}')
    exchange = Exchange(out)
    log = open(out / 'progress.log', 'a')

    async def notify(text):
        log.write(f'{time.strftime("%H:%M:%S")} {text}\n')
        log.flush()

    job = job_class(workspace, contract, model, chat=agent_chat(exchange, turn_limit_s), notify=notify)
    job.generation_limit_s = turn_limit_s
    started = time.monotonic()
    try:
        result = await job.run()
    finally:
        (out / 'transcript.json').write_text(json.dumps(getattr(job, 'messages', []), ensure_ascii=False, indent=1))
    history = result.pop('history', None)
    result.pop('payload', None)
    (out / 'history.json').write_text(json.dumps(history, ensure_ascii=False, indent=1))
    result['minutes'] = round((time.monotonic() - started) / 60, 1)
    result['job_class'] = job_class.__name__
    (out / 'job.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    return result


def show(out, wait):
    exchange = Exchange(out)
    deadline = time.monotonic() + wait
    while True:
        job = Path(out) / 'job.json'
        if job.exists():
            print(json.dumps({'job_finished': json.loads(job.read_text())}, ensure_ascii=False, indent=1)[:4000])
            return 0
        pending = exchange.pending()
        if pending:
            print(json.dumps(pending[1], ensure_ascii=False, indent=1))
            return 0
        if time.monotonic() > deadline:
            print(json.dumps({'waiting': 'the host is still working (checks, review or tools); run show again'}))
            return 0
        time.sleep(POLL_S)


def reply(out, file):
    exchange = Exchange(out)
    pending = exchange.pending()
    if not pending:
        print('no pending request: run show first', file=sys.stderr)
        return 2
    value = json.loads(Path(file).read_text())
    valid_reply(value, [])
    exchange.write_reply(pending[0], value)
    print(f'reply {pending[0]} sent')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('mode', choices=['serve', 'show', 'reply', 'status'])
    parser.add_argument('--out', required=True)
    parser.add_argument('--task')
    parser.add_argument('--file')
    parser.add_argument('--wait', type=float, default=600)
    parser.add_argument('--model', default='qwen3.6:35b-coding', help='model of the host steps (brief, review)')
    parser.add_argument('--turn-limit-s', type=float, default=3600)
    parser.add_argument('--wall-limit-s', type=float, default=6 * 3600)
    args = parser.parse_args(argv)
    if args.mode == 'serve':
        result = asyncio.run(serve(args.task, args.out, args.model, args.turn_limit_s, args.wall_limit_s))
        print(json.dumps({k: result.get(k) for k in ('ok', 'reason', 'minutes')}))
        return 0
    if args.mode == 'show':
        return show(args.out, args.wait)
    if args.mode == 'reply':
        return reply(args.out, args.file)
    job = Path(args.out) / 'job.json'
    print(job.read_text() if job.exists() else json.dumps({'running': True, 'turns': Exchange(args.out).turn()}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

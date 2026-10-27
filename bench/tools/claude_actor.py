"""Claude actor: a bench task run inside Earendel by a headless Claude Code agent (environment limit).

The job is the app's own, through earendel_bridge.py (every host step on the local model); only the
actor's turns come from `claude -p`. The agent gets no built-in tool at all (`--tools ""`): its only
tools are this module's MCP server, `show`, `reply` and `write_gaps`, so it has no shell, no file
system and no web, technically and not by instruction. After the job the task's hidden verifier
runs here (bench/run.py's run_task), and the agent's stream is audited: any tool use outside those
three, or a session offered other tools, marks the run `invalid` (recorded, never counted).

    /opt/homebrew/bin/python3 -B bench/tools/claude_actor.py --task <id|id,id|quick> [--model claude-opus-5-5]

One line per task goes to bench/results.jsonl with `actor: "claude"`; evidence (exchange, agent
stream, gaps.md, project, verifier) under output/bench/<date>/<task>-<model>-tool/.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'bench'))
sys.path.insert(0, str(ROOT / 'bench' / 'tools'))
import run as bench   # noqa: E402
from earendel_bridge import Exchange, valid_reply   # noqa: E402

RUNNER = 'bench/tools/claude_actor.py v1'
SERVER = 'earendel'
TOOLS = ('show', 'reply', 'write_gaps')
ALLOWED = tuple(f'mcp__{SERVER}__{name}' for name in TOOLS)
PYTHON = '/opt/homebrew/bin/python3'
HOST_MODEL = 'qwen3.6:35b-coding'
SHOW_WAIT_S = 600
TURN_LIMIT_S = 3600            # as in the manual runs (research README, pre-registration)
WALL_LIMIT_S = 6 * 3600
GAPS_GRACE_S = 20 * 60         # after the job ends, time for the agent to write its report
ACTOR_GONE_GRACE_S = 60

# The situation text of the manual runs (docs/research/claude-in-earendel), with the two shell
# commands replaced by the tools that now enforce them.
PROMPT = """<situation>
You are the developer inside a software job run by Earendel, an offline macOS app. Normally a local model sits in your place; for this experiment you do. You see exactly what that model sees: the job's system prompt, an opening message with the person's request and a brief, the tool definitions, and then the results of each tool you call. You act only by replying with tool calls; Earendel executes them in its own sandboxed project and answers. Earendel's host decides when the job is finished, through its own checks and review.
</situation>

<how_you_act>
You have exactly three tools and no other source of information (no shell, no files on this computer, no web):

1. `show`: what you would receive now. It waits up to 10 minutes while the host works; if it says the host is still working, call it again.
2. `reply`: your reply for that turn, `{"content": "optional text", "tool_calls": [{"name": "<tool>", "arguments": {...}}]}`, using the tool names and argument schemas from the first request.
3. `write_gaps`: writes your report (below); calling it again replaces it.

Loop: show, think, reply, until `show` returns `job_finished`. On the first turn the request contains the system prompt and the opening; later turns contain only the new messages.
</how_you_act>

<goal>
Do the job as well as you can with what Earendel gives you, as a careful engineer would. The same turn budget applies to you as to the local model. Do not try to learn anything about how you are evaluated.
</goal>

<report>
Keep a running note, and at the end call `write_gaps` with your report: every moment you needed something Earendel did not give you, or gave you badly. For each: the turn, what you needed (a tool, documentation, an example, a clearer error, information about the environment, a host rule that blocked you), what you did instead, and how much it cost you. Also list what helped. Be concrete and honest; "nothing was missing" is a valid answer only if true.
</report>

<final_answer>
Reply with: whether the job finished and how, the number of turns, and the five most important gaps, in at most ten lines.
</final_answer>
"""


# The agent's tools: a stdio MCP server over the bridge's exchange folder -------------------

def view(out, wait, poll=0.5):
    """What the actor receives now: the bridge's `show`, as text."""
    exchange = Exchange(out)
    deadline = time.monotonic() + wait
    while True:
        job = Path(out) / 'job.json'
        if job.exists():
            return json.dumps({'job_finished': json.loads(job.read_text())}, ensure_ascii=False, indent=1)[:4000]
        pending = exchange.pending()
        if pending:
            return json.dumps(pending[1], ensure_ascii=False, indent=1)
        if time.monotonic() > deadline:
            return json.dumps({'waiting': 'the host is still working (checks, review or tools); call show again'})
        time.sleep(poll)


TOOL_SCHEMAS = [
    {'name': 'show', 'description': 'What you would receive now; waits up to 10 minutes while the host works.',
     'inputSchema': {'type': 'object', 'properties': {}}},
    {'name': 'reply', 'description': 'Your reply for the pending turn, in the model\'s shape.',
     'inputSchema': {'type': 'object', 'properties': {
         'content': {'type': 'string'},
         'tool_calls': {'type': 'array', 'items': {'type': 'object', 'properties': {
             'name': {'type': 'string'}, 'arguments': {'type': 'object'}}, 'required': ['name']}}}}},
    {'name': 'write_gaps', 'description': 'Write your gaps report (replaces an earlier one).',
     'inputSchema': {'type': 'object', 'properties': {'text': {'type': 'string'}}, 'required': ['text']}},
]


def call_tool(out, name, arguments, wait=None):
    """(text, is_error) for one tool call; every call is also logged for the audit."""
    out = Path(out)
    with open(out / 'agent-calls.jsonl', 'a') as log:
        log.write(json.dumps({'time': time.strftime('%H:%M:%S'), 'tool': name,
                              'arguments': arguments}, ensure_ascii=False) + '\n')
    if name == 'show':
        return view(out, SHOW_WAIT_S if wait is None else wait), False
    if name == 'reply':
        exchange = Exchange(out)
        pending = exchange.pending()
        if not pending:
            return 'no pending request: call show first', True
        value = {'content': arguments.get('content') or '', 'tool_calls': arguments.get('tool_calls') or []}
        try:
            valid_reply(value, [])
        except ValueError as error:
            return f'reply not sent: {error}', True
        exchange.write_reply(pending[0], value)
        return f'reply {pending[0]} sent', False
    if name == 'write_gaps':
        (out / 'gaps.md').write_text(str(arguments.get('text') or ''))
        return 'gaps.md written', False
    return f'unknown tool {name}', True


def handle(out, message, wait=None):
    """One JSON-RPC message of the MCP stdio protocol; None for notifications."""
    method, ident = message.get('method'), message.get('id')
    if ident is None:
        return None
    if method == 'initialize':
        version = (message.get('params') or {}).get('protocolVersion') or '2025-06-18'
        result = {'protocolVersion': version, 'capabilities': {'tools': {}},
                  'serverInfo': {'name': SERVER, 'version': '1'}}
    elif method == 'tools/list':
        result = {'tools': TOOL_SCHEMAS}
    elif method == 'tools/call':
        params = message.get('params') or {}
        text, error = call_tool(out, params.get('name'), params.get('arguments') or {}, wait)
        result = {'content': [{'type': 'text', 'text': text}], 'isError': error}
    elif method == 'ping':
        result = {}
    else:
        return {'jsonrpc': '2.0', 'id': ident, 'error': {'code': -32601, 'message': f'unknown method {method}'}}
    return {'jsonrpc': '2.0', 'id': ident, 'result': result}


def serve_mcp(out, stdin=sys.stdin, stdout=sys.stdout):
    for line in stdin:
        if line.strip():
            answer = handle(out, json.loads(line))
            if answer is not None:
                stdout.write(json.dumps(answer, ensure_ascii=False) + '\n')
                stdout.flush()


# The agent ------------------------------------------------------------------------------

def mcp_config(out):
    return {'mcpServers': {SERVER: {'type': 'stdio', 'command': PYTHON,
                                    'args': ['-B', str(Path(__file__).resolve()), 'mcp', '--out', str(out)]}}}


def agent_argv(model, config_path, claude='claude'):
    """No built-in tool, no settings, plugins, hooks, CLAUDE.md or other MCP servers: only ours."""
    return [claude, '-p', PROMPT, '--model', model, '--tools', '', '--allowedTools', *ALLOWED,
            '--permission-mode', 'dontAsk', '--permission-prompts', 'none', '--restricted',
            '--strict-mcp-config', '--mcp-config', str(config_path), '--disable-slash-commands',
            '--output-format', 'stream-json', '--verbose']


def agent_env():
    """A clean environment: variables of an enclosing Claude session would steer the child."""
    keep = ('HOME', 'PATH', 'USER', 'LOGNAME', 'TMPDIR', 'LANG')
    env = {name: os.environ[name] for name in keep if name in os.environ}
    env['MCP_TOOL_TIMEOUT'] = str((SHOW_WAIT_S + 300) * 1000)
    return env


def audit(stream_path):
    """Valid only if the session offered exactly our tools and the agent used nothing else."""
    tools_offered, model, uses, outside, result = None, None, 0, [], {}
    for line in Path(stream_path).read_text().splitlines() if Path(stream_path).exists() else []:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get('type') == 'system' and event.get('subtype') == 'init':
            tools_offered, model = event.get('tools'), event.get('model')
        message = event.get('message') if isinstance(event.get('message'), dict) else {}
        content = message.get('content') if isinstance(message.get('content'), list) else []
        for block in content:
            if isinstance(block, dict) and block.get('type') == 'tool_use':
                uses += 1
                if block.get('name') not in ALLOWED:
                    outside.append({'name': block.get('name'), 'input': json.dumps(block.get('input'))[:300]})
        if event.get('type') == 'result':
            result = event
    problems = []
    if tools_offered is None:
        problems.append('no session start in the agent stream')
    elif sorted(tools_offered) != sorted(ALLOWED):
        problems.append(f'session offered other tools: {sorted(set(tools_offered) - set(ALLOWED))}')
    if outside:
        problems.append(f'{len(outside)} tool use(s) outside the allowed set')
    return {'valid': not problems, 'problems': problems, 'tools_offered': tools_offered, 'model': model,
            'tool_uses': uses, 'outside': outside[:20], 'agent_turns': result.get('num_turns'),
            'cost_usd': result.get('total_cost_usd'), 'final': str(result.get('result') or '')[:1500]}


# One job: the bridge serves the app's job while the agent plays the actor ---------------------

def serve_argv(task_id, out, host_model):
    return [PYTHON, '-B', str(ROOT / 'bench' / 'tools' / 'earendel_bridge.py'), 'serve', '--task', task_id,
            '--out', str(out), '--model', host_model, '--turn-limit-s', str(TURN_LIMIT_S),
            '--wall-limit-s', str(WALL_LIMIT_S)]


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(30)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def claude_job_runner(model, host_model=HOST_MODEL, serve=serve_argv, agent=agent_argv, env=agent_env,
                      poll=2.0, gaps_grace=GAPS_GRACE_S, gone_grace=ACTOR_GONE_GRACE_S, wall=WALL_LIMIT_S + 1800):
    """A bench/run.py job runner whose actor is the Claude agent."""

    async def runner(task, request, _model, loop, project, evidence, log):
        evidence = Path(evidence)
        config = evidence / 'mcp.json'
        config.write_text(json.dumps(mcp_config(evidence), indent=1))
        home = Path(tempfile.mkdtemp(prefix='claude-actor-'))   # empty cwd, outside any repository
        logs = [open(evidence / name, 'w') for name in ('serve.log', 'agent-stream.jsonl', 'agent-stderr.log')]
        served = subprocess.Popen(serve(task['id'], evidence, host_model), stdout=logs[0],
                                  stderr=subprocess.STDOUT, cwd=ROOT)
        acted = subprocess.Popen(agent(model, config), stdout=logs[1], stderr=logs[2], stdin=subprocess.DEVNULL,
                                 cwd=home, env=env())
        log(f'claude actor {model} (host steps on {host_model}); serve pid {served.pid}, agent pid {acted.pid}')
        started, job_done_at, agent_gone_at, reason = time.monotonic(), None, None, None
        try:
            while True:
                await asyncio.sleep(poll)
                now = time.monotonic()
                if served.poll() is not None and job_done_at is None:
                    job_done_at = now
                if acted.poll() is not None and agent_gone_at is None:
                    agent_gone_at = now
                if job_done_at is not None and (agent_gone_at is not None or now - job_done_at > gaps_grace):
                    break
                if job_done_at is None and agent_gone_at is not None and now - agent_gone_at > gone_grace:
                    reason = 'actor_stopped'
                    break
                if now - started > wall:
                    reason = 'actor_wall_limit'
                    break
        finally:
            stop(acted)
            stop(served)
            for handle in logs:
                handle.close()
            shutil.rmtree(home, ignore_errors=True)
        job_file = evidence / 'job.json'
        job = json.loads(job_file.read_text()) if job_file.exists() else {
            'ok': False, 'reason': reason or 'bridge_failed',
            'bridge_error': (evidence / 'serve.log').read_text()[-1500:] if (evidence / 'serve.log').exists() else ''}
        history = evidence / 'history.json'
        if history.exists() and 'history' not in job:
            job['history'] = json.loads(history.read_text())
        job['turns'] = Exchange(evidence).turn()
        return job
    return runner


def run_claude_task(task, *, model, host_model=HOST_MODEL, git, results=bench.RESULTS, out_root=bench.OUTPUT,
                    job_runner=None, verifier_runner=bench.run_verifier, today=None, echo=None):
    """bench/run.py's run_task with the Claude actor, then the audit and the actor's fields."""
    scratch = Path(tempfile.mkdtemp(prefix='claude-actor-line-'))
    try:
        line = bench.run_task(task, model=model, loop='tool', git=git, digest=None, offline=True,
                              out_root=out_root, results=scratch / 'line.jsonl',
                              job_runner=job_runner or claude_job_runner(model, host_model),
                              verifier_runner=verifier_runner, today=today, echo=echo)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    evidence = Path(line['evidence']) if Path(line['evidence']).is_absolute() else bench.EVIDENCE_ROOT / line['evidence']
    checked = audit(evidence / 'agent-stream.jsonl')
    gaps = evidence / 'gaps.md'
    line.update({'actor': 'claude', 'runner': RUNNER, 'host_model': host_model, 'review_model': line.get('review_model') or host_model,
                 'agent_model': checked['model'], 'audit': {k: checked[k] for k in ('valid', 'problems', 'tool_uses', 'outside')},
                 'agent_turns': checked['agent_turns'], 'cost_usd': checked['cost_usd'],
                 'gaps': str(gaps.relative_to(bench.EVIDENCE_ROOT)) if gaps.exists() and gaps.is_relative_to(bench.EVIDENCE_ROOT)
                 else (str(gaps) if gaps.exists() else None)})
    if not checked['valid']:
        line['notes'] = f'invalid (audit: {"; ".join(checked["problems"])}); was {line["outcome"]}: {line["notes"]}'
        line['outcome'] = 'invalid'
    (evidence / 'audit.json').write_text(json.dumps(checked, ensure_ascii=False, indent=2))
    bench.write_json(evidence / 'run.json', line)
    bench.append_result(results, line)
    return line


def main(argv=None):
    if argv is None and len(sys.argv) > 1 and sys.argv[1] == 'mcp':
        parser = argparse.ArgumentParser()
        parser.add_argument('mode')
        parser.add_argument('--out', required=True)
        serve_mcp(parser.parse_args().out)
        return 0
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--task', required=True, help='task id, comma-separated ids, or quick')
    parser.add_argument('--model', default='claude-opus-5-5', help='Claude model of the actor')
    parser.add_argument('--host-model', default=HOST_MODEL, help='local model of the host steps (brief, review)')
    parser.add_argument('--allow-dirty', action='store_true')
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT / 'scripts'))
    tasks = [task for task in bench.load_tasks(args.task) if bench.verifier_path(task)]
    git, dirty = bench.git_state()
    if dirty and not args.allow_dirty:
        raise SystemExit('uncommitted changes in scripts/, bench/ or tests/:\n  ' + '\n  '.join(dirty))
    git = git + ('-dirty' if dirty else '')
    busy = bench.other_runs()
    if busy:
        raise SystemExit('another inference run is active; runs are serial:\n  ' + '\n  '.join(busy))
    with bench.run_lock(bench.OUTPUT):
        lines = [run_claude_task(task, model=args.model, host_model=args.host_model, git=git) for task in tasks]
    print(json.dumps({'runs': len(lines), 'outcomes': {o: sum(1 for l in lines if l['outcome'] == o)
                                                       for o in ('pass', 'fail', 'error', 'invalid')}}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

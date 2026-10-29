"""Acceptance with an example value in the spec's command (main b55c24ad), on a built host, no model.

    <app python3> -B tests/rust_port/app/example_value_check.py --host <app>/Contents/Resources/earendel-host \\
        --scratch <short dir> [--python <app python3>] [--scripts <app>/Contents/Resources]

One developer job in an isolated host (free port, HOME and TMPDIR in <scratch>, fake Open WebUI and a
fake Ollama that scripts the whole job; never 47321/47322/11434). The job is a Rust program that
prints the table of the one number it is given and refuses any other argument count, printing what
it received. The scripted acceptance spec writes the example's value into the command as the S2
spec model did: command `build/app 7`, example args `["7"]`. Before b55c24ad the host ran
`build/app 7 7`, the example failed with "got 2 arguments: 7 7"; with it the host runs `build/app 7`
once. `--case regione` is the S2 shape: command `cargo run -- regione`, example args
`["regione", "importo"]`; the fixed run is `build/app regione importo`, the old one
`build/app regione regione importo`. Pass: the job is `verified_build` and its acceptance step ran
1 example with no failure.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'task_loop'))
sys.path.insert(0, str(HERE))
from fakes import JobOllama, StoreWebUI, table  # noqa: E402
from http_diff import AUTH, PY312, WINDOW, chat_body, free_port, get, post, request, seed  # noqa: E402
from leak_check import LIVE, outcome, wait_idle  # noqa: E402

N = 7
# Each case: the spec's command, its one example's args, what the program prints for them. The program
# accepts exactly those args and otherwise prints what it got ("got K arguments: ...") with exit 2.
CASES = {
    'build-app': (['build/app', str(N)], [str(N)], table(N)),
    'regione': (['cargo', 'run', '--', 'regione'], ['regione', 'importo'], 'totale per regione di importo\n'),
}


def source(expected, stdout):
    words = ', '.join(f'"{word}"' for word in expected)
    lines = ''.join(f'    println!("{line}");\n' for line in stdout.rstrip('\n').split('\n'))
    return ('use std::env;\nfn main() {\n    let args: Vec<String> = env::args().skip(1).collect();\n'
            f'    if args != [{words}] {{\n'
            '        println!("usage: app (got {} arguments: {})", args.len(), args.join(" "));\n'
            '        std::process::exit(2);\n    }\n' + lines + '}\n')


class ExampleValueOllama(JobOllama):
    """JobOllama with a Rust actor and a spec that repeats the example's value in its command."""

    def __init__(self, case):
        self.command, self.example_args, self.stdout = CASES[case]
        super().__init__()

    def structured(self, payload):
        keys = set((payload['format'] or {}).get('properties', {}))
        if {'goal', 'requirements'} <= keys:
            return {'goal': 'A Rust program that prints the multiplication table of the number it is given.',
                    'requirements': ['`app N` prints N x 1 to N x 10, one per line.'],
                    'interfaces': ['app N'], 'constraints': ['Standard library only.'], 'acceptance': [],
                    'open_questions': []}
        if 'applicable' in keys:
            return {'applicable': True, 'command': self.command, 'oracle': '',
                    'examples': [{'args': self.example_args, 'stdin': '', 'stdout': self.stdout, 'exit_code': 0}]}
        if 'traces' in keys:
            return {'traces': [{'number': 1, 'actual': 'The loop prints the ten lines.', 'status': 'met',
                                'quote': 'let args: Vec<String> = env::args().skip(1).collect();'}], 'defects': []}
        return super().structured(payload)

    def actor(self, payload):
        turn = 1 + sum(1 for m in payload['messages'] if m.get('role') == 'assistant')
        steps = [[{'function': {'name': 'write_file', 'arguments': {'path': 'main.rs', 'content': source(self.example_args, self.stdout)}}}],
                 [{'function': {'name': 'run_check', 'arguments': {'profile': 'rust_build', 'path': 'main.rs'}}}],
                 [{'function': {'name': 'run_command', 'arguments': {'command': 'build/app ' + ' '.join(self.example_args), 'stdin': ''}}}]]
        if turn <= len(steps):
            return steps[turn - 1]
        return [{'function': {'name': 'finish', 'arguments': {'summary': 'Wrote main.rs; build/app N prints the table.'}}}]


def acceptance_steps(home, cid):
    """The acceptance rows of the job of chat `cid`, from its receipt or evidence files."""
    rows = []
    for path in sorted((home / 'projects').glob('*/.earendel-jobs/*.json')):
        try:
            data = json.loads(path.read_text())
        except ValueError:
            continue
        text = json.dumps(data, ensure_ascii=False)
        if cid not in text and not path.name.endswith('-evidence.json'):
            continue
        stack = [data]
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                if item.get('phase') == 'acceptance':
                    rows.append({k: item.get(k) for k in ('step', 'ok', 'ran', 'oracle', 'example_failures')})
                stack.extend(item.values())
            elif isinstance(item, list):
                stack.extend(item)
    return rows


def isolated_host(args, ollama, text, cid):
    """Run one chat request through an isolated host (args.host, args.scratch, args.python, args.scripts,
    args.job_limit) in front of `ollama` and a fake Open WebUI. Returns (state, final text, idle, home)."""
    scratch = Path(args.scratch).resolve()
    home, tmp = scratch / 'home', scratch / 'tmp'
    for sub in ('projects', 'diag', 'sandboxes', 'models'):
        (home / sub).mkdir(parents=True, exist_ok=True)
    tmp.mkdir(parents=True, exist_ok=True)
    # rustc through rustup needs the toolchain; link it as run_all.py's scratch HOME does.
    for name in ('.cargo', '.rustup'):
        real, link = Path.home() / name, home / name
        if real.is_dir() and not link.exists():
            link.symlink_to(real)
    webui, port = StoreWebUI(), free_port()
    assert port not in LIVE and ollama.port not in LIVE and webui.port not in LIVE
    python = Path(args.python or PY312)
    env = {
        'PATH': f'{python.parent}:{home}/.cargo/bin:/usr/bin:/bin:/usr/sbin:/sbin', 'HOME': str(home),
        'TMPDIR': str(tmp) + '/', 'PYTHONDONTWRITEBYTECODE': '1',
        'EARENDEL_CHAT_UPSTREAM': f'http://127.0.0.1:{webui.port}', 'OLLAMA_URL': f'http://127.0.0.1:{ollama.port}',
        'OLLAMA_MODELS': str(home / 'models'), 'EARENDEL_TEST_DIAGNOSTICS_OLLAMA': f'http://127.0.0.1:{ollama.port}',
        'EARENDEL_TEST_TASK_LOOP_PORT': str(port), 'EARENDEL_DIAGNOSTICS_DIR': str(home / 'diag'),
        'EARENDEL_PROJECTS_DIR': str(home / 'projects'),
        'EARENDEL_NATIVE_PROJECT_ACCESS': str(home / 'native-project-access'),
        'EARENDEL_CHAT_SANDBOX_DIR': str(home / 'sandboxes'),
        'EARENDEL_SCRIPTS_DIR': args.scripts or str(HERE.parents[2] / 'scripts'),
        'EARENDEL_RESIDENT_ASSUME_OPEN': '1', 'EARENDEL_TEST_ISOLATION': '1', 'EARENDEL_AGENT_OFF': '1',
        'EARENDEL_PYTHON': str(python), 'EARENDEL_PYTHON_VERSION': '3.12.14',
    }
    log = open(scratch / 'host.log', 'ab')
    argv = ([str(python), '-B', str(HERE.parent / 'task_loop/run_python.py')] if args.host == 'python'
            else [args.host])
    proc = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd=str(home),
                            start_new_session=True)
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                if request(port, get('/earendel/task-loop'), timeout=3):
                    break
            except OSError:
                time.sleep(0.05)
        else:
            raise SystemExit(f'host did not answer; see {scratch / "host.log"}')
        mid = 'm-' + cid
        seed(webui, cid, mid, [])
        request(port, post('/api/chat/completions', chat_body(mid, cid, text),
                           AUTH + f'x-earendel-window: {WINDOW}\r\n'.encode()), timeout=60)
        time.sleep(0.5)
        idle = wait_idle(port, args.job_limit)
        state, final = outcome(webui, home, cid)
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
        webui.close()
        ollama.close()
        log.close()
    (scratch / 'answer.txt').write_text(final)
    return state, final, idle, home


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', required=True, help="earendel-host binary, or 'python' for task_loop.py")
    parser.add_argument('--scratch', required=True)
    parser.add_argument('--python', default=PY312)
    parser.add_argument('--scripts', default=str(HERE.parents[2] / 'scripts'), help='EARENDEL_SCRIPTS_DIR')
    parser.add_argument('--job-limit', type=int, default=300)
    parser.add_argument('--case', choices=sorted(CASES), default='build-app')
    args = parser.parse_args()
    ollama, cid = ExampleValueOllama(args.case), 'c-example-value'
    text = f'costruiscimi un programma python che stampa la tabellina del {N}'  # leak_check's wording: it routes to the developer job
    state, final, idle, home = isolated_host(args, ollama, text, cid)
    steps = acceptance_steps(home, cid)
    print(f'state={state or "-"} idle={idle} ollama_chats={ollama.chats}')
    for row in steps:
        print('acceptance ' + json.dumps(row, ensure_ascii=False))
    doubled = any('got ' in json.dumps(row) and 'arguments:' in json.dumps(row) for row in steps)
    passed = (idle and state == 'verified_build' and bool(steps) and steps[-1]['ok']
              and steps[-1]['ran'] == 1 and not steps[-1]['example_failures'] and not doubled)
    print(('PASS' if passed else 'FAIL') + f'  {args.case}: example value in the command '
          + ('ran once' if not doubled else 'ran with the wrong arguments (the program printed "got K arguments")'))
    return 0 if passed else 1


if __name__ == '__main__':
    sys.exit(main())

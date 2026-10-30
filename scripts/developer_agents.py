"""Opt-in external coding agents (Codex, OpenCode, Goose) as developer-job actors.

Prototype; not the default path. The external agent works in its own scratch
directory under an outer sandbox-exec profile: network only to the local Ollama
port, writes only to that directory and a private agent home, and no reads of
the user's home except toolchains. Only text sources are imported into the
Earendel workspace through the guarded writer; the inherited mandatory checks,
static review, packaging and export certify the result.
"""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time

from developer_jobs import MACOS_API_EXAMPLE, MACOS_API_EXAMPLE_ID, apply_plan_changes, generate_review
from developer_tools import ToolLoopJob

MAX_PASSES = 3
CHECK_RESERVE_S = 300
IMPORT_SKIP_DIRS = {'.git', '.codex', '.opencode', '.goose', '.config', 'build', 'target',
                    '__pycache__', 'node_modules', '.earendel', '.earendel-tmp'}
OUTPUT_TAIL_BYTES = 16384

AGENT_TASK = '''<request>
{request}
</request>

<host_contract>
You are working in an offline project directory on the user's Mac. There is no
network and no package installation; use only what is installed.
{runtime_rules}
When you finish, the host copies the text source files from this directory,
rebuilds and retests them itself with exactly the commands above, and an
independent reviewer compares the source with the request. Build outputs and
hidden directories are not copied.
</host_contract>
{support}
<quality>
- Implement the whole request. Every capability, algorithm or technique the
  request names must be implemented for real and must drive the program's actual
  output. A placeholder, a simpler computation under the requested name, or code
  whose result is ignored does not meet the request.
- Write a general solution, not one shaped around the tests. Tests verify the
  behavior you implemented by asserting observable state or output of the real
  application code; they do not define it.
- Do not delete or weaken a failing test to make it pass. If a test is wrong, fix
  it and say why.
- Keep the solution as simple as the request allows.
</quality>

<finishing>
Work in small steps: write the code, run the build and test commands, read the
real errors, fix them, and repeat until everything passes. Then stop and give a
short summary of how the code meets each part of the request.
</finishing>'''

RUST_RULES = '''Runtime: Rust, compiled directly by rustc (no Cargo.toml, no external crates,
no build.rs). The whole application is main.rs{support_note}. Unit tests go in
main.rs under #[cfg(test)] mod tests {{ use super::*; ... }}.
Build: mkdir -p build && rustc --edition=2021 main.rs -o build/app
Tests: mkdir -p build && rustc --edition=2021 --test main.rs -o build/tests && ./build/tests
Both must succeed with at least one test. For a graphical app, drawing happens only
in render inside the native window; tests call the real logic (tick, key, pure
functions), never render, and must not start the screen sampler. Do not run
build/app: it opens a window.'''

PYTHON_RULES = '''Runtime: Python 3, standard library only. Tests are unittest files in tests/.
Check: python3 -I -B -c "import compileall,sys; sys.exit(not compileall.compile_dir('.', quiet=1))"
Tests: python3 -B -m unittest discover -s tests -v   (run from the project directory)
Both must succeed with at least one test.'''

NODE_RULES = '''Runtime: Node.js, plain JavaScript, no npm packages. Tests use node:test in
*.test.js or *.test.mjs files.
Check: node --check <each .js/.mjs file>
Tests: node --test --test-isolation=none <the test files>
Both must succeed with at least one test.'''


def sandbox_profile(workdir, agent_home, readable, model_port):
    """SBPL for the agent process and every command it runs. Later rules win.

    Network: only the filtering model proxy. No unix sockets (e.g. a Docker
    socket), no LaunchServices/AppleEvents/pasteboard, so nothing can be handed
    to an unsandboxed process. Writes: the scratch directory and agent home only.
    Reads: no file contents or listings under the user's home, /Volumes or other
    temp directories except the scratch directory, agent home, toolchains and the
    agent binary; stat metadata stays readable for path resolution.
    """
    home = Path.home()
    quote = lambda path: json.dumps(str(Path(path).resolve()))
    reads = [workdir, agent_home, home / '.cargo/bin', home / '.rustup/toolchains', *readable]
    allowed_reads = ' '.join(f'(subpath {quote(p)})' for p in reads)
    return f'''(version 1)
(allow default)
(deny network-outbound)
(allow network-outbound (remote ip "localhost:{model_port}"))
(deny appleevent-send)
(deny mach-lookup (global-name "com.apple.coreservices.launchservicesd")
       (global-name-prefix "com.apple.lsd.") (global-name "com.apple.pasteboard.1"))
(deny process-exec (literal "/usr/bin/open") (literal "/usr/bin/osascript")
       (literal "/usr/bin/pbcopy") (literal "/usr/bin/pbpaste"))
(deny file-write*)
(allow file-write* (subpath {quote(workdir)}) (subpath {quote(agent_home)})
       (literal "/dev/null") (literal "/dev/tty") (literal "/dev/dtracehelper") (regex #"^/dev/fd/"))
(deny file-read* (subpath {quote(home)}) (subpath "/Volumes") (subpath "/private/var/folders"))
(allow file-read* {allowed_reads} (literal {quote(home / '.rustup/settings.toml')})
       (literal {quote(home / '.rustup')}) (literal {quote(home / '.cargo')}))
(allow file-read-metadata)
'''


# Model traffic only: inference and the read-only metadata agents need to start.
# Pull, push, create, copy, delete and blob uploads are refused.
PROXY_ROUTES = {('GET', '/api/version'), ('GET', '/api/tags'), ('GET', '/api/ps'), ('GET', '/v1/models'),
                ('POST', '/api/show'), ('POST', '/api/chat'), ('POST', '/v1/chat/completions'),
                ('POST', '/v1/responses')}
PROXY_BODY_BYTES = 8 * 1024 * 1024
# The agents' context must fit the server's OLLAMA_CONTEXT_LENGTH. Goose sent
# 83k-token prompts to a 32k server and the MLX runner panicked (developer-review-v2.md).
# Each agent is told the limit so it compacts first; the proxy refuses inference bodies
# beyond about 4 bytes per token, a coarse bound that still stops such prompts.
AGENT_CONTEXT_TOKENS = 262144  # the agents run on Earendel's local models: 256K, as every service
PROXY_PROMPT_BYTES = AGENT_CONTEXT_TOKENS * 4


class ModelProxy:
    """Loopback HTTP proxy to Ollama that admits only PROXY_ROUTES for the pinned model.

    With thinking=False (the host policy Earendel's own actors use) it also turns
    model thinking off on every inference request, whatever the agent sends: Ollama's
    OpenAI-compatible routes ignore think:false and otherwise reason at length.
    """

    def __init__(self, model, upstream_port=11434, thinking=False):
        self.model, self.upstream_port, self.thinking = model, upstream_port, thinking
        self.server, self.port, self.refused = None, None, []
        self.requests, self.open_streams = {}, set()

    async def start(self):
        self.server = await asyncio.start_server(self.handle, '127.0.0.1', 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def close(self):
        """Stop at once: closing in-flight upstream streams makes Ollama cancel the
        generation, so an abandoned agent request cannot hold the single model slot."""
        if self.server:
            self.server.close()
            for stream in list(self.open_streams):
                stream.close()
            try:
                async with asyncio.timeout(5):
                    await self.server.wait_closed()
            except TimeoutError:
                pass

    def refuse(self, writer, status, reason):
        self.refused.append(reason)
        body = json.dumps({'error': 'earendel_proxy_' + reason}).encode()
        writer.write(f'HTTP/1.1 {status} Refused\r\nContent-Type: application/json\r\n'
                     f'Content-Length: {len(body)}\r\nConnection: close\r\n\r\n'.encode() + body)

    async def handle(self, reader, writer):
        upstream = None
        self.open_streams.add(writer)
        try:
            head = await reader.readuntil(b'\r\n\r\n')
            lines = head.decode('iso-8859-1').split('\r\n')
            method, target = lines[0].split(' ')[:2]
            path = target.split('?', 1)[0]
            headers = {}
            for line in lines[1:]:
                if ':' in line:
                    key, value = line.split(':', 1)
                    headers[key.strip().lower()] = value.strip()
            if (method, path) not in PROXY_ROUTES:
                return self.refuse(writer, 403, 'route')
            if 'chunked' in headers.get('transfer-encoding', '').lower():
                return self.refuse(writer, 411, 'chunked_request')
            length = int(headers.get('content-length', '0') or 0)
            if length > PROXY_BODY_BYTES:
                return self.refuse(writer, 413, 'body_size')
            body = await reader.readexactly(length) if length else b''
            if method == 'POST':
                value = json.loads(body or b'{}')
                if value.get('model', value.get('name')) != self.model:
                    return self.refuse(writer, 403, 'model')
                if path in ('/v1/chat/completions', '/v1/responses', '/api/chat') and length > PROXY_PROMPT_BYTES:
                    return self.refuse(writer, 413, 'context_size')
                if not self.thinking and path in ('/v1/chat/completions', '/v1/responses', '/api/chat'):
                    if path == '/v1/chat/completions':
                        value['reasoning_effort'] = 'none'
                    elif path == '/v1/responses':
                        value['reasoning'] = {**(value.get('reasoning') or {}), 'effort': 'none'}
                    else:
                        value['think'] = False
                    body = json.dumps(value).encode()
            self.requests[path] = self.requests.get(path, 0) + 1
            kept = [line for line in lines[1:] if line and line.split(':', 1)[0].strip().lower()
                    not in ('connection', 'keep-alive', 'proxy-connection', 'host', 'content-length')]
            kept.append(f'Content-Length: {len(body)}')
            request = '\r\n'.join([f'{method} {target} HTTP/1.1', f'Host: 127.0.0.1:{self.upstream_port}',
                                   *kept, 'Connection: close', '', '']).encode() + body
            up_reader, upstream = await asyncio.open_connection('127.0.0.1', self.upstream_port)
            self.open_streams.add(upstream)
            upstream.write(request)
            await upstream.drain()
            while chunk := await up_reader.read(65536):
                writer.write(chunk)
                await writer.drain()
        except (ValueError, OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        finally:
            for stream in (upstream, writer):
                if stream:
                    self.open_streams.discard(stream)
                    stream.close()


def remaining_processes(workdir):
    """PIDs that still hold the scratch directory open (cwd or files), excluding this process."""
    try:
        result = subprocess.run(['/usr/sbin/lsof', '-t', '+D', str(workdir)], capture_output=True,
                                text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [int(pid) for pid in result.stdout.split() if pid.isdigit() and int(pid) != os.getpid()]


def agent_command(name, binary, model, prompt, workdir, agent_home, model_port=11434):
    """argv and environment for one headless agent pass; no shell interpolation."""
    agent_home = Path(agent_home)
    env = {'HOME': str(agent_home), 'TMPDIR': str(agent_home / 'tmp') + '/', 'LANG': 'en_US.UTF-8',
           'PATH': os.pathsep.join([str(Path(binary).parent), str(Path.home() / '.cargo/bin'),
                                    '/usr/local/bin', '/opt/homebrew/bin', '/usr/bin', '/bin', '/usr/sbin', '/sbin']),
           'NO_COLOR': '1', 'RUSTUP_HOME': str(Path.home() / '.rustup'), 'CARGO_HOME': str(Path.home() / '.cargo')}
    if name == 'codex':
        (agent_home / 'codex').mkdir(parents=True, exist_ok=True)  # Codex refuses a missing CODEX_HOME
        env.update({'CODEX_HOME': str(agent_home / 'codex'), 'CODEX_OSS_PORT': str(model_port),
                    'CODEX_OSS_BASE_URL': f'http://127.0.0.1:{model_port}/v1'})
        argv = [binary, 'exec', '--oss', '--local-provider', 'ollama', '-m', model,
                '-c', f'model_context_window={AGENT_CONTEXT_TOKENS}',
                '--dangerously-bypass-approvals-and-sandbox', '--skip-git-repo-check',
                '--json', '-C', str(workdir), prompt]
    elif name == 'opencode':
        config = agent_home / 'opencode.json'
        config.write_text(json.dumps({
            '$schema': 'https://opencode.ai/config.json', 'autoupdate': False, 'share': 'disabled',
            'permission': {'edit': 'allow', 'bash': 'allow', 'webfetch': 'deny'},
            'provider': {'ollama': {'npm': '@ai-sdk/openai-compatible', 'name': 'Ollama',
                                    # One Ollama slot serves requests in turn; a whole-file write on
                                    # Medium takes 8-11 min, beyond OpenCode's 5 min default.
                                    'options': {'baseURL': f'http://127.0.0.1:{model_port}/v1', 'timeout': False,
                                                'headerTimeout': 1800000, 'chunkTimeout': 1800000},
                                    'models': {model: {'name': model, 'limit': {'context': AGENT_CONTEXT_TOKENS, 'output': 8192}}}}}}))
        env.update({'OPENCODE_CONFIG': str(config), 'OPENCODE_DISABLE_AUTOUPDATE': '1',
                    'OPENCODE_DISABLE_MODELS_FETCH': '1', 'OPENCODE_DISABLE_LSP_DOWNLOAD': '1'})
        argv = [binary, 'run', '--model', 'ollama/' + model, '--format', 'json', '--auto',
                '--dir', str(workdir), prompt]
    elif name == 'goose':
        env.update({'GOOSE_PROVIDER': 'ollama', 'GOOSE_MODEL': model, 'OLLAMA_HOST': f'http://127.0.0.1:{model_port}',
                    'GOOSE_MODE': 'auto', 'GOOSE_DISABLE_KEYRING': '1', 'GOOSE_TELEMETRY_ENABLED': 'false',
                    'GOOSE_CONTEXT_LIMIT': str(AGENT_CONTEXT_TOKENS)})
        argv = [binary, 'run', '--no-session', '--with-builtin', 'developer', '--provider', 'ollama',
                '--model', model, '--output-format', 'json', '-t', prompt]
    else:
        raise ValueError('unknown_agent')
    return argv, env


class ExternalAgentJob(ToolLoopJob):
    """The external agent produces source; the inherited host steps certify it."""

    def __init__(self, workspace, contract, model, agent, binary, workdir, agent_home, notify=None,
                 reviewer=generate_review, log_dir=None, readable=(), max_passes=MAX_PASSES, thinking=False):
        super().__init__(workspace, contract, model, notify=notify, reviewer=reviewer)
        self.agent, self.binary = agent, str(Path(binary).resolve())
        # Absolute: the agent subprocess runs with the scratch directory as its cwd.
        self.workdir, self.agent_home = Path(workdir).absolute(), Path(agent_home).absolute()
        self.log_dir, self.readable, self.max_passes = log_dir, list(readable), max_passes
        self.passes, self.thinking = [], thinking

    def task(self):
        support, note = '', ''
        if self.support:
            note = f' plus the prepared read-only module {self.support["path"]} (mod earendel_macos;)'
            support = (f'\n<host_support path="{self.support["path"]}" read_only="true">\n'
                       f'Do not modify this file; the host restores it.\n{self.support["api"]}\n</host_support>\n'
                       f'<api_example id="{MACOS_API_EXAMPLE_ID}">\nAPI documentation only: adapt it to the '
                       f'request and write the application\'s own tests.\n{MACOS_API_EXAMPLE}\n</api_example>\n')
        rules = {'rust': RUST_RULES.format(support_note=note), 'python': PYTHON_RULES,
                 'node': NODE_RULES}[self.contract['runtime']]
        return AGENT_TASK.format(request=self.contract['request'], runtime_rules=rules, support=support)

    def seed_workdir(self):
        self.workdir.mkdir(parents=True, exist_ok=True)
        (self.agent_home / 'tmp').mkdir(parents=True, exist_ok=True)
        for row in self.workspace.list_files():
            target = self.workdir / row['path']
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(self.workspace.read_file(row['path']))

    def collect_sources(self):
        """Text files the agent produced, excluding build outputs, hidden state and host support."""
        found, skipped = {}, []
        for directory, dirs, names in os.walk(self.workdir, followlinks=False):
            base = Path(directory)
            dirs[:] = sorted(d for d in dirs if d not in IMPORT_SKIP_DIRS and not d.startswith('.')
                             and not (base / d).is_symlink())
            for name in sorted(names):
                path = base / name
                relative = path.relative_to(self.workdir).as_posix()
                if name.startswith('.') or path.is_symlink() or not path.is_file():
                    skipped.append(relative)
                    continue
                payload = path.read_bytes()
                try:
                    text = payload.decode('utf-8')
                except UnicodeError:
                    skipped.append(relative)
                    continue
                if '\x00' in text or len(payload) > 128 * 1024:
                    skipped.append(relative)
                    continue
                found[relative] = text
        return found, skipped

    def import_sources(self):
        found, skipped = self.collect_sources()
        support_changed = False
        if self.support:
            original = self.workspace.read_file(self.support['path'])
            support_changed = found.pop(self.support['path'], original) != original
            if support_changed:  # restore for the next pass; never import it
                (self.workdir / self.support['path']).write_text(original)
        current = {row['path'] for row in self.workspace.list_files()}
        files = [{'path': path, 'content': text} for path, text in found.items()
                 if path not in current or self.workspace.read_file(path) != text]
        if files:
            apply_plan_changes(self.workspace, {'files': files, 'checks': [], 'finish': False, 'summary': ''},
                               self.support)
        return {'imported': [f['path'] for f in files], 'skipped': skipped[:50],
                'skipped_count': len(skipped), 'support_modified_by_agent': support_changed}

    async def run_agent(self, prompt, index):
        timeout = self.remaining() - CHECK_RESERVE_S
        if timeout <= 60:
            raise TimeoutError('developer_deadline')
        proxy = await ModelProxy(self.model, thinking=self.thinking).start()
        argv, env = agent_command(self.agent, self.binary, self.model, prompt, self.workdir, self.agent_home,
                                  proxy.port)
        profile = self.agent_home / 'sandbox.sb'
        profile.write_text(sandbox_profile(self.workdir, self.agent_home,
                                           [Path(self.binary).parent, *self.readable], proxy.port))
        started = time.monotonic()
        # Output goes straight to files: a killed agent's output survives, and no
        # surviving grandchild can block the host on a pipe.
        logs = Path(self.log_dir) if self.log_dir else self.agent_home
        out_path, err_path = logs / f'agent-pass-{index}.stdout', logs / f'agent-pass-{index}.stderr'
        private = lambda path: os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600), 'wb')
        with private(out_path) as out_file, private(err_path) as err_file:
            process = await asyncio.create_subprocess_exec(
                '/usr/bin/sandbox-exec', '-f', str(profile), *argv, cwd=self.workdir, env=env,
                stdin=asyncio.subprocess.DEVNULL, stdout=out_file, stderr=err_file, start_new_session=True)
        timed_out = False
        try:
            async with asyncio.timeout(timeout):
                await process.wait()
        except (TimeoutError, asyncio.CancelledError) as error:
            timed_out = isinstance(error, TimeoutError)
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            for pid in remaining_processes(self.workdir):  # children that left the group
                try:
                    os.kill(pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
            try:
                async with asyncio.timeout(15):
                    await process.wait()
            except TimeoutError:
                pass
            if not timed_out:
                raise
        finally:
            await proxy.close()
        # A child that left the process group (setsid) is still sandboxed, but must
        # not keep changing the scratch directory while the host imports from it.
        survivors = remaining_processes(self.workdir)
        for pid in survivors:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        elapsed = time.monotonic() - started
        stdout, stderr = out_path.read_bytes(), err_path.read_bytes()
        record = {'pass': index, 'exit_code': process.returncode, 'timed_out': timed_out,
                  'elapsed_s': round(elapsed, 1), 'killed_survivors': len(survivors),
                  'proxy_refused': proxy.refused[:20], 'proxy_requests': dict(proxy.requests),
                  'thinking': self.thinking, 'stdout_bytes': len(stdout), 'stderr_bytes': len(stderr),
                  'stdout_tail': stdout[-OUTPUT_TAIL_BYTES:].decode('utf-8', 'replace'),
                  'stderr_tail': stderr[-4096:].decode('utf-8', 'replace')}
        return record

    async def run(self):
        try:
            self.prepare_support()
            self.seed_workdir()
            prompt = self.task()
            for index in range(1, self.max_passes + 1):
                self.progress_event('generation', round=index)
                await self.phase('Progetto: l\'agente scrive e verifica il codice.')
                record = await self.run_agent(prompt, index)
                record['import'] = self.import_sources()
                self.passes.append(record)
                self.history.append({'step': index, 'phase': 'agent', **{k: v for k, v in record.items()
                                     if k not in ('stdout_tail', 'stderr_tail')}})
                result, final = await self.finish('External agent pass completed.', index)
                if final is not None:
                    return {**final, **self.summary_fields()}
                prompt = ('The host verified your project and it did not pass. Host result:\n'
                          + json.dumps(result, ensure_ascii=False, indent=1)
                          + '\n\nFix the source in this directory so that it passes, keeping the original '
                            'request:\n\n' + self.task())
            return {'ok': False, 'reason': 'agent_pass_limit', 'history': self.history,
                    'review_status': self.review_status, 'model_review': self.review_report,
                    **self.summary_fields()}
        except asyncio.CancelledError:
            self.cancel.set()
            raise
        except (TimeoutError, OSError, ValueError) as error:
            reason = str(error) or 'developer_deadline'
            self.history.append({'phase': 'failure', 'ok': False, 'reason': reason})
            return {'ok': False, 'reason': reason, 'history': self.history,
                    'review_status': self.review_status, 'model_review': self.review_report,
                    **self.summary_fields()}

    def summary_fields(self):
        return {'actor': 'agent:' + self.agent, 'passes': len(self.passes),
                'finish_attempts': self.finish_attempts,
                'agent_seconds': round(sum(p['elapsed_s'] for p in self.passes), 1)}

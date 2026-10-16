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
Tests: python3 -I -B -m unittest discover -s tests -t . -v
Both must succeed with at least one test.'''

NODE_RULES = '''Runtime: Node.js, plain JavaScript, no npm packages. Tests use node:test in
*.test.js or *.test.mjs files.
Check: node --check <each .js/.mjs file>
Tests: node --test --test-isolation=none <the test files>
Both must succeed with at least one test.'''


def sandbox_profile(workdir, agent_home, readable, model_port=11434):
    """SBPL for the agent process and every command it runs. Later rules win."""
    home = str(Path.home())
    quote = lambda path: json.dumps(str(Path(path).resolve()))
    allowed_reads = ' '.join(f'(subpath {quote(p)})' for p in [workdir, agent_home, *readable])
    return f'''(version 1)
(allow default)
(deny network-outbound)
(allow network-outbound (remote ip "localhost:{model_port}"))
(allow network-outbound (remote unix-socket))
(deny file-write*)
(allow file-write* (subpath {quote(workdir)}) (subpath {quote(agent_home)})
       (subpath "/private/var/folders") (literal "/dev/null") (literal "/dev/tty")
       (literal "/dev/dtracehelper") (regex #"^/dev/fd/"))
(deny file-read* (subpath {json.dumps(home)}))
(allow file-read* {allowed_reads})
'''


def agent_command(name, binary, model, prompt, workdir, agent_home):
    """argv and environment for one headless agent pass; no shell interpolation."""
    agent_home = Path(agent_home)
    env = {'HOME': str(agent_home), 'TMPDIR': str(agent_home / 'tmp') + '/', 'LANG': 'en_US.UTF-8',
           'PATH': os.pathsep.join([str(Path(binary).parent), str(Path.home() / '.cargo/bin'),
                                    '/usr/local/bin', '/opt/homebrew/bin', '/usr/bin', '/bin', '/usr/sbin', '/sbin']),
           'NO_COLOR': '1', 'RUSTUP_HOME': str(Path.home() / '.rustup'), 'CARGO_HOME': str(Path.home() / '.cargo')}
    if name == 'codex':
        env['CODEX_HOME'] = str(agent_home / 'codex')
        argv = [binary, 'exec', '--oss', '--local-provider', 'ollama', '-m', model,
                '--dangerously-bypass-approvals-and-sandbox', '--skip-git-repo-check',
                '--json', '-C', str(workdir), prompt]
    elif name == 'opencode':
        config = agent_home / 'opencode.json'
        config.write_text(json.dumps({
            '$schema': 'https://opencode.ai/config.json', 'autoupdate': False, 'share': 'disabled',
            'permission': {'edit': 'allow', 'bash': 'allow', 'webfetch': 'deny'},
            'provider': {'ollama': {'npm': '@ai-sdk/openai-compatible', 'name': 'Ollama',
                                    'options': {'baseURL': 'http://127.0.0.1:11434/v1'},
                                    'models': {model: {'name': model}}}}}))
        env.update({'OPENCODE_CONFIG': str(config), 'OPENCODE_DISABLE_AUTOUPDATE': '1',
                    'OPENCODE_DISABLE_MODELS_FETCH': '1', 'OPENCODE_DISABLE_LSP_DOWNLOAD': '1'})
        argv = [binary, 'run', '--model', 'ollama/' + model, '--format', 'json', '--auto',
                '--dir', str(workdir), prompt]
    elif name == 'goose':
        env.update({'GOOSE_PROVIDER': 'ollama', 'GOOSE_MODEL': model, 'OLLAMA_HOST': 'http://127.0.0.1:11434',
                    'GOOSE_MODE': 'auto', 'GOOSE_DISABLE_KEYRING': '1', 'GOOSE_TELEMETRY_ENABLED': 'false'})
        argv = [binary, 'run', '--no-session', '--with-builtin', 'developer', '--provider', 'ollama',
                '--model', model, '--output-format', 'json', '-t', prompt]
    else:
        raise ValueError('unknown_agent')
    return argv, env


class ExternalAgentJob(ToolLoopJob):
    """The external agent produces source; the inherited host steps certify it."""

    def __init__(self, workspace, contract, model, agent, binary, workdir, agent_home, notify=None,
                 reviewer=generate_review, log_dir=None, readable=(), max_passes=MAX_PASSES):
        super().__init__(workspace, contract, model, notify=notify, reviewer=reviewer)
        self.agent, self.binary = agent, str(Path(binary).resolve())
        self.workdir, self.agent_home = Path(workdir), Path(agent_home)
        self.log_dir, self.readable, self.max_passes = log_dir, list(readable), max_passes
        self.passes = []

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
        argv, env = agent_command(self.agent, self.binary, self.model, prompt, self.workdir, self.agent_home)
        profile = self.agent_home / 'sandbox.sb'
        readable = [Path(self.binary).parent, Path.home() / '.rustup', Path.home() / '.cargo',
                    *self.readable]
        profile.write_text(sandbox_profile(self.workdir, self.agent_home, readable))
        started = time.monotonic()
        process = await asyncio.create_subprocess_exec(
            '/usr/bin/sandbox-exec', '-f', str(profile), *argv, cwd=self.workdir, env=env,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            start_new_session=True)
        timed_out = False
        try:
            async with asyncio.timeout(timeout):
                stdout, stderr = await process.communicate()
        except (TimeoutError, asyncio.CancelledError) as error:
            timed_out = isinstance(error, TimeoutError)
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            stdout, stderr = await process.communicate()
            if not timed_out:
                raise
        elapsed = time.monotonic() - started
        if self.log_dir:
            for stream, data in (('stdout', stdout), ('stderr', stderr)):
                target = Path(self.log_dir) / f'agent-pass-{index}.{stream}'
                target.write_bytes(data)
                target.chmod(0o600)
        record = {'pass': index, 'exit_code': process.returncode, 'timed_out': timed_out,
                  'elapsed_s': round(elapsed, 1), 'stdout_bytes': len(stdout), 'stderr_bytes': len(stderr),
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

"""Docker execution backend for Arc's project commands (2026-10-26, founder). Off by default.

Beside the macOS sandbox (developer_workspace.run_command / run_shell): one command in a fresh
Linux container from the locally built toolchain image, pinned by image ID, never pulled
(--pull never). The project is mounted read-only at /work and only build/ is writable, as in the
sandbox; no network, no capabilities, CPU, memory and process limits. The result has the shape of
the sandbox's run_command plus backend: docker.

Selection: developer-settings.json {"docker": {"enabled": true, "image": "sha256:<id>",
"runtimes": ["python", "node"]}}. A job uses Docker when enabled and its contract asks for Linux
(needs_linux) or its runtime is listed; FORCE (bench --docker) stands for enabled. A tag is not a
pin: without an image ID, or without the docker CLI, the sandbox runs everything as before.
build/app, a program the host's rust_build compiled for macOS, always stays in the sandbox.

One-time setup (network allowed only then): scripts/setup-docker-toolchain.sh.
"""
import asyncio
import json
import os
import re
import shutil
import uuid
from pathlib import Path

import developer_settings

FORCE = False
DEFAULT_RUNTIMES = ('python', 'node')
IMAGE_NAME = 'earendel-toolchain'
LIMITS = {'cpus': '4', 'memory': '4g', 'pids': '512', 'tmp': '256m'}
MAX_OUTPUT_BYTES = 32768   # as the sandbox (developer_workspace.MAX_OUTPUT_BYTES)
_IMAGE_ID = re.compile(r'sha256:[0-9a-f]{64}')
_CLI_PLACES = ('/usr/local/bin/docker', '/opt/homebrew/bin/docker',
               '/Applications/Docker.app/Contents/Resources/bin/docker')
SHELL_ARGV = ['/bin/sh', '-c']


def settings():
    try:
        value = json.loads(developer_settings.path().read_text())
    except (OSError, ValueError):
        return {}
    docker = value.get('docker') if isinstance(value, dict) else None
    return docker if isinstance(docker, dict) else {}


def docker_cli():
    # The app's bundled Python has a short PATH: look in Docker Desktop's usual places too.
    found = shutil.which('docker')
    if found:
        return found
    return next((place for place in _CLI_PLACES if os.access(place, os.X_OK)), None)


def backend_for(contract):
    # scripts/check.sh sets EARENDEL_DOCKER_OFF: no test may follow the founder's real setting.
    if os.environ.get('EARENDEL_DOCKER_OFF') and not FORCE:
        return None
    chosen = settings()
    if not (FORCE or chosen.get('enabled') is True):
        return None
    image = chosen.get('image')
    if not isinstance(image, str) or not _IMAGE_ID.fullmatch(image):
        return None
    runtimes = chosen.get('runtimes', DEFAULT_RUNTIMES)
    if not (contract.get('needs_linux') is True or contract.get('runtime') in runtimes):
        return None
    cli = docker_cli()
    return DockerBackend(image, cli) if cli else None


def _cap(data):
    text = data.decode('utf-8', errors='replace')
    if len(text.encode()) <= MAX_OUTPUT_BYTES:
        return text
    half = (MAX_OUTPUT_BYTES - 128) // 2
    raw = text.encode()
    head = raw[:half].decode('utf-8', errors='ignore')
    tail = raw[-half:].decode('utf-8', errors='ignore')
    return f'{head}\n[{len(raw) - 2 * half} bytes omitted]\n{tail}'


class DockerBackend:
    def __init__(self, image, cli, limits=None):
        self.image, self.cli, self.limits = image, cli, {**LIMITS, **(limits or {})}

    @staticmethod
    def takes(argv):
        """Everything except the host-built macOS program (build/app), which Linux cannot run."""
        if argv[:2] == SHELL_ARGV and len(argv) == 3:
            return 'build/app' not in argv[2]
        return bool(argv) and argv[0] != 'build/app'

    def command(self, argv):
        if argv[:2] == SHELL_ARGV:
            return list(argv)
        if argv[0] in ('python', 'python3'):
            return ['python3', '-B', *argv[1:]]
        return list(argv)

    def docker_argv(self, root, name, argv, interactive):
        hidden = [f'type=tmpfs,dst=/work/{part}' for part in ('.earendel', '.earendel-tmp') if (root / part).is_dir()]
        return ['run', '--rm', '--name', name, '--label', 'org.formray.earendel.run=1',
                '--pull', 'never', '--network', 'none', '--read-only',
                '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
                '--cpus', self.limits['cpus'], '--memory', self.limits['memory'],
                '--memory-swap', self.limits['memory'], '--pids-limit', self.limits['pids'],
                '--tmpfs', f'/tmp:rw,size={self.limits["tmp"]}',
                '--user', f'{os.getuid()}:{os.getgid()}', '-e', 'HOME=/tmp',
                '--mount', f'type=bind,src={root},dst=/work,readonly',
                '--mount', f'type=bind,src={root / "build"},dst=/work/build',
                *[item for mount in hidden for item in ('--mount', mount)],
                '-w', '/work', *(['-i'] if interactive else []), self.image, *self.command(argv)]

    async def run(self, workspace, argv, *, cancel_event=None, timeout=120, stdin=None):
        base = {'ok': False, 'exit_code': None, 'stdout': '', 'stderr': '', 'timed_out': False,
                'cancelled': False, 'artifacts': [], 'backend': 'docker'}
        root = Path(workspace.root)
        build = root / 'build'
        if build.is_symlink() or (build.exists() and not build.is_dir()):
            return {**base, 'reason': 'unsafe_path'}
        build.mkdir(exist_ok=True)
        lock = getattr(workspace, '_lock', None)
        if lock is not None:
            with lock:
                # The sandbox's own gate (Workspace.run_command): no other run and no live API session.
                if getattr(workspace, '_running', False) or getattr(workspace, '_api_sessions', None):
                    return {**base, 'reason': 'workspace_busy'}
                workspace._running = True
        try:
            before = {row['path']: row['sha256'] for row in workspace.list_files()}
            result = await self._run(root, argv, base, cancel_event, timeout, stdin)
        finally:
            if lock is not None:
                with lock:
                    workspace._running = False
        try:
            if {row['path']: row['sha256'] for row in workspace.list_files()} != before:
                if hasattr(workspace, '_invalidate_artifacts'):
                    workspace._invalidate_artifacts()
                return {**result, 'ok': False, 'reason': 'sources_changed', 'artifacts': []}
            artifacts = workspace.artifacts() if hasattr(workspace, 'artifacts') else []
        except ValueError as error:  # WorkspaceError: e.g. a link the program left in build/
            return {**result, 'ok': False, 'reason': str(error) or 'workspace_error', 'artifacts': []}
        return {**result, 'artifacts': artifacts}

    async def _run(self, root, argv, base, cancel_event, timeout, stdin):
        name = 'earendel-run-' + uuid.uuid4().hex[:12]
        process = await asyncio.create_subprocess_exec(
            self.cli, *self.docker_argv(root, name, argv, stdin is not None),
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        talk = asyncio.create_task(process.communicate(stdin))
        waiters = {talk}
        cancelled = asyncio.create_task(cancel_event.wait()) if cancel_event is not None else None
        if cancelled:
            waiters.add(cancelled)
        done, _ = await asyncio.wait(waiters, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        if talk not in done:
            await self._kill(name, process)
            stdout, stderr = await talk
            if cancelled:
                cancelled.cancel()
            stopped = cancelled is not None and cancelled in done
            return {**base, 'stdout': _cap(stdout), 'stderr': _cap(stderr), 'cancelled': stopped,
                    'timed_out': not stopped, **({} if stopped else {'reason': 'timeout'})}
        if cancelled:
            cancelled.cancel()
        stdout, stderr = talk.result()
        code = process.returncode
        result = {**base, 'ok': code == 0, 'exit_code': code, 'stdout': _cap(stdout), 'stderr': _cap(stderr)}
        error = result['stderr']
        if code == 125 and 'Unable to find image' in error:
            return {**result, 'reason': 'docker_image_missing'}
        if code == 125 and ('Cannot connect to the Docker daemon' in error or 'docker daemon' in error.lower()):
            return {**result, 'reason': 'docker_unavailable'}
        if code == 125:
            return {**result, 'reason': 'docker_failed'}
        if code == 127:
            return {**result, 'reason': 'command_not_found'}
        return result

    async def _kill(self, name, process):
        try:
            killer = await asyncio.create_subprocess_exec(self.cli, 'kill', name, stdout=asyncio.subprocess.DEVNULL,
                                                          stderr=asyncio.subprocess.DEVNULL)
            await asyncio.wait_for(killer.wait(), 20)
        except (OSError, TimeoutError):
            pass
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass

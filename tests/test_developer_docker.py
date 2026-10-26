"""Docker backend for Arc's project commands: a fake docker CLI records every call; one real run
when Docker and the toolchain image are installed (scripts/setup-docker-toolchain.sh)."""
import asyncio
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import developer_docker as docker
from developer_workspace import Workspace

IMAGE = 'sha256:' + 'a' * 64
FAKE = textwrap.dedent('''\
    #!{python}
    import json, os, sys, time
    with open(os.environ['FAKE_DOCKER_LOG'], 'a') as log:
        log.write(json.dumps(sys.argv[1:]) + '\\n')
    mode = os.environ.get('FAKE_DOCKER_MODE', 'ok')
    if sys.argv[1] != 'run':
        sys.exit(0)
    if mode == 'ok':
        print('hello from linux'); print('warn', file=sys.stderr); sys.exit(0)
    if mode == 'echo':
        sys.stdout.write(sys.stdin.read()); sys.exit(3)
    if mode == 'flood':
        sys.stdout.write('x' * 200000); sys.exit(0)
    if mode == 'sleep':
        time.sleep(30)
    if mode == 'missing':
        print("Unable to find image 'x' locally", file=sys.stderr); sys.exit(125)
    if mode == 'daemon':
        print('Cannot connect to the Docker daemon at unix:///var/run/docker.sock', file=sys.stderr); sys.exit(125)
    if mode == 'notfound':
        print('sh: 1: gcc: not found', file=sys.stderr); sys.exit(127)
''')


class FakeWorkspace:
    def __init__(self, root):
        self.root = Path(root)
        self.files = {'main.py': 'print(1)\n'}
        for name, text in self.files.items():
            (self.root / name).write_text(text)

    def list_files(self):
        return [{'path': p, 'sha256': (self.root / p).read_text()} for p in sorted(self.files)]

    def artifacts(self):
        return ['build/out.txt'] if (self.root / 'build' / 'out.txt').exists() else []


class FakeCliTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='earendel-docker-test-'))
        self.cli = self.tmp / 'docker'
        self.cli.write_text(FAKE.format(python=sys.executable))
        self.cli.chmod(self.cli.stat().st_mode | stat.S_IEXEC)
        self.log = self.tmp / 'calls.jsonl'
        self.project = self.tmp / 'project'
        self.project.mkdir()
        self.workspace = FakeWorkspace(self.project)
        self.backend = docker.DockerBackend(IMAGE, str(self.cli))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    async def go(self, argv, mode='ok', **options):
        with patch.dict(os.environ, {'FAKE_DOCKER_LOG': str(self.log), 'FAKE_DOCKER_MODE': mode}):
            return await self.backend.run(self.workspace, argv, **options)

    async def test_container_is_offline_limited_pinned_and_sees_only_the_project(self):
        result = await self.go(['/bin/sh', '-c', 'python3 main.py | head'])
        self.assertEqual({k: result[k] for k in ('ok', 'exit_code', 'stdout', 'stderr', 'timed_out', 'cancelled')},
                         {'ok': True, 'exit_code': 0, 'stdout': 'hello from linux\n', 'stderr': 'warn\n',
                          'timed_out': False, 'cancelled': False})
        self.assertEqual((result['backend'], result['artifacts']), ('docker', []))
        run = self.calls()[0]
        self.assertEqual(run[0], 'run')
        for flag in (['--network', 'none'], ['--pull', 'never'], ['--cap-drop', 'ALL'],
                     ['--security-opt', 'no-new-privileges'], ['--memory', docker.LIMITS['memory']],
                     ['--cpus', docker.LIMITS['cpus']], ['--pids-limit', docker.LIMITS['pids']], ['-w', '/work']):
            self.assertIn(flag, [run[i:i + len(flag)] for i in range(len(run))], flag)
        self.assertIn('--rm', run)
        self.assertIn('--read-only', run)
        mounts = [run[i + 1] for i, a in enumerate(run) if a == '--mount']
        self.assertIn(f'type=bind,src={self.project},dst=/work,readonly', mounts)
        self.assertIn(f'type=bind,src={self.project / "build"},dst=/work/build', mounts)
        self.assertTrue((self.project / 'build').is_dir())
        # The pinned image by ID, then the command; nothing names a registry.
        self.assertEqual(run[-4:], [IMAGE, '/bin/sh', '-c', 'python3 main.py | head'])
        self.assertEqual(run[run.index('--user') + 1], f'{os.getuid()}:{os.getgid()}')

    async def test_direct_program_and_stdin(self):
        result = await self.go(['python', 'main.py', 'data.csv'], mode='echo', stdin=b'a,b\n')
        self.assertEqual((result['ok'], result['exit_code'], result['stdout']), (False, 3, 'a,b\n'))
        self.assertEqual(self.calls()[0][-5:], [IMAGE, 'python3', '-B', 'main.py', 'data.csv'])
        self.assertIn('-i', self.calls()[0])

    async def test_output_is_capped(self):
        result = await self.go(['/bin/sh', '-c', 'yes'], mode='flood')
        self.assertLessEqual(len(result['stdout'].encode()), docker.MAX_OUTPUT_BYTES)
        self.assertIn('bytes omitted', result['stdout'])

    async def test_timeout_kills_the_named_container(self):
        result = await self.go(['/bin/sh', '-c', 'sleep 60'], mode='sleep', timeout=1)
        self.assertEqual((result['ok'], result['timed_out'], result.get('reason')), (False, True, 'timeout'))
        calls = self.calls()
        name = calls[0][calls[0].index('--name') + 1]
        self.assertTrue(name.startswith('earendel-run-'))
        self.assertIn(['kill', name], calls)

    async def test_cancel_kills_the_container(self):
        event = asyncio.Event()
        task = asyncio.create_task(self.go(['/bin/sh', '-c', 'sleep 60'], mode='sleep', cancel_event=event))
        await asyncio.sleep(0.5)
        event.set()
        result = await asyncio.wait_for(task, 10)
        self.assertTrue(result['cancelled'])
        self.assertEqual(self.calls()[-1][0], 'kill')

    async def test_docker_failures_have_their_own_reasons(self):
        self.assertEqual((await self.go(['/bin/sh', '-c', 'x'], mode='missing'))['reason'], 'docker_image_missing')
        self.assertEqual((await self.go(['/bin/sh', '-c', 'x'], mode='daemon'))['reason'], 'docker_unavailable')
        self.assertEqual((await self.go(['/bin/sh', '-c', 'gcc'], mode='notfound'))['reason'], 'command_not_found')

    async def test_host_built_program_stays_on_the_host(self):
        self.assertFalse(self.backend.takes(['build/app', '--count', '3']))
        self.assertFalse(self.backend.takes(['/bin/sh', '-c', 'build/app < in.txt | head']))
        self.assertTrue(self.backend.takes(['/bin/sh', '-c', 'python3 main.py | head']))
        self.assertTrue(self.backend.takes(['node', 'server.js']))

    async def test_busy_workspace_is_refused_like_the_sandbox(self):
        import threading
        self.workspace._lock, self.workspace._running, self.workspace._api_sessions = threading.RLock(), False, {'s': 1}
        self.assertEqual((await self.go(['/bin/sh', '-c', 'ls']))['reason'], 'workspace_busy')
        self.workspace._api_sessions = {}
        self.assertTrue((await self.go(['/bin/sh', '-c', 'ls']))['ok'])
        self.assertFalse(self.workspace._running)

    async def test_a_symlinked_build_directory_is_refused(self):
        (self.project / 'build').symlink_to(self.tmp)
        result = await self.go(['/bin/sh', '-c', 'ls'])
        self.assertEqual(result['reason'], 'unsafe_path')
        self.assertEqual(self.calls(), [])


class SelectionTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop('EARENDEL_DOCKER_OFF', None)

    def test_the_test_switch_turns_the_setting_off(self):
        os.environ['EARENDEL_DOCKER_OFF'] = '1'
        with self.settings({'enabled': True, 'image': IMAGE}), patch.object(docker, 'docker_cli', return_value='/x'):
            self.assertIsNone(docker.backend_for({'runtime': 'python'}))

    def settings(self, value):
        return patch.object(docker, 'settings', return_value=value)

    def test_off_by_default(self):
        with self.settings({}), patch.object(docker, 'docker_cli', return_value='/usr/local/bin/docker'):
            self.assertIsNone(docker.backend_for({'runtime': 'python'}))

    def test_enabled_selects_listed_runtimes_and_linux_requests(self):
        enabled = {'enabled': True, 'image': IMAGE}
        with self.settings(enabled), patch.object(docker, 'docker_cli', return_value='/usr/local/bin/docker'):
            self.assertEqual(docker.backend_for({'runtime': 'python'}).image, IMAGE)
            self.assertIsNone(docker.backend_for({'runtime': 'rust'}))
            self.assertIsNotNone(docker.backend_for({'runtime': 'rust', 'needs_linux': True}))
        with self.settings({**enabled, 'runtimes': ['rust']}), \
                patch.object(docker, 'docker_cli', return_value='/usr/local/bin/docker'):
            self.assertIsNone(docker.backend_for({'runtime': 'python'}))

    def test_force_enables_but_never_without_a_pinned_image_or_cli(self):
        with patch.object(docker, 'FORCE', True), patch.object(docker, 'docker_cli', return_value='/x/docker'):
            with self.settings({}):
                self.assertIsNone(docker.backend_for({'runtime': 'python'}))
            with self.settings({'image': 'earendel-toolchain:latest'}):
                self.assertIsNone(docker.backend_for({'runtime': 'python'}))  # a tag is not a pin
            with self.settings({'image': IMAGE}):
                self.assertIsNotNone(docker.backend_for({'runtime': 'python'}))
        with patch.object(docker, 'FORCE', True), self.settings({'image': IMAGE}), \
                patch.object(docker, 'docker_cli', return_value=None):
            self.assertIsNone(docker.backend_for({'runtime': 'python'}))

    def test_settings_read_the_shared_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'developer-settings.json'
            with patch.object(docker.developer_settings, 'path', return_value=path):
                self.assertEqual(docker.settings(), {})
                path.write_text(json.dumps({'engine': 'tools', 'docker': {'enabled': True, 'image': IMAGE}}))
                self.assertEqual(docker.settings(), {'enabled': True, 'image': IMAGE})
                path.write_text('{damaged')
                self.assertEqual(docker.settings(), {})


class JobRoutingTests(unittest.IsolatedAsyncioTestCase):
    """The tool loop sends project commands to the backend the job selected, build/app to the sandbox."""

    async def test_commands_go_to_the_selected_backend(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from test_developer_tools import MemoryWorkspace, Scripted, call, contract, turn
        from developer_tools import ToolLoopJob

        class Workspace_(MemoryWorkspace):
            async def run_command(self, argv, **options):
                self.runs.append(('sandbox', argv[0]))
                return {'ok': True, 'exit_code': 0, 'stdout': '', 'stderr': '', 'artifacts': []}

        class Backend:
            calls = []

            def takes(self, argv):
                return docker.DockerBackend.takes(argv)

            async def run(self, workspace, argv, **options):
                self.calls.append(argv)
                return {'ok': True, 'exit_code': 0, 'stdout': 'Linux\n', 'stderr': '', 'timed_out': False,
                        'cancelled': False, 'artifacts': [], 'backend': 'docker'}
        workspace = Workspace_()
        workspace.files['main.py'] = 'print(1)'
        chat = Scripted([turn(call('run_command', command='python3 main.py | head')),
                         turn(call('run_command', command='build/app --count 3'))] + [turn()] * 3)
        with patch.object(docker, 'backend_for', return_value=Backend()) as chooser:
            job = ToolLoopJob(workspace, contract(runtime='python'), 'fixture-model', chat=chat)
            await job.run()
        chooser.assert_called_once()
        self.assertEqual(Backend.calls, [['/bin/sh', '-c', 'python3 main.py | head']])
        self.assertIn(('sandbox', 'build/app'), workspace.runs)
        self.assertIn('docker', [row.get('backend') for row in job.history if row.get('phase') == 'command'])


def _remove_soon(folder):
    import time
    for _ in range(20):
        try:
            shutil.rmtree(folder)
            return
        except FileNotFoundError:
            return
        except PermissionError:
            time.sleep(0.5)
    shutil.rmtree(folder)


def _installed_image():
    # By its tag, never from the founder's settings file (LEARNINGS 2026-10-18).
    cli = docker.docker_cli()
    if not cli:
        return None, None
    try:
        probe = subprocess.run([cli, 'image', 'inspect', '--format', '{{.Id}}', docker.IMAGE_NAME + ':1'],
                               capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None, None
    image = probe.stdout.strip()
    return (cli, image) if probe.returncode == 0 and image.startswith('sha256:') else (None, None)


class RealDockerTest(unittest.IsolatedAsyncioTestCase):
    async def test_linux_offline_read_only_sources_writable_build(self):
        cli, image = _installed_image()
        if not cli:
            self.skipTest('Docker or the earendel-toolchain image is not installed (scripts/setup-docker-toolchain.sh)')
        folder = tempfile.mkdtemp(prefix='earendel-docker-real-')
        # Docker Desktop releases a bind mount's source shortly after --rm: removing build/ at once
        # can fail with EACCES (2026-10-26), so the cleanup retries.
        self.addCleanup(_remove_soon, folder)
        workspace = Workspace(Path(folder))
        workspace.write_file('probe.py', textwrap.dedent('''\
            import platform, socket, sys
            print(platform.system())
            try:
                socket.create_connection(('1.1.1.1', 53), timeout=3); print('network')
            except OSError:
                print('no network')
            try:
                open('probe.py', 'a').write('#'); print('source writable')
            except OSError:
                print('source read-only')
            open('build/out.txt', 'w').write('ok')
        '''))
        result = await docker.DockerBackend(image, cli).run(workspace, ['python3', 'probe.py'], timeout=120)
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['stdout'].split('\n')[:3], ['Linux', 'no network', 'source read-only'])
        self.assertEqual((Path(folder) / 'build' / 'out.txt').read_text(), 'ok')


if __name__ == '__main__':
    unittest.main()

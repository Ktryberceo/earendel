"""Differential tests of earendel-sandbox's `_execute`, `_probe` and `_sweep` port against
scripts/developer_workspace.py, with the real /usr/bin/sandbox-exec.

The same program runs through Python's `Workspace._execute` and through the Rust driver
(`sandbox_diff`, op `execute`) on the same workspace root, each side with its own private
directory and its own policy text for it (`_policy`, proven identical by differential.py).
Compared exactly: ok, exit_code, timed_out, cancelled, reason and the captured stdout/stderr
text. Cases: exit codes and signals; output sizes around every cut; random bytes (multi-byte
UTF-8, invalid and truncated sequences) at the head/tail cuts, fed through stdin; a child that
daemonizes and keeps the pipes (with and without the sweep); timeout; cancellation; a bounded
fork storm; network, file-write and fork attempts; rlimits, session, environment and the
descriptors the child holds; the probe program and verdict; the sweep's identification of
leftovers; and the per-command host overhead (Rust vs Python, n runs, min and median).

Usage (from the worktree root):

    cd host && CARGO_TARGET_DIR=<dir> cargo build --release -p earendel-sandbox --example sandbox_diff
    python3 tests/rust_port/sandbox/exec_differential.py --driver <dir>/release/examples/sandbox_diff

Exit 1 on any difference; each is printed with its case.
"""
import argparse
import ast
import asyncio
import json
import os
from pathlib import Path
import platform
import random
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'scripts'))
from developer_workspace import Workspace, MAX_OUTPUT_BYTES, SHELL_COMMAND  # noqa: E402

TOOL_NAMES = ('python', 'rustc', 'cargo', 'node', 'sandbox-exec', 'clang', 'ffmpeg', 'ffprobe')


class Driver:
    def __init__(self, path):
        self._proc = subprocess.Popen([path], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                      encoding='utf-8', bufsize=1)

    def call(self, request):
        self._proc.stdin.write(json.dumps(request, ensure_ascii=True) + '\n')
        self._proc.stdin.flush()
        return json.loads(self._proc.stdout.readline())

    def close(self):
        self._proc.stdin.close()
        self._proc.wait(10)


class Harness:
    def __init__(self, driver):
        self.driver = driver
        self.temp = tempfile.TemporaryDirectory(prefix='earendel-exec-diff-')
        self.ws = Workspace(Path(self.temp.name).resolve() / 'project')
        self.loop = asyncio.new_event_loop()
        self.failures = []
        self.cases = 0

    def close(self):
        self.loop.close()
        self.temp.cleanup()

    def sandbox(self, ws=None):
        ws = ws or self.ws
        return {'root': str(ws.root), 'tools': {name: ws._tools[name] for name in TOOL_NAMES},
                'lease_ports': [], 'sdk': ws._sdk, 'arm64': platform.machine() == 'arm64'}

    def private(self):
        path = self.ws.root / '.earendel-tmp' / uuid.uuid4().hex
        path.mkdir()
        return path

    async def _python(self, argv, options, timeout, sweep, stdin, file_limit, cancel_after, path, cwd,
                      inherit_listener, shell_programs):
        private = self.private()
        if shell_programs is not None:
            policy = self.ws._shell_policy(private, frozenset(shell_programs), ())
        else:
            policy = self.ws._policy(private, **options)
        event = asyncio.Event() if cancel_after is not None else None
        if event is not None:
            self.loop.call_later(cancel_after, event.set)
        kwargs = {'sweep': sweep, 'stdin': stdin, 'path': path, 'cwd': cwd}
        if file_limit is not None:
            kwargs['file_limit'] = file_limit
        listener = passed = high = None
        if inherit_listener:
            listener = socket.socket()
            listener.bind(('127.0.0.1', 0))
            listener.listen()
            passed = os.dup2(listener.fileno(), 100, inheritable=False)
            high = os.dup2(listener.fileno(), 400, inheritable=False)
            kwargs['_inherited_fds'] = (passed,)
        try:
            return await self.ws._execute(argv, policy, private, timeout, event, **kwargs)
        finally:
            for fd in (passed, high):
                if fd is not None:
                    os.close(fd)
            if listener is not None:
                listener.close()

    def run(self, label, argv, options=None, timeout=30, sweep=False, stdin=None, file_limit=None,
            cancel_after=None, path=None, cwd=None, inherit_listener=False, shell_programs=None, normalize=None):
        options = options or {}
        python = self.loop.run_until_complete(self._python(argv, options, timeout, sweep, stdin, file_limit,
                                                           cancel_after, path, cwd, inherit_listener, shell_programs))
        rust_private = self.private()
        request = {'op': 'execute', 'sandbox': self.sandbox(), 'private': str(rust_private), 'argv': argv,
                   'options': options, 'timeout': timeout,
                   'sweep': sorted(sweep) if isinstance(sweep, frozenset) else sweep,
                   'cancel_after': cancel_after, 'path': path, 'cwd': str(cwd) if cwd else None,
                   'inherit_listener': inherit_listener}
        if shell_programs is not None:
            request['shell_programs'] = sorted(shell_programs)
        if stdin is not None:
            request['stdin_hex'] = stdin.hex()
        if file_limit is not None:
            request['file_limit'] = file_limit
        answer = self.driver.call(request)
        rust = answer.get('ok', answer)
        if normalize:
            python, rust = normalize(python), normalize(rust)
        self.cases += 1
        if python != rust:
            self.failures.append((label, python, rust))
        return python, rust

    def check(self, label, condition, detail=''):
        self.cases += 1
        if not condition:
            self.failures.append((label, detail, ''))


def py(ws, code):
    return [ws._tools['python'], '-I', '-B', '-c', code]


def random_payload(rng, length):
    pieces = [b'a', b'\n', 'é'.encode(), '€'.encode(), '𝄞'.encode(), b'\xff', b'\x80', b'\xe2\x82', b'\xf0\x9d\x84',
              b'\xc3', b'\xed\xa0\x80', b'\xf4\x90\x80\x80', b'\xc0\xaf', b'\x00']
    out = bytearray()
    while len(out) < length:
        out += rng.choice(pieces) if rng.random() < .6 else bytes([rng.randrange(256)])
    return bytes(out[:length])


def survivors(marker):
    listing = subprocess.run(['/bin/ps', '-axo', 'pid,command'], capture_output=True, text=True).stdout
    return [line for line in listing.splitlines() if marker in line and '/bin/ps' not in line]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--driver', required=True)
    parser.add_argument('--random', type=int, default=150)
    parser.add_argument('--bench', type=int, default=30)
    parser.add_argument('--seed', type=int, default=20261025)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    driver = Driver(args.driver)
    h = Harness(driver)
    ws = h.ws
    children = {'children': True}
    build = {'children': True, 'writes': 'build'}
    try:
        # Exit codes and signals.
        for code in ('print("hi")', 'raise SystemExit(3)', 'import os,signal; os.kill(os.getpid(), signal.SIGTERM)',
                     'import sys; sys.stderr.write("err\\n"); sys.exit(1)', 'import os; os._exit(255)'):
            h.run('exit ' + code, py(ws, code))
        # Output sizes around every cut, both streams.
        for n in (0, 1, 100, 16383, 16384, 16385, 32767, 32768, 32769, 40000, 65536, 200000, 1000000):
            h.run(f'size {n}', py(ws, f'import sys; sys.stdout.write("x"*{n}); sys.stderr.write("é"*{n // 2})'))
        h.run('bounded', py(ws, 'import sys\nprint("x"*200000,flush=True)\nsys.stdout.buffer.write(b"\\xff"*100000)'))
        # Random bytes at the cuts, through stdin.
        echo = py(ws, 'import sys; d=sys.stdin.buffer.read(); sys.stdout.buffer.write(d); sys.stderr.buffer.write(d[::-1])')
        for index in range(args.random):
            length = rng.choice([rng.randrange(0, 200), rng.randrange(16000, 17000), rng.randrange(32000, 33500),
                                 rng.randrange(33500, 70000), rng.randrange(70000, 400000)])
            h.run(f'random {index} ({length} bytes)', echo, stdin=random_payload(rng, length))
        h.run('stdin empty', echo, stdin=b'')
        h.run('stdin closed by child', py(ws, 'import os; os.close(0); print("closed")'), stdin=b'x' * 2000000)
        # A child that daemonizes and keeps the pipes.
        marker = 'earendel-diff-daemon-' + uuid.uuid4().hex[:8]
        daemon = py(ws, 'import subprocess,sys\nprint("parent done",flush=True)\n'
                        f'subprocess.Popen([sys.executable,"-I","-B","-c","import time;print(1,flush=True);time.sleep(30) # {marker}"],start_new_session=True)\n'
                        'import time; time.sleep(.5)')  # the daemon prints before the parent ends (timing, not semantics)
        started = time.monotonic()
        h.run('daemon swept', daemon, children, timeout=20, sweep=True)
        h.check('daemon swept fast', time.monotonic() - started < 10)
        time.sleep(.5)
        h.check('daemon swept leaves no survivor', survivors(marker) == [], survivors(marker))
        python, rust = h.run('daemon held without sweep', daemon, children, timeout=20)
        # D10 M1 (STATE.md): Rust sweeps the run's own sandboxed leftovers (its policy marker) on
        # every exit, so the daemon no longer holds the pipes. Stricter than Python, compared as such.
        if (python.get('reason') == 'output_held_by_child' and rust.get('ok') is True
                and rust.get('stdout') == 'parent done\n1\n' and h.failures and h.failures[-1][0] == 'daemon held without sweep'):
            h.failures.pop()
            print('daemon held without sweep: D10 M1, python held, rust swept its own leftover')
        ws._sweep()
        time.sleep(.5)
        h.check('held daemons swept afterwards', survivors(marker) == [], survivors(marker))
        # Timeout and cancellation.
        h.run('timeout', py(ws, 'import time; print("started",flush=True); time.sleep(60)'), timeout=.5)
        h.run('cancel', py(ws, 'import time; time.sleep(60)'), timeout=15, cancel_after=.3)
        # A bounded fork storm (no RLIMIT_NPROC: only the group kill and the timeout bound it).
        marker = 'earendel-diff-storm-' + uuid.uuid4().hex[:8]
        storm = py(ws, 'import os,time\nn=0\nfor _ in range(100):\n try: pid=os.fork()\n except OSError: break\n'
                       ' if pid==0:\n  time.sleep(60)\n  os._exit(0)\n n+=1\n'
                       f'print("forked",n,flush=True)\ntime.sleep(60) # {marker}')
        h.run('fork storm', storm, children, timeout=2)
        time.sleep(.5)
        h.check('fork storm leaves no survivor', survivors(marker) == [], survivors(marker))
        h.run('fork denied', py(ws, 'import os\ntry: os.fork()\nexcept OSError as e: print("denied", e.errno)'))
        # Network and file-write attempts.
        h.run('network', py(ws, 'import socket;s=socket.socket();s.settimeout(2);s.connect(("1.1.1.1",443))'), build)
        outside = Path(h.temp.name).resolve() / 'canary.txt'
        outside.write_text('owned')
        for label, target in (('outside', str(outside)), ('root', 'clip.mp4'), ('internal', '.earendel/x'), ('build', 'build/ok.txt')):
            h.run('write ' + label, py(ws, f'open({target!r},"w").write("bad"); print("written")'), build)
        h.check('outside canary intact', outside.read_text() == 'owned')
        h.run('read outside', py(ws, f'print(open({str(outside)!r}).read())'), build)
        # Limits, session, environment (private paths normalized), descriptors.
        report = py(ws, 'import os,resource,json\nR=resource\ndef ok(fd):\n try: os.fstat(fd); return True\n except OSError: return False\n'
                        'print(json.dumps({"limits":[R.getrlimit(r) for r in (R.RLIMIT_CORE,R.RLIMIT_FSIZE,R.RLIMIT_NOFILE,R.RLIMIT_CPU)],'
                        '"session":os.getsid(0)==os.getpid(),"group":os.getpgid(0)==os.getpid(),"cwd":os.getcwd(),'
                        '"env":[[k,v] for k,v in os.environ.items() if not k.startswith("__CF")],"fds":[fd for fd in range(1024) if ok(fd)]}))')
        def private_free(result):
            result = dict(result)
            for key in ('stdout', 'stderr'):
                result[key] = __import__('re').sub(r'/\.earendel-tmp/[0-9a-f]{32}', '/.earendel-tmp/<private>', result[key])
            return result
        for timeout, file_limit in ((7.2, 12345), (.3, None), (600, 1024 * 1024 * 1024)):
            h.run(f'report timeout={timeout} file_limit={file_limit}', report, timeout=timeout, file_limit=file_limit,
                  inherit_listener=True, normalize=private_free)
        build_dir = ws.root / 'build' / 'sub'
        build_dir.mkdir(exist_ok=True)
        h.run('report cwd', report, cwd=build_dir, normalize=private_free)
        h.run('file size limit', py(ws, 'import os\nfd=os.open("build/big",os.O_WRONLY|os.O_CREAT|os.O_TRUNC)\ntry:\n while True: os.write(fd,b"x"*5000)\n'
                                        'except OSError as e: print(e.errno, os.fstat(fd).st_size)'), file_limit=1000)
        h.run('SIGXFSZ', py(ws, 'import signal,os\nsignal.signal(signal.SIGXFSZ, signal.SIG_DFL)\n'
                                'fd=os.open("build/big2",os.O_WRONLY|os.O_CREAT|os.O_TRUNC)\nwhile True: os.write(fd,b"x"*5000)'), file_limit=1000)
        h.run('open files', py(ws, 'import os\nn=0\ntry:\n while True: os.open("/dev/null",os.O_RDONLY); n+=1\nexcept OSError as e: print(e.errno, n+3)'))
        burn = py(ws, 'import hashlib,threading,time\nb=b"x"*(1<<24)\ndef f():\n while True: hashlib.sha256(b).digest()\n'
                      '[threading.Thread(target=f,daemon=True).start() for _ in range(8)]\ntime.sleep(30)')
        # Whether 8 threads reach the 3 CPU-seconds before the 1 s wall depends on the machine's
        # load: each side must end in one of the two Python outcomes (SIGXCPU or the timeout).
        python, rust = h.run('cpu limit', burn, timeout=1.0, normalize=lambda r: (r['exit_code'], r['timed_out']) in ((-24, False), (-9, True)))
        print('cpu limit', 'python', python, 'rust', rust)
        # The shell (run_shell's policy and PATH of links).
        # SHELL_COMMAND itself (main 613fd807: --no-rcs, globbing on) and `sh` -> zsh on the PATH.
        h.check('shell command', driver.call({'op': 'shell_command'})['ok'] == list(SHELL_COMMAND),
                (SHELL_COMMAND, driver.call({'op': 'shell_command'})))
        programs = {'python3': ws._tools['python'], 'sleep': '/bin/sleep', 'cat': '/bin/cat', 'sort': '/usr/bin/sort',
                    'ls': '/bin/ls', 'echo': '/bin/echo', 'sh': SHELL_COMMAND[0]}
        bin_dir = ws.root / '.earendel' / ('bin-' + uuid.uuid4().hex)
        bin_dir.mkdir(mode=0o700)
        for name, target in programs.items():
            os.symlink(target, bin_dir / name)
        real = frozenset(os.path.realpath(p) for p in programs.values())
        shell = SHELL_COMMAND
        for script in ("cat > build/in.txt <<'EOF'\nb\na\nEOF\nsort build/in.txt",
                       'python3 -c "import subprocess; subprocess.Popen([\'sleep\', \'60\'], start_new_session=True)"; echo done',
                       'echo bad > b.txt', 'curl http://example.com', 'echo $PATH | wc -c',
                       # Globs and the nested sh: what they can reach is what the policy lets ls read.
                       'mkdir -p build/g && echo a > build/g/x.csv && echo b > build/g/y.csv && for f in build/g/*.csv; do cat "$f"; done',
                       'sh -c "echo inner; ls build/g/*"', 'echo /Users/*/Desktop; ls -d /Users/*/Desktop 2>&1',
                       'cd ~ && echo home: *; cd - > /dev/null; echo ../* /private/var/*/ 2>&1', 'sh -c "echo bad > c.txt"; echo $?',
                       'python3 -c "import subprocess; subprocess.Popen([\'sh\', \'-c\', \'sleep 60\'], start_new_session=True)"; echo done',
                       'echo $0 $-; set -o | grep -E "^(noglob|glob|rcs|globalrcs) "', 'sh -c \'echo $0 $-\''):
            h.run('shell ' + script.splitlines()[0], [*shell, script], sweep=real, path=str(bin_dir), shell_programs=real)
        shutil.rmtree(bin_dir)
        # The probe: program text and verdict.
        captured = {}
        async def capture(argv, *a, **k):
            captured['code'] = argv[4]
            return {'ok': False, 'stdout': ''}
        for compiler in (False, True):
            original = ws._execute
            ws._execute = capture
            try:
                h.loop.run_until_complete(ws._probe(h.private(), False, False, compiler))
            finally:
                ws._execute = original
            code = captured['code']
            outside_path = code.split('("read",', 1)[1].split(',"r")', 1)[0]
            target_path = code.split('("write",', 1)[1].split(',"w")', 1)[0]
            rust = driver.call({'op': 'probe_code', 'outside': ast.literal_eval(outside_path), 'target': ast.literal_eval(target_path), 'compiler': compiler})['ok']
            h.check(f'probe code compiler={compiler}', rust == code, (code, rust))
        for flags in ({}, {'children': True}, {'compiler': True}, {'loopback': True}):
            python = h.loop.run_until_complete(ws._probe(h.private(), flags.get('loopback', False), False,
                                                         flags.get('compiler', False), flags.get('children', False)))
            ws._probe_cache.clear()
            rust = driver.call({'op': 'probe', 'sandbox': h.sandbox(), 'private': str(h.private()), 'flags': flags})
            h.check(f'probe {flags}', python is True and rust.get('ok') is True, (python, rust))
        # The sweep's identification: the same roles in two roots, Python sweeps one, Rust the other.
        def roles(ws_root):
            temp_outside = Path(h.temp.name).resolve() / ('outside-' + uuid.uuid4().hex[:6])
            temp_outside.mkdir()
            python_bin = ws._tools['python']
            boxed = ['/usr/bin/sandbox-exec', '-p', '(version 1)(allow default)']
            started = {
                'person': subprocess.Popen([python_bin, '-c', 'import time; time.sleep(30)'], cwd=ws_root),
                'boxed_python': subprocess.Popen(boxed + [python_bin, '-c', 'import time; time.sleep(30)'], cwd=ws_root, start_new_session=True),
                'boxed_python_in_build': subprocess.Popen(boxed + [python_bin, '-c', 'import time; time.sleep(30)'], cwd=ws_root / 'build', start_new_session=True),
                'boxed_outside': subprocess.Popen(boxed + [python_bin, '-c', 'import time; time.sleep(30)'], cwd=temp_outside, start_new_session=True),
                'boxed_sleep': subprocess.Popen(boxed + ['/bin/sleep', '30'], cwd=ws_root, start_new_session=True),
            }
            return started
        other = Workspace(Path(h.temp.name).resolve() / 'project-rust')
        for programs_set in ((), ('/bin/sleep',)):
            python_roles, rust_roles = roles(ws.root), roles(other.root)
            time.sleep(.6)
            killed_python = ws._sweep(frozenset(programs_set)) if programs_set else ws._sweep()
            killed_rust = driver.call({'op': 'sweep', 'sandbox': h.sandbox(other), 'programs': list(programs_set)})['ok']
            names_python = sorted(n for n, p in python_roles.items() if p.pid in killed_python)
            names_rust = sorted(n for n, p in rust_roles.items() if p.pid in killed_rust)
            h.check(f'sweep roles programs={programs_set}', names_python == names_rust, (names_python, names_rust))
            h.check(f'sweep spares the person programs={programs_set}', 'person' not in names_rust and 'boxed_outside' not in names_rust, names_rust)
            for process in [*python_roles.values(), *rust_roles.values()]:
                if process.poll() is None:
                    process.kill()
                process.wait()
            print('sweep', programs_set, 'python', names_python, 'rust', names_rust)
        # Host overhead: python3 -c pass through run_command's policy and sweep. The four
        # measurements alternate within each iteration so load drift affects them alike.
        if args.bench:
            argv = py(ws, 'pass')
            async def python_execute():
                private = h.private()
                policy = ws._policy(private, children=True, writes='build')
                started = time.perf_counter()
                result = await ws._execute(argv, policy, private, 120, sweep=True)
                elapsed = time.perf_counter() - started
                assert result['ok'], result
                return elapsed
            async def run_command():
                started = time.perf_counter()
                result = await ws.run_command(['python3', '-c', 'pass'])
                elapsed = time.perf_counter() - started
                assert result['ok'], result
                return elapsed
            def rust_execute():
                return driver.call({'op': 'bench', 'sandbox': h.sandbox(), 'private': str(h.private()), 'argv': argv,
                                    'options': build, 'timeout': 120, 'sweep': True, 'n': 1})['ok'][0]
            def bare():
                started = time.perf_counter()
                subprocess.run(['/usr/bin/sandbox-exec', '-p', '(version 1)(allow default)', *argv], check=True)
                return time.perf_counter() - started
            h.loop.run_until_complete(run_command())  # probe cache
            rows = {'python _execute': [], 'rust execute': [], 'python run_command': [], 'bare sandbox-exec python -c pass': []}
            for _ in range(args.bench):
                rows['python _execute'].append(h.loop.run_until_complete(python_execute()))
                rows['rust execute'].append(rust_execute())
                rows['python run_command'].append(h.loop.run_until_complete(run_command()))
                rows['bare sandbox-exec python -c pass'].append(bare())
            for label, times in rows.items():
                print(f'BENCH {label}: n={len(times)} min={min(times) * 1000:.1f} ms median={statistics.median(times) * 1000:.1f} ms')
    finally:
        driver.close()
        h.close()
    for label, python, rust in h.failures[:20]:
        print('DIFFERENCE', label)
        print('  python:', repr(python)[:1500])
        print('  rust:  ', repr(rust)[:1500])
    print(f'{h.cases} cases, {len(h.failures)} differences')
    return 1 if h.failures else 0


if __name__ == '__main__':
    sys.exit(main())

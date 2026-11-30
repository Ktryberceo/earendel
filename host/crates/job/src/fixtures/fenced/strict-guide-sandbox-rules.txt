description: What the job's terminal allows: a normal shell in the project folder (python3, pip, pytest, node, npm, npx, cargo, git, the Unix tools; writes anywhere in the project), closed outside it (no network except the loopback ports in EARENDEL_TEST_PORTS and, where the instructions say so, the official package registries; nothing outside the project, no /tmp); libraries from the registries or the offline mirror; what each run_check profile runs; how to test a server.

# The job's terminal

`run_command` is a normal terminal in the project folder. What it cannot do is go outside the
project: that limit is not a bug in your code, so work with it instead of retrying.

## What works
- A POSIX shell: zsh in sh mode. Pipes, redirects, here-documents, globs, `&&`, functions and
  `$VAR` work; `stdin` is sent to standard input. `bash script.sh` runs macOS's bash 3.2.
- The Mac's usual programs: `python3`, `pip`, `pytest`, `node`, `npm`, `npx`, `cargo`, `rustc`,
  `git`, `make`, `ffmpeg` (when installed) and the Unix tools. A program that is not installed
  answers `command not found`, as in any terminal.
- Commands may create, change and delete files anywhere in the project, with absolute or
  relative paths: a program that keeps its data file beside itself just works. The files a
  command writes are shown to the person among the job's changes, and they can undo them
  (not hidden files, nor what is in `node_modules/`, `target/` or a venv).
- One Python: `python3`, `pip` and `pytest` are the project's own environment, `build/venv`
  (the person is told to run the program with it when it uses a library). `pip install NAME`
  installs there. A script imports the files beside it as usual, except in the strictest
  terminal, where `python3 script.py` starts isolated (`-I`): there keep the code in one file
  or load a sibling by path.
- `cargo new`, `cargo build`, `cargo test`, `cargo run` work as usual; the result is in `target/`.
- `npm install NAME` writes `node_modules/` and `package.json` in the project, as usual.

## The wall
- No network, except the official package registries where the instructions say the terminal
  reaches them (pip, npm and cargo download from pypi.org, registry.npmjs.org and crates.io
  through Earendel's proxy; any other host is refused with «Forbidden by Earendel» or «CONNECT
  tunnel failed, response 403»), and 3 loopback ports leased to each `python_test`, `node_test` and
  `run_command` run. Their numbers are in the environment variable `EARENDEL_TEST_PORTS`
  (`"51107,51108,51109"`). A server listens on one of them on `127.0.0.1`; clients connect to
  `http://127.0.0.1:<port>` or `http://localhost:<port>`. Other ports, `0.0.0.0` and other
  machines fail with `EPERM` or `EADDRINUSE`. A plain Python socket server needs `SO_REUSEADDR`.
- Nothing is read or written outside the project folder: not the home folder, not `/tmp`
  (use `$TMPDIR`, or a folder in the project). `HOME` is a private empty folder.
- Libraries come from the official registries where the terminal reaches them; otherwise (the
  instructions say no network, or the Mac is offline) only from the offline mirror (skill
  offline-packages lists it): a name that is not there cannot be downloaded. Use what is there and
  say so in the delivery.
- Programs that act on the Mac itself (`open`, `osascript`, `pbcopy`, `sudo`) do not run.
- When the instructions say the terminal is open, none of this section applies: the person
  opened the Mac's own terminal for the job.
- A program that serves requests is verified only by starting it and sending it real
  requests: a test starts it on a leased port, as the user would, and stops it at the end
  (see "Testing a server" below and the node-http-server skill).
- `run_command` has no time limit: a run still going after 10 minutes moves to the background
  (read it with `command_status`), and a run that prints nothing and uses no CPU for 5 minutes is
  stopped, such as a program waiting for input that never comes: pass `stdin` (at most 1 MB) or a
  file. A command started with `background="true"` runs until it ends, until finish, or until you
  stop it.
- Feedback is shortened: 16 KB of stdout and of stderr per run (a failed run around its error;
  the answer says how to read the rest, often with `command_status`), 32 KB per `read_file`.
  Print summaries, not megabytes.

## Project files (write_file / apply_edit)
- Paths are relative to the project root. write_file does not write into `build/`,
  `node_modules/`, `target/`, `__pycache__/`, hidden files (`.env`, `.gitignore`) or
  secret-looking names (`*.pem`, `*.key`, `credentials`); a command can create a hidden file.
- Up to 128 KB per file, 128 files, 1 MB in total: split a larger program into modules. A file
  the project already had, or any file once the work came back for a problem, is changed with
  `apply_edit` on the lines that change; a file you created in this job you may rewrite.
- Sample inputs that the user should keep go in the project (`samples/`); throwaway inputs go
  in `build/` or `$TMPDIR`.

## run_check profiles
| Profile | What the host runs | Passes when |
|---|---|---|
| `rust_build` | `rustc --edition=2021 main.rs -o build/app` (debug, no `-O`) | it compiles; warnings are shown and counted |
| `rust_test` | `rustc --edition=2021 main.rs --test -o build/tests`, then `build/tests`; it does not rebuild build/app | `test result: ok` with at least 1 test |
| `python_check` | compiles every `.py` file (syntax only) | no syntax error |
| `python_test` | `pytest -q` on `tests/` when the project's `build/venv` has pytest (it runs `unittest` classes too), else `unittest` discovery in `tests/`; the project root is on `sys.path` | at least 1 test ran, none failed |
| `node_check` | `node --check main.js` (or the given path) | no syntax error |
| `node_test` | jest (or vitest) from the project root when it is installed in `node_modules/` or `build/node_modules/` and the tests use it (`*.test.js`, `*.spec.js`, `tests/`); else `node --test` on every `*.test.js`, `*.test.cjs`, `*.test.mjs` | at least 1 test ran, none failed |
| `cargo_build`, `cargo_test` | `cargo build` / `cargo test`, crates from the mirror (and crates.io where the terminal reaches the registries) | it builds; at least 1 test ran, none failed |
| `shell_check` | `bash -n` (or `zsh -n` for a zsh script) on every `.sh`, `.bash`, `.zsh` file, then shellcheck at error severity when it is installed | no syntax error |
| `shell_test` | each script in `tests/`, which runs your script on test data | every test script exits 0 |

`path` selects another entry file (`rust_build` with `path` `src/main.rs`), or one test file or
folder. A test check with no tests, or whose summary is missing because the process exited
early, fails even when the exit code is 0.

Checks can start child processes in `python_test`, `node_test` and `shell_test` (a test may
run the script with `subprocess.run([sys.executable, str(ROOT / "tool.py"), ...])`); the test
binaries of `rust_test` and `cargo_test` cannot spawn programs, so a Rust test calls the
program's functions instead of running `build/app`.

## Running your program
- Rust: `run_check rust_build`, then `run_command build/app ARGS` (with `stdin` if it reads
  standard input). When the source changed since the last build, the host runs `rust_build`
  before running `build/app` and says so (`rebuilt_first`).
- To see a new regression test fail on the old code: add the test, then fix the bug, then
  `run_check rust_test` with `on` `previous` (the files before your last change) and again
  without it. A source file you no longer want delivered: `delete_file`.
- Python: `run_command python3 tool.py ARGS`. Node: `run_command node main.js ARGS`.
- Exit code, stdout and stderr come back separately: check all three.
- Run every example from the request this way before `finish` (see verify-like-the-user).

## Testing a server (Python, verified in the sandbox)
The test starts the real program with `PORT` set to a leased port, waits for the line it prints
once it listens (print it with `flush=True`), sends real requests, then stops it. A test may stop
only processes it started itself.
```python
import os, subprocess, sys, unittest, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORT = int(os.environ.get('EARENDEL_TEST_PORTS', '8091').split(',')[0])


class RealServer(unittest.TestCase):
    def setUp(self):
        self.server = subprocess.Popen([sys.executable, str(ROOT / 'server.py')], text=True,
                                       stdout=subprocess.PIPE, env={**os.environ, 'PORT': str(PORT)})
        self.addCleanup(self.server.stdout.close)
        self.addCleanup(self.server.wait, 5)
        self.addCleanup(self.server.terminate)
        self.assertIn('listening', self.server.stdout.readline())   # it is ready for requests

    def test_get_answers_over_http(self):
        with urllib.request.urlopen(f'http://127.0.0.1:{PORT}/', timeout=5) as reply:
            self.assertEqual((reply.status, reply.read()), (200, b'ok'))
```

## When something fails
| what you see | meaning | do instead |
|---|---|---|
| `command not found` | the program is not installed on this Mac | another program, or say so |
| `Operation not permitted` / `EPERM` | a path outside the project, or `/tmp` | a path in the project, `$TMPDIR` |
| `Could not resolve host`, `ENOTFOUND`, `URLError` | there is no network | what is on this Mac |
| `Forbidden by Earendel`, `CONNECT tunnel failed, response 403` | that host is not a package registry | what is on this Mac, or a library from the registries |
| `No matching distribution`, `ENOTCACHED`, `no matching package` | the name or version is not in the registry (online) or not in the offline mirror (offline) | a library that is (skill offline-packages), or the standard library |
| `missing_built_program` | no `build/app` yet | `run_check rust_build` first |
| `missing_tests` | no tests found for the profile | add `tests/test_*.py` or `*.test.js` |
| `restricted_file` | write_file to build/, a hidden or secret name | another path |
| `EADDRINUSE` on a leased port | wrong address, or no `SO_REUSEADDR` | `127.0.0.1` and `SO_REUSEADDR` |

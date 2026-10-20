description: What the workspace sandbox allows: no network except the run's own loopback ports (EARENDEL_TEST_PORTS) for starting a real server, no shell or pipes, writes only in build/, no installs; what each run_check profile runs; how to run the built program.

# Sandbox rules

Every check and command runs in a macOS sandbox on the user's Mac. Knowing its limits saves
attempts: a limit is not a bug in your code, so work with it instead of retrying.

## Hard limits
- No network, except 3 loopback ports leased to each `python_test`, `node_test` and
  `run_command` run. Their numbers are in the environment variable `EARENDEL_TEST_PORTS`
  (`"51107,51108,51109"`). Listen on one of them on `127.0.0.1`; everything else fails with
  `EPERM` or `EADDRINUSE`: port 0, other ports, `0.0.0.0`, `localhost`, other machines.
  Clients connect to `http://127.0.0.1:<port>`. A plain Python socket server needs
  `SO_REUSEADDR` (`http.server`, `socketserver`, asyncio and Node set it already).
- A program that serves requests is verified only by starting it and sending it real
  requests: a test starts it on a leased port, as the user would, and stops it at the end
  (see "Testing a server" below and the node-http-server skill).
- No shell. `run_command` splits the command like a shell would (quotes work) but runs ONE
  program directly: `|`, `>`, `<`, `&&`, `*`, `$VAR` and `~` are passed as literal text.
  To send input use the `stdin` argument; to save output, have the program write the file.
- Programs `run_command` can start: `python3` (or `python`), `node`, `rustc`, `ffmpeg`,
  `ffprobe`, and your own `build/app`. Anything else (`ls`, `cat`, `cargo`, `bash`, `git`,
  `curl`) is `command_not_allowed`. Use `list_files` / `read_file` to look at files.
- Arguments may not contain absolute paths, `..`, `~` or URLs
  (`command_path_outside_project`), even inside `key=value` or `python3 -c` code.
  Use project-relative paths: `samples/a.csv`, `build/out.txt`.
- Writes: programs may write only under `build/`. `/tmp` is denied. During a test check,
  creating or changing any file outside `build/` makes the check fail with `sources_changed`.
- No package installs: `install_package` always fails. Standard library only: no pip, npm or
  crates. Rust is a single `main.rs` for `rustc`, no Cargo.
- `python3` runs isolated (`-I`): the script's folder is not on `sys.path`, so a script cannot
  `import` a sibling file by name. Keep a CLI in one file, or load a module by path with
  `importlib.util.spec_from_file_location`.
- `run_command` has a time limit of at most 120 s; `stdin` at most 1 MB. A program that waits
  for input that never comes is killed at the limit: pass `stdin` or a file.
- Feedback is shortened: about 3 KB of stdout/stderr per run, 32 KB per `read_file`. Print
  summaries, not megabytes.

## Project files (write_file / apply_edit)
- Paths are relative to the project root. You cannot write into `build/`, `node_modules/`,
  `target/`, `__pycache__/`, hidden files (`.env`, `.gitignore`) or secret-looking names
  (`*.pem`, `*.key`, `credentials`).
- Up to 128 KB per file, 128 files, 1 MB in total. Keep each write under about 400 lines.
- Sample inputs that the user should keep go in the project (`samples/`); throwaway inputs go
  in `build/`, created by a program (`python3 -c "open('build/x.txt', 'w').write('1\n2\n')"`).

## run_check profiles
| Profile | What the host runs | Passes when |
|---|---|---|
| `rust_build` | `rustc --edition=2021 main.rs -o build/app` | it compiles (warnings are fine) |
| `rust_test` | `rustc --edition=2021 main.rs --test -o build/tests`, then `build/tests` | `test result: ok` with at least 1 test |
| `python_check` | compiles every `.py` file (syntax only) | no syntax error |
| `python_test` | `unittest` discovery in `tests/` with the project root on `sys.path` | at least 1 test ran, none failed |
| `node_check` | `node --check main.js` (or the given path) | no syntax error |
| `node_test` | `node --test` on every `*.test.js`, `*.test.cjs`, `*.test.mjs` | at least 1 test ran, none failed |
| `launch_cli` | runs `build/app` without arguments | exit code 0 |
| `launch_gui` | runs `build/app` with access to the screen | exit code 0 |
| `cargo_build`, `cargo_test` | disabled (build scripts could run anything) | never |

`path` selects another entry file (`rust_build` with `path` `src/main.rs`), or one test file or
folder. A test check with no tests, or whose summary is missing because the process exited
early, fails even when the exit code is 0.

Checks can start child processes in `python_test` and `node_test` (a test may run the
script with `subprocess.run([sys.executable, str(ROOT / "tool.py"), ...])`); Rust test
binaries cannot spawn programs.

## Running your program
- Rust: `run_check rust_build`, then `run_command build/app ARGS` (with `stdin` if it reads
  standard input). `build/app` is the last successful build: after any edit, build again.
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

## When something is refused
| reason | meaning | do instead |
|---|---|---|
| `command_not_allowed` | program not in the list | python3/node one-liner, or read_file |
| `command_path_outside_project` | absolute path, `..`, `~` or URL in an argument | project-relative path |
| `missing_built_program` | no `build/app` yet | `run_check rust_build` first |
| `sources_changed` | the check wrote outside `build/` | write only under `build/` |
| `missing_tests` | no tests found for the profile | add `tests/test_*.py` or `*.test.js` |
| `restricted_file` | write_file to build/, a hidden or secret name | another path |
| `PermissionError` / `EPERM` at runtime | network, /tmp or outside the project | see the limits above |
| `EADDRINUSE` on a leased port | wrong address, or no `SO_REUSEADDR` | `127.0.0.1` and `SO_REUSEADDR` |

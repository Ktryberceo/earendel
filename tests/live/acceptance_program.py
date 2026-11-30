"""Exercise the delivered project's own tests and documented command in a private copy."""

import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

from acceptance_verify import require


def usage(answer, project):
    body = answer.split("<details", 1)[0]
    docs = [body] + [
        f.read_text(errors="replace") for f in project.glob("[Rr][Ee][Aa][Dd][Mm][Ee]*") if f.is_file()
    ]
    # Execute a documented argv, never model-written shell control operators.
    command = re.compile(
        r"(?:^|[`\n]|(?:to use it|per usarlo|run|avvia|usage|uso):\s*)"
        r"((?:(?:\.venv/bin/)?python(?:3(?:\.\d+)?)?|node|npm|cargo)\s+[^\n`;|&]+)",
        re.I,
    )
    for doc in docs:
        for match in command.finditer(doc):
            line = (
                re.split(r"\s+(?:in the project|nella cartella|\(serves|\(serve|\|)", match[1])[0]
                .strip()
                .rstrip(".")
            )
            args = shlex.split(line)
            if len(args) >= 2 and args[1] not in {"test", "ci", "install", "add", "build", "-m"}:
                if args[0] == "cargo" and args[1] != "run":
                    continue
                if args[0] == "npm" and args[1] not in {"start", "run"}:
                    continue
                return args
    raise ValueError("No runnable how-to command in the result or README")


def exercise(kind, project, answer, expect, run_dir):
    folder = run_dir / ("program-" + uuid.uuid4().hex[:8])
    shutil.copytree(project, folder)
    fixtures = folder / (".acceptance-" + uuid.uuid4().hex[:8])
    fixtures.mkdir()
    sample = fixtures / "sample.txt"
    sample.write_text("one two three\n")
    args = usage(answer, folder)
    env = {
        k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "LC_ALL", "RUSTUP_HOME", "CARGO_HOME")
    }
    env.update(
        HOME=str(fixtures),
        TMPDIR=str(fixtures),
        MPLCONFIGDIR=str(fixtures),
        PYTHONNOUSERSITE="1",
        CARGO_TARGET_DIR=str(
            Path(os.environ.get("CARGO_TARGET_DIR", folder / ".acceptance-target")).resolve()
            / uuid.uuid4().hex
        ),
        CI="1",
    )
    # Allow local tests to listen on loopback. Everything generated runs with writes confined
    # to this work copy. Reads of the user's files are denied except the runtime and this copy.
    home = Path.home()
    cargo_home = Path(os.environ.get("CARGO_HOME", home / ".cargo")).resolve()
    rustup = Path(os.environ.get("RUSTUP_HOME", home / ".rustup")).resolve()
    env.update(CARGO_HOME=str(cargo_home), RUSTUP_HOME=str(rustup))
    env["npm_config_cache"] = str(fixtures / "npm")
    quote = lambda path: json.dumps(str(path))
    target = Path(env["CARGO_TARGET_DIR"])
    if kind == "rust":
        target.mkdir(parents=True)
        # rustup's shim opens settings.toml for writing. Use its installed compiler and
        # cargo directly; registry packages are inputs and Cargo's locks stay in the copy.
        toolchain = Path(subprocess.check_output(["rustup", "which", "cargo"], text=True).strip()).parent
        env["PATH"] = str(toolchain) + os.pathsep + env["PATH"]
        env["CARGO_HOME"] = str(fixtures / "cargo")
        local_registry = Path(env["CARGO_HOME"]) / "registry"
        local_registry.mkdir(parents=True)
        for name in ("index", "cache", "src"):
            if (cargo_home / "registry" / name).exists():
                (local_registry / name).symlink_to(cargo_home / "registry" / name)
    allowed = [
        target,
        folder.resolve(),
        Path(sys.prefix).resolve(),
        Path(sys.base_prefix).resolve(),
        rustup,
        cargo_home / "bin",
        cargo_home / "registry",
    ]
    pass_through = {parent for path in allowed for parent in path.parents if parent.is_relative_to(home)}
    readable = " ".join("(subpath " + quote(path) + ")" for path in allowed)
    readable += " " + " ".join("(literal " + quote(path) + ")" for path in pass_through)
    policy = (
        '(version 1)(allow default)(deny network*)(allow network* (local ip "localhost:*") (remote ip "localhost:*"))'
        '(deny file-write*)(allow file-write* (literal "/dev/null") (subpath '
        + quote(folder.resolve())
        + ") (subpath "
        + quote(target)
        + "))"
        "(deny file-read-data (require-all (subpath "
        + quote(home.resolve())
        + ") (require-not (require-any "
        + readable
        + "))))"
    )
    sandbox = ["/usr/bin/sandbox-exec", "-p", policy]

    def run(argv):
        result = subprocess.run([*sandbox, *argv], cwd=folder, env=env, capture_output=True, text=True)
        require(
            result.returncode == 0, f"{argv!r} exited {result.returncode}: {result.stdout}{result.stderr}"
        )
        return result.stdout + result.stderr

    if kind == "rust":
        tests = run(["cargo", "test", "--offline"])
        require(re.search(r"[1-9]\d* passed", tests), "No passing Rust test")
    elif kind == "node":
        # Install pinned dependencies in the disposable copy. Ignore lifecycle scripts.
        if not (folder / "node_modules").is_dir():
            deps = [
                "npm",
                "ci" if (folder / "package-lock.json").exists() else "install",
                "--ignore-scripts",
                "--no-audit",
                "--no-fund",
                "--registry=https://registry.npmjs.org",
            ]
            # Only npm's install step can fetch dependencies. The test/usage processes stay local.
            install_policy = policy.replace("(deny network*)", "")
            result = subprocess.run(
                ["/usr/bin/sandbox-exec", "-p", install_policy, *deps],
                cwd=folder,
                env=env,
                capture_output=True,
                text=True,
            )
            require(result.returncode == 0, f"npm dependency installation failed: {result.stderr}")
        tests = run(["npm", "test"])
        require(re.search(r"\d+ pass|pass(?:ed)?\s+[1-9]|PASS\s", tests, re.I), "No passing Node test")
    else:
        tests = run([sys.executable, "-m", "pytest", "-q"])
        require(re.search(r"[1-9]\d* passed", tests), "No passing Python test")
    for i, a in enumerate(args):
        if a.startswith(("<", "[")) or a.upper() in {"FILE", "PATH", "FOLDER", "WIDTH", "HEIGHT"}:
            if "width" in a.lower() or "height" in a.lower() or expect.get("input") == "dimensions":
                args[i] = "8"
            else:
                args[i] = str(
                    fixtures if expect.get("input") == "directory" or "folder" in a.lower() else sample
                )
    if kind == "python":
        require(Path(args[0]).name.startswith("python"), "Expected Python usage")
        args[0] = sys.executable
    if kind == "node":
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env["PORT"] = str(port)
        with (fixtures / "service.log").open("w") as log:
            proc = subprocess.Popen(
                [*sandbox, *args], cwd=folder, env=env, stdout=log, stderr=log, start_new_session=True
            )
            try:
                # Service verification needs positive evidence of a listener. Leave the
                # model job unbounded; a healthy foreground service is expected to stay up.
                for _ in range(200):
                    require(proc.poll() is None, f"Service exited {proc.returncode}")
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                            break
                    except OSError:
                        time.sleep(0.1)
                else:
                    raise ValueError(f"Documented command did not listen on PORT {port}")
            finally:
                import signal

                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGTERM)
                proc.wait()
        output = (fixtures / "service.log").read_text()
    else:
        output = run(args)
    return {"tests": tests, "command": args, "output": output}

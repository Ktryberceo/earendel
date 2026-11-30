"""Exercise the delivered project's own tests and documented command in a private copy."""

import http.client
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
                re.split(r"\s+(?:[—–]\s|in the project|nella cartella|\(serves|\(serve|\|)", match[1])[0]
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

    def run(argv, install=False, allow_empty_collection=False):
        command = [*sandbox, *argv]
        if install:
            # Installation has network access; scripts and project tests only have loopback.
            command[2] = policy.replace("(deny network*)", "")
        result = subprocess.run(
            command, cwd=folder, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True
        )
        if allow_empty_collection and result.returncode == 5:
            return None
        require(
            result.returncode == 0, f"{argv!r} exited {result.returncode}: {result.stdout}{result.stderr}"
        )
        return result.stdout + result.stderr

    if kind == "rust":
        tests = run(["cargo", "test", "--offline"])
        require(re.search(r"[1-9]\d* passed", tests), "No passing Rust test")
    elif kind == "node":
        if not (folder / "node_modules").is_dir():
            run(
                [
                    "npm",
                    "ci" if (folder / "package-lock.json").exists() else "install",
                    "--ignore-scripts",
                    "--no-audit",
                    "--no-fund",
                    "--registry=https://registry.npmjs.org",
                ],
                install=True,
            )
        tests = run(["npm", "test"])
        require(re.search(r"\d+ pass|pass(?:ed)?\s+[1-9]|PASS\s", tests, re.I), "No passing Node test")
    else:
        if (folder / "requirements.txt").is_file():
            deps = fixtures / "python-dependencies"
            env.update(UV_CACHE_DIR=str(fixtures / "uv-cache"), PYTHONPATH=str(deps))
            run(
                [
                    "uv",
                    "pip",
                    "install",
                    "--python",
                    sys.executable,
                    "--target",
                    str(deps),
                    "--only-binary",
                    ":all:",
                    "-r",
                    "requirements.txt",
                ],
                install=True,
            )
        pytest = [sys.executable, "-m", "pytest", "-q"]
        collected = run([*pytest, "--collect-only"], allow_empty_collection=True)
        tests = "No tests collected"
        if collected is not None:
            tests = run(pytest)
            require(re.search(r"[1-9]\d* passed", tests), "No passing Python test")
    photos = fixtures / "photos"
    if expect.get("input") == "directory":
        from PIL import Image

        photos.mkdir()
        original = photos / "camera.jpg"
        exif = Image.Exif()
        exif[0x8769] = {36867: "2021:06:17 10:11:12"}
        Image.new("RGB", (4, 4), "red").save(original, exif=exif)
        photo_bytes = original.read_bytes()
    args = usage(answer, folder)
    for i, a in enumerate(args):
        if a.startswith(("<", "[")) or a.upper() in {"FILE", "PATH", "FOLDER", "WIDTH", "HEIGHT"}:
            if "width" in a.lower() or "height" in a.lower() or expect.get("input") == "dimensions":
                args[i] = "8"
            else:
                if expect.get("input") == "directory":
                    args[i] = str(photos)
                else:
                    args[i] = str(fixtures if "folder" in a.lower() else sample)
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
                started = time.monotonic()
                next_notice = 15
                while True:
                    require(proc.poll() is None, f"Service exited {proc.returncode}")
                    # A documented service may hardcode a port. Only probe a socket actually
                    # owned by this process group, never an unrelated daemon already on the Mac.
                    processes = subprocess.check_output(["ps", "-axo", "pid=,pgid="], text=True)
                    group = [
                        pid
                        for pid, pgid in (line.split() for line in processes.splitlines())
                        if pgid == str(proc.pid)
                    ]
                    if group:
                        listeners = subprocess.run(
                            ["lsof", "-nP", "-a", "-p", ",".join(group), "-iTCP", "-sTCP:LISTEN", "-Fn"],
                            capture_output=True,
                            text=True,
                        )
                        match = re.search(r"(?m)^n(?:127\.0\.0\.1|\*|\[::1\]):(\d+)$", listeners.stdout)
                        if match:
                            conn = http.client.HTTPConnection("127.0.0.1", int(match[1]))
                            try:
                                conn.request("GET", "/")
                                status = conn.getresponse().status
                            finally:
                                conn.close()
                            break
                    elapsed = time.monotonic() - started
                    if elapsed >= next_notice:
                        print(f"Waiting for documented service · {int(elapsed)}s", flush=True)
                        next_notice = elapsed + 15
                    time.sleep(0.15)
            finally:
                import signal

                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGTERM)
                proc.wait()
        output = f"HTTP GET / returned {status}.\n" + (fixtures / "service.log").read_text()
    else:
        output = run(args)
        if expect.get("input") == "directory":
            images = list(photos.glob("*"))
            require(
                len(images) == 1
                and images[0] != original
                and "20210617" in re.sub(r"\D", "", images[0].stem)
                and images[0].read_bytes() == photo_bytes,
                "Sample JPEG was not renamed to its EXIF date",
            )
    return {"tests": tests, "command": args, "output": output}

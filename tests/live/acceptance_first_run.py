"""Observe the installed app's first setup without advancing any screen."""

import datetime
import json
import os
from pathlib import Path
import subprocess
import time
import urllib.error

from acceptance_cases import CASES


def first_cases():
    question = {"id": "question", "kind": "answer", "route": ["chat"],
                "en": "What is the capital of Japan?", "it": "Qual è la capitale del Giappone?",
                "expect": {"facts": ["Tokyo|Tokio"]}}
    return [question, *(c for c in CASES if c["id"] in {"6", "38"})]


def running_app():
    processes = subprocess.check_output(["ps", "-ww", "-x", "-U", str(os.getuid()), "-o", "comm="], text=True)
    return next((Path(p.strip()) for p in processes.splitlines()
                 if p.strip().endswith(".app/Contents/MacOS/Earendel")), None)


def local_token(executable):
    token_file = os.environ.get("EARENDEL_TEST_TOKEN_FILE")
    if token_file:
        try:
            return Path(token_file).read_text().strip()
        except FileNotFoundError:
            return None
    helper = executable.parent.parent / "Resources/earendel-setup"
    token = subprocess.run([helper, "session-token"], capture_output=True, text=True)
    return token.stdout.strip() if token.returncode == 0 else None


def engine_port(support):
    port = os.environ.get("EARENDEL_ENGINE_PORT")
    if not port:
        try:
            port = (support / "engine-port").read_text().strip()
        except FileNotFoundError:
            return 11434
    return int(port) if port.isascii() and port.isdigit() and 0 < int(port) <= 65535 else 11434


def setup_steps(directory, offsets):
    for path in sorted(directory.glob("*/events.jsonl")):
        with path.open("rb") as source:
            source.seek(offsets.get(path, 0))
            for line in iter(source.readline, b""):
                if not line.endswith(b"\n"):
                    break
                offsets[path] = source.tell()
                event = json.loads(line)
                if event.get("stage"):
                    yield {"run": path.parent.name, **{k: event[k] for k in (
                        "stage", "phase", "elapsed_s", "message", "detail", "model", "label",
                        "done_bytes", "total_bytes", "percent") if k in event}}


def observe(client, folder):
    """Poll before sign-in, through account creation and the last background download."""
    home = Path.home()
    support = Path(os.environ.get("EARENDEL_SUPPORT_DIR", home / "Library/Application Support/Earendel"))
    setup = home / "Library/Logs/Earendel/Setup"
    started = time.monotonic()
    offsets, previous = {}, {}
    setup_ready = chat_ready = False
    next_notice = 0

    with (folder / "first-run.jsonl").open("x", buffering=1) as log:
        def record(event, data):
            row = {"event": event, "observed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                   "seconds": round(time.monotonic() - started, 3), **data}
            line = json.dumps(row, ensure_ascii=False)
            print(line, file=log)
            print(line, flush=True)

        def changed(event, key, data):
            if previous.get(key) != data:
                record(event, data)
                previous[key] = data

        def read(route, get):
            try:
                result = get()
                if not isinstance(result, dict):
                    raise ValueError("Expected a JSON object")
                state = "available"
            except (OSError, ValueError) as error:
                result = {}
                state = f"HTTP {error.code}" if isinstance(error, urllib.error.HTTPError) else type(error).__name__
            changed("service", route, {"route": route, "status": state})
            return result

        while True:
            executable = running_app()
            if executable is None:
                record("app_stopped", {})
                raise ValueError("Earendel stopped / Earendel si è chiuso")
            for step in setup_steps(setup, offsets):
                record("setup", step)
                if step["stage"] == "ready":
                    setup_ready = True
            port = engine_port(support)
            def downloads():
                with client.open(f"http://127.0.0.1:{port}/earendel/downloads", timeout=4) as response:
                    return json.load(response)
            engine = read("engine /earendel/downloads", downloads)
            rows = engine.get("models") or []
            for model in rows:
                sample = {k: model[k] for k in ("name", "model", "title", "label", "state", "done_bytes",
                          "total_bytes", "speed_bps", "eta_s", "ready_at", "error") if k in model}
                changed("download", ("model", model["name"]), sample)
            config = read("chat /api/config", lambda: client.call("/api/config", web=True, timeout=4))
            if config:
                changed("onboarding", "onboarding", {"awaiting_account": bool(config.get("onboarding"))})
            if config and not config.get("onboarding") and not client.token:
                client.token = local_token(executable)
            account = {}
            if client.token:
                account = read("chat /api/v1/auths/", lambda: client.call("/api/v1/auths/", web=True, timeout=4))
                if account.get("id"):
                    changed("account", "account", {k: account[k] for k in (
                        "id", "name", "role", "created_at") if k in account})
                elif previous["chat /api/v1/auths/"]["status"] in {"HTTP 401", "HTTP 403"}:
                    client.token = None
            host = read("host /earendel/status", lambda: client.call("/earendel/status", timeout=4))
            if host:
                changed("host", "host", {k: host[k] for k in ("tone", "line", "ollama") if k in host})
            def chat_page():
                with client.open(client.host + "/", timeout=4) as response:
                    return {"up": response.status == 200}

            usable = setup_ready and account.get("id") and (host.get("ollama") or {}).get("reachable")
            if usable:
                usable = read("host /", chat_page).get("up")
            if usable and not chat_ready:
                record("chat_ready", {"account_id": account["id"]})
                chat_ready = True
            if usable and rows and all(m.get("state") in {
                    "loaded", "downloaded", "skipped", "on_request", "missing"} for m in rows):
                record("downloads_settled", {"working": engine.get("working")})
                return engine.get("working")
            elapsed = time.monotonic() - started
            if elapsed >= next_notice:
                print(f"Waiting for setup and downloads / Attendo preparazione e download · {int(elapsed)} s", flush=True)
                next_notice = elapsed + 15
            time.sleep(client.interval)

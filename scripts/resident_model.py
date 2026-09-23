#!/usr/bin/env python3
"""Keep one chat model ready while the Earendel window is open.

The small model is loaded at open, with an empty request and no token.
A photo uses the second slot, so the chat model stays. Choosing another
chat model stops renewing the previous one. Closing the window returns
the chat models to the normal five-minute idle timer instead of unloading
a model Continue may still be using.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from chat_context import CHAT_NUM_CTX

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
CHAT_MODELS = ("qwen3.5:9b", "qwen3.8:27b", "qwen3.6:35b-coding")
DEFAULT_MODEL = CHAT_MODELS[0]
NUM_CTX = CHAT_NUM_CTX
HOLD_SECONDS = 60


def support_dir():
    path = Path.home() / "Library/Application Support/Earendel"
    path.mkdir(parents=True, exist_ok=True)
    return path


def state_path():
    return support_dir() / "resident-model"


def log_path():
    return support_dir() / "resident-model.log"


def record(line):
    path = log_path()
    fresh = not path.exists()
    with path.open("a", encoding="utf-8") as handle:
        handle.write(time.strftime("%Y-%m-%dT%H:%M:%SZ ", time.gmtime()) + line.rstrip() + "\n")
    if fresh:
        path.chmod(0o600)


def remember(model):
    if model not in CHAT_MODELS:
        return
    path = state_path()
    path.write_text(model + "\n", encoding="utf-8")
    if path.stat().st_mode & 0o077:
        path.chmod(0o600)


def remembered():
    path = state_path()
    if not path.is_file():
        return DEFAULT_MODEL
    text = path.read_text(encoding="utf-8").strip()
    return text if text in CHAT_MODELS else DEFAULT_MODEL


def others(active):
    if active not in CHAT_MODELS:
        return []
    return [model for model in CHAT_MODELS if model != active]


def post(body, timeout=30):
    request = urllib.request.Request(
        f"{OLLAMA_URL}/api/generate",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read().decode()
        return json.loads(raw) if raw else {}


def warm(model):
    """Load the model without generating. Ollama treats an empty request as a preload."""
    post(
        {
            "model": model,
            "keep_alive": -1,
            "options": {"num_ctx": NUM_CTX},
        },
        timeout=180,
    )


def soften(model):
    """Hand the model back to the normal five-minute idle timer.

    keep_alive 0 would unload it even if Continue is using the same Ollama.
    """
    post({"model": model, "keep_alive": "5m"})


def loaded_names():
    request = urllib.request.Request(f"{OLLAMA_URL}/api/ps")
    with urllib.request.urlopen(request, timeout=3) as response:
        payload = json.loads(response.read().decode())
    return [item.get("name") for item in payload.get("models") or [] if item.get("name")]


def release_others(active):
    """Drop the other chat models from the resident slot. Leave embedding and vision alone."""
    try:
        present = set(loaded_names())
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return
    for model in others(active):
        if model not in present:
            continue
        try:
            soften(model)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            record(f"release failed {model}")


def note(model):
    if model not in CHAT_MODELS:
        return
    remember(model)
    release_others(model)
    record(f"resident {model}")


def window_open():
    if os.environ.get("EARENDEL_RESIDENT_ASSUME_OPEN") == "1":
        return True
    try:
        import subprocess

        completed = subprocess.run(
            ["pgrep", "-x", "Earendel"],
            capture_output=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0


def ensure_resident(model):
    try:
        present = set(loaded_names())
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        present = set()
    if model in present:
        return
    warm(model)


def hold():
    model = remembered()
    try:
        ensure_resident(model)
        record(f"warm {model}")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        record(f"warm failed {model} {type(error).__name__}")
    missing = 0
    while True:
        time.sleep(HOLD_SECONDS)
        if window_open():
            missing = 0
        else:
            missing += 1
            if missing >= 2:
                break
        model = remembered()
        try:
            ensure_resident(model)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            record(f"warm failed {model}")
    for model in CHAT_MODELS:
        try:
            if model in set(loaded_names()):
                soften(model)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            pass
    record("released")


def check():
    assert others("qwen3.5:9b") == ["qwen3.8:27b", "qwen3.6:35b-coding"]
    assert others("qwen3.8:27b") == ["qwen3.5:9b", "qwen3.6:35b-coding"]
    assert others("qwen3-vl:8b") == []
    print("ok")


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "hold"
    if command == "check":
        check()
    elif command == "note" and len(sys.argv) > 2:
        note(sys.argv[2])
    elif command == "warm":
        warm(sys.argv[2] if len(sys.argv) > 2 else remembered())
    elif command == "hold":
        hold()
    else:
        raise SystemExit("Uso: resident_model.py hold|warm|note MODEL|check")

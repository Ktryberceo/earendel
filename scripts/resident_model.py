#!/usr/bin/env python3
"""Remember selections and release pinned models when Earendel closes.

Preloading is exclusively performed by first-launch preparation. Never reload
an evicted model from a timer: that can queue behind a user's active generation.
"""

import fcntl
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from chat_context import CHAT_NUM_CTX, MINIMUM_NUM_CTX, MODEL_NUM_CTX

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
CHAT_MODELS = ("qwen3.5:9b", "qwen3.8:27b", "qwen3.6:35b-coding")
DEFAULT_MODEL = CHAT_MODELS[0]
NUM_CTX = MINIMUM_NUM_CTX  # a model outside the table: 256K like every service (2026-10-29)
# How often hold() checks that the app still runs: two misses release the models and end it, so
# Quit leaves no monitor behind after ~10 s (as the host and the engine, EARENDEL_*_FOLLOW).
HOLD_SECONDS = 5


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
            "options": {"num_ctx": MODEL_NUM_CTX.get(model, NUM_CTX)},  # the window its chat asks for: no reload
        },
        timeout=180,
    )


TOUCH_PROMPT = "What is the capital of France? Answer with one word."


def touch(model):
    """A loaded model is not a ready model: ask for one short, known answer (Hermes Agent's
    readiness rule; the MLX runners of 2026-10-16 loaded and then failed every generation).
    Raises RuntimeError with Ollama's reason or what the model wrote instead."""
    reply = post(
        {
            "model": model,
            "prompt": TOUCH_PROMPT,
            "stream": False,
            "think": False,
            "keep_alive": -1,
            "options": {"num_ctx": MODEL_NUM_CTX.get(model, NUM_CTX), "temperature": 0, "num_predict": 16},
        },
        timeout=180,
    )
    if reply.get("error"):
        raise RuntimeError(str(reply["error"]))
    text = (reply.get("response") or "").strip()
    if "paris" not in text.lower() and "parigi" not in text.lower():
        raise RuntimeError(f"risposta inattesa {text[:80]!r}" if text else "nessuna risposta")
    return text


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


def dual_residency():
    import subprocess
    try:
        memory = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], timeout=5))
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    if memory < 64 * 1024 ** 3 or os.environ.get("EARENDEL_MODEL_SLOTS", "2") == "1":
        return False
    # Avoid evicting Light to load Medium only to immediately evict Medium again.
    # Free/inactive/speculative pages plus the existing model allocation estimate
    # what startup can reuse. Ollama still makes the final admission decision.
    try:
        stats = subprocess.check_output(["vm_stat"], text=True, timeout=5)
        page_size = int(re.search(r"page size of (\d+) bytes", stats).group(1))
        pages = sum(int(re.search(r"Pages " + name + r":\s+(\d+)", stats).group(1))
                    for name in ("free", "inactive", "speculative"))
        with urllib.request.urlopen(OLLAMA_URL + "/api/ps", timeout=3) as response:
            models = json.load(response).get("models", [])
        reusable = sum(item.get("size", 0) for item in models
                       if item.get("name") in CHAT_MODELS[:2])
        return pages * page_size + reusable >= 34 * 1024 ** 3
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return False


def note(model):
    if model not in CHAT_MODELS:
        return
    remember(model)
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
    # A second window/setup must not start another lifecycle monitor.
    with (support_dir() / "resident.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        missing = 0
        while missing < 2:
            time.sleep(HOLD_SECONDS)
            missing = 0 if window_open() else missing + 1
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

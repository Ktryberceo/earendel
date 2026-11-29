#!/usr/bin/env python3
"""Synthetic chats through the local Earendel module.

Talks only to 127.0.0.1. Deletes only chats it created, titled PROBE-.
Does not print the account password.
"""

from __future__ import annotations

import json
import os
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CHAT = "http://127.0.0.1:47321"
OUT = ROOT / "output" / "delivery" / "probe-results.jsonl"
MODEL = "qwen3.5:9b"


def load_env() -> tuple[str, str]:
    email = password = ""
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("WEBUI_ADMIN_EMAIL="):
            email = line.split("=", 1)[1].strip()
        elif line.startswith("WEBUI_ADMIN_PASSWORD="):
            password = line.split("=", 1)[1].strip()
    if not email or not password:
        raise SystemExit("Manca l'account locale in .env")
    return email, password


def request(method: str, path: str, body=None, token: str | None = None, timeout: int = 180):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(CHAT + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read()
            parsed = json.loads(raw.decode()) if raw else None
            return response.status, parsed, raw
    except urllib.error.HTTPError as error:
        raw = error.read()
        try:
            parsed = json.loads(raw.decode()) if raw else None
        except json.JSONDecodeError:
            parsed = raw.decode(errors="replace")[:500]
        return error.code, parsed, raw


def sign_in() -> tuple[str, dict]:
    email, password = load_env()
    status, payload, _raw = request(
        "POST",
        "/api/v1/auths/signin",
        {"email": email, "password": password},
        timeout=20,
    )
    if status != 200 or not isinstance(payload, dict) or not payload.get("token"):
        raise SystemExit(f"Accesso alla chat non riuscito ({status})")
    return payload["token"], payload


def new_chat(token: str, title: str) -> str:
    status, payload, _raw = request(
        "POST",
        "/api/v1/chats/new",
        {
            "chat": {
                "title": title,
                "models": [MODEL],
                "params": {},
                "messages": [],
                "history": {"currentId": None, "messages": {}},
                "tags": [],
                "timestamp": int(time.time() * 1000),
            }
        },
        token,
        timeout=20,
    )
    if status != 200 or not isinstance(payload, dict) or not payload.get("id"):
        raise RuntimeError(f"chat non creata {status} {payload}")
    return payload["id"]


def delete_chat(token: str, chat_id: str, title: str) -> None:
    if not title.startswith("PROBE-"):
        raise RuntimeError("rifiuto di cancellare una chat che non è una prova")
    request("DELETE", f"/api/v1/chats/{chat_id}", token=token, timeout=20)


def message_text(payload) -> tuple[str, str]:
    """Return visible answer and reasoning, without assuming one schema."""
    if not isinstance(payload, dict):
        return "", ""
    choices = payload.get("choices") or []
    if choices and isinstance(choices[0], dict):
        message = choices[0].get("message") or {}
        content = message.get("content") or ""
        reasoning = message.get("reasoning_content") or message.get("reasoning") or ""
        return str(content), str(reasoning)
    message = payload.get("message") or {}
    if isinstance(message, dict):
        return str(message.get("content") or ""), str(message.get("thinking") or "")
    return str(payload.get("response") or ""), ""


def ask(token: str, prompt: str, messages: list | None = None, web: bool = True, tools: bool | None = None, timeout: int = 180) -> dict:
    title = "PROBE-" + uuid.uuid4().hex[:8]
    chat_id = new_chat(token, title)
    assistant_id = str(uuid.uuid4())
    sent = messages if messages is not None else [{"role": "user", "content": prompt}]
    body = {
        "model": MODEL,
        "messages": sent,
        "stream": False,
        "chat_id": chat_id,
        "id": assistant_id,
        "features": {
            "web_search": web,
            "memory": False,
            "image_generation": False,
            "code_interpreter": False,
        },
        "params": {"temperature": 0},
    }
    if tools is not None:
        body["tool_ids"] = ["write_file"] if tools else []
    started = time.perf_counter()
    status, payload, _raw = request("POST", "/api/chat/completions", body, token, timeout=timeout)
    elapsed = time.perf_counter() - started
    content, reasoning = message_text(payload)
    result = {
        "title": title,
        "chat_id": chat_id,
        "status": status,
        "seconds": round(elapsed, 3),
        "content": content.strip(),
        "reasoning_chars": len(reasoning),
        "keys": sorted(payload)[:12] if isinstance(payload, dict) else type(payload).__name__,
    }
    delete_chat(token, chat_id, title)
    return result


def record(row: dict) -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(json.dumps({k: row[k] for k in row if k != "content"}, ensure_ascii=False), flush=True)
    if row.get("content"):
        print("content:", row["content"][:240].replace("\n", " "), flush=True)


def summary(name: str, rows: list[dict]) -> dict:
    times = [row["seconds"] for row in rows if row.get("status") == 200]
    item = {"case": name, "n": len(rows), "ok": len(times)}
    if times:
        item["median_s"] = round(statistics.median(times), 3)
        item["min_s"] = round(min(times), 3)
        item["max_s"] = round(max(times), 3)
    return item


def phase_fast(token: str) -> None:
    rows = []
    for index in range(5):
        row = ask(token, "Rispondi soltanto con 42.", web=True)
        row["case"] = "it-42-web-on"
        row["sample"] = index + 1
        record(row)
        rows.append(row)
    record(summary("it-42-web-on", rows))

    rows = []
    for index in range(3):
        row = ask(token, "Rispondi soltanto con 42.", web=False)
        row["case"] = "it-42-web-off"
        row["sample"] = index + 1
        record(row)
        rows.append(row)
    record(summary("it-42-web-off", rows))

    row = ask(token, "Reply with only the word BLUE.", web=False)
    row["case"] = "en-blue"
    record(row)

    row = ask(token, "Quanto fa 17*23? Rispondi soltanto con il numero.", web=False)
    row["case"] = "math-391"
    record(row)


def filler(chars: int) -> str:
    unit = "nota di prova senza un codice. "
    return (unit * ((chars // len(unit)) + 1))[:chars]


def phase_long(token: str) -> None:
    older = (
        "Il codice di questa prova è NORD-17. "
        "Non scrivere mai la parola BANANA. "
        "La decisione è di tenere il codice esatto."
    )
    messages = [
        {"role": "user", "content": older},
        {"role": "assistant", "content": "Annotato: il codice resta NORD-17. BANANA non si scrive."},
    ]
    blob = filler(4000)
    for index in range(12):
        messages.append({"role": "user", "content": f"Blocco {index}. " + blob})
        messages.append({"role": "assistant", "content": f"Ricevuto il blocco {index}."})
    messages.append(
        {
            "role": "user",
            "content": "Qual era il codice scritto nel primo messaggio? Rispondi soltanto con quel codice.",
        }
    )
    size = sum(len(item["content"]) for item in messages)
    row = ask(token, "", messages=messages, web=False, timeout=420)
    row["case"] = "nord-17"
    row["history_chars"] = size
    record(row)


def swap() -> str:
    completed = subprocess.run(["sysctl", "vm.swapusage"], capture_output=True, text=True)
    return completed.stdout.strip()


def main() -> int:
    phase = sys.argv[1] if len(sys.argv) > 1 else "fast"
    token, user = sign_in()
    settings = user.get("settings") if isinstance(user.get("settings"), dict) else {}
    ui = settings.get("ui") if isinstance(settings.get("ui"), dict) else {}
    record(
        {
            "case": "session",
            "ui_models": ui.get("models"),
            "role": user.get("role"),
            "swap": swap(),
        }
    )
    if phase == "fast":
        phase_fast(token)
    elif phase == "long":
        phase_long(token)
    else:
        raise SystemExit("fase sconosciuta")
    record({"case": "swap-after", "phase": phase, "swap": swap()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

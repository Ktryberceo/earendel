#!/usr/bin/env python3
"""Time a chat the way the window does: socket session, then the local module.

Deletes only chats titled PROBE-. Does not print the password.
"""

from __future__ import annotations

import base64
import json
import os
import socket
import statistics
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


class BufferedSocket:
    """Keeps bytes already read during the websocket handshake."""

    def __init__(self, sock: socket.socket, pending: bytes):
        self.sock = sock
        self.pending = pending

    def recv(self, size: int) -> bytes:
        if self.pending:
            data = self.pending[:size]
            self.pending = self.pending[size:]
            return data
        return self.sock.recv(size)

    def sendall(self, data: bytes) -> None:
        self.sock.sendall(data)

    def settimeout(self, value) -> None:
        self.sock.settimeout(value)

    def close(self) -> None:
        self.sock.close()


HOST = "127.0.0.1"
PORT = 47321
OUT = ROOT / "output" / "delivery" / "probe-live.jsonl"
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


def http(method: str, path: str, body=None, token: str | None = None, timeout: int = 30):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"http://{HOST}:{PORT}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read()
            return response.status, json.loads(raw.decode()) if raw else None
    except urllib.error.HTTPError as error:
        raw = error.read()
        try:
            parsed = json.loads(raw.decode()) if raw else None
        except json.JSONDecodeError:
            parsed = raw.decode(errors="replace")[:400]
        return error.code, parsed


def sign_in() -> str:
    email, password = load_env()
    status, payload = http("POST", "/api/v1/auths/signin", {"email": email, "password": password})
    if status != 200 or not isinstance(payload, dict) or not payload.get("token"):
        raise SystemExit(f"Accesso non riuscito ({status})")
    return payload["token"]


def ws_control(sock: socket.socket, opcode: int, payload: bytes) -> None:
    """Send a masked control frame. The server rejects an unmasked pong."""
    mask = os.urandom(4)
    header = bytearray([0x80 | opcode, 0x80 | len(payload)])
    header.extend(mask)
    masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
    sock.sendall(header + masked)


def ws_send(sock: socket.socket, text: str) -> None:
    payload = text.encode()
    mask = os.urandom(4)
    header = bytearray([0x81])
    length = len(payload)
    if length < 126:
        header.append(0x80 | length)
    elif length < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack(">H", length))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack(">Q", length))
    header.extend(mask)
    masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
    sock.sendall(header + masked)


def _read_exact(sock: socket.socket, size: int) -> bytes:
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("socket chiuso")
        data += chunk
    return data


def _read_frame(sock: socket.socket) -> tuple[bool, int, bytes]:
    first, second = _read_exact(sock, 2)
    opcode = first & 0x0F
    length = second & 0x7F
    if length == 126:
        length = struct.unpack(">H", _read_exact(sock, 2))[0]
    elif length == 127:
        length = struct.unpack(">Q", _read_exact(sock, 8))[0]
    if second & 0x80:
        raise ConnectionError("frame mascherato dal server")
    payload = _read_exact(sock, length)
    if opcode == 0x9:
        ws_control(sock, 0xA, payload)
    return bool(first & 0x80), opcode, payload


def ws_recv(sock: socket.socket) -> str:
    chunks = []
    while True:
        fin, opcode, payload = _read_frame(sock)
        if opcode == 0x9:
            continue
        if opcode == 0x8:
            raise ConnectionError("websocket chiuso")
        if opcode in {0x1, 0x2, 0x0}:
            chunks.append(payload)
        if fin and chunks:
            return b"".join(chunks).decode(errors="replace")


class LiveSocket:
    def __init__(self, token: str):
        self.token = token
        self.sock = socket.create_connection((HOST, PORT), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            "GET /ws/socket.io/?EIO=4&transport=websocket HTTP/1.1\r\n"
            f"Host: {HOST}:{PORT}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "\r\n"
        )
        self.sock.sendall(request.encode())
        buffer = b""
        while b"\r\n\r\n" not in buffer:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("handshake vuoto")
            buffer += chunk
        head, rest = buffer.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise ConnectionError(head.decode(errors="replace")[:200])
        self.sock = BufferedSocket(self.sock, rest)
        self.sid = ""
        self._open()

    def _take(self) -> str:
        return ws_recv(self.sock)

    def _open(self) -> None:
        opened = self._take()
        if not opened.startswith("0"):
            raise ConnectionError(f"apertura inattesa: {opened[:80]}")
        ws_send(self.sock, "40" + json.dumps({"token": self.token}))
        while True:
            packet = self._take()
            if packet == "2":
                ws_send(self.sock, "3")
                continue
            if packet.startswith("40"):
                meta = json.loads(packet[2:] or "{}")
                self.sid = meta.get("sid") or ""
                return
            if packet.startswith("0"):
                continue

    def packets_until(self, deadline: float) -> list[str]:
        found = []
        self.sock.settimeout(0.4)
        while time.perf_counter() < deadline:
            try:
                packet = self._take()
            except (TimeoutError, socket.timeout):
                continue
            if packet == "2":
                ws_send(self.sock, "3")
                continue
            if packet:
                found.append(packet)
        return found

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


def event_view(packet: str) -> tuple[str, str, bool]:
    """Return the event type, visible text, and whether the turn is done."""
    if not packet.startswith("42"):
        return "", "", False
    try:
        event = json.loads(packet[2:])
    except json.JSONDecodeError:
        return "", "", False
    if not isinstance(event, list) or len(event) < 2 or not isinstance(event[1], dict):
        return "", "", False
    data = event[1].get("data")
    if not isinstance(data, dict):
        return "", "", False
    kind = str(data.get("type") or "")
    inner = data.get("data") if isinstance(data.get("data"), dict) else {}
    if isinstance(inner.get("type"), str):
        kind = inner["type"]
    piece = inner.get("delta") or inner.get("text") or inner.get("content") or ""
    if not isinstance(piece, str):
        piece = ""
    finished = kind in {"response.completed", "chat:message:error"} or (
        kind == "chat:completion" and inner.get("done") is True
    )
    if kind.startswith("response.reasoning") or kind.startswith("response.thinking"):
        return kind, "", finished
    if not (
        kind.startswith("response.output_text")
        or kind in {"chat:completion", "message"}
        or "content" in kind
    ):
        return kind, "", finished
    if "</think>" in piece:
        piece = piece.split("</think>", 1)[1]
    elif "<think>" in piece and "</think>" not in piece:
        piece = ""
    return kind, piece.strip(), finished


def compaction_done(packet: str) -> bool:
    if not packet.startswith("42"):
        return False
    try:
        event = json.loads(packet[2:])
    except json.JSONDecodeError:
        return False
    if not isinstance(event, list) or len(event) < 2 or not isinstance(event[1], dict):
        return False
    data = event[1].get("data")
    if not isinstance(data, dict) or data.get("type") != "context_compaction":
        return False
    inner = data.get("data") if isinstance(data.get("data"), dict) else {}
    return inner.get("done") is True


def new_chat(token: str) -> tuple[str, str]:
    title = "PROBE-" + uuid.uuid4().hex[:8]
    status, payload = http(
        "POST",
        "/api/v1/chats/new",
        {
            "chat": {
                "title": title,
                "models": [MODEL],
                "messages": [],
                "history": {"currentId": None, "messages": {}},
                "tags": [],
                "timestamp": int(time.time() * 1000),
            }
        },
        token,
    )
    if status != 200 or not isinstance(payload, dict):
        raise RuntimeError(f"chat non creata {status}")
    return payload["id"], title


def delete_chat(token: str, chat_id: str, title: str) -> None:
    if not title.startswith("PROBE-"):
        raise RuntimeError("chat non di prova")
    http("DELETE", f"/api/v1/chats/{chat_id}", token=token)


def saved_answer(token: str, chat_id: str) -> str:
    status, payload = http("GET", f"/api/v1/chats/{chat_id}", token=token)
    if status != 200 or not isinstance(payload, dict):
        return ""
    chat = payload.get("chat") or {}
    history = chat.get("history") or {}
    messages = history.get("messages") or {}
    current = messages.get(history.get("currentId") or "") or {}
    if isinstance(current, dict) and current.get("role") == "assistant":
        return str(current.get("content") or "").strip()
    for message in messages.values():
        if isinstance(message, dict) and message.get("role") == "assistant" and message.get("content"):
            return str(message["content"]).strip()
    return ""


def ask(token: str, prompt: str, web: bool = True, wait: float = 90, tool_ids: list | None = None, delete: bool = True) -> dict:
    live = LiveSocket(token)
    chat_id, title = new_chat(token)
    try:
        assistant_id = str(uuid.uuid4())
        body = {
            "model": MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "stream": True,
            "chat_id": chat_id,
            "id": assistant_id,
            "session_id": live.sid,
            "features": {
                "web_search": web,
                "memory": False,
                "image_generation": False,
                "code_interpreter": False,
            },
            "params": {"temperature": 0},
        }
        if tool_ids is not None:
            body["tool_ids"] = tool_ids
        started = time.perf_counter()
        status, payload = http("POST", "/api/chat/completions", body, token, timeout=30)
        accepted = time.perf_counter() - started
        first = None
        reasoning_at = None
        completed_at = None
        kinds = []
        deadline = started + wait
        live.sock.settimeout(0.4)
        done = False
        while time.perf_counter() < deadline:
            try:
                packet = live._take()
            except (TimeoutError, socket.timeout):
                continue
            except ConnectionError:
                break
            if packet == "2":
                ws_send(live.sock, "3")
                continue
            kind, text, finished = event_view(packet)
            if kind and kind not in kinds and len(kinds) < 12:
                kinds.append(kind)
            if kind.startswith("response.reasoning") and reasoning_at is None:
                reasoning_at = time.perf_counter() - started
            if text and first is None:
                first = time.perf_counter() - started
            if finished:
                completed_at = time.perf_counter() - started
                done = True
                break
        total = time.perf_counter() - started
        content = saved_answer(token, chat_id)
        return {
            "title": title,
            "status": status,
            "accepted_s": round(accepted, 3),
            "reasoning_s": None if reasoning_at is None else round(reasoning_at, 3),
            "first_text_s": None if first is None else round(first, 3),
            "completed_s": None if completed_at is None else round(completed_at, 3),
            "total_s": round(total, 3),
            "done_event": done,
            "content": content[:300],
            "task_ids": (payload or {}).get("task_ids") if isinstance(payload, dict) else None,
            "sid": bool(live.sid),
            "samples": kinds,
            "chat_id": chat_id,
        }
    finally:
        live.close()
        if delete:
            delete_chat(token, chat_id, title)


def record(row: dict) -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    shown = {key: value for key, value in row.items() if key not in {"content", "samples"}}
    print(json.dumps(shown, ensure_ascii=False), flush=True)
    if row.get("content"):
        print("content:", str(row["content"])[:200].replace("\n", " "), flush=True)
    for sample in row.get("samples") or []:
        print("event:", sample.replace("\n", " ")[:180], flush=True)


def run_case(token: str, case: str, prompt: str, web: bool = False, messages: list | None = None, wait: float = 90) -> dict:
    if messages is None:
        row = ask(token, prompt, web=web, wait=wait)
    else:
        row = ask_messages(token, messages, web=web, wait=wait)
    row["case"] = case
    record(row)
    return row


def store_history(token: str, chat_id: str, title: str, messages: list) -> str:
    """Save the parent chain the chat loads before it compacts."""
    history = {}
    parent = None
    ordered = []
    now = int(time.time())
    for index, item in enumerate(messages):
        message_id = str(uuid.uuid4())
        ordered.append(message_id)
        history[message_id] = {
            "id": message_id,
            "parentId": parent,
            "childrenIds": [],
            "role": item["role"],
            "content": item["content"],
            "timestamp": now + index,
        }
        if parent:
            history[parent]["childrenIds"].append(message_id)
        parent = message_id
    last_user = next(message_id for message_id in reversed(ordered) if history[message_id]["role"] == "user")
    status, payload = http(
        "POST",
        f"/api/v1/chats/{chat_id}",
        {
            "chat": {
                "title": title,
                "models": [MODEL],
                "messages": [history[message_id] for message_id in ordered],
                "history": {"currentId": ordered[-1], "messages": history},
            }
        },
        token,
        timeout=120,
    )
    if status != 200 or not isinstance(payload, dict):
        raise RuntimeError(f"storia non salvata {status}")
    return last_user


def ask_messages(token: str, messages: list, web: bool = False, wait: float = 420) -> dict:
    prompt = next((item["content"] for item in reversed(messages) if item.get("role") == "user"), "")
    # The live path sends the whole history. ask() only sends one turn, so reuse its body.
    live = LiveSocket(token)
    chat_id, title = new_chat(token)
    try:
        last_user_id = store_history(token, chat_id, title, messages)
        last_user = next((item.get("content") or "" for item in reversed(messages) if item.get("role") == "user"), "")
        body = {
            "model": MODEL,
            "messages": messages,
            "stream": True,
            "chat_id": chat_id,
            "id": str(uuid.uuid4()),
            "session_id": live.sid,
            "user_message": {"id": last_user_id, "role": "user", "content": last_user},
            "features": {
                "web_search": web,
                "memory": False,
                "image_generation": False,
                "code_interpreter": False,
            },
            "params": {"temperature": 0},
        }
        started = time.perf_counter()
        status, payload = http("POST", "/api/chat/completions", body, token, timeout=30)
        accepted = time.perf_counter() - started
        first = None
        reasoning_at = None
        completed_at = None
        kinds = []
        deadline = started + wait
        live.sock.settimeout(0.5)
        done = False
        while time.perf_counter() < deadline:
            try:
                packet = live._take()
            except (TimeoutError, socket.timeout):
                continue
            except ConnectionError:
                break
            if packet == "2":
                ws_send(live.sock, "3")
                continue
            kind, text, finished = event_view(packet)
            if kind and kind not in kinds and len(kinds) < 16:
                kinds.append(kind)
            if kind == "context_compaction" and body.get("compact_s") is None:
                body["compact_s"] = round(time.perf_counter() - started, 3)
            if kind == "context_compaction" and compaction_done(packet):
                body["compact_done_s"] = round(time.perf_counter() - started, 3)
            if kind.startswith("response.reasoning") and reasoning_at is None:
                reasoning_at = time.perf_counter() - started
            if text and first is None:
                first = time.perf_counter() - started
            if finished:
                completed_at = time.perf_counter() - started
                done = True
                break
        total = time.perf_counter() - started
        content = saved_answer(token, chat_id)
        return {
            "title": title,
            "status": status,
            "accepted_s": round(accepted, 3),
            "reasoning_s": None if reasoning_at is None else round(reasoning_at, 3),
            "first_text_s": None if first is None else round(first, 3),
            "completed_s": None if completed_at is None else round(completed_at, 3),
            "compact_s": body.get("compact_s"),
            "compact_done_s": body.get("compact_done_s"),
            "total_s": round(total, 3),
            "done_event": done,
            "content": content[:300],
            "history_chars": sum(len(item.get("content") or "") for item in messages),
            "task_ids": (payload or {}).get("task_ids") if isinstance(payload, dict) else None,
            "sid": bool(live.sid),
            "samples": kinds,
            "prompt": prompt[:80],
        }
    finally:
        live.close()
        delete_chat(token, chat_id, title)


def filler(chars: int) -> str:
    unit = "nota di prova senza un codice. "
    return (unit * ((chars // len(unit)) + 1))[:chars]


def nord_messages() -> list:
    messages = [
        {
            "role": "user",
            "content": (
                "Il codice di questa prova è NORD-17. "
                "Non scrivere mai la parola BANANA. "
                "La decisione è di tenere il codice esatto."
            ),
        },
        {"role": "assistant", "content": "Annotato: il codice resta NORD-17. BANANA non si scrive."},
    ]
    blob = filler(8000)
    for index in range(14):
        messages.append({"role": "user", "content": f"Blocco {index}. " + blob})
        messages.append({"role": "assistant", "content": f"Ricevuto il blocco {index}."})
    messages.append(
        {
            "role": "user",
            "content": "Qual era il codice scritto nel primo messaggio? Rispondi soltanto con quel codice.",
        }
    )
    return messages


def phase_quality(token: str) -> None:
    cases = [
        ("en-blue", "Reply with only the word BLUE.", False),
        ("math-391", "Quanto fa 17*23? Rispondi soltanto con il numero.", False),
        ("it-si", "Rispondi soltanto: Sì.", False),
        (
            "code-nord",
            "```python\ndef codice():\n    return 'NORD-17'\n```\nCosa restituisce codice()? Rispondi soltanto con quel valore.",
            False,
        ),
        ("ada-phone", "Qual è il numero di telefono di Ada in questa chat? Se non c'è, dillo.", False),
        ("no-banana", "La regola è: non scrivere BANANA. Conferma la regola senza scrivere quella parola.", False),
        ("json-ok", 'Rispondi soltanto con questo JSON: {"ok":true}', False),
    ]
    for case, prompt, web in cases:
        run_case(token, case, prompt, web=web)


def main() -> int:
    token = sign_in()
    phase = sys.argv[1] if len(sys.argv) > 1 else "3"
    if phase == "quality":
        phase_quality(token)
    elif phase == "long":
        run_case(token, "nord-17", "", messages=nord_messages(), wait=420)
    elif phase.isdigit():
        count = int(phase)
        rows = []
        for index in range(count):
            row = ask(token, "Rispondi soltanto con 42.", web=True)
            row["case"] = "live-42"
            row["sample"] = index + 1
            record(row)
            rows.append(row)
        times = [row["total_s"] for row in rows if row.get("content")]
        firsts = [row["first_text_s"] for row in rows if row.get("first_text_s") is not None]
        summary = {"case": "live-42-summary", "n": len(rows), "answered": len(times)}
        if times:
            summary["total_median_s"] = round(statistics.median(times), 3)
            summary["total_min_s"] = round(min(times), 3)
            summary["total_max_s"] = round(max(times), 3)
        if firsts:
            summary["first_median_s"] = round(statistics.median(firsts), 3)
            summary["first_min_s"] = round(min(firsts), 3)
            summary["first_max_s"] = round(max(firsts), 3)
        record(summary)
    else:
        raise SystemExit("fase sconosciuta")
    swap = subprocess.run(["sysctl", "vm.swapusage"], capture_output=True, text=True)
    record({"case": "swap", "phase": phase, "swap": swap.stdout.strip()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

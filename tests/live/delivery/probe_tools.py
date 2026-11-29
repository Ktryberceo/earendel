#!/usr/bin/env python3
"""Stop, web, file, document, and image checks through the local module."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("probe", Path(__file__).with_name("probe_live.py"))
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


def llama_cpu() -> float:
    completed = subprocess.run(["pgrep", "-f", "llama-server"], capture_output=True, text=True)
    pids = [line for line in completed.stdout.split() if line.isdigit()]
    if not pids:
        return 0.0
    usage = subprocess.run(["ps", "-o", "pcpu=", "-p", pids[0]], capture_output=True, text=True)
    try:
        return float(usage.stdout.strip() or 0)
    except ValueError:
        return 0.0


def stop_case(token: str) -> dict:
    live = probe.LiveSocket(token)
    chat_id, title = probe.new_chat(token)
    started = time.perf_counter()
    try:
        body = {
            "model": probe.MODEL,
            "messages": [{"role": "user", "content": "Scrivi i numeri da 1 a 400, uno per riga. Non riassumere."}],
            "stream": True,
            "chat_id": chat_id,
            "id": str(uuid.uuid4()),
            "session_id": live.sid,
            "features": {"web_search": False, "memory": False},
            "params": {"temperature": 0},
        }
        status, _payload = probe.http("POST", "/api/chat/completions", body, token, timeout=30)
        live.sock.settimeout(0.3)
        saw_text = False
        deadline = time.perf_counter() + 25
        while time.perf_counter() < deadline and not saw_text:
            try:
                packet = live._take()
            except Exception:
                continue
            if packet == "2":
                probe.ws_send(live.sock, "3")
                continue
            _kind, text, _done = probe.event_view(packet)
            if text:
                saw_text = True
        before = llama_cpu()
        stop_at = time.perf_counter()
        stop_status, _stop = probe.http("POST", f"/api/tasks/chat/{chat_id}/stop", token=token, timeout=10)
        quiet = None
        sample_deadline = time.perf_counter() + 8
        while time.perf_counter() < sample_deadline:
            cpu = llama_cpu()
            if cpu < 15:
                quiet = time.perf_counter() - stop_at
                break
            time.sleep(0.05)
        later = llama_cpu()
        return {
            "case": "stop",
            "status": status,
            "stop_status": stop_status,
            "saw_text": saw_text,
            "cpu_before": before,
            "quiet_s": None if quiet is None else round(quiet, 3),
            "cpu_later": later,
            "elapsed_s": round(time.perf_counter() - started, 3),
        }
    finally:
        live.close()
        probe.delete_chat(token, chat_id, title)


def web_case(token: str) -> dict:
    row = probe.ask(
        token,
        "Cerca sul web la capitale della Francia e rispondi soltanto con il nome e un indirizzo http.",
        web=True,
        wait=90,
    )
    text = row.get("content") or ""
    row["case"] = "web-paris"
    row["has_paris"] = "parigi" in text.lower() or "paris" in text.lower()
    row["has_link"] = "http" in text.lower()
    return row


def upload(token: str, path: Path, mime: str) -> str:
    boundary = "----earendelprobe"
    payload = path.read_bytes()
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
        f"Content-Type: {mime}\r\n\r\n"
    ).encode()
    body = head + payload + f"\r\n--{boundary}--\r\n".encode()
    import urllib.request

    request = urllib.request.Request(
        f"http://{probe.HOST}:{probe.PORT}/api/v1/files/",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        parsed = json.loads(response.read().decode())
    file_id = parsed.get("id")
    if not file_id:
        raise RuntimeError("file non caricato")
    return file_id


def attached_answer(token: str, prompt: str, file_id: str, name: str, kind: str) -> dict:
    live = probe.LiveSocket(token)
    chat_id, title = probe.new_chat(token)
    try:
        body = {
            "model": probe.MODEL,
            "messages": [
                {
                    "role": "user",
                    "content": prompt,
                    "files": [{"type": kind, "id": file_id, "name": name, "url": f"/api/v1/files/{file_id}/content"}],
                }
            ],
            "files": [{"type": kind, "id": file_id, "name": name}],
            "stream": True,
            "chat_id": chat_id,
            "id": str(uuid.uuid4()),
            "session_id": live.sid,
            "features": {"web_search": False, "memory": False},
            "params": {"temperature": 0},
        }
        started = time.perf_counter()
        status, _payload = probe.http("POST", "/api/chat/completions", body, token, timeout=30)
        live.sock.settimeout(0.4)
        done = False
        deadline = started + 120
        while time.perf_counter() < deadline:
            try:
                packet = live._take()
            except Exception:
                continue
            if packet == "2":
                probe.ws_send(live.sock, "3")
                continue
            _kind, _text, finished = probe.event_view(packet)
            if finished:
                done = True
                break
        content = probe.saved_answer(token, chat_id)
        return {
            "case": name,
            "status": status,
            "done": done,
            "seconds": round(time.perf_counter() - started, 3),
            "content": content[:300],
        }
    finally:
        live.close()
        probe.delete_chat(token, chat_id, title)


def file_case(token: str) -> dict:
    row = probe.ask(
        token,
        "Crea un file di testo chiamato verifica-arc.txt che contenga soltanto VERIFICA-ARC-2309.",
        web=False,
        wait=90,
        tool_ids=["write_file"],
        delete=False,
    )
    text = ""
    try:
        status, payload = probe.http("GET", f"/api/v1/chats/{row['chat_id']}", token=token)
        files = []
        if status == 200 and isinstance(payload, dict):
            messages = ((payload.get("chat") or {}).get("history") or {}).get("messages") or {}
            for message in messages.values():
                if isinstance(message, dict):
                    for item in message.get("files") or []:
                        if isinstance(item, dict) and item.get("id"):
                            files.append(item)
        if files:
            import urllib.request

            request = urllib.request.Request(
                f"http://{probe.HOST}:{probe.PORT}/api/v1/files/{files[0]['id']}/content",
                headers={"Authorization": f"Bearer {token}"},
            )
            with urllib.request.urlopen(request, timeout=20) as response:
                text = response.read().decode(errors="replace")
        row["file_text"] = text.strip()
        row["file_ok"] = text.strip() == "VERIFICA-ARC-2309"
    finally:
        probe.delete_chat(token, row["chat_id"], row["title"])
    row["case"] = "write-file"
    return row


def main() -> int:
    token = probe.sign_in()
    phase = sys.argv[1] if len(sys.argv) > 1 else "stop-web"
    rows = []
    if phase == "stop-web":
        rows = [stop_case(token), web_case(token)]
    elif phase == "file":
        rows = [file_case(token)]
    elif phase == "pdf":
        rows = [
            attached_answer(
                token,
                "Qual è il codice scritto nel documento? Rispondi soltanto con il numero.",
                upload(token, ROOT / "fixtures" / "cassetta.pdf", "application/pdf"),
                "cassetta.pdf",
                "file",
            )
        ]
    elif phase == "image":
        image = ROOT / "output" / "delivery" / "panel.png"
        image.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["swift", str(Path(__file__).with_name("draw.swift")), str(image)], check=True)
        import base64

        encoded = base64.b64encode(image.read_bytes()).decode()
        live = probe.LiveSocket(token)
        chat_id, title = probe.new_chat(token)
        try:
            body = {
                "model": probe.MODEL,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": "Che codice è scritto nell'immagine? Rispondi soltanto con quel codice.",
                            },
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/png;base64,{encoded}"},
                            },
                        ],
                    }
                ],
                "stream": True,
                "chat_id": chat_id,
                "id": str(uuid.uuid4()),
                "session_id": live.sid,
                "features": {"web_search": False, "memory": False},
                "params": {"temperature": 0},
            }
            started = time.perf_counter()
            status, _payload = probe.http("POST", "/api/chat/completions", body, token, timeout=30)
            live.sock.settimeout(0.4)
            done = False
            deadline = started + 90
            while time.perf_counter() < deadline:
                try:
                    packet = live._take()
                except Exception:
                    continue
                if packet == "2":
                    probe.ws_send(live.sock, "3")
                    continue
                _kind, _text, finished = probe.event_view(packet)
                if finished:
                    done = True
                    break
            content = probe.saved_answer(token, chat_id)
            rows = [{
                "case": "image",
                "status": status,
                "done": done,
                "seconds": round(time.perf_counter() - started, 3),
                "content": content[:300],
                "ok": "ARC-4821" in content,
            }]
        finally:
            live.close()
            probe.delete_chat(token, chat_id, title)
    else:
        raise SystemExit("fase sconosciuta")
    for row in rows:
        print(json.dumps({k: row[k] for k in row if k not in {"content", "samples"}}, ensure_ascii=False), flush=True)
        if row.get("content"):
            print("content:", str(row["content"])[:240].replace("\n", " "), flush=True)
    return 0
    token = probe.sign_in()
    for row in (stop_case(token), web_case(token)):
        print(json.dumps({k: row[k] for k in row if k not in {"content", "samples"}}, ensure_ascii=False), flush=True)
        if row.get("content"):
            print("content:", str(row["content"])[:240].replace("\n", " "), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

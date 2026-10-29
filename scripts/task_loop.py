#!/usr/bin/env python3
"""The window talks to this module. The module talks to the local chat.

A turn ends when the assistant message is done, a visible answer is present,
and no tool call is still open. A stop inside the thought, or after a tool
with nothing shown to the user, is not the end of the turn. Tool success is
only a completed tool result, never the wording of the reply. Each step is
written on this Mac. There is a ceiling.
"""

import asyncio
import hashlib
import json
import os
import re
import sys
import time
import urllib.parse
from pathlib import Path

import runtime_diagnostics as diagnostics
import portable_verification as verification
import heavy_model
import literal_input
import developer_runtime
import developer_sessions
import chat_agent
import chat_commands

from file_contract import (requested_file, receipts, FILE_FAILURE, file_instruction,
                           SKILL_ID, SKILL_VERSION, SKILL_INPUT_ERROR, SKILL_UNAVAILABLE, skill_tool_error,
                           skill_input_error, skill_unavailable, skill_payload_matches)
from frontend_prototype import FRONTEND_ID, frontend_prototype
from file_contract import text_export
from rea_intent import rea_request

from reasoning import (
    CANCELLED,
    FAILED,
    apply_request,
    attach_decision,
    extend,
    progress_of,
    status_line,
    resolution,
)

LISTEN = ("127.0.0.1", 47321)
STEP_CEILING = int(os.environ.get("EARENDEL_TASK_STEPS", "6"))
STEP_WAIT = 300
RECALL_BUDGET = int(os.environ.get("EARENDEL_RECALL_BUDGET", "900"))
CONNECT_TIMEOUT = 5
CHAT_TIMEOUT = 20
COMPLETION_TIMEOUT = 300
HEALTH_TIMEOUT = 2
POLL_FIRST = 0.4
POLL_MAX = 2.0
MODULE_VERSION = "2026-09-26.2"
MODULE_REVISION = hashlib.sha256(b"".join(
    (Path(__file__).parent / name).read_bytes()
    for name in ("heavy_model.py", "task_loop.py","literal_input.py", "reasoning.py", "calculator.py", "resident_model.py", "file_contract.py", "frontend_prototype.py", 'rea_intent.py', 'rea_contract.py', 'rea_adapter.py', 'rea_job.py', "developer_intent.py", "developer_brief.py", "chat_agent.py", "chat_commands.py", "developer_data.py","developer_workspace.py", "developer_jobs.py", "developer_context.py", "developer_python_diagnostics.py", "developer_review.py", "developer_review_v2.py", "developer_tools.py", "developer_settings.py", "developer_runtime.py", "developer_projects.py", "developer_preview.py", "developer_sessions.py", "developer_api.py", "developer-support/earendel_macos.rs", "write_file_tool.py", "context_budget.py", "pin-chat-models.py", "runtime_diagnostics.py", "chat_context.py", "portable_verification.py", "verification-fixtures/quick-v1.json", "verification-fixtures/extended-v1.json")
)).hexdigest()
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
COMPLETIONS = {"/api/chat/completions", "/api/v1/chat/completions"}
MODULE_PATH = "/earendel/task-loop"
ACTIVE = {}
# Requests Arc Light is routing right now; shown as progress like any turn.
ROUTING = {}
VERIFICATION = None


def verification_runner():
    global VERIFICATION
    if VERIFICATION is None:
        VERIFICATION = verification.Runner(verification.Backend(sys.modules[__name__]))
    return VERIFICATION


LAST = {"notice": "", "outcome": "", "at": 0.0}
WINDOW_HEADER = "x-earendel-window"

HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "accept-encoding",
}


def upstream():
    raw = os.environ.get("EARENDEL_CHAT_UPSTREAM", "http://127.0.0.1:47322")
    parsed = urllib.parse.urlparse(raw)
    host = parsed.hostname or "127.0.0.1"
    if host not in LOCAL_HOSTS:
        raise SystemExit("Il modulo parla solo con la chat su questo Mac.")
    return host, parsed.port or 47322


def log_path():
    override = os.environ.get("EARENDEL_TASK_LOOP_LOG")
    if override:
        return Path(override)
    return Path.home() / "Library/Application Support/Earendel/task-loop.log"


def record(line):
    # Legacy callers now emit only fixed enums/counts into the bounded store.
    # Never persist raw chat/message IDs, model names, exceptions or tool prose.
    diagnostics.STORE.emit(line if isinstance(line, dict) else {'event': 'error', 'error': 'internal'})


def trace_finish(turn):
    trace = turn.get('diagnostics')
    if trace:
        trace.finish({'risposta': 'succeeded', 'annullata': 'cancelled',
                      'scaduta': 'timed_out', 'fallita': 'failed'}.get(turn.get('outcome'), 'partial'))


def visible(text):
    shown, closed = shown_text(text)
    return re.sub(r"\s+", " ", shown).strip(), closed


def shown_text(text):
    """The visible part of a streamed reply with its line breaks; reasoning blocks removed."""
    if not isinstance(text, str) or not text:
        return "", False
    work = re.sub(r"<think>.*?</think>", " ", text, flags=re.I | re.S)
    work = re.sub(r"<details\b[^>]*>.*?</details>", " ", work, flags=re.I | re.S)
    closed = False
    lowered = work.lower()
    for mark in ("<think>", "<details"):
        index = lowered.rfind(mark)
        if index != -1:
            work = work[:index]
            lowered = work.lower()
            closed = True
    return work.strip(), closed


def prose_of(message):
    prose, closed, _shown = _visible_of(message)
    return prose, closed


def shown_of(message):
    """What the person sees of the reply, formatting kept, to publish when it must be cut."""
    return _visible_of(message)[2]


def _visible_of(message):
    chunks = []
    content = message.get("content")
    if isinstance(content, str):
        chunks.append(content)
    for item in message.get("output") or []:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        for part in item.get("content") or []:
            if isinstance(part, dict) and part.get("type") in ("output_text", "text"):
                chunks.append(part.get("text") or "")
    best = shown = ""
    closed = False
    for chunk in chunks:
        prose, inside = visible(chunk)
        if inside:
            closed = True
        if len(prose) > len(best):
            best, shown = prose, shown_text(chunk)[0]
    return best, closed, shown


def tool_state(message):
    output = [item for item in (message.get("output") or []) if isinstance(item, dict)]
    finished = {}
    for item in output:
        if item.get("type") != "function_call_output" or not item.get("call_id"):
            continue
        if item.get("status") in ("completed", "failed"):
            finished[item.get("call_id")] = item.get("status")
    pending = []
    ran = []
    for item in output:
        if item.get("type") != "function_call":
            continue
        name = item.get("name") or "tool"
        ran.append(name)
        if item.get("status") == "in_progress" or item.get("call_id") not in finished:
            pending.append(name)
    verified = [
        name
        for item in output
        if item.get("type") == "function_call"
        and finished.get(item.get("call_id")) == "completed"
        for name in [item.get("name") or "tool"]
    ]
    return ran, pending, verified


def thought_only(message, prose):
    if prose:
        return False
    content = message.get("content") or ""
    if isinstance(content, str) and ("<think" in content.lower() or "<details" in content.lower()):
        return True
    return any(
        isinstance(item, dict) and item.get("type") == "reasoning" for item in (message.get("output") or [])
    )


def assess(message):
    """Technical end is structured. A sentence is not proof a tool succeeded."""
    prose, closed = prose_of(message or {})
    visible_answer = bool(prose)
    ran, pending, verified = tool_state(message or {})
    if pending:
        reason = "strumento"
    elif ran and not visible_answer:
        reason = "dopo " + ran[-1]
    elif not visible_answer and (closed or thought_only(message or {}, prose)):
        reason = "pensiero"
    elif not visible_answer:
        reason = "vuota"
    else:
        reason = "risposta"
    return {
        "visible": visible_answer,
        "pending": pending,
        "tools": ran,
        "verified": verified,
        "reason": reason,
        "finished": visible_answer and not pending,
    }


def messages_of(payload):
    if not isinstance(payload, dict):
        return {}
    chat = payload.get("chat")
    if isinstance(chat, dict):
        history = chat.get("history") or {}
        if isinstance(history, dict):
            return history.get("messages") or {}
    history = payload.get("history")
    if isinstance(history, dict):
        return history.get("messages") or {}
    return {}


def snapshot(message):
    output = message.get("output") or []
    items = []
    if isinstance(output, list):
        for item in output:
            if not isinstance(item, dict):
                items.append(("raw", repr(item)))
                continue
            items.append(
                (
                    item.get("type"),
                    item.get("call_id"),
                    item.get("name"),
                    item.get("status"),
                    item.get("done"),
                    json.dumps(item.get("output"), sort_keys=True, default=str),
                    json.dumps(item.get("content"), sort_keys=True, default=str),
                )
            )
    return (
        message.get("content") or "",
        message.get("done"),
        json.dumps(message.get("error"), sort_keys=True, default=str),
        tuple(items),
    )


def header_map(head):
    found = {}
    for line in head.split("\r\n")[1:]:
        if ":" not in line:
            continue
        name, value = line.split(":", 1)
        found[name.strip().lower()] = value.strip()
    return found


def request_target(head):
    first = head.split("\r\n", 1)[0]
    parts = first.split(" ")
    if len(parts) < 2:
        return "GET", "/"
    path = parts[1]
    if path.startswith("http://") or path.startswith("https://"):
        path = urllib.parse.urlparse(path).path or "/"
    return parts[0].upper(), path


def content_length(headers):
    try:
        return int(headers.get("content-length", "0"))
    except ValueError:
        return 0


def is_upgrade(headers):
    return "upgrade" in headers.get("connection", "").lower() or headers.get("upgrade", "").lower() == "websocket"


def completion_path(path):
    return urllib.parse.urlparse(path).path in COMPLETIONS


def shown_name(payload):
    try:
        data = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return payload
    if isinstance(data, dict) and isinstance(data.get("name"), str):
        data["name"] = "earendel"
        return json.dumps(data).encode("utf-8")
    return payload


async def read_head(reader):
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = await reader.read(4096)
        if not chunk:
            return data, b""
        data += chunk
        if len(data) > 1024 * 1024:
            raise ValueError("header troppo lungo")
    head, rest = data.split(b"\r\n\r\n", 1)
    return head.decode("iso-8859-1"), rest


async def read_body(reader, headers, rest):
    if "chunked" in headers.get("transfer-encoding", "").lower():
        return await read_chunked(reader, rest)
    length = content_length(headers)
    if length > 32 * 1024 * 1024:
        raise ValueError("corpo troppo lungo")
    while len(rest) < length:
        chunk = await reader.read(length - len(rest))
        if not chunk:
            break
        rest += chunk
    return rest[:length]


def encode_request(method, path, headers, body, host):
    kept = []
    for name, value in headers.items():
        if name in HOP or name in ("host", "content-length"):
            continue
        kept.append(f"{name}: {value}")
    kept.append(f"Host: {host}")
    kept.append("Connection: close")
    if body is not None:
        kept.append(f"Content-Length: {len(body)}")
    lines = [f"{method} {path} HTTP/1.1", *kept, "", ""]
    return "\r\n".join(lines).encode("iso-8859-1") + (body or b"")


async def exchange(method, path, headers, body, timeout=CHAT_TIMEOUT):
    host, port = upstream()
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port),
            CONNECT_TIMEOUT,
        )
    except (asyncio.TimeoutError, OSError):
        return 504, {}, b""
    try:
        writer.write(encode_request(method, path, headers, body, f"{host}:{port}"))
        await asyncio.wait_for(writer.drain(), timeout)
        head, rest = await asyncio.wait_for(read_head(reader), timeout)
        if not head:
            return 502, {}, b""
        status = int(head.split(" ", 2)[1])
        response_headers = header_map(head)
        payload = await asyncio.wait_for(
            read_response_body(reader, response_headers, rest),
            timeout,
        )
        return status, response_headers, payload
    except asyncio.TimeoutError:
        return 504, {}, b""
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass


async def read_response_body(reader, headers, rest):
    if "chunked" in headers.get("transfer-encoding", "").lower():
        return await read_chunked(reader, rest)
    if "content-length" in headers:
        length = content_length(headers)
        while len(rest) < length:
            chunk = await reader.read(length - len(rest))
            if not chunk:
                break
            rest += chunk
        return rest[:length]
    while True:
        chunk = await reader.read(65536)
        if not chunk:
            return rest
        rest += chunk


async def read_chunked(reader, data):
    out = b""
    while True:
        while b"\r\n" not in data:
            chunk = await reader.read(4096)
            if not chunk:
                return out
            data += chunk
        line, data = data.split(b"\r\n", 1)
        size = int(line.split(b";", 1)[0] or b"0", 16)
        if size == 0:
            return out
        while len(data) < size + 2:
            chunk = await reader.read(size + 2 - len(data))
            if not chunk:
                return out + data
            data += chunk
        out += data[:size]
        data = data[size + 2 :]
        if len(out) > 32 * 1024 * 1024:
            raise ValueError("risposta troppo lunga")


def reply(status, body, content_type="application/json"):
    payload = body if isinstance(body, bytes) else body.encode("utf-8")
    head = (
        f"HTTP/1.1 {status}\r\n"
        f"Content-Type: {content_type}\r\n"
        f"Content-Length: {len(payload)}\r\n"
        "Connection: close\r\n"
        "\r\n"
    )
    return head.encode("ascii") + payload


def forward_response(status, headers, payload, length=None):
    kept = []
    for name, value in headers.items():
        if name in HOP or name == "content-length":
            continue
        kept.append(f"{name}: {value}")
    kept.append(f"Content-Length: {len(payload) if length is None else length}")
    kept.append("Connection: close")
    reason = "OK" if status < 400 else "Error"
    text = f"HTTP/1.1 {status} {reason}\r\n" + "\r\n".join(kept) + "\r\n\r\n"
    return text.encode("iso-8859-1") + payload


async def fetch_message(chat_id, message_id, headers):
    status, _response_headers, payload = await exchange(
        "GET",
        f"/api/v1/chats/{chat_id}",
        headers,
        None,
        timeout=CHAT_TIMEOUT,
    )
    if status != 200:
        return None
    try:
        parsed = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    message = messages_of(parsed).get(message_id)
    return message if isinstance(message, dict) else None


def remember(turn):
    trace_finish(turn)
    LAST["notice"] = turn.get("notice") or ""
    LAST["outcome"] = turn.get("outcome") or ""
    LAST["at"] = time.monotonic()


def prepare_completion(raw):
    """Choose reasoning before the chat sees the request."""
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
        return raw
    if not isinstance(body, dict):
        return raw
    # Auxiliary generations can continue for minutes after the visible answer,
    # occupying Ollama's single generation slot across window reopenings.
    background = body.get("background_tasks")
    body["background_tasks"] = {
        **(background if isinstance(background, dict) else {}),
        "title_generation": False, "follow_up_generation": False,
        "tags_generation": False,
    }
    apply_request(body)
    return json.dumps(body, ensure_ascii=False).encode("utf-8")


async def declare_message(chat_id, message_id, headers, text, files=None, preserve_output=False, guard=None, file_event=False):
    """Write the outcome into the saved reply. A wrong or partial text does not stay."""
    if not chat_id or not message_id or not text:
        return False
    status, _response_headers, payload = await exchange(
        "GET",
        f"/api/v1/chats/{urllib.parse.quote(chat_id, safe='')}",
        headers,
        None,
        timeout=CHAT_TIMEOUT,
    )
    if status != 200 or not payload:
        return False
    try:
        parsed = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    chat = parsed.get("chat") if isinstance(parsed, dict) else None
    if not isinstance(chat, dict):
        return False
    messages = (chat.get("history") or {}).get("messages") or {}
    message = messages.get(message_id)
    if not isinstance(message, dict):
        return False
    message["content"] = text
    message["done"] = True
    message["error"] = None
    output = [{"id": message_id, "type": "message", "role": "assistant",
               "status": "completed", "content": [{"type": "output_text", "text": text}]}]
    if preserve_output and message.get('output'):
        # Open WebUI 0.11.4 in WKWebView can retain an empty streamed block
        # even after its final text arrives. A distinct, deterministic final
        # identity remounts that block. Keep reasoning, tool IDs/receipts and
        # every content part intact; no new generation or chat message.
        output = [
            {**item, 'id': f'{message_id}:final:{index}'}
            if item.get('type') == 'message' else item
            for index, item in enumerate(message['output'])
        ]
    if files is not None:
        # Keep proof in history. Replacing a conclusion must not erase tool receipts.
        output = [item for item in message.get('output') or []
                  if item.get('type') in ('function_call', 'function_call_output')] + output
        message['files'] = files
    message["output"] = output
    body = json.dumps({"chat": chat}, ensure_ascii=False).encode("utf-8")
    if guard is not None and guard.get('cancelled'):
        return False
    status, _response_headers, _raw = await exchange(
        "POST",
        f"/api/v1/chats/{urllib.parse.quote(chat_id, safe='')}",
        {**headers, "content-type": "application/json"},
        body,
        timeout=CHAT_TIMEOUT,
    )
    if status != 200:
        return False
    if file_event and files is not None:
        if guard is not None and guard.get('cancelled'):
            return False
        status, _, result = await exchange('POST',
            f"/api/v1/chats/{urllib.parse.quote(chat_id, safe='')}/messages/{urllib.parse.quote(message_id, safe='')}/event",
            {**headers, 'content-type': 'application/json'},
            json.dumps({'type': 'chat:message:files', 'data': {'files': files}}).encode(), timeout=CHAT_TIMEOUT)
        if status != 200 or result.strip() != b'true':
            return False
    # A database update alone never reaches the open WKWebView. Publish the
    # authoritative result through Open WebUI's authenticated event endpoint.
    event = {"type": "chat:completion", "data": {
        "content": text, "output": output, "done": True,
    }}
    if files is not None:
        event['data']['files'] = files
    if guard is not None and guard.get('cancelled'):
        return False
    status, _, result = await exchange(
        "POST",
        f"/api/v1/chats/{urllib.parse.quote(chat_id, safe='')}/messages/{urllib.parse.quote(message_id, safe='')}/event",
        {**headers, "content-type": "application/json"},
        json.dumps(event, ensure_ascii=False).encode(),
        timeout=CHAT_TIMEOUT,
    )
    return status == 200 and result.strip() == b"true"


async def apply_decision(turn, headers, chat_id, message_id, message, decided):
    prose = ""
    if message:
        prose, _closed = prose_of(message)
    text = decided.get("text") or ""
    outcome = decided.get("outcome") or ""
    calculation = turn.get("kind") == "calculation"
    replace = calculation or bool(decided.get("replaced")) or outcome in ("scaduta", "fallita", "annullata")
    accepted = not calculation and outcome == "risposta" and decided.get("accept") and prose == text
    if accepted:
        replace = True
    if replace or (text and prose != text and not decided.get("accept")):
        stopped = await stop_provider(turn)
        if turn.get('cancelled') and outcome == 'risposta':
            return False
        published = stopped and await declare_message(chat_id, message_id, headers, text,
            **({'preserve_output': True} if accepted else {}),
            **({'files': [], 'file_event': True} if (turn.get('file_contract') or {}).get('skill_id') and outcome != 'risposta' else {}))
        if not published:
            outcome = "fallita"
            text = "Non sono riuscito ad aggiornare la risposta. Riprova in una nuova chat."
        if outcome != "risposta":
            turn["cancelled"] = True
    turn["outcome"] = outcome
    turn["phase"] = outcome or turn.get("phase") or ""
    turn["notice"] = "" if outcome == "risposta" else decided.get("notice") or text
    turn["settled"] = True
    remember(turn)
    return outcome == decided.get("outcome")


def note_phase(turn, message, prose):
    view = assess(message) if message else empty_view()
    if view["pending"]:
        turn["phase"] = "strumento"
    elif message and not prose and thought_only(message, prose):
        turn["phase"] = "pensiero"
    elif turn.get("kind") == "calculation":
        turn["phase"] = "calcolo"
    elif turn.get("phase") not in ("scaduta", "annullata", "fallita", "risposta"):
        turn["phase"] = "attesa"
    if turn.get('diagnostics'):
        turn['diagnostics'].observe(turn['phase'], message or {}, prose)
    return view


async def file_attempt_finished(chat_id, headers, turn):
    """A persisted reply is terminal only after this attempt's tasks finish."""
    tasks = turn.get('file_attempt_tasks')
    remaining = turn.get('deadline', time.monotonic()) - time.monotonic()
    if not tasks or remaining <= 0:
        return False
    try:
        status, _, raw = await exchange('GET',
            f'/api/tasks/chat/{urllib.parse.quote(chat_id, safe="")}',
            headers, None, timeout=min(3, remaining))
        value = json.loads(raw)
        active = value.get('task_ids') if isinstance(value, dict) else None
        if status != 200 or not isinstance(active, list) or any(
                not isinstance(task, str) or not task for task in active):
            return False
        return set(tasks).isdisjoint(active)
    except (OSError, ValueError, TypeError, asyncio.TimeoutError):
        return False


async def wait_message(chat_id, message_id, headers, previous, turn):
    saw_change = previous is None
    fallback = time.monotonic() + STEP_WAIT
    pause = POLL_FIRST
    while True:
        if turn.get("cancelled"):
            return None
        # Read once more after the limit: the reply is judged on what streamed until then.
        late = time.monotonic() >= turn.get("deadline", fallback)
        message = await fetch_message(chat_id, message_id, headers)
        if message:
            if message.get("error"):
                turn["error"] = True
                return message
            prose, _closed = prose_of(message)
            view = note_phase(turn, message, prose)
            turn["shown"] = shown_of(message)
            if thought_only(message, prose):
                turn["thought_seen"] = True
            extend(turn, prose, time.monotonic())
            late = late and time.monotonic() >= turn.get("deadline", fallback)
            if turn.get('file_contract') and message.get('done') is True and not view['pending']:
                if await file_attempt_finished(chat_id, headers, turn):
                    # Fetch after the task-status observation: the earlier read
                    # may predate this attempt's final persisted output.
                    final = await fetch_message(chat_id, message_id, headers)
                    if final and final.get('done') is True and not assess(final)['pending']:
                        return final
            ready = view["finished"] and message.get("done") is True
            decided = resolution(turn, prose, ready, time.monotonic())
            if decided and not decided["wait"]:
                message["_earendel"] = decided
                return message
            current = snapshot(message)
            if previous is not None and current != previous:
                saw_change = True
                pause = POLL_FIRST
            if saw_change and message.get("done") is True and decided and decided.get("accept"):
                message["_earendel"] = decided
                return message
        if late:
            return None
        await asyncio.sleep(max(0, min(pause, turn.get("deadline", fallback) - time.monotonic())))
        pause = min(POLL_MAX, pause * 1.5)


def step_line(chat_id, model, step, view, action, message_id="", started=None, images=0, image_bytes=0):
    # Keep the compatibility call sites but discard all caller-supplied strings.
    event = {'event': 'step', 'step': step}
    if action in ('TimeoutError', 'CancelledError', 'errore', 'stop-failed') or action.endswith('Error'):
        event.update(event='error', error='timeout' if action == 'TimeoutError' else 'upstream')
    return event


def continuation_body(body, chat_id, message_id):
    """Keep the identifiers Open WebUI uses to reload tool results."""
    follow = dict(body)
    follow["chat_id"] = chat_id
    follow["assistant_message_id"] = message_id
    if not follow.get("id"):
        follow["id"] = message_id
    return follow


async def verify_file_message(message, contract, headers):
    """Receipt + authorized bytes + metadata. Old attachments and prose are not proof."""
    proofs = receipts(message)
    if not proofs:
        return None
    cards = []
    for proof in proofs:
        card = proof['file']
        name = card.get('name') or ''
        if contract.get('skill_id') and (
                contract.get('skill_error') or name != contract['name']
                or proof.get('skill_id') != contract['skill_id'] or proof.get('skill_version') != contract['skill_version']
                or card.get('content_type') != ('text/html' if contract['skill_id'] == FRONTEND_ID else 'text/plain')):
            return None
        if not name.lower().endswith(contract['suffix']):
            return None
        file_id = urllib.parse.quote(str(card['id']), safe='')
        status, _, raw = await exchange('GET', f'/api/v1/files/{file_id}', headers, None)
        if status != 200:
            return None
        try:
            metadata = json.loads(raw)
        except ValueError:
            return None
        meta = metadata.get('meta') or {}
        if metadata.get('filename') != name or meta.get('size') != card.get('size'):
            return None
        if meta.get('content_type') != card.get('content_type'):
            return None
        status, _, payload = await exchange('GET', f'/api/v1/files/{file_id}/content', headers, None)
        if (status != 200 or len(payload) != card.get('size')
                or hashlib.sha256(payload).hexdigest() != proof['sha256']):
            return None
        if contract['suffix'] == '.pdf' and not (payload.startswith(b'%PDF-') and payload.rstrip().endswith(b'%%EOF')):
            return None
        if contract.get('skill_id') and not skill_payload_matches(payload, contract):
            return None
        cards.append(card)
    # This action contract is one artifact; a retry may not add another.
    return cards if len(cards) == 1 else None


async def finish_file(turn, headers, chat_id, message_id, message):
    skill = bool(turn['file_contract'].get('skill_id'))
    if skill:
        remaining = turn['deadline'] - time.monotonic()
        if remaining <= 0:
            return False
        try:
            cards = await asyncio.wait_for(verify_file_message(message, turn['file_contract'], headers), remaining)
        except asyncio.TimeoutError:
            return False
    else:
        cards = await verify_file_message(message, turn['file_contract'], headers)
    if turn.get('diagnostics'):
        turn['diagnostics'].emit('artifact', tool='write_file', tool_outcome='verified' if cards is not None else 'failed')
    if cards is None:
        return False
    if turn.get('cancelled'):
        return True
    text = f"Creato nella chat: {cards[0]['name']}. Usa Scarica per scegliere dove salvarlo sul Mac."
    stopped = await stop_provider(turn)
    if turn.get('cancelled'):
        return True
    if skill and time.monotonic() >= turn['deadline']:
        return False
    published = stopped and await declare_message(chat_id, message_id, headers, text, files=cards,
                                                   **({'guard': turn, 'file_event': True} if skill else {}))
    if turn.get('cancelled'):
        return True
    if skill and not published and turn.get('diagnostics'):
        turn['diagnostics'].emit('error', skill_reason='publication_failed')
    if skill and not published:
        # Persist the truthful failure too, even if a disconnected client cannot
        # receive events. Keep the proof for a later same-ID revalidation.
        await declare_message(chat_id, message_id, headers, FILE_FAILURE, files=[], file_event=True)
    turn.update(outcome='risposta' if published else 'fallita', settled=True,
                phase='risposta' if published else 'fallita', notice='' if published else FILE_FAILURE)
    remember(turn)
    return True


async def recall(body, headers, chat_id, message_id, model, turn):
    auth = {
        name: value
        for name, value in headers.items()
        if name in ("authorization", "cookie", "content-type")
    }
    previous = None
    completed = False
    started = time.monotonic()
    if turn.get('file_contract'):
        turn['file_attempt_tasks'] = set(turn.get('provider_tasks') or [])

    def line(step, view, action):
        if turn.get('diagnostics'):
            turn['diagnostics'].emit('step', step=step)

    try:
        for step in range(1, STEP_CEILING + 1):
            if turn.get("cancelled"):
                line(step, empty_view(), "stop")
                return
            now = time.monotonic()
            if now >= turn.get("deadline", started + RECALL_BUDGET) or now - started > RECALL_BUDGET:
                decided = resolution(turn, "", False, max(now, turn.get("deadline", now)))
                await apply_decision(turn, auth, chat_id, message_id, None, decided)
                line(step, empty_view(), turn.get("outcome") or "scaduta")
                return
            message = await wait_message(chat_id, message_id, auth, previous, turn)
            if turn.get("cancelled"):
                line(step, empty_view(), "stop")
                return
            if not message:
                decided = resolution(turn, "", False, time.monotonic())
                if not decided.get("wait"):
                    await apply_decision(turn, auth, chat_id, message_id, None, decided)
                    line(step, empty_view(), turn.get("outcome") or "scaduta")
                else:
                    line(step, empty_view(), "attesa")
                return
            if message.get("error"):
                turn["error"] = True
                prose, _closed = prose_of(message)
                decided = resolution(turn, prose, False, time.monotonic())
                if decided.get("wait"):
                    decided = {"outcome": "fallita", "text": FAILED, "accept": False, "wait": False, "replaced": True}
                await apply_decision(turn, auth, chat_id, message_id, message, decided)
                line(step, empty_view(), "errore")
                return
            if turn.get('file_contract'):
                if await finish_file(turn, auth, chat_id, message_id, message):
                    line(step, assess(message), turn['outcome'])
                    return
                # A successful write with a broken attachment must never be written again.
                skill = turn['file_contract'].get('skill_id')
                if skill and time.monotonic() >= turn['deadline']:
                    await apply_decision(turn, auth, chat_id, message_id, message,
                        resolution(turn, '', False, time.monotonic()))
                    return
                reason = skill_tool_error(message) if skill else None
                tool_result = any(i.get('type') == 'function_call_output' for i in message.get('output', []) if isinstance(i, dict))
                if receipts(message) or step >= 2 or (skill and tool_result):
                    if skill and turn.get('diagnostics'):
                        turn['diagnostics'].emit('error', skill_reason=reason or ('verification_failed' if receipts(message) else 'missing_artifact'))
                    decided = {'outcome': 'fallita', 'text': FILE_FAILURE, 'accept': False,
                               'wait': False, 'replaced': True}
                    await apply_decision(turn, auth, chat_id, message_id, message, decided)
                    line(step, assess(message), 'file-non-verificato')
                    return
                # One recovery in the same user turn, with the same message ID/idempotency key.
                previous = snapshot(message)
                follow = continuation_body(body, chat_id, message_id)
                follow['messages'] = list(follow.get('messages') or []) + [
                    {'role': 'system', 'content': file_instruction(turn['file_contract'])}]
                status, _, raw = await exchange('POST', '/api/chat/completions',
                    {**auth, 'content-type': 'application/json'}, json.dumps(follow).encode(),
                    timeout=max(1, int(turn['deadline'] - time.monotonic())))
                if status >= 400:
                    turn['error'] = True
                    await apply_decision(turn, auth, chat_id, message_id, message,
                        resolution(turn, '', False, time.monotonic()))
                    return
                parsed = json.loads(raw)
                task_ids = parsed.get('task_ids') if isinstance(parsed, dict) else None
                correction_tasks = set(task_ids) if isinstance(task_ids, list) and all(
                    isinstance(task, str) and task for task in task_ids) else set()
                turn['file_attempt_tasks'] = correction_tasks
                turn['provider_tasks'].update(correction_tasks)
                line(step, assess(message), 'file-riprova')
                continue
            decided = message.pop("_earendel", None)
            view = assess(message)
            if decided and not decided["wait"]:
                await apply_decision(turn, auth, chat_id, message_id, message, decided)
                completed = decided.get("accept") and decided.get("outcome") == "risposta"
                line(step, view, turn.get("outcome") or "fine")
                return
            if view["finished"]:
                completed = True
                turn["settled"] = True
                turn["outcome"] = "risposta"
                turn["phase"] = "risposta"
                turn["notice"] = ""
                remember(turn)
                line(step, view, "fine")
                return
            if step == STEP_CEILING:
                prose, _closed = prose_of(message)
                when = turn.get("deadline", time.monotonic())
                decided = resolution(turn, prose, False, when)
                await apply_decision(turn, auth, chat_id, message_id, message, decided)
                line(step, view, turn.get("outcome") or "tetto")
                return
            line(step, view, "continua")
            previous = snapshot(message)
            payload = json.dumps(continuation_body(body, chat_id, message_id), ensure_ascii=False).encode("utf-8")
            status, _response_headers, raw = await exchange(
                "POST",
                "/api/chat/completions",
                {**auth, "content-type": "application/json"},
                payload,
                timeout=min(COMPLETION_TIMEOUT, max(1, int(turn.get("deadline", time.monotonic() + COMPLETION_TIMEOUT) - time.monotonic()))),
            )
            if status >= 400:
                turn["error"] = True
                prose, _closed = prose_of(message)
                decided = resolution(turn, prose, False, time.monotonic())
                if decided.get("wait"):
                    decided = {"outcome": "fallita", "text": FAILED, "accept": False, "wait": False, "replaced": True}
                await apply_decision(turn, auth, chat_id, message_id, message, decided)
                line(step, view, "errore")
                return
            try:
                parsed = json.loads(raw.decode("utf-8")) if raw else {}
            except (UnicodeDecodeError, json.JSONDecodeError):
                parsed = {}
            if isinstance(parsed, dict) and parsed.get("chat_id"):
                chat_id = parsed["chat_id"]
                turn["chat_id"] = chat_id
            if isinstance(parsed, dict):
                for task_id in parsed.get("task_ids") or []:
                    if isinstance(task_id, str):
                        turn["provider_tasks"].add(task_id)
    except asyncio.CancelledError:
        if turn.get("outcome") != "risposta":
            turn["outcome"] = "annullata"
            turn["phase"] = "annullata"
            turn["notice"] = CANCELLED
            remember(turn)
        turn["settled"] = True
        line(0, empty_view(), "stop")
        if (turn.get('file_contract') or {}).get('skill_id'):
            await stop_provider(turn)
            await declare_message(chat_id, message_id, auth, CANCELLED, files=[], file_event=True)
        raise
    finally:
        if not turn.get("settled") and not turn.get("cancelled"):
            # A watcher timeout must stop the provider and say so.
            turn["cancelled"] = True
            turn["outcome"] = turn.get("outcome") or "fallita"
            turn["phase"] = turn.get("phase") or "fallita"
            if not turn.get("notice"):
                decided = resolution(turn, "", False, time.monotonic())
                turn["notice"] = decided.get("notice") or decided.get("text") or ""
            remember(turn)
            await stop_provider(turn)


def empty_view():
    return {"visible": False, "pending": [], "tools": [], "verified": [], "reason": "attesa"}


def turn_busy(turn):
    if turn and turn.get('rea_cleanup_blocked'):
        return True
    if turn and (turn.get('developer_contract') or turn.get('chat_command')):
        task = turn.get('task')
        return bool(turn.get('pending_forward') or (task is not None and not task.done()))
    if not turn or turn.get("cancelled"):
        return False
    if turn.get("pending_forward"):
        return True
    task = turn.get("task")
    return task is not None and not task.done()


def auth_from(headers):
    if not isinstance(headers, dict):
        return {}
    return {
        name: value
        for name, value in headers.items()
        if name in ("authorization", "cookie")
    }


def begin_turn(message_id, chat_id, headers=None):
    """Claim a message before any generation is forwarded. One owner, no await."""
    if not message_id:
        return True, None
    current = ACTIVE.get(message_id)
    if turn_busy(current):
        return False, current
    turn = {
        "cancelled": False,
        "provider_tasks": set(),
        "task": None,
        "pending_forward": True,
        "chat_id": chat_id or "",
        "message_id": message_id,
        "forward_event": asyncio.Event(),
        "forward_result": None,
        "auth": auth_from(headers),
        "window_id": (headers or {}).get(WINDOW_HEADER, ""),
        "stopped_event": asyncio.Event(),
        "started_at": time.monotonic(),
        "phase": "inoltro",
        "outcome": "",
        "notice": "",
        "kind": "",
        "verified": "",
        "settled": False,
    }
    ACTIVE[message_id] = turn
    return True, turn


def publish_forward(message_id, turn, result, keep):
    turn["forward_result"] = result
    turn["pending_forward"] = False
    turn["forward_event"].set()
    if not keep and ACTIVE.get(message_id) is turn and turn.get("task") is None:
        ACTIVE.pop(message_id, None)


def ids_of(raw):
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
        return "", "", None
    if not isinstance(body, dict):
        return "", "", None
    message_id = body.get("assistant_message_id") or body.get("id") or ""
    chat_id = body.get("chat_id") or ""
    if not isinstance(message_id, str):
        message_id = ""
    if not isinstance(chat_id, str):
        chat_id = ""
    return message_id, chat_id, body


def schedule(body, headers, chat_id, message_id, model, task_ids):
    if not message_id:
        return
    incoming = {task_id for task_id in task_ids if isinstance(task_id, str)}
    current = ACTIVE.get(message_id)
    if current and current.get("task") and not current["task"].done():
        current["provider_tasks"].update(incoming)
        if chat_id:
            current["chat_id"] = chat_id
        record(step_line(chat_id, model, 0, empty_view(), "gia"))
        return
    turn = current or {
        "cancelled": False,
        "provider_tasks": set(),
        "task": None,
        "pending_forward": False,
        "chat_id": chat_id or "",
        "forward_event": asyncio.Event(),
        "forward_result": None,
    }
    turn["pending_forward"] = False
    turn["provider_tasks"].update(incoming)
    if chat_id:
        turn["chat_id"] = chat_id
    turn["message_id"] = message_id
    turn["auth"] = auth_from(headers) or turn.get("auth") or {}
    turn["window_id"] = (headers or {}).get(WINDOW_HEADER, turn.get("window_id", ""))
    if isinstance(body, dict) and not turn.get("deadline"):
        attach_decision(turn, body, time.monotonic())
    task = asyncio.create_task(recall(body, headers, chat_id, message_id, model, turn))
    turn["task"] = task
    ACTIVE[message_id] = turn

    def finished(done):
        trace_finish(turn)
        turn["pending_forward"] = False
        if ACTIVE.get(message_id) is turn:
            ACTIVE.pop(message_id, None)
        if done.cancelled():
            return
        error = done.exception()
        if error:
            record(step_line(chat_id, model, 0, empty_view(), type(error).__name__))

    task.add_done_callback(finished)


def stop_target(method, path):
    if method != "POST":
        return None
    parsed = urllib.parse.urlparse(path).path
    if parsed.startswith("/api/tasks/stop/"):
        task_id = urllib.parse.unquote(parsed.rsplit("/", 1)[-1])
        return ("task", task_id) if task_id else None
    marker = "/api/tasks/chat/"
    if parsed.startswith(marker) and parsed.endswith("/stop"):
        chat_id = urllib.parse.unquote(parsed[len(marker) : -len("/stop")])
        return ("chat", chat_id) if chat_id else None
    return None


async def stop_provider(turn):
    """Stop only the upstream tasks claimed by this turn; never the user's other work."""
    if turn.get('developer_contract'):
        return await developer_runtime.stop_owned(turn)
    if turn.get('chat_command'):
        return await chat_commands.stop(turn)
    auth = turn.get("auth") or {}
    tasks = list(turn.get("provider_tasks") or [])
    chat_id = turn.get("chat_id") or ""
    paths = ([f"/api/tasks/chat/{urllib.parse.quote(chat_id, safe='')}/stop"]
             if chat_id else [f"/api/tasks/stop/{urllib.parse.quote(t, safe='')}" for t in tasks])
    if not paths or not auth:
        return False
    async def stop(path):
        try:
            status, _, raw = await exchange("POST", path, auth, b"{}", timeout=5)
            payload = json.loads(raw) if raw else {}
            return status == 200 and payload.get("status") is True
        except (OSError, ValueError, asyncio.TimeoutError):
            return False
    result = all(await asyncio.gather(*(stop(path) for path in paths)))
    if turn.get('diagnostics'):
        turn['diagnostics'].emit('stop', stop_acknowledged=result)
    turn["stop_ok"] = result
    if turn.get("stopped_event"):
        turn["stopped_event"].set()
    return result


async def stop_window(window_id):
    """Cancel this window, including a completion still waiting for its task IDs."""
    turns = [turn for turn in list(ACTIVE.values()) if turn.get("window_id") == window_id]
    for turn in turns:
        turn["cancelled"] = True
        if turn.get("outcome") != "risposta":
            turn["outcome"] = "annullata"
            turn["phase"] = "annullata"
            turn["notice"] = CANCELLED
            remember(turn)
        task = turn.get("task")
        if task and not task.done() and not task.cancelling() and not turn.get('developer_cleanup'):
            task.cancel()

    # Mark cancellation before yielding: a late provider acknowledgement must
    # not become successful while a preview is shutting down.
    await asyncio.to_thread(developer_sessions.sessions().stop_window, window_id)

    async def finish(turn):
        if turn.get("pending_forward"):
            # single_forward will stop the provider after its late acknowledgement.
            try:
                await asyncio.wait_for(turn["stopped_event"].wait(), 7)
            except asyncio.TimeoutError:
                return False
            return turn.get("stop_ok", False)
        stopped = await stop_provider(turn)
        if turn.get("outcome") == "annullata":
            await declare_message(
                turn.get("chat_id") or "",
                turn.get("message_id") or "",
                turn.get("auth") or {},
                CANCELLED,
                **({'files': [], 'file_event': True} if (turn.get('file_contract') or {}).get('skill_id') else {}),
            )
        return stopped

    results = await asyncio.gather(*(finish(turn) for turn in turns))
    ok = all(results)
    record(step_line("-", "-", 0, empty_view(), "stop" if ok else "stop-failed"))
    return {"stopped": ok, "turns": len(turns)}


def cancel_turns(kind, value):
    stopped = []
    for key, turn in list(ACTIVE.items()):
        matched = (kind == "chat" and turn.get("chat_id") == value) or (
            kind == "task" and value in turn["provider_tasks"]
        )
        if not matched:
            continue
        turn["cancelled"] = True
        if turn.get("outcome") != "risposta":
            turn["outcome"] = "annullata"
            turn["phase"] = "annullata"
            turn["notice"] = CANCELLED
            remember(turn)
        task = turn.get("task")
        if task and not task.done() and not task.cancelling() and not turn.get('developer_cleanup'):
            task.cancel()
        stopped.append(key)
    return stopped


def pin_chat_model(raw):
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return
    model = body.get("model") if isinstance(body, dict) else ""
    if not isinstance(model, str) or not model:
        return
    script = Path(__file__).with_name("resident_model.py")
    if not script.is_file():
        return
    try:
        import subprocess

        subprocess.Popen(
            [sys.executable, str(script), "note", model],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        record(
            step_line("-", "-", 0, empty_view(), "errore")
        )


async def single_forward(raw, sender, headers=None, watch=True, trace=None):
    """Forward one generation for a message. A second caller waits and does not send."""
    message_id, chat_id, body = ids_of(raw)
    owned, turn = begin_turn(message_id, chat_id, headers)
    trace = trace or diagnostics.Trace(body)
    if owned and turn is not None:
        turn['diagnostics'] = trace
    if owned and turn is not None and isinstance(body, dict) and not turn.get("deadline"):
        attach_decision(turn, body, time.monotonic())
    if not owned:
        incoming = requested_file(body or {})
        if (incoming and incoming.get('skill_id')) or (turn.get('file_contract') or {}).get('skill_id'):
            if incoming != turn.get('file_contract') or auth_from(headers) != turn.get('auth'):
                trace.emit('error', skill_reason='input_mismatch')
                trace.finish('failed')
                return (409, {}, json.dumps({'detail': 'Questa richiesta è già in corso con altri dati.'}).encode()), False
        trace.emit('duplicate')
        trace.finish('replayed')
        await turn["forward_event"].wait()
        return turn["forward_result"], False
    operation = 'file' if turn and turn.get('file_contract') else (turn or {}).get('kind', 'unknown')
    trace.emit('phase', phase='forwarding', operation=operation)
    try:
        status, response_headers, payload = await sender()
        trace.emit('forward', http_status=status)
    except asyncio.CancelledError:
        trace.finish('cancelled')
        if turn:
            publish_forward(message_id, turn, (502, {}, b''), False)
        raise
    except Exception as error:
        trace.emit('error', error='timeout' if isinstance(error, TimeoutError) else 'upstream')
        trace.finish('timed_out' if isinstance(error, TimeoutError) else 'failed')
        if turn:
            publish_forward(message_id, turn, (502, {}, b""), False)
        raise
    parsed = {}
    decoded = True
    try:
        parsed = json.loads(payload.decode("utf-8")) if payload else {}
    except (UnicodeDecodeError, json.JSONDecodeError):
        decoded = False
        parsed = {}
    if not isinstance(parsed, dict):
        parsed = {}
    response_chat = parsed.get("chat_id") or ""
    if not response_chat and isinstance(body, dict):
        response_chat = body.get("chat_id") or ""
    task_ids = parsed.get("task_ids") or []
    if not isinstance(task_ids, list):
        task_ids = []
    keep = (
        watch
        and status < 400
        and bool(message_id)
        and bool(response_chat)
        and bool(task_ids)
        and not (turn and turn.get("cancelled"))
    )
    if turn and response_chat:
        turn["chat_id"] = response_chat
    if turn:
        turn["provider_tasks"].update(t for t in task_ids if isinstance(t, str))
        if turn.get("cancelled"):
            if status < 400:
                await stop_provider(turn)
            else:
                turn["stop_ok"] = True
                turn["stopped_event"].set()
        publish_forward(
            message_id,
            turn,
            (status, response_headers, payload),
            keep,
        )
    if keep and isinstance(body, dict):
        schedule(
            body,
            headers or {},
            response_chat,
            message_id,
            body.get("model") or "",
            task_ids,
        )
    elif status < 400 and not decoded:
        record(step_line("-", "-", 0, empty_view(), "diretto"))
    if not keep:
        if turn and turn.get('cancelled'):
            trace.finish('cancelled')
        else:
            trace.finish('failed' if status >= 400 else 'unobservable')
    return (status, response_headers, payload), True


def image_facts(raw):
    """Counts attached images. Does not keep their bytes."""
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
        return 0, 0
    if not isinstance(body, dict):
        return 0, 0
    count = 0
    size = 0
    for message in body.get("messages") or []:
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        if isinstance(content, list):
            for item in content:
                if not isinstance(item, dict) or item.get("type") not in ("image_url", "input_image"):
                    continue
                image = item.get("image_url")
                url = image.get("url") if isinstance(image, dict) else image if isinstance(image, str) else ""
                count += 1
                size += len(url or "")
        for file in message.get("files") or []:
            if not isinstance(file, dict):
                continue
            if file.get("type") == "image" or str(file.get("content_type") or "").startswith("image/"):
                count += 1
                size += len(str(file.get("url") or ""))
    return count, size


async def file_context(raw, headers):
    """Resolve elliptical requests from the saved branch used by the native client."""
    message_id, chat_id, body = ids_of(raw)
    if not body or not chat_id or not isinstance(body.get('user_message'), dict):
        return raw
    direct = body['user_message']
    text = str(direct.get('content') or '')
    if not re.search(r'\b(?:salvalo|esportalo|crealo|fallo|save it|export it|create it)\b', text, re.I):
        return raw
    status, _, payload = await exchange('GET', f'/api/v1/chats/{urllib.parse.quote(chat_id, safe="")}', headers, None)
    if status != 200:
        return raw
    try:
        saved = messages_of(json.loads(payload))
    except ValueError:
        return raw
    branch, visited = [], set()
    parent = direct.get('parentId')
    while parent and parent not in visited and parent in saved:
        visited.add(parent)
        item = saved[parent]
        branch.append({'role': item.get('role'), 'content': item.get('content') or ''})
        parent = item.get('parentId')
    body['messages'] = [m for m in body.get('messages') or [] if m.get('role') == 'system'] + list(reversed(branch))
    return json.dumps(body, ensure_ascii=False).encode()


async def handle_completion(writer, path, headers, raw):
    # A skill being drafted after the last job yields to any new request: one model job at a time (M1.24).
    await developer_runtime.yield_learning()
    # Fail closed before file/context tools, residency or provider dispatch.
    _, _, requested = ids_of(raw)
    if isinstance(requested, dict) and requested.get('model') == heavy_model.MODEL:
        availability = await asyncio.to_thread(heavy_model.status)
        if availability['installed'] is not True:
            writer.write(reply(409, json.dumps({'detail': 'Arc Heavy non disponibile. Apri Arc Heavy nell’area modelli per scaricarlo; Light e Medium restano utilizzabili.'})))
            await writer.drain()
            return
    runner = verification_runner()
    if runner.backend.unsafe and not await runner.backend.stop():
        writer.write(reply(409, json.dumps({'detail':'Arresto della verifica non confermato. Riprova tra poco.'})))
        await writer.drain()
        return
    if runner.busy:
        stopped = await runner.stop('user_activity')
        if runner.task:
            try: await asyncio.wait_for(asyncio.shield(runner.task), 12)
            except asyncio.TimeoutError: stopped = False
        if not stopped or runner.backend.unsafe:
            writer.write(reply(409, json.dumps({'detail':'La verifica sta ancora arrestando il proprio lavoro. Riprova tra poco.'})))
            await writer.drain()
            return
    _, _, body = ids_of(raw)
    trace = diagnostics.Trace(body)
    async def sampled():
        data = await asyncio.to_thread(diagnostics.sample, trace.model)
        data.pop('event', None)
        trace.emit('sample', **data)
    asyncio.create_task(sampled())
    try:
        await complete_traced(writer, path, headers, raw, trace)
    except asyncio.CancelledError:
        trace.finish('cancelled')
        raise
    except Exception as error:
        trace.emit('error', error='timeout' if isinstance(error, TimeoutError) else 'upstream')
        trace.finish('timed_out' if isinstance(error, TimeoutError) else 'failed')
        raise


async def skill_readiness(body, headers):
    """Read actual installed support; repository code alone never advertises readiness."""
    import importlib.util
    spec = importlib.util.spec_from_file_location('earendel_skill_pins', Path(__file__).with_name('pin-chat-models.py'))
    pins = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pins)
    if body.get('model') not in pins.CHAT_MODELS or not auth_from(headers):
        return False
    try:
        for endpoint, expected in (
                ('/api/v1/auths/', None),
                ('/api/v1/tools/id/write_file', pins.file_tool_source()),
                ('/api/v1/functions/id/context_budget', pins.budget_source())):
            status, _, payload = await exchange('GET', endpoint, headers, None, timeout=3)
            data = json.loads(payload)
            if status != 200 or not isinstance(data, dict) or (expected is not None and data.get('content') != expected):
                return False
        status, _, payload = await exchange('GET', '/api/v1/models/model?id=' + urllib.parse.quote(body['model'], safe=''), headers, None, timeout=3)
        data = json.loads(payload)
        meta = data.get('meta') or {}
        # Existing Arc models disable other builtins. Fail closed on config drift,
        # rather than mutating a shared model or adding a new execution framework.
        if (status != 200 or meta.get('builtinTools') != pins.model_body(body['model'], True, True)['meta']['builtinTools']
                or meta.get('knowledge') or meta.get('skillIds')
                or data.get('params', {}).get('function_calling') != 'native'):
            return False
        sample = await asyncio.to_thread(diagnostics.sample, body['model'])
        return sample.get('service_available') is True and sample.get('model_downloaded') is True
    except (OSError, ValueError, TypeError, AttributeError, asyncio.TimeoutError):
        return False


async def persist_skill_rejection(body, headers, detail):
    """Keep a native host rejection connected without dispatching a provider.

    Only an existing owned chat is supported: a first-turn HTTP400 cannot
    teach the native client a newly provisioned chat ID. Never invent IDs or
    repair an unknown parent by reparenting the turn.
    """
    message_id, chat_id, _ = ids_of(json.dumps(body).encode())
    user = body.get('user_message')
    auth = auth_from(headers)
    if (not chat_id or not message_id or not any(auth.values()) or not isinstance(user, dict)
            or not isinstance(user.get('id'), str) or not user['id'] or user['id'] == message_id
            or user.get('role') != 'user' or not isinstance(user.get('content'), str)
            or not isinstance(user.get('parentId'), str) or not user['parentId']
            or user['parentId'] in (user['id'], message_id)):
        return False
    model = body.get('model')
    if not isinstance(model, str) or not model:
        return False
    path = '/api/v1/chats/' + urllib.parse.quote(chat_id, safe='')
    # Share the admission lock with Developer/REA persistence; no inference or
    # workspace work is admitted inside this short authenticated transaction.
    async with developer_runtime.ADMISSION:
        try:
            status, _, payload = await exchange('GET', '/api/v1/auths/', auth, None, timeout=3)
            account = json.loads(payload) if status == 200 else None
            if not isinstance(account, dict) or not isinstance(account.get('id'), str) or not account['id']:
                return False
            status, _, payload = await exchange('GET', path, auth, None, timeout=3)
            saved = json.loads(payload) if status == 200 else None
            if not isinstance(saved, dict) or saved.get('user_id') != account['id']:
                return False
            chat = saved.get('chat')
            history = chat.get('history') if isinstance(chat, dict) else None
            messages = history.get('messages') if isinstance(history, dict) else None
            if not isinstance(messages, dict):
                return False
            # An existing parent must lead all the way to a saved root. This
            # rejects cycles and already-broken branches instead of hiding them.
            parent, seen = user['parentId'], {user['id'], message_id}
            while parent is not None:
                node = messages.get(parent) if isinstance(parent, str) else None
                if parent in seen or not isinstance(node, dict) or node.get('id') != parent:
                    return False
                seen.add(parent)
                if node.get('role') not in ('user', 'assistant') or 'parentId' not in node:
                    return False
                parent = node['parentId']
            if messages[user['parentId']].get('role') != 'assistant':
                return False
            existing_user = messages.get(user['id'])
            if existing_user is not None and (not isinstance(existing_user, dict) or any(
                    existing_user.get(key) != user.get(key) for key in ('id','role','content','parentId'))):
                return False
            error = {'content': detail}
            existing_reply = messages.get(message_id)
            if existing_reply is not None and (not isinstance(existing_reply, dict)
                    or existing_reply.get('id') != message_id or existing_reply.get('role') != 'assistant'
                    or existing_reply.get('parentId') != user['id'] or existing_reply.get('content')
                    or existing_reply.get('output') or existing_reply.get('files')
                    or existing_reply.get('error') not in (None, error)
                    or (existing_reply.get('done') and existing_reply.get('error') != error)):
                return False
            for node in (messages[user['parentId']], existing_user, existing_reply):
                if node is not None and (not isinstance(node.get('childrenIds', []), list)
                        or any(not isinstance(child, str) for child in node.get('childrenIds', []))):
                    return False
            user_node = dict(existing_user if existing_user is not None else user)
            # Client-provided sibling IDs have no authority over saved history.
            user_children = list(existing_user.get('childrenIds') or []) if existing_user else []
            if message_id not in user_children:
                user_children.append(message_id)
            user_node['childrenIds'] = user_children
            parent_node = messages[user['parentId']]
            parent_children = list(parent_node.get('childrenIds') or [])
            if user['id'] not in parent_children:
                parent_children.append(user['id'])
            parent_node['childrenIds'] = parent_children
            messages[user['id']] = user_node
            reply_node = dict(existing_reply or {})
            reply_node.update(id=message_id, role='assistant', parentId=user['id'],
                childrenIds=list(reply_node.get('childrenIds') or []), model=model,
                content='', error=error, done=True, output=[], files=[])
            messages[message_id] = reply_node
            # Replaying the same rejected request must not rewind a later turn.
            if not existing_reply or not existing_reply.get('done'):
                history['currentId'] = message_id
            status, _, _ = await exchange('POST', path,
                {**auth, 'content-type':'application/json'}, json.dumps({'chat':chat}).encode(), timeout=3)
            if status != 200:
                return False
            status, _, payload = await exchange('GET', path, auth, None, timeout=3)
            verified = json.loads(payload) if status == 200 else None
            if not isinstance(verified, dict) or verified.get('user_id') != account['id']:
                return False
            stored = ((verified.get('chat') or {}).get('history') or {}).get('messages') or {}
            return (stored.get(user['id']) == user_node and stored.get(message_id) == reply_node
                    and user['id'] in (stored.get(user['parentId']) or {}).get('childrenIds', []))
        except (OSError, ValueError, TypeError, AttributeError, TimeoutError):
            return False


async def saved_branch(body, headers):
    """The saved ancestors of the native current turn, for the agent's context."""
    direct = body.get('user_message')
    chat_id = body.get('chat_id')
    if not isinstance(direct, dict) or not chat_id or not direct.get('parentId'):
        return None
    try:
        status, _, payload = await exchange('GET', f'/api/v1/chats/{urllib.parse.quote(chat_id, safe="")}',
                                            headers, None, timeout=3)
        saved = messages_of(json.loads(payload)) if status == 200 else None
    except (OSError, ValueError, asyncio.TimeoutError):
        return None
    if not isinstance(saved, dict):
        return None
    branch, seen, parent = [], set(), direct.get('parentId')
    while parent and parent not in seen and parent in saved and len(branch) < 12:
        seen.add(parent)
        item = saved[parent]
        branch.append({'role': item.get('role'), 'content': item.get('content') or ''})
        parent = item.get('parentId')
    return list(reversed(branch))


def clarification_route(body, receipt):
    """The answer to a project's open questions continues that project (M1.8), by host receipt."""
    import developer_intent
    current = developer_intent._current(body)
    route = {'route': 'develop', 'runtime': receipt['runtime'], 'graphical': bool(receipt.get('graphical')),
             'desktop': bool(receipt.get('desktop')), 'file_format': '', 'task': '', 'clarifies': receipt['request'],
             'source': 'clarification', 'model': '', 'text_sha256': chat_agent.text_sha256(current),
             'elapsed_ms': 0, 'keyword': chat_agent.keyword_opinion(body),
             'parent_id': (body.get('user_message') or {}).get('parentId')}
    # Only in this body: never in the text-keyed memo, where another message with the same
    # words ("Sì") could pick up this person's original request (security review).
    body[chat_agent.ROUTE_KEY] = route
    return route


async def route_entry(raw, headers, trace=None):
    """Let the chosen model take its first action before anything else reads the request.

    The action travels in the body (chat_agent.ROUTE_KEY). A route sent by the client is
    discarded. Exact formats (REA, frontend prototype, literal TXT) keep their own parsers.
    """
    message_id, _chat_id, body = ids_of(raw)
    if not isinstance(body, dict):
        return raw
    body.pop(chat_agent.ROUTE_KEY, None)
    # No credentials, no inference: Open WebUI and the developer runtime reject the request anyway.
    if auth_from(headers) and not (rea_request(body) or frontend_prototype(body) or text_export(body)):
        key = message_id or object()
        ROUTING[key] = {'kind': 'routing', 'phase': 'instradamento', 'started_at': time.monotonic(),
                        'limit_s': int(chat_agent.AGENT_TIMEOUT_S), 'chat_id': _chat_id, 'auth': auth_from(headers)}
        try:
            pending = await developer_runtime.pending_clarification(sys.modules[__name__], body, headers)
            if pending:
                route = clarification_route(body, pending)
            else:
                history = None
                if not any(isinstance(m, dict) and m.get('role') in ('user', 'assistant')
                           for m in body.get('messages') or []):
                    history = await saved_branch(body, headers)
                route = await asyncio.to_thread(chat_agent.route_request, body,
                                                chat_agent.project_mode_requested(headers), history)
        finally:
            ROUTING.pop(key, None)
        if route and trace is not None:
            trace.emit('route', route=route['route'], route_source=route['source'],
                       keyword_route=route['keyword'])
    return json.dumps(body, ensure_ascii=False).encode('utf-8')


async def complete_traced(writer, path, headers, raw, trace):
    raw = await route_entry(raw, headers, trace)
    message_id, chat_id, initial = ids_of(raw)
    route = (initial or {}).get(chat_agent.ROUTE_KEY) if isinstance(initial, dict) else None
    if isinstance(route, dict) and route.get('route') == 'command':
        # A tool run on the chat's files (M1.4), never a project job or a model reply.
        await chat_commands.dispatch(sys.modules[__name__], writer, initial, headers, trace, route)
        return
    if isinstance(initial, dict) and await developer_runtime.dispatch(sys.modules[__name__], writer, initial, headers, trace):
        return
    if developer_runtime.ADMISSION.locked() or any(turn_busy(t) and t.get('developer_contract') for t in ACTIVE.values()):
        writer.write(reply(409, json.dumps({'detail': 'Il progetto sta lavorando. Arrestalo o attendi prima di una nuova richiesta.'})))
        await writer.drain()
        return
    initial_contract = requested_file(initial or {})
    skill = bool(initial_contract and initial_contract.get('skill_id'))
    if skill:
        trace.skill = {'skill_id': initial_contract['skill_id'], 'skill_version': initial_contract['skill_version']}
        native_new_chat = isinstance((initial or {}).get('user_message'), dict) and bool(initial['user_message'].get('id'))
        if initial_contract.get('skill_error') or not message_id or (not chat_id and not native_new_chat):
            await persist_skill_rejection(initial, headers, skill_input_error(initial_contract))
            trace.emit('error', skill_reason='input_invalid')
            trace.finish('failed')
            writer.write(reply(400, json.dumps({'detail': skill_input_error(initial_contract)})))
            await writer.drain()
            return
    raw = prepare_completion(raw if skill else await file_context(raw, headers))
    if not trace.validation_run_id and not skill:
        pin_chat_model(raw)
    message_id, chat_id, body = ids_of(raw)
    images, image_bytes = image_facts(raw)
    model = body.get("model") if isinstance(body, dict) else "-"
    started = time.monotonic()
    contract = requested_file(body or {})
    if contract and message_id and chat_id and not turn_busy(ACTIVE.get(message_id)):
        saved = await fetch_message(chat_id, message_id, headers)
        if saved and receipts(saved):
            cards = await verify_file_message(saved, contract, headers)
            text = (f"Creato nella chat: {cards[0]['name']}. Usa Scarica per scegliere dove salvarlo sul Mac."
                    if cards else FILE_FAILURE)
            published = await declare_message(chat_id, message_id, headers, text, files=cards or [],
                                              **({'file_event': True} if skill else {}))
            if skill and not published:
                trace.emit('error', skill_reason='publication_failed')
                await declare_message(chat_id, message_id, headers, FILE_FAILURE, files=[], file_event=True)
            trace.emit('duplicate')
            trace.emit('artifact', tool='write_file', tool_outcome='verified' if cards else 'failed')
            trace.finish('replayed' if cards and published else 'failed')
            writer.write(reply(200, json.dumps({'status': True, 'chat_id': chat_id, 'task_ids': []})))
            await writer.drain()
            return
        if skill and saved and (saved.get('output') or saved.get('content') or saved.get('error')):
            trace.emit('error', skill_reason='interrupted')
            trace.finish('failed')
            writer.write(reply(409, json.dumps({'detail': 'Risultato precedente non verificato. Invia una nuova richiesta esplicita.'})))
            await writer.drain()
            return
    record(
        step_line(
            chat_id or "-",
            model or "-",
            0,
            empty_view(),
            "inoltro",
            message_id,
            started,
            images,
            image_bytes,
        )
    )

    async def sender():
        if skill:
            ready = await skill_readiness(body, headers)
            turn = ACTIVE.get(message_id) or {}
            if not ready or turn.get('cancelled'):
                trace.emit('error', skill_reason='prerequisite_unavailable')
                return 409, {}, json.dumps({'detail': skill_unavailable(initial_contract)}).encode()
            remaining = turn.get('deadline', time.monotonic()) - time.monotonic()
            if remaining <= 0:
                return 408, {}, json.dumps({'detail': 'Questa richiesta è scaduta.'}).encode()
            dispatch_raw = raw
            if not chat_id:
                # The native client omits chat_id on its first turn. Provision
                # that authenticated chat through the existing API before any
                # inference/write; single_forward already owns this message.
                status, _, created = await exchange('POST', '/api/v1/chats/new', headers,
                    json.dumps({'chat': {'title': 'Prototipo frontend' if initial_contract['skill_id'] == FRONTEND_ID else 'Esportazione TXT', 'models': [body['model']],
                        'messages': [], 'history': {'currentId': None, 'messages': {}},
                        'tags': [], 'timestamp': int(time.time()*1000)}}).encode(), timeout=min(10, remaining))
                try:
                    new_id = json.loads(created).get('id') if status == 200 else None
                except (ValueError, AttributeError):
                    new_id = None
                if not isinstance(new_id, str) or not new_id or turn.get('cancelled'):
                    return 409, {}, json.dumps({'detail': skill_unavailable(initial_contract)}).encode()
                turn['chat_id'] = new_id
                dispatch_raw = json.dumps({**body, 'chat_id': new_id}).encode()
            remaining = turn['deadline'] - time.monotonic()
            if remaining <= 0 or turn.get('cancelled'):
                return 408, {}, json.dumps({'detail': 'Questa richiesta è scaduta o annullata.'}).encode()
            if not trace.validation_run_id:
                pin_chat_model(dispatch_raw)
            return await exchange("POST", path, headers, dispatch_raw,
                                  timeout=remaining)
        return await exchange("POST", path, headers, raw, timeout=COMPLETION_TIMEOUT)

    result, _owned = await single_forward(raw, sender, headers, trace=trace)
    status, response_headers, payload = result
    record(
        step_line(
            chat_id or "-",
            model or "-",
            0,
            empty_view(),
            "accettato",
            message_id,
            started,
            images,
            image_bytes,
        )
    )
    writer.write(forward_response(status, response_headers, payload))
    await writer.drain()


def rewrite_host(head, host, port):
    lines = []
    for line in head.split("\r\n"):
        if line.lower().startswith("host:"):
            lines.append(f"Host: {host}:{port}")
        else:
            lines.append(line)
    return "\r\n".join(lines)


async def tunnel(client_reader, client_writer, head, rest):
    host, port = upstream()
    up_reader, up_writer = await asyncio.open_connection(host, port)
    forwarded = rewrite_host(head, host, port)
    up_writer.write(forwarded.encode("iso-8859-1") + b"\r\n\r\n" + rest)
    await up_writer.drain()

    async def pipe(source, dest):
        try:
            while True:
                chunk = await source.read(65536)
                if not chunk:
                    break
                dest.write(chunk)
                await dest.drain()
        except Exception:
            pass
        try:
            dest.close()
        except Exception:
            pass

    await asyncio.gather(pipe(client_reader, up_writer), pipe(up_reader, client_writer))


async def handle(reader, writer):
    try:
        head, rest = await read_head(reader)
        if not head:
            return
        method, path = request_target(head)
        headers = header_map(head)
        route = urllib.parse.urlparse(path).path
        if route.startswith('/earendel/projects'):
            await developer_sessions.handle_control(sys.modules[__name__], reader, writer,
                                                   method, route, headers, rest)
            return
        if method == 'GET' and route == '/earendel/models/heavy':
            auth = auth_from(headers)
            status, _, _ = await exchange('GET', '/api/v1/auths/', auth, None, timeout=3)
            if status != 200:
                writer.write(reply(403, '{}'))
            else:
                details = urllib.parse.parse_qs(urllib.parse.urlparse(path).query).get('details') == ['1']
                value = await asyncio.to_thread(heavy_model.status, details)
                writer.write(reply(200, json.dumps(value)))
            await writer.drain()
            return
        if route.startswith('/earendel/verification'):
            # Native controls use the authenticated local account; no CORS mutation.
            auth = auth_from(headers)
            status, _, _ = await exchange('GET', '/api/v1/auths/', auth, None, timeout=3)
            if status != 200:
                writer.write(reply(403, json.dumps({'reason':'authentication_required'})))
            else:
                runner = verification_runner()
                window = headers.get(WINDOW_HEADER, '')
                if method == 'GET' and route == '/earendel/verification':
                    writer.write(reply(200, json.dumps(runner.status())))
                elif method == 'POST' and route == '/earendel/verification/start' and re.fullmatch(r'[0-9a-fA-F-]{36}', window):
                    body = await read_body(reader, headers, rest)
                    try: profile = json.loads(body or b'{}').get('profile', 'quick')
                    except (ValueError, AttributeError): profile = 'invalid'
                    code, result = await runner.start(auth, window, profile)
                    writer.write(reply(code, json.dumps(result)))
                elif method == 'POST' and route in ('/earendel/verification/stop', '/earendel/verification/activity'):
                    permitted = route.endswith('/activity') or window == runner.owner or not runner.busy
                    if permitted:
                        ok = await runner.stop('user_activity' if route.endswith('/activity') else 'stop')
                        writer.write(reply(200 if ok else 503, json.dumps({'stopped':ok})))
                    else: writer.write(reply(403, json.dumps({'reason':'other_window'})))
                else: writer.write(reply(404, '{}'))
            await writer.drain()
            return
        if method == "POST" and urllib.parse.urlparse(path).path == "/earendel/stop":
            window_id = headers.get(WINDOW_HEADER, "")
            if not re.fullmatch(r"[0-9a-fA-F-]{36}", window_id):
                writer.write(reply(403, json.dumps({"detail": "Missing window identity"})))
            else:
                runner = verification_runner()
                if runner.busy and runner.owner == window_id:
                    await runner.stop('window_closed')
                result = await stop_window(window_id)
                writer.write(reply(200 if result["stopped"] else 502, json.dumps(result)))
            await writer.drain()
            return
        if method == "GET" and urllib.parse.urlparse(path).path == MODULE_PATH:
            upstream_status, _, _ = await exchange(
                "GET",
                "/api/version",
                {},
                None,
                timeout=HEALTH_TIMEOUT,
            )
            code, payload = health_payload(upstream_status == 200)
            writer.write(reply(code, json.dumps(payload)))
            await writer.drain()
            return
        if is_upgrade(headers):
            await tunnel(reader, writer, head, rest)
            return
        body = await read_body(reader, headers, rest)
        stopped = stop_target(method, path)
        if stopped:
            owned = [turn for turn in list(ACTIVE.values()) if turn.get('developer_contract') and
                     ((stopped[0] == 'task' and stopped[1] in turn.get('provider_tasks', set())) or
                      (stopped[0] == 'chat' and stopped[1] == turn.get('chat_id')))]
            if owned:
                if any(turn.get('auth') != auth_from(headers) or turn.get('window_id') != headers.get(WINDOW_HEADER, '') for turn in owned):
                    writer.write(reply(403, json.dumps({'detail': 'Il progetto appartiene a un’altra finestra.'})))
                else:
                    cancel_turns(*stopped)
                    results = await asyncio.gather(*(stop_provider(turn) for turn in owned))
                    writer.write(reply(200 if all(results) else 503, json.dumps({'status': all(results)})))
                await writer.drain()
                return
            if stopped[0] == 'task' and stopped[1].startswith('earendel-project-'):
                writer.write(reply(404, json.dumps({'status': False})))
                await writer.drain()
                return
            cancel_turns(*stopped)
            record(step_line(stopped[1], "-", 0, empty_view(), "stop"))
        if method == "POST" and completion_path(path):
            await handle_completion(writer, path, headers, body)
            return
        asset = literal_input.asset_path(route)
        if asset != route or route == literal_input.CHUNK or 'text/html' in headers.get('accept', ''):
            # Transformed resources cannot use upstream conditional/cache validators.
            headers = {k: v for k, v in headers.items() if k not in ('if-none-match', 'if-modified-since')}
        forwarded_path = path.replace(route, asset, 1)
        status, response_headers, payload = await exchange(method, forwarded_path, headers, body if body else None)
        if method == 'GET' and asset == literal_input.CHUNK and status == 200:
            payload = literal_input.patch_chunk(payload)
            response_headers = {k: v for k, v in response_headers.items() if k not in ('etag', 'last-modified')}
            response_headers['cache-control'] = 'no-store'
        if method == "GET" and urllib.parse.urlparse(path).path == "/api/config":
            payload = shown_name(payload)
        elif "text/html" in response_headers.get("content-type", ""):
            payload = payload.replace(b"<title>Open WebUI</title>", b"<title>earendel</title>")
            payload = literal_input.html(payload)
            response_headers = {k: v for k, v in response_headers.items() if k not in ('etag', 'last-modified')}
            response_headers['cache-control'] = 'no-store'
        length = None
        if method == "HEAD":
            length = response_headers.get("content-length", "0")
        writer.write(forward_response(status, response_headers, payload, length))
        await writer.drain()
    except Exception as error:
        record(
            step_line("-", "-", 0, empty_view(), type(error).__name__)
        )
        try:
            writer.write(reply(502, json.dumps({"detail": "Il modulo non ha raggiunto la chat."})))
            await writer.drain()
        except Exception:
            pass
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass


# Status lines shown in pending answers: message id -> (chat id, auth, line).
STATUS_SHOWN = {}


def status_targets(now):
    """Every answer that should show a status line now: message id -> (chat id, auth, line), or
    None when its line must go (text has arrived, the turn settled, or a project's live view
    took over the answer)."""
    targets = {}
    for key, turn in list(ROUTING.items()) + list(ACTIVE.items()):
        if not isinstance(key, str) or not key or not turn.get('chat_id') or not turn.get('auth'):
            continue
        if turn.get('settled') or turn.get('shown_chars') or turn.get('developer_live') is not None:
            targets[key] = None
            continue
        line = status_line(progress_of(turn, now))
        targets[key] = (turn['chat_id'], turn['auth'], line) if line else None
    return targets


async def post_status(chat_id, message_id, auth, data):
    try:
        await exchange('POST', f'/api/v1/chats/{urllib.parse.quote(chat_id, safe="")}/messages/'
                       f'{urllib.parse.quote(message_id, safe="")}/event',
                       {**auth, 'content-type': 'application/json'},
                       json.dumps({'type': 'status', 'data': data}).encode(), timeout=3)
    except (OSError, ValueError, asyncio.TimeoutError):
        pass


async def status_tick(now):
    """Once a second: post a line only when it changed, hide it once it is no longer wanted.
    A status event sits above the answer's text, so a late one never replaces the text."""
    targets = status_targets(now)
    for message_id, (chat_id, auth, _line) in list(STATUS_SHOWN.items()):
        if targets.get(message_id) is None:
            STATUS_SHOWN.pop(message_id, None)
            await post_status(chat_id, message_id, auth, {'description': '', 'done': True, 'hidden': True})
    for message_id, target in targets.items():
        if target is not None and (STATUS_SHOWN.get(message_id) or (None, None, None))[2] != target[2]:
            STATUS_SHOWN[message_id] = target
            await post_status(target[0], message_id, target[1], {'description': target[2], 'done': False})


async def serve():
    await asyncio.to_thread(developer_sessions.sessions().prepare)
    routes = Path(os.environ.get('EARENDEL_PROJECTS_DIR', str(Path.home() / 'Library/Application Support/Earendel/Projects')))
    if routes.is_dir():
        chat_agent.load_routes(routes / '.earendel-routes.json')
    last_error = None
    server = None
    for _ in range(50):
        try:
            server = await asyncio.start_server(handle, LISTEN[0], LISTEN[1])
            break
        except OSError as error:
            last_error = error
            await asyncio.sleep(0.2)
    if server is None:
        raise SystemExit(f"La porta {LISTEN[1]} è occupata. {last_error}")
    record(
        step_line("-", "-", 0, empty_view(), "ascolto")
    )
    async def maintenance():
        while True:
            await asyncio.to_thread(diagnostics.STORE.prune)
            await asyncio.sleep(60)

    async def statuses():
        while True:
            await asyncio.sleep(1)
            try:
                await status_tick(time.monotonic())
            except Exception:  # noqa: BLE001 - a status line never stops the module
                pass
    diagnostics.STORE.emit({'event': 'runtime', 'session_id': diagnostics.SESSION, **diagnostics.identifiers()})
    maintenance_task = asyncio.create_task(maintenance())
    status_task = asyncio.create_task(statuses())
    try:
        async with server:
            await server.serve_forever()
    finally:
        maintenance_task.cancel()
        status_task.cancel()
        await asyncio.to_thread(developer_sessions.sessions().stop_all)


def health_payload(upstream_ok):
    now = time.monotonic()
    notice = ""
    if LAST["notice"] and now - LAST["at"] < 45:
        notice = LAST["notice"]
    return (200 if upstream_ok else 503), {
        "steps": STEP_CEILING,
        "upstream": bool(upstream_ok),
        "version": MODULE_VERSION,
        "revision": MODULE_REVISION,
        "diagnostics_storage_errors": diagnostics.STORE.errors,
        "turns": [progress_of(turn, now) for turn in list(ROUTING.values()) + list(ACTIVE.values())],
        "notice": notice,
    }


def check():
    import tempfile

    os.environ["EARENDEL_TASK_LOOP_LOG"] = str(Path(tempfile.mkdtemp()) / "task-loop.log")
    sentence = {
        "role": "assistant",
        "content": "Il casco è quello di Daft Punk.",
        "done": True,
        "output": [],
    }
    assert assess(sentence)["finished"]
    assert assess(sentence)["verified"] == []

    for short in ("42", "Sì."):
        view = assess({"role": "assistant", "content": short, "done": True, "output": []})
        assert view["finished"], short
        assert view["verified"] == []

    promise = {
        "role": "assistant",
        "content": "Adesso cerco le informazioni e preparo il file.",
        "done": True,
        "output": [],
    }
    view = assess(promise)
    assert view["finished"]
    assert view["tools"] == []
    assert view["verified"] == []

    thought = {"role": "assistant", "content": "<think>cerco il casco</think>", "done": True}
    view = assess(thought)
    assert not view["finished"]
    assert view["reason"] == "pensiero"

    open_thought = {"role": "assistant", "content": "<think>non chiudo", "done": True}
    assert assess(open_thought)["reason"] == "pensiero"

    after_search = {
        "role": "assistant",
        "content": "",
        "done": True,
        "output": [
            {
                "type": "function_call",
                "name": "search_web",
                "call_id": "a",
                "status": "completed",
            },
            {
                "type": "function_call_output",
                "call_id": "a",
                "status": "completed",
                "output": [{"type": "input_text", "text": "risultati"}],
            },
        ],
    }
    view = assess(after_search)
    assert not view["finished"]
    assert view["reason"] == "dopo search_web"
    assert view["pending"] == []

    pending = {
        "role": "assistant",
        "content": "",
        "done": True,
        "output": [
            {"type": "function_call", "name": "write_file", "call_id": "b", "status": "in_progress"}
        ],
    }
    view = assess(pending)
    assert not view["finished"]
    assert view["pending"] == ["write_file"]

    both = dict(after_search)
    both["content"] = "Il casco bianco è quello di Daft Punk."
    assert assess(both)["finished"]

    details = {
        "role": "assistant",
        "content": "<details><summary>Thought</summary>solo pensiero</details>",
        "done": True,
    }
    assert assess(details)["reason"] == "pensiero"

    same = {
        "content": "stesso",
        "done": True,
        "output": [
            {"type": "function_call", "name": "search_web", "call_id": "a", "status": "completed"}
        ],
    }
    changed = dict(same)
    changed["output"] = [
        {"type": "function_call", "name": "search_web", "call_id": "a", "status": "in_progress"}
    ]
    assert snapshot(same) != snapshot(changed)

    body = {
        "id": "asst",
        "model": "qwen3.5:9b",
        "user_message": {"id": "user-1", "role": "user", "content": "ciao"},
        "session_id": "sess",
    }
    follow = continuation_body(body, "chat-1", "asst")
    assert follow["chat_id"] == "chat-1"
    assert follow["assistant_message_id"] == "asst"
    assert follow["id"] == "asst"
    assert follow["user_message"]["id"] == "user-1"
    assert follow["session_id"] == "sess"

    assert stop_target("POST", "/api/tasks/chat/chat-1/stop") == ("chat", "chat-1")
    assert stop_target("POST", "/api/tasks/stop/task-9") == ("task", "task-9")
    assert stop_target("GET", "/api/tasks/stop/task-9") is None
    assert health_payload(True)[0] == 200
    assert health_payload(False) == (
        503,
        {
            "steps": STEP_CEILING,
            "upstream": False,
            "version": MODULE_VERSION,
            "revision": MODULE_REVISION,
            "diagnostics_storage_errors": diagnostics.STORE.errors,
            "turns": [],
            "notice": "",
        },
    )

    async def exercise():
        first = asyncio.create_task(asyncio.sleep(30))
        turn = {
            "cancelled": False,
            "provider_tasks": {"task-9"},
            "task": first,
            "chat_id": "chat-1",
            "pending_forward": False,
        }
        ACTIVE["asst"] = turn
        schedule(
            {"id": "asst", "model": "qwen3.5:9b"},
            {},
            "chat-1",
            "asst",
            "qwen3.5:9b",
            ["task-9"],
        )
        assert ACTIVE["asst"] is turn
        started = time.monotonic()
        assert cancel_turns("chat", "chat-1") == ["asst"]
        await asyncio.wait({first}, timeout=1)
        assert first.cancelled() or first.done()
        assert time.monotonic() - started < 1
        ACTIVE.clear()

        second = asyncio.create_task(asyncio.sleep(30))
        other = {
            "cancelled": False,
            "provider_tasks": {"task-9"},
            "task": second,
            "chat_id": "chat-2",
            "pending_forward": False,
        }
        ACTIVE["asst-2"] = other
        assert cancel_turns("task", "task-9") == ["asst-2"]
        await asyncio.wait({second}, timeout=1)
        assert second.cancelled() or second.done()
        ACTIVE.clear()

        calls = {"n": 0}
        started_send = asyncio.Event()
        release_send = asyncio.Event()

        async def sender():
            calls["n"] += 1
            started_send.set()
            await release_send.wait()
            return (
                200,
                {"content-type": "application/json"},
                b'{"task_ids":["t"],"chat_id":"c"}',
            )

        raw = json.dumps({"id": "same", "chat_id": "c", "model": "qwen3.5:9b"}).encode()
        first_call = asyncio.create_task(single_forward(raw, sender, watch=False))
        await started_send.wait()
        second_call = asyncio.create_task(single_forward(raw, sender, watch=False))
        await asyncio.sleep(0)
        assert calls["n"] == 1
        release_send.set()
        first_result, first_owned = await first_call
        second_result, second_owned = await second_call
        assert calls["n"] == 1
        assert first_owned is True
        assert second_owned is False
        assert first_result[0] == 200
        assert second_result[0] == 200
        ACTIVE.clear()

    asyncio.run(exercise())
    print("ok")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        check()
    else:
        asyncio.run(serve())

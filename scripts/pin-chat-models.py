#!/usr/bin/env python3
"""Show only the Earendel chat models in the menu. Ollama keeps every model."""

import json
import os
import sys
import urllib.error
import urllib.request

CHAT_URL = os.environ.get("CHAT_URL", "http://127.0.0.1:3000").rstrip("/")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
EMAIL = os.environ.get("EARENDEL_EMAIL", "")
PASSWORD = os.environ.get("EARENDEL_PASSWORD", "")
CHAT_MODELS = ("qwen3.5:4b", "qwen3.8:27b", "qwen3.6:35b-coding")
DEFAULT_MODEL = CHAT_MODELS[0]

PUBLIC_READ = [{"principal_type": "anyone", "principal_id": "*", "permission": "read"}]


def request(method, url, body=None, token=None, timeout=20):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as error:
        raw = error.read().decode()
        try:
            parsed = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            parsed = raw
        return error.code, parsed


def sign_in():
    status, payload = request(
        "POST",
        f"{CHAT_URL}/api/v1/auths/signin",
        {"email": EMAIL, "password": PASSWORD},
    )
    if status != 200 or not isinstance(payload, dict) or not payload.get("token"):
        print("Non sono riuscito a entrare nella chat per sistemare il menu.", file=sys.stderr)
        return None
    return payload["token"]


def ollama_names():
    status, payload = request("GET", f"{OLLAMA_URL}/api/tags", timeout=5)
    if status != 200 or not isinstance(payload, dict):
        return []
    names = []
    for model in payload.get("models") or []:
        name = model.get("name") or model.get("model")
        if name:
            names.append(name)
    return names


def model_body(model_id, active):
    body = {
        "id": model_id,
        "name": model_id,
        "base_model_id": None,
        "meta": {},
        "params": {"num_ctx": 8192} if active else {},
        "is_active": active,
        "access_grants": PUBLIC_READ if active else [],
    }
    return body


def ensure(token, existing, model_id, active):
    body = model_body(model_id, active)
    if model_id in existing:
        status, payload = request(
            "POST",
            f"{CHAT_URL}/api/v1/models/model/update",
            body,
            token,
        )
    else:
        status, payload = request(
            "POST",
            f"{CHAT_URL}/api/v1/models/create",
            body,
            token,
        )
    if status != 200 or not isinstance(payload, dict):
        print(f"Menu: non ho potuto aggiornare {model_id}.", file=sys.stderr)
        return
    if payload.get("is_active") is not active:
        print(f"Menu: {model_id} non è nello stato atteso.", file=sys.stderr)


def main():
    if not EMAIL or not PASSWORD:
        return 0
    token = sign_in()
    if not token:
        return 0

    request(
        "POST",
        f"{CHAT_URL}/api/v1/evaluations/config",
        {"ENABLE_EVALUATION_ARENA_MODELS": False},
        token,
    )
    request(
        "POST",
        f"{CHAT_URL}/api/v1/configs/models",
        {
            "DEFAULT_MODELS": DEFAULT_MODEL,
            "DEFAULT_PINNED_MODELS": ",".join(CHAT_MODELS),
            "MODEL_ORDER_LIST": list(CHAT_MODELS),
            "DEFAULT_MODEL_METADATA": {},
            "DEFAULT_MODEL_PARAMS": {"num_ctx": 8192},
        },
        token,
    )

    status, records = request("GET", f"{CHAT_URL}/api/v1/models/all", token=token)
    existing = {}
    if status == 200 and isinstance(records, list):
        existing = {item.get("id"): item for item in records if isinstance(item, dict)}

    names = ollama_names()
    for name in CHAT_MODELS:
        if name not in names:
            names.append(name)
    chosen = set(CHAT_MODELS)
    for name in names:
        ensure(token, existing, name, name in chosen)

    status, listed = request("GET", f"{CHAT_URL}/api/models?refresh=true", token=token)
    if status == 200 and isinstance(listed, dict):
        ids = [item.get("id") for item in listed.get("data") or [] if isinstance(item, dict)]
        print("Nel menu: " + (", ".join(ids) if ids else "(vuoto)"), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

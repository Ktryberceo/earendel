#!/bin/bash
# Asks the local search for one query and expects at least one link back.
set -euo pipefail

cd "$(dirname "$0")/.."

python3 - <<'PY'
import json
import pathlib
import urllib.request

env = {}
for line in pathlib.Path(".env").read_text().splitlines():
    if not line or line.startswith("#") or "=" not in line:
        continue
    key, value = line.split("=", 1)
    env[key] = value

sign_in = json.dumps(
    {"email": env["WEBUI_ADMIN_EMAIL"], "password": env["WEBUI_ADMIN_PASSWORD"]}
).encode()
request = urllib.request.Request(
    "http://127.0.0.1:47321/api/v1/auths/signin",
    data=sign_in,
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(request, timeout=20) as response:
    token = json.load(response)["token"]

body = json.dumps({"queries": ["sito ufficiale Duomo di Milano"]}).encode()
request = urllib.request.Request(
    "http://127.0.0.1:47321/api/v1/retrieval/process/web/search",
    data=body,
    headers={
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    },
    method="POST",
)
with urllib.request.urlopen(request, timeout=40) as response:
    result = json.load(response)

docs = result.get("docs") or []
links = [
    (doc.get("metadata") or {}).get("source")
    for doc in docs
    if (doc.get("metadata") or {}).get("source")
]
if not links:
    raise SystemExit("web search returned no links")
print(links[0])
PY

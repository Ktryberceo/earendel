#!/usr/bin/env python3
"""Snapshot counts for an Earendel backup. Prints nothing on success."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path


SQL = """
SELECT json_build_object(
  'users', (SELECT count(*) FROM "user"),
  'emails', (SELECT COALESCE(json_agg(email ORDER BY email), '[]'::json) FROM "user"),
  'chats', (SELECT count(*) FROM chat),
  'chat_ids', (SELECT COALESCE(json_agg(id ORDER BY id), '[]'::json) FROM chat),
  'messages', (SELECT count(*) FROM chat_message),
  'message_ids', (SELECT COALESCE(json_agg(id ORDER BY id), '[]'::json) FROM chat_message),
  'files', (
    SELECT COALESCE(json_agg(json_build_object(
      'filename', filename,
      'path', path
    ) ORDER BY filename), '[]'::json)
    FROM file
  )
);
"""

QDRANT_SCRIPT = r"""
import json, urllib.parse, urllib.request
base = "http://%s:6333"
listing = json.load(urllib.request.urlopen(base + "/collections", timeout=10))
names = sorted(item["name"] for item in listing["result"]["collections"])
out = {}
for name in names:
    url = base + "/collections/" + urllib.parse.quote(name)
    info = json.load(urllib.request.urlopen(url, timeout=10))
    out[name] = info["result"].get("points_count")
print(json.dumps(out))
"""


def postgres_state(container):
    result = subprocess.run(
        [
            "docker",
            "exec",
            "-i",
            container,
            "psql",
            "-U",
            "earendel",
            "-d",
            "earendel",
            "-v",
            "ON_ERROR_STOP=1",
            "-Atq",
        ],
        input=SQL,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit(result.stderr.strip() or "postgres query failed")
    return json.loads(result.stdout)


def qdrant_counts(network, host):
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            network,
            "--entrypoint",
            "python",
            "ghcr.io/open-webui/open-webui:v0.11.4@sha256:9591b13f13843c7721c2b8eaf7382846c81b3ffe126526d1888d1fed50c6a33f",
            "-c",
            QDRANT_SCRIPT % host,
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit(result.stderr.strip() or "qdrant query failed")
    return json.loads(result.stdout)


def hash_file(path):
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def file_records(rows, files_root):
    records = []
    prefix = "/app/backend/data/"
    for row in rows:
        path = row.get("path") or ""
        filename = row.get("filename") or ""
        if not path.startswith(prefix):
            raise SystemExit(f"upload path is outside the data folder: {filename}")
        host_path = files_root / path[len(prefix) :]
        if not host_path.is_file():
            raise SystemExit(f"missing upload: {filename}")
        digest, size = hash_file(host_path)
        records.append(
            {
                "filename": filename,
                "relative": path[len(prefix) :],
                "sha256": digest,
                "bytes": size,
            }
        )
    return records


def main():
    parser = argparse.ArgumentParser(description="Write an Earendel backup state file.")
    parser.add_argument("--output", required=True)
    parser.add_argument("--postgres-container", default="earendel-postgres")
    parser.add_argument("--qdrant-host", default="qdrant")
    parser.add_argument("--network", default="earendel_default")
    parser.add_argument("--files-root", required=True)
    args = parser.parse_args()

    files_root = Path(args.files_root)
    state = postgres_state(args.postgres_container)
    state["files"] = file_records(state["files"], files_root)
    state["qdrant"] = qdrant_counts(args.network, args.qdrant_host)
    destination = Path(args.output)
    destination.write_text(json.dumps(state, indent=2) + "\n")
    destination.chmod(0o600)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Compare a restored Earendel backup with its manifest. Prints a short summary."""

import argparse
import json
from pathlib import Path


def load(path):
    return json.loads(Path(path).read_text())


def same_ids(left, right, label):
    if sorted(left) != sorted(right):
        raise SystemExit(
            f"{label} differ: archive {len(right)}, restored {len(left)}"
        )


def main():
    parser = argparse.ArgumentParser(description="Check a restored Earendel backup.")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--chats", required=True)
    parser.add_argument("--restored", required=True)
    parser.add_argument("--live")
    args = parser.parse_args()

    manifest = load(args.manifest)
    chats = load(args.chats)
    restored = load(args.restored)
    if manifest.get("format") != 1:
        raise SystemExit("backup format is not 1")

    same_ids(restored["chat_ids"], [row["id"] for row in chats["chats"]], "chats")
    same_ids(
        restored["message_ids"],
        [row["id"] for row in chats["messages"]],
        "messages",
    )
    if restored["files"] != manifest["files"]:
        raise SystemExit("document bytes differ")
    if restored["qdrant"] != manifest["qdrant"]:
        raise SystemExit("document vectors differ")
    if restored["users"] != manifest["users"]:
        raise SystemExit("account count differs")
    for key in ("chats", "messages"):
        if restored[key] != manifest[key]:
            raise SystemExit(f"{key} count differs")

    if args.live:
        live = load(args.live)
        same_ids(live["chat_ids"], restored["chat_ids"], "running chats")
        same_ids(live["message_ids"], restored["message_ids"], "running messages")
        if live["emails"] != restored["emails"]:
            raise SystemExit("running accounts differ")
        if live["files"] != restored["files"]:
            raise SystemExit("running documents differ")
        if live["qdrant"] != restored["qdrant"]:
            raise SystemExit("running vectors differ")

    vectors = ", ".join(f"{name}={count}" for name, count in sorted(restored["qdrant"].items()))
    print("accounts: " + ", ".join(restored["emails"]))
    print(
        f"chats: {restored['chats']}, messages: {restored['messages']}, "
        f"files: {len(restored['files'])}"
    )
    print(f"vectors: {vectors}")
    if args.live:
        print("running copy matches the archive")


if __name__ == "__main__":
    main()

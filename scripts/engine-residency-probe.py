#!/usr/bin/env python3
"""Can Heavy and Light stay loaded together, and how soon does the first word arrive?

Two measurements for the embedded engine (docs/research/embedded-engine.md, "Heavy and Light
together"):

  engine  Talks to earendel-engine's Ollama API. Loads Heavy and Light with keep_alive -1, records
          each llama-server child's footprint, the router's measured memory, swap and memory
          pressure, then sends N messages the way a chat turn does (a short Light call, then a
          streamed Heavy answer) and records the time to Heavy's first token and whether either
          model was reloaded (child pid changed) in between.
  app     Reads the host's own diagnostics (RuntimeDiagnostics/events.jsonl, read-only) for the
          requests received after --since and prints route and first_content times. These are
          the numbers for the real-app check: messages typed in the built app's chat.

Writes one JSON object per line to --out and a summary to stdout. Uses the GPU only in `engine`
mode: run it only when the coordinator gives the GPU slot, under /tmp/earendel-build.lock.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import engine_address

HEAVY = "qwen3.6:35b-coding"
LIGHT = "qwen3.5:9b"
# Fixed prompts for the engine-level run. They do not stand in for the unseen app requests.
PROMPTS = [
    "Spiegami in due frasi cosa fa un mutex.",
    "Qual è la differenza tra TCP e UDP? Rispondi brevemente.",
    "Scrivi una funzione Python che inverte una stringa.",
    "Che cosa misura la complessità O(n log n)?",
    "Dammi tre consigli per nominare bene le variabili.",
]
TARGET_MS = 10_000


def call(port, path, body=None, timeout=600):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"null")


def support_dir():
    return Path(os.environ.get("EARENDEL_SUPPORT_DIR") or Path.home() / "Library/Application Support/Earendel")


def footprint_bytes(pid):
    out = subprocess.run(["footprint", "-p", str(pid)], capture_output=True, text=True).stdout
    m = re.search(r"Footprint:\s*([\d.]+)\s*(B|KB|MB|GB)", out)
    if not m:
        return None
    return int(float(m.group(1)) * {"B": 1, "KB": 1 << 10, "MB": 1 << 20, "GB": 1 << 30}[m.group(2)])


def children(router_pid):
    """llama-server instances the router started: {model id: pid}."""
    out = subprocess.run(["ps", "-axo", "pid=,ppid=,command="], capture_output=True, text=True).stdout
    found = {}
    for line in out.splitlines():
        pid, ppid, cmd = line.split(None, 2)
        if int(ppid) == router_pid and "llama-server" in cmd:
            # The router passes each preset section's name as the child's alias (server-models.cpp).
            m = re.search(r"(?:^|\s)(?:-a|--alias)\s+(\S+)", cmd) or re.search(r"(?:-m|--model)\s+(\S+)", cmd)
            found[m.group(1) if m else pid] = int(pid)
    return found


def system_memory():
    swap = subprocess.run(["sysctl", "-n", "vm.swapusage"], capture_output=True, text=True).stdout.strip()
    used = re.search(r"used = ([\d.]+)M", swap)
    pressure = subprocess.run(["memory_pressure"], capture_output=True, text=True).stdout
    free = re.search(r"free percentage: (\d+)%", pressure)
    return {"swap_used_mib": float(used.group(1)) if used else None, "memory_free_pct": int(free.group(1)) if free else None}


def snapshot(port, router_port, router_pid):
    kids = children(router_pid)
    try:
        models = call(router_port, "/models", timeout=10)
    except OSError as e:
        models = {"error": str(e)}
    return {
        "ps": call(port, "/api/ps", timeout=10),
        "children": {k: {"pid": p, "footprint": footprint_bytes(p)} for k, p in kids.items()},
        "router_models": models,
        **system_memory(),
    }


def preload(port, model):
    t = time.monotonic()
    call(port, "/api/generate", {"model": model, "keep_alive": -1}, timeout=900)
    return round((time.monotonic() - t) * 1000)


def light_turn(port, prompt):
    """Stands in for the host's routing call: short, not streamed, no thinking."""
    t = time.monotonic()
    call(port, "/api/chat", {"model": LIGHT, "stream": False, "think": False, "keep_alive": -1,
                             "messages": [{"role": "user", "content": f"Classifica in una parola: {prompt}"}],
                             "options": {"num_predict": 16, "temperature": 0}})
    return round((time.monotonic() - t) * 1000)


def heavy_turn(port, prompt):
    """A streamed Heavy answer: ms to the first frame with content or thinking, and in all."""
    body = json.dumps({"model": HEAVY, "stream": True, "keep_alive": -1, "messages": [{"role": "user", "content": prompt}],
                       "options": {"num_predict": 256}}).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/chat", data=body, headers={"Content-Type": "application/json"})
    t = time.monotonic()
    first = None
    last = {}
    with urllib.request.urlopen(req, timeout=900) as r:
        for line in r:
            if not line.strip():
                continue
            last = json.loads(line)
            msg = last.get("message") or {}
            if first is None and (msg.get("content") or msg.get("thinking")):
                first = round((time.monotonic() - t) * 1000)
    return {"first_token_ms": first, "total_ms": round((time.monotonic() - t) * 1000),
            "eval_count": last.get("eval_count"), "load_duration_ms": round((last.get("load_duration") or 0) / 1e6)}


def engine(args, out):
    router_pid = int((support_dir() / "engine/llama-server.pid").read_text().split()[0])
    version = call(args.port, "/api/version", timeout=10)
    if "engine" not in version:
        sys.exit(f"127.0.0.1:{args.port} is not earendel-engine: {version}")
    out({"kind": "start", "version": version, **snapshot(args.port, args.router_port, router_pid)})
    out({"kind": "preload", "model": HEAVY, "ms": preload(args.port, HEAVY)})
    out({"kind": "preload", "model": LIGHT, "ms": preload(args.port, LIGHT)})
    loaded = snapshot(args.port, args.router_port, router_pid)
    out({"kind": "resident", **loaded})
    pids = {k: v["pid"] for k, v in loaded["children"].items()}
    results = []
    for i, prompt in enumerate(PROMPTS[: args.messages]):
        light_ms = light_turn(args.port, prompt)
        heavy = heavy_turn(args.port, prompt)
        now = snapshot(args.port, args.router_port, router_pid)
        reloaded = sorted(k for k, v in now["children"].items() if pids.get(k) != v["pid"]) + sorted(k for k in pids if k not in now["children"])
        row = {"kind": "message", "n": i + 1, "light_ms": light_ms, **heavy, "first_word_ms": light_ms + (heavy["first_token_ms"] or 0),
               "reloaded": reloaded, "swap_used_mib": now["swap_used_mib"], "memory_free_pct": now["memory_free_pct"],
               "footprints": {k: v["footprint"] for k, v in now["children"].items()}}
        out(row)
        results.append(row)
    ok = [r for r in results if not r["reloaded"] and r["first_word_ms"] < TARGET_MS]
    print(f"resident together: {sorted(pids)}")
    for k, v in loaded["children"].items():
        print(f"  {k}: footprint {v['footprint'] / (1 << 30):.1f} GiB" if v["footprint"] else f"  {k}: footprint ?")
    for r in results:
        print(f"  msg {r['n']}: light {r['light_ms']} ms + heavy first token {r['first_token_ms']} ms = {r['first_word_ms']} ms; reloaded {r['reloaded'] or 'none'}; swap {r['swap_used_mib']} MiB")
    print(f"{len(ok)}/{len(results)} under {TARGET_MS} ms with no reload")
    return 0 if len(ok) == len(results) else 1


def app(args, out):
    path = support_dir() / "RuntimeDiagnostics/events.jsonl"
    rows = {}
    for line in path.read_text().splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        rid = e.get("request_id")
        if not rid or (e.get("timestamp") or 0) < args.since:
            continue
        r = rows.setdefault(rid, {"request_id": rid})
        if e.get("event") == "request":
            r["model"] = e.get("model")
            r["timestamp"] = e.get("timestamp")
        elif e.get("event") in ("route", "first_content"):
            r.setdefault(f"{e['event']}_ms", e.get("elapsed_ms"))
        elif e.get("event") == "terminal":
            r["outcome"] = e.get("outcome")
            r["total_ms"] = e.get("elapsed_ms")
    reqs = [r for r in rows.values() if "timestamp" in r]
    for r in reqs:
        # A short answer can arrive whole, before the host's polling sees a first fragment: then
        # the first word is the end of a successful request.
        if r.get("first_content_ms") is not None:
            r["first_word_ms"], r["first_word_from"] = r["first_content_ms"], "first_content"
        elif r.get("outcome") == "succeeded":
            r["first_word_ms"], r["first_word_from"] = r.get("total_ms"), "terminal"
        out({"kind": "app_request", **r})
        print(f"  {r['request_id'][:8]} {r.get('model')}: route {r.get('route_ms')} ms, first word {r.get('first_word_ms')} ms ({r.get('first_word_from', 'none')}), {r.get('outcome')}")
    fast = [r for r in reqs if (r.get("first_word_ms") or 1e12) < TARGET_MS]
    print(f"{len(fast)}/{len(reqs)} requests with the first word under {TARGET_MS} ms")
    return 0 if reqs and len(fast) == len(reqs) else 1


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("mode", choices=["engine", "app"])
    p.add_argument("--port", type=int, default=engine_address.port(), help="earendel-engine's Ollama API (default: its recorded port)")
    p.add_argument("--router-port", type=int, default=47323, help="the llama-server router")
    p.add_argument("--messages", type=int, default=5)
    p.add_argument("--since", type=float, default=0.0, help="app mode: epoch seconds, only requests after it")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("a") as f:
        def out(obj):
            f.write(json.dumps({"at": time.time(), **obj}) + "\n")
            f.flush()
        return engine(args, out) if args.mode == "engine" else app(args, out)


if __name__ == "__main__":
    sys.exit(main())

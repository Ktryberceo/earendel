#!/usr/bin/env python3
"""Time a local Ollama model. Talks only to 127.0.0.1. Does not read chats."""

import json
import os
import statistics
import time
import urllib.request

import engine_address

OLLAMA_URL = os.environ.get("OLLAMA_URL", engine_address.url()).rstrip("/")


def host_of(url):
    from urllib.parse import urlparse

    return urlparse(url).hostname


if host_of(OLLAMA_URL) not in {"127.0.0.1", "localhost", "::1"}:
    raise SystemExit("This measure talks only to Ollama on this Mac.")


def request(path, body=None, timeout=180):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(
        f"{OLLAMA_URL}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read()


def ps():
    return json.loads(request("/api/ps", timeout=5))


def show(model):
    payload = json.loads(request("/api/show", {"model": model}, timeout=20))
    details = payload.get("details") or {}
    info = payload.get("model_info") or {}
    context = None
    for key, value in info.items():
        if str(key).endswith(".context_length"):
            context = value
            break
    return {
        "family": details.get("family"),
        "parameter_size": details.get("parameter_size"),
        "quantization": details.get("quantization_level"),
        "digest": (payload.get("digest") or "")[:12],
        "context_length": context,
    }


def preload(model, num_ctx):
    started = time.perf_counter()
    request(
        "/api/generate",
        {"model": model, "keep_alive": "2m", "options": {"num_ctx": num_ctx}},
        timeout=180,
    )
    return round(time.perf_counter() - started, 3)


def generate(model, num_ctx, think):
    body = {
        "model": model,
        "prompt": "Rispondi con una sola parola: pronto",
        "stream": True,
        "think": think,
        "keep_alive": "2m",
        "options": {"num_ctx": num_ctx, "num_predict": 32 if not think else 1024, "temperature": 0},
    }
    started = time.perf_counter()
    first = None
    tokens = 0
    eval_count = None
    prompt_eval_count = None
    eval_ms = None
    prompt_ms = None
    text = []
    data = json.dumps(body).encode()
    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/generate",
        data=data,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=180) as response:
        while True:
            line = response.readline()
            if not line:
                break
            item = json.loads(line)
            if item.get("response"):
                if first is None:
                    first = time.perf_counter() - started
                text.append(item["response"])
                tokens += 1
            if item.get("done"):
                eval_count = item.get("eval_count")
                prompt_eval_count = item.get("prompt_eval_count")
                if item.get("eval_duration"):
                    eval_ms = round(item["eval_duration"] / 1e6, 1)
                if item.get("prompt_eval_duration"):
                    prompt_ms = round(item["prompt_eval_duration"] / 1e6, 1)
    total = time.perf_counter() - started
    rate = None
    if eval_count and eval_ms:
        rate = round(eval_count / (eval_ms / 1000), 2)
    return {
        "ttft_s": None if first is None else round(first, 3),
        "total_s": round(total, 3),
        "stream_chunks": tokens,
        "eval_count": eval_count,
        "prompt_eval_count": prompt_eval_count,
        "eval_ms": eval_ms,
        "prompt_ms": prompt_ms,
        "tokens_per_s": rate,
        "chars": len("".join(text)),
    }


def median(values):
    return round(statistics.median(values), 3)


def main():
    model = os.environ.get("EARENDEL_MEASURE_MODEL", "qwen3.5:9b")
    num_ctx = int(os.environ.get("EARENDEL_MEASURE_CTX", "32768"))
    samples = int(os.environ.get("EARENDEL_MEASURE_SAMPLES", "5"))
    before = ps()
    loaded = preload(model, num_ctx)
    warm = [generate(model, num_ctx, False) for _ in range(samples)]
    thinking = generate(model, num_ctx, True)
    after = ps()
    ttft = [item["ttft_s"] for item in warm if item["ttft_s"] is not None]
    total = [item["total_s"] for item in warm]
    rate = [item["tokens_per_s"] for item in warm if item["tokens_per_s"] is not None]
    print(
        json.dumps(
            {
                "model": model,
                "num_ctx": num_ctx,
                "samples": samples,
                "show": show(model),
                "preload_s": loaded,
                "before": before.get("models") or [],
                "after": after.get("models") or [],
                "warm_think_false": warm,
                "one_think_true": thinking,
                "ttft_s": {"median": median(ttft), "min": min(ttft), "max": max(ttft)} if ttft else None,
                "total_s": {"median": median(total), "min": min(total), "max": max(total)} if total else None,
                "tokens_per_s": {"median": median(rate), "min": min(rate), "max": max(rate)} if rate else None,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

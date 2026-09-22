#!/usr/bin/env python3
"""Compare Earendel's chat models with the official Ollama library."""

import json
import urllib.request

CHOSEN = ("qwen3.5:4b", "qwen3.8:27b", "qwen3.6:35b-coding")
WATCH = (
    "qwen3.5",
    "qwen3.6",
    "qwen3.8",
    "qwen3.8-flash-next",
    "qwen3-coder",
    "qwen3-coder-next",
)


def manifest_bytes(library, tag):
    url = f"https://ollama.com/v2/library/{library}/manifests/{tag}"
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        data = json.loads(response.read().decode())
    return sum(layer.get("size", 0) for layer in data.get("layers") or [])


def main():
    print("Scelti:", ", ".join(CHOSEN))
    for library in WATCH:
        url = f"https://ollama.com/library/{library}/tags"
        request = urllib.request.Request(url, headers={"Accept": "text/html"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                page = response.read().decode("utf-8", "replace")
        except Exception as error:
            print(f"{library}: {error}")
            continue
        print(f"{library}: pagina libreria {len(page)} byte")
    for library, tag in (
        ("qwen3.8-flash-next", "125b-a6b-q4_K_M"),
        ("qwen3.8", "27b"),
        ("qwen3.6", "35b-coding"),
        ("qwen3.5", "4b"),
    ):
        try:
            size = manifest_bytes(library, tag)
        except Exception as error:
            print(f"{library}:{tag}: {error}")
            continue
        print(f"{library}:{tag}: {size / 1e9:.1f} GB")


if __name__ == "__main__":
    main()

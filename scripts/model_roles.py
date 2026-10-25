#!/usr/bin/env python3
"""Which model takes which role on this Mac: the hardware-aware choice (Hermes Agent's P3, adapted).

    python3 scripts/model_roles.py            # the role table for this Mac, as JSON

Hermes picks, among catalogue models that fit 80 % of RAM, the best one whose speed estimated from
a fixed 210 GB/s clears 20 tok/s (docs/research/hermes-agent/README.md §1.6). Earendel keeps the
rule's shape and changes its inputs:
  - memory: macOS's own GPU wired limit (`sysctl iogpu.wired_limit_mb`; 0 means the default, about
    75 % of RAM on Macs with 64 GB or more, about two thirds below), read only, never changed;
    minus Light, which stays resident for the chat;
  - speed and quality: only what was measured on a Mac of that memory class (LEARNINGS, the bench),
    never a bandwidth constant; an unmeasured model is never chosen;
  - licence: a model whose licence does not let Earendel ship it is never chosen, whatever it scores.
A candidate replaces a role holder only by a measured bench decision recorded in ROADMAP; until then
`rank` keeps today's holders first.
"""
import json
import subprocess

GIB = 1024 ** 3

# resident_gib: weights + 64k context; Heavy measured with /api/ps (21,864,193,718 bytes at num_ctx
# 65536, 2026-10-25), the others estimated as file size + 2 GiB. tok_s: measured short-prompt generation by memory class (GiB of RAM).
CATALOG = [
    {"tag": "qwen3.5:9b", "roles": ["light"], "resident_gib": 8.2, "shippable": True,
     "licence": "Apache-2.0", "tok_s": {64: None}, "rank": 0, "holder": "light"},
    {"tag": "qwen3.8:27b", "roles": ["medium"], "resident_gib": 18.5, "shippable": True,
     "licence": "Apache-2.0", "tok_s": {64: 8}, "rank": 0, "holder": "medium"},
    {"tag": "qwen3.6:35b-coding", "roles": ["heavy"], "resident_gib": 20.4, "shippable": True,
     "licence": "Apache-2.0", "tok_s": {64: 42}, "rank": 0, "holder": "heavy"},
    # Candidates (docs/research/model-refresh-2026-10): chosen only once measured and ranked.
    {"tag": "flint:40b-a2b-q4_1", "roles": ["heavy"], "resident_gib": 26.2, "shippable": True,
     "licence": "Apache-2.0", "tok_s": {}, "rank": None},
    {"tag": "glm-4.7-flash:q4_K_M", "roles": ["heavy"], "resident_gib": 19.7, "shippable": True,
     "licence": "MIT", "tok_s": {}, "rank": None},
    {"tag": "gemma4:31b-it-q4_K_M", "roles": ["medium"], "resident_gib": 20.6, "shippable": True,
     "licence": "Apache-2.0", "tok_s": {}, "rank": None},
    {"tag": "gpt-oss:120b", "roles": ["heavy"], "resident_gib": 62.5, "shippable": True,
     "licence": "Apache-2.0", "tok_s": {}, "rank": None},
    {"tag": "qwen3.5:122b-a10b-q4_K_M", "roles": ["heavy"], "resident_gib": 77.4, "shippable": True,
     "licence": "Apache-2.0", "tok_s": {}, "rank": None},
    {"tag": "hf.co/unsloth/Qwen3.8-Flash-Next-GGUF:UD-Q3_K_XL", "roles": ["heavy"], "resident_gib": 85.8,
     "shippable": False, "licence": "Qwen Community License 1.0 (separate licence needed for AI "
     "assistant products)", "tok_s": {}, "rank": None},
]
SPEED_FLOOR = {"light": 0, "medium": 8, "heavy": 20}  # tok/s, from measured job times (AGENTS.md §9)


def gpu_budget_gib(memsize, wired_limit_mb):
    """What Metal may wire: the explicit limit if set, else macOS's default share of RAM."""
    if wired_limit_mb:
        return wired_limit_mb / 1024
    ram = memsize / GIB
    return ram * (0.75 if ram >= 64 else 2 / 3)


def memory_class(memsize):
    ram = memsize / GIB
    return 128 if ram >= 128 else 64 if ram >= 64 else int(ram)


def speed(model, klass):
    """Measured tok/s on this memory class or a smaller one (a bigger Mac is never slower)."""
    known = [s for c, s in model["tok_s"].items() if c <= klass and s is not None]
    return max(known) if known else None


def recommend(memsize, wired_limit_mb=0):
    budget = gpu_budget_gib(memsize, wired_limit_mb)
    klass = memory_class(memsize)
    light = next(m for m in CATALOG if m.get("holder") == "light")
    roles, rejected = {"light": light["tag"] if light["resident_gib"] <= budget else None}, []
    room = budget - light["resident_gib"]  # Light stays resident for the chat
    for role in ("medium", "heavy"):
        chosen = None
        for model in sorted((m for m in CATALOG if role in m["roles"]),
                            key=lambda m: (m["rank"] is None, m["rank"] or 0, m.get("holder") != role)):
            why = None
            if not model["shippable"]:
                why = f"licence: {model['licence']}"
            elif model["rank"] is None:
                why = "not measured on the bench yet"
            elif model["resident_gib"] > room:
                why = f"needs {model['resident_gib']} GiB, {room:.1f} GiB free beside Light"
            elif model.get("holder") != role and (speed(model, klass) or 0) < SPEED_FLOOR[role]:
                why = f"slower than {SPEED_FLOOR[role]} tok/s or unmeasured here"
            if why:
                rejected.append({"role": role, "tag": model["tag"], "why": why})
            elif chosen is None:
                chosen = model["tag"]
        roles[role] = chosen
    return {"ram_gib": round(memsize / GIB), "gpu_budget_gib": round(budget, 1),
            "roles": roles, "rejected": rejected}


def this_mac():
    def sysctl(name):
        try:
            return int(subprocess.check_output(["sysctl", "-n", name], text=True, timeout=5).strip() or 0)
        except (OSError, ValueError, subprocess.SubprocessError):
            return 0
    return recommend(sysctl("hw.memsize"), sysctl("iogpu.wired_limit_mb"))


if __name__ == "__main__":
    print(json.dumps(this_mac(), indent=1))

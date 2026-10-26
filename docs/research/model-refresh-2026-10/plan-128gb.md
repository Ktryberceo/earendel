# The 128 GB Mac: what to run and measure there (2026-10-25)

The founder's second Mac (128 GB unified memory) is not reachable from the development Mac yet: no
SSH connection is configured (`~/.ssh/config` has only git hosts). Everything below is ready to
run once it is, by a session there or over SSH. Model facts and sources: [survey.md](survey.md).

## Why it matters

1. **Bigger models.** Weights of 65–90 GB plus a 64k context do not fit 64 GB (Metal gets ≈ 48 GB
   by default there). On 128 GB they do, with a 25–35 GB margin.
2. **A second GPU queue.** The bench and the training-data curriculum are GPU-bound (one job at a
   time per Mac). Two Macs halve the ≈ 18 GPU-days needed for 300 verified trajectories.
3. **Merging and converting fine-tuned weights.** Merging a LoRA into Heavy (35B, BF16 ≈ 71 GB) and
   converting it to GGUF needs ≈ 2.5× the weights on disk and one shard in memory; comfortable on
   128 GB, tight on 64 GB.

## Setup (founder, once)

1. On the 128 GB Mac: System Settings → General → Sharing → Remote Login on, for the founder's user.
2. On the development Mac: `ssh-copy-id <user>@<host>.local` with a dedicated key, and a `Host
   mac128` entry in `~/.ssh/config`. Sessions then reach it as `ssh mac128`.
3. Install Ollama (same version as the development Mac, today 0.40.9), Homebrew Python ≥ 3.11,
   Node ≥ 22, Rust (rustc, clang via Xcode CLT), ffmpeg; clone Earendel at the commit being measured.
4. Do not raise `iogpu.wired_limit_mb` unless a measurement shows the default (≈ 75 % of RAM ≈ 96 GB)
   is the limit; it is a system setting and the founder's decision.

## Models to pull there (pinned tags, licence)

| Role to test | Tag | Size | Licence | Why |
|---|---|---:|---|---|
| Non-Qwen reviewer, actor | `gpt-oss:120b` | 65 GB | Apache-2.0 | Official Ollama build, 5.1B active (fast); different family from Qwen for the review |
| Non-Qwen actor, Italian | `hf.co/unsloth/Mistral-Small-4-119B-2603-GGUF:UD-Q4_K_M` | 73.8 GB | Apache-2.0 | 6.5B active, native Italian; no official Ollama tag (third-party GGUF: record the file sha256) |
| Strongest Qwen that ships | `qwen3.5:122b-a10b-q4_K_M` | 81 GB | Apache-2.0 | 10B active MoE; candidate "Heavy+" |
| Ceiling, internal only | `hf.co/unsloth/Qwen3.8-Flash-Next-GGUF:UD-Q3_K_XL` | 90 GB | Qwen Community License 1.0 (**not shippable** in Earendel without a separate licence) | Highest independent index that fits (Artificial Analysis 40 vs 34 for Medium); tells how much a bigger model would buy |
| Baseline | `qwen3.6:35b-coding`, `qwen3.8:27b` | 22 + 17 GB | Apache-2.0 | Same tags as the 64 GB Mac: the comparison must include them on this machine |

Always the explicit quantized tag: untagged names may resolve to MLX builds, which panic on M1/M2
(LEARNINGS 2026-10-16). Check `ollama show <tag>` says `format gguf`, runner `llamacpp`.

## Exact commands

```bash
# 1. models (record digests: ~/.ollama/models/manifests/... sha256 per layer)
ollama pull gpt-oss:120b
ollama pull qwen3.5:122b-a10b-q4_K_M
ollama pull hf.co/unsloth/Mistral-Small-4-119B-2603-GGUF:UD-Q4_K_M
ollama pull hf.co/unsloth/Qwen3.8-Flash-Next-GGUF:UD-Q3_K_XL
ollama pull qwen3.6:35b-coding && ollama pull qwen3.8:27b

# 2. engine speed and stability first (short and ≈ 20k-token prompts), per model
/opt/homebrew/bin/python3 -B bench/tools/engine_speed.py --model gpt-oss:120b

# 3. the bench quick tier, actor = candidate, reviewer = Heavy (the app's choice)
/opt/homebrew/bin/python3 -B bench/run.py --task quick --model gpt-oss:120b --loop tool --offline

# 4. reviewer comparison on the labelled review benchmark (21 sources)
/opt/homebrew/bin/python3 -B tests/review_evaluation.py --model gpt-oss:120b --reviewer v2 \
    --evidence-root <primary checkout with output/ear-104> --output output/review-benchmark/gpt-oss-120b

# 5. routing, for a candidate router
/opt/homebrew/bin/python3 -B bench/routing/evaluate.py --model <tag> --set bench/routing/heldout-h1.json
```

(`engine_speed.py` options: read its `--help` first; it is the M1.7 tool.)

## What to measure, and the decision rule

| Measure | Why | Rule |
|---|---|---|
| Tokens/s at short and ≈ 20k-token prompts; cold load time | Time limits derive from measured speed (AGENTS.md §6); a cold load over ≈ 230 s breaks the brief's limit | Record; a model slower than Medium (8 tok/s) at 20k is actor-only for overnight work |
| Engine errors over 2 h of real jobs | M1.7: stability first | Any panic → not adopted |
| Quick-tier pass rate per domain, same commit as the 64 GB baselines | The north-star metric | Adopt an actor only if ≥ 10 points over Heavy with no extra false PASS (the 2026-10-19 rule for loops, applied to models) |
| Review benchmark: correct / false accepts | False accepts are the worst outcome | A reviewer with fewer false accepts than Heavy and ≤ 13 min per review replaces it on 128 GB |
| Routing held-out sets | Router role | ≥ 97 % first action correct and median ≤ Light's 7.2 s |
| Italian: brief summary and chat answer on 5 Italian requests | Product language | No regression vs Medium |

Every result goes to `bench/results.jsonl` with the machine named in `notes` ("mac128"), because
speeds differ between the two Macs and must never be compared across them.

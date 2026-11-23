# Inkling 2 Mini on the M2 Max (2026-11-23)

Question (founder, 2026-11-23): does Thinking Machines' Inkling 2 Mini make Arc better on this Mac, and
can llama.cpp be upgraded for it without making Light, Medium and Heavy worse?

Evidence: `output/inkling-2-mini/` (report in Italian, raw runs, tools). All runs on the MacBook Pro
M2 Max 64 GB, macOS 27, one model job at a time; the load average is written beside every speed.

## Sources (read 2026-11-23, official only)

- Model card `thinkingmachines/Inkling-2-Mini` (commit `b85c3cfa`, 2026-11-21): Apache-2.0, 26.4B
  parameters, 3.4B active (5.4B effective with three loop passes), 24-layer looped MoE (middle 12
  layers run three times, 8 of 128 experts), images in, text out, context up to 1M, native NVFP4.
  Its template reads `reasoning_effort` (none … max, default 0.9), not `enable_thinking`. The card
  warns of repetitive reasoning; it names no llama.cpp version.
- llama.cpp: `inkling2`/`inkling2_loop` arrive in b12600 (#32694); b12611 (#32704) fixes the loop
  passes losing the per-expert scales (gibberish before, per Unsloth's note); b12641 fixes the vocab.
  Pinned: **b12649**, commit `1f8baae28d096624bd47d33d2d179ec479d47720`, macOS arm64 archive SHA-256
  `04db8281b11189b91b159c7890688b7dc3bc62a95fe81ec5c8078067be5bb4ad` (= GitHub's digest).
- GGUF: `ggml-org/Inkling-2-Mini-GGUF` (commit `e8a2cecf`) `Inkling-2-Mini-IQ4_NL.gguf`
  17,627,940,768 bytes, SHA-256 `cbdf3fa9…f4`; projector `mmproj-Inkling-2-Mini-Q8_0.gguf`
  345,910,944 bytes, `23328727…bb`. Both hashes match Hugging Face's LFS ids after download.
  Unsloth's `Mainline_Support/Inkling-2-Mini-UD-Q4_K_M.gguf_file` (16,610,544,608 bytes, `78fcedcf…ae`)
  was tried first and rejected (below). No plain q4_K_M of Inkling exists that Metal can run.

## Results

**Engine upgrade b11960 → b12649** (`llama-server` with Earendel's preset flags, 256K, q8_0 KV, quiet
Mac, load < 8): every level gives the same answers (17×23, a needle in a 22,205-token prompt, the text
and shapes of a known image) and keeps its speed:

| Level | short gen tok/s b11960 → b12649 | 22K prompt tok/s | memory (router measure) |
|---|---|---|---|
| Light qwen3.5:9b | 46.3 → 50.9 | 431 → 495 | 11.09 GB |
| Medium qwen3.8:27b | 15.4 → 14.9 | 117 → 132 | 26.56 GB |
| Heavy qwen3.6:35b-coding (MTP) | 60.1 / 65.8 → 57.2 / 67.3 | 675 / 776 → 681 / 768 | 25.35 GB |

Heavy was run twice per build; the first b12649 run had another session's build start mid-run.

**Inkling 2 Mini IQ4_NL on b12649**: 26.1–26.5 tok/s generating, 189–191 tok/s reading a 23K prompt
(Heavy: 57–67 and 680–776). Memory by llama-server's own measure at q8_0 KV: 21.4 GB at 32K, 25.4 at
64K, 29.3 at 96K, 33.3 at 128K, 49.1 at 256K, of which 27.3 GB are compute buffers that scale with
ubatch × context (ubatch 128: 6.8 GB, 28.6 GB in all at 256K; its reading speed was not measured on a
quiet Mac). Beside Light on 64 GB the largest context that fits is 96K. Images: right («CODICE
4817-KZ», red square, blue circle). With `reasoning_effort: "none"` it still writes a short reasoning
(89–706 tokens), so a small output limit cuts the answer. Once, at ubatch 512, it refused to read a
code out of the 22K document («è una nota interna»); at ubatch 128 it answered.

**One-shot Arc Bench proxy** (8 single-file tasks, request.txt only, hidden verifiers, one sample each,
no tools, no review; Heavy at its card's sampling with thinking, Inkling at temperature 1.0 and its
default effort, 24,576 output tokens): **Inkling 7/8, Heavy 3/8**. Inkling's one failure ran out of
tokens while reasoning (no code). It took 2.5–4× longer per task (7–18 min against 3–5.5 min).

**Arc's own developer job** could not be compared: `bench/run.py` drives the frozen Python job, which is
not run any more (AGENTS.md), and the Rust host has no bench runner.

**Chat in the app: not done.** This branch's signed build started with Inkling as Heavy (the engine
measured it and loaded it beside Light: 96K/29.3 GB, then 64K/25.4 GB with `ctx` set), but the live
suite's background typing does not reach the composer after an `open` launch (2 requests BLOCKED), and
its foreground mode found no 10 idle minutes before the 14:00 hand-over. Zero requests were sent.

## What did not work, and why

- Unsloth's «UD-Q4_K_M» keeps all 40 expert tensors (20.4B of 26B parameters) in NVFP4. b12649's
  Metal backend refuses NVFP4 matmul (`ggml_metal_supports_mul_mat_op`), so they run on the CPU with
  90 graph splits: 0.24 tok/s generating, 4 tok/s reading. Read a quant's tensor types before downloading.
- The engine's shape formula (`role_files::check`) could not read Inkling's per-layer KV head array and
  would have missed its compute buffers. «Usa per» now asks llama-server itself (`check_measured`).

## Proposal (the founder decides)

Not a default change. Inkling 2 Mini is in the Heavy catalog as an alternative, not recommended. As
Heavy it would be markedly more accurate on single programs and 2.5–4× slower, with 96K of context at
most beside Light (64K to take Heavy's 25 GB). Before any switch: a Rust bench runner for the
developer job, then the quick tier with both models and the same reviewer.

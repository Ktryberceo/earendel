# M1.7 — Heavy engine: GGUF instead of MLX

Date: 2026-10-18/19. Mac: M2 Max 64 GB, macOS 27.0.1, Ollama 0.40.6.
Builds compared: `qwen3.6:35b-coding` as installed (MLX nvfp4, digest `dd970bac`) and
`qwen3.6:35b-a3b-coding-mtp-q4_K_M` (GGUF Q4_K_M, llama.cpp runner with MTP speculative
decoding, digest `6f7983ca`). The registry manifest of `35b-coding` is this same GGUF (22.62 GB,
same layers); Ollama picks the MLX build on Macs by itself.

## Why

Heavy MLX panicked on 0.40.6: `cache: offset N exceeds N-1 stored keys` during a reviewer call
and Metal "Impacting Interactivity" on 83k-token Goose prompts (LEARNINGS 2026-10-18). Light and
Medium already run as GGUF for the same class of MLX failures.

## Speed (same prompts, `bench/tools/engine_speed.py`, `speed-20261018-222502.json`)

Three runs each, a fresh nonce per prompt (no prefix-cache reuse), `num_ctx` 32768, `think` off.

| | MLX nvfp4 | GGUF Q4_K_M |
|---|---|---|
| Cold load | 8.9 s | 9.1 s |
| Short prompt (≈ 85 tokens), prompt eval | 330–380 tok/s | 380–420 tok/s |
| Short prompt, generation | 65–69 tok/s | 42–71 tok/s |
| ≈ 19.8k-token prompt, prompt eval | 605–770 tok/s | 270–350 tok/s |
| After ≈ 19.8k tokens, generation | 54–62 tok/s | 18–24 tok/s |

GGUF was fully in GPU memory (`size_vram` = `size`, 22.1 GB, Flash Attention on): the long-context
gap is the engine, not an offload. Medium for scale: 8–10 tok/s.

## Stability (real Heavy jobs)

`bench/run.py --loop tool --model qwen3.6:35b-a3b-coding-mtp-q4_K_M --review-model <same>`:
the app's tool loop with reviewer v2, GGUF as actor **and** reviewer, 22:26 → 00:33.

- 8 jobs, **120.5 minutes of job time**, 555 `/api/chat` calls, all HTTP 200.
- `~/.ollama/logs/server.log` over the whole window: no `panic`, no Metal error, no
  `stored keys`, no out-of-memory, no runner restart.
- Outcomes (`bench/results.jsonl`, commits `87e16b72`, `632d2f15`): u05 PASS (L3, 97.0 %
  validation) in all 7 runs, 13–19 minutes each; u04 FAIL once, in the model's code, not the
  engine: its 16 neurons start on a narrow diagonal of the RGB cube and the window showed a
  swatch (130, 55, 236) that is on no part of the screen, missing the app's dark colour
  (audit line 34 in `bench/results.jsonl`). An earlier version of this note blamed the host
  capture (M1.6); M1.6 was refuted, the capture sees the app's window.
- Round 1 ran u05 and u04 with the screen-based u04 L3 verifier. From round 2 the loop ran u05
  only, whose verifier trains and scores in Python and never uses the screen (the founder was
  using the Mac). **The stability loop has no screen-based L3 after round 1.**

For comparison, MLX Heavy delivered u05 (tool loop + reviewer v2) in 474 s on 2026-10-18 and
reviews took 5–13 minutes: the GGUF job is about 1.8× slower end to end.

## Decision

Heavy moves to GGUF. Stability is what M1.3 (Heavy reviewing by default) and long job
sequences need; GGUF is still 2–6× faster than Medium. Revisit MLX at the next model refresh (M7)
if a later Ollama fixes the MLX cache panic.

Mechanism: `prepare_models.SOURCES[HEAVY]` points to the GGUF tag. At the next app start
`replace_installed_heavy()` replaces an installed non-GGUF Heavy under the canonical name (as
Light and Medium were); a failed replacement does not block startup and "Scarica Arc Heavy"
retries. A new Heavy download gets the GGUF directly. On this Mac the GGUF blobs are already
present, so the switch needs no download. No session deleted the MLX weights.

Not measured: an equally long MLX stability run under the same jobs (its failure modes are in
LEARNINGS); quality differences beyond the u04/u05 outcomes.

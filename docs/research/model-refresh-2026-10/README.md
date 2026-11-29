# Model refresh 2026-10: candidates, roles, context, speculative decoding

Session C (M1.21). Survey with sources: [survey.md](survey.md). 128 GB: [plan-128gb.md](plan-128gb.md)
and the Italian procedure [PROCEDURA-128GB.md](PROCEDURA-128GB.md). Hermes Agent items assigned here:
#8–#12 of the 2026-10-26 adoption list (context, speculative decoding, supply chain).

## Downloads (official sources, pinned, 2026-10-25/26)

| Model | Source | Size | Licence | Pin |
|---|---|---:|---|---|
| Flint 40B-A2.5B | `ollama pull flint:40b-a2b-q4_1` | 26.0 GB | Apache-2.0 | manifest sha256 `5211b150…3c4a`, weights blob `sha256:43c07bac…a4b`; GGUF, llama.cpp runner, tools + thinking |
| GLM-4.7-Flash | `ollama pull glm-4.7-flash:q4_K_M` | 19 GB | MIT | Ollama manifest |
| Gemma 4 31B | `ollama pull gemma4:31b-it-q4_K_M` | 20 GB | Apache-2.0 | Ollama manifest |
| Hermes 4.3 36B | `ollama pull hf.co/NousResearch/Hermes-4.3-36B-GGUF:Q4_K_M` | 21.8 GB | Apache-2.0 | HF repo sha `9ce6f623` (official Nous GGUF) |
| Medium with MTP head | `ollama pull qwen3.8:27b-mtp-q4_K_M` | 18 GB | Apache-2.0 | Ollama manifest |
| DFlash draft for Medium | HF `z-lab/Qwen3.8-27B-DFlash2-GGUF` rev `2d9571f8`, `Qwen3.8-27B-DFlash2-Q4_K_M.gguf` | 1.14 GB | Apache-2.0 | sha256 `1a25c568…1ebd` (Hermes's catalog pins the same revision) |
| LoRA pilot base | HF `Qwen/Qwen3.5-2B` rev `15852e8c` | 4.5 GB | Apache-2.0 | `model.safetensors` sha256 `aa33250c…80b1` |

## Context: real jobs fill the window (Hermes #10)

Measured from the 26 Heavy tool-loop runs since the 2026-10-20 loop rebuild
(`output/bench/2026-10-2*/…/history.json`, per actor turn: `context_bytes` of the view sent and
Ollama's `prompt_eval_count + eval_count`):

- 25 of 26 runs reached the 144 KiB view budget (`TOOL_CONTEXT_BYTES`); median peak 144.9 KiB,
  maximum 147.4 KiB ≈ 42k tokens; on average 13 turns per run sat above 85 % of it, so elision of
  older exchanges is the normal state of a job, not an exception.
- Largest prompt + output in one turn: 57,373 tokens (median of run peaks 42,443) against
  `ACTOR_NUM_CTX` 65,536 and up to 16,384 output tokens: the window is effectively full.
- Hermes's policy (64K floor, 144K target, grow at 85 % use) comes from 161 real sessions ("66 %
  complete uncompressed in 64K, 82 % in 96K, 91 % in 144K").

Not yet known: whether elision costs passes (every run elides, passes too). The experiment is an A/B
on the quick subset with `ACTOR_NUM_CTX` 131,072 and a 288 KiB view against today's values, same
commit; Heavy's resident size must be read with `/api/ps` at 128K first (21.9 GB at 64K, hybrid
attention keeps the KV cache small). The switch is in `developer_tools.py` (session A's file): sent
to session A as a finding.

## Speculative decoding for Medium (Hermes #11)

Ollama already speculates with MTP heads: Heavy's Modelfile has a second weight blob and
`draft_num_predict 2`; the library has `qwen3.8:27b-mtp-q4_K_M` for Medium. Hermes pairs Qwen3.8 27B
with a DFlash draft at depth 7 (llama.cpp ≥ b11370; this Mac has build 11669 with
`--spec-type draft-dflash`). `bench/tools/spec_speed.py` measures four arms on the same GGUF and
prompts: Ollama plain, Ollama MTP, llama-server plain (engine control), llama-server DFlash. Results
and a 4-task bench parity check for the MTP tag: pending GPU (queued).

## Supply chain (Hermes #12)

The app bundles no pip or npm packages; its CPython is downloaded from a pinned
python-build-standalone release and checked against a SHA-256 before use (`scripts/bundle-python.sh`).
The four Docker images were pinned only by tag; they are now pinned by digest (`tag@sha256:…`, the
digests of the images running on the development Mac), with `tests/test_supply_chain.py`. Still
unpinned: `scripts/mac-setup.sh` downloads Docker Desktop and Ollama from their "latest" URLs with no
checksum (proposal: versioned URLs plus SHA-256, and `spctl`/`codesign` checks before install; it
changes the installer, so it needs a native install test).

## Medium's own failure clusters (sent to session A, 2026-10-26)

Evidence: session A's four Medium runs (`output/bench/2026-10-26/*-qwen3.8_27b-tool`, commit
`43eb3289`), next to Heavy's on the same tasks; `bench/tools/run_profile.py` plus per-turn metrics.

| Task | Outcome | Turns | Actor generation | Cause |
|---|---|---:|---:|---|
| hw-sensor-frames-python | **pass** | 17 | 26 min of 46 | — |
| ml-kmeans-python | fail, 60-min deadline; retained source **passes** the verifier | 40 | 42 min of 60 | 3 acceptance refusals with no cause shown |
| sw-csv-group-report-rust | fail, deadline | 12 | 36 min of 60 | brief timed out at 240 s; program wrong at the end |
| ml-kohonen-screen-colors-v2 | fail, delivered wrong | 18 | 23 min of 55 | model: 2 colours for 7–8; review accepted |

1. **Speed is Medium's binding limit.** 8.2–8.9 tok/s generation (Heavy 33–55 on the same tasks),
   with about as many tokens per job (11.7k–22.4k). Every host limit is fixed in seconds and was set
   at Heavy's speed: the brief's 240 s fits Medium's 7.5–10.3 KB briefs (≈ 250–320 s) only by luck;
   the 3,600 s deadline ends Medium after 12–40 turns where Heavy uses up to 80. AGENTS.md §6 asks
   for limits derived from measured speed. **Environment** (developer_brief/runtime, session A).
2. **Acceptance shows no cause.** kmeans: three refusals "printed '' with exit code 2". The program's
   own error went to stderr, which the failure text omits, and the text shows the example's
   arguments, not the host's rewritten argv (`build/acceptance-in/points.csv`). Medium answered with
   path-guessing code. None of the 10 saved source states fails when re-run through the host's own
   `run_program` today; the spec is not saved in history, so the exact cause stays open.
   **Environment** (developer_acceptance, session A): show argv and stderr, save the spec.
3. **Time outside the actor:** 14–30 min per job (brief, acceptance, observe_app, Heavy's review,
   model reloads); not yet broken down per phase. **Measure first.**
4. **Model-only:** the Kohonen app (wrong colour count) and the CSV parser's edge cases.

## Bench comparison and roles

Pending GPU (queued behind session A): quick tier (15 tasks) on frozen main `8b64ba53` for Medium,
Flint, Heavy, GLM-4.7-Flash, Gemma 4 31B, then Hermes 4.3 36B; routing held-out sets for Light,
Flint, GLM; review benchmark (21 labelled sources) with Heavy, Gemma, GLM as reviewer.

# Open-weight coding/agentic models for Arc — survey as of 2026-10-25

Scope: candidates for Arc's actor (multi-turn tool-calling coding agent), router (fast first tool call)
and reviewer (non-Qwen judge). Nothing was downloaded or run. All Ollama tag pages were fetched on
2026-10-25 (they show only relative dates such as "3 days ago").

Legend: **[V]** = vendor-reported, **[I]** = independent (leaderboard named), **[E]** = my estimate,
**[?]** = could not confirm.

## How the estimates were made

- **Speed [E]:** M2 Max ≈ 400 GB/s. Bytes read per token ≈ active params × bits/8 (Q4_K_M ≈ 4.8 bits,
  q4_1 ≈ 5 bits, MXFP4 ≈ 4.25 bits). Theoretical ceiling = 400 ÷ bytes per token. Real llama.cpp
  decode on Apple Silicon is usually 40–60% of that ceiling, and less at long context. A sanity check:
  your own measurement of qwen3.8:27b dense at 8–10 tok/s matches 27B × 4.8 bits ≈ 16 GB/token, which
  gives a 25 tok/s ceiling and about 40% efficiency.
- **Fit [E]:** weights + KV cache at 64k (f16) + ≈10 GB for macOS and other apps. A 64 GB Mac gives
  Metal about 48 GB by default (≈75%). Raising the limit with `iogpu.wired_limit_mb` is a system
  setting, so the founder must decide it.
- **Artificial Analysis Intelligence Index v4.3.2 [I]** (artificialanalysis.ai, fetched 2026-10-25).
  The index was rescaled in 2026, so the numbers are low and only comparable with each other.
  Reference points: Qwen3.8 27B (xhigh) 34, Qwen3.6 35B-A3B 18.

## 0. Current Arc models (baseline)

| Model | Licence | Params | Ollama tag (size) | Independent | Vendor |
|---|---|---|---|---|---|
| Qwen3.8-27B (Medium), 2026-08-14 | Apache-2.0 | 27B dense, 256K ctx | `qwen3.8:27b-q4_K_M` 18 GB (also `-mtp-q4_K_M` 18 GB) | AA index **34** [I], the highest open model under 100B on AA | SWE-bench Pro 61.7, Terminal-Bench 2.1 (Terminus) 73.0, LiveCodeBench v6 90.3 [V, HF card] |
| Qwen3.6-35B-A3B (Heavy), 2026-04-16 | Apache-2.0 | 36B / 3B MoE | `qwen3.6:35b-a3b-coding-mtp-q4_K_M` 23 GB, `qwen3.6:35b-a3b-q4_K_M` 24 GB | AA index 18; AA Coding Index 35.2 [I, AA article 2026-06-09] | — |

Note: the default `qwen3.6:*` and `qwen3.8:*` tags without a quant suffix show size ranges (for
example "23–24GB"), which suggests per-platform variants. On a Mac they may resolve to MLX builds.
Always pull the explicit `-q4_K_M` tag (MLX panics on M2; see LEARNINGS).

## 1. Fits 64 GB: actor and router candidates

| Model | Date / org | Licence (AGPL redistribution OK?) | Params / arch / ctx | Ollama tag (size) / HF GGUF | 64k fit on 64 GB | M2 Max speed | Agentic coding numbers | Italian |
|---|---|---|---|---|---|---|---|---|
| **Flint** | 2026-10-19/21, Recursive (RecursiveSI) | **Apache-2.0**: yes | 39.8B total / ≈2.5B active MoE (256 experts, 6+1 shared); 49 layers, 35 sliding-window (513) + 14 full attention, 4 KV heads; **262K** ctx | `flint:40b-a2b-q4_1` **26 GB** (metadata "arch flint, Q4_1", so llama.cpp/GGUF); `flint:40b` / `latest` 23 GB, format not stated; `40b-a2b-qat-int4` 23 GB is safetensors with config.json, likely the new engine/MLX path; `40b-a2b-gguf-nvfp4` is labelled MLX. No official HF GGUF found; HF has BF16 (80 GB) plus a "quantizations" browser [?] | Yes, easily: 26 GB + KV ≈2 GB (only 14 full-attention layers) | [E] ceiling ≈ 2.5B × 5 bit ≈ 1.6 GB/token, so ≈250 tok/s; realistic **≈90–140 tok/s** short context. [V] >125 tok/s on M4 Pro (Ollama X post, Recursive) | [V] SWE-bench Verified **74.2** (mini-swe-agent), Terminal-Bench 2.1 **54.9** (Terminus 2), SWE-bench Pro v2 89.7; avg pass@1 over ≥5 runs. **No independent numbers yet** (too new for AA; OpenHands gave day-0 support but published no scores) | Not stated [?] |
| **Gemma 4 31B** | 2026-04-02, Google | **Apache-2.0**: yes | 30.7B dense, 60 layers, sliding window 1024 + global layers; 256K ctx; text and image | `gemma4:31b-it-q4_K_M` **20 GB**; `gemma4:31b-it-qat` 19 GB | Yes: 20 GB + KV ≈3–6 GB [E] | [E] ceiling ≈ 400 ÷ 18.6 GB ≈ 21, so **≈7–10 tok/s** (like qwen3.8:27b) | [V] LiveCodeBench v6 80.0, Codeforces 2150, τ2 (avg) 76.9. [I] AA index 15 | Pretrained on 140+ languages, 35+ supported out of the box [V] |
| **Gemma 4 26B-A4B** | 2026-04-02, Google | **Apache-2.0**: yes | 26B / 3.8B active MoE; 256K | `gemma4:26b-a4b-it-q4_K_M` **18 GB**; `-it-mtp-q4_K_M` 19 GB | Yes | [E] ceiling ≈ 175, so **≈50–70 tok/s** | [V] LCB v6 77.1, τ2 68.2. [I] AA index 17 | As above |
| **GLM-4.7-Flash** | early 2026, Z.ai | **MIT**: yes | 31.2B / ≈3B active MoE; 198K in Ollama (sources disagree: 128K or 200K) | `glm-4.7-flash:q4_K_M` **19 GB** | Yes | [E] **≈50–70 tok/s** | [V via 3rd-party write-up] SWE-bench Verified 59.2, τ2 79.5. [I] AA Coding Index 25.9 (2026-06) | Not stated [?] |
| **Granite 4.2 30B** | 2026-08-25, IBM | **Apache-2.0**: yes | ≈30B (HF reportedly 29B); dense vs hybrid-MoE **not confirmed** [?]; 128K | `granite4.2:30b-q4_K_M` **18 GB** | Yes | Depends on architecture [?]: dense ≈8–10, MoE ≈30–60 | [V] SWE-bench Verified 57.0, Terminal-Bench 2.1 29.24, BFCL v4 61.39. [I] AA index 13 | Granite claims ~12 languages including Italian (earlier Granite cards) [?] |
| **Devstral Small 2** (2512) | 2025-12-09, Mistral | **Apache-2.0**: yes | 24B dense; 384K in Ollama | `devstral-small-2:24b-instruct-2512-q4_K_M` **15 GB** | Yes | [E] ≈10–13 tok/s | [V] SWE-bench Verified 68.0. [I] AA index 8; AA marks it **deprecated** | Mistral: strong Italian |
| **North Mini Code** | 2026-06-09, Cohere | **Apache-2.0**: yes | 30B / 3B MoE; 256K | **No Ollama library tag found**; HF weights (GGUF not confirmed) [?] | Yes | [E] ≈50–70 | [I] AA Coding Index 33.4, Terminal-Bench v2.1 35.6% and TB Hard 31.1% (AA via aggregator, 2026-08), τ²-Telecom 37% | [?] |
| **Nemotron 3 Nano 30B-A3B** | 2025-12, NVIDIA | NVIDIA Nemotron Open Model License: commercial use and redistribution OK, but **rights terminate if safety guardrails are bypassed**, and NVIDIA may change the terms | 30B / ≈3–3.5B hybrid Mamba-MoE; 1M ctx | `nemotron-3-nano:30b-a3b-q4_K_M` **24 GB** | Yes | [E] ≈50–70 | [V] 38.8 SWE-bench Verified (OpenHands, cited by digitalapplied). [I] AA index 9 | [?] |
| **gpt-oss-20b** | 2025-08-05, OpenAI | **Apache-2.0**: yes | 21B / 3.6B MoE; 128K | `gpt-oss:20b` **14 GB** (MXFP4) | Yes | [E] ≈60–90 | [I] AA index 9 (high) | Multilingual, weaker than Gemma/Qwen [?] |

Excluded for 64 GB: Qwen3-Coder-30B-A3B (superseded by Qwen3.6-35B-A3B, which Arc already uses).
Mistral Small 4 at UD-IQ3_XXS (42.8 GB) fits only by raising the Metal wired limit, with
quality loss. Qwen3-Coder-Next 80B was already rejected.

## 2. Fits 128 GB only

| Model | Date / org | Licence | Params / arch / ctx | Ollama tag or HF GGUF (size) | M2-class speed (128 GB Mac bandwidth unknown; M2 Max assumed) | Numbers | Italian |
|---|---|---|---|---|---|---|---|
| **gpt-oss-120b** | 2025-08-05, OpenAI | **Apache-2.0** (plus a usage policy) | 117B / 5.1B MoE; 128K | `gpt-oss:120b` **65 GB** (MXFP4, official) | [I-ish] community omlx.ai table (2026-03-08): M2 Max 96 GB, 4-bit, **≈45–55 tok/s** (columns unlabelled, runtime unknown) | [I] AA index 12. [V via NVIDIA card] SWE-bench (OpenHands) 41.9 | Multilingual |
| **Mistral Small 4** (119B-2603) | 2026-03-16, Mistral | **Apache-2.0** | 119B / 6.5B MoE (128 experts, 4 active); 256K; text and image | **No official Ollama tag**; `hf.co/unsloth/Mistral-Small-4-119B-2603-GGUF:UD-Q4_K_M` **73.8 GB** (UD-Q3_K_XL 54.8 GB). llama.cpp support merged (PR #20649, release b8388); unsloth says to use `--jinja` | [E] ceiling ≈ 400 ÷ 3.9 GB ≈ 100, so **≈35–50 tok/s** | [I] AA index 11 (reasoning), fast and token-frugal | **Native Italian (Mistral)** |
| **Qwen3.5-122B-A10B** | early 2026, Alibaba | **Apache-2.0** | 122B / 10B MoE; 256K | `qwen3.5:122b-a10b-q4_K_M` **81 GB** | [E] ≈25–35 tok/s | [I] AA index 16. [V via NVIDIA Nemotron card] SWE-bench OpenHands 66.4, Terminal-Bench Core 2.0 37.5 | 200+ languages |
| **Nemotron 3 Super 120B-A12B** | 2026-03, NVIDIA | Nemotron Open Model License (guardrail clause). The Ollama page shows an "Evaluation License" notice instead, so this **conflicts**; check before redistributing | 120B / 12B hybrid Mamba-MoE; 256K in Ollama (1M claimed) | `nemotron-3-super:120b-a12b-q4_K_M` **87 GB** | [E] ≈20–30 tok/s | [V] SWE-bench (OpenHands) 60.47, Terminal-Bench Core 2.0 31.0. [I] AA "Nemotron 3.5 Super VL" index 26 (a newer 3.5 VL variant on AA, no Ollama tag found) | [?] |
| **Qwen3.8-Flash-Next** | 2026-08-26, Alibaba (preview of the Qwen4 architecture) | **Qwen Community License 1.0: RESTRICTIVE.** Companies offering an AI work-assistant or MaaS need a separate Qwen licence before commercial use (no threshold); >100M MAU or >$20M/month revenue must show the model name; internal use is exempt. Earendel *is* an AI coding assistant, so **do not ship it without legal clarity**; benchmarking internally is OK | 125B / 6B active (+51B n-gram embedding, +4B MTP; 180B on disk), Gated DeltaNet + sparse attention, 512 experts; 262K (1M with YaRN) | Ollama official `qwen3.8-flash-next:125b-a6b-q4_K_M` **120 GB** (too big for 128 GB with context). `hf.co/unsloth/Qwen3.8-Flash-Next-GGUF:UD-IQ3_XXS` **82.0 GB** or `UD-Q3_K_XL` **90.0 GB**; unsloth recommends 96 GB+ | [E] ≈6B active at ≈3.5 bit, so ≈35–50 tok/s | [I] **AA index 40**, the highest open model that fits a 128 GB Mac. [V] SWE-bench Pro 62.5, SWE-bench Multilingual 81.0, Toolathlon 73.5, LCB v6 91.9 | Qwen: broad multilingual |
| Mistral Medium 3.5 | 2026-04-29, Mistral | Modified MIT, **revenue cap (≤$20M/yr per NVIDIA docs)** [?] | 128B **dense**; 256K | No official Ollama tag found | [E] ≈3–5 tok/s, too slow for 80-turn loops | [V] SWE-bench Verified 77.6. [I] AA index 14 | Native Italian |
| Devstral 2 (123B) | 2025-12, Mistral | Modified MIT with revenue restriction | 123B dense | — | [E] ≈3–5 tok/s | [V] SWE-bench Verified 72.2 | — |

Too large even for 128 GB (not downloadable as practical candidates): GLM-5 / 5.2 (744–753B / 40B, MIT),
Kimi K3, DeepSeek V4 (MIT), MiniMax M3 (≈428B / 23B, restrictive licence), Mistral Large 4
(1.05T), Muse Spark Open (816B). These are cloud-only in Ollama.

Not found / not released: Qwen 4 / "Qwen 4 Coder" (no verified weights), GLM-5-Air or GLM-5-Flash,
gpt-oss successor (none as of 2026-10), Phi-5, Devstral Small 3, Seed-OSS 2, Kimi-Linear update.
Ling 3.0 Flash licence is contradictory across aggregators [?].

## 3. Ollama tool-calling issues to watch (per family)

- **Qwen3.5/3.6:** ollama/ollama#14493. Ollama maps Qwen 3.5 to a Hermes JSON tool pipeline,
  but the model was trained on the Qwen3-Coder XML format. Repetition penalty is dropped by the Go
  runner. ZeroClaw#3079 reports a 500 "unexpected `<parameter>`" error.
- **gpt-oss:** Harmony-format parsing failures surface as opaque errors in clients (continuedev
  continue#9249). LM Studio had to add a gpt-oss grammar for llama.cpp.
- **Gemma 4:** it uses its own tool-call tokens. Reported failures: gemma4:e4b on Ollama 0.20.2
  (opencode#20995, fixed by ollama#15241); 12b/26b ignore or duplicate tool results (Kotlin Slack);
  31B emits fake tool-shaped text when no schema is given (HF discussion #136).
- **GLM:** LM Studio 0.4.7 (2026-03-18) needed GLM tool-call parser fixes. No specific Ollama issue
  was found for glm-4.7-flash.
- **Flint:** new architecture, template is `{{ .Prompt }}` (renderer built into Ollama). Its tool-call
  parsing is untested by third parties. The model card asks clients to **preserve the returned
  `reasoning_content` in history**, so check that Arc's loop keeps the `thinking` field.

## 4. Recommendations

### 64 GB Mac (benchmark in this order)
1. **`flint:40b-a2b-q4_1` (26 GB):** actor and router candidate. Apache-2.0, 2.5B active, so it
   should run several times faster than qwen3.6:35b-a3b. Vendor SWE-bench Verified 74.2 and
   Terminal-Bench 2.1 54.9 are the best claims in its size class, but nothing is independent yet.
   Use the q4_1 tag because it is the one whose metadata shows a llama.cpp (GGUF) build. Check first
   that `ollama show` reports a non-MLX format.
2. **`gemma4:31b-it-q4_K_M` (20 GB):** non-Qwen reviewer. Apache-2.0, dense, τ2 76.9 and LCB v6 80
   (vendor), strong multilingual including Italian. As a reviewer it needs few tool calls, so
   Gemma's tool-call quirks matter less.
3. **`glm-4.7-flash:q4_K_M` (19 GB):** second non-Qwen option (MIT), a fast 3B-active MoE. Vendor
   SWE-bench Verified 59.2 and τ2 79.5. It is a fallback reviewer or router if Gemma's judging is
   weak. (`gemma4:26b-a4b-it-q4_K_M`, 18 GB, is an alternative.)

### 128 GB Mac
1. **`gpt-oss:120b` (65 GB):** non-Qwen reviewer/actor. Apache-2.0, official Ollama build,
   5.1B active, community ≈45–55 tok/s on M2 Max.
2. **`hf.co/unsloth/Mistral-Small-4-119B-2603-GGUF:UD-Q4_K_M` (73.8 GB):** non-Qwen actor.
   Apache-2.0, 6.5B active, native Italian. There is no official Ollama tag, so it is pulled from HF;
   check tool calling with `--jinja`-equivalent templates.
3. **`hf.co/unsloth/Qwen3.8-Flash-Next-GGUF:UD-Q3_K_XL` (90 GB)** for internal measurement only.
   It is the strongest open model that fits (AA index 40), but the Qwen Community License requires a
   separate licence for AI-assistant products. The shippable alternative is
   `qwen3.5:122b-a10b-q4_K_M` (81 GB, Apache-2.0).

## Sources (fetched 2026-10-25 unless stated)

- Ollama library, newest list: https://ollama.com/search?o=newest
- Flint tags/readme: https://ollama.com/library/flint/tags, https://ollama.com/library/flint, https://ollama.com/library/flint:40b-a2b-q4_1, https://ollama.com/library/flint:40b-a2b-qat-int4
- Flint model card: https://huggingface.co/recursivesi/flint (knowledge cutoff June 2026)
- Flint coverage: https://aiweekly.co/alerts/recursive-opens-flint-a-40b25b-moe-coder-hitting-897-on-swe-bench-pro-v2-under (2026-10-21); https://www.openhands.dev/blog/recursive-flint-on-openhands (2026-10-21); https://x.com/ollama/status/2112957740326989956 (2026-10); https://www.marktechpost.com/2026/10/21/recursive-flint-local-coding-model/ (2026-10-21, returned 403)
- Qwen3.8 tags: https://ollama.com/library/qwen3.8/tags; card https://huggingface.co/Qwen/Qwen3.8-27B (2026-08)
- Qwen3.6 tags: https://ollama.com/library/qwen3.6/tags; Qwen3.5 tags: https://ollama.com/library/qwen3.5/tags
- Qwen3.8-Flash-Next: https://huggingface.co/Qwen/Qwen3.8-Flash-Next (2026-08-26); https://ollama.com/library/qwen3.8-flash-next/tags; https://unsloth.ai/docs/jp/moderu/qwen3.8-next; https://letsdatascience.com/news/alibaba-releases-qwen38-flash-model-weights-publicly-62298bf0 (2026-08-26); licence terms via https://ai.plainenglish.io/qwen3-8-flash-next-asks-coding-tool-makers-for-a-license-01dabd983478 and https://ollama.com/frob/qwen3.8-flash-next:125b/blobs/465dcafcac7d
- Gemma 4: https://huggingface.co/google/gemma-4-31B-it (tech report 2026-07-02); https://ollama.com/library/gemma4/tags; https://the-decoder.com/googles-gemma-4-is-now-available-with-apache-2-0-licensing-for-the-first-time/ (2026-04)
- Gemma 4 tool issues: https://huggingface.co/google/gemma-4-31B-it/discussions/136; https://github.com/anomalyco/opencode/issues/20995; https://discuss.huggingface.co/t/gemma-4-bug-fixes-and-research-request/176979
- GLM-4.7-Flash: https://ollama.com/library/glm-4.7-flash/tags; https://rits.shanghai.nyu.edu/ai/glm-4-7-flash-z-ais-efficient-30b-moe-model-for-coding-and-agents/
- GLM-5 / 5.2: https://artificialanalysis.ai/articles/glm-5-everything-you-need-to-know (2026-02-11); https://feedbagel.com/post/glm-52-is-probably-the-most-powerful-text-only-open-weights-llm
- Granite 4.2: https://ollama.com/library/granite4.2/tags; https://www.eesel.ai/blog/granite-4-2; https://datanorth.ai/news/ibm-releases-granite-4-2 (2026-08-25)
- Devstral Small 2: https://ollama.com/library/devstral-small-2/tags; https://artificialanalysis.ai/models/devstral-small-2
- Mistral Small 4: https://mistral.ai/news/mistral-small-4/ (2026-03-16); https://artificialanalysis.ai/models/mistral-small-4; https://huggingface.co/unsloth/Mistral-Small-4-119B-2603-GGUF; https://newreleases.io/project/github/ggml-org/llama.cpp/release/b8388
- Mistral Medium 3.5: https://artificialanalysis.ai/models/mistral-medium-3-5 (2026-04-29); https://letsdatascience.com/blog/mistral-medium-3-5-128b-open-weight-merged-model; https://docs.nvidia.com/nemo/automodel/model-coverage/vision-language-models/mistral-medium-3-5
- Ollama Mistral search: https://ollama.com/search?q=mistral
- Nemotron: https://ollama.com/library/nemotron-3-nano/tags; https://ollama.com/library/nemotron-3-super/tags; https://registry.ollama.ai/library/nemotron-3-super; https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-nemotron-open-model-license; https://build.nvidia.com/nvidia/nemotron-3-nano-30b-a3b/modelcard
- gpt-oss: https://ollama.com/library/gpt-oss/tags; https://openai.com/index/introducing-gpt-oss/ (2025-08-05); https://artificialanalysis.ai/models/gpt-oss-120b; community speed https://omlx.ai/benchmarks?page=9020 (entry 2026-03-08)
- North Mini Code: https://cohere.com/blog/north-mini-code (2026-06-09); https://artificialanalysis.ai/articles/north-mini-code-cohere-s-small-coding-focused-moe-model (2026-06-09)
- MiniMax M3: https://datanorth.ai/news/minimax-launches-m3 (2026-06); https://tech-insider.org/minimax-m3-launch-2026/
- Artificial Analysis (index v4.3.2): https://artificialanalysis.ai/models/open-source; https://artificialanalysis.ai/leaderboards/models; model pages for qwen3-8-27b, qwen3-6-35b-a3b, qwen3-8-flash-next, gemma-4-31b
- Self-host overview: https://www.digitalapplied.com/blog/best-open-weight-coding-models-self-host-hardware-match-2026 (2026-06-29)
- Terminal-Bench leaderboard (v4.0, table empty when fetched): https://www.tbench.ai/leaderboard
- Tool-call issues: https://github.com/ollama/ollama/issues/14493; https://github.com/zeroclaw-labs/zeroclaw/issues/3079; https://github.com/continuedev/continue/issues/9249; https://lmstudio.ai/changelog/lmstudio-v0.4.7 (2026-03-18)
- Negative results: https://llmcheck.net/blog/qwen-4-coder-review/; https://frankx.ai/blog/gpt-oss-analysis-2026 (2026-06)

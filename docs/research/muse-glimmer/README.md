# Muse Glimmer (Meta) for Earendel — evaluation, 2026-10-25

## Sintesi per Giuseppe

Muse Glimmer non è un prodotto: è un modello aperto di Meta (agosto 2026), 30 miliardi di
parametri, denso, testo + immagini in ingresso e testo in uscita, contesto 128K, licenza
**Apache-2.0** (compatibile con AGPL-3.0) più una Usage Policy di divieti d'uso. È già in Ollama
(`muse-glimmer:30b-q4_K_M`, 18 GB), quindi sul tuo Mac gira offline, nella stessa classe di
memoria e velocità del nostro Medium (stimati 8–12 token/s, da misurare).
I numeri pubblicati sono tutti dei produttori. Dicono che è al livello di Qwen3.6-27B, più forte
nell'uso di strumenti (MCP Atlas 75,5) e più debole del nostro Medium **Qwen3.8-27B**
nel codice (Terminal-Bench 2.1: 51,7 contro 73,0; SWE-bench Pro: 51,2 contro 61,7). Non c'è
nessun dato sull'italiano. Rispetto all'Heavy fa un po' meglio su SWE-bench, ma è denso e
quindi molto più lento.
**Verdetto: da misurare, senza cambiare i default.** Un solo giro del quick subset più il routing,
dopo i task attuali di **Now**, con una regola di decisione fissata qui sotto. Ci aspettiamo
che non sostituisca il Medium. Due cose potrebbero però servire: il controllo esplicito della
lunghezza del ragionamento (low/medium/high/xhigh) e il fatto che, essendo di una famiglia
diversa da Qwen, può fare da revisore indipendente.

## Verdict

**Adopt and measure, with a low prior; change no defaults.** Muse Glimmer clears every hard
constraint: open weights, Apache-2.0, an official Ollama GGUF, and it fits in 64 GB. On
published numbers it does not beat the models Earendel already has where Earendel is weak
(coding, speed). Two properties could still pay off, and only a bench run can show it:

1. **Reasoning strength in the system prompt** (`low`/`medium`/`high`/`xhigh`): a direct handle on
   "long reasoning running past output caps".
2. **A different model family**: a reviewer whose mistakes are less likely to match the Qwen
   actor's, which bears on "repairs that break what was right" and on false PASS.

The measurement plan and the decision rule are in [§5](#5-measurement-plan-not-executed-tonight). Nothing was downloaded
and no inference was run tonight, because another session holds the GPU.

## 1. What it is

| Item | Fact | Source |
|---|---|---|
| Kind | Open-weight model (not an app or API product); "an open model built for always-on local agents" | [landing page](https://dev.meta.ai/lp/muse-glimmer) |
| Publisher, date | Meta (Meta Superintelligence Labs), August 2026 (press: 2026-08-10); knowledge cutoff 2026-01-04 | [model card](https://huggingface.co/meta-models/Muse-Glimmer-30B), [Fox10/press](https://www.fox10tv.com/2026/08/13/meta-releases-muse-glimmer-powerful-ai-model-designed-local-pcs/) |
| Lineage | Distilled from Meta's closed Muse Spark | [docs](https://dev.meta.ai/docs/muse-glimmer/) |
| Architecture | **Dense** decoder, ≈29.6 B parameters including a ≈1.8 B ViT-G/14 vision encoder; 52 layers, GQA 32 Q / 2 KV heads, 3 local (2,048-token sliding window) : 1 global attention; vocabulary 202,048 | model card |
| Modalities | In: text + images (interleaved; video only as frames). Out: text. No audio | model card |
| Context | 131,072 tokens ("128K by default; longer contexts supported") | model card, docs |
| Languages | "Trained on data from more than 100 languages"; the list is not published; **Italian is not named**; the card warns that quality may drop outside the strongly supported set | model card, docs |
| Intended use | Agent loops: schema-based function calling, multi-step reasoning, recovery from failed tool calls, local coding | landing page, model card |
| Reasoning control | A "Reasoning strength" line in the system prompt: low / medium / high / xhigh (high or xhigh recommended for coding and agentic tasks) | model card, [bartowski GGUF prompt format](https://huggingface.co/bartowski/Muse-Glimmer-30B-GGUF) |
| Tool calls | Native format supports **one tool call per turn** (secondary source, not checked against Meta's prompting guide) | [agentpedia guide](https://agentpedia.codes/blog/meta-muse-glimmer-local-agent-model-guide.md) |
| Availability | Open weights on Hugging Face (BF16 safetensors, Meta's own 4-bit "K-Quant-Dynamic" and "K-Quant-17GB", GGUF, ExecuTorch, a DFlash speculative-decoding drafter); also hosted APIs (Fireworks, Together, OpenRouter), which Earendel will not use | model card, landing page |
| License | `LICENSE` is the standard **Apache License 2.0** text with no riders | [LICENSE](https://huggingface.co/meta-models/Muse-Glimmer-30B/blob/main/LICENSE) |
| Usage policy | Separate [USAGE_POLICY.md](https://huggingface.co/meta-models/Muse-Glimmer-30B/blob/main/USAGE_POLICY.md): prohibits illegal use, weapons/military use, critical-infrastructure harm, fraud, spam and impersonation, presenting outputs as human-generated, removing safety measures; requires disclosing known dangers to end users; "not intended for individuals under the age of 18". It does not restrict commercial use, redistribution, user counts or derivative names | usage policy |

**AGPL-3.0 compatibility.** Apache-2.0 is one-way compatible with GPLv3/AGPLv3, and Earendel does not
ship the weights anyway: users download them from the official source, as with the Qwen models. The usage
policy sits outside the license text. Its wording ("You should not use, or allow others to use…")
reads as conduct terms, not as conditions on redistribution, and nothing in it conflicts with
Earendel's use (a local coding assistant for an adult founder). If Earendel ever pulls Muse
Glimmer by default, it should keep a link to the policy next to the model's license notice.
*Not legal advice; whether the policy binds users was not verified.*

## 2. Running it locally on the M2 Max (64 GB)

| Item | Fact / estimate | Source |
|---|---|---|
| Ollama | Official library entry with vision, tools and thinking capabilities, 128K context. GGUF tags: `30b-q4_K_M` = `30b` = `latest` (18 GB, digest `de878ce33ad8`), `30b-q4_K_M-dflash` (20 GB, `da643f4663ab`), `30b-q8_0` (31 GB, `6ffafcdbd728`), `30b-bf16` (57 GB). MLX tags (`30b-mlx`, `30b-nvfp4`, `30b-mxfp8`, …) also exist | [Ollama tags](https://ollama.com/library/muse-glimmer/tags) |
| MLX on this Mac | **Avoid the MLX tags.** Every MLX build we tried on M1/M2 crashed or stalled (LEARNINGS, M1.7); use the GGUF tags only, as for Light, Medium and Heavy | [docs/LEARNINGS.md](../../LEARNINGS.md) |
| llama.cpp | Needs a recent build: the bartowski quants were made at commit `62bf73d25c53`, and one guide reports a minimum around `b10353`. Vision needs the `mmproj` projector (≈1.4 GB) | [bartowski GGUF](https://huggingface.co/bartowski/Muse-Glimmer-30B-GGUF), agentpedia guide |
| GGUF sizes (bartowski) | Q4_K_M 17.31 GB, Q5_K_M 20.11 GB, Q6_K 23.41 GB, Q8_0 29.61 GB | bartowski GGUF |
| Quantization loss | Meta reports an average 0.2 % (K-Quant-Dynamic) and 1.0 % (K-Quant-17GB) drop over 15 benchmarks. Not reported for Ollama's q4_K_M | model card |
| Memory | Weights ≈18 GB. KV cache is small: 13 global layers × 2 KV heads × 128 dims × 2 (K and V) × 2 bytes ≈ 13 KB per token, so ≈0.4 GB at 32K tokens and ≈1.7 GB at 128K; the 39 local layers keep only their 2,048-token window. Total ≈20–21 GB, close to Medium's 17.7 GB. Loaded at the same time as Heavy (22.6 GB) it would come to ≈43 GB: that fits, but with less headroom beside the Docker services | my calculation from the model card's architecture |
| Speed on M2 Max | **Not measured.** Meta's figures: M4 Max 23.7 tok/s (ExecuTorch, greedy, batch 1), 37.8 tok/s with DFlash. M2 Max has ≈400 GB/s memory bandwidth against the M4 Max's 546 GB/s, which scales this to ≈17 tok/s as an upper bound. Our measured dense Medium (18 GB) runs at 8–10 tok/s in Ollama, so expect **≈8–12 tok/s**, a third to a fifth of Heavy (MoE, ≈40–70 tok/s short). The DFlash gain on Mac in Ollama is unknown; one tester reportedly saw the drafter *slow down* a memory-tight 24 GB Mac (secondary, unverified) | model card; [AGENTS.md §9](../../../AGENTS.md) |
| Installed Ollama | 0.40.9. The Muse tags are about two months old, but whether 0.40.9 loads them was **not verified** (that would need the download) | `ollama --version` |

## 3. Published benchmarks relevant to Arc

Every number below is **vendor-reported**. Meta's own table comes from its
[methodology report](https://research.meta.ai/static/muse-glimmer-methodology) (PDF). For competitors, Meta reports "the most
favorable result between self-reported scores or our internal reproductions" and uses Artificial
Analysis where available (Terminal-Bench 2.1 comes from AA, with the Terminus 2 harness). Meta's
SWE-bench scaffold is bash plus a file tool, averaged over 4 runs. The Qwen numbers come from
Qwen's own cards and use other harnesses: Qwen3.8's SWE-bench Pro was run in the **Claude Code**
harness. So the two columns are only roughly comparable.

Our models: Medium = `qwen3.8:27b-q4_K_M` (Qwen3.8-27B, dense, Gated DeltaNet hybrid). Heavy =
`qwen3.6:35b-a3b-coding-mtp-q4_K_M`, assumed to be a GGUF build of Qwen3.6-35B-A3B (MoE, 3 B
active); the tag says this, but I did not check it against the build's provenance.

| Benchmark (higher is better) | Muse Glimmer-30B (high) | Qwen3.6-27B (in Meta's table) | **Qwen3.8-27B = Medium** | **Qwen3.6-35B-A3B ≈ Heavy** |
|---|---|---|---|---|
| SWE-bench Verified | 76.0 | 77.2 | not reported | 73.4 |
| SWE-bench Pro | 51.2 | 50.2 (Qwen self: 53.5) | **61.7** (Claude Code harness) | 49.5 |
| Terminal-Bench 2.1 | 51.7 | 60.7 (Qwen self: 63.4) | **73.0** | n/a (TB 2.0: 51.5) |
| MCP Atlas (public) | **75.5** | 62.5 | not reported | 62.8 |
| IFBench (instruction following) | 77.0 | 70.8 (Qwen self: 69.1) | **79.5** | not reported |
| OSWorld-Verified | 65.9 | 75.6 (Qwen self: 63.9) | **84.3** | not reported |
| τ³-bench | 23.5 (banking only) | 16.7 (banking) | not reported | 67.2 (whole suite, not comparable) |
| GPQA Diamond | 83.5 | 84.2 | 89.2 | — |
| Italian / multilingual | **nothing published** | — | nothing on the card | not checked |

Sources: [Muse model card](https://huggingface.co/meta-models/Muse-Glimmer-30B), [Qwen3.8-27B card](https://huggingface.co/Qwen/Qwen3.8-27B) (it lists Muse Glimmer
as a comparison, with the same numbers as Meta), [Qwen3.6-35B-A3B card](https://huggingface.co/Qwen/Qwen3.6-35B-A3B).

What this says about Arc:

- **Coding (the product).** Muse ≈ Qwen3.6-27B. It is clearly below our Medium on
  Terminal-Bench 2.1 (−21) and on SWE-bench Pro (−10, different harness). It is slightly above
  Heavy on SWE-bench (+2.6 Verified, +1.7 Pro), but at roughly a quarter of Heavy's speed.
- **Tool use.** MCP Atlas is its standout (+13 over both Qwen3.6 models), which fits its "failure
  recovery" design. Qwen3.8 has no MCP Atlas number, so we cannot tell whether this lead holds
  against our Medium.
- **Instruction following.** IFBench 77.0 against Medium's 79.5: no gain.
- **Italian.** Nothing is published. Routing in Italian is a measured weak point, so this has to be
  measured; it cannot be inferred.
- **Notable inconsistency.** Meta's column for Qwen3.6-27B sits *above* Qwen's own numbers on
  OSWorld (75.6 against 63.9) and *below* them on Terminal-Bench (60.7 against 63.4). That
  supports reading every cross-vendor row as ±several points.

## 4. Where it could fit in Earendel

| Role | Fit | Why |
|---|---|---|
| Router (Italian request → path) | **No** | Routing runs on Light (9 B, 6.5 GB) because it must answer in seconds. A dense 30 B is ≈4× slower to first token and output, and there is no Italian evidence. It would make sense only if Light's measured routing errors stay high, and then as a measured candidate, not a default |
| Actor, Medium slot | **Unlikely** | Same memory and speed class as Qwen3.8-27B, with lower vendor scores on the coding benchmarks closest to our bench (Terminal-Bench, SWE-bench Pro). Worth one quick-subset run because the reasoning-strength control could reduce runs past the output cap |
| Actor, Heavy slot | **No** | Slightly better SWE-bench, but dense: ≈8–12 tok/s against Heavy's ≈40–70. Jobs already take 8–20 min, and speed is a measured weak point |
| Reviewer | **Plausible, the best case** | A different family from the Qwen actor, so its review errors should correlate less with the actor's. MCP Atlas and failure-recovery tuning suggest it reads tool traces well. Memory allows Heavy actor + Muse reviewer (≈43 GB); time cost: reviews are short. The risk is speed, and a reviewer verdict is never proof (AGENTS §4) |
| Vision | **Possible, low priority** | ScreenSpot Pro 75.4 and OmniDocBench 75.8 are strong, and L3 screen checks need vision. But it is 3× the size of `qwen3-vl:8b` (6 GB); this matters only if the current vision model is shown to misread screens |
| Embeddings | **No** | Generative model only; `qwen3-embedding:4b` stays |

## 5. Measurement plan (not executed tonight)

Run this only when no other model job is active (AGENTS §1.4), after the current **Now** tasks:

```bash
# 1. Pinned download (GGUF, 18 GB). Verify the digest; MLX tags are excluded on M1/M2.
ollama pull muse-glimmer:30b-q4_K_M
ollama list | grep muse-glimmer          # expect digest de878ce33ad8; record it in bench/results.jsonl
ollama show muse-glimmer:30b-q4_K_M      # record template, parameters, license; check capability "tools"
```

```bash
# 2. Speed probe (one short and one 20k-token prompt), same as the speed notes for the other models
curl -s localhost:11434/api/generate -d '{"model":"muse-glimmer:30b-q4_K_M","prompt":"…","stream":false}' | python3 -c 'import json,sys;r=json.load(sys.stdin);print(r["eval_count"]/r["eval_duration"]*1e9,"tok/s")'
```

```bash
# 3. Routing in Italian, held-out set (compare with Light's latest result in bench/routing/results/)
/opt/homebrew/bin/python3 bench/routing/evaluate.py --model muse-glimmer:30b-q4_K_M --set bench/routing/heldout-h1.json
```

```bash
# 4. Actor: quick subset, tool loop, offline (≈15 tasks; ≈4–6 h at Medium-class speed; background + log)
/opt/homebrew/bin/python3 -B bench/run.py --task quick --model muse-glimmer:30b-q4_K_M --loop tool --offline
```

```bash
# 5. Reviewer: Heavy acts, Muse reviews
/opt/homebrew/bin/python3 -B bench/run.py --task quick --model qwen3.6:35b-a3b-coding-mtp-q4_K_M --review-model muse-glimmer:30b-q4_K_M --loop tool --offline
```

Before step 4, check that the host passes the reasoning-strength line (`high`) in the system
prompt and that Ollama's template parses Muse's tool calls (one per turn). If either is wrong,
fix the adapter first: a model that cannot call tools is not being measured, as LEARNINGS
"verify model behaviour first" warns.

**Decision rule (fixed in advance, like the OpenCode rule of 2026-10-19):**

- *Actor:* adopt for the Medium slot only if the quick-subset pass rate is ≥ 10 points above
  Medium's latest run, with no extra false PASS and median minutes per job no worse.
- *Reviewer:* adopt only if, on the same Heavy runs, false PASS goes down and no true PASS turns into a
  FAIL, with review time below 15 % of job time.
- *Router:* adopt only if it beats Light on the held-out set and answers in less than twice Light's time.
- Otherwise, record the result in `bench/results.jsonl` and LEARNINGS, remove the model
  (`ollama rm`, the session's own download), and recheck when Meta releases a successor.

## Not verified

- Whether Ollama 0.40.9 loads the Muse tags, and whether its template handles reasoning strength
  and tool calls.
- Real tokens per second on the M2 Max (no inference tonight).
- Italian quality: Meta publishes no per-language results.
- Whether the usage policy is legally binding beyond the Apache-2.0 license.
- The exact link between our Heavy tag and the Qwen3.6-35B-A3B card.

# Tinker fine-tune plan for Arc (2026-10-25)

Builds on the EAR-121 feasibility study ([../ear-121-tinker-2026-10-11/](../ear-121-tinker-2026-10-11/));
prices and API re-read on 2026-10-25 from the official docs (sources at the end). **Nothing here has
been run: Tinker needs an account, an API key and money, which are the founder's (AGENTS.md §5).**
The plan stops at "Authorizations needed" in ROADMAP until he provides them.

## What we would train, and why this base

| Choice | Decision | Why |
|---|---|---|
| Base model | **`Qwen/Qwen3.6-35B-A3B`** (Heavy's family) first; `Qwen/Qwen3.8-27B` (Medium) second | Heavy locally is `qwen3.6:35b-coding`: `/api/show` gives architecture `qwen35moe`, 35,505,251,456 parameters, parent `qwen3.6-source:35b-a3b-mtp-q4_K_M-20260824` and a coding sampling preset (temperature 0.6). HF has one Qwen3.6-35B-A3B (Apache-2.0); Tinker lists it at **1.177 USD per million training tokens**, 3.5× cheaper than Qwen3.8-27B (4.103). Medium follows once the pipeline is proven, because it is the founder's priority model too. |
| Method | **LoRA SFT**, rank 32 (Tinker's default); attention, MLP (MoE experts included: "MLP layers (including MoE layers)") and unembedding are trained by default; **one sequence per trajectory**, loss on every assistant turn that reasoned (`TrainOnWhat.CUSTOMIZED`) | Measured with the real renderers and tokenizers (`training/tinker_sft.py --dry-run`, 2026-10-26): one example per turn, as the cookbook does for these renderers, turned 11 trajectories into 274 examples and 4.23 M tokens per epoch with only 121 k tokens (2.9 %) under loss, because every example repeats the system prompt, the tool schemas and the history. One sequence per trajectory: 231 k tokens per epoch, 69 k under loss (30 %), 18× cheaper. The renderers lack the "extension property" only for turns that did not reason (their history rendering differs from how they were sampled), so those turns stay context, never targets. |
| Renderer | `qwen3_5_preserve_thinking` for Qwen3.6-35B-A3B (Arc sends earlier reasoning back, as this renderer does); `qwen3_8_xhigh_reasoning` (the HF default) for Qwen3.8-27B; tools via `create_conversation_prefix_with_tools`, tool results as `role="tool"` with the id of the call they answer | The smoke run compares the rendered tokens with what Ollama sends for the same messages before any paid pilot. |
| Hyper-parameters | `get_lr(model_name, is_lora=True)` (calibrated for Qwen; LoRA ≈ 10× the full fine-tune rate), linear decay, batch 8 trajectories, 2 epochs, sampler checkpoint each epoch with a 30-day TTL, early stop on the held-out loss | Recorded, not tuned on the bench. |
| Context | 64K (the price tier) | Arc's view never exceeds 64 KiB of messages; trajectories over 60k tokens are filtered out. |
| Data | `training/build_dataset.py` output: **train split only** | Held-out tasks are never uploaded. Claude-agent transcripts are excluded until the founder clears Anthropic's terms (ROADMAP Authorizations needed). |

## Data: what exists, what is needed

Measured 2026-10-26 (`training/build_dataset.py`, all of `output/bench`): 72 transcripts seen; with
every quality rule, **6 verified trajectories in today's harness** (3 train, 3 held-out, about 222k
tokens). 40 more verified runs predate the 2026-10-20 tool-loop rebuild (thinking off, another context
policy) and are left out (`old_harness`): training on them would teach the old loop. Rejections: 20
jobs not delivered, 5 verifier fails, 1 too long. **This is far too little to fine-tune**; it is
enough for the smoke run that proves the pipeline.

Before any paid run, collect ≥ 300 verified trajectories over ≥ 40 tasks that are **not bench
tasks** (ROADMAP: "training data comes from a separate curriculum and never overlaps the bench").
This costs no money: the same `bench/run.py` machinery on a curriculum of generated tasks with
hidden verifiers, run overnight by the best local actor. At ≈ 30 min per run and ≈ 35 % delivered
and verified, 300 trajectories need ≈ 850 runs ≈ 18 GPU-days on one Mac — the 128 GB Mac halves it
if it runs a second queue. Rejection sampling (several attempts per task, keep the verified one) is
what makes the data better than the model that produced it.

## Cost (USD, prices of 2026-10-25, before tax)

Tinker bills every token of every forward/backward pass. `training/tinker_sft.py --dry-run` renders the
upload with the base's own tokenizer and prints the exact count: trajectory tokens × epochs plus one
held-out loss pass per epoch. A trajectory of today's harness is ≈ 40k rendered tokens (system prompt
and tool schemas included). Evaluation of the result runs locally after export (offline, free).
Checkpoint storage 0.10 USD/GB-month (a rank-32 LoRA is a few hundred MB).

| Run | Upload | Billed tokens | Qwen3.6-35B-A3B (1.177) | Qwen3.8-27B (4.103) |
|---|---|---:|---:|---:|
| Smoke (pipeline only), **measured** | today's 3 train + 3 held-out, 2 epochs | 0.50 M | **0.58** | **2.04** |
| Pilot, projected | 300 train + 60 held-out × 40k × 2 epochs | 28.8 M | 33.90 | 118.17 |
| Full (M6 target), projected | 2,000 + 300 × 40k × 2 | 184 M | 216.57 | 754.95 |

With 30 % reserve: **smoke on both families + Heavy-family pilot ≈ 47 USD**; a Medium pilot
≈ 154 USD more, only after the Heavy pilot shows a held-out gain. The authorization asked for is
**50 USD** now. Hard rules in the script: it prints the estimate from the exact token count and
refuses to start above `--budget-usd`; no retry without reading the failure.

(The first version of this plan, 2026-10-25, estimated 25k tokens per trajectory without rendering
anything; the measured 40k and the per-turn trap above replace it.)

## How the weights come back and run offline

1. `tinker_cookbook.weights.download(tinker_path=".../sampler_weights/final", output_dir=adapter/)` —
   the LoRA adapter, checksummed (sha256) on arrival.
2. `weights.build_hf_model(base_model="Qwen/Qwen3.6-35B-A3B", adapter_path=adapter/,
   output_path=merged/)` — merges shard by shard (peak ≈ one shard of memory). Needs the base in BF16
   (≈ 71 GB download for 35B; ≈ 55 GB for 27B) and ≈ 2.5× that on disk during the merge.
3. llama.cpp `convert_hf_to_gguf.py merged/ --outtype bf16` then `llama-quantize … Q4_K_M`, from a
   pinned llama.cpp release that supports `qwen35moe`/`qwen35`.
4. `ollama create arc-heavy-ft:<date> -f Modelfile` with `FROM ./model-Q4_K_M.gguf` and the same
   `RENDERER`/`PARSER` and sampling parameters as `qwen3.6:35b-coding` (read them with `ollama show
   --modelfile`). A separate tag: the shipped models are never replaced by a candidate.
5. **Control:** convert the untouched base through the same steps (B). Compare A (today's Heavy), B
   (our own conversion of the base) and D (fine-tuned). If B differs from A, the conversion alone
   moved the score, and that delta is reported separately.
6. Runtime is fully offline: nothing from Tinker is needed after step 1.

The 35B merge and quantization fit the 64 GB Mac only shard by shard and with ≈ 200 GB free disk;
the **128 GB Mac is the right place for steps 2–4**.

## How we will know it worked

- Primary: the bench quick tier on **held-out tasks only**, D vs B, same commit, same reviewer;
  success = **+10 points** on held-out pass rate (ROADMAP M6) with zero new false PASS.
- Secondary: turns to delivery and host refusals per run (`bench/tools/run_profile.py`), the
  routing set (first action ≥ 97 %), and an Italian chat check (no regression).
- A train-task gain without a held-out gain is rehearsal and counts as failure.
- Overfitting guard: held-out loss logged per epoch; stop when it rises.

## Billing facts that shape the budget (docs, 2026-10-25)

No free tier and no minimum spend are stated ("Unless we specify otherwise, the Services are paid
services"); credits only as discretionary grants. Payment by card, optionally prepaid credits
(non-refundable, expire after a year). **No spending cap is documented**, only `tinker billing usage`
afterwards, so the budget is enforced on our side: every run prints its token count × price before
it starts and refuses to start above the remaining authorized budget. Uploaded data are not used by
Thinking Machines for training ("will not use your Customer Content for model training or
fine-tuning"); trained models are ours, "including lawful commercial or production purposes"; the
base weights stay under Qwen's Apache-2.0. Tinker's public documentation, terms and pricing pages were read on 2026-10-25.

## The script

`training/tinker_sft.py` in its own venv (`tinker==0.34.0`, `tinker-cookbook==0.5.8`, both
Apache-2.0, installed hash-pinned with `uv pip compile --generate-hashes`; 0.34.0 rather than the
day-old 0.36.0). `--dry-run` needs only the base's tokenizer files from Hugging Face and sends
nothing to Tinker. A paid run: `bash training/with_tinker_key.sh <venv>/bin/python -I
training/tinker_sft.py --dataset <dir> --family heavy --budget-usd 50 --out output/training/runs/<name>`;
it trains, logs loss per step and held-out loss per epoch, saves sampler weights each epoch (30-day
TTL) and downloads the final adapter.

## Founder steps (only he can do these)

He is already logged in to Tinker (main session, 2026-10-25).

1. **Billing**: add the payment method under <https://tinker.thinkingmachines.ai/billing/>. Prepaid
   credits of the authorized amount are the simplest hard cap, since no spending limit is documented.
2. **API key**, without its value ever passing through a session or the repository: create it at
   <https://tinker.thinkingmachines.ai/keys?new_key=true>, copy it, then in Terminal:

   ```bash
   cd ~/Repos/Formray/earendel && mkdir -p .ops && chmod 700 .ops
   read -s "k?Tinker key: " && printf 'TINKER_API_KEY=%s\n' "$k" > .ops/tinker.env && unset k
   chmod 600 .ops/tinker.env && git check-ignore .ops/tinker.env
   ```

   (`read -s` hides what you paste; the last command must print the path, proving git ignores it.)
   Scripts run as `bash training/with_tinker_key.sh <command>`: it refuses a file that git tracks or
   that others can read, loads the key into that one process's environment, and never prints it.
   Delete the line or revoke the key in the console to withdraw access.
3. **Budget**: the line in ROADMAP "Authorizations" (proposed: 50 USD for the smoke runs and the
   Heavy-family pilot).
4. **Claude transcripts**: not usable as training data under Anthropic's current terms without
   Anthropic's written authorization (terms read on 2026-10-25); they stay excluded
   by code (`training/build_dataset.py`, `outside_agent`). Asking Anthropic is his call.

## Sources (fetched 2026-10-25)

- Models & pricing: <https://tinker-docs.thinkingmachines.ai/tinker/models/models_and_pricing/>
  (Qwen3.6-35B-A3B 64K: prefill 0.45, sample 1.335, train 1.177; Qwen3.8-27B 64K: 0.6975 / 5.595 /
  4.103; storage 0.10 USD/GB-month; no free credits mentioned).
- Quickstart (install `tinker tinker-cookbook`, `TINKER_API_KEY`, `create_lora_training_client(base_model, rank)`):
  <https://tinker-docs.thinkingmachines.ai/tinker/quickstart/>
- Export to a Hugging Face model (`weights.download`, `weights.build_hf_model`, shard-by-shard merge):
  <https://tinker-docs.thinkingmachines.ai/cookbook/deployment/export-hf/>
- Base weights: <https://huggingface.co/Qwen/Qwen3.6-35B-A3B>, <https://huggingface.co/Qwen/Qwen3.8-27B>
  (Apache-2.0).

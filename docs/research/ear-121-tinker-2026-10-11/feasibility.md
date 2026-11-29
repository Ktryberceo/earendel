# Tinker feasibility for Earendel

Study EAR-121-A, 11 October 2026. Author: chat `01a1280b-cc68-7ce1-bcb4-00788d42a57b`. Sources were the official Tinker, Hugging Face, llama.cpp and Ollama pages and repositories, read on 11 October 2026; proposal for the roadmap owner in [roadmap-proposal.md](roadmap-proposal.md).

## Decision

**Feasible with conditions for Light; training to be postponed until the chosen EAR-102 path is stable and measured.** Tinker documents SFT with LoRA on the two proposed models and export/merge; llama.cpp recognizes their architecture family. This makes a local candidate plausible, but does not prove the complete chain or a benefit for Earendel. Missing: the identity of the remote base, a real export/conversion/import trial and an evaluation on the Mac. No training, export, model download or inference was run in this study.

The minimal recommended choice is: complete the EAR-102 path's gate, classify the original model's failures, then separately authorize a Light portability trial with 16 synthetic trajectories. Only if it passes, evaluate a 256-example pilot. The estimates below give **about 13 USD** for that reduced pilot, **51.41 USD** for the Light 1,000/200/500 plan with extras and reserve, **128.70 USD** for Medium. They are recomputable assumptions, before taxes and human work; they are not authorized spending or consumption.

Medium is not excluded from the research: the quantized model is already on the Mac. However, preparing the new model at full precision and quantizing it is a different load from running the quantized one. With 64 GiB of RAM and about 169 GiB free, the conservative Medium path needs extra space and a peak-memory trial; we do not recommend it as the first experiment. EAR-121 and the LoRA/QLoRA options are kept; EAR-122 stays separate, with no runtime migration.

## Requirements matrix

Legend: D = documented by an official source; V = observed in this session, read-only; P = proposal; G = future trial, not run.

| Requirement | Evidence | Risk or limit | Gate before going on |
|---|---|---|---|
| Light model | D: Tinker ID `Qwen/Qwen3.5-9B`, 64K; V: Ollama `qwen3.5:9b`, Q4_K_M, family qwen35 | Name, instruction base and pretrained base are distinct; a local digest does not prove remote weights | Identify the remote base and the matching HF snapshot; never substitute `Qwen3.5-9B-Base` |
| Medium model | D: `Qwen/Qwen3.8-27B`, 64K and a 256K variant; V: local tag and qwen35 | Family support does not identify revisions or the 256K cost | Same identity gate; use the prices of the context actually selected |
| Tokenizer and template | D: Tinker tokenizer/renderers and HF files; V: SHA of the small files and Ollama template `{{ .Prompt }}` | The short template does not necessarily represent the chat format the backend actually handles | Token-by-token comparison on synthetic messages, tool/results, thinking and stop; no equivalence through the template string |
| SFT/LoRA | D: `forward_backward`, `optim_step`, rank and loss masks | Rank and learning rate not validated for Earendel; QLoRA is not promised by the service | A small SFT with an allowed rank, seed and flags recorded; loss on the assistant's correct outputs |
| Checkpoint | D: training state and sampler weights distinct, adapter download | Only the sampler checkpoint is the documented starting point for export; a remote reference is not a local backup | Save both, download the sampler, verify checksum and resume; set retention |
| HF merge | D: the cookbook matrix includes Qwen3.5 and dense Qwen3.8 | The pinned local base must be the one Tinker used | Merge on an identified local snapshot; check tensors/rank/config and a load trial |
| GGUF and quantization | D: QWEN35 converter, llama.cpp quantizer; V: local GGUF models | Never apply a delta to a GGUF with an unknown base; quality may degrade | Merged HF → supported F16/BF16 GGUF → Q4_K_M and comparison with the control at equal quantization |
| Ollama import | D: whole-model Safetensors/GGUF import with `FROM` | The current page does not directly certify the Qwen3.5/3.8 adapter | Prefer the merged GGUF model; separate alias, correct template/stop, real start and structured outputs |
| Hardware | V: M2 Max, 64 GiB, about 169.46 GiB free, Ollama 0.40.2 | Merge/quantization peaks, cache and shared stack; no time measured | Disk reserve and memory pressure checked in a dedicated window; stop before resources run out |
| Earendel tools | V: stable `write_file`; EAR-102 candidate JSON plans, checks, review, SQLite copies | A dataset generically based on function calling does not reproduce the EAR-102 planner | Freeze a single protocol and a snapshot of the tools; do not implicitly merge stable and candidate |
| Improvement | G: no new measure of the original or the candidate | Lower loss or the model's review does not prove usable artifacts | External oracle, held-out tests and paired comparison; tell infrastructure errors from model errors |
| Offline and rollback | D/V: policy and earlier EAR-101 evidence; G: candidate not tried | Local inference does not prove the complete workflow offline | External network unavailable in an authorized fixture, local tools working; Stop/first recovery and rollback observed |
| Licences and data | D: Qwen Apache-2.0; SDK/cookbook Apache-2.0, llama.cpp/Ollama MIT; TML terms distinct | A toolchain licence does not replace the weights/data licence; tokens do not anonymize | Synthetic dataset with provenance, licences/notices kept; separate authorization for account/upload/spending |
| Budget | D: rates and delayed billing; P: formulas below | 50 USD is not a billing block; retries can duplicate work | Advance ledger, maximum output and in-flight work limited; no blind retry |

The documentation proves advertised availability, not the actual access of a future account nor the execution of the chain.

## Earendel's state and the learnable problem

The primary roadmap read gives a shipped baseline **0.1.21**, a single implementation task and next task **EAR-102-D03**, owner `01a120b7-a9d4-7cf2-8abc-335cdfee6e4e`. The primary repository is at HEAD `d9a92db`, branch `codex/ear-101-document-scope`, with pre-existing changes. The EAR-102 worktree read is at HEAD `0623968`, branch `codex/ear-102-developer-roles`: these are identities of the moment, not a freeze of the whole dirty content. No implementation/runtime file was changed; the only writes are the three study documents.

The app in `/Applications/Earendel.app` declares 0.1.21 and contains `task_loop.py` and `pin-chat-models.py`, with no `developer_jobs.py` found by a search for that name. It was not started or qualified here. The presence of the files and of the version does not certify that Open WebUI's actual configuration is identical to the source; no personal database/chat was queried.

In the primary code `pin-chat-models.py` maps Light/Medium to the proposed names, requires `write_file` for attachments and passes 32,768 of context through `chat_context.py`. `file_contract.py` binds the receipts to the real call; `write_file_tool.py` checks identity, content, storage, hash and replay. The literal TXT export EAR-101 is deliberately constrained by the host. The time limits in `reasoning.py` depend on the type of request, not on knowledge acquired by training.

In the new worktree `developer_jobs.py` sends local Ollama `format` with a JSON schema, `temperature: 0`, `num_ctx: 32768`, thinking disabled except for the explicit profile provided. **It refuses an answer containing `tool_calls`**: the model must produce plans with `files`, `checks`, `finish`, `summary`. The host runs the allowed profiles and returns feedback. There are at most 12 rounds, 420 seconds per generation and a total limit of up to 900 seconds; the operating context is admitted within 27,648 bytes, a conservative estimate distinct from the tokenizer's tokens. Training must not aim at going past these limits or skipping review/promotion.

`developer_workspace.py` checks paths, files, programs and sandbox; `developer_data.py` keeps SQLite copies, fingerprints and promotion/rollback; `developer_review.py` separates static review from real behaviour. The synthetic fixture `backend-project-v1` keeps a known defect (email normalization without lowercase), an endpoint initially 501 and external oracles left out of the model's import. The manifest was read, without running or requalifying its tests. The roadmap also reports context and review failures, later increments and native acceptances still open: we do not turn them into a current rate of the model.

| Potentially learnable | Must stay controlled by the orchestration |
|---|---|
| Producing a valid JSON plan, a useful patch, meaningful tests and a fix from the feedback | Parser/schema, permissions, project selection, sandbox and executable profiles |
| Interpreting compiler/test errors, keeping requirements and telling sources from a verified executable | Available compiler, timeout/context, complete output and processes really ended |
| Avoiding premature promises and reading a receipt correctly | Hash, native download, idempotence, request/artifact identity and saving |
| Reducing false alarms of the review or solving a concrete defect | Review not equivalent to an oracle; immutable checks, stage/promotion/rollback |
| Continuing from an error or from a new observable state after an interruption | Stop, revocation/cleanup, data preservation and the first following request |

No model can learn a missing compiler, authorize denied paths, increase memory or guarantee the Save click. The baseline taxonomy must report separately: infrastructure, protocol/parsing, generation/repair, review, external verification, native delivery. The pilot is justified only if a repeated group of learnable errors remains after the fixes to the tools.

## Proposed architecture

Proposed flow, outside the stable app: synthetic trajectories run locally → independent check and split → tokenizer/renderer of the exact base → remote Tinker SFT → sampler checkpoint → verified local adapter → merge on an identical HF snapshot → GGUF conversion → quantization → import with a candidate alias → local comparison → possible development integration. Tinker is needed in the preparation, not in the final offline workflow.

Prefer the **instruction model `Qwen/Qwen3.5-9B`**, ordinary LoRA SFT, a small initial rank allowed by the service, a single configuration and loss on the assistant's turns. Do not assume that a zero mask on prompt/tool results makes those tokens free. Do not add RL, local QLoRA or distillation in order to complete this trial. Documented LoRA support does not prove that Tinker runs QLoRA; this option stays kept in EAR-121 for a future study.

The official signature uses rank 32 as default and exposes `train_mlp`, `train_attn`, `train_unembed`; the minimum/maximum limits per model are not published in the signature. Rank 16 appears in the examples, so it is an **initial proposal to verify**, not a guaranteed limit. Record every flag without changing it automatically; set the learning rate only from the relevant recipe and the dev set. The LoRA matrices concern the targets actually selected, not automatically vision encoders or every component of the model.

Tinker distinguishes trainer state (resume with the optimizer) and sampler weights (export/inference). The cookbook can generate a merged HF model or a PEFT adapter. For this chain we prefer the merged model: the current Ollama page documents import of the whole Safetensors/GGUF model, without directly certifying the Qwen3.5/3.8 adapter. Whole-model conversion support and adapter support are not interchangeable. Quantize after the merge, keeping the base and its control GGUF; do not merge onto the local Q4 model with incomplete provenance.

Also check the renderer/parser of the new import. In the Ollama 0.40.2 code the renderer handles the Qwen3.8 variant and the Qwen3.5 parser interprets the XML protocol. A final reading of the local Modelfile confirmed Light `RENDERER qwen3.5`/`PARSER qwen3.5` and Medium `RENDERER qwen3.8`/`PARSER qwen3.5`, consistent with the Ollama contributor's reference. The imported candidate still needs its own check. The issue cited is closed, so it is not evidence of a current bug. Thinking/effort, empty system, history and stop must be compared, without changing the session's parameters. The pilot is text-only: keep the encoder/projector and the vision resources needed, checking the related regression if replacing the general model is proposed. A text-only GGUF is not automatically equivalent to the original Light with vision; any `mmproj` must be exported/imported and counted separately.

Tinker's public signature identifies `base_model`, not an immutable revision. The HF snapshots collected and the Ollama digests are useful for repeatability, but **do not prove a match with the Tinker checkpoint**. Before training, a confirmation of the actual base is needed through service/checkpoint metadata or a source from the provider. If unavailable, stop: similar behaviour or similar logprobs are not proof of identity. Keep any result as exploratory, without calling it an adaptation of the same Earendel weights.

To tell training from portability effects, compare at least: A) the current local model; B) the exact HF base converted with the same toolchain/quantization as the candidate; C) remote base/candidate on the same base; D) local Q4_K_M candidate against B and against A. If B changes against A, state that delta separately. If the benefit appears only remotely and disappears in D, the experiment does not meet the app's goal.

## Local resources and times

Observation of 11 October 2026, about 01:02 CEST: MacBook Pro Mac14,6, Apple M2 Max, 12 CPU cores, **68,719,476,736 bytes = 64 GiB** of RAM. `df` reported 177,690,172 KiB available = **169.46 GiB / 181.95 GB decimal**; it is a transient sample. Ollama client/server 0.40.2. Listeners observed: Ollama 11434, Open WebUI 47322, fixture 47522 and Python module 47521; 47321 absent in the sample. `/api/ps` was empty. This observation does not guarantee a future free window: no process was stopped or model loaded.

The public HF cards report about 9.653 billion total parameters for Light and 27.781 for Medium, including components beyond the text model alone. The Ollama metadata `general.parameter_count` report 9,197,093,888 and 27,320,697,856 respectively: do not infer a cause or identity from this difference. Local Light takes 6,603,314,868 bytes in all, Medium 17,741,872,154 bytes.

Estimate, with P = total parameters, S16 ≈ 2P bytes, Q = quantized file and T = temporaries/adapter:

| Item | Light | Medium |
|---|---:|---:|
| Nominal BF16 weights S16 | 19.31 GB / 17.98 GiB | 55.56 GB / 51.75 GiB |
| Conservative disk `3×S16 + 2×Q + T` (base, merged HF, full GGUF, candidate Q and import copy) | about 71 GB + T | about 202 GB + T |
| Proposed working reserve | 80–100 GB extra | 220–250 GB extra |
| Memory assessment | Plausible in a dedicated window; not proven | Full quantization very close to total RAM; not guaranteed with OS/stack/buffers |

The sharded merge reduces the peak compared with loading two whole models. It does not show that the following quantization phase is as frugal: the quantizer's README says it loads the whole model. An eager merge with base and full copy would need about `2×S16 + buffer`, already beyond 64 GiB for Medium. For Light reserve at least 24–32 GiB available during the sharded path, as a prudent threshold to be measured; the eager merge can exceed it. Medium needs the sharded path, a peak measurement and probably conversion on a larger machine/external disk. Do not approve cloud conversion without a separate rate.

Inference RAM = resident weights + cache/recurrent state + buffers/vision + OS/stack. The Qwen3.5/3.8 architectures are hybrid: a KV formula for a dense Transformer is not a reliable prediction for the whole model. The nominal 256K limit does not authorize changing it: Earendel's trials start from 32K, a single resident model, the same concurrency. Measure RSS, Metal/process memory, pressure, swap and `/api/ps`, not only file size.

We did not measure remote or local throughput. Planning formulas: download `bytes/R_network`; conversion `bytes_read_written/R_effective + CPU`; local generation `output_tokens/v_token + prefill + start + checks`. As a sensitivity check, downloading 19.31/55.56 GB at 100 Mbit/s takes at least 26/74 minutes, at 1 Gbit/s at least 3/8 minutes, with no overhead. A local comparison of 500×2×2,000 tokens produces 2 million tokens: at 10/30/60 tokens/s that is **55.6/18.5/9.3 hours** of generation alone; rounds and review add work. The 100×2 pilot sample reduces it to 400,000 tokens: 11.1/3.7/1.9 hours. These are scenarios, not the M2 Max's performance. Do not promise a few minutes for the 500 tests.

## Recomputable costs

Official prices read on 11 October 2026, USD per million tokens, without cache discounts. Model rates in the standard 64K context: [Tinker Models & Pricing](https://tinker-docs.thinkingmachines.ai/tinker/models/models_and_pricing/).

| Tinker model | Input | Output | Training |
|---|---:|---:|---:|
| Qwen/Qwen3.5-9B | 0.3000 | 0.8070 | 1.4630 |
| Qwen/Qwen3.8-27B | 0.6975 | 5.5950 | 4.1030 |

Medium 256K uses training at 7.46 USD/M, not 4.103. Checkpoint storage 0.10 USD/GB-month. These 64K prices match the Word document; the total changes when the excluded items are added. The training client's forward-only passes are billed at the training rate, so do not use them as a free evaluation. The table here plans evaluation through sampling, without extra forwards.

Formulas:

```text
C_training = sum(tokens of the sequences processed in all passes) / 1e6 × p_train
C_sampling = (sum of actual inputs × p_input + sum of actual outputs × p_output) / 1e6
C_storage  = sum(checkpoint GB × months kept) × 0.10
C_local    = hours × average_kW × price_kWh + extra storage + person_hours × rate
C_total    = training + sampling + storage + any external conversion + reserve
```

To reconcile storage use the more precise official formula `0.10 × GB-hours / 720`; the table's illustrative month is 720 hours. Set a TTL for temporary checkpoints and record the ones to keep: without expiry/deletion the cost does not end with the run. The proposed training count is the prudent `epochs × Σ len(Datum.model_input)` actually rendered; reconcile it in the micro-smoke with the billing events, distinct from the tokens with positive loss only.

The 4,000 training tokens include instructions, chat format, sources and tool results. In inference turns **input/output are sums over every call of the trajectory**, including repeated prefixes, critic, thinking and retries, not the size of the initial request alone. The exact tokenizer must measure them before spending; if a trajectory is expanded into several training examples, count the prefix repetitions too. The loss mask protects the teaching goal; it does not justify unverified discounts.

Extended scenario: 1,000 examples × 4,000 tokens × 3 epochs = 12M training tokens; Medium teacher 2M input + 2M output; test comparison 500 requests × 2 models = 1,000 trajectories with 4,000 input + 2,000 output each. Dev: 200 cases × (base + 2 checkpoints) = 600 trajectories. Smoke: 16×4,000 tokens, 1 epoch, plus 32 samples with the same input/output budget. Extras: discarded generations equal to 25% of the teacher, discarded/extra training equal to 10%, one repetition of the whole paired test. Three GB of checkpoints for one month is an **assumption**, not a measure of the rank or of the invoice.

| Item USD | Formula in millions of tokens | Light extended | Medium extended |
|---|---|---:|---:|
| Generation with Medium | `2×0.6975 + 2×5.595` | 12.5850 | 12.5850 |
| Training | `12×p_train` | 17.5560 | 49.2360 |
| Base/candidate test | `4×p_input + 2×p_output` | 2.8140 | 13.9800 |
| Smoke and export | `0.064×p_train + 0.128×p_input + 0.064×p_output` | 0.1837 | 0.7100 |
| Development | `2.4×p_input + 1.2×p_output` | 1.6884 | 8.3880 |
| Discarded generations | `25%×12.585` | 3.1463 | 3.1463 |
| Extra/discarded training | `1.2×p_train` | 1.7556 | 4.9236 |
| One test repetition | as the paired test | 2.8140 | 13.9800 |
| Storage | `3×1×0.10` | 0.3000 | 0.3000 |
| Subtotal | sum without intermediate rounding | **42.8429** | **107.2488** |
| 20% reserve | `0.20×subtotal` | 8.5686 | 21.4498 |
| Planned total | `1.20×subtotal` | **51.4115** | **128.6986** |

The Word document's initial totals were 32.955 USD Light and 75.801 USD Medium: they add up arithmetically for the three original items. With the proposed extras, 50 USD does not fully cover Light; 100–150 USD is plausible for Medium **only with these lengths and without a cloud conversion machine**. A further full run adds at least 17.556/49.236 USD of training, plus the evaluations. Doubling the lengths of all sequences and generations brings the extended scenarios to about 102.46/257.04 USD with the same reserve and unchanged storage. Do not turn percentage margins into a guarantee of maximum cost.

Reduced Light pilot: 256 examples of 4,000 tokens × 3 epochs; teacher 0.512M input + 0.512M output; development 40×3 (base and two checkpoints), held-out test 100×2 and one repetition. Same smoke, 25% discards, 10% extra training, 3 GB-month storage and 20% reserve:

```text
3.221760 teacher + 4.494336 training + 0.562800 test
+ 0.183680 smoke + 0.337680 dev + 0.805440 discards
+ 0.449434 extra training + 0.562800 repetition + 0.300000 storage
= 10.917930; with 20% reserve = 13.101516 USD.
```

No extra cloud cost is attributed to the merge/conversion planned on the existing Mac, but energy, time and space have a cost. A purely hypothetical energy example: 24 hours × 0.06 kW × 0.30 EUR/kWh = 0.432 EUR; work `H×rate` remains to be quoted. A disk to buy or a cloud GPU must be quoted separately. After preparation, local inference pays no Tinker tokens; remote checkpoints kept may keep paying storage.

### Controlling 50 USD

No account/invoice was read, and no Tinker consumption incurred. Official billing may update with hours of delay. For any operating limit B, the program must authorize each dispatch only if:

```text
conservative_ledger_consumed + maximum_work_in_flight
+ maximum_new_request + reserved_storage + margin <= B
```

A single request in flight in the first smoke, batches with known lengths, explicit `max_tokens` and recording of the maximum cost **before** sending. On a timeout with an unknown remote outcome, keep the cost reservation and reconcile job/consumption; do not retry automatically. The 20% margin is capacity reserved for forecast error/work already sent, not an item necessarily billed. Stopping new requests does not automatically cancel those started nor the storage. With a limit of 50, an example split is ≤40 for dispatches in all and ≥10 reserved; the whole Light plan must be reduced before starting. Do not promise an automatic bank threshold or assume that prepaid credits equal the cap.

## Proposed minimal experiment and stop conditions

This is a procedure for a **future authorized session**, not instructions already run. Account/key/spending/upload, dependency installation, weight download, conversion, inference and import need that new scope. The stable build and the EAR-102 resources stay preserved. Use dedicated environments and the fixture/test paths already present, extending them only when needed.

1. **Freeze the problem.** The owner completes the EAR-102 gate of the chosen protocol or identifies a stable isolated snapshot. On 30–50 synthetic development cases, measure the original's failures, category and reproducibility. Do not touch the final 100/500 tests. If the failures are mainly tools/context/dependencies, stop the training proposal and fix them in the owner's task; EAR-121 stays postponed.
2. **Identity and local base before training.** Pin HF revision, hashes of weights/config/tokenizer/template, Tinker model ID and upstream match, SDK/cookbook/converter commits, Ollama and parameters. Prepare the base without the adapter, convert it and import it with a separate alias. Record download/config/notice. Run 8 very short cases with text, a JSON plan, a recoverable error and a real file receipt; check serializer/tools/thinking/stop. If the base does not start or the protocol diverges, stop before the SFT.
3. **Minimal adapter smoke.** Collect **16 trajectories really run and verified** of a single path, for example Node repair of the synthetic defect with a following ZIP artifact. Use 1 epoch, a small supported rank, counted tokens and an overall proposed micro-budget ≤5 USD. Save training state and sampler weights; download, merge on an identical base and convert/quantize. The illustrative cost of the Light smoke is 0.18368 USD of tokens, plus teacher/storage if used: the 5 USD cap leaves room for diagnosis, it does not authorize unlimited retries. Stop if the identity cannot be confirmed, a tensor mapping fails, the export is incomplete, the merge needs an unplanned fallback or memory/disk exceed the reserve.
4. **Local start after export.** Repeat at least 16 synthetic scenarios not kept as final tests: a valid call/plan, an invalid schema and recovery, a tool error and repair, a missing prerequisite, a controlled storage error, success with verified hash/bytes, replay, Stop during generation and during a check, the **first following request** without restart/manual workaround, a migration only if in the chosen path with rollback on a copy. For protocols not included in training use separate regressions. No native trial replaced by HTTP. Block moving to the large dataset if conversion, calls or lifecycle fail; do not promote for a convincing text.
5. **Reduced pilot after portability.** Only with a new decision and budget, 256 training/40 dev/100 held-out tests. A single rank, learning rate chosen from the cookbook and recorded, at most two checkpoints evaluated on the dev set; further passes are budgeted first. The 100 tests are a feasibility filter and qualitative analysis; they do not authorize declaring the general +10 points robust. Keep rejected runs.
6. **Quantitative confirmation if the pilot justifies the cost.** The 1,000/200/500 plan remains a possible later phase. Freeze threshold, families and regression limits first; use 500 paired requests, the same toolchain/schema/context/temperature/seed/limits. Report the difference in percentage points, discordant successes/failures and a paired confidence interval; for dependencies between cases also use aggregation/bootstrap per project. An observed +10 difference is a product proposal, not a statistical guarantee: require the lower bound of the 95% CI > 0 and no critical regressions, unless explicitly chosen otherwise. If the tests drive a fix, retire them as final tests and prepare a new independent set.
7. **App, offline and rollback.** In a development copy, the same request/artifact identity, real Save/Cancel/reopen/viewer and the requested feature, Stop and the first request after Stop. In an authorized network fixture, verify the complete workflow offline after preparation, without Tinker/cloud fallback; a fresh offline install stays a distinct gate, EAR-140. Restore the original alias/base and repeat a successful request, also checking data integrity. Integrate only after these trials and a distinct authorization; any release needs every final-ZIP gate of the roadmap.

### Repeatable trace for the export gate

The following commands **were not run**. They are a trace for the future isolated environment, after authorization, separate installations and the identity gate closed. Replace the example paths and the sampler path with those of the trial's manifest; the outputs must be new. The key is configured outside the documents and is not printed. Use the cookbook (commit `70767c73`) and llama.cpp (commit `23b0202a`) at pinned revisions, checking their interface before the trial.

```python
from tinker_cookbook import weights

adapter = weights.download(
    tinker_path="tinker://RUN_ID/sampler_weights/SMOKE_NAME",
    output_dir="/ISOLATED_EXPERIMENT/adapter",
)
weights.build_hf_model(
    base_model="/ISOLATED_EXPERIMENT/base-hf-pinned",
    adapter_path=adapter,
    output_path="/ISOLATED_EXPERIMENT/merged-hf",
    merge_strategy="shard",
    trust_remote_code=False,
)
```

If the dependencies' version needs remote code, stop and review/pin that code in the future scope; do not enable it implicitly. The shard strategy keeps the original dtype. Check the manifest and the adapter/tensor mapping before conversion.

```sh
python /PINNED_LLAMA_CPP/convert_hf_to_gguf.py /ISOLATED_EXPERIMENT/merged-hf --outfile /ISOLATED_EXPERIMENT/merged-f16.gguf --outtype f16
/PINNED_LLAMA_CPP/build/bin/llama-quantize /ISOLATED_EXPERIMENT/merged-f16.gguf /ISOLATED_EXPERIMENT/candidate-q4km.gguf Q4_K_M
```

This trace covers the text component: if the converter/architecture needs a separate projector, produce it following the official multimodal path and record hashes/resources; stop if the incomplete output is presented as a substitute for the vision capability. In the Light candidate's Modelfile use `FROM /ISOLATED_EXPERIMENT/candidate-q4km.gguf`, `RENDERER qwen3.5`, `PARSER qwen3.5`, keeping the control's parameters and schema. Run `ollama create earendel-ear121-light-smoke -f /ISOLATED_EXPERIMENT/Modelfile` only on the agreed instance/location, without replacing the original tag; then `/api/show` and a local start with the eight fixed cases. Repeat the same conversion of the base without the adapter for control B. Do not add a generic `ollama run` command in place of the Earendel tools path; use the authorized fixtures for protocol, hashes, errors and Stop. The expected outcomes are outputs present, a successful loader and verified trajectories, not the converter's exit 0 alone.

### Trajectories and independent evaluation

Each record keeps: scenario/project/family/split, synthetic initial state with hash, request, actual schema/instructions, the assistant-output/host-check/tool-result sequence, times and tokens, source diff, final state, artifact/hash/bytes, exit code, the oracle's results and the error class. In the EAR-102 path the assistant turns are **JSON plans and review**, the results are host feedback; in the stable path they are real `write_file` calls and receipts. Do not turn a plan into a fake function call to make the dataset uniform.

Teacher examples are run in confined workspaces and verified by external checks before being included. An intermediate error followed by a valid repair is a good example; a failed trajectory keeps `failed`, and can teach an honest final answer, without a success label. Checks generated by the candidate are useful but are not promotion oracles. For an API use external unit tests + HTTP/errors; for a frontend interactions/loading/error/accessibility and observation; for Rust start and the requested feature beyond the build; for files download and content beyond the receipt.

Split train/dev/test by **project and defect family**, before generating variants; deduplicate sources, prompts and near-identical templates. All variants of the same project/seed stay in the same split. Keep entirely unseen families for transfer, besides new projects of the seen families. The EAR-102 fixture's defect already studied belongs to development/training; it cannot be sold as a new test by changing names. No personal chat used. Tests/oracles stay out of the model's input.

Metrics: success of the requested work and a real artifact; valid schema/calls; recovery after an error; false successes; quality per family; rounds and end-to-end time p50/p95, cold/warm and time-to-first-content; RAM/swap peak; correctness after quantization; Stop/cleanup/first recovery; offline; rollback. Proposals to agree before the trials: +10 points on the 500 tests, zero new false successes in the set, p95 not beyond +20% compared with the local control, RAM peak not beyond +10%, no new integrity/lifecycle violation. These are proposed thresholds: not already approved, nor proven reachable. A set with no incidents does not prove the probability is zero.

## Comparison of the choices and decisions still needed

| Choice | When it makes sense | Recommended outcome today |
|---|---|---|
| Postpone training | Tools/schema/context still being fixed and native acceptances open | **Current choice**: finish EAR-102-D03, with no second implementation task |
| Light smoke, then reduced pilot | Learnable errors measured on a frozen protocol | **First future experimental choice**, about 13 USD under the assumptions; export tried before the full dataset |
| Light 1,000/200/500 | Portability and pilot signal positive, evaluation adequately funded | Possible later phase; full plan about 51.41 USD, 50 needs a reduction |
| Medium | Light portable but insufficient, a measured need justifies more cost/resources | Later; about 128.70 USD plus any extra space/external conversion, no superiority shown |
| RL or distillation | SFT useful but limited, a reliable independent oracle and a justified cost | Options kept; no automatic requirement for this study |

Decisions to take **before a future run**, without interrupting the delivery of this study: which single EAR-102 path to freeze; how to confirm the exact Tinker base; authorization of account/upload of synthetic data only and budget per phase; resources/dedicated window; product thresholds and statistical treatment; any machine/disk for Medium; who authorizes integration and release. No approval request is needed to read the report.

The document study is delivered and integrated in ROADMAP.md: EAR-121-A completed on 11 October 2026; the pilot stays postponed with the conditions above. The baseline stays 0.1.21 and no new version was delivered. Priority, ownership and next task are defined only in ROADMAP.md.

## Specialization and dataset before the experiment

The user's decision in the study's chat, 11 October 2026: training waits for EAR-102's stability, then a minimal Light trial. The specialization must be chosen before the dataset. Initial proposal: reliable use of Earendel's tools, recovery from errors and delivery of verified results; a small Node API offers a first controllable case, without proving general transfer on its own. No fixed profession assigned to Light or Medium.

Measure the original's errors first; prepare synthetic requests/projects with independent checks; really run every solution proposed by an author or teacher; keep actions, results, errors, repairs and artifacts. Choose for the loss only the correct steps to learn: failed actions can stay in the recovery's context, without becoming desired behaviours. Split training/development/test by project and family before the variants. Keep regressions for general conversation, Italian, documents and visual capabilities; technical improvement does not guarantee these capabilities. This remains a plan: no dataset/training started. The roadmap keeps current priority and state.

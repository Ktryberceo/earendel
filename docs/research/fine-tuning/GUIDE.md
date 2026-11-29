# Fine-tuning for Earendel — a guide for Giuseppe

25 October 2026. Written to understand and decide, with Earendel's numbers. The technical details
are in [tinker-plan.md](tinker-plan.md); the new models in
[../model-refresh-2026-10/README.md](../model-refresh-2026-10/README.md).

## 1. What fine-tuning is

A model like Medium (`qwen3.8:27b`) is a network of **27.3 billion numbers** (the weights), fixed
by Alibaba with a huge training run. Fine-tuning means continuing that training for a short while,
on our own examples, so that the model gets better at exactly the work we ask of it: using Arc's
tools, reading compiler errors, finishing the job.

There are two ways:

| | **Full fine-tuning** | **LoRA** (Low-Rank Adaptation) |
|---|---|---|
| What changes | All 27.3 billion weights | Small "correction" matrices are added next to some layers; the original weights stay fixed |
| How much is trained | 100 % | Usually 0.1–1 % of the parameters (with rank 32 on a 27B model, a few hundred million) |
| Memory | Weights + gradients + optimizer state ≈ 16 bytes per parameter: **≈ 440 GB for Medium**, impossible on a Mac | The base model plus little else: it can be done locally too for small models |
| Result | A whole new model | An "adapter" of a few hundred MB, merged into the model before use |
| Risk | It can forget what it knew | It forgets less, but also learns less |

For Earendel the right road is **LoRA**: it costs little, experiments are quick, and public studies
show that for teaching a behaviour (not new knowledge) it does almost as well as full fine-tuning.
After training the adapter is **merged** into the model and the result is converted to GGUF, the
format Ollama already uses: the Mac runs it **offline**, as today.

## 2. What Tinker is and how it works

Tinker is Thinking Machines Lab's service for fine-tuning without owning GPUs. You write a small
Python program on the Mac; the program sends Tinker the data and four commands:

1. `forward_backward` — "look at these examples and compute how you should change";
2. `optim_step` — "apply the change";
3. `sample` — "try to answer" (to check);
4. `save_weights` — "save the adapter".

The heavy computation runs on their servers; we decide everything else (data, how many passes, when
to stop). At the end the LoRA adapter is downloaded, merged with the base model and converted for
Ollama. **Tinker is needed only during training: Earendel stays offline when you use it.**

Models of interest in Tinker's price list (prices of 25/10/2026, USD per million tokens):

| Tinker model | Matches | Training | Notes |
|---|---|---:|---|
| Qwen3.6-35B-A3B | **Heavy** (`qwen3.6:35b-coding`) | 1.177 | MoE with 3B active: cheap |
| Qwen3.8-27B | **Medium** (`qwen3.8:27b`) | 4.103 | dense: 3.5 times more expensive |
| Qwen3.5-9B | **Light** (`qwen3.5:9b`) | 1.463 | |

## 3. What data is needed

Fine-tuning learns by **imitation**. The examples must be Arc jobs that **succeeded and were
verified**: the whole conversation (request, reasoning, every tool call, every host answer, up to
`finish`) of a job the bench's hidden verifier passed.

The script `training/build_dataset.py` collects them with a quality filter: job delivered, verifier
PASS with real evidence (L3), no repetition loop, existing tools, no placeholders, length ≤ 60k
tokens; duplicates are removed; the split between training and validation is **by task**, never by
run.

**Today we have 6 verified trajectories made with today's Arc** (out of 72 recorded runs): 3 for
training and 3 for validation. Another 40 successful runs date from before 20 October, when Arc's
loop worked without reasoning: they would teach the old way of working, and the script excludes
them. **That is too little for real fine-tuning**; it is enough only to try the chain. At least
**300 over 40 different tasks** are needed, and they must come from a **curriculum separate** from
the bench: if we train on the bench's tasks, the bench stops measuring (see risks).

The conversations written by Claude inside Earendel (today's experiment) would be excellent
examples, but Anthropic's terms **do not allow** using them to train a model without written
authorization (section 9): the script already excludes them.

## 4. What fine-tuning can and cannot fix in Earendel

The "Claude inside Earendel" experiment (25/10) separates the two well: with **the same tools as
Arc**, Claude delivered the CSV report in Rust (which Heavy had got wrong 3 times out of 3) in 9
turns, and the Kohonen app in 6. So the environment is enough to work well; where Heavy fails, the
limit is mostly the model. This is fine-tuning's ground.

| Can improve (the model's behaviour) | Cannot fix (environment and host) |
|---|---|
| Using tools well: fewer repeated calls (91 `repeated_call` refusals in Heavy's 19 runs of 25/10) | A missing tool or a host error without explanation |
| Reasoning about the task: the CSV report Claude solved in 9 turns and Heavy got wrong 3 times out of 3 | Host rules that contradict each other or are wrong: on 25/10 7 of Heavy's 19 runs had **right code** (verifier PASS) but ran out of turns because the host's acceptance check refused the program (100 refusals; fixed the same day, LEARNINGS) |
| Reading the compiler or test error and fixing the right spot | A compiler or library not available offline |
| Respecting the exact format asked for | Memory, the Mac's speed, engine crashes |
| Writing tests that check the right thing | Judging an ambiguous requirement, if no example shows it |

Before fine-tuning it is always worth removing the environment's defects first (session A is fixing
them): a model trained to work around a host defect learns a wrong habit.

## 5. Costs

Tinker charges for every token it processes. The script `training/tinker_sft.py` prepares the data
with the model's real tokenizer and prints the exact bill before starting; it refuses to start
above the budget. Measured on 26/10: one Arc trajectory is about 40 thousand tokens.

| Trial | What | Tokens | Heavy (Qwen3.6-35B-A3B) | Medium (Qwen3.8-27B) |
|---|---|---:|---:|---:|
| Smoke, **measured** | today's 6 trajectories, 2 passes: tries only the chain | 0.50 M | 0.58 USD | 2.04 USD |
| Pilot, estimated | 300 trajectories + 60 for validation, 2 passes | 28.8 M | 33.90 USD | 118.17 USD |
| Full (M6), estimated | 2,000 + 300 for validation, 2 passes | 184 M | 216.57 USD | 754.95 USD |

A trap found by measuring: training one example per turn, as Tinker's library does for these
models, makes every example repeat instructions, tools and history, and the cost rises 18 times
(only 3 % of the tokens teach anything). The script trains one sequence per trajectory.

With a 30 % reserve: smoke on both families + pilot on Heavy ≈ **47 USD**. Budget proposal:
**50 USD** now; a pilot on Medium (≈ 154 USD) only after the one on Heavy has shown an improvement
on unseen tasks. Adapter storage costs 0.10 USD per GB per month (a few cents). We do the
evaluation locally, for free.

The real cost today is not Tinker: it is **collecting the data**. 300 verified trajectories need
≈ 850 runs (≈ 30 minutes each, ≈ 35 % successful): ≈ 18 GPU days on a single Mac. The 128 GB Mac,
if it becomes reachable, halves the time with a second queue.

## 6. Risks

- **Overfitting to the bench.** If the model sees the bench's tasks, it learns the answers and the
  bench measures nothing any more. Rules already in code: split by task; the result counts only on
  unseen tasks; the real data come from a separate curriculum.
- **Learning the defects.** The trajectories also contain workarounds for host defects; if the host
  changes, the model carries old habits. That is why the dataset records each run's commit.
- **Getting worse elsewhere.** A model better at programming can get worse at chat or in Italian.
  Routing and an Italian chat trial are measured too before adopting it.
- **Licences.** The Qwen 3.5/3.6/3.8 weights are Apache-2.0: we can distribute the modified model.
  Other models we cannot (for example Qwen3.8-Flash-Next has a licence that asks for a separate
  agreement for AI assistants). The data must be ours: Claude's outputs only after your check.
- **Identity of the base model.** The model Tinker trains must be the same one that runs on the
  Mac. The plan includes a check: we also convert the untouched base model with the same chain and
  measure it; if that alone changes the score, we say so separately.
- **Spending.** No run without a written quote from the exact count of the tokens uploaded.

## 7. How we will know it worked

1. The trained model and the base model (converted with the same chain) run the quick bench **on
   the same unseen tasks**, with the same commit and the same reviewer.
2. It works if it gains **at least 10 points** of pass rate on those tasks, with no new false PASS,
   and without getting worse on routing and Italian chat.
3. We also look at the *how*: fewer turns to deliver, fewer host refusals
   (`bench/tools/run_profile.py`).
4. An improvement only on the tasks seen in training is repetition, not capability: it counts as a
   failure.

## 8. Today's local trial

In progress: a trial LoRA on Qwen3.5-2B (same architecture as Light and Medium) with mlx-lm on the Mac, on the 10 training trajectories, measured on the 4 validation ones. The numbers arrive here when the GPU is free.

## 9. What is needed from you

1. **Payment** (you already have the account): a card in Billing. Tinker has no documented
   spending cap and no free credits; buying prepaid credits for the authorized amount is the
   simplest way to have a hard limit.
2. **API key**, without it ever passing through a session: create it on
   <https://tinker.thinkingmachines.ai/keys?new_key=true> and save it yourself in the hidden file
   `.ops/tinker.env` with the three commands in [tinker-plan.md](tinker-plan.md) ("Founder steps").
   The file is excluded from git; the scripts read it only for the process that needs it.
3. **Budget**: a line in ROADMAP "Authorizations", proposed 50 USD.
4. **Claude's data**: I read Anthropic's current terms ([anthropic-terms.md](anthropic-terms.md)).
   For a Max subscription the Consumer Terms apply (in force since 8 October 2025), which forbid
   using the services "to develop or train any artificial intelligence or machine learning algorithms or
   models" in the context of competing products, and the Usage Policy, which forbids using outputs to
   train a model ("model distillation") "without prior authorization from Anthropic".
   **So no, until Anthropic authorizes it in writing.** We use only the local models' trajectories;
   asking for authorization is your choice.

Until these steps are done, work continues on the free part: collecting verified data, the
conversion chain tried locally on a small model, measuring the new models.

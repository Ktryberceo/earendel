# M1.15 — Faster jobs and repair over follow-up turns (research, 2026-10-24)

Question from the founder: how can Earendel finish a job in less time, and how can it fix its own
program when the person writes "non funziona, sistemalo"? Every test so far was one-shot.

Method: no model, job, bench or `talk.py` was run (GPU reserved). Evidence comes from:
- Ollama's own log: `~/.ollama/logs/server.log` (2026-10-23 13:49 → 2026-10-24 12:44) and
  `server-1.log` (before), read with [`log_stats.py`](log_stats.py). Ollama 0.40.9.
- Earendel job evidence: the latest 25 jobs (2026-10-20 → 2026-10-23, 1,091 actor turns), read
  with [`job_stats.py`](job_stats.py). These are 0.2.x app jobs before 0.2.12.
- The bundled `llama-server --help` (`/Applications/Ollama.app/Contents/Resources/llama-server`,
  version 0.7.0-dev, commit `a37cc4610`), the installed model manifests, and the code in
  `scripts/developer_tools.py` and `scripts/developer_review_v2.py`.
- External sources, linked where used. Ollama source quotes are from the `main` branch on GitHub,
  not the 0.40.9 tag: marked **(main)** where it matters.

Both scripts only read files; rerun them after a change to compare the same numbers.

## What the measurements say (before any proposal)

**1. Ollama 0.40.9 runs Heavy on upstream llama-server with MTP drafting already on.** The log's
launch line for `qwen3.6:35b-a3b-coding-mtp-q4_K_M`:
`llama-server ... -c 65536 -np 1 --no-jinja --chat-template chatml ... --spec-type draft-mtp
--spec-draft-n-max 2 --spec-draft-backend-sampling --load-mode none --flash-attn auto -b 512 -ub 512
--context-shift --keep 4`. So:
- multi-token prediction is used (draft acceptance 0.83–0.89 per drafted token; one call reports
  per-position acceptance 0.909 / 0.78 and mean accepted length 2.70 of 3);
- `draft_num_predict: 2` comes from the model's own params blob
  (`{"draft_num_predict":2,"temperature":0.6,"top_k":20,"top_p":0.95,...}`), while llama-server's
  own default is 3 (`--spec-draft-n-max N ... (default: 3)`, local `--help`);
- flash attention is already on (`--flash-attn auto`, log: `warmup: flash attention is enabled`):
  the `OLLAMA_FLASH_ATTENTION=false` in the server config does not turn it off on this path;
- batch and micro-batch are 512 (Ollama's `num_batch` default), not llama-server's 2048/512.

**2. Generation is 79–80 % of Heavy's model time; prompt evaluation 20–21 %.** Actor calls (355):
generation 50.6 tokens/s, prompt evaluation 409 tokens/s, the prompt cache already saves 94 % of
prompt tokens. Structured calls (brief, acceptance, reviewer; 151): 57.9 tokens/s, but the cache
saves only 60 % of their prompt tokens (they re-evaluate 372k of 923k tokens, 648 s).

**3. Heavy is a hybrid model: its prompt cache can only go back to a checkpoint.** Only 10 of 40
layers keep a KV cache (`llama_kv_cache: size = 1280.00 MiB (65536 cells, 10 layers)`); the rest is
recurrent state. When a new prompt diverges from the cached one before the last saved checkpoint,
llama-server logs `forcing full prompt re-processing due to lack of cache data (likely due to SWA or
hybrid/recurrent memory, see https://github.com/ggml-org/llama.cpp/pull/13194#issuecomment-2868343055)`
and re-reads everything. Checkpoints are created at the end of each prompt and about one micro-batch
before it (task 5510: checkpoints at 9,378 and 9,867 for a 9,871-token prompt; restored 9,378 for a
common prefix of 9,811), plus one every `--checkpoint-min-step` tokens (default 8,192). Third-party
description of the same mechanism: [particula.tech](https://particula.tech/blog/prompt-reprocessing-swa-hybrid-models-kv-cache).
Measured cost in `server.log`: 43 actor calls re-evaluated more than 3,000 tokens right after
another actor call (792 s), 10 right after a structured call (130 s); 34 structured calls re-read
their whole prompt (493 s).

**4. Where the actor's generation time goes (25 jobs, 15,488 s of generation):**

| Turn kind | Turns | Generation | Per turn |
|---|---|---|---|
| `write_file` | 112 | 5,240 s (34 %) | 46.8 s |
| `apply_edit` | 217 | 3,312 s (21 %) | 15.3 s |
| no tool call, output cap reached (`length`) | **5** | **2,302 s (15 %)** | **460 s** |
| `run_command` | 307 | 1,816 s | 5.9 s |
| `finish` | 67 | 830 s | 12.4 s |
| `update_plan` | 112 | 535 s | 4.8 s |
| `run_check` | 158 | 391 s | 2.5 s |

- Thinking per turn: median 103 bytes, p90 1.4 KB, p99 14 KB. The **18 turns (1.6 %) with more than
  8 KB of reasoning took 3,755 s, 24 % of all generation**; five of them ended with no tool call.
- 29 `write_file` calls rewrote a file the job had already written: 1,833 s (12 %).
- 1,050 of 1,091 turns made exactly one tool call, although the loop accepts four per turn.
- 159 turns (15 %) only ran a check right after an edit turn; 112 (10 %) only updated the plan.

**5. Reviewer v2 costs 190–275 s per review (12–16 calls) and can run three times per job**
(job `5f4749319d12`: 225 + 186 + 248 s). 0.2.12 cut a review to 4.7 min by removing discarded
reasoning; the structure (extract, trace, one search per requirement, judge) is unchanged.

**6. A `[host]` note sent as a `user` message erases Heavy's earlier reasoning from the prompt.**
Heavy's manifest config says `"renderer":"qwen3.5"` (Medium: `"qwen3.8"`). Ollama's `qwen35.go`
**(main)** renders an earlier assistant turn's `<think>` block only when
`r.alwaysRenderAssistantThinkBlock || (isThinking && i > lastQueryIndex)`; the flag is true only for
the Qwen3.8 variant, and `lastQueryIndex` is the latest `user` message that is not a
`<tool_response>` ([qwen35.go](https://raw.githubusercontent.com/ollama/ollama/main/model/renderers/qwen35.go)).
`ToolLoopJob.host_note` sends `{'role': 'user', 'content': '[host] ...'}` (7 call sites: turn
reminders, turn timeout, output cap, no tool call, host failure). After each note, Heavy no longer
sees any reasoning it wrote before, and the rendered prompt changes from the first assistant turn
onward, so the cache cannot be reused. The code comment "Qwen3.8 preserves thinking by default" is
right for Medium only. Not yet confirmed on 0.40.9 by a rendered prompt; the log's 43 large
actor→actor re-evaluations fit this cause and the sticky elision (`view()`), and the split between
the two is not measured.

**7. Between follow-up turns the model unloads after 5 minutes** (`OLLAMA_KEEP_ALIVE:5m0s`), and
the prompt cache lives in the llama-server process. A person who tests the program for longer than
that pays a cold start (`llama-server started in 10.61 seconds`) and a full re-read of the repair
context.

## Ranked changes

Gain estimates come from the measurements above; "verify" always means a real interaction:
a request through the native chat, the program used by hand, plus the per-call numbers from
`log_stats.py`/`job_stats.py` on that run. One run per request is noisy (release notes, night round
2026-10-24): compare per-call metrics, not only wall time.

| # | Change | Expected gain | Risk | Effort | How to verify with a real request |
|---|---|---|---|---|---|
| 1 | **Reasoning budget per actor turn**: stop the stream when a turn's thinking passes ≈ 3,000 tokens (≈ 60 s at 50 tok/s) and run the turn again without thinking; replace the 16,384-token / ≈ 500 s runaway path | ≈ 15–17 % of actor generation: the 18 turns took 3,755 s, about 1,100 s with the budget (the 5 `length` turns, 2,302 s with no tool call, are most likely among them) | Medium: a long think can be useful; Qwen cards warn against no-thinking work | S | Repeat the customer-clustering request (0.2.12 baseline 8 min) and two new requests; `job_stats.py`: no turn above the budget, no `length` turn; programs right by hand |
| 2 | **Host notes inside the tool result, never as a `user` message** (append `[host] ...` to the last tool message, or to the next turn's first tool result) | Keeps Heavy's earlier reasoning visible; removes part of the 792 s of large actor→actor re-evaluations | Low | S | Any request that hits a reminder (or force one with a small `max_turns` in a manual run); in `server.log` the next actor call evaluates only the new tokens (no `forcing full prompt re-processing`) |
| 3 | **Repair turn = reproduce first, then fix, then prove** (details in "Repair over follow-ups") | Repair success; fewer blind edits | Low | M | The follow-up protocol below: five delivered programs with a known defect, the person's own wording |
| 4 | **Reviewer re-review only what changed**: on the 2nd/3rd review of a job, reuse extract and per-requirement results whose quoted files are unchanged; search again only rejected requirements and requirements whose files changed | 40–70 % of each repeated review (186–248 s each in the record) | Low–medium: a change in one file can break a requirement quoted from another; include every file the diff touches | S–M | A request whose first review rejects: second review's `metrics` show fewer calls; verdict unchanged when the reviewer is run in full on the same source (one manual comparison) |
| 5 | **One reviewer prefix**: same system prompt for trace, search and judge (a handbook with one section per step), step instruction and claim after `<files>`, kept under ≈ 400 tokens | Structured calls stop re-reading the 10k-token context (34 full re-reads, 493 s in the log) | Low: prompts change, so re-check the reviewer on recorded fixtures | S | `log_stats.py` on a job: structured "cache saved" rises from 60 % toward the actor's 94 %; review seconds drop; verdict on `tests/fixtures/review_loop/` unchanged |
| 6 | **Discourage whole-file rewrites**: `write_file` on an existing file of more than ≈ 80 lines answers with the line count and asks for `apply_edit` unless more than half changes; `apply_edit` accepts a list of edits | Part of the 1,833 s of rewrites; fewer edit turns | Medium: Aider finds whole-file the safest format for weaker models ([edit formats](https://aider.chat/docs/more/edit-formats.html), [benchmarks](https://aider.chat/docs/benchmarks.html)) | S | Two requests where the program is large; count rewrites and failed `apply_edit` calls in the evidence |
| 7 | **`keep_alive` on every Earendel call** (`"keep_alive": "30m"` in the request body, a per-request field, not a system setting) | ≈ 10 s load + a full context re-read per follow-up after a pause | Low: Heavy holds ≈ 22 GB longer; 64 GB Mac, `OLLAMA_MAX_LOADED_MODELS=2` | XS | Deliver, wait 10 min, send a follow-up: no `starting llama-server` line in the log, first call reuses the cache |
| 8 | **Run after edit** (Aider `--auto-test`): after a successful `write_file`/`apply_edit`, the host reruns the actor's last `run_command` or mandatory check and appends the result to the edit's tool result | 15 % fewer turns (159 run-only turns), protects the 80-turn budget | Low: one sandboxed run per edit; skip for window apps | S | Two data requests: count turns per job; no change in correctness by hand |
| 9 | **`draft_num_predict: 3`** in the options of every Heavy call (same value everywhere, or Ollama reloads) | 0–15 % generation speed (third draft position; llama-server default is 3) | Low; must be measured: verification cost grows on an MoE | XS | `bench/tools/engine_speed.py` style probe (main session, GPU free) then one real request; compare `eval tok/s` and `#mean acc len` in the log |
| 10 | **`num_batch: 1024` or `2048`** in every Heavy call | Faster prompt evaluation (now 409–573 tok/s; 20 % of model time) | Low–medium: larger compute buffer; must be the same in every call | XS | Same probe on a 10k-token prompt, then one real request; compare `prompt eval time` per token |
| 11 | **More checkpoints and a larger RAM prompt cache** through Ollama's environment: `LLAMA_ARG_CHECKPOINT_MIN_SPACING_NT=2048`, `LLAMA_ARG_CACHE_RAM=16384` | Actor resumes after a review from RAM instead of re-reading; shorter partial re-reads | Medium: system setting (founder approves); RAM growth reported with checkpoints ([llama.cpp#21690](https://github.com/ggml-org/llama.cpp/issues/21690)); env pass-through confirmed only on Ollama main | XS | After restart, the log line `context checkpoints enabled, max = 32, min spacing = 2048`; then one job: fewer `forcing full prompt` lines, memory stable in Activity Monitor |

Not recommended:
- **KV cache quantization** (`--cache-type-k q8_0`): Heavy's KV cache is 1.4 GB at 64k because only
  10 layers hold one; the saving is small, and Ollama does not read `OLLAMA_KV_CACHE_TYPE` on this
  path **(main)** ([llama_server.go](https://raw.githubusercontent.com/ollama/ollama/main/llm/llama_server.go)).
- **MLX engine**: panics on M1/M2 (LEARNINGS 2026-10-16/18); GGUF is faster only above ~20k tokens.
- **A single-call reviewer**: reviewer v1 (one static review) scored 8/17 against v2's 16/17
  (side-session notes, 2026-10-17/18). Cheaper review must keep v2's checks and reuse them.
- **Skipping the review when execution checks pass**: the four Medium false accepts all passed their
  own checks (LEARNINGS 2026-10-19). Keep it only as "reuse" (item 4), not "skip".
- **n-gram drafting for edits** (`--spec-type ngram-mod`, [speculative.md](https://raw.githubusercontent.com/ggml-org/llama.cpp/master/docs/speculative.md)):
  would suit `apply_edit` text copied from the file, but Ollama sets `--spec-type` itself
  (`appendDraftArgs`, **(main)**), so it is not reachable without changing Ollama.

## Evidence per item

### 1. Reasoning budget
- Record: 18 turns over 8 KB of reasoning = 3,755 s of 15,488 s; five `length` turns = 2,302 s with
  no tool call (`job_stats.py`). Earlier runaways in M1.11: 907 s with no call, 290 s at the cap.
- llama-server has `--reasoning-budget N` and `--reasoning-budget-message` (local `--help`), but
  Ollama renders prompts itself (`--no-jinja --chat-template chatml`), so that flag is not usable
  through Ollama; the budget must be enforced by Earendel while streaming, as the reviewer already
  does with `THINK_CALL_LIMIT_S` and a no-thinking retry (`developer_review_v2.ollama_generate`).
- Reasoning models spend many tokens that do not change the answer, mostly on easy steps
  ([ThoughtTerminator, arXiv 2504.13367](https://arxiv.org/abs/2504.13367)). Qwen Code stops a turn
  when the reasoning repeats (`loopDetectionService.ts`, cited in M1.11).
- Implementation note: count `thinkingbytes` in `chat_turn`'s stream (already tracked); at the budget,
  close the stream, record `phase: turn, reason: think_budget`, and rerun the same view with
  `think=False` (as `_act_now` does). Do not add a `user` note (item 2).

### 2. Host notes as tool content
- Renderer rule quoted above ([qwen35.go](https://raw.githubusercontent.com/ollama/ollama/main/model/renderers/qwen35.go));
  Heavy uses it (`"renderer":"qwen3.5"` in its manifest config blob `99afa5bb…`).
- Check on 0.40.9 before relying on it: render one conversation with a host note
  (`OLLAMA_DEBUG_LOG_REQUESTS=true` is a server setting: founder approval; or read the 0.40.9 source of
  `qwen35.go`).
- A regression test needs no model: the actor view must contain no `user` message after the opening.

### 3. Repair over follow-ups — see the section below.

### 4–5. Reviewer cost
- Per-review cost and repeats: job evidence (`review` rows, `metrics.total_duration`).
- `render_context` already says "stable shared prefix for the trace and every check call (prompt cache
  reuse)", but each step puts a different system prompt before it (`TRACE_INSTRUCTION`,
  `MISMATCH_INSTRUCTION`, `JUDGE_INSTRUCTION`), so the shared prefix is ~80 tokens (log: `lcp = 80`).
- On a hybrid model the per-claim suffix must stay inside the last micro-batch before the
  end-of-prompt checkpoint (finding 3), hence "under ≈ 400 tokens".
- `fingerprint()` already hashes the source; item 4 needs a per-file hash per requirement (from the
  trace's quotes) and a cache keyed by (request, requirement, files hash).

### 6. Edit format
- 29 rewrites = 1,833 s. Aider: whole-file is costly ("the LLM has to return the entire file even if
  just a few lines are edited") but the safest for less capable models
  ([edit formats](https://aider.chat/docs/more/edit-formats.html)). Earendel already gives the closest
  fragment on a failed edit (`_closest_fragment`), which lowers the risk of pushing toward edits.

### 7. keep_alive
- `OLLAMA_KEEP_ALIVE:5m0s` and `llama-server started in 10.61 seconds` (server log). The prompt cache
  (`prompt cache is enabled, size limit: 8192 MiB`) is in the llama-server process and dies with it.

### 8. Run after edit
- 159 run-only turns after an edit (15 %). Aider: "Aider will try and fix any errors if the command
  returns a non-zero exit code" after each edit with `--auto-test`
  ([lint-test](https://aider.chat/docs/usage/lint-test.html)).

### 9–11. Engine settings
- `draft_num_predict` and `num_batch` are per-request runner options "which must be set when the
  model is loaded" ([api/types.go](https://raw.githubusercontent.com/ollama/ollama/main/api/types.go),
  **(main)**: `draft_num_predict` default 4, `num_batch` default 512); `num_batch` sets both `-b`
  and `-ub` ([llama_server.go](https://raw.githubusercontent.com/ollama/ollama/main/llm/llama_server.go)).
  Like `num_ctx` (LEARNINGS 2026-10-24), a different value in one call reloads the model.
- Third-party guides use `--spec-draft-n-max 3` for Qwen3.6 MTP
  ([mer.vin](https://mer.vin/2026/05/run-qwen-3-6-mtp-in-llama-cpp-faster-local-inference-with-built-in-speculative-decoding/))
  and `-b/-ub 2048` on Apple Silicon ([Hannecke](https://medium.com/@michael.hannecke/tuning-llama-cpp-on-apple-silicon-843f37a6c3dc));
  neither measured an MoE on an M2 Max. **Unconfirmed until measured here.**
- Ollama starts llama-server with `cmd.Env = os.Environ()` and does not pass `-cms`/`--cache-ram`
  for normal models **(main)**, so `LLAMA_ARG_*` variables in Ollama's own environment reach it.
  Flags and defaults: local `--help` (`-cms ... default: 8192`, `-cram ... default: 8192`,
  [PR 15293](https://github.com/ggml-org/llama.cpp/pull/15293), [PR 16391](https://github.com/ggml-org/llama.cpp/pull/16391)).
  Each Heavy checkpoint is 62.8 MiB (log), at most 32 per slot.

## Repair over follow-ups

How mature agents carry a project across messages, and what fits a slow local model:

| Agent | Across user messages | Before editing | Context |
|---|---|---|---|
| SWE-agent | one issue per run | template: "Create a script to reproduce the error and execute it ... to confirm the error", edit, "Rerun your reproduce script and confirm that the error is fixed!" ([default.yaml](https://raw.githubusercontent.com/SWE-agent/SWE-agent/main/config/default.yaml)) | history processors |
| Agentless | fixed pipeline | generates a reproduction test, keeps patches that pass it and the regression tests ([arXiv 2407.01489](https://arxiv.org/html/2407.01489v2)) | none |
| Aider | the chat history stays in the session | `/test` and `--auto-test` feed a failing command's output back for a fix ([lint-test](https://aider.chat/docs/usage/lint-test.html)) | repository map + files in chat |
| Qwen Code | each session starts fresh; durable facts in `QWEN.md` via `save_memory` ([memory](https://qwenlm.github.io/qwen-code-docs/en/developers/tools/memory/)) | — | auto-compaction at 70 % of the window ([design](https://qwenlm.github.io/qwen-code-docs/en/design/auto-compaction-threshold-redesign/)) |
| OpenHands | conversation persists | — | condenser: keep first and last events, summarize the middle ([docs](https://docs.openhands.dev/sdk/arch/condenser)) |
| OpenCode | session persists | — | prunes old tool outputs before summarizing (third-party description, [Vaughan](https://codex.danielvaughan.com/2026/04/14/context-compaction-deep-dive-codex-cli-claude-code-opencode/)) |

On context: dropping old tool observations is as good as LLM summarization and halves cost in
SWE-agent, including with Qwen3-Coder ([The Complexity Trap, arXiv 2508.21433](https://arxiv.org/abs/2508.21433)).
For a slow local model a summary call is extra minutes; a host-written state block is free.

Proposal for Earendel (fits with the continuation fix the main session is doing now):

1. **Fresh repair context, not replayed history.** A repair job opens with: the original request,
   the brief, a host-written project note (files, how the program is run: the actor's last real-input
   command and the first lines of its output, the last review verdict, the delivered summary), the
   person's new message verbatim, and any new attachment. All of it is in the previous job's evidence
   and receipt; no model call. The note sits in `.earendel/notes.md` in the workspace, updated by
   the host at every finish, like `QWEN.md`/`AGENTS.md` memory.
2. **Reproduce first.** Before any edit, the host replays the last command on the person's file (or
   on the new attachment) and shows the output; the actor's first action must be a `run_command`
   with an `expect` value stating what the person says should appear ("il totale deve essere
   800,28 €", "Amazon Prime manca"). If the person gave no concrete symptom and the replay looks
   fine, the chat asks one question (what they saw, or the file) instead of starting a blind job.
3. **Prove the fix (fail to pass).** Finish on a repair job requires that the reproduce command now
   matches its `expect`, and that the previous job's checks still pass: the request's examples, the
   real-input run, the input variants (host-only, no model). This is Agentless's reproduction +
   regression rule.
4. **Review the change, not the project.** Reuse the previous review's requirement results for
   unchanged files (item 4) and add one claim: "the person's complaint is resolved", judged against
   the reproduce output.
5. **Keep it small for the model.** The repair opening is a few KB plus the files it reads; history
   from the first job is not sent, and the reviewer's old findings appear only when they concern the
   complaint.

Verification protocol (real interactions only): take five programs delivered by recent rounds that
are wrong in a known way (e.g. the subscriptions script that missed Amazon Prime and the interrupted
gym, the running-pace script that read `33:42` as 3342, the expenses app that wanted the header "chi
ha pagato"). Write a follow-up the way a person would, in different words each time, sometimes with
only "non funziona" plus the file. Count: right after one follow-up, after two, never; minutes per
follow-up; whether anything that worked before broke. None of these requests was used to tune a rule.

## Order of work

1. Item 2 (host notes as tool content): a few lines plus a test, no measurement needed to justify
   it, and it changes what the model sees on every later turn of a job.
2. Item 1 (reasoning budget): the largest measured waste. Measure on three requests.
3. Items 3–4 together with the main session's continuation work.
4. Items 5, 7, 8 (small, code only).
5. Items 9–11 need the GPU (probe) or a system setting (founder).

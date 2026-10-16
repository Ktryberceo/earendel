# Developer mode: tool-using coding loop (prototype, opt-in)

Status: **prototype, opt-in only.** The default developer path (`DeveloperJob.run`,
single-JSON plan actor), the app runtime and release packaging are unchanged.
Measured results are in [Measured U03 runs](#measured-u03-runs).

## Why

The 0.1.25 takeover evidence (ROADMAP card "Claude takeover — 0.1.25") shows that
the current actor makes the acceptance request (U03) build and run, but within 12
rounds neither local model gave the requested neural network a real role, and
Heavy lost 3 of 12 rounds to `model_output_too_large`. Both failures come from the
shape of the actor protocol:

- **One generation = one whole-project JSON object.** Each round must re-emit every
  changed file inside a JSON string (escaped quotes and newlines), plus checks,
  `finish` and `summary`. One runaway generation costs a whole round and leaves
  nothing usable, because a truncated JSON object cannot be parsed.
- **Feedback arrives only between rounds.** The model plans 300 lines of Rust
  blind, then sees the compiler output once. It cannot read a file again, try a
  small change, or check one hypothesis before committing to the next whole plan.
- **Context gets re-encoded every round.** The 27 KiB `CONTEXT_BYTES` budget
  carries the full source, the SDK API, the feedback and long directive prose each
  time. The prompt-tuning history (repair strategies, edit-overlap diagnostics,
  XOR schemas) works around protocol failures, not the coding problem.

The product priority is that Arc works like a real coding agent: write Rust,
Python and JS, run checks, look at real output, iterate. That is a tool loop.

## What the prototype does

`scripts/developer_tools.py` defines `ToolLoopJob`, a subclass of `DeveloperJob`
that replaces only `run()`, i.e. the actor protocol. Everything that decides
success is inherited unchanged: host-support preparation, mandatory checks,
the separate model static review (with its source fingerprint binding and the
bounded reconsideration rule), `package_app`, and `export_zip`.

The model talks to Ollama `/api/chat` with `tools`, and each assistant turn can
make up to 4 tool calls:

| Tool | Host implementation | Authority |
|------|---------------------|-----------|
| `list_files()` | `Workspace.list_files` | read-only; host support flagged `read_only` |
| `read_file(path)` | `Workspace.read_file`, bounded to 32 KiB | read-only |
| `write_file(path, content)` | `apply_plan_changes` with one `files` entry | same guarded writer as the plan actor: path validation, alias/collision checks, 128 KiB/file, host support immutable, rollback on failure |
| `apply_edit(path, old, new)` | `apply_plan_changes` with one `edits` entry; the **host** supplies `before_sha256` from the current file | same literal unique-match rule; no regex, no shell |
| `run_check(profile, path)` | `DeveloperJob.check` → `Workspace.run` | profile must be one of the existing `PROFILES` minus `sqlite_migrate`; the sandbox-exec policy is the only execution authority |
| `finish(summary)` | host runs the mandatory checks, then `DeveloperJob.review`, then packaging/export | a request for verification; not a success claim |

There is no shell tool, no command string, no environment and no absolute path
in any tool argument. The model can only reach execution through the same
closed check profiles as before, which keeps `developer_workspace.py` the only
place that decides what runs and how it is confined.

### Feedback

- `run_check` returns `ok`, `exit_code`, `timed_out`, a host `reason` when there
  is one, and for Rust the existing `rust_error_summary` (deduplicated compiler
  causes with locations). It also returns head and tail excerpts of stdout and
  stderr (3 KiB each). A test profile that ran zero tests is reported as failed
  (`no_tests_executed`), the same rule as the plan actor.
- `finish` returns either a failed mandatory check (with the same feedback), or
  the reviewer's concern, or success. When the reviewer rejects unchanged
  source a second time, the inherited `reconsideration` path sends the actor's
  disagreement to the reviewer once. After that, the tool result asks for a
  source change instead of ending the job.

### Context management

The conversation grows turn by turn, so the host keeps a sticky, cache-friendly
view under `TOOL_CONTEXT_BYTES` (64 KiB of message text, about 18–20k tokens,
leaving room for 8192 output tokens within `num_ctx` 32768):

1. The system prompt and the first user message (request, runtime, SDK API,
   example, current file list) never change, so Ollama can reuse the prompt
   prefix across turns.
2. When the view exceeds the budget, the oldest exchanges are **elided** until it
   drops below 60% of the budget. In an elided exchange, file contents and tool
   results become one-line stubs ("re-read the file for its current content").
   Elision is sticky: an elided exchange stays elided, so the prefix stays stable
   for many turns instead of shifting every turn.
3. If elided exchanges alone still exceed the budget, the oldest are dropped and
   one note records how many steps were omitted.

The model always has the authoritative workspace through `read_file`. That is
the main difference from the plan actor, where whatever is not in the context
does not exist for the model.

### Output bounds

Each turn sets `num_predict` 8192. A turn that ends with `done_reason: length` is
reported to the model as truncated ("write smaller files or use apply_edit"),
and any tool call it contains is not executed. The transport keeps the existing
2 MiB stream and 1 MiB content/thinking limits. Unlike a truncated JSON plan, a
truncated turn costs one small step, not a whole round.

### Limits

Same deadline as the plan actor (`contract.limit_s` capped at 3600 s), 900 s per
model call, and at most 80 turns. `think: false`, `temperature: 0` and
`num_ctx: 32768` are unchanged, so the comparison changes one variable: the
actor protocol.

## Comparison

| | Single-JSON plan actor (default) | Tool loop (prototype) |
|---|---|---|
| Unit of work | whole-project JSON plan per round | one tool call |
| Max units | 12 rounds | 80 turns × ≤4 calls |
| Feedback | after each whole plan | after every call |
| Re-reading source | only what fits in the 27 KiB context | `read_file` any time |
| Runaway output | loses a round (`model_output_too_large`) | loses one turn; truncation reported |
| Edits | literal edits with model-supplied hash | literal edits, host supplies the hash |
| Grammar | strict JSON schema via `format` | Ollama tool schema (model's native tool template) |
| Prompt | ~4 KB instruction + many stateful directives | one fixed system prompt; state lives in the conversation |
| Execution authority | `Workspace.run` profiles | the same `Workspace.run` profiles |
| Completion | mandatory checks + static review + package/export | identical (inherited) |
| Prompt cache | context re-encoded each round | stable prefix, sticky elision |

What the tool loop does not fix by itself:

- **Model capability.** Designing a meaningful neural network is a reasoning
  problem. More feedback helps only if the model uses it.
- **Grammar safety.** The plan actor constrains output with a JSON schema. Tool
  arguments rely on the model's own tool template, so the host validates every
  argument and rejects unknown fields and wrong types with a result the model can
  read.
- **Turn overhead.** Each turn pays prompt evaluation for its new tokens. On
  Medium (~8 tok/s generation) many short turns can cost more wall time than a
  few long plans. The measurements below quantify this.

## Prompt

The system prompt (`TOOL_INSTRUCTION`) is generic and contains nothing specific
to U03. It follows the Anthropic prompting guide: XML sections (`<role>`,
`<workspace>`, `<tools>`, `<how_to_work>`, `<quality>`, `<finishing>`), the reason
behind each rule, and explicit actions without capitalized imperatives. The rule
about named techniques ("every capability, algorithm or technique the request
names must be implemented for real and drive the program's actual output") is the
same general rule the reviewer and the plan actor already apply.

## Opt-in

- Library: construct `ToolLoopJob` instead of `DeveloperJob`.
- Evaluation: `python3 tests/developer_evaluation.py --case U03 --model … --actor tools --output …`.

`developer_runtime.py` and `scripts/build-mac-app.sh` are not touched, and the new
module is not in the bundle list. Wiring the app to the tool loop changes the
default path. That is a separate decision, made only after these results.

## Measured U03 runs

2026-10-16, M2 Max 64 GB, Ollama 0.40.5, sources at commit `64a8cf46` (the hash
manifest in each `evidence.json` matches). One run per model, the same prompt and
settings, `developer_evaluation.py --case U03 --actor tools`. Evidence:
`output/ear-104/tool-loop/u03-{heavy,medium}-20261016/` (`evidence.json`,
`transcript.json`, `turn-N.json`, `review-N.json`, final `project/main.rs`).
The plan-actor rows come from the ROADMAP card "Claude takeover — 0.1.25".

| Run | Result | Wall time | Units | First passing build / tests | Static review | Neural network |
|---|---|---|---|---|---|---|
| **Heavy, tool loop** (`qwen3.6:35b-coding`) | `ok:true` | **532 s** (model 436 s) | 21 turns, 3 finish | turn 4 / turn 9 | rejected twice (update throttling, stale count on `None`), then accepted after one reconsideration | **absent**: no network in the source |
| **Medium, tool loop** (`qwen3.8:27b-q4_K_M`) | `ok:true` | **852 s** (model 734 s) | 12 turns, 1 finish | turn 3 / turn 10 | accepted on the first finish | **decorative**: 3→8→1 MLP with fixed pseudo-random, untrained weights. Its output only weights which bucket is "dominant"; the displayed color count does not depend on it (every present bucket has a score > 0) |
| Heavy, plan actor | `correction_limit` | 1096 s | 12 rounds (3 lost to `model_output_too_large`) | round 9 | rejected | used as a hash |
| Medium, plan actor (run 2 / run 3) | `ok:true` / `correction_limit` | 482 s / 3505 s | 12 rounds | — | accepted / rejected | absent / sham |

Both tool-loop runs built and tested the app (rustc build, unit tests: Heavy 14,
Medium 6) and packaged `Progetto.app` and `progetto.zip`. Neither harness run
launches the app or saves to the Desktop; those stay unobserved, as before.

### What the tool loop fixed

- **No protocol losses.** 0 failed turns, 0 `model_output_too_large`, 0 rejected
  writes or edits (Heavy 21 calls, Medium 12). The largest single output was
  3593 tokens (one 10 KB `main.rs`).
- **Real feedback in small steps.** Both models wrote one complete file, ran
  `rust_build` then `rust_test`, read the actual failures, and fixed them with 1–2
  line `apply_edit` calls (Medium fixed a `;`/`,` array typo and then a wrong
  expected average from integer division; Heavy fixed a test loop and an off-by-one
  tick count). This is the coding-agent behavior the product needs.
- **Cheap turns.** With the stable prefix, most Heavy turns took 1–25 s and most
  Medium turns 6–45 s. Medium's one long turn was writing the whole file (539 s at
  ~7 tok/s). Each elision batch costs one cache miss (Heavy turns 13 and 18:
  21–23 s).
- **Faster to a verified build.** Heavy reached `ok:true` in half the plan actor's
  time, where the plan actor failed outright.

### What it did not fix

- **The named technique.** Heavy dropped the neural network in its first planning
  message ("capture, count unique colors, display") and never mentioned it again.
  Medium built a network but gave it no meaningful role: untrained random weights,
  and an output that cannot change the count. Neither result meets the request,
  even though the prompt says every named technique must drive the actual output.
- **The gate.** The static reviewer (same model, `think: false`) accepted both. On
  Heavy it never mentioned the missing network, raised two unrelated concerns,
  and accepted after the actor disagreed. On Medium it described the sham network
  as "a feed-forward neural network to weight pixel buckets". So `ok:true` here
  means the app builds, its tests pass and the reviewer accepted it, **not** that
  the request was met. In the earlier plan-actor runs the reviewer did reject
  sham networks, so this gate is unreliable, not uniformly lenient.

### Conclusion and next steps (not done; need a decision)

The tool loop solves the protocol problem it targets: no lost rounds, no blind
whole-file rewrites, real compiler and test output after each step, and roughly
2× faster on Heavy. It does not solve requirement fidelity, which is now the
binding constraint, and the static reviewer cannot be relied on to catch it. Generic
next steps, none specific to U03:

1. **Pinned requirements.** First turn: the actor calls a `record_requirements`
   tool that lists every explicit requirement of the request. The host pins the
   list in the stable prefix, `finish` must map each item to code, and the
   reviewer judges item by item.
2. **Reviewer strength.** Run the reviewer with thinking enabled (or always on
   Heavy), and do not let a reconsideration flip the verdict unless every pinned
   requirement has a cited implementation.
3. **Broader evaluation** before any wiring: U03 again, U01 (snake), one Python and
   one Node case, all with the tool loop, and compare against the plan actor on the
   same cases.
4. **Wiring into the app** (`developer_runtime.py`, bundle list in
   `scripts/build-mac-app.sh`) changes the default path and release packaging. It
   has not been started and needs the founder's decision.

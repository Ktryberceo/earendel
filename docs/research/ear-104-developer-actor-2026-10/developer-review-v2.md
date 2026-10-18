# Developer mode: requirement-tracing static reviewer (v2, opt-in)

Status: **opt-in prototype** (`scripts/developer_review_v2.py`). The default reviewer
(`developer_review.py`) and every path that uses it are unchanged. Opt in with
`developer_evaluation.py --review v2 [--review-model M] [--review-thinking on|off]`
or `with_review_v2(JobClass)` in code. In the app, see "App setting" below.

## Why

The actor comparison (`developer-agent-comparison.md`) showed that Earendel's static
reviewer was the binding constraint. It rejected most correct programs with claims
that the executed tests contradict, could not review sources over its 27 KiB
context, and still missed real defects (swatches painted over, `>=` tests where the
request states exact counts, a neural network that does not drive the result).

## Design

Each step is a separate local-model call with a focused instruction (XML sections,
the reason for each rule, nothing specific to any test case):

1. **Extract** (request only, no code, no thinking): the atomic requirements with
   their exact expected outcomes. Rules: one requirement per clause; one per
   requested test case, keeping exact numbers; and for "X used to compute Y", one
   requirement that X exists and a separate one that Y is produced by X.
2. **Trace** (code, thinking on): for that fixed list, what the code actually does
   (expected next to actual), a status (met, partial, not_met) and an exact quote;
   plus concrete defects with quotes.
3. **Difference search** (one short call per approved requirement, no thinking):
   "another reviewer believes this is implemented exactly; find any difference".
   It names the usual misses: other numbers, weaker test conditions, other elements
   updated, later drawing covering earlier drawing, components that do not produce
   the result, results never used.
4. **Judge** (one call, thinking on): every candidate problem from steps 2–3 at
   once. For each it decides whether the problem is *real* (the source shows it) and
   *material* (it changes a number, rule, test condition or visible output the
   request asks for, or whether a requested component produces the result).
   Formatting, style and efficiency are not material.

The host, not the model, makes the decision:
- quotes are checked literally (whitespace-insensitive, at least 8 characters);
  defects with invented quotes never reach the judge;
- the verdict is "deliver" only if no candidate the judge holds real and material
  survives; an unjudged candidate blocks delivery;
- executed host checks (build and test output tails) are part of every input as
  facts;
- the verdict is cached per source fingerprint, so finishing again without a source
  change gets the same answer;
- the actor receives the verified problems, with near-duplicates grouped.

Bounds, learned from real failures during development:
- Qwen's thinking can run without end. A thinking call is cut off after 300 s, or at
  its output cap, and repeated once without thinking.
- A JSON schema does not bound string length, so every call has an output-token cap
  (`num_predict`). A check without a usable answer is inconclusive: an approval
  stays unchallenged, and a rejection stays unconfirmed (blocks delivery).
- The source budget is 64 KiB, so the 600-line programs that broke v1 fit.

## Benchmark

`tests/review_evaluation.py` with `tests/review-benchmark/labels.json`: 18 final
sources from earlier measured runs. Each label comes from my reading of the source
against the request (and for U05, my sandboxed rerun of tests and training): 11
accept, 6 reject, 1 borderline (scored separately). Each reviewer gets the same
request, source, host tool contract and executed checks.

### Heavy (`qwen3.6:35b-coding`) as reviewer

First run labelled `3de866ab` (the two items that errored were re-run on `ced8e2ed`). Correction
found later: that run started at 16:00, an hour before the commit, and most of its items ran
on an uncommitted state in which the extract step **thought**; the committed code extracts
without thinking. The final run on the committed code (`76ad6a27`) is in the next subsection.

| Reviewer | Correct (of 17) | False accept | False reject | Could not review | Time |
|---|---|---|---|---|---|
| v1 (current default) | 8 | 0 | 7 | 2 (context too large) | ~68 s per review |
| **v2** | **16** | **0** | **1** | 0 | ~470 s per review (U05 ~5 min, U04 ~8–13 min) |

- v1 false rejects: both correct Medium U04 programs and five correct U05 programs.
- v2 rejected all six defective programs for the right reasons, including the
  untrained network that does not drive the count (U03 Medium), the gray-painted
  swatches and `>=` tests (U04 Heavy), the missing learning-rate floor and extra
  neighbours (U04 OpenCode), and the per-sample learning-rate restart (U04 Goose).
- v2's one false reject (U05 OpenCode Medium) is a judge arithmetic error: it claimed
  that `(idx + 1) % 100 == 0` does not print at epochs 100, 200…; my rerun prints
  exactly those.
- The borderline item (a gradient test that re-derives the math instead of calling
  the implementation's backprop) was accepted by v2 and rejected by v1.

### Final run on the committed reviewer (`76ad6a27`, 2026-10-18)

`output/ear-104/review-benchmark/heavy-v2-final`, frozen code snapshot `cdff118d` (reviewer
module identical to `76ad6a27`), all 22 labels (21 scored, 1 borderline), Heavy reviewing,
thinking on for trace and judge. One item hit an engine panic (`cache: offset 7569 exceeds
7568 stored keys`) and was retried once, as decided beforehand; the retry is in the table.

| Reviewer | Correct (of 21) | False accept | False reject | Time |
|---|---|---|---|---|
| v2 `76ad6a27` | **17** | **2** | 2 | 10,791 s + retry (~8.5 min per review) |

- False accepts: U03 Medium (an untrained network whose output cannot change the count; the
  judge held that the network "weights" the buckets) and U04 tools-Heavy (the judge called
  the `>=` tests "real but immaterial", although the instruction names the condition a
  requested test asserts as material; the gray-painted swatches were not found this time).
- False rejects: U05 tools-Medium (mixed absolute/relative gradient tolerance read as not
  1e-5) and U05 Codex-Heavy (`LR = 1.0` hard-coded in `train.py` although
  `train_epoch(..., lr)` takes it): strict readings, not invented facts.
- **Run-to-run variance** (`heavy-v2-final-repeat`): the two false accepts reviewed again with
  identical code and input. U04 tools-Heavy was now **rejected** (the same source gets opposite
  verdicts); U03 Medium was **accepted again** (stable under the committed code; the first run,
  extract with thinking, rejected it).
- All four review-v2-run sources (including the false PASS `u04-plan-medium`) were judged
  correctly.

So the 16/17 with 0 false accepts does not hold for the committed reviewer: 17/21 with 2 false
accepts, and verdicts at temperature 0 on Heavy MLX are not reproducible.

### Medium (`qwen3.8:27b-q4_K_M`) as reviewer

Medium is too slow to be its own reviewer. With thinking, a single trace call ran
into the 300 s cap. Without thinking, v2 got both items it finished right (U03
Medium rejected in 362 s; U04 tools-Heavy rejected in 1308 s), but 6–22 minutes per
review on top of 20+ minutes of writing does not fit a job. I stopped the subset
there. Decision for the measurement below, and the recommendation: **the review
step uses Heavy whenever it is installed**, including for Medium's projects. Heavy's
row above already includes six Medium-written projects, all judged correctly.
`--review-model` makes this explicit; the default remains the job's own model.

## End-to-end with v2

Run 2026-10-17/18 with `--review v2 --review-model qwen3.6:35b-coding` (Heavy
reviews every job), sources in `output/ear-104/review-v2-runs/`. "Reviewer" is the
`developer_review_v2.py` commit recorded in each `evidence.json`: `ced8e2ed` is before
the two fixes found during these runs, `76ad6a27` is the final version. "My check" is
my reading of the final source against U04 points 2–5 or the U05 requirements, plus a
sandboxed rerun of every U05 project.

| Model | Loop | Case | Earendel result | Time | Reviewer | My check |
|---|---|---|---|---|---|---|
| Heavy | tool loop | U04 | **certified** (26 turns, 2 finishes; first finish rejected for a real neighbourhood defect, then fixed) | 1842 s | ced8e2ed; **re-check with 76ad6a27: still certified** | correct (strict tests; one test starts a real sampler) |
| Medium | tool loop | U04 | **certified** (7 turns, 1 finish) | 1261 s | ced8e2ed; **re-check with 76ad6a27: still certified** | correct (strict tests) |
| Medium | plan actor (current) | U04 | certified, a **false PASS** | 1546 s | ced8e2ed; **re-check with f999a722: rejected** | **wrong**: `for (idx, radius) in neighbors.iter().enumerate()` trains neurons 0–2, not the winner and its neighbours; win counts accumulate across samples |
| Heavy | Goose | U04 | not certified (3 passes) | 2487 s | ced8e2ed | correct final source: reviews 1–2 found real defects (sampler never started, `>=` tests) and Goose fixed them; review 3 was a **false reject** (it claimed a passing test fails) |
| Medium | Goose | U04 | not certified | 1347 s | 76ad6a27 (never reached) | actor failure: no file in passes 1–2, pass 3 does not compile |
| Heavy | tool loop | U05 | **certified** (16 turns, 1 finish) | 473 s | 76ad6a27 | borderline: works, but the gradient test re-derives the formula instead of calling the implementation's backprop, and `train.py` (2000 epochs, lr 0.5) reaches only 72% |
| Medium | tool loop | U05 | **certified** (10 turns, 2 finishes; first rejected on the gradient test, then fixed) | 1089 s | 76ad6a27 | correct (real gradient check, 97%) |
| Medium | plan actor (current) | U05 | not certified (`correction_limit`) | 2342 s | 76ad6a27 (never reached) | actor failure: tests written at the root, `missing_tests` in all 12 rounds; the host message does not say where tests go |
| Heavy | Goose | U05 | not certified: **engine failure** (`local_model_failed`) | 3533 s | 76ad6a27 | correct final source (7 tests, full gradient check, accuracy ≥ 90%) |
| Medium | Goose | U05 | not certified (`developer_deadline`, 2 passes) | 3572 s | 76ad6a27 | real defect, correctly rejected: `make_dataset(margin=0.10)` drops points near the circle, which makes the 90% test easier; pass 2 was killed at its time limit, no time for pass 3. Largest prompt 6,102 tokens, no panic |

**False PASS (question 1).** Medium, current plan actor, U04
(`review-v2-runs/u04-plan-medium`), reviewed by Heavy with reviewer v2 `ced8e2ed`.
The cause was not the model's judgment: Ollama's format grammar enforces
`maxLength` by cutting the string. Every difference the search found was cut at
exactly 600 characters, just before its decisive sentence (search 12 read "...BUT
the critical difference is in the `train` function's loop. " and stopped). The judge
then dismissed the cut claims as incomplete. Fix `f999a722`: more room, decisive
fact first. The review-only re-check on the unchanged source rejects it (cumulative
counts).

**Tool-loop certifications under the corrected reviewer (question 2).** The review
runs on its own: `tests/review_evaluation.py` reviews a saved final source with the
same request, host contract and executed checks, without regenerating anything. Both
sources were added to the benchmark labels and re-reviewed with `76ad6a27`
(`output/ear-104/review-benchmark/recheck-v2c`): Heavy U04 accepted (498 s), Medium
U04 accepted (452 s). Both stay certified, and my reading of both sources agrees.

**Second fix found here, `76ad6a27`.** Goose Heavy U04's correct final source was
rejected because the judge claimed a test "would fail" that the host had just run
and seen pass. Claims or judge explanations that name a passed test with failure
wording are now discarded by the host, not left to the model.

### Engine failure (stop condition)

During Heavy U05 with Goose, Ollama's MLX runner (Heavy, `qwen3.6:35b-coding`)
panicked four times. Exact text is in
`output/ear-104/review-v2-runs/engine-failure-20261018.txt`:

- 00:01:45, 00:11:41, 00:16:21: `panic: mlx: [METAL] Command buffer execution failed:
  Impacting Interactivity (0000000e:kIOGPUCommandBufferCallbackErrorImpactingInteractivity).
  at .../mlx-c-src/mlx/c/transforms.cpp:73`. Each came while processing a Goose
  `/v1/chat/completions` prompt of **83,506 tokens**, far beyond the server's
  `OLLAMA_CONTEXT_LENGTH` of 32768; macOS killed the long GPU job.
- 00:34:48: `panic: cache: offset 7049 exceeds 7048 stored keys`, during Earendel's
  own reviewer `/api/chat` call (6.5k-token prompt with prefix-cache hit). The job
  ended `local_model_failed`.

Ollama now reports 0.40.6; the measurements started on 0.40.5 (an update probably
happened when the app was restarted mid-run). Ollama was not restarted by me. The
founder chose to close here (2026-10-18).

## Conclusions

1. **The tool loop plus reviewer v2 works on both models.** Every tool-loop run
   reached certification on its own: Heavy U04, Medium U04, Medium U05 correct, and
   Heavy U05 working with weak tests. Two of the four certifications came after a
   real defect was rejected and fixed. Medium no longer depends on the plan actor.
2. **Reviewer v2 is far more accurate than v1 but not sufficient alone.** Final benchmark
   on the committed code: 17/21 correct with **2 false accepts** (v1: 8/17), and the same
   source can get opposite verdicts on a repeat. End to end it produced one false PASS
   (since fixed) and one false reject (since fixed). Its cost is real: about 5–13 minutes
   per review on Heavy. A static review cannot be the certification: real-world verifiers
   (bench L3, M1.2) must be, with the review as an extra filter. Candidate improvements to
   measure, not yet made: extract with thinking again (the configuration of the 16/17 run),
   and two independent judges that must agree to accept.
3. **Use Heavy as the reviewer.** Medium reviewing itself is too slow (6–22 min per
   review).
4. **Agents with unbounded context are an engine risk.** Goose's context grew to 83k
   tokens and crashed the MLX runner. Earendel's own tool loop keeps its context
   under 64 KiB and never hit this.
5. **Cheap fixes for the actors (done after these runs):** the plan actor's
   `missing_tests` feedback now says where the host looks for tests, and external
   agents are told a 32k context (`GOOSE_CONTEXT_LIMIT`, OpenCode `limit.context`,
   Codex `model_context_window`) while the model proxy refuses inference bodies over
   128 KiB (`413 context_size`).

## App setting

The app menu has **"Sviluppo sperimentale: strumenti e revisione v2"** (off by
default). It writes `developer-settings.json` (`{"engine": "tools"}`) in
`~/Library/Application Support/Earendel`; `developer_settings.py` reads it once per
project request, and anything else (missing, damaged, unknown) is the current engine.
When on, `developer_runtime.developer_job_class` builds
`with_review_v2(ToolLoopJob, model=Heavy if installed else None)`: the tool loop
actor, reviewer v2 with Heavy as reviewer, and every host check, packaging and
receipt of `DeveloperJob` unchanged. Migrations and read-only verification always
use the current engine (the tool loop does not support them). External agents are
not wired into the app.

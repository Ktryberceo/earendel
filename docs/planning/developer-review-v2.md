# Developer mode: requirement-tracing static reviewer (v2, opt-in)

Status: **opt-in prototype** (`scripts/developer_review_v2.py`). The default reviewer
(`developer_review.py`) and every path that uses it are unchanged. Opt in with
`developer_evaluation.py --review v2 [--review-model M] [--review-thinking on|off]`
or `with_review_v2(JobClass)` in code.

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

E2E_RESULTS

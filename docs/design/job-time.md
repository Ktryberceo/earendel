# Where a developer job's time goes (2026-11-02)

Measured from the eight developer jobs run on 2026-11-02 (one started 23:26 on 11-01 and ended
11-02) on the development Mac (M2 Max, 64 GB). Actor: Heavy `qwen3.6:35b-coding` GGUF, one job
with cloud Haiku 5.5. Reviewer: Heavy in every job. No inference was run for this note; every
number comes from files the jobs left:

- the job journal, `Projects/<chat>/<project>/.earendel/journal/<job>.jsonl` (wall time, each
  tool call's intent and result, every command's start and end);
- the job evidence, `Projects/<chat>/.earendel-jobs/<project-hash>-evidence.json`, `history`:
  `metrics` per model call (`elapsed_ms`, `eval_count`, `thinkingbytes`, `thinking_fallback`)
  for the brief, the contract, every actor turn, the acceptance spec and each review step;
- `RuntimeDiagnostics/events.jsonl` (route time).

The scripts are in the session's scratchpad. They can be rerun: they read the two files above,
match them by `request_sha256` and subtract.

## Per job

`prep` = job start to the first tool call (brief, contract). `loop` = actor rounds and their tools.
`finish` = the finish calls (finish checks, acceptance spec, checker, contract asked again,
review). `lost` = time inside a segment that no recorded model call accounts for. It sits where an
attempt was thrown away (see below).

| Job (start, UTC) | Actor | Wall | Prep (brief, contract) | Loop (turns / model, tools) | Finish (acceptance spec, review) | Lost | Thrown-away attempts |
|---|---|---|---|---|---|---|---|
| 11-01 23:26 c33e | Heavy | 1740 s | 127 (48, 36) | 645 (33 / 624, 23) | 968 (72, 489 in 2 reviews) | 43 + 407 | trace timed out at 300 s in review 2 |
| 10:15 a11e | Heavy | 647 s | 148 (16, failed) | 197 (27 / 191, 5) | 302 (30, 102) | **132 + 170** | contract to cap; judge to cap |
| 12:53 c914 | Heavy | 635 s | 18 (13, 3) | 84 (18 / 83, 2) | 533 (3, 171 in 2 reviews) | 2 + **360** | trace to cap in **both** reviews |
| 13:07 3d30 | Heavy | 813 s | 37 (15, 7) | 450 (43 / 447, 3) | 326 (21, 291) | 15 + 13 | none |
| 14:50 e012 | Heavy | 565 s | 113 (12, failed) | 53 (14 / 52, 1) | 398 (30, 33) | **102 + 336** | contract to cap twice; trace to cap |
| 16:09 decc | Heavy | 162 s | 28 (10, 5) | 93 (22 / 91, 2) | 41 (11, 27) | 13 + 3 | none |
| 17:45 c958 | Heavy | 545 s | 16 (7, 5) | 288 (34 / 285, 3) | 241 (2, 235) | 4 + 3 | none |
| 20:58 77d3 | Haiku 5.5 | 538 s | 20 (–, 9) | 16 (5 / 17, 2) | 501 (37, **450**) | 11 + 15 | none |

Totals over the eight jobs: wall 5645 s. Actor turns 1790 s (32 %). Review 1798 s (32 %).
**Lost to thrown-away attempts ≈ 1630 s (29 %).** Acceptance spec 206 s (4 %). Brief and contract
≈ 190 s. All commands, checks, probes and tests together: **39 s (0.7 %)**.

The route (chat classifier) took 5.4 s and 13 s in the two jobs whose events were read.

### Inside the review (Heavy)

| Step | Calls | Time (min–max) | Notes |
|---|---|---|---|
| extract (no thinking) | 10 | 3–22 s | ≤ 366 tokens |
| trace, thinking finished | 6 | 13–133 s | 825–4630 tokens, ≤ 14 671 thinking bytes |
| trace, thinking ran out → no thinking | 4 | 6–18 s for the fallback | the attempt before it was lost (see below) |
| search, one per requirement (no thinking) | 60 | 1–49 s, total 10–124 s per review | ≤ 599 tokens; 49 s = 5182 prompt tokens re-read (cache miss) |
| judge, thinking finished | 7 | 61–239 s | 2990–5666 tokens, ≤ 19 492 thinking bytes |

In delivered jobs the judge kept none of the 26 claims it saw ("not real" or "immaterial"). In the
two refused reviews (c33e twice, c914 once) it confirmed 1–4 real problems. So the judge can change
the outcome, and it stays.

## Where the time went to waste

1. **Thinking that ran to the output cap and was thrown away (largest).** A thinking review step
   gets `num_predict` = step cap + 2000 (trace 11 000, judge 8000 tokens) and 300 s. Four of ten
   traces and one of eight judges ran into that. Their answer was discarded and asked again
   without thinking, so the job paid for both calls. The fallback's metrics showed only the
   second call, so this time appeared nowhere: 170–360 s per affected job.
2. **The contract ran to the 8000-token cap.** The contract shares the `acceptance` step's cap
   with the acceptance spec. Every contract that finished was ≤ 561 tokens, and three of nine ran
   to 8000 (≈ 100–130 s each, then `review_output_limit`). Job e012 paid twice: before the code,
   and again at finish (the re-ask added in final27).
3. **The same step ran out again in the next review.** c914 ran out on the trace in both reviews,
   about three minutes each time. Both answers came from the fallback.
4. **Local review behind a cloud actor.** In the Haiku job, the actor's whole loop took 16 s and the
   local Heavy review took 450 s (84 % of the job). The judge alone took 239 s at 15 tokens/s
   (slower than usual; prompt read at 160 tokens/s).
5. Not a waste: checks and commands are 0.7 % of the time, and the checks are not rerun unchanged.
   Measured, they cost nothing worth cutting.

## Cuts made (branch `claude/job-speed-cde026`)

All keep the verification as it was. Every check, the acceptance spec, the checker and every
review step still run. The fallback answers come from the same calls that already produced them.

| Cut | Where | Expected saving, replayed on 11-02 |
|---|---|---|
| A thinking attempt carries a **thinking budget of 24 000 bytes**. The stream stops when thinking passes it before any answer, and the step is asked without thinking as before (`review_thinking_budget`). The largest thinking that finished was 19 492 bytes. | `developer_review_v2.rs` (`THINK_BUDGET_BYTES`, `ChatCall.think_budget`), `jobs_bridge.rs` | A runaway stops at ≈ 4300 tokens instead of 8000/11 000: ≈ 80–140 s per runaway trace or judge (a11e, c33e, c914, e012) |
| The **contract has its own cap, 2500 tokens** (4.5 × the largest measured). The acceptance spec and the checker's judge keep 8000. | `OUTPUT_TOKENS["contract"]`, `tool_loop.rs` `CheckerGenerator.step` | ≈ 70–90 s per runaway contract (a11e once, e012 twice) |
| **A step whose thinking ran out is asked without thinking for the rest of the job.** | `ReviewOptions.no_thinking`, `runaway_steps`, `State.review_no_thinking` | The whole second runaway: ≈ 180 s in c914 |
| **The lost time is recorded:** `thinking_lost_ms` on a fallback's metrics, `elapsed_s` on a failed contract. | same | The next measurement sees it |

Replayed on these eight jobs: ≈ 900 s less, about 16 % of the total wall time. The four affected
jobs each finish 2–5 minutes sooner. The other four jobs do not change. This is arithmetic on
recorded token counts, not a measurement. It assumes that the runaways were thinking (the budget
fires only while no answer has started) and that the rate stays at ≈ 40–60 tokens/s.

Risk: a thinking run between 24 000 bytes and the cap that would have finished is now cut off, and
its answer comes from the no-thinking fallback. On 11-02 no thinking that finished came within 20 %
of the budget.

## Not done, larger, needing a measurement or a decision

- **Review of a cloud job on the cloud model.** It would remove ≈ 7 of the Haiku job's 9 minutes.
  It spends money and sends the source to the provider for a second purpose, so it is the founder's
  call (cloud budget).
- **Trace without thinking by default.** Four of ten traces ran out of thinking anyway. The four
  fallback traces covered every requirement. Before deciding, compare verdicts on recorded sources,
  thinking against no thinking, for the same requirements.
- **The difference searches flag more than the judge confirms.** In c958, 7 of 7 searches said
  "difference" and the judge dropped all 7. That costs 60–140 s of judge thinking per review. A
  better search prompt shrinks the judge's work without removing the judge.
- **Search cache misses.** One search re-read 5182 prompt tokens (49 s for 178 tokens). The search
  prompts share the source prefix, so the engine's slot handling during a review is worth checking.

## Live job 2026-11-03: 47 minutes for a CSV-to-JSON converter

`progetto-317b11de5219`, Heavy, final27v build, Heavy under memory pressure (≈ 29 tokens/s against
≈ 43 at the start). Wall 2818 s (01:41:07–02:28:05 UTC).

| Segment | Time | What happened |
|---|---|---|
| route, brief, contract | 93 s | 40 s waiting for memory, brief, contract 11 s |
| first build (rounds 1–28) | 220 s | main.py, tests, samples, unittest green, `python_check` green |
| finish (rounds 28–29) → checker | 48 s | acceptance spec 24 s; `not_matched`, prova 1 (see below), block 1 of 2 |
| rounds 30–53 | 900 s | Arc rewrites separator sniffing on a phantom bug; 4 turns lost to the thinking budget |
| second finish → checker | 4 s | the same `not_matched`, block 2 of 2 |
| rounds 55–71 | 970 s | more sniffing rewrites; 2 turns lost to the thinking budget; one turn re-read 37 217 prompt tokens (71 s) |
| third finish → review | 277 s | checker no longer blocks; review v2 refuses a real defect the rework introduced (test indentation) |
| rounds 73–79, fourth finish → review | 300 s | tests fixed; review passes; delivered with reservations (`not_matched`) |

Actor turns: 1473 s in 80 turns. Six turns stopped at the 16 KB thinking budget, ≈ 130–160 s each
(≈ 840 s), and none of that time was recorded. Commands: 162, under 3 s in all: 89 are the checker's
runs and listings at four finishes, 30 the host's runs after each edit, 39 Arc's one-line probes.
No arc-tool-parity tool was used. There was no polling and no repeated check on unchanged code.

**Cause.** The program was correct after 6 minutes. The checker's judge answered prova 1 with a
quote of the output that had one `"` missing (`"Luigi,` for `"Luigi",`). `judged_answers` accepted
a match only with a verbatim quote, so it became `not_matched`. That blocked delivery twice, and Arc
read `"Luigi,` as a comma bug. The contract's third check ran the converter on
`test_csv_to_json.py` (from «aggiungi un test»), which could only print "file non trovato". Its
verdict was not recorded.

**Cuts** (branch `ai/job-checker-phantom`). No check, spec, checker run or review step is removed.
- A quote counts when its words and numbers, in order and on word boundaries, appear in the output.
  A match the judge cannot quote at all becomes `not_judged`: not blocking, and the delivery stays
  reserved.
- A contract check whose argument is a test source the check does not give is dropped.
- The checker's history row keeps all problems. A thinking-budget turn records `elapsed_s`.

**Expected.** If prova 1 was the only blocking problem, the first finish (at 6 min) passes the
checker, and the job ends after one review: ≈ 8–11 min instead of 47. Prova 2's verdict is not
recorded (its output was only the stdout line, because the contract names one output file). If the
judge refused it, the job still blocks once, on a real or arguable mismatch, now with every problem
in the history. Not measured live.

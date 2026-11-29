# Developer mode: actor comparison on U04/U05 (own loops and open-source agents)

Status: **measurement, opt-in prototypes only.** The default developer path, the app
runtime, release packaging and installed models are unchanged. Founder goal: both Arc
Medium (`qwen3.8:27b-q4_K_M`) and Arc Heavy (`qwen3.6:35b-coding`) write working code,
including complex code such as a neural network. The two models are reported
separately.

## Cases

- **U04** (main case, founder-approved revision of U03): a Rust desktop app with a
  16-neuron Kohonen map that learns screen colors and shows perceived colors with an
  RGB counter. Requirements 1–6 are in `tests/developer_evaluation.py`.
- **U05** (second case, a different runtime, chosen to test generalization): a
  stdlib-only Python MLP (2-8-1, tanh/sigmoid) with hand-written backprop, trained on
  generated data, with unittest gradient checking (1e-5) and ≥90% accuracy.
- **S01**: a trivial Rust smoke case, used only to prove each agent's wiring.

Neither case's content appears in any system prompt, tool description or host
instruction; it reaches the model only as the user's request.

## Method

- One run per actor × model × case, run one at a time through a queue (no
  parallel inference), Ollama 0.40.5 with server context 32768, M2 Max 64 GB.
- Every run ends with Earendel's own host steps: mandatory sandboxed build and tests,
  the separate model static review, packaging and export.
- **A passing review is not the verdict.** I read each final source against U04
  points 2–5 and the U05 requirements, and reran U05 projects myself in the sandbox
  (tests plus the training script).

## Candidates (verified 2026-10-16/17 from the official repositories)

| Candidate | License | Version run | Runtime and size | How it was assessed |
|---|---|---|---|---|
| OpenCode (`anomalyco/opencode`, was `sst/opencode`) | MIT | v1.18.34 (2026-09-30), sha256 `8522b70f…31d1b` | Bun single binary, 138 MB, Developer ID signed with hardened runtime | run |
| Goose (`aaif-goose/goose`, was `block/goose`) | Apache-2.0 | v1.52.0 (2026-09-23), sha256 `10f7aca0…9ae7` | Rust single binary, 257 MB, ad-hoc signed | run |
| Codex CLI (`openai/codex`) | Apache-2.0 | 0.147.0, already installed on this Mac (no download) | Rust binary, 210 MB (262 MB with bundled tools), Developer ID signed with hardened runtime | run |
| Qwen Code (`QwenLM/qwen-code`) | Apache-2.0 | v0.25.2 | needs Node.js 22+ (the bundle would have to ship Node) | documentation only (not approved for download) |
| Aider (`Aider-AI/aider`) | Apache-2.0 | v0.86.0 (2025-08-09, no release since) | Python/pip; text edit formats rather than tool calls | documentation only |
| OpenHands (`OpenHands/OpenHands`) | MIT | v1.27.1 | Node 24 + uv, or Docker sandboxes; now an orchestration "canvas" that can drive OpenCode/Codex | documentation only; not embeddable in a signed bundle without Docker |

License files are kept next to the downloaded binaries. Downloads came from GitHub
releases and were checked against the published sha256 digest.

## How an external agent runs in Earendel (prototype)

`scripts/developer_agents.py`, `ExternalAgentJob` (opt-in:
`developer_evaluation.py --actor opencode|goose|codex --agent-binary PATH`).

1. The agent runs headless (`opencode run`, `goose run`, `codex exec`) in its own
   scratch directory, seeded with the prepared read-only SDK file. Its prompt holds
   the user's request plus the generic host contract: runtime rules, the exact build
   and test commands the host will use, the SDK API, and quality rules.
2. **Confinement.** An outer `sandbox-exec` profile applies to the agent and every
   command it runs:
   - writes only to the scratch directory and a private agent home;
   - no file contents or listings under the user's home, `/Volumes` or other temp
     directories, except toolchains and the agent binary;
   - no unix sockets, no LaunchServices, AppleEvents or pasteboard access, no
     `open`/`osascript`;
   - network only to a loopback **model proxy**.

   The agents' own approval prompts are off. The user approved this on 2026-10-17,
   after the profile was hardened following an automated security review.
3. **The model proxy** admits only inference and read-only metadata for the pinned
   model (no pull, create or delete). It also enforces the host's **thinking-off**
   policy, matching Earendel's own actors.
4. Afterwards only text sources are imported through the guarded writer. A changed
   SDK file is never imported. Then Earendel certifies the result as usual:
   mandatory sandboxed build and tests, static review, packaging, export. A failed
   certification starts another agent pass with the real host result, up to 3 passes.

Tested by `tests/test_developer_agents.py` with a fake agent script under the real
sandbox: escape writes, `~/.ssh`, the internet, a Docker socket and `open` are
denied, rustc still builds, and the proxy refuses delete, pull, create and other
models.

### Finding: thinking must be off

Ollama's OpenAI-compatible routes ignore `think: false`, and by default Qwen thinks at
length. Heavy did not answer "write a Rust sum function" within 10 minutes. With
`reasoning_effort: "none"` it answered in 17 s with 29 tokens; on `/v1/responses`,
`reasoning.effort: "none"` gave 0 reasoning tokens. OpenCode on Heavy U04 with
thinking on used its full hour and never got a passing build. The thinking-on run is
kept as `u04-opencode-heavy-thinkdefault-20261016`. Every other agent run below uses
the proxy-enforced thinking-off policy.

## Results: Heavy (`qwen3.6:35b-coding`)

"Source verdict" is my reading of the final source (and for U05 my own sandboxed
rerun of the tests and the training script), not the reviewer's.

| Actor | U04 outcome | U04 source verdict (points 2–5) | U05 outcome | U05 source verdict |
|---|---|---|---|---|
| Plan actor (current) | FAIL `correction_limit`, 1721 s; 6/12 rounds `model_output_too_large`, never built | — | FAIL `correction_limit`, 755 s; no tests produced | — |
| Tool loop (own prototype) | build+tests pass at turn 14, 366 s; job stopped because the reviewer's 27 KiB context could not hold the 613-line source | 2 ✓ 3 ✓ **4 ✗** (swatches painted over in gray) 5 ✓; tests weakened to `>=` | **PASS** 146 s | correct, 96% validation; gradient test re-derives the math instead of calling the implementation's backprop |
| OpenCode | build+tests pass in pass 1 (2484 s); reviewer rejected 3× → `agent_pass_limit` | 2 partial (up to 8 grid neighbours, no learning-rate floor) 3 ✓ **4 ✗** (swatches painted over in white) 5 ✓; tests weakened | tests pass in pass 1 (611 s); reviewer rejected on **false** claims | **correct**: full-parameter gradient check of the real backprop, 96.5% |
| Goose | build+tests pass in pass 1 (996 s); reviewer rejected 3× | 2 partial (learning rate decays within each sample and restarts) 3 ✓ 4 ✓ 5 ✓; tests weakened | tests pass in pass 1 (941 s); reviewer rejected on a **false** claim | **correct**: 7 tests incl. 2 gradient checks of `backward`, 98% |
| Codex | build+tests pass in pass 1 (1004 s); reviewer rejected 3× (one claim **false**) | 2 partial (updates the two nearest neurons in color space, not map neighbours) 3 ✓ 4 partial (hex code instead of explicit R, G, B) 5 ✓; tests weakened; left helper scripts in the project | tests pass in pass 1 (912 s); reviewer rejected on a **false** claim | **correct**: every-parameter gradient check of `_backward`, loss 0.71 → 0.08 |

## Results: Medium (`qwen3.8:27b-q4_K_M`, ~8–10 tok/s)

| Actor | U04 outcome | U04 source verdict (points 2–5) | U05 outcome | U05 source verdict |
|---|---|---|---|---|
| Plan actor (current) | **PASS** 546 s, 2 rounds | 2 ✓ 3 ✓ 4 ✓ 5 ✓; strict tests (`== 2`, `== 3`, exact reset) | **PASS** 477 s, 1 round | correct: gradient check of the real backprop over every parameter, 96.5% |
| Tool loop (own prototype) | **PASS** 1413 s, 19 turns | 2 ✓ 3 ✓ 4 ✓ 5 ✓; strict tests | **PASS** 844 s, 18 turns | correct: full gradient check, 100% |
| OpenCode | FAIL: build passes, but one of its own strict tests fails (three noisy colors give 4 perceived, not 3); time ran out while fixing it (2222 + 1082 s) | 2–5 present, test-proven defect in point 3 | **PASS (certified)** 3453 s; review accepted after a **real** concern was fixed | correct: full gradient check, 95.5% |
| Goose | tests pass in pass 2 (1740 + 240 s); reviewer rejected (a nitpick about merge order) | 2 ✓ 3 ✓ 4 ✓ 5 ✓; strict tests; Italian UI text | **PASS (certified)** 1609 s; a real concern was fixed | correct: 6 tests incl. 2 gradient checks, 96% |
| Codex | FAIL: no file written in ~55 min (18 model calls), killed at the time limit | — | tests pass in pass 1 (1961 s); reviewer rejected 3× (last claim **false**) | correct: full gradient check, 97.5% |

The first OpenCode Medium U04 attempt failed for a client reason, kept as
`u04-opencode-medium-timeout5min-20261016`. OpenCode cuts off a model request whose
response headers take more than 5 minutes. On Medium a whole-file write takes 8–11
minutes, and Ollama's single slot (`OLLAMA_NUM_PARALLEL=1`) serves OpenCode's
background "title" request and the main request one after the other. A second
attempt set the provider `timeout` option, which this OpenCode version does not use
for streamed responses (`u04-opencode-medium-timeoutoption-20261016`, same failure).
The setting that applies is `headerTimeout`/`chunkTimeout` (default 300000 ms), read
from the pinned binary. The prototype now sets both to 30 minutes.

### Where Medium's time goes

Measured from Ollama's per-request metrics on the tool-loop runs. U04: 989 s of
generation versus 201 s of prompt evaluation, and the single whole-file write took 560
s. U05: 466 s generation versus 66 s prompt evaluation. Prompt evaluation is cheap
thanks to prefix caching (1,200–1,700 tok/s). **Generated tokens are the cost**: at
~8–10 tok/s, every whole-file rewrite costs 5–10 minutes. The agents pay this several
times per pass, plus their own long system prompts. Concrete remedies, cheapest first:

1. **Never rewrite whole files after the first write.** Steer the actor (and agents
   through their prompt) to edit only the changed lines. Medium's best runs did
   exactly this (1–2 line `apply_edit` repairs).
2. **Write large programs in parts**: a skeleton, then one function per call, so no
   single request blocks the slot for 10 minutes.
3. **Keep the plan actor for Medium on small and medium programs.** It writes the
   whole program in one long generation and was the fastest correct Medium actor on
   both cases (477–546 s).
4. Raise limits only after 1–3. More time alone does not fix a slot held by an
   abandoned generation; the proxy now closes such streams at once.

## PASS/FAIL per candidate and model

PASS = working code, real host build and tests passing, and the requested technique
implemented as described, by my reading and rerun of the final source. "Certified" =
Earendel's whole pipeline returned `ok:true`, including the static review.

| Candidate | Heavy U04 | Heavy U05 | Medium U04 | Medium U05 |
|---|---|---|---|---|
| Plan actor (current) | FAIL | FAIL | **PASS** (certified) | **PASS** (certified) |
| Tool loop (own) | FAIL (swatch bug, weakened tests; review could not run) | **PASS** (certified; weak gradient test) | **PASS** (certified) | **PASS** (certified) |
| OpenCode 1.18.34 | FAIL (point 2 partial, point 4 bug) | **PASS** (review rejected) | FAIL (a strict test fails; out of time) | **PASS** (certified) |
| Goose 1.52.0 | FAIL, near (learning-rate schedule restarts each sample) | **PASS** (review rejected) | **PASS** (review rejected) | **PASS** (certified) |
| Codex 0.147.0 | FAIL (points 2 and 4 partial) | **PASS** (review rejected) | FAIL (no file in an hour) | **PASS** (review rejected) |
| Qwen Code, Aider, OpenHands | not run (documentation only) | | | |

Every candidate works fully offline with Ollama at 127.0.0.1:11434 behind the proxy
(no outbound connection attempted or allowed). Confinement uses Earendel's outer
`sandbox-exec` profile, not the agents' own permission systems, which are bypassed
headless.

## The binding constraint: Earendel's static reviewer

Every actor's code reaches Earendel's same-model static reviewer (`think: false`,
27 KiB context). In these runs the reviewer:

- **could not run** on Heavy's 613-line tool-loop U04 source (`project_context_too_large`);
- **rejected correct programs with claims the host's executed tests contradict**:
  "tests fail with TypeError", "loss does not decrease", "reset is never called",
  "90% accuracy likely unmet". Every one is false by my sandboxed rerun. Of the 10
  agent runs that produced passing code, it rejected all 6 on Heavy and 2 of 4 on
  Medium; at least 5 of those rejections rested on demonstrably false claims, and the
  others on debatable points (sampling cadence, merge order);
- did catch **real** defects twice (OpenCode and Goose Medium U05). Both were fixed
  in the next pass and then certified;
- did **not** catch the defects I found: swatches painted over (two Heavy runs) and
  weakened `>=` tests (Heavy runs).

So a passing review is neither necessary nor sufficient for correctness today.
Without a better reviewer, no actor (own or external) can ship U04 reliably on Heavy.

## Conclusions

**Heavy (`qwen3.6:35b-coding`).** The current plan actor fails both cases (runaway
single-JSON output). Every small-step actor (own tool loop, OpenCode, Goose, Codex)
produced building, passing code on both cases in its first pass. On U05 all agent
results are correct. On U04 the results are mostly right with specific deviations:
neighbour definitions, learning-rate floor or schedule, and the swatch overwrite. The
small-step loop is what makes Heavy work; which implementation of it matters less.

**Medium (`qwen3.8:27b-q4_K_M`).** Medium is correct on both cases with Earendel's
own actors (plan actor fastest, tool loop also correct). Of the agents, Goose was
correct on both cases (U05 certified end to end), OpenCode certified U05, and Codex
wrote no file on U04 within about an hour, though it was correct on U05. OpenCode
reached U04 on Medium only after its client timeouts were raised, and then failed
one of its own strict tests when time ran out.

**Recommendation.**

1. **Fix the reviewer first.** This change helps every actor. Give it thinking, a
   larger context, a per-requirement checklist, and the rule that a claim
   contradicted by executed host tests cannot reject.
2. **Actor per model.** Heavy: a small-step loop. Earendel's own tool loop is fastest
   and has no extra binary; of the external agents, Goose fits Earendel best. Medium: keep the
   plan actor for single-file programs, and a small-step loop (own tool loop or
   Goose) as fallback when it fails.
3. **External agent of choice: Goose.** Apache-2.0, a single Rust binary that
   re-signs normally, worked offline on every case, and had the best Medium results
   (complete, correct U04 and certified U05). OpenCode is a close second (MIT,
   certified Medium U05) but needs a longer client timeout on Medium and is a Bun
   binary, whose hardened-runtime entitlements are still unverified. Codex wrote no
   file on Medium U04 within the hour.

## Open problems

- The reviewer (above): its context limit and false rejections block certification.
- Weakened tests (`>= 2` instead of `== 2`) and the swatch-overwrite bug pass both the
  host checks and the reviewer. A small host-side check ("tests assert the exact
  counts the request states") would need a design of its own.
- Native launch, Screen Recording permission and Desktop save are not exercised by
  the harness. I launched one generated app (Medium tool-loop U04); a screenshot was
  declined, so its window is not verified here.
- Goose is ad-hoc signed upstream. Embedding it means re-signing it under Earendel's
  identity and confirming notarization; not done.
- The external-agent prototype imports every text file. Codex left helper scripts
  (`fix.py`, `write_tests.pl`) in a project.
- The S01 smoke runs predate the thinking-off proxy policy; they passed anyway.

## Evidence

- Own loops: `output/ear-104/tool-loop/u0{4,5}-{tools,plan}-{heavy,medium}-20261016/`
- Agents: `output/ear-104/agents/u0{4,5}-{opencode,goose,codex}-{heavy,medium}-20261016/`,
  plus `u04-opencode-heavy-thinkdefault-…`, `u04-opencode-medium-timeout5min-…`,
  `s01-*`, and `think-probe-20261017.log`
- Each run: `evidence.json` (source hashes of the harness modules, every host check,
  review verdicts, agent passes with proxy request counts) and the final `project/`
  sources.

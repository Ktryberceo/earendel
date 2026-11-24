# Public leaderboards for Earendel

Research of 2026-11-24 (pages read that day, listed under each row). Question: on which public
leaderboard can Earendel (the product: the developer job, its checks and a local model on the M2
Max) appear soonest with a credible score?

Short answer: no board is merging community entries like ours today. Every open route ends
in a PR backlog or a closed process. The benchmark that fits what Earendel's job can do today is
**Aider polyglot**. There we can publish a row ourselves, in the board's exact format and with full
evidence, and offer it as a PR. That is a self-published, reproducible score, not a place in the
ranking. The adapter is in this branch (`bench/leaderboards/aider_polyglot.py`). **Terminal-Bench 2.0** is the board where local-model
harnesses like ours are ranked. To enter it, Earendel would need a Linux-container backend, and
the board would need to reopen submissions.

## 1. The leaderboards

| Board | What it measures | Who is on it (open / local entries) | How to submit, today | Full run |
|---|---|---|---|---|
| **Terminal-Bench 2.0** (89 task folders, counted in the repo) | An agent completes real tasks in a Linux container; the verifier checks the container's final state | 137 rows. Local-model harnesses: **little-coder + Qwen3.6-35B-A3B 24.6 % ± 3.2**, little-coder + Qwen3.5-9B 9.2 %. Open models: GLM 5 52.4 %, Kimi K2.5 43.2 %, gpt-oss-120b 18.7 %, gpt-oss-20b 3.1–3.4 %. Top: 84.7 % | **Closed.** The HF submission repo says "SUBMISSIONS CLOSED", with a new process promised "by end of June", not seen since. Old rules: ≥ 5 trials per task, no timeout or resource overrides, ATIF trajectories, an agent judge for reward hacking, PR with `metadata.yaml` | 89 tasks × 5 trials in Docker (Harbor). Agent timeouts per task (not read). Linux images |
| **Terminal-Bench 2.1** (2.0 with 26–28 tasks fixed) | Same | 18 rows, frontier only (GLM-5.1 58.6 % is the only open one) | **Maintainers only**: "Community submissions are currently closed" | Same, `-k 5`, Harbor Hub upload |
| **Terminal-Bench 4.1** (current) | Same, harder; some tasks need GPUs | 54 rows. Open-weight families via Claude Code or mini-SWE-agent: Kimi K3.1 Pro 59.7 %, GLM-5.3-Flash 37.0 %, Inkling Small 2 13.0 %, Inkling 0.0 % | Run by the maintainers (Modal); no community process published | Flat 8 h agent timeout per task; GPU sandboxes; `-k 5` |
| **SWE-bench Verified** (500) / bash-only view | Fix a real GitHub issue in a Python repository; graded by the repository's hidden tests in Docker | Bash-only (mini-SWE-agent, team-run): Devstral Small 2512 56.4 %, Qwen3-Coder 480B 55.4 %, gpt-oss-120b 26.0 %, Qwen2.5-Coder 32B 9.0 % | **Restricted since 2025-11-18**: an arXiv paper or tech report, plus an author from an academic institution or established research lab. Bash-only rows are run by the SWE-bench team | 500 x86 Docker images, or sb-cli in the cloud (an account, "results within 20 minutes") |
| **SWE-bench Lite** (300) | Same, a cheaper subset | Qwen3-Coder-30B-A3B (EntroPO + R2E) 49.7 %, SWE-Fixer Qwen2.5 7B+72B 24.7 % | Open on paper (PR to SWE-bench/experiments with logs and reasoning traces). In practice **no Lite PR merged since 2025-09-11**, although Lite PRs keep arriving in 2026 (61 PRs open in the repository, all boards) | 300 instances, Docker or sb-cli |
| **SWE-bench Multimodal** (480) | JavaScript issues with images | — | "Anybody is still welcome"; sb-cli only | Needs image input, which Earendel's job does not take |
| **Aider polyglot** (225) | Exercism exercises in C++, Go, Java, JavaScript, Python, Rust; hidden unit tests; 2 tries, the second with the test output | 69 rows, all run with `aider --model …`. Small open models: Qwen3 32B **40.0 %**, QwQ-32B 20.9 %, Qwen2.5-Coder-32B 16.4 %, gemma-3-27b 4.9 %; gpt-oss-120b 41.8 %. Top: gpt-5 (high) 88.0 % | PR editing `aider/website/_data/polyglot_leaderboard.yml`. No review rules stated. **Last row 2025-10-03**; last outside leaderboard PR merged #4552 (2025). **16 leaderboard PRs open, unmerged**, including other harnesses (Squad = Copilot CLI + Opus 4.8, Kernax + GLM-5.3-Flash) | 225 exercises; the harness runs in Docker; aider reports `seconds_per_case` |
| **LiveCodeBench** | Competition problems; the model writes one solution | Models only | PR of generations, code generation scenario only | vLLM, n = 10. Measures the model, not a harness |
| **ProgramBench** (200) | Rebuild a program from its binary and docs | Best: Opus 5.5 18.5 % | "A public submission portal is coming soon" | Very long horizons; no local entry plausible |

Sources:
[tbench.ai 2.0](https://www.tbench.ai/leaderboard/terminal-bench/2.0),
[2.1](https://www.tbench.ai/leaderboard/terminal-bench/2.1),
[4.1](https://www.tbench.ai/leaderboard),
[run page](https://www.tbench.ai/run),
[TB 4.0 post](https://www.tbench.ai/news/terminal-bench-4-0),
[integrity update](https://www.tbench.ai/news/leaderboard-integrity-update),
[TB 2.0 submissions repo](https://huggingface.co/datasets/harborframework/terminal-bench-2-leaderboard),
[TB 2.1 repo](https://github.com/harbor-framework/terminal-bench-2-1),
[Harbor custom agents](https://docs.harborframework.com/agents/custom-agents.md);
[swebench.com](https://www.swebench.com/) (Verified bash-only and Lite tables),
[SWE-bench/experiments](https://github.com/SWE-bench/experiments),
[its merged Lite PRs](https://github.com/SWE-bench/experiments/pulls?q=is%3Apr+lite+is%3Amerged),
[checklist](https://github.com/SWE-bench/experiments/blob/main/checklist.md),
[sb-cli](https://github.com/SWE-bench/sb-cli),
[mini-SWE-agent on SWE-bench](https://mini-swe-agent.com/latest/usage/swebench/);
[aider leaderboard](https://aider.chat/docs/leaderboards/),
[contributing results](https://aider.chat/docs/leaderboards/contrib.html),
[polyglot post](https://aider.chat/2024/12/21/polyglot.html),
[benchmark README](https://github.com/Aider-AI/aider/blob/main/benchmark/README.md),
[benchmark.py](https://github.com/Aider-AI/aider/blob/main/benchmark/benchmark.py),
[polyglot_leaderboard.yml](https://github.com/Aider-AI/aider/blob/main/aider/website/_data/polyglot_leaderboard.yml),
[aider leaderboard PRs](https://github.com/Aider-AI/aider/pulls?q=is%3Apr+leaderboard+sort%3Acreated-desc);
[LiveCodeBench](https://github.com/LiveCodeBench/LiveCodeBench);
[ProgramBench](https://programbench.com/).
Not verified: per-task timeouts of TB 2.0, and whether the TB 2.0 "new process" ever opened.

## 2. What Earendel's job can take (read in the code, 2026-11-24)

These facts decide the choice more than the boards do:

- **The workspace holds at most 128 files and 1 MB of source**
  (`host/crates/sandbox/src/workspace.rs`, `MAX_FILES`, `MAX_SOURCE_BYTES`). A SWE-bench
  repository (Django, sympy, astropy…) has thousands of files. Today the job cannot work on one.
- `run_command` starts only `python3`, `python`, `node`, `rustc`, `ffmpeg` and `ffprobe`, plus the
  cargo build and test profiles. There is no git, no pip, no Go, no Java and no C++ toolchain. The
  job runs in macOS `sandbox-exec`, not in a Linux container, and the Rust host has no Docker
  backend. Terminal-Bench grades the container's final state, so Earendel's tools would have to act
  inside that container.
- The ACP route (`earendel-host acp`) copies at most 2000 files, then stops without telling anyone
  (`snapshot()`, `MAX_FILES = 2000`). It also proposes nothing unless the job accepted its result.
- `earendel-job-runner` (`host/crates/job/src/bin/earendel-job-runner.rs`) runs the job the app and
  Arc Bench run, on a folder, with no web tools. That matches the leaderboards' "no internet" rules.
  Its final line carries the transcript, which serves as the trajectory.

Running our engine under Terminus or mini-SWE-agent would measure the model, not Earendel. That
row already exists: little-coder + Qwen3.6-35B-A3B, 24.6 % on TB 2.0.

## 3. The choice

**First: Aider polyglot.** Each exercise is a small folder: stub files, instructions, hidden tests.
That is the shape of an Earendel project. Not verified yet: that the job admits a project that
already holds a stub. The pilot checks this first. The harness is public and
reproducible. The grading is aider's own (`pytest`, `cargo test`, `npm test`), run outside the job.
The row format is a public YAML file. Caveats, stated plainly:

- Every row on the board is aider driving a model. PRs from other harnesses are open and
  unmerged, and no leaderboard PR has been merged since 2025. So the realistic result is a row we
  publish ourselves (research page, full evidence) in aider's format, with the PR offered, not a
  rank on aider.chat.
- Earendel's job supports Python, JavaScript (Node) and Rust: 34 + 49 + 30 = **113 of 225**. The
  other 112 (C++ 26, Go 39, Java 47) are graded on their untouched stubs and fail. This is the
  product's real score, and it caps the row at **50.2 %**.

**Second: Terminal-Bench 2.0**, the board where local harnesses are ranked. It needs two things we
do not have: open submissions (closed since May) and an Earendel backend that runs its tools
inside the task's Linux container. That second one is product work, not adapter work: Docker was
removed with the Python host. A Harbor `BaseAgent` would drive that backend through
`environment.exec`. Plan only for now.

SWE-bench Lite and Verified both need a workspace far beyond 128 files and git. Verified also needs
a paper with an academic co-author. Not before the workspace limit changes.

## 4. Expected score on Aider polyglot (a prior, not a measurement)

Our 256K results (Inkling 2 Mini Q8 7/8, Qwen3.6 35B Q8 + MTP 6/8, Gemma 4 26B Q8 6/8) come from
eight one-shot generations of our own tasks. They are not the job loop and not this benchmark, so
they do not set the range. The public anchors on the same board:

| Row (aider, 2 tries) | pass_rate_2 | Source |
|---|---|---|
| Qwen3 32B (dense, 2025-05) | 40.0 % | aider leaderboard |
| gpt-oss-120b (high) | 41.8 % | aider leaderboard |
| Qwen2.5-Coder-32B | 16.4 % | aider leaderboard |
| gemma-3-27b | 4.9 % | aider leaderboard |

None of our three Heavy candidates has an aider row. Prior: on the 113 supported exercises,
Earendel with Qwen3.6 35B or Inkling 2 Mini solves about 45–75 % after two tries. Its job has its
own build, test and review steps, and these exercises are smaller than Arc Bench's. That gives
**about 20–38 % overall**. The value of the row is its two Earendel-specific numbers: the rate
among exercises Earendel *accepted*, and its **false accepts** (accepted, hidden tests failed). The
adapter's `stats` prints both.

## 5. The adapter

`bench/leaderboards/aider_polyglot.py`. Dry-run test: `tests/test_leaderboard_aider_polyglot.py`,
in `scripts/check.sh`, no model, no GPU.

- **Input**: a `polyglot-benchmark` checkout and an aider checkout. The request is aider's own text:
  the exercise's `.docs`, plus `instructions_addendum` read from aider's `benchmark/prompts.py`. Try
  2 is the test output plus `test_failures`, sent as a correction on the same project. Nothing of the
  benchmark goes into Earendel's prompts, tools or rules.
- **Hidden**: the job never sees `.meta/` (it holds the reference solution), `.docs/`, or the test
  and example files. The tests are copied back from the pristine exercise only to grade, with
  aider's commands and its 3-minute limit. Test files the job wrote for itself are not graded.
- **Job**: `earendel-job-runner`, with the spec `tests/rust_port/bench/run_rust.py` uses (tool
  loop, brief, acceptance, shell; no delegate; no web).
- **Graded**: whatever the job left in the project, accepted or not, as a person would find it.
  The headline is aider's `pass_rate_2`. Earendel's acceptance is reported beside it, never used to
  filter.
- **Errors**: a runner or engine failure stops the run and scores nothing (exit 3). The exercise
  gets no result file, so continuing in the same dated folder retries it.
- **Output**: aider's layout and `.aider.results.json` with the fields aider's `summarize_results`
  reads, plus an `earendel` object (accepted, reason, minutes and files per try). Evidence per try:
  `spec.json`, `runner.jsonl`, `transcript.json`, `result.json`, `tests.txt`. `stats` prints the
  row in `polyglot_leaderboard.yml`'s field order (checked against the Qwen3 32B row).
- **A bug the test found**: a failed test command with empty output counted as a pass. Aider's
  harness has the same flaw (`if errors:` on `''`). The adapter records it as a failure.

## 6. Run plan

Rules: GPU lock (`mkdir output/gpu.lock` with an owner file), `pgrep -fl llama-server` empty, and
one inference job at a time. Graders run in aider's benchmark container (`docker_build.sh`), via
`--test-prefix 'docker exec -w {dir} <container>'` with the run folder mounted at the same path.

Not verified yet: that aider's image builds on arm64 (it starts from a multi-arch Python image), its
size, and the free disk before the build.

**Time.** Measured job-loop minutes for Qwen3.6 35B coding Q4 on Arc Bench, 2026-10-25 to 27:
median about 28, range 9–60, with the job limit at 60 (`bench/results.jsonl`,
`docs/rust-migration/bench/rust-results.jsonl`). Polyglot exercises are smaller, but no Earendel
minute on them has been measured. Plan with the measured median: about 28 minutes per try and 1.3
tries, so **about 36 minutes per exercise**. Inkling 2 Mini Q8 generated about 4× slower than
Qwen3.6 35B Q8 at 256K (median 897 s vs 224 s per one-shot task), so it would take longer.

| Run | Exercises | GPU hours on the M2 Max |
|---|---|---|
| Pilot, Qwen3.6 35B Q8 + MTP (the fastest candidate) | seeded draw (`--sample 10 --seed 20261124`) under `--budget-hours 3 --reserve-minutes 60`: no new exercise after 2 h, so about 4–6 done | **≤ 3** |
| Full, Qwen3.6 35B Q8 + MTP | 113 attempted + 112 graded on stubs | ≈ 68 (113 × 36 min), range 35–110 |
| Full, Inkling 2 Mini Q8 | same | several times longer: measure in the pilot first |

The pilot checks the whole path: the runner on a stub project, the grader container, and real
minutes per try. It also gives a first, very rough score. With 4–6 exercises the 95 % interval is
wider than ± 40 points. It is a smoke test, not a number to publish. The full-run estimate is
replaced by the pilot's measured minutes. The full run uses the Heavy
model the coordinator recommends (candidates: Inkling 2 Mini Q8, Qwen3.6 35B Q8 + MTP, Gemma 4 26B
Q8; no default was chosen on 2026-11-24). Each run's summary is recorded in `bench/results.jsonl`.

Commands (after the pilot is approved and 00:40 has passed):

```bash
git clone https://github.com/Aider-AI/polyglot-benchmark output/leaderboards/polyglot-benchmark
git clone https://github.com/Aider-AI/aider output/leaderboards/aider
/opt/homebrew/bin/python3 -B bench/leaderboards/aider_polyglot.py run \
  --exercises-dir output/leaderboards/polyglot-benchmark --aider-dir output/leaderboards/aider \
  --out output/leaderboards/runs/earendel-pilot --model <Heavy tag> \
  --display-model "Earendel (Qwen3.6 35B-A3B Q8_0 + MTP)" --sample 10 --budget-hours 3 \
  --test-prefix 'docker exec -w {dir} aider-bench'
/opt/homebrew/bin/python3 -B bench/leaderboards/aider_polyglot.py stats output/leaderboards/runs/<dated dir>
```

## 7. Needs the founder's yes (visible outside this Mac)

- Opening a PR on Aider-AI/aider with the row, and publishing the run's evidence publicly.
- For SWE-bench later: an sb-cli API key (an account), a public artifacts repository, a technical
  report.
- For Terminal-Bench later: a Harbor Hub account and public uploads.

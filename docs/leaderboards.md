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

**Pilot as approved by the coordinator (2026-11-24):** five exercises, drawn with seeds
`20261124-<language>` (2 Python, 2 JavaScript, 1 Rust): `python/scale-generator`,
`python/variable-length-quantity`, `javascript/phone-number`, `javascript/complex-numbers`,
`rust/word-count`. It runs on build 10 of `ai/lavori-veloci`, with the runner compiled from that
build's commit, via `bench/leaderboards/run_pilot.sh <dist> <commit>`. The script runs the
preconditions, builds the runner and aider's grader image, then takes the GPU lock, backs up
`model-engine.json`, opens the app, runs the pilot, then quits the app, restores the settings and
releases the lock. Sources: polyglot-benchmark 7e0611e7, aider 5dc9490b
(`output/leaderboards/sources.txt`).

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

## 8. What it takes to lift the cap (analysis only; no product code changed)

Read in the code on 2026-11-24. "Why it exists" is stated only where the code or its history says
so. Otherwise it is marked as an inference.

### 8.1 Go, C++ and Java (the 112 exercises graded on stubs, 50.2 % cap)

The software is already on this Mac: Go 1.27.3 (`/opt/homebrew/bin/go`), OpenJDK 11.0.32, CMake
4.4.5 and Apple clang 21 (`clang++`). What blocks these languages is Earendel's job, not missing
software:

| Gap | Where | Why it exists | Safe raise and cost |
|---|---|---|---|
| The job's runtimes are only `rust`, `python`, `node` | `job_runner.rs` `REQUIRED_TOOLS`; the contract's `runtime` (`developer_intent`) | Earendel's languages so far | Add `go`, `cpp`, `java` runtimes, each with its own build and test profile. Medium: contract, tool descriptions, acceptance and review per runtime, plus Arc Bench tasks per language (rule: no change without bench) |
| `run_command` starts only python3, python, node, rustc, ffmpeg, ffprobe | `sandbox/src/workspace.rs` `COMMAND_TOOLS` | An allowlist: the model starts only known programs, by name, inside `sandbox-exec` | Add `go`, `javac`/`java`, `clang++`, `cmake`/`make` as named tools. Each needs a sandbox profile that allows only its own child processes and cache dirs. Go spawns compile, link and vet, and writes `GOCACHE`; set `GOFLAGS=-mod=mod`, `GOPROXY=off`, `GOTOOLCHAIN=local`. Medium per tool, with sandbox tests |
| Build and test profiles exist only for rust, python, node, swift | `PROFILES`, `CHILD_PROFILES`, `runs.rs`. C and C++ have `diagnose` (`clang -fsyntax-only`) only | `cargo_build`/`cargo_test` are disabled on purpose: `"untrusted_build_script_lifecycle"` (`workspace.rs` prerequisites). A build script is model code that runs at build time | C++: a `cpp_test` profile that compiles the sources plus the exercise's vendored `catch.hpp` with clang++. No CMake is needed inside the job, since only the grader runs CMake. Small to medium, because the trusted-compiler path (`compiler_children: trusted_rustc_clang_only`) already exists. Go: `go test` runs model code by design, so give it the same isolation as `python_test`. Java: `javac` plus the JUnit console launcher, with no Gradle (Gradle and its plugins are build-time code and need the network) |
| Java tests need JUnit 5.10.0 and AssertJ 3.25.1 jars (the exercises' `build.gradle` fetches them from Maven Central) | — | — | A pinned offline copy with SHA-256 checksums in Earendel's support folder. **Licence:** JUnit is EPL-2.0, which is not on the founder's list (MIT, Apache, BSD, GPL-compatible). It is used as a tool, not linked into Earendel, but bundling it needs the founder's yes. AssertJ is Apache-2.0 |
| JavaScript is attempted, but the job cannot run the exercises' jest suite | `node_test` runs Node only; no `node_modules` installs offline | No network, no package installs (M1.4: `install_package` is a stub until a local mirror exists) | A local npm mirror with the pinned set aider's image uses (jest 29.7, babel-jest 29.6.4, @babel/core 7.25.2…), all MIT. It would raise JS fidelity, not the cap. Medium (M2's local mirror) |

Pins to match the grader (aider's `benchmark/Dockerfile`): Go **1.21.5**, OpenJDK **21**, Node
**20**, Python 3.11, Rust stable, CMake from Ubuntu 22.04. Licences: Go BSD-3-Clause; OpenJDK
GPL-2.0 with Classpath Exception (Temurin builds); LLVM/clang Apache-2.0 with LLVM exception; CMake
BSD-3-Clause; Catch2 BSL-1.0 (vendored in each C++ exercise). Each would be downloaded from its
official source at the pinned version, with checksums recorded (AGENTS.md §5).

Expected effect: 112 more exercises attempted. At the prior pass rate of §4 that adds about 20–35
points, but only after each language has its own bench tasks proving the job works in it.

### 8.2 The workspace limits (what keeps SWE-bench and Terminal-Bench out)

| Limit | Where | Why it exists | Safe raise and cost |
|---|---|---|---|
| **128 source files**, `MAX_FILES` | `sandbox/src/workspace.rs:37`; enforced in `files.rs` `walk_sources` (any listing), `write_file` (a new file), rollback | No rationale in the code or its history (`developer_workspace.py` of 53cfacb7 set 128/128 KB/1 MB together). **Inference:** every write re-reads and hashes the whole tree (`sources()` walks all files; about 20 callers in `files.rs`, `runs.rs`, `artifacts.rs`, preview, `rea_*`), and the plan engine's context frame carries the whole source map (`core/developer_context.rs`: `max_files`, `max_source_bytes`). So 128 files and 1 MB keep each step cheap and a whole project inside one model context (≈ 250K tokens) | Split the tree into *editable sources* (bounded as today) and a *read-only reference tree* (the repository), indexed once with hashes and updated incrementally, never sent whole to a model. The tool loop already reads files by tool, so only the plan engine needs the bound. Large: sandbox crate, context, review and acceptance (which assume the whole project is small), preview, plus tests. Risk: review cost grows with the tree, so it must review the diff, not the tree |
| **1 MB of source** in total, `MAX_SOURCE_BYTES` | `workspace.rs:39`, same places | Same as above | Same split. A SWE-bench repository (Django) is tens of MB of text |
| **128 KB per file**, `MAX_FILE_BYTES` | `sandbox/src/lib.rs:57`, reads and writes | Inference: the bound on one tool result in the model's context | Keep it for files the job writes. For reference files, read in ranges (the tool loop already reads by lines) |
| **Fail-closed tree**: any hidden name (`.git`, `.github`), secret-looking name or binary file makes the whole listing fail | `sandbox/src/paths.rs` `parts`/`restricted_piece`, `files.rs` `walk_sources` (`BinarySource`, `RestrictedFile`) | Security, stated in the code: no secrets, no hidden or internal paths, no links leaving the workspace | Keep refusing secrets. Skip hidden and binary files from the reference tree and list them as unreadable instead of failing. `.git` stays outside the job; the host makes the diff. Small, but security-sensitive: needs a security review |
| **ACP copies 2000 files, then stops without telling anyone** | `host/src/external/acp.rs` `snapshot`, `MAX_FILES = 2000` | Bound on the staging copy | A defect, independent of benchmarks: it should refuse loudly, or say what it left out. Small |
| **No Linux container**: tools run under macOS `sandbox-exec`, no network, writes only inside the workspace | `sandbox` crate, `policy.rs`; the Docker backend was removed with the Python host (AGENTS.md) | Offline-first and the founder's sandbox rules | Terminal-Bench grades the task container's final state, as root, often with apt and pip. It would need an Earendel tool backend that runs commands inside a given container (Harbor's `environment.exec`) while the job stays on the Mac. Large; it is product direction (Docker was dropped), so it is the founder's decision |
| `run_command` has no git, pip or package managers | `COMMAND_TOOLS` | Allowlist plus no network | SWE-bench needs none of these in the job: the host can apply the base commit and make the diff, and grading runs in SWE-bench's own containers. Running the repository's tests in the job would need its Python dependencies offline (a per-repository wheel mirror). Large |

Order that would open the most at the least risk: (1) fix the ACP silent truncation; (2) the
C++ profile (the trusted compiler path exists); (3) Go and Java runtimes with bench tasks; (4) the
read-only reference tree, which is what SWE-bench needs; (5) a container backend, only if the
founder wants Terminal-Bench.

## 9. Pilot results: build 20 against build 21 (5 exercises)

The question: does build 21, which drops the host judge and keeps only observed facts, score
lower than build 20 on an external judge? The judge is Aider's hidden tests, run in Aider's own
grading container (`aider-benchmark` image, built locally on arm64). Earendel's own label is
recorded next to it, but the score does not depend on it.

Setup, the same on both builds:
- Qwen3.6 35B-A3B Q8_0 + MTP from
  `/Volumes/M2 990 PRO/Earendel-bench-2026-11-24/offers/ollama--qwen3.6/qwen3.6-35b-a3b-mtp-q8_0.gguf`;
- context 262144, `memory_mode` one, budget 45.0 GB (`memory_reserve_gb` 23.719 on 68.7 GB);
- GPU lock held for the whole run;
- `model-engine.json` restored byte for byte afterwards (checked with `cmp`);
- the job runner compiled from each build's own code commit.

Build 20: `dist-lavori-veloci-20`, code commit 7a9e821d, run 2026-11-25 01:53–02:40. Evidence:
`output/leaderboards/runs/2026-11-25-01-53-38--earendel-pilot-qwen36-q8-mtp/` and
`output/leaderboards/pilot-20261125-014552*.{log,txt}`.

| Exercise | Build 20: Aider tests (try 1, try 2) | Build 20: min per try | Build 21: Aider tests | Build 21: min per try |
|---|---|---|---|---|
| javascript/complex-numbers | fail, **pass** | 3.3, 2.8 | fail, **pass** | 3.6, 3.0 |
| javascript/phone-number | fail, fail | 4.7, 6.9 | **pass** | 2.3 |
| python/scale-generator | fail, fail | 6.5, 9.2 | **pass** | 7.6 |
| python/variable-length-quantity | **pass** | 6.9 | **pass** | 7.0 |
| rust/word-count | **pass** | 5.8 | **pass** | 9.5 |
| **pass_rate_1 / pass_rate_2** | **40 % / 60 %** | 552.6 s per exercise | **80 % / 100 %** | 395.2 s per exercise |
| Earendel accepted, then Aider failed (exercise level) | 2 | | 0 | |

Build 20 in detail:
- **The label and the tests disagree.** Earendel accepted every try. Aider's tests failed 5 of
  the 8 tries.
- **False accepts.** At the exercise level, two exercises (phone-number, scale-generator) were
  accepted and failed. The adapter's `false_accepts` count is 2.
- **No harness errors.**

Time per phase in each try (from the runner's `progress` events; "rounds" is the job's model
rounds, limit 80):

| Try | Rounds | Checks run / passed / failed | Preparing | Generation | Check | Review |
|---|---|---|---|---|---|---|
| complex-numbers 1 | 12 | 4 / 4 / 0 | 63 s | 70 s | 27 s | 34 s |
| complex-numbers 2 | 15 | 4 / 2 / 2 | 25 s | 74 s | 6 s | 62 s |
| phone-number 1 | 21 | 8 / 7 / 1 | 37 s | 180 s | 23 s | 36 s |
| phone-number 2 | 34 | 5 / 3 / 2 | 42 s | 365 s | 5 s | — |
| scale-generator 1 | 17 | 3 / 2 / 1 | 48 s | 258 s | 43 s | 36 s |
| scale-generator 2 | 26 | 4 / 4 / 0 | 46 s | 459 s | 4 s | 40 s |
| variable-length-quantity 1 | 15 | 3 / 3 / 0 | 51 s | 310 s | 5 s | 42 s |
| word-count 1 | 37 | 14 / 11 / 3 | 25 s | 284 s | 29 s | — |

Generation is most of the time, 70–459 s per try.

Some tries were accepted while one of the job's own checks had failed: phone-number 1 and 2,
word-count 1. That is the label question build 21 is meant to answer.

The Mac's load during the run (`sysctl vm.loadavg`, each minute; `lavori-veloci` was compiling at
nice 15):
- The 1-minute load was 4–17 from 01:56 to 02:29, which covers exercises 1–3 and most of 4.
- It rose to 42–162 from 02:30 to 02:40, which covers the end of variable-length-quantity and
  all of word-count. The last two times were taken on a loaded Mac.

Gaps found by the pilot (no fix tonight):
- **No journal copied.** The adapter copies `.earendel/journal` from the job's project, and this
  runner wrote none there. The per-turn breakdown above therefore comes from the `progress`
  events, not from a journal.
- **Stray files graded.** The job left files outside the exercise's own (`main.rs`, `build/` in
  word-count). The adapter copied them back. They do not change the grade, because Aider's test
  command builds only the crate.
- **Five exercises are a signal, not a score.** One exercise more or less moves the rate by
  20 points.

### 9.1 Why the two build 20 failures failed (read in the transcripts)

The runner kept no journal, so the cause was read in each try's `transcript.json`, `request.txt`
and `tests.txt` under the run folder.

Aider's request reached the model whole in all four tries, including the rule "Don't change the
names of existing functions or classes". No part of the spec was lost to the context: the
requests are 6.7–11.3 kB and the job has 262144 tokens. Aider's tests ran correctly in its
container, and the failures are real.

**python/scale-generator: the host's brief invented the interface, and the model followed it.**
- **Try 1.** The model read the stub first. The stub is `class Scale` with `__init__(self, tonic)`,
  `chromatic(self)` and `interval(self, intervals)`.
  - The job's `<brief>`, the host's "structured reading" of the request placed beside it, then
    listed interfaces that exist nowhere in the request or the stub: `ScaleGenerator`,
    `ScaleGenerator.chromatic`, `ScaleGenerator.diatonic(self, intervals)`.
  - The model wrote `ScaleGenerator` with `diatonic` and checked it against its own probes.
  - The host's `python_test` returned `missing_tests` (the hidden tests are not in the
    workspace), and the job was accepted anyway.
  - Aider's tests: `ImportError: cannot import name 'Scale'`.
  - **Cause: the brief, not the model's reading of the exercise.**
- **Try 2.** The workspace starts from try 1's file, as in Aider's own harness. The stub's
  signature is therefore gone, and the only feedback is the import error.
  - The model renamed the class to `Scale(tonic)`, which was right.
  - It then probed `Scale()` with no argument, got its own `TypeError`, and concluded "the test
    expects `Scale()` with no constructor argument".
  - It moved the tonic into every method. All 17 tests failed with `Scale.__init__() takes 1
    positional argument but 2 were given`.
  - The host's checker first refused the finish (`no_output` on four probes), then accepted the
    second finish.
  - **Cause: the model misread an error from its own probe.** It could not see the hidden test,
    and the stub that held the right signature was already overwritten in try 1.

**javascript/phone-number: the host's acceptance turned a library into a program.**
- **Try 1.** The brief's acceptance read "Run `node phone-number.js` with a test script that
  calls `clean(...)`". The host's check ran `node phone-number.js` with no arguments, printed
  nothing, and refused: "the request's example ... printed ''".
  - To satisfy that check, the model added a command-line entry point to the module:
    `if (process.argv.length > 2) { console.log(clean(process.argv[2])) ... process.exit(1) }`.
    The host then said `verified: true`.
  - Under jest, `process.argv` has more than two entries. The module ran `clean` on a jest
    argument at import, threw "Letters not permitted" and called `process.exit(1)`, so no test
    ran.
  - **Cause: the host's acceptance contract treated an exported function as a command.** It was
    not the model's misreading.
- **Try 2.** With the exit removed, 7 of 18 tests pass. The 11 failures are all error messages:
  - 8 differ only in the first letter (`area code cannot start with zero` against
    `Area code cannot start with zero`);
  - 2 are differently worded (`must not be fewer than 10 digits` against
    `Incorrect number of digits`).
  - The exact messages are in neither `.docs/instructions.md` nor the request. Try 1's test
    output, which aborted at import, showed none of them either.
  - **Cause: a spec gap of the exercise for any harness, made worse here because try 1's crash
    gave try 2 no message to copy.** The validation logic itself passed every case it was
    checked on.

**Pattern.** Three of the four failed tries trace to Earendel's host, not to the model:
- the invented brief interfaces (scale-generator try 1);
- the program-style acceptance that inserted a CLI (phone-number try 1, which also left try 2
  blind);
- acceptance with `missing_tests` (scale-generator try 1).

The fourth (scale-generator try 2) is the model's own misreading. This is the behaviour build 21,
which has no host judge, should show or not on the same exercises.

### 9.2 Build 21: no host judge, same 5 exercises

Build 21 is `/Volumes/M2 990 PRO/Earendel-builds/dist-lavori-veloci-21`, code commit f6920b7a,
run 2026-11-25 03:40–04:13 with the same setup as build 20. Evidence:
- the run folder `output/leaderboards/runs/2026-11-25-03-40-35--earendel-pilot-qwen36-q8-mtp/`;
- the log and load files `output/leaderboards/pilot-20261125-033954*.{log,txt}`.

**Result.** On Aider's hidden tests, build 21 scores 80 % on try 1 and 100 % with try 2 (5 of 5).
Build 20 scored 40 % and 60 %. On these five exercises, removing the host judge did not lower
quality. Both exercises that failed on build 20 passed on the first try. The three that passed on
build 20 passed again: complex-numbers again needed try 2, the other two passed on try 1.

How the two build 20 failures went on build 21:
- **scale-generator.**
  - The brief still invented `ScaleGenerator` and `diatonic`, so that host defect remains.
  - This time the model kept the stub's `Scale(tonic)` interface, and nothing forced the brief's
    version on it.
  - The job ended with `verified: false`, and Aider's tests passed.
- **phone-number.**
  - The brief again asked for `node phone-number.js` runs.
  - With no host acceptance to satisfy, the model added no command-line entry point.
  - It used the canonical messages ("Incorrect number of digits", "Area code cannot start with
    zero"), which the spec does not give. That part is the model recalling the usual exercise
    text, and is luck as much as method.

Time per phase on build 21:

| Try | Rounds | Checks run / passed / failed | Preparing | Generation | Check |
|---|---|---|---|---|---|
| complex-numbers 1 | 19 | 3 / 3 / 0 | 39 s | 172 s | 1 s |
| complex-numbers 2 | 16 | 3 / 2 / 1 | 30 s | 144 s | 0 s |
| phone-number 1 | 14 | 5 / 3 / 2 | 38 s | 98 s | 0 s |
| scale-generator 1 | 22 | 2 / 2 / 0 | 43 s | 410 s | 0 s |
| variable-length-quantity 1 | 16 | 3 / 2 / 1 | 33 s | 384 s | 0 s |
| word-count 1 | 45 | 15 / 7 / 8 | 17 s | 547 s | 2 s |

No try has a review phase. The host's check phase is about 0 s, against 4–43 s on build 20.

Time per exercise fell from 552.6 s to 395.2 s, but most of that is two retries fewer, not
faster tries. The like-for-like first tries:
- complex-numbers, variable-length-quantity and scale-generator took about the same;
- word-count took longer, 9.5 against 5.8 minutes.

**The load.** The 1-minute load was 12–46 for most of the run. It reached 73–213 from 03:52 to
03:59, during phone-number and the start of scale-generator, while `lavori-veloci` was building.
Build 20 had its own loaded stretch (02:30–02:40). The times on the two builds are therefore not
a clean speed comparison.

**What this does and does not show.**
- It is one sample of 5 exercises per build, each run once, with sampling at the model's
  temperature. A 40-point difference is two exercises.
- The direction agrees with §9.1. The build 20 failures traced to the host's acceptance and its
  invented brief, and build 21 removed the first.
- It is not proof that the judge never helps. The fair check is the same comparison on a larger
  sample.
- **The brief still invents interfaces.** That defect remains on build 21 and is worth a fix of
  its own.

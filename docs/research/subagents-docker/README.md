# Subagents and a Docker backend for Arc (2026-10-26)

## Sintesi (italiano)

_Da completare con i risultati misurati._

## Question

Founder decisions of 2026-10-26: (1) Arc may hand a focused job to a subagent with a fresh, short
context, because small local models degrade as their conversation grows; (2) besides the macOS
sandbox, Arc's project commands may run in an offline Linux container, for Linux toolchains and
stronger isolation. Does `delegate` change what Arc completes on Heavy and Medium, and does a
systems or hardware task run end to end through the Docker backend?

## What was built

- `scripts/developer_subagent.py` — the `delegate(task, kind)` tool. Kinds: `explore` (list, read,
  skills), `diagnose` (plus `run_check`, `run_command`), `experiment` (plus `write_file`,
  `apply_edit`; every source it changed or created is restored when it reports). The subagent runs
  on the job's own model and GPU slot, in turn with Arc, through the job's own tool execution (same
  sandbox, guarded writer, host-support immutability). Fresh context: a 10-line instruction, the
  task and the file list; never Arc's transcript or the request. Budgets: 10 turns, 4 calls per
  turn, 64 KB of conversation, 15 minutes, 8192 output tokens per turn; past a budget one last turn
  may only `report`. Result to Arc: at most 2000 characters, plus kind, turns and restored paths.
  It cannot finish, ask the person or delegate (depth 1); 6 delegations per job. A prose answer
  without a tool call counts as the report. Same `num_ctx` as Arc, so Ollama keeps the model and
  its prompt cache loaded. Hook: five lines in `developer_tools.py` (commit `23329c4a`), off by
  default (`ToolLoopJob.delegate`), bench `--delegate`.
- `scripts/developer_docker.py` — `DockerBackend.run(workspace, argv)` returns the sandbox's
  `run_command` shape plus `backend: docker`. `docker run --rm --pull never --network none
  --read-only --cap-drop ALL --security-opt no-new-privileges --cpus 4 --memory 4g --pids-limit 512
  --user <uid>:<gid>`, project bind-mounted read-only at `/work`, `build/` read-write, host
  internals (`.earendel*`) hidden under tmpfs, image by ID only. Timeout and cancel kill the named
  container. Selection (`backend_for`): `developer-settings.json` `docker.enabled` (or bench
  `--docker`) and a pinned `docker.image` ID and the docker CLI, and the runtime is listed (default
  `python`, `node`) or the contract sets `needs_linux`. `build/app`, a macOS binary from the host's
  `rust_build`, stays in the sandbox, as do `run_check` and the mandatory checks. Hook: four lines
  in `run_argv` (commit `98f0bf98`).
- One-time setup: `scripts/setup-docker-toolchain.sh` builds `earendel-toolchain:1` from
  `packaging/docker/toolchain.Dockerfile` (Debian 13 slim pinned by index digest; Python 3.13.5,
  Node 20.19.2, GCC 14.2, make 4.4.1, binutils 2.44) and records the image ID in the settings. It
  never enables the backend and touches no other image, container or volume. Jobs never pull.

Tests: `tests/test_developer_subagent.py` (11, scripted models), `tests/test_developer_docker.py`
(14: fake docker CLI, selection, routing through the tool loop, one real container run that
checks Linux, no network, read-only sources and writable `build/`).

## Pre-registration (written before any run)

- **delegate**: quick-tier tasks `hw-sensor-frames-python`, `ml-kmeans-python`,
  `sw-csv-group-report-rust`, `sys-wordfreq-threads-rust`; Heavy `qwen3.6:35b-coding` and Medium
  `qwen3.8:27b`; each task once without and once with `--delegate`, same commit, same quiet GPU,
  through `bench/run.py --offline`. Recorded per run: outcome (hidden verifier), minutes, Arc turns,
  delegations (kind, turns, ok). One run per cell: a difference of one task is within the run-to-run
  variance seen on 2026-10-25 (the same task flipped pass/fail on Heavy), so the result can show
  whether Arc uses the tool and what it costs, not a pass-rate effect.
- **Docker**: `hw-sensor-frames-python` on Heavy with `--docker`. Success: the job's commands ran in
  the container (`docker_runs` > 0) and the hidden verifier's verdict is recorded.

## Results

_Pending: measurements start when the GPU is free._

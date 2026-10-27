# Claude inside Earendel: the matrix (environment limit vs model limit)

**Status (2026-10-27): runner on main, runs queued.** The GPU order is set by the main session; this
matrix runs after the Rust switch blocks and sessions A and C. Every row of a column set runs on one
main commit, the one current when the block starts (it includes session A's environment fixes and
Medium time limits); the table names each row's commit.

## What each column means

| Column | Who acts | Host steps (brief, acceptance, review) | Limit it measures |
|---|---|---|---|
| Claude in Earendel | headless Claude Code agent (`bench/tools/claude_actor.py`, model id per row) | local Heavy | the **environment**: what a capable model achieves with exactly Arc's tools, brief and gates |
| Heavy | `qwen3.6:35b-coding` | local Heavy | the model |
| Medium | `qwen3.8:27b-q4_K_M` | local Heavy | the model |

Reading a row: Claude PASS and a local model FAIL → the environment is enough, the gap is the
model's. Claude FAIL → the environment or the task blocks even a capable model; its `gaps.md` says
where. The Claude column is a diagnostic, never Arc's score (Earendel stays offline).

## Method

- Same job, same verifier: the app's developer job through `bench/tools/earendel_bridge.py`; the
  task's hidden verifier runs afterwards on the delivered project (bench/run.py's `run_task`).
- The agent's tools are restricted by the CLI, not by instruction: `claude -p --tools ""
  --restricted --strict-mcp-config --mcp-config <ours> --permission-mode dontAsk`, so the session has
  no shell, file or web tool, only `show`, `reply` and `write_gaps` (MCP server in `claude_actor.py`).
  Checked on Claude Code 2.1.283: the session is offered exactly those three tools. Bash allow-rules
  alone were not enough (Claude Code still auto-allows commands it deems read-only, such as `echo`
  and redirects into the working directory); `--safe-mode` drops `--mcp-config`.
- Audit: after each run the agent's stream (`agent-stream.jsonl`) is parsed; a session offered any
  other tool, or any tool use outside the three, records the run as `invalid` (kept, not counted).
- Prompt: the situation text of the manual runs (README "Method"), with the two shell commands
  replaced by the three tools. Turn budget as Arc; per-turn limit 1 h, wall limit 6 h, as pre-registered.
- One run per task and column; a rerun only for an invalid run or a harness error.

## Matrix

Generated with `bench/tools/claude_matrix.py --commits <commits of the block>`.

| Task | Claude in Earendel | Heavy | Medium |
|---|---|---|---|
| *15 quick tasks* | pending | pending | pending |

## Gaps reported, by cause

Pending the runs. Each gap from the agents' `gaps.md` will be checked against the code and classed
as **environment** (tool, documentation, error message, host rule, brief) or **model** (a gap a
better model fills by itself), with the rows where it cost a result.

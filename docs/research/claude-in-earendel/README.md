# Claude inside Earendel — what the environment lacks (2026-10-25)

## Question

When Arc fails a task, is the model (local Qwen) too weak, or does Earendel's environment lack
something: a tool, documentation, an example, a clear error, a host rule that blocks without reason?
The founder asked for a true experiment: a capable outside agent leaves its own world, enters
Earendel, works only with what Arc has, and reports what was missing.

## Method

- **Bridge** (`bench/tools/earendel_bridge.py`, tests `tests/test_earendel_bridge.py`): the app's own
  developer job (`developer_runtime.developer_job_class` through `bench/run.py`'s routing: tool loop,
  brief first, acceptance by execution, reviewer v2, real workspace and sandbox). Only the actor's model
  call is replaced: the job writes what the model would receive (system prompt and opening on the
  first turn, then only the new messages, plus the tool schemas) to `exchange/request-N.json`; the agent
  answers `exchange/reply-N.json` in the model's shape. Every host step (brief, acceptance spec,
  review) still runs on the local Heavy model, as in the app.
- **Agent**: a fresh Claude subagent per task. Its prompt states only its situation: it is the
  developer inside this job, it acts only through the bridge's `show`/`reply` commands, it has no web,
  no other tools, no knowledge of the bench, verifier, reference or Arc's earlier runs. At the end it
  lists everything it needed and did not have, with the moment it happened.
- **Audit**: the subagent's transcript is scanned; any command other than the bridge's and writing
  its own reply files, any read of the task folder, `bench/gate/`, verifiers or earlier evidence, or
  any help from the experimenter invalidates the run (recorded, not counted).

## Pre-registration (written before any run)

| Task | Kind | Why | Arc (Heavy) so far |
|---|---|---|---|
| `sw-csv-group-report-rust` | command-line, L2 | Heavy's code failed the hidden verifier on its merits | verifier FAIL 3/3 (2026-10-24, 2026-10-25 ×2) |
| `ml-kohonen-screen-colors-v2` | Rust window app reading the screen, L4 | the founder's own flagship request: a Kohonen network, the host's macOS kit, observe_app | u04 (same request) failed 2/3 since 2026-10-18; v2 never passed |

- **Success**: the task's hidden verifier PASS on the delivered project, after the job's own finish
  pipeline accepted it (job ok).
- **Budget**: the actor's turn limit is the same as Arc's (`MAX_TURNS` 80). The wall-clock limit is
  raised to 6 h (the agent thinks between turns far longer than the local model; recorded, not hidden).
  The per-turn limit is 1 h.
- **Gap**: anything the agent reports needing and not having, checked afterwards against the code
  (real or already available) and classified: tool, documentation, example, error message, host rule,
  or model-only (a gap a better model fills by itself).
- **Order**: the CSV task first, then the window app. Runs start only when no other model job runs.

## Runs

(to be filled after the runs, with the audit, the verifier verdicts and the gap list)

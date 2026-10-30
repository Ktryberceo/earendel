# Python left in the app (2026-10-30)

Earendel is Rust: there is no Python rollback host. Branch `ai/drop-python-host` removed the frozen
Python host from the bundle, the `EARENDEL_HOST=python` switch and its launcher code. This file lists
every `.py` the final7 bundle (`Contents/Resources`, 54 files) shipped, who used it at run time on
the Rust path, and what happened to it. Since `ai/python-rest` the only Python the app runs is the
chat's.

Classes: **a** frozen host only; **b** still called by the Rust app (by mac-setup.sh, Swift or the
host); **c** chat side (Open WebUI is Python, so these stay); **d** a helper seeded into the
person's projects.

## Inventory

| File | Class | Who used it on the Rust path | Now |
|---|---|---|---|
| task_loop.py | a | mac-setup.sh `EARENDEL_HOST=python`; its name marked the scripts folder (`app.rs`, `scripts_dir`) and its bytes made the host's revision | removed; the marker is `write_file_tool.py`, the revision is `earendel-host revision` |
| literal_input.py, heavy_model.py, chat_agent.py, chat_commands.py | a | only the revision hash | removed (Rust: `literal_input.rs`, `heavy_model.rs`, `chat_agent.rs`, `chat_commands.rs`) |
| chat_context.py | a | the revision hash; imported by pin-chat-models.py | removed (Rust: `chat_context.rs`) |
| rea_contract.py, rea_adapter.py, rea_job.py | a | the revision hash (`rea_job.rs` embeds the repository copies at compile time) | removed |
| prepare-rea-tools.py | a | nothing | removed |
| developer_brief, _data, _workspace, _jobs, _context, _python_diagnostics, _review, _review_v2, _tools, _settings, _runtime, _projects, _preview, _sessions, _api (.py) | a | only the revision hash | removed (Rust ports in `host/crates`) |
| developer_subagent.py | a | nothing (subagents run in Rust, `host/crates/job/src/developer_subagent.rs`) | removed |
| developer_docker.py | a | nothing (Python-only backend, off by default) | removed; the Docker backend is not available |
| developer_acceptance, _checker, _variants, _memory, _skills, _skill_learning (.py), skill_usage.py | a | nothing at run time (`developer_skill_learning.py` still writes `bench_shingles.json` at build time) | removed from the bundle |
| installer_io.py | a | nothing (the installers it served were removed earlier) | removed |
| resident_model.py | b | mac-setup.sh `ensure_resident` (`python3 resident_model.py hold`); `turns.rs` noted the chat model only when the file existed | ported: `earendel-host resident hold`, started by `earendel-setup mac-setup spawn-resident`; the note no longer depends on the file |
| prepare_models.py | b | mac-setup.sh with the Ollama engine | ported: `earendel-setup prepare-models` under both engines |
| pin-chat-models.py | b | mac-setup.sh `pin_chat_models` | ported: `earendel-setup pin-chat-models` |
| setup-runner.py, setup_diagnostics.py | b | Swift `runPreparation` (`python3 setup-runner.py mac-setup.sh`) | ported: `earendel-setup setup-runner` (same output protocol) |
| runtime_diagnostics.py | b | Swift `exportRuntimeArchive` | ported: `earendel-host diagnostics export --destination D` |
| portable_verification.py | b | Swift verification window, Export | ported: `earendel-host verification export --run-id ID --destination D` |
| backup-state.py, backup-extract.py | b | `backup.sh`, `restore.sh`, `backup-common.sh` (the Docker stack's backup, run by hand; the window's backup is `earendel-setup backup`) | ported (branch `ai/python-rest`): `earendel-setup backup-state`, `backup-extract`, `check-backup`; removed from the bundle |
| write_file_tool.py, see_image_filter.py, context_budget.py, reasoning.py, calculator.py, rea_intent.py, developer_intent.py, frontend_prototype.py, file_contract.py | c | pinned into Open WebUI as its tool and filters by the host (`pins.rs`) and by `earendel-setup pin-chat-models`; they import each other at top level | kept |
| developer-support/leggi_dati.py | d | copied into the person's projects for Arc's programs | kept |

Outside this list, the chat bundle keeps `open-webui/serve.py` and `earendel_tabular.py` in its
`site-packages`, and the Python runtime (`python/`) for them and for Arc's programs.

## The rest, ported for final9 (branch `ai/python-rest`)

| What | Where | Now |
|---|---|---|
| Detached host start (RUSTLAUNCH heredoc) | mac-setup.sh `ensure_task_loop` | `earendel-setup mac-setup spawn-detached LOG PIDFILE earendel-host`; the shell passes `EARENDEL_PYTHON` (`command -v python3`) and `EARENDEL_PYTHON_VERSION` (printed by the toolchain check) |
| Detached engine start (ENGINELAUNCH heredoc) | mac-setup.sh `ensure_engine` | `earendel-setup mac-setup spawn-detached LOG - earendel-engine serve` |
| Docker stack backup and restore: backup-state.py, backup-extract.py, check-backup.py and five heredocs | backup.sh, restore.sh, check-backup.sh, backup-common.sh | `earendel-setup backup-state`, `backup-extract`, `check-backup` and `backup-stage manifest\|contents\|format\|compare`; the scripts find `earendel-setup` through `earendel_setup` (EARENDEL_SETUP, beside the scripts, the checkout's build, the installed app) |
| Toolchain check (`sys.version_info >= (3, 10)`) | mac-setup.sh start | stays: it checks the interpreter the chat and Arc's programs use, and prints its version |

Not verified here: a real Docker backup and restore round trip with the ported steps (the Rust
functions have unit tests; the scripts' wiring is checked by `tests/test_backup_paths.py`). Inside
the Qdrant count, `backup-state` still runs `python` in the Open WebUI container: that is the
container's Python, not the app's.

`tests/test_bundle_modules.py` is the ratchet: it fixes the Python the bundle ships (the chat side
only) and the `python3` lines left in mac-setup.sh (the interpreter on PATH, the toolchain check and
its location), and refuses any inline Python program there; `tests/test_backup_paths.py` refuses
`python3` in the backup scripts.

The repository still holds the frozen host's sources and their Python tests as history.
Deleting them is a separate cleanup: the chat-side files import nothing from them at top level
(`reasoning.progress_of` imports `runtime_diagnostics` inside the function; only the Python host
called it).

# A sandboxed /bin/sh for run_command (2026-10-24/25)

Question: across 32 saved jobs on this Mac, Arc tried ordinary terminal commands 28 times inside
project jobs (mkdir 11, cat 5, ls 2, echo 2, mv, rm, sed, grep, cp, printf, `PORT=8080 …` twice)
and every one was refused with `command_not_allowed`, one model turn each. Claude Code's main tool
is a real shell. Should Arc's be one too?

## What changed (commit `23807466`, branch `ai/shell-run-command`)

- `Workspace.run_shell(line)`: the line through sh in run_command's own sandbox (deny default, no
  network, reads only the project and system folders, writes only `build/` and its private
  temporary folder). Its PATH is a host-made folder in `.earendel/` (never writable by the
  sandbox) with links to the run_command programs and 76 Unix tools from `/bin` and `/usr/bin`
  (`SHELL_TOOLS`); exec is allowed only for those paths, the shell itself and `build/`.
  pbcopy, osascript, open, say, curl are not on it. The interpreter is zsh in sh emulation
  (`SHELL_COMMAND`) since the fix below; the first three shell runs used macOS `/bin/sh`. A copy of such a program under `build/` can
  start but reaches no other app (Apple Events and Mach lookups stay denied; tested).
- Sources still change only through `write_file`/`apply_edit`: a shell write outside `build/`
  fails with "Operation not permitted" and the tool loop adds a one-line note saying so.
- A program the shell cannot find or start returns `command_not_allowed` with the list of
  available programs.
- The tool loop sends to the shell anything that is not one allowlisted program with plain
  arguments; a plain `python3 main.py x.csv` keeps the old direct path (`python -I`, argument
  checks). Recorded runs (real-input check, rerun after an edit) replay through the same path.
- The leftover sweep now reads each process's executable with `proc_pidpath`: after
  `posix_spawnp` (`subprocess.Popen(['sleep', …])`), `ps -o comm=` shows only `sleep`, so a
  detached Unix tool would have kept the output pipes open (found by the boundary test).
- `bench/run.py --no-shell` gives the job exactly the previous tool description and system
  prompt, for the comparison below. The run_command description grew from 333 to 456 characters.

Tests (red first, then green): `tests/test_developer_workspace.py` (`test_shell_*`: a pipe, writes
only in `build/`, no reads or writes outside, no network, pbcopy/osascript/open/curl/bash refused
with the available list, a copied osascript cannot reach Finder, input validation, leftovers
swept) and `tests/test_developer_tools.py` (shell through the tool loop, refusal note, the
`--no-shell` job unchanged, short generic description).

## Measurement

Heavy (`qwen3.6:35b-coding`, GGUF q4_K_M) as actor and reviewer, `bench/run.py --loop tool
--offline`, same commit for both arms, arms alternated per task, one model job at a time (each run
started only after 5 minutes without other Ollama requests). Evidence:
`output/bench/2026-10-24/` and `2026-10-25/` in the primary checkout; per-run counts from
`bench/tools/command_use.py`.

| Task | Arm | Outcome | Minutes | Turns | Commands | Through sh | Refused |
|---|---|---|---:|---:|---:|---:|---:|
| sw-ini-to-json-python | shell | fail: accepted, verifier FAIL (nested sections) | 46.7 | 67 | 32 | 26 | 0 |
| sw-ini-to-json-python | no shell | fail: turn limit (code passes the verifier) | 37.6 | 80 | 54 | – | 10 |
| sw-csv-group-report-rust | no shell | fail: turn limit, verifier FAIL | 21.0 | 80 | 25 | – | 2 |
| sw-csv-group-report-rust | shell | fail: turn limit, verifier FAIL (same defect) | 26.6 | 80 | 31 | 31 | 0 |
| hw-can-dbc-decode-node | shell | **pass** | 41.2 | 43 | 26 | 26 | 0 |
| hw-can-dbc-decode-node | no shell | fail: 60-min deadline, verifier FAIL | 60.0 | 61 | 36 | – | 3 |
| sys-video-clips-python | no shell | fail: accepted, verifier FAIL (empty clip) | 38.7 | 73 | 35 | – | 3 |
| sys-video-clips-python | shell | **pass** | 25.1 | 43 | 24 | 23 | 0 |

Totals over the 4 pairs: passes 2 of 4 with the shell, 0 of 4 without; refused commands 0 vs 18;
turns 233 vs 294; wall time 139.6 vs 157.3 minutes; 113 command lines with the shell, 106 of them
through sh. The last shell run used zsh in sh emulation and the merged branch (`3125b476`, main's
0.2.19 changes, which act only on continued turns); the other seven ran on `23807466`.

How Arc used it: in the shell arms most lines were the program itself with `2>&1 | head/tail`,
`; echo "exit: $?"`, comment lines before the command, `printf … | build/app` and here-documents.
Seven results carried the sandbox note (writes to `/tmp`, `rm`/`mkdir` of project files,
`py_compile` writing `__pycache__`); no line asked for a program missing from the PATH.

Defect found in the runs: macOS `/bin/sh` (bash 3.2) writes here-documents to `/tmp` whatever
`TMPDIR` says, so `cat > build/x <<'EOF'` failed with "cannot create temp file for here
document" (1 failed line in the 3 shell runs). Fixed before the last shell run: the interpreter is
zsh in sh emulation, which takes the folder from `TMPPREFIX` (the run's private temporary folder)
and also accepts `[[ ]]`; regression test `test_shell_here_documents_work_without_writing_tmp`.
`dash` was the other candidate (pipes for here-documents) but refuses `[[ ]]`, which models write.

## Reading

One run per arm and task, so the pass difference (2 vs 0) is suggestive, not proven: the ini
no-shell run wrote correct code and ran out of turns, the CAN no-shell run ran out of time. What
the data shows without that noise: the shell removes the refusals (18 → 0) without new failure
modes, no task scored lower with it, and the shell arms used 61 fewer turns and 18 fewer minutes
in total. The two passes with the shell finished in 43 turns each.

Decision: the shell stays on (the bench subset does not score lower). Still open: a larger sample,
and the native chat with unseen requests (AGENTS.md §4) before calling it a release change.

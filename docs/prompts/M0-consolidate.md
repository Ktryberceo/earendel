# M0 — One trunk, one command to verify

Use with [continue.md](continue.md). Tasks M0.1–M0.3 in ROADMAP.md.

<context>
Until 2026-10-17 work happened on many branches and worktrees. `main` is 249 commits
behind. The newest code is on two branches:
- `claude/rust-screen-release` (worktree `~/.codex/worktrees/ear-104-i01/earendel`):
  release 0.1.25, the new AGENTS/ROADMAP/LEARNINGS/bench/prompts, the archive move.
- `claude/heuristic-chandrasekhar-326356` (worktree
  `~/Repos/Formray/earendel/.claude/worktrees/heuristic-chandrasekhar-326356`, session
  `local_a7c8146e`): the tool loop, reviewer v2, Goose comparison, review benchmark. It
  contains the 0.1.25 commits but not the reorganization.
The primary checkout `~/Repos/Formray/earendel` is on `codex/ear-104-rea-contract` with
uncommitted changes and untracked files left by Codex (copies of roadmap/docs, evidence
under `output/`, `.serena/`). Other old `codex/*` branches exist.
</context>

<decisions_already_made>
- Trunk is `main`. All old branches are kept, none deleted.
- Nothing uncommitted may be lost: snapshot it in a WIP commit on its own branch first.
- `output/` holds local evidence; it should be git-ignored from now on, never deleted.
</decisions_already_made>

<task>
M0.1 belongs to session `local_a7c8146e` while it is running; do not edit its worktree.
When its final report exists, do M0.2 and M0.3:

M0.2 Consolidate
1. In the primary checkout: `git add -A` and commit the existing changes on
   `codex/ear-104-rea-contract` as `chore: snapshot Codex working copy before consolidation`
   (ignored files stay ignored). Record the commit SHA in PROGRESS.
2. Check whether `main` is an ancestor of `claude/rust-screen-release`; fast-forward `main`
   to it if so, otherwise merge it with a merge commit.
3. Merge `claude/heuristic-chandrasekhar-326356` into `main`. Resolve conflicts in favour
   of the reorganization for ROADMAP.md/AGENTS.md (carry over that branch's results and
   learnings into ROADMAP, LEARNINGS and bench/results.jsonl) and in favour of that branch
   for code.
4. Add `output/` to `.gitignore` (files stay on disk).
5. Switch the primary checkout to `main`. Verify the running app and Docker stack do not use
   files from the repository before switching (`docker inspect` mounts); if they do, record it
   and switch only when it is safe.

M0.3 Verify command
Write `scripts/check.sh`: Python suites from `tests/`, the root-only modules
(`python3 -m unittest tests.test_developer_data`), and every `tests/test_*.cjs` with node;
bytecode disabled; non-zero exit on any failure; a one-line summary per suite.
</task>

<done_criteria>
- `git -C ~/Repos/Formray/earendel branch --show-current` prints `main`, working tree clean
  apart from ignored files.
- `main` contains both branches' commits (`git merge-base --is-ancestor`).
- `scripts/check.sh` exits 0 on `main`; AGENTS.md references it.
- ROADMAP Now: M0 done, M1 active, M1.1 next. PROGRESS and LEARNINGS updated.
</done_criteria>

<when_to_stop>
If a merge conflict touches code whose correct resolution you cannot verify with tests,
keep the M0.1 branch's version, record the conflict in LEARNINGS and continue.
</when_to_stop>

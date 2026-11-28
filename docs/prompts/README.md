# Prompts

| File | When to use |
|---|---|
| [continue.md](continue.md) | **Always.** The universal prompt for any AI session on Earendel |
| [next-session-2026-11-27.md](next-session-2026-11-27.md) | The state after the first alpha and what is open |
| [pre-public-2026-11-29.md](pre-public-2026-11-29.md) | **Next.** What to close before the repository becomes public |
| [refactoring-rust.md](refactoring-rust.md) | Resuming the refactoring of the Rust host (R0 done on its branch, not merged) |
| [M0-consolidate.md](M0-consolidate.md) | M0: one trunk, one verify command |
| [M1-agent-core-and-bench.md](M1-agent-core-and-bench.md) | M1: default agent loop, Arc Bench v1, release 0.2.0 |
| [M2-offline-environment.md](M2-offline-environment.md) | M2: mirrors, toolchains, offline docs |
| [M3-M9-later-milestones.md](M3-M9-later-milestones.md) | Briefs for M3–M9, refined on activation |

Prompts follow Anthropic's prompting guidance: clear direct instructions, the reason behind
each rule, XML sections (context, objective, files to read, tasks, how to work, when to stop,
done criteria), executed verification, and a short final report. Re-read the current guide
before writing or rewriting one:
<https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices>.

Prompts for local models inside Earendel (developer instructions, reviewer) live in code and
are measured by Arc Bench; change them only with a bench run before and after.

Superseded session prompts are in [../archive/prompts-2026-11/](../archive/prompts-2026-11/).

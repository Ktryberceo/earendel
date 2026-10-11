# Rust check identity,2026-10-11

Actual preserved Light U01 steps2/4 run equivalent rust_build/rust_test default and main.rs checks more than once. Workspace.check_identity normalizes Node/Python test paths only; Rust aliases retain raw path identities. This proves redundant work, not a cause of model compiler or behavioral failures.

The bounded correction derives an immutable identity from the complete command sequence after existing source/path/prerequisite admission. Build and test, different entrypoints and invalid inputs remain distinct. Identity lookup never executes, grants permissions or caches admission. No prompt, SDK, generated game/tests, settings, limits or acceptance change.

Four new methods cover real job execution with one build and one test, exact source binding, full command sequence equivalence, distinct profiles/entrypoints, missing tools, invalid paths and changing symlink/binary admission. Specialist legacy-raw RED reproduction is reported separately. Targeted20/20 PASS6.779s, zero skips; configured host discovery745/import-errors0. Root first discovery used the wrong system interpreter yielding644; that was a preflight assertion, not a run of the test suite. Full qualification is not yet run. Existing qualified8bb49dc app remains immutable; Medium original U01 continues there.

[Targeted results](../../../../output/ear-102/rust-check-identity-dev-2026-10-11/targeted-summary.json), [log](../../../../output/ear-102/rust-check-identity-dev-2026-10-11/targeted-tests.log). ROADMAP.md owns D01 state and next action; stable0.1.21 unchanged.

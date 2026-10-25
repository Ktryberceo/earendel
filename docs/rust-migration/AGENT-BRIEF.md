# Brief for agents working on the Rust migration (read completely before starting)

You are one of several agents porting Earendel's Python host (`scripts/*.py`) to Rust on branch
`rust/migration`, in the worktree `/Users/user/Repos/Formray/earendel/.claude/worktrees/rust-migration-4aef34`.
Other agents work **in the same folder at the same time** on other modules. Read first:
`AGENTS.md` (project rules), `docs/rust-migration/STATE.md` (decisions D1–D5), the analysis
`docs/research/rust-migration/README.md` §2.2 (pitfalls) and §4 (test strategy).

## The goal: behaviour parity, proven by the unchanged Python tests

The Python implementation and its tests are the specification. A module counts as ported when the
**unchanged** Python test modules that exercise it pass with its functions replaced by Rust:

    cd tests && EARENDEL_AGENT_OFF=1 PYTHONDONTWRITEBYTECODE=1 /opt/homebrew/bin/python3 rust_port/shim.py --count --port <module> <test_module>...

`shim.py` replaces each function listed in `tests/rust_port/specs/<module>.py` (`SPEC`) by a proxy
that sends the bound arguments as JSON to `earendel-core-bridge`, which calls
`host/crates/core/src/<module>.rs::bridge(function, params, state)`. `--count` shows how often
each Rust function was called: a function with 0 calls is not proven by those tests; add a
differential/property test against Python for it (see `tests/rust_port/regex_diff.py`).
See `host/crates/core/src/developer_intent.rs` + `tests/rust_port/specs/developer_intent.py`
as the worked example (31 + dependent test modules pass against Rust).

## Rules

- **Own only your files** (listed in your task). Never edit another module's files, `lib.rs`,
  `modules.rs`, `bridge.rs`, `shim.py`, `ported.py`, `scripts/*.py`, `tests/test_*.py`,
  `scripts/check.sh`, `Cargo.toml`/`Cargo.lock` (unless your task says so). If you need a shared
  change (a new crate, a `pycompat` helper owned by someone else), write it in your final report.
- **Never weaken, skip or edit a Python test.** If a test cannot be run through the bridge (it
  patches internals, needs object identity), write an equivalent Rust `#[test]` or a differential
  test, and record the mapping in your report (Python test id → Rust test / differential).
- **Do not commit, stash or switch branches.** The lead reviews and commits your files.
- Build with your own target dir so agents do not block each other:
  `cd host && CARGO_TARGET_DIR=<your scratch>/target cargo build --release -p earendel-core-bridge`
  and run the shim with `EARENDEL_CORE_BRIDGE=<your scratch>/target/release/earendel-core-bridge`.
  Also run `cargo test -p earendel-core <your module>` and `cargo clippy` on your files.
- Python semantics to keep (they decide routing, prompts and hashes): use `pycompat::re` (`pyre!`
  macro) for every Python regex, `pycompat::text` for `len`/slices (code points), `split()`,
  `strip()`, `casefold`, `sha256_hex`; `pycompat::json::Dumps` for any JSON whose bytes are
  hashed, counted or sent; `serde_json::Map` keeps insertion order (use `shift_remove`, never
  `remove`, to keep Python dict order); `crate::py` for truthiness and `dict.get`.
- Port line by line, keep the Python docstrings/comments as Rust doc comments, keep names.
- Writing files: the Write tool may turn `\uXXXX` text into the character itself; write
  non-ASCII characters literally or as Rust `\u{...}` and check with grep after writing.
- No network at run time, no model calls, no GPU. When Python reference code runs in a harness,
  block 127.0.0.1:11434 at the socket level (`asyncio.open_connection`, `socket.create_connection`),
  as `tests/rust_port/task_loop/run_python.py` does: `chat_turn` and `thinking_supported` hard-code
  the port, and redirecting only urllib once let a real brief request reach the GPU. Set
  `EARENDEL_TEST_ISOLATION=1` for Rust code under test. Licenses: MIT/Apache/BSD only.
- Never delete or move files you did not create. Scratch files go in your scratchpad.

## Final report (keep it short)

Files written; per function: tests passed through the shim (counts), differential tests added;
Python tests that could not run through the bridge and their Rust equivalents; behaviour
differences found (with the input), shared changes you need, and anything left undone.

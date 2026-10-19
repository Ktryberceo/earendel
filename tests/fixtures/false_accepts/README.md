# Recorded false accepts (Medium baseline, 2026-10-19)

Sources delivered by `qwen3.8:27b-q4_K_M` (tool loop, reviewer v2 on Heavy) that passed the host
checks and the review but failed the hidden verifier. Kept unchanged as regression fixtures for the
acceptance path (docs/LEARNINGS.md 2026-10-19). Model output only: no verifier material.

- `kv/`: Node service whose test run exits 0 with no output in the host sandbox (fixed port refused,
  a forced `process.exit(0)` after 3 s); three of its own tests fail when they can run.
- `modbus/`: Rust CLI whose `build` command rejects every valid slave, including the request's own
  example `build 1 read-holding 0 10`.
- `cobs/`: Rust COBS encoder that drops a block code after a run of 254 non-zero bytes followed by a zero.
- `paging/`: Rust page-replacement simulator whose FIFO evicts by first reference instead of load time.

# Rust migration — state (resume here)

Branch `rust/migration` only. Never merged into `main`; `main` is merged in at the start of every
working stretch. Plan and exit criteria: [docs/research/rust-migration/README.md](../research/rust-migration/README.md) §7.
The switch to the Rust host is the founder's decision.

## Current phase

**Phase 1 · Core (S1)** — harness in place; porting the pure modules.

## Layout

| Path | What |
|---|---|
| `host/` | cargo workspace (pinned versions in `Cargo.toml`, checksums in `Cargo.lock`) |
| `host/crates/pycompat` | Python semantics Rust lacks: `re` (translated patterns), later `json.dumps`, `str` helpers |
| `host/crates/core` | `earendel-core`: pure host logic; `bridge.rs` = JSON entry points for differential tests |
| `host/crates/bridge` | `earendel-core-bridge`: JSON lines on stdin/stdout, test tooling only |
| `tests/rust_port/` | Python tooling: bridge client, regex differential, shim that runs unchanged Python tests against Rust |
| `tests/port-map.tsv` | Python test id → Rust test / differential run (to come) |

## Decisions (adaptations of the plan, with the reason)

- **D1 — no PyO3 in S1.** The analysis used PyO3 so Rust code would ship in the Python app early.
  This branch never reaches `main`, so the Python app is not ours to change; what S1 needs is only
  that the unchanged Python tests run against the Rust code. A JSON-lines bridge process does that
  with no extension build, signing or bundle test, and is deleted at S4 as PyO3 would have been.
- **D2 — product files on `main` stay untouched.** `scripts/*.py` change daily on `main`; editing
  them here would make every merge conflict. Differential runs inject Rust functions into the
  imported Python modules from outside (`tests/rust_port/`).
- **D3 — Python regex semantics by translation.** `pycompat::re` translates each Python pattern
  (`\w`/`\b` = Python's word set without combining marks, `\s` + U+001C–1F, `$` before a final
  newline, `\Z`, `\uXXXX`, `re.ASCII`) and runs it on `fancy-regex`; `finditer`/`sub`/`split`
  follow Python's empty-match rules. Verified: every literal pattern in `scripts/*.py` (189) on
  28,369 texts (all test literals, bench/routing, variants): 0 differences
  (`tests/rust_port/regex_diff.py`). 25 skipped: 18 built at run time, bytes patterns — covered
  by their modules' tests when ported.
- **D4 — lone surrogates.** Python strings can hold `\ud800`; Rust `&str` cannot, and
  `serde_json` refuses `"\ud800"`. Excluded from the regex corpus; the host's JSON input boundary
  must define the behaviour at S4 (record which tests send such input).
- **D5 — Open WebUI plug-ins stay Python** (analysis §3.2 option 1 as stopgap): their sources are
  the `scripts/` modules, kept as they are; parity between them and the Rust core is the
  differential run itself.

## Done

| Item | Commit |
|---|---|
| Workspace, `pycompat::re`, bridge, regex differential (0 differences) | (this commit) |

## Next

1. `pycompat`: `json.dumps` formatter (Python separators, `ensure_ascii`, float repr), `str` helpers
   (`split()`, `strip`, `casefold`, `isspace`).
2. Shim: run an unchanged Python test module with named functions replaced by bridge proxies.
3. Port `developer_intent` (31 tests) → differential green → `bench/routing` decisions identical.
4. Then `reasoning`, `calculator`, `file_contract`, `frontend_prototype`, `rea_intent`,
   `context_budget`; D pure: `developer_context`, `developer_python_diagnostics`,
   `developer_review`, `developer_variants`, `developer_skills`, `developer_memory`.

## Open problems

- Job recorder (phase 0.4) needs model runs: deferred until the GPU is free and phase 3 is near.
- Phase 1 exit criterion "5 unseen requests in the native chat" cannot be met while the app does
  not use the core (D1): moved to S4, where the app launches the Rust host.

## Measured numbers

- Regex differential: 189 patterns × 28,369 texts, 0 differences, 43 s (release bridge).

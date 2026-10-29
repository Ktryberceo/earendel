# S1 re-measured on rust/migration 27b0f200 (2026-10-29)

Rule: docs/rust-migration/STATE.md, "Switch at 90 %". A test counts when it is green with Rust
reached in a run, or it is a rust_test/scenario row whose native proofs exist (rust_proofs_check)
and pass (cargo_tests). Denominator: tests/port-map.tsv minus the plugin rows.

| Step | Result |
|---|---|
| cargo_tests.py (default TMPDIR) | 572 / 572, 0 failed alone |
| rust_proofs_check.py | 124 rust_test rows, 0 proof names missing |
| run_all.py --jobs 5, CPython 3.12.14 (copy of the rc3 bundle's, earendel-migrate in bin), scratch HOME | Python 1,433 pass, ports 1,387; 46 pass on Python and fail with ports (32 rust_test, 14 python_only) |
| Rust lead's snippet (count.py) | 1,229 / 1,415 = 86.9 % (strict, green with Rust reached: 1,150 = 81.3 %) |
| rust_test/scenario rows on their native proofs | 1,261 / 1,415 = 89.1 % |
| + 9 test_earendel_mcp via mcp/run_tests.py (9/9 OK, 11 Rust servers, 4 jobs via Rust) | **1,270 / 1,415 = 89.8 %**, target 1,274 |
| 7 other shim rows run_all does not route (developer_tools ×2, environment_gaps ×2, skill_learning ×3), each alone in its runner (one.py) | all pass, **0 Rust calls** (port map: `pure`), so not counted |

Not met by 4. The 10-27 "1,271 / 1,410" counted port-map statuses, not a run (Rust lead).
The Application Support warning of run_all came from the running rc4 app (Postgres data, live
events.jsonl, Python 3.12.14), not from this run.

## Re-measured on rust/migration dd79c4e4 (the switch commit)

dd79c4e4 changes no Python code: 9 test_earendel_mcp rows become `scenario` (proven by
`mcp/run_tests.py` against `earendel-host mcp`), and 6 of the 7 `pure` rows become `rust_test`
with native Rust tests asserting the same property in the host. NoLiveOllama stays `shim`.
Rule (main session, 2026-10-29): the one recorded on 10-26 in STATE.md, "rows whose named Rust
proofs exist and pass" for rust_test/scenario rows; shim rows only with Rust reached.

| Step at dd79c4e4 | Result |
|---|---|
| cargo_tests.py | 578 / 578, 0 failed alone |
| rust_proofs_check.py | 130 rust_test rows, 0 names not found |
| mcp/run_tests.py | 9 / 9 OK, 11 Rust servers, 22 exchanges, 4 jobs via Rust |
| run_all.py --jobs 5, 3.12.14, scratch HOME | 46 pass on Python and fail with ports (same 46: white-box/fault-injection rust_test rows, DelegateTests python_only) |
| **S1, recorded rule** | **1,276 / 1,415 = 90.2 %** (target 1,274) |
| without native credit for rows failing with ports | 1,244 = 87.9 % |
| strict, Rust reached in this run | 1,150 = 81.3 % |

Not proven under the rule: 138 python_only rows and 1 shim row (NoLiveOllama, 0 Rust calls).
Subagents (`developer_subagent`, DelegateTests: "'Job' (Rust) cannot set attribute 'delegate'")
and the Docker backend are not in the Rust host: Python only, both off by default.

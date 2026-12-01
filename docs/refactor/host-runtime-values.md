# Values crossing the developer runtime

The production host still passes native Rust objects through a table. In
`host/src/task_loop/runtime_env.rs` (under `host/crates/`), `turn_ref`, `task_ref` and
`trace_ref` register the object and return a tagged reference. Reads and writes go back through
`Env`, and `Env::same` compares identities. Substituting JSON object equality would change who can
release or stop an active job. The native environment sets `Global::native` to true; replacement
globals in the runtime protocol are a separate path from these production object references.

| Boundary | Observable behaviour to preserve |
| --- | --- |
| Persisted job receipts | A JSON map uses string keys. A tagged dictionary may have other keys and selects its first matching key. Missing fields are null for `dget` and raise `KeyError` for `ditem`. Support and review receipts emit a fixed field order. The owned runtime’s defaulted getter historically uses its default for a tagged dictionary, including when a matching pair exists. |
| Saved Open WebUI history | Each of the chat, history and messages must be an ordinary object. A present null, list or tagged dictionary raises the existing `setdefault` error. A missing history/messages field creates an empty map. A conflicting user precedes an unhashable assistant ID, which precedes a missing parent. Once checked, messages can be borrowed from the loaded chat. |
| Callback and job values | The adapter accepts native JSON and bridge encodings of tuples, bytes, dictionary pairs, Unicode code units and special floats. `jobs_py::truthy` tests the underlying contents, including empty tagged bytes and tuples. Status comparisons accept numeric equivalents. Progress from `clean_job_progress` has a narrower shape, an empty map or one with a phase. |
| File and HTTP bytes | Tagged paths and byte strings carry different operations and errors. The record writer uses the existing JSON encoder, UTF-8 bytes, indentation, and private atomic replacement. Authenticated chat requests and replay compare stored identifiers and hashes. The codec also translates malformed JSON, Unicode errors and bounded file errors into the runtime’s exception classes. |

The retained reference operations are used in worker cancellation, activity release, ownership checks
and replay. Replacing them requires typed producer and consumer changes across `Env`,
`task_loop/runtime_env.rs` and the job runtime. The chat/plugin Python and native Swift app are
outside this boundary.

The native HTTP adapter still encodes its byte payload into a tagged binary value before returning
to the runtime. Replay and upload read the bytes back to compare hashes; changing that interface
touches the file-delivery paths. Cancellation and activity state also flow through ordinary turn
maps and callable overrides; values entering there still need truth checks for their actual type.

## Local measurements

- Comparison against `92580c7a1`: 252 combinations of ordinary and tagged receipt inputs produced
  the same serialized output for each of the two projections (504 comparisons). The committed
  `legacy_tagged_receipts_keep_the_first_matching_key_and_the_wire_order` test covers duplicates and field order.
- In the extracted admission code (`fc6d30f96`), expanding its eight stages preserved the order of
  81 runtime/environment calls, 120 adapter calls, 218 string literals, seven HTTP statuses and
  sixteen direct error constructors. This was a source comparison.
- Against that extraction, 2,640 histories and identifier combinations produced identical JSON or the
  same runtime error in the borrowed validation path. For a history of 1,000 messages each containing
  1,024 ASCII payload bytes, allocations during validation fell from 1,615,713 to 15 bytes. These are
  cumulative allocation sizes measured in the isolated validator, excluding fixture construction,
  comparison, serialization and I/O. They do not measure app RSS or end-to-end timing.
- For a nested chat with 1,000 messages each containing 1,024 ASCII payload bytes, encoding
  plain JSON directly produced the same 1,051,927 wire bytes. Cumulative allocations during encoding
  fell from 5,774,537 to 4,234,392 bytes. Another 220 combinations of tags, nesting and serializer
  options gave identical text or runtime errors, including tuples, special floats and rejected bytes.
- For 480 combinations of reply IDs, tagged dictionaries, tuples, lists and absent fields,
  stable deduplication gave the same ordered child IDs. An isolated optimized harness took 75.0 ms
  before and 3.4 ms after for ten passes over 1,000 distinct siblings (single local run). Seventy-five
  Stop-report combinations with malformed and tagged sequences also kept the same text.
- Across 200 local paths (including dangling symlinks, missing entries, malformed names, relative
  paths and doubled slashes), native ancestor, link and existence checks matched the old predicates.
  The admission regression test exercises rejection at the project base, owner, job folder and record.
- Named runtime lookups pass the Rust field name directly to the production object table.
  Non-string keys still use the existing conversion. A small harness using the extracted old
  and new methods with a stub object table compared 220 optional, required and dynamically
  keyed lookups. Its 10,000 reads of a boolean field named `è` allocated 40,000 bytes before
  and zero after. The `runtime_objects` integration test also exercises real object references.
- The complete module still has compatibility calls. Counting the literal prefix `py::` in original
  paths and in the extracted admission file together, `developer_runtime.rs` goes from 282 to 273
  occurrences and the owned runtime from 332 to 310. Counts include helper identifiers and strings.

# Complete-source context repair — EAR-102-D03

The first subsequent native Medium request produced a 6,570-byte SQLite test
file and then stopped with `project_context_too_large`. Its seven sources total
20,110 bytes. Independent execution of those unchanged tests found five passes
and three SQLite errors; no generated source/assertion has been patched by root.
The prior native result, source ZIP and selected v1/generation3 are retained.

The final Node/Python fallback now frames every source payload by its exact
UTF-8 byte length, with strict path/hash/file-set validation. It uses concise
known host instructions and projects only inapplicable Rust prerequisites;
complete host metadata/proofs remain in provenance/history. Ordinary JSON and
the original Rust instruction remain unchanged. Admission, compiler/test tools,
review authority, migration promotion and lifecycle budgets remain host-owned.

On frozen actual sources/request/binding, rendered input plus the 512-byte
role allowance measures:

| Case | Bytes | Margin against 27,648 |
|---|---:|---:|
| Actor: actual missing-tests result | 27,122 | 526 |
| Actor: independently executed eight tests/three errors | 27,508 | 140 |
| Independent static critic | 27,154 | 494 |

Both source and original request are byte-complete after decoding. Diagnostics
still use explicitly labelled bounded excerpts, raw hashes and omitted-byte
counts; their complete originals remain in history/evidence. These measurements
are a content-byte policy check, not tokenizer or successful-inference evidence.
Large reconsideration inputs can still exceed the guard and fail closed.

HOST suite: 690/690 PASS in 108.453s. After clarifying that synthetic SQLite
tests may use connections while migration SQL cannot access the selected DB,
the targeted codec/context suite passes 33/33 in 3.347s. Independent read-only
review found no concrete parser/authority defect, with the above remaining
margin and excerpt limitations explicitly retained. New coverage includes the
actual seven-file snapshot, real eight-test diagnostics, stale-source review
invalidation, unknown metadata/API handling, malformed frames and oversized
reconsideration refusal. Packaging/setup/runtime fingerprints include the codec.

[Machine-readable source audit](../../../../output/ear-102/framed-context-dev-2026-10-10/context-source-audit.json).
Private test logs: `/private/tmp/ear102-framed-context-host-tests.log` and
`/private/tmp/ear102-framed-context-targeted-tests.log`.

Fresh frozen-source/bundled DEV qualification and actual native Medium execution
remain required. EAR-102-D03/B03 are open; the overall Frontend/Backend/Rust goal
is active. No stable release or Applications replacement; 0.1.21 remains current.

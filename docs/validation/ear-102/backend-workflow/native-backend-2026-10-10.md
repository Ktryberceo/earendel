# EAR-102 produced backend — native campaign evidence

The exact native Medium request and prospective contract are retained in
`output/ear-102/backend-workflow/first-native/`. Request SHA-256:
`b8907084cdfaa1610ec4d65224d6e2d313ec38f7999e7f517d8ef5a2bc822a8d`.
The request operates on the separately imported five-file project
`progetto-0c2089207806`; the three existing client assets and seeded normalizer
assertion must remain unchanged. No root-written endpoint implementation,
generated-source patch or relaxed oracle is used.

## Observations while the original job was running

These observations are immutable source snapshots, **not terminal acceptance**.
Their validation directories are separate controlled copies; the job's active
project is read and hashed only. Before/after/copy hashes match. Validators use
the frozen production Workspace and OwnedAPI from the clean 8ccd development
bundle, host Python with inherited bytecode prevention, and the original 17
external HTTP cases.

| Snapshot | Generated tests | External normalizer tests | Actual HTTP cases | Meaning |
|---|---|---|---|---|
| First, server SHA `b0de7843` | 1/9 | 3/3 | 9/17 | Normalizer fixed; exported handler constructs a new store for each request, losing contacts and duplicate identity |
| Second, server SHA `43a62414` | 1/9 | 3/3 | 17/17 | Module-level app preserves process state; endpoints, errors, insertion IDs and concurrent duplicates meet the fixed HTTP contract |

The second snapshot's eight generated-test failures are real
`ERR_INVALID_ARG_TYPE` failures: the response fixture collects strings and then
passes them to `Buffer.concat`. They are retained, not counted as passing tests
and not manually patched. Passing HTTP cases alone does not satisfy the original
request for runnable meaningful project tests, model review or native frontend
integration.

Both completed HTTP runs verify owned API cleanup: process and process group
absent/reaped, revoked lease, listener and guard closed, empty registries and
private temporary directories. A first API restart returns the required empty
in-memory array. Sources and frozen runtime modules remain unchanged after each
run. Restart does not claim persistence.

The first validator invocation mistakenly included root observation metadata
inside the five-source snapshot. Production import admitted that extra JSON,
and the validator rejected `produced_edit_scope_mismatch` before Node/API checks.
The failed result is retained. The corrected invocation uses exactly five source
files, with metadata outside; no oracle or generated source was changed.

The input-classifier limitation discovered before submission is also retained:
the unquoted sentinel email matched the selector's discussion token `example`.
Literal backticks make the exact frozen request select developer without
changing the required email behavior. This is not proof that the unquoted input
works.

## Original terminal result and native integration

The original job ends `failed/developer_deadline` after seven valid model
generations. Final `server.mjs` is 3651 bytes, SHA-256
`abd5b65526e37eddb8d7466e8609793acc32ce5149539c99b91d76f69eab9d42`.
The unchanged generated tests still reproduce 1/9 with the response-fixture
error. The final independent run repeats **17/17 actual HTTP and 3/3 normalizer
tests**, clean API teardown and first restart. This does not turn the failed job
into a verified project build.

Native chat visibly offers the incomplete archive. Authenticated retrieval
returns 5427 bytes, SHA-256
`e099b1742efe9d819ccef96688b24d5f14752c30dfdefdc01f6268e3b4751fd8`.
Its entries are exactly the five preserved source files and the host report;
all source hashes match the terminal snapshot. The report retains
`incomplete=true`, `verified_build=false` and `developer_deadline`.

The native project panel selects the same controlled project and starts the
produced backend through the existing host-owned API/preview. After the actual
initial GET finishes, these interactions are observed:

- Ada / Ada@Example.Invalid submits successfully; the rendered canonical row
  matches actual GET `[{id:1,name:"Ada",email:"ada@example.invalid"}]`. Values
  clear, submit is enabled and typing without another click changes the name
  field, proving focus returned there.
- Offline / offline@example.invalid shows `Invio non riuscito. Riprova.`; both
  entered values remain and actual GET retains exactly the earlier Ada row.
- Correcting only the email to available@example.invalid succeeds on the first
  retry; rendered list and actual GET agree on exactly two rows, IDs 1 and 2,
  with no sentinel row. Form clears and status is `Contatto aggiunto.`.

POST status codes are directly measured by the independent HTTP run; native
evidence separately observes the form result and actual resulting GET state.
Do not describe an unrecorded native POST response as a captured network trace.

The same preview opened in a temporary browser tab at 390×844 has document and
body scroll widths 390, all controls spanning x=12 through 378, and both rows
readable. Keyboard Tab from name focuses email. Viewport reset and tab close
complete afterward. Native desktop controls/list/status and name focus are
also observed, without claiming the retained D02 loading/status defects fixed.

Native Stop clears the preview to `about:blank`, reaps API PID/PGID 8172 and
closes the preview on both IP families. The first native restart is successful,
renders `Nessun contatto.` and actual GET returns 200 `[]`, as required for an
in-memory backend. Final Stop reaps PID/PGID 12771 and closes both preview
listeners. All five source hashes remain unchanged and private temp is empty.

## Focused same-project recovery and remaining proof boundaries

Exact request SHA-256
`e58250d18f6d4240a5bdfdc1582655f12c8e2136f08d56838066a02a9ccfd43d`
is frozen before a new native turn in the same chat/project. It supplies the
actual response-fixture failure, requires all nine cases/assertions preserved,
and admits changing only the generated test fixture. The final server and all
three client files must remain byte-identical. Original contract, failures,
HTTP oracles, settings and 420/900-second ceilings remain unchanged. Receipt
`c6530829` binds the actual same-project native turn; observation at 57.121s is
running, not a terminal result. No root patch to generated source is made.

The first recovery source observation changes exactly two fixture lines to use
`Buffer.from`, preserving all nine test declarations and every assertion line.
Server/client bytes remain identical. Independent production checks on that
unchanged observation now pass **9/9 generated tests, 3/3 external normalizer
tests and 17/17 actual HTTP cases**, with full cleanup/restart. The original
native job is in static model review at 161.545s; the passing source observation
does not substitute for its still-pending terminal result.

Post-backend native use leaves all 1737 sealed bundle files byte-identical,
with no missing/added files and deep strict signature exit 0. The stable 0.1.21
ZIP hash remains `0100a96584a63fe39799cafb049b9584d4c8481b4f3fb2208e3fc5b56060ef24`.

At this observation, runnable generated tests and the focused recovery terminal result were still pending; the final result is recorded below.
The bounded native integration above is observed on the original terminal
source, separate from full project acceptance. B03 requires a selected closed
SQLite copy and observed rollback/retry on disk; the memory-only Node backend
does not satisfy it. D02 loading/status/startup defects and the original D01
Snake/Rust/Desktop/fresh-model requirements remain open in ROADMAP.md.

The distributed baseline remains 0.1.21. This campaign does not replace
Applications, change models or train model weights.

## Focused recovery terminal result

The focused recovery ends `failed/review_no_progress`, with the same source as
the passing observation. Terminal tests are 4035 bytes, SHA-256
`fbdcd7d584fa0e79b543863c6a061e90981d1d9a12e7acf48312b1a91b59bb74`.
Final independent production validation again passes 9/9 project tests,
3/3 external normalizer tests and 17/17 HTTP cases; cleanup and restart pass.
Server and all client bytes remain identical; the only test changes are the
two fixture lines already shown, with all tests and assertions preserved.

The source-bound static report sets `finish:false` while its summary says no
concrete defects were found. It supplies no two required state traces and also
misidentifies the Readable handling branch. The actor then makes no additional
source changes, leading to the existing no-progress gate. Preserve this failed
review and its exact summary; neither the positive prose nor passing tests are
substitutes for the runtime's missing static-review approval. This is a review
quality limitation, not a reproduced HTTP or generated-test failure.

Native chat offers a new source archive, authenticated retrieval 5459 bytes,
SHA-256 `8527302f4c5068c0547f30c887390699b5285e4e8ce4517154757c6882dc3bd0`.
Its five source entries match the final snapshot; the host report correctly
retains `review_no_progress` and incomplete status. No validated executable or
full EAR-102 completion is claimed. The queue is idle afterward.

The endpoint/seeded-defect/native integration increment is locally verified;
full static-review completion and B03 remain open. Dedicated SQLite data
import/staging foundation is being implemented in separate source files,
without another inference, a runtime hotpatch or shared-service mutation.

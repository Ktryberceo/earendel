# Training curriculum

Tasks whose verified trajectories become fine-tuning data (ROADMAP M5/M6,
`docs/research/fine-tuning/tinker-plan.md`). They are **not** Arc Bench tasks and never overlap it:
written new on 2026-10-26, without reading `bench/tasks` content or `bench/gate`, so a model trained
on them can still be measured on the bench. The bench measures; the curriculum teaches.

## How a task runs

`training/curriculum/run.py --task <id|train|heldout|all> --model <tag> --offline` sends the request
through Arc's real developer job (bench/run.py reused: same tool loop, brief, acceptance, review,
sandbox, serial GPU lock), then runs the task's hidden verifier on the delivered project. Results go
to `training/curriculum/results.jsonl`, evidence to `output/curriculum/<date>/`. A task with a
`start/` folder begins from that project: a **continued-project correction**, the request being a
person's follow-up about a program already delivered. `training/build_dataset.py --evidence
<primary>/output/curriculum` turns verified runs into trajectories.

## Rules (the bench's, plus three)

The format and the verifier contract are the bench's (`bench/AUTHORING.md`, `bench/tools/verify_lib.py`):
request with a machine-checkable interface, hidden verifier at L3 that runs the artifact jailed and
compares it with a truth the model never saw (generated with fixed seeds inside the verifier),
`reference/good` that passes and `reference/broken` with one realistic defect that fails, both
proven by `tests/test_curriculum_tasks.py`. In addition:

1. **New and generic.** No task, request wording, verifier case or reference derived from the bench.
   Topics that resemble a bench task are avoided altogether.
2. **Nothing the model sees names the checks.** Requests never mention verification, thresholds
   beyond what a person would state, or cases. Verifiers and references never enter a prompt.
3. **The split is fixed before any run** and recorded in each `task.json` (`"split"`), by the rule
   `int(sha256(id).hexdigest(), 16) % 4 == 0` → `heldout`. Held-out trajectories are never uploaded
   for training; they measure the fine-tuned model.

## Batch 1 (2026-10-26)

| id | Kind | Language | Level | Split |
|---|---|---|---|---|
| sw-logstats-python | log statistics CLI | Python | 2 | heldout |
| sw-json-flatten-python | JSON to dotted paths | Python | 2 | train |
| sw-units-convert-python | unit conversion filter | Python | 2 | train |
| ml-linreg-python | linear regression by gradient descent | Python | 3 | train |
| ml-knn-python | k-nearest-neighbours classifier | Python | 3 | train |
| ml-tfidf-search-python | TF-IDF document search | Python | 3 | heldout |
| hw-nmea-python | GPS NMEA sentence decoder | Python | 3 | train |
| hw-uart-decode-rust | UART 8N1 decoding from line samples | Rust | 3 | heldout |
| hw-isotp-python | ISO-TP (ISO 15765-2) reassembly from CAN frames | Python | 3 | heldout |
| hw-intelhex-rust | Intel HEX to binary image | Rust | 3 | train |
| sys-wc-rust | line/word/byte counter like `wc` | Rust | 2 | train |
| sw-toposort-rust | dependency order with cycle report | Rust | 3 | train |
| sw-intervals-rust | interval merging | Rust | 2 | train |
| sys-lru-cache-rust | LRU cache command interpreter | Rust | 3 | train |
| fix-csv-totals-python | correction: Italian-format amounts | Python | 2 | heldout |
| fix-rpn-calc-rust | correction + extension: RPN calculator | Rust | 2 | heldout |

**GPU estimate for batch 1:** two Heavy attempts per task (rejection sampling: a task counts once,
the shortest verified attempt is kept) ≈ 16 × 2 × 30 min ≈ **16 GPU-hours**; one Medium attempt
per task ≈ 16 × 55 min ≈ **15 GPU-hours**. At the bench's recent rate (≈ 35 % delivered and
verified) batch 1 yields about 10–15 verified trajectories. Distinct verified attempts of one task
are distinct trajectories (only identical delivered sources are deduplicated), so the 300 needed
for a pilot mean roughly 100 tasks with about three verified attempts each: six more batches of
new tasks, written as the first results show which kinds teach most.

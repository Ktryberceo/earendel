# What a developer delivery establishes

A finished developer job reports the files it produced and what happened when it ran checks. The host selects checks for the project it actually finds, records command output and can report build or test failures. For example, a Cargo project can produce separate build and test results. A passing test establishes only the behavior that test exercised. [Job checks](../host/crates/job/src/developer_job.rs)

The developer job no longer asks a checker or a reviewer model to decide whether the delivery satisfies the person's request. Inspect the delivery, use it as intended and continue in the same project chat if it needs a change. The [action journal](../host/crates/job/src/journal.rs) records project actions for review.

## Independent measurement

[Arc Bench](../bench/README.md) can evaluate the generated program using a hidden verifier or a real-world observation. Its verdict belongs to the benchmark. Historical results can contain an acceptance contract, an acceptance state or a verified label from an earlier host. [Result classification](../bench/run.py) retains these fields for comparisons across versions.

File attachments have a different contract. For instance, a request to create a downloadable file needs an actual file receipt and retrievable content. The [chat file contract](../scripts/file_contract.py) and [verification suite](portable-verification.md) cover this path.

# Reliability and release evidence

Use each source of evidence for the question it answers. Task priorities and release state are recorded in the [roadmap](../ROADMAP.md).

| Question | Evidence |
| --- | --- |
| Did the backend receive, process and finish a request? | [Runtime diagnostics](runtime-diagnostics.md) record observed events, partial requests and terminal outcomes. |
| Does a prepared backend return known results? | [Portable verification](portable-verification.md) runs synthetic cases against the backend and records individual results. |
| Did a file action actually deliver its artifact? | The [file contract](../scripts/file_contract.py) checks the receipt and file metadata. Verification cases also retrieve and inspect synthetic artifacts. Native preview and saving require a separate app check. |
| Is the selected Heavy model usable? | [Heavy discovery](heavy-discovery.md) distinguishes catalog presence, installation and residency. |
| Does a developer job produce the requested behavior? | The host [reports the checks it ran](acceptance-checks.md). [Arc Bench](../bench/README.md) can run independent verifiers for defined tasks. The person can use and assess a delivery. |

For a release candidate, exercise previously unseen requests in the native chat, observe routing and progress, and use the resulting artifacts. User cancellation, file dialogs, first start on clean data, upgrade with existing data and use on another Mac each need their own evidence. A source change or a passing backend fixture alone cannot establish those outcomes. [Release verification rules](../AGENTS.md)

For model or harness evaluation, keep the task, model artifact and settings identifiable. Record failures, skipped cases and the number of observations alongside timings. Separate repeated runs of the same task from broader capability claims.

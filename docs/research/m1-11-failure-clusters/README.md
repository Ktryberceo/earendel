# M1.11 — Failure clusters across every Arc run since 2026-10-20

Date: 2026-10-23. Analysis only: no model, job, bench or app was run. Two delivered programs were
run by hand on the prepared real inputs (copies in this session's scratchpad), because their
outcome was not recorded anywhere.

## Sources and how they were read

- Job records and evidence (read-only): `~/Library/Application Support/Earendel/Projects/2bd7dfd1a3d1f57f014c5ed6/.earendel-jobs/<id>.json`
  and `<id>-evidence.json`. The evidence `history` holds every turn: tools called, check output,
  acceptance and review results. Below, `ev:<id12>@<step>` means that file at that step.
- Engine rounds 0.2.7 and 0.2.8: `/private/tmp/claude-501/-Users-user-Repos-Formray-earendel/8aef1ccf-dd64-4e0f-bba6-433eb3cc1730/scratchpad/r7/q1..q5`
  and `r8/a,b` (`request.txt`, `live.md` with Arc's reasoning per turn, `history.json`). Below,
  `r7/q2@19.6min` means that run's `live.md` at that minute. `/private/tmp` is temporary: copy what
  matters before the Mac restarts.
- Request texts: the typed chat messages in the main session's transcript
  (`~/.claude/projects/-Users-user-Repos-Formray-earendel/8aef1ccf-….jsonl`).
- Outcomes by hand: [release-0.2.0.md](../../releases/release-0.2.0.md), [PROGRESS](../../PROGRESS.md), and the two
  runs I did (badge, cellar).
- Code checked for each host hypothesis: `scripts/developer_acceptance.py`, `scripts/developer_tools.py`,
  `scripts/developer_brief.py`.
- Not included: round r9 (0.2.8 through the chat, running now in the main session). Its first
  job (`ev:6f4a85a1e88b`, delivered, not yet judged by hand) is cited only where it shows a cluster still active.

## Per-request table

Outcome = what the program did when used by hand. Proximate = how the job ended. Deeper = why.

| # | Round | Request (short) | Outcome by hand | Proximate cause | Deeper cause | Evidence |
|---|---|---|---|---|---|---|
| 1 | M1.10 engine | Rust web log analyzer | works | — | — | release notes |
| 2 | M1.10 engine | Python bank statements | works | — | — | release notes |
| 3 | M1.10 engine | Python MLP from scratch | works | — | — | release notes |
| 4 | M1.10 engine | Rust `du` | works | — | — | release notes |
| 5 | M1.10 engine | Node URL shortener | later attempt crashes on redirect | tests never started the server | **host**: no sockets in the check sandbox (fixed: leased test ports) | LEARNINGS 2026-10-20 (turns not re-read) |
| 6 | M1.10 engine | Rust window, screen colours (Kohonen) | count unstable | — | domain knowledge (neighbour pull, LEARNINGS 2026-10-18) | release notes (turns not re-read) |
| 7 | 0.2.2 chat | Python: rename photos by date, dry run | works | first job `internal_error` | **host**: `developer_acceptance.py` not bundled | `ev:d3f9b889cf91`, then `ev:4250475ee41b` |
| 8 | 0.2.2 chat | Node shopping list API | works | — | — | `ev:50ffd11fd0d5` |
| 9 | 0.2.2 chat | Rust compare two folders | works, English messages | — | language | `ev:7064b2616d65` |
| 10 | 0.2.2 chat | Python: tomorrow's temperature, "learn", error on unseen days | **fails**: moving average; exact header required | delivered, reviewer accepted ("6 requirements, 1 traced") | **understanding**: the brief rewrote "impari" as "calculate the average" (req. 6–7) and froze the header ("esattamente due colonne: 'data' e 'temperatura massima'") | `ev:a6a67da66450` brief, @21 |
| 11 | 0.2.2 chat | Rust window game, coins | works | — | — | `ev:ef03d71003fd` |
| 12 | 0.2.3 chat | Python: forecast shop takings 7 days, reliability | **fails**: does not read `Incasso (€)` | `developer_deadline` | **invented input** (wrote its own `incassi.csv` @2 from the brief's default `date,revenue`); **runaway turn** @17: 907 s of reasoning, no tool call; reviewer rejection @46 on a non-defect ("must be written in Python … Decimal unused") | `ev:0fa181ed3315` |
| 13 | 0.2.3 chat | Rust top 20 words in .txt | works, one English message | delivered after 2 oracle blocks | oracle artifact cost turns (`/tmp/empty_dir … exit code None`) | `ev:8617d24ee041@29,39` |
| 14 | 0.2.3 chat | Node page-visit counter | works | — | — | `ev:0817d770d8da` |
| 15 | 0.2.3 chat | Python merge duplicate contacts | **fails**: 3 of 4 (misses `0039`); saves only with `-o` | `turn_limit` | **oracle artifact** blocked finish @47 and @71: it fed the CSV on stdin with no arguments, the program (correctly) wants a file, exit 2; **invented input**: own test data never had a `0039` number | `ev:634c6ab83b31@47,71` |
| 16 | 0.2.3 chat | Rust window clock + stopwatch | half: clock in UTC | — | **host**: the macOS kit had no local time (fixed 0.2.4, `local_time()`) | `progetto-ca343b726bad/main.rs:34` |
| 17 | 0.2.4/0.2.5 chat | Python card spending per category and month | **fails** | `turn_limit` | **host**: script content was the history marker `[10264 bytes elided]` (fixed 0.2.5); **oracle artifact** blocked @42 and @78 (stdin, no file, exit 2) | `ev:65c2f9e4ca84@42,78`, `spese.py` = 20 bytes |
| 18 | 0.2.4/0.2.5 chat | Python naive Bayes from scratch | works (traceback on Ctrl-D) | — | — | `ev:cb16907abf04` |
| 19 | 0.2.4/0.2.5 chat | Rust: >10 errors in any 5 minutes | **fails**; code correct by hand | `turn_limit` | **oracle artifact** blocked 3 times @33, @64, @75 with malformed cases (``[] `` with input `('', 0)`); last turn @80 hit the token cap (290 s) | `ev:0fa4c854f543` |
| 20 | 0.2.4/0.2.5 chat | Node meeting-room booking | works | — | — | `ev:d102e4d93d7f` |
| 21 | 0.2.4/0.2.5 chat | Rust window pomodoro | works | — | — | `ev:f1b59dc9d428` |
| 22 | 0.2.6 chat | Python weekly badge hours, >40 h | **fails**; last source correct by hand (42.5/42.5, 40.0/47.5, 15/15 h on `Dipendente;Giorno;Entrata;Uscita`, dd/mm/yyyy) | `turn_limit` | **oracle artifact** @41 (stdin, exit 2): Arc rewrote the script to read stdin, then 39 turns of polishing with 13–19 KB reasoning turns and no second finish | `ev:d5ba87a58173@41–80`; run by hand in this session |
| 23 | 0.2.7 engine | Python cellar sensor anomalies + daily summary | **fails**: `errore: colonna 'data' non trovata` on `Timestamp;Temperatura (°C);Umidità (%)` | delivered | **invented input**: brief req. 2 froze "colonne 'data', 'ora', 'temperatura', 'umidità'"; Arc read the `real-input` skill and tested `;` and date variants, never a combined timestamp column; oracle artifact blocked once @40 | `r7/q1`, run by hand in this session |
| 24 | 0.2.7 engine | Rust CSV → Markdown table | **fails**: columns not padded | `turn_limit` | **looked without judging**: @15.6 and @19.1 min Arc saw `\|-----\|---\|--------------\|` under `\| Nome \| Età \| Città \|` and wrote "Everything works" (@19.6); then the **oracle artifact** (`input.csv` passed as argument, content on stdin, exit None) sent it chasing a phantom for 10 turns with debug prints until the limit | `r7/q2` |
| 25 | 0.2.7 engine | Node quiz server, several players | works | — | — | `r7/q3` |
| 26 | 0.2.7 engine | Python k-NN from scratch, cross-validation | works | — | — | `r7/q4` |
| 27 | 0.2.7 engine | Rust Pong | works | — | — | `r7/q5` |
| 28 | 0.2.8 engine | Python electricity meter report | works after one host fix | delivered | **host**: `leggi_dati.py` matched `Lettura` in both `Data lettura` and `Lettura contatore (kWh)` (fixed `6022010e`) | `r8/a`, LEARNINGS 2026-10-23 |
| 29 | 0.2.8 engine | Python e-commerce top customers, monthly takings | works, month names in English | — | language | `r8/b` |

Totals: 29 requests; 17 work, 1 half (clock), 1 works after a host fix (meter), **10 fail**
(5, 6, 10, 12, 15, 17, 19, 22, 23, 24).

## Cluster ranking (by deeper cause; a request can sit in two clusters)

| Rank | Cluster | Requests broken | Also cost turns but delivered | Past fixes | Did the fix hold? |
|---|---|---|---|---|---|
| **1** | **Acceptance oracle false blocks** (host) | **5**: 15, 17, 19, 22, 24 | 3: 13, 23, r9 `ev:6f4a85a1e88b@27` | block once per source (M1.9) → once per job (0.2.6); turn reminders (0.2.7) | **No.** After 0.2.6: 22 and 24 still failed after a single block; 23 and r9 still blocked. The oracle itself never changed. |
| **2** | **Tested only on invented input** (the brief freezes an assumed file format; the actor tests on files it wrote itself) | **4**: 10, 12, 15, 23 | 1 host-side: 28 (the helper had the same blind spot) | prompt rule `real-input` + skill (0.2.3); "run on a realistically worded sample" (0.2.4); `leggi_dati.py` helper (0.2.8) | Prompt rules: **no** (12 on 0.2.3, 23 on 0.2.7). Helper: 2/2 Python requests right, but Python only, and the sibling session reports durations like `33:42` read as `3342` in the r9 run (`developer_variants.py` docstring; not verified here). |
| **3** | **Budget ends with nothing delivered** (turn limit or deadline discards the last good source; runaway reasoning turns) | proximate in 6: 12, 15, 17, 19, 22, 24; **2 had correct code thrown away** (19, 22) | — | adaptive per-turn limit (0.2.4); reminders at 10 and 3 turns (0.2.7) | Partly. Reminders did make 23 finish, but 24 got both reminders and still ended at the limit; runaway turns remain (19@80: 290 s at the token cap; 22: 13–19 KB reasoning turns). |
| 4 | Host defects found only by real use | 4: 5, 7 (first job), 16, 17 (+28) | — | each fixed with a regression test | Yes, each one individually; none recurred. |
| 5 | Looked at the output without stating what it should be | 1–2: 24 (and 10: MAE printed, never compared with a naive guess) | — | `verify-like-the-user` skill; learn-from-data acceptance check (0.2.3) | Partly (no ML regression since: 18, 26 learn for real). |
| 6 | Understanding of a named technique | 1: 10 | — | brief keeps named techniques as requirements with a shortcut-failing check (0.2.3) | Yes so far (12 used regression, 18 and 26 real). |
| 7 | Language of user-facing text | 0 broken; 3 defects: 9, 13, 29 | — | language named to brief and actor (0.2.3) | Partly (month names in English on 0.2.8). |

Read together, clusters 1 and 3 are one chain in 5 of the 6 budget failures: a false oracle block
diverts Arc, the turns run out, and the host discards the source. Cluster 2 is the main cause of
*wrong delivered programs*, which no host check caught because every check also ran on invented
input.

### Cluster 1 in detail: why the oracle is wrong every time it speaks

`developer_acceptance.py` describes the oracle as trusted "only if it reproduces every stated
example". Two facts from the code and the records:

1. **Zero stated examples means zero validation.** People do not write exact input/output
   examples in a chat. All 10 acceptance specs for command-line programs had `examples: 0`. The
   oracle was marked `used` in 9 of them (it crashed once, `ev:7064b2616d65@30`), because the
   `for example, answer in zip(...)` loop in `check()` runs zero times. It was never checked
   against anything.
2. **The oracle's interface cannot describe a file.** `expected(args, stdin)` returns
   `(stdout, exit_code)`, and the program is run with `args` and `stdin` only. A request such as
   "I exported a CSV" means the person passes a file path. The oracle therefore either pipes the CSV
   on stdin with no arguments (15, 17, 22, 23, r9: the program correctly exits 2 asking for a
   file), names a file that does not exist (24: `input.csv`; 13: `/tmp/empty_dir`, outside the
   project, `exit code None`), or produces malformed cases (19: ``[] `` with input `('', 0)`).

Count over every oracle that ran cases: **8 runs, 8 with disagreements, 0 disagreements that
pointed at a real defect.** The two real defects present in those programs (the `0039` prefix in 15,
the unpadded columns in 24) were not among them. In every run all three reported cases disagreed,
which is the signature of an interface mismatch, not of a program defect.

## Proposed fixes for the top three clusters

### 1. Make the oracle earn trust, or stay silent (host, small)

**Fix 1a (do first).** In `ToolLoopJob.acceptance` (`scripts/developer_tools.py:886`), oracle
disagreements block a finish only when the oracle was validated: at least one stated example that
it reproduced, **and** it agrees with the program on at least one case (consensus, as in CodeT's
dual execution agreement: a reading that disagrees with everything is more likely wrong itself).
Otherwise its disagreements go to the reviewer as information, labelled "unvalidated second
reading". A disagreement on a request example stays a hard block, as today.

- Effect on the record: removes 8/8 observed false blocks. 19 and 22 had correct code and would
  have gone straight to review (likely +2 working; the reviewer's verdict on them is unknown). 15, 17 and 24 would have reached review with turns
  left; they still carried real defects, which clusters 2 and 5 address.
- Regression test (no inference): a file-argument CLI fixture plus a recorded spec whose oracle
  pipes stdin with zero examples (shape copied from `ev:634c6ab83b31@47`) must not block; the
  existing `tests/test_acceptance_evidence.py` cases (validated by examples) must still block.
- Real check: the next five file-reading CLI requests through the chat. Count acceptance blocks and,
  for each, whether the program really was wrong. Target: no block that the hand test contradicts.

**Fix 1b (next).** Give the oracle the program's real interface without its code: before the spec
call, the host runs the built program with `--help` (or no arguments) and passes the usage line to
the spec. Extend the oracle contract to `expected(args, stdin, files)` where `files` maps names to
contents; the host writes them into a scratch copy of `build/` and substitutes their paths into
`args`. This is how Agentless treats a generated reproduction test: it is kept only after it has
been shown to behave as intended on the code it targets
([Agentless, §3](https://arxiv.org/pdf/2407.01489)).

### 2. Test on the person's real file, not on a guessed one (product + host)

**Fix 2a.** Today a project job never sees the person's file: chat attachments reach the chat's
`run_command` sandbox (`chat_agent.py:93`), and there is no attachment handling in
`developer_jobs.py` or `developer_tools.py`. When a request says the person *has* a file ("ho
esportato", "ho scaricato", "dal sistema dei badge esporto"), the brief marks the file format as an
open question with `changes_result: true` unless a file is attached, so the chat asks once for a
sample (a few lines are enough). The job copies the attachment into `in/`, the actor must run on it
before finish, and the acceptance step runs the person's command on it. All four cluster-2
failures broke on the very first line of the real file (headers in 10, 12, 23; a phone prefix in
15). With the file in hand each would have been seen on the first run.

- Cost: one round trip for the person. The brief's own rules already say questions should be rare;
  this is the case where no default exists, because the format belongs to the person.
- The brief must stop freezing guessed column names: `interfaces` should say "columns as the person
  describes them (date and maximum temperature), matched by meaning", never an exact header. That
  is a one-line rule in `BRIEF_INSTRUCTION`, and it is generic.
- Real check: a native round of five data requests where the founder attaches a real export
  (bank, phone, sensor). Target: 5/5 correct on that file and on one more export the job never saw.

**Fix 2b.** When no sample is attached, run the program on host-made variants of its own input
(the `input-variants` session's `try_input_variants`, M1.12). Also port the `leggi_dati` reader to
Rust, since Rust command-line requests read the person's files too (19, 24).

### 3. Never throw away a good source at the budget end (host, small)

**Fix 3a.** On `turn_limit` or `developer_deadline`, if the latest source builds and its tests pass,
the host runs the finish pipeline once more itself: examples, validated oracle, reviewer. If the
review accepts, deliver with a note ("consegnato al limite dei turni"). Otherwise deliver the
partial export with the reviewer's findings, as today. SWE-agent does the same: when it hits its
cost limit, `attempt_autosubmission_after_error` submits the current diff with the exit status
`submitted (exit_cost)` instead of nothing
([SWE-agent `agents.py`](https://raw.githubusercontent.com/SWE-agent/SWE-agent/main/sweagent/agent/agents.py)).
Also keep the **best** snapshot (the last one that passed build and tests), not the last edit:
in 24 the final turns broke the tests.

- Effect on the record: 22 delivered correct, 19 delivered correct (both pass review, since review
  never ran). +2, overlapping with fix 1a.
- Regression test: a ToolLoopJob on a fake generator that writes a passing program and then edits
  until `MAX_TURNS`, which must end `ok: true` with the passing snapshot.

**Fix 3b.** Bound reasoning per turn with the model's thinking budget instead of wall time alone.
Three runaway turns are in the record (12@17: 907 s with no call; 19@80: 290 s at the cap; 22: 13–19 KB
reasoning turns). Qwen Code stops a turn mid-stream when the reasoning repeats
(`THOUGHT_REPEAT_THRESHOLD = 3`, plus content-chunk detection)
([loopDetectionService.ts](https://raw.githubusercontent.com/QwenLM/qwen-code/main/packages/core/src/services/loopDetectionService.ts)).
Earendel's repeat breaker only looks at tool calls.

### Cheaper idea for cluster 5 (not top three)

`run_command` gains an optional `expect` argument. When it is given, the host shows a
line-by-line diff of the expected and actual output. In 24 the defect was visible in the output
twice and judged fine. Asking for the expected output *before* the run is the test-anchor
discipline of AlphaCodium ([arXiv 2401.08500](https://www.arxiv.org/pdf/2401.08500)), done
with a tool instead of a longer prompt.

## How mature open-source agents handle the same problems

| Problem here | What they do | Untried here? |
|---|---|---|
| Model-written tests trusted blindly (cluster 1) | CodeT keeps a generated test only through agreement between independent samples ([arXiv 2207.10397](https://arxiv.org/pdf/2207.10397)). Agentless keeps a reproduction test only if it fails on the original code, and falls back to regression tests when none qualifies ([arXiv 2407.01489](https://arxiv.org/pdf/2407.01489)). | Yes: consensus or validation before trust. |
| Budget runs out (cluster 3) | SWE-agent autosubmits the current diff on its cost limit (`submitted (exit_cost)`). | Yes. |
| Loops and runaway turns | OpenHands' stuck detector: the same action and observation 4 times, the same action and error 3 times, monologue, ping-pong over 6 cycles ([docs](https://docs.openhands.dev/sdk/guides/agent-stuck-detector)). Qwen Code: identical calls 5 times, alternation over 3 cycles, read-file loops, repeated reasoning ([source](https://raw.githubusercontent.com/QwenLM/qwen-code/main/packages/core/src/services/loopDetectionService.ts)). | Partly: Earendel has the identical-call breaker. Reasoning repetition and "same action, same error" are untried. |
| Feedback after edits | Aider lints every edited file and, with `--auto-test`, runs the tests after every edit, then fixes on a non-zero exit ([docs](https://aider.chat/docs/usage/lint-test.html)). | Already equivalent (checks after edits). |
| Turn limits | Goose: `GOOSE_MAX_TURNS`, turns without user input, default 1000 ([docs](https://goose-docs.ai/docs/guides/environment-variables)). | Not useful here: fixed caps do not deliver anything. |
| Real input | None of these agents generates the user's data. They rely on a repository's own tests or fixtures. A person's own file is the only ground truth available for a chat request, which is why fix 2a asks for it. | Yes. |

## The single fix to do first

**Fix 1a.** It is a few lines in `ToolLoopJob.acceptance` plus one regression test. It needs no
inference to build. It removes the cause in 5 of the 10 failures and in 3 delayed deliveries, and
it stops the most frequent way a correct program is lost. Fix 3a is the natural second step,
because it protects against every other way the budget runs out.

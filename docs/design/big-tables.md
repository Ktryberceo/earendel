# Big tables: CSV and spreadsheets of any size, answered by queries

Status: 2026-11-03, branch `ai/big-tables` (from `ai/final27` + `ai/final28-real-csv`). Written
from primary sources and from the code; measurements in §7 come from the tests in
`host/crates/tables/tests/`. Nothing here was run against a model or the running app.

## Riassunto per Giuseppe

- Claude Code, Codex e la skill xlsx di Anthropic non «leggono» mai una tabella grande: la aprono
  con un programma (pandas, DuckDB) e fanno domande al file. Il modello vede solo le colonne, qualche
  riga e i risultati. Earendel ora fa lo stesso.
- Motore scelto: **DuckDB** (licenza MIT), compilato dentro `earendel-host`. Legge CSV da pochi KB a
  molti GB senza caricarli in memoria, conti esatti con i decimali (`DECIMAL`), gruppi, classifiche,
  date. Gli Excel (`.xlsx`, `.xls`, `.ods`) li legge **calamine** (MIT, già usato da Earendel) e li
  passa a DuckDB foglio per foglio.
- Il file viene preparato una volta (una copia compatta in Application Support/Earendel/tables), poi
  ogni domanda risponde in meno di un secondo. Al modello arriva una «scheda» della tabella: colonne,
  tipi, celle vuote, minimi e massimi, alcune righe, separatore, codifica, virgola decimale, formato
  data. Poi il modello chiede con una query SQL; il risultato è esatto e la query si vede.
- Realtà italiane gestite: virgola decimale e punto delle migliaia, date gg/mm/aaaa, BOM, `;`,
  colonne senza nome, righe di titolo sopra l'intestazione, più fogli, intestazioni su due righe.
- Un solo strumento, `query_table`, nella tabella degli strumenti del lavoro (quindi anche i modelli
  cloud) e nella chat. Un allegato tabella in chat non viene più indicizzato da Open WebUI: niente
  attesa per l'embedding.

## 1. How the reference agents handle large tables

- **Claude Code** ([tools reference](https://code.claude.com/docs/en/tools-reference), read
  2026-11-02, see `tool-parity.md` §2): `Read` returns a large file in pages (`offset`/`limit`), and
  analysis runs as code through `Bash` (Python, pandas, DuckDB CLI if installed). There is no
  retrieval index over a file.
- **Claude API code execution tool**
  ([docs](https://platform.claude.com/docs/en/agents-and-tools/tool-use/code-execution-tool), read
  2026-11-03): «To analyze your own data files (such as CSV, Excel, or images), upload them through
  the Files API and reference them» with a `container_upload` block; the model writes Python in a
  sandboxed container over the file.
- **Anthropic's xlsx skill** (`skills/xlsx/SKILL.md`, read 2026-11-03): `pandas` for bulk data in or
  out, `openpyxl` for formulas and formatting; results are computed by code, never typed from what
  the model read.
- **Codex CLI** ([openai/codex](https://github.com/openai/codex), Apache-2.0, see `tool-parity.md`
  §2): `exec_command` in a sandbox; no table or retrieval tool. A CSV is analysed by running code.

Common pattern: the model sees a description of the table and the results of code it asked for;
the data stays in a file processed by an engine. Retrieval over rows is never used for figures,
because a top-k of row chunks cannot answer a total, a count or a ranking.

Earendel's local models are slow (Heavy ≈ 20–70 tokens/s) and small: writing and debugging a
pandas script costs minutes. So instead of free code we give one tool with a narrow contract
(schema card + a single read-only SQL query), which a 9B model can use, and which the cloud models
get unchanged.

## 2. Candidate engines

| Engine | License | Version checked | macOS arm64 | Offline | XLSX | Memory on GB files |
|---|---|---|---|---|---|---|
| DuckDB (Rust crate `duckdb`, `bundled`) | MIT | crate 1.10506.1 (2026-10-16), sha256 `1a46cc5f…7da`; libduckdb-sys 1.10506.1 `113d1c26…609` | compiled from source by cargo | yes: no extension loaded, autoload/autoinstall off | via its `excel` extension (downloaded at run time: refused) or calamine | streams CSV in parallel; `memory_limit` with spill to a temp folder; columnar storage ≈ 20–40 % of the CSV |
| Polars (Rust 0.55.2 / Python 2.1.0) | MIT | 2026-08-06 | yes | yes | via fastexcel/calamine | lazy/streaming engine; Rust crate is a very large build; no exact decimal sums on the streaming path for every operation; SQL subset |
| python-calamine 0.9.1 / fastexcel | MIT | PyPI 2026 | wheels | yes | yes (the reader) | a sheet is read into memory (an XLSX is capped at 1,048,576 rows anyway) |
| SQLite (rusqlite 0.40, already in the host) | public domain / MIT | in Cargo.lock | yes | yes | no | disk-backed, low memory; import row by row (minutes for GB); no exact decimal type (REAL), no parallel CSV reader |
| pandas 3.0.3 (already in the chat bundle) | BSD-3 | in requirements.txt | yes | yes | openpyxl | whole table in RAM (several × file size): a 2 GB CSV does not fit comfortably |

DuckDB read_csv options used (docs 2.0, read 2026-11-03): `delim`, `header`, `names`, `skip`,
`all_varchar`, `null_padding`, `strict_mode`, `quote`, `escape`, `max_line_size`; encodings
UTF-8, UTF-16 and Latin-1 natively («Other encodings need the encodings extension or conversion
beforehand»): Earendel converts Windows-1252 to UTF-8 itself (encoding_rs) before reading.

## 3. Recommendation: DuckDB in the Rust host, calamine for spreadsheets

- Exact: `DECIMAL(38, s)` sums with the scale the file uses; dates as `DATE`.
- Scale: parallel CSV reader, columnar storage, out-of-core with `memory_limit`; the same engine for
  a 5 KB and a 5 GB file.
- SQL is the query language local and cloud models know best; DuckDB's dialect is forgiving
  (`GROUP BY ALL`, `date_trunc`, `strftime`, `current_date`).
- One engine, one place: `earendel-host` already serves the job tools and the chat's helpers
  (`/earendel/web/search`), so the chat and the job get identical answers.
- Rejected: Polars (heavier build, weaker exact-decimal story, SQL subset); SQLite (floats, slow
  import); pandas in the chat (memory; the job is Rust); DuckDB's `excel` extension (downloads at
  run time).
- Cost: the bundled C++ build adds minutes to a clean `cargo build` and ≈ 30–40 MB to
  `earendel-host` (measured in §7).

## 4. Design

**Crate `host/crates/tables`** (`earendel-tables`):

1. *Open.* The file is identified by canonical path, size and modification time; its prepared copy
   lives in `<cache>/<sha256>.duckdb` with the card in `<sha256>.json`. Preparing happens once,
   under a per-file lock; the cache is pruned to a size cap, oldest first.
2. *Text files* (`.csv`, `.tsv`, `.txt`): encoding from the BOM, else UTF-8 when valid, else
   Windows-1252 converted to a UTF-8 copy; separator among `;` tab `|` `,` by the same rule as
   `earendel_tabular.delimiter`; the header is the first of the first 30 rows that is as wide as the
   table (lines above it are reported as title lines and skipped). Column names: as written, an
   empty name becomes `colonna_N`, duplicates get `_N`.
3. *Spreadsheets* (`.xlsx`, `.xlsm`, `.xls`, `.ods`, at most 512 MB): each archive entry is inflated
   under a 2 GB byte budget into a stored copy, `.xlsx` cells are streamed (no dense sheet in memory,
   at most 200 million cells), then calamine; every sheet becomes a normalised
   UTF-8 CSV (point decimals, ISO dates) and then a table named after the sheet; a header row under a
   row of merged cells becomes «gruppo / colonna».
4. *Types* are decided on every row (one scan): a column is a number when every filled cell is one
   (decimal comma with thousands dots, or decimal point with thousands commas; `€`, spaces ignored),
   an integer code with leading zeros stays text, a date when every filled cell is dd/mm/yyyy (or
   mm/dd/yyyy when a second part exceeds 12) or yyyy-mm-dd. Numbers become `DECIMAL(38, s)` with the
   largest scale seen, so sums are exact; dates `DATE`.
4b. *XML exports* (`.xml`): two streaming passes (quick-xml). The first counts element paths; the
   record is the outermost repeated element that carries fields (attributes or child elements), its
   attributes and the text of its descendants are columns («cliente/nome», «cliente/attr»). An
   element with fields that repeats inside a record (an invoice's lines) is a table of its own named
   after the element; every table has `_record`, the record's number, so
   `JOIN riga USING (_record)` joins lines to their invoice. A value repeated inside one record is
   joined with «; ». The second pass writes one CSV per table, then the same typing as any CSV.
   Declared encodings other than UTF-8 are not converted yet.
5. *Card*: rows, per column type, filled and empty cells, min and max, a few distinct values for
   short text columns, 5 sample rows, and how the file was read. Its text form is about 1–3 KB.
6. *Query*: one SQL statement, wrapped as `SELECT COLUMNS(*)::VARCHAR FROM (<sql>) LIMIT n+1`, on a
   read-only connection with `enable_external_access = false`, extension autoload and autoinstall
   off and the configuration locked (no file reads or writes, no network); `memory_limit`, 4 threads,
   a time limit (interrupt). Values come back as the engine prints them (exact decimals, ISO dates),
   at most 50 rows (200 when asked), the total row count, the SQL as run. `oggi()`, `today()` and
   `current_date` are replaced by the Mac's local date (DuckDB without ICU reads UTC).

**Job**: `query_table {path, sql?, limit?}` in the shared tool table (`developer_tools.rs`), for
every model, local or cloud, and the subagents that read. Without `sql` it returns the card. The
path is a project file or one of the person's files in `build/in/` (a file kept only in memory is
written to the cache first).

**Chat**: the host serves `POST /earendel/tables` (local key, same Host and Origin rules as the web
search), restricted to files in Open WebUI's uploads folder. `context_budget.py` puts the card of a
table attachment in the prompt (full context, so Open WebUI asks no search queries), and the
`query_table` method of the chat's tool module runs queries. `serve.py` replaces Open WebUI's CSV
and Excel loaders by one that stores only the header and first lines, so a table is never embedded
row by row. A small CSV (≤ 24,000 characters) still goes whole with its exact figures, as before.

**Guard on figures.** An answer about an attached table quotes only numbers that came from a query
result, the card or the filter's exact figures: the chat's `query_table` records each result per
chat (`earendel_tabular.remember_figures`), the filter's inlet marks a turn that carries a table, and
its outlet (`earendel_tabular.guarded_answer`) checks every figure of the answer (numbers of at least
100 or with decimals, written the Italian or the English way, rounding to 0–2 decimals allowed;
years, dates, percentages and small counts are not figures). No query result in the chat and a
figure in the answer: the answer is replaced by a plain sentence that the table could not be
queried and no figure is given. Figures no query gave beside verified ones: a note names them. The
tools' errors and the system note also tell the model to give no figure when a query fails.

**Reminder.** On a table turn the filter also ends the person's own message with one generic line
(the rows are not here; call query_table for every figure): live final28i showed Heavy answering
follow-ups from nothing despite the system note. A table the host cannot prepare is shown to the
model as «Non riesco a preparare la tabella: <motivo>», which the answer must begin with, and the
reason goes to the host's and the chat's logs.

**End-to-end check without a model** (`tests/test_big_tables_end_to_end.py`): for a ledger shaped
like the live file, a movements CSV (100,000 rows; 2,000,000 with `EARENDEL_E2E_FULL=1`), a
two-sheet workbook with a title row and decimal commas, and an XML export, the request Open WebUI
sends goes through the host's real routing (with a classifier that answers run_command or
start_project), the real filter, the chat tool under Open WebUI's file rule, the host's real tables
route (`earendel-tables-check`, a test binary) and the outlet. It asserts the card and the system
note are in the model's request with no file item left for retrieval and no row past the sample,
that every question in `tests/live/big_tables_questions.json` routes to the chat, that the queries
give the true figures, and that an invented figure is named or refused.

## 5. Safety

Read-only engine, external access off after the copy is built, locked configuration, one statement
wrapped in a SELECT, time and memory limits, results capped. Workbooks: a size cap, a real inflate
budget (declared zip sizes can lie) and streamed cells (security review 2026-11-03). Residual: the
workbook is parsed in the host process, not in a helper process with its own memory limit as the
documents crate does for read_file. Cells from the file are the
uploader's text: they reach the model as data in the card or the result, never in the system
message. The chat endpoint accepts only files under the chat's uploads folder.

## 6. Limits and follow-ups

- A job receives attachments as bytes: files over the document limit are not copied into the job
  (`tool_loop.rs` `add_inputs`). A GB table reaches a job only as a project file today; passing
  attachments by path is a follow-up.
- Formulas in a workbook are read as their last computed value (calamine), as the xlsx skill's
  `data_only` pass does.
- Writing results back to a spreadsheet stays with `write_file`/programs.

## 7. Measurements

Release build, MacBook Pro M2 Max 64 GB, `memory_limit` 4 GB, 4 threads; generated invoice ledger
(18 quoted columns, BOM, `;`, decimal commas, dd/mm/yyyy, invented names), 2026-11-03:
`cargo test -p earendel-tables --release --test tables -- --ignored --nocapture two_million`.

| Measure | 2,000,000 rows (369 MB) |
|---|---|
| First card (prepare once) | 16.2 s: read 0.95 s, type inference 8.9 s, typed copy 6.1 s, card 0.18 s |
| Card again (cached) | < 1 ms |
| Group-by total (`sum("Residuo")` by agent) | 24 ms, exact to the cent |
| Top-N (5 clients by total) | 29 ms |
| Date bucket (overdue > 90 days, `oggi()`) | 26 ms, exact to the cent |
| Peak RSS of the test process | 2.1 GB |

The 900-row ledger, the workbook and the Windows-1252 cases run in about 1.2 s together in a debug
build. The inference is regex-bound: inferring on a sample and checking the whole column after the
cast would cut the first card roughly in half (follow-up). Not measured here: the size added to
`earendel-host` (DuckDB is linked statically) and a live chat turn (the coordinator's run).

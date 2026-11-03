# Live checks for big tables (docs/design/big-tables.md)

For the coordinator's live run through the app, never for prompts or rules: these questions must
not be written into any system prompt, tool description or routing rule.

1. `python3 tests/live/make_big_table_fixtures.py ~/Desktop/tabelle-prova [--full]` writes
   `scadenziario.csv` (874 rows, shaped like the live receivables file), `movimenti.csv`
   (200,000 rows, or 2,000,000 with `--full`), `registro.xlsx` (two sheets, title row, decimal
   commas) and `fatture.xml` (300 invoices with nested lines), all invented, plus `truth.json`.
2. For each file, attach it in a new chat and ask the ten questions of `big_tables_questions.json`
   in order, as follow-ups in the same chat.
3. Each answer passes when: the route is chat (never Comando or a project), a status line shows
   «Query su <file>: SELECT …», every figure equals `truth.json` (or a query you run yourself on the
   same file), and no figure appears without a query. An «insight» answer passes when its figures
   come from queries and it says which.

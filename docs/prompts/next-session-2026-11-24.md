# Next session after final29 (written 2026-11-24)

Paste this into a fresh Claude Code session opened in the Earendel repository. Everything it needs is in
the files named below, not in chat.

---

<context>
Earendel is a local, offline-first macOS workshop (native Swift app, Open WebUI chat, Rust host
`earendel-host`, embedded llama.cpp engine). On 2026-11-24 five branches of 2026-11-23 were merged into one
build, final29 (0.3.1-rc1). The full check passed, Apple notarized it and Gatekeeper accepted the stapled app. It includes llama.cpp b12649 with Inkling 2 Mini in the catalog and
`memory_mode` (two/one/auto, default two); the final28r fixes; Arc's questions and approvals as cards inside
the chat (no NSAlert); Fornitori/Modelli/selector in the t3code style. See ROADMAP › Now › final29 for what is verified. Before final29 the live inventory stood at
PASS 600/817 (73.4 %, final28s). Five unseen chat requests passed on final29 with Qwen3.6 35B coding Q4. The individual new interface and inventory rows still need live checks. Everything is
local: the repository has no remote. Start from `main` on a fresh `ai/<task>` branch.
</context>

<read_first>
1. AGENTS.md (§1 start-of-session steps apply).
2. ROADMAP.md › Now: the final29 paragraph, «High-priority defects» and «Model decisions of 2026-11-23». Read the overnight report `output/notte-2026-11-24.md` in the main worktree first, including the status of branch `ai/lavori-veloci`, before implementing any changes.
3. docs/LEARNINGS.md, the entries of 2026-11-05 (live inventory), 2026-11-23 and 2026-11-24 (Q4 reasoning in
   circles; stop screen checks only while the prompt is sent).
4. Live results: `output/live/inventory/<part>.md` and `final28s-note.md`; rows of part I in
   `tests/live/inventory_parts/part_i.py` (never run live).
5. Model measures: `output/memoria-modelli/RAPPORTO.md` (worktree suspicious-mirzakhani-d662b4) and
   `output/inkling-2-mini/RAPPORTO.md`, `turbina-volo.md` (worktree suspicious-almeida-074e67).
</read_first>

<tasks>
Do them in this order. Each one ends with its live row passing on a new build, not with unit tests alone.
1. High-priority defect: a single HTML page asked in chat took 36 min to reach `finish` with Inkling 2 Mini Q8, and review was still running at 47 min (generator
   `main.js` instead of the HTML, a write_file refused with restricted_file, long reasoning before every step).
   Read `turbina-volo.md` and the job's evidence first; target under 10 min, with generic fixes only (never a
   task's content in prompts or tools).
2. Live rows on final29, one driver at a time: chat cards (H-047, H-094, F-070, G-093, G-096…G-098; confirm the
   card sits under the last message and that the driver's AXPress counts as a trusted click, or make it click
   for real); Fornitori/Modelli/selector I-001…I-008 (⌘1/⌘2 with the menu open against the View menu, the cut
   «Salva» of the daily budget); final28-difetti rows H-046, H-076, A-106, H-060, Concisa in chat, 5+2 new
   routing requests written on the spot. H-082/G-143 need Giuseppe's direct yes to delete the 10 test proposals.
3. `memory_mode` live: first word, routing and a long document with «one» and «auto», then the per-level ranking
   (all at 256K, Q8 where it fits; Inkling 2 Mini as a candidate for Medium and Heavy). The default is the
   founder's call after the ranking: bring him the table.
4. Then the other FAIL/BLOCKED rows of the inventory, and a new percentage.
</tasks>

<how_to_work>
- Read the actual error or evidence of a failing row before forming a hypothesis. A row that failed while the
  engine restarted, or while the Mac was busy, is invalid, not failed: rerun it once the engine is stable.
- Screen-driven checks pause for the person only while the prompt is typed and sent; waiting and reading logs
  need no screen. Never run two model jobs at once (check `curl -s localhost:11434/api/ps` and other sessions).
- Builds and tests at low priority (`nice -n 15`, half the cores) when other sessions use the GPU.
- After swapping builds, check `pgrep -f <old build path>`: the engine outlives an app swap.
- Rows that change a setting restore it; a row's check is rewritten in the same change that alters its behaviour.
- Delegate independent parts to sessions via start_session with structured briefs; never two writers on the
  same files.
</how_to_work>

<stop_and_ask>
Ask Giuseppe, in Italian, before: pushing or publishing anything; installing into /Applications; touching
credentials or API keys; moving or deleting anything (list each path and ask item by item; never empty the
Trash; never touch other projects' files); changing a model default; opening `bench/gate/`. Cloud tests spend
at most what is left of the 20 USD budget (check cloud-usage.json first).
</stop_and_ask>

<done_when>
The HTML-page defect is under 10 min on a new build, the final29 live rows above have a recorded result, the
`memory_mode` ranking table is ready for Giuseppe, and ROADMAP, PROGRESS (Italian), LEARNINGS and CHANGELOG
are updated with the new percentage. End with a short report to Giuseppe in Italian: the percentage before and
after, what was fixed, and what still needs him.
</done_when>

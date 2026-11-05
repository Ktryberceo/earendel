# Next session after the final28 live inventory (written 2026-11-05)

Paste this into a fresh Claude Code session opened in the Earendel repository. It continues the
coordinator's work of 2026-11-03/05; everything it needs is in the files named below, not in chat.

---

<context>
Earendel is a local, offline-first macOS workshop (native Swift app, Open WebUI chat, Rust host
`earendel-host`, embedded llama.cpp engine). From 2026-11-03 to 2026-11-05 every control of the app
(817 rows: the final26 inventory A–G plus part H for the tools added since) was driven live on the
real app by `tests/live/inventory.py`, five passes with fixes in between. Final result on build
final28r (0.3.1-rc1, the code now on `main`): **PASS 595/817 (72.8 %)**,
FAIL 33, BLOCKED 20, NOT_RUN 169. The NOT_RUN rows need Giuseppe (voice, accounts, keys, downloads),
so about 80 % is the ceiling without him. Everything is local: the repository has no remote.
`ai/final27` was fast-forwarded into `main` on 2026-11-05: start from `main` on a fresh `ai/<task>` branch.
</context>

<read_first>
1. AGENTS.md (the operating manual; its §1 start-of-session steps apply).
2. ROADMAP.md › Now: the "final28 live inventory" paragraph and the two founder requests under it.
3. docs/LEARNINGS.md, the entry "2026-11-05 — Live inventory: what five passes over 817 controls taught".
4. The live results (ignored by git, so copied into the main checkout's `output/live/inventory/`):
   `<A–H>.md`, and `<part>.jsonl` where the last line per ID is the current result; plus
   `output/final27-esiti.md`.
</read_first>

<tasks>
Do them in this order. Each one ends with its live row passing on a new build, not with unit tests alone.
1. Real failures, smallest first:
   - personality «Concisa» barely shortens answers (72 → 66 words; «Calorosa» works);
   - B-006: a helper's «Ferma» does not stop that helper;
   - F-015: the reasoning menu has no «Sforzo» section;
   - part H: H-046 view_image, H-047 ask_person, H-060 cloud write_file card, H-070/071/072 routing by
     rule, H-076 status bar, H-082 memory proposal.
   Then the other FAIL/BLOCKED rows of `output/live/inventory/*.md`.
2. Founder request: a job's choice for the person (`ask_person`, and approvals) appears as an
   interactive card inside the chat, under the turn that asked it, not as a native macOS window
   (`packaging/ArcActivity.swift:356-394`). Show Giuseppe the design before building it.
3. Founder request: the provider and model configuration (Impostazioni › Fornitori, Modelli, the model
   selector) takes inspiration from t3code (https://github.com/pingdotgg/t3code): provider icons,
   clear menus, fewer words. Study t3code's UI first; propose to Giuseppe before changing anything.
4. Hand-over of the next release: `scripts/check.sh` green once on the final tree, merge into `main`,
   build, notarize, Gatekeeper. (final28r was notarized from `main` on 2026-11-05, see ROADMAP.)
</tasks>

<how_to_work>
- Read the actual evidence of a failing row (its `evidence`, the app's logs) before forming a
  hypothesis. A row that failed while the engine restarted, or while the Mac was busy, is invalid, not
  failed: rerun it once the engine is stable.
- Live checks drive the real Mac: run them only when Giuseppe is not using it (the suite stops on its
  own when he moves) and only one driver at a time. Dry runs write under `output/live/inventory/dry/`.
- Rewrite a row's check in the same change that alters the behaviour it describes, so no row is left
  CHANGED.
- After swapping builds, check `pgrep -f <old build path>`: the engine outlives an app swap.
- Rows that change a setting must restore it (a row once left `approval_mode` on «always»).
- Delegate independent parts to sessions via start_session with structured briefs; never two writers
  on the same files.
</how_to_work>

<stop_and_ask>
Ask Giuseppe, in Italian, before: any inference run if Disctale may be running; pushing or publishing
anything; installing into /Applications; touching credentials or API keys; moving or deleting anything
(list each path and ask item by item; never empty the Trash; never touch other projects' files);
opening `bench/gate/`. Cloud tests spend at most what is left of the 20 USD budget (check
cloud-usage.json first).
</stop_and_ask>

<done_when>
The rows above pass live on a new build, the two founder requests are either built (after his OK on the
design) or have a design waiting for him, and ROADMAP, PROGRESS (Italian), LEARNINGS and CHANGELOG are
updated with the new percentage. End with a short report to Giuseppe in Italian: the percentage before
and after, what was fixed, and what still needs him.
</done_when>

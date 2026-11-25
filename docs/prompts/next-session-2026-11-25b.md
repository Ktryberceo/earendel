# Next session after 2026-11-25 midday

Paste into an AI coding agent opened in the Earendel repository, after AGENTS.md §1.

---

<context>
Earendel is a local, offline macOS workshop: a native Swift app with a chat (Open WebUI) and a Rust host
(`host/`) that runs coding jobs on local models through an embedded llama.cpp engine. Founder rules that shape
everything (ROADMAP «Founder decisions», AGENTS.md §9):
- The host never judges whether a delivery is right. It shows the facts of what ran; the person judges and
  iterates in the chat. When you work alone, YOU are that person: use every result as a person would, and for
  each wrong result find the cause in Earendel (routing, context, prompt, tool, sandbox, model limit).
- English first: the open-source launch is in English, so the app, Arc's answers and the docs must work in
  English before Italian.
- Light, Medium and Heavy are three distinct models the person chooses; on the 64 GB Mac one is loaded at a time.
- Speed matters for every job type; fix generic waste, never a single demo.
</context>

<state>
- main = 1702f618. Build to try: `/Volumes/M2 990 PRO/Earendel-builds/dist-unica-f72833bb/Earendel.app`
  (signed, not notarized, NOT yet tried live).
- It contains: defaults Qwen3.5 4B / Gemma 4 26B-A4B / Qwen3.6 35B-A3B (Q8 + MTP, weights on the SSD
  `/Volumes/M2 990 PRO/Earendel-bench-2026-11-24`); official centred provider logos; t3code-style panel toggles;
  chat Stop and the panel «■ Stop» stopping Arc (5be009fb); offline Python/Node libraries with npm in the sandbox;
  a shell runtime; delivery commands that work outside `build/venv`; chat while a job runs; corrections reaching
  a running job; a loop guard; whole rewrites only when the person asks.
- Live results of the previous build d3769b0d, with causes and file:line: `output/collaudo-unica/NOTE-lavoro.md`.
- Rust tests green except `crates/documents/tests/scanned.rs`, which fails under load in the full run and
  passes alone.
</state>

<read_first>
AGENTS.md; ROADMAP.md «Now»; docs/LEARNINGS.md; the last entries of docs/PROGRESS.md;
`docs/prompts/next-session-2026-11-25.md` (its last section is the open list);
`output/collaudo-unica/NOTE-lavoro.md`.
</read_first>

<task>
1. Try build f72833bb live in the real app, **in English first** (app language English, requests written in
   English in your own words), then in Italian: a bash script, a pandas analysis, an Express API with jest or
   vitest, a multi-file Python project with pytest, a Rust CLI with cargo test, and «make me an 8-bit football
   game with physics and sounds». Also try: a chat question in another chat while a job runs; a correction to a
   running job; the chat Stop and the panel «■ Stop»; the three panel toggles; the Fornitori logos. Any Italian
   left in the English UI or answers is a defect.
2. Fix, in this order, each with a failing test first:
   a. The model never sees visual output when only one model is loaded (view_image unavailable): the football
      game drew a quarter of the pitch and nobody noticed. Make `check_web` report what is drawn (blank share
      of each canvas, drawn bounds, elements outside the viewport) so a text-only model can see it.
   b. A chat in another chat waits about 83 s while a job runs (one model, one slot).
   c. A small Python project was split into three sequential sub-agents: 36 min. Delegate only when parts are
      large and independent.
   d. Rust word count: hyphenated words merged; the job deleted the example file its delivery command uses.
   e. The OCR test that fails under load.
3. One build with all fixes, tried live again in English.
</task>

<how_to_work>
- One model job at a time (`output/gpu.lock`, `curl -s localhost:11434/api/ps`).
- Builds and cargo target directories on the SSD (`EARENDEL_DIST_DIR`, `CARGO_TARGET_DIR` under
  `/Volumes/M2 990 PRO/Earendel-builds/`); keep the internal disk above 60 GB free.
- Back up `~/Library/Application Support/Earendel/model-engine.json` before a live test and restore it after.
- Read the real logs before forming a hypothesis: `~/Library/Application Support/Earendel/task-loop.log`
  (host), `open-webui.log`, `engine.log`, and the job journals `.earendel/journal/*.jsonl`.
- Small commits, conventional messages; merge into main only when the targeted tests are green.
</how_to_work>

<stop_and_ask>
Pushing or publishing, installing into /Applications, credentials or keys, money, deleting or moving anything
(list exact paths and ask item by item; never empty the Trash), files of other projects, `bench/gate/`.
</stop_and_ask>

<done_when>
Every request of task 1 judged by use in English and Italian, with time and cause in
`output/collaudo-<build>/RISULTATI.md`; fixes 2a–2e merged with tests; one build tried live; ROADMAP Now,
PROGRESS (Italian, ≤10 lines), LEARNINGS and CHANGELOG updated. Final report to Giuseppe in Italian, short,
without jargon, wrong results first.
</done_when>

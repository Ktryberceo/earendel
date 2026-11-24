# Next session after Codex's night and morning of 2026-11-24

Paste this into a fresh Claude Code session opened in `/Users/user/Repos/Formray/earendel`.
Everything it needs is in the files named below. It replaces `next-session-2026-11-24.md` (kept as history).

---

<context>
Earendel is a local, offline-first macOS workshop: native Swift app, Open WebUI chat, Rust host `earendel-host`,
embedded llama.cpp engine. Giuseppe, the founder, sets direction and judges results; reply to him in Italian,
short and without jargon, because he reads on the go and decides fast. You are the coordinator: delegate real
work to sessions (start_session, structured XML briefs, never two writers on the same files) and check their
results yourself before telling him anything is done.

State on 2026-11-24, late morning:
- `main` at c425deef = final29 (0.3.1-rc1, five branches of 2026-11-23, full check.sh green) plus today's docs.
  Notarized zip, checksum and Apple receipt: `output/dist-031-final29/` in the main checkout.
- Open branches, not on main:
  - `ai/lavori-veloci` (worktree `.claude/worktrees/lavori-veloci-notte`, 29 commits): faster delivery of a
    single HTML page (no generator `main.js`, direct authoring, reasoning cap in the local sampler, browser
    check, proportional review). Not yet verified end to end in the app.
  - `ai/memoria-modelli` (worktree `.claude/worktrees/suspicious-mirzakhani-d662b4`): `memory_mode` and the
    model-ranking campaign.
  - `ai/inkling-2-mini`, `ai/bench-bonus-franzon` (six bonus exercises), `ai/research-site-20261124`.
- Reports, copied into the main checkout so they survive archived sessions:
  `output/memoria-modelli/RAPPORTO.md`, `output/memoria-modelli/finestre/README.md`,
  `output/inkling-2-mini/RAPPORTO.md`, `output/inkling-2-mini/turbina-volo.md`.
- Codex's handoff: `docs/prompts/handoff-codex-2026-11-24.md`. Raw evidence:
  `/Volumes/M2 990 PRO/Earendel-bench-2026-11-24`.
</context>

<decisions_already_taken>
- Light, Medium and Heavy are tiers (slots), never models: always name the model and its configuration, because
  mixing them hides the real question of which model fits which tier.
- Test contexts: 256K for Medium and Heavy candidates; 32K for Light answering in chat; for Light routing, the
  smallest context that holds the real router prompt (`ROUTER_MODEL` in host/crates/host/src/chat_agent.rs).
  No other intermediate windows: they cost hours and decide nothing.
- Q8_0 for every candidate that has it (else the highest that fits), because Q4 made Inkling 2 Mini reason in
  circles. MTP on where supported; memory always measured with MTP included.
- Earendel must adapt to the machine's RAM (16 to 192 GB): the RAM budget for models (41.2 GB fixed today) and
  the per-tier choice become rules from measured memory, not constants.
- Every model comparison includes the bonus Franzon exercises (`ai/bench-bonus-franzon`) besides Arc Bench.
- Ranking: tasks really solved (hidden verifiers, L3 in the browser), then time to the right solution, then
  memory and speed. You recommend defaults per tier from the numbers; Giuseppe confirms.
- Heavy candidates measured at 256K: Inkling 2 Mini Q8 7/8 (~13 min/task), Qwen3.6 35B Q8 + MTP 6/8 (3 min 45 s,
  41.18 GB, at the limit), Gemma 4 26B Q8 6/8 (4 min 24 s, 31 GB), Flint 40B Q6 5/8.
- Screen-driven checks need the Mac idle only while the prompt is typed and sent.
</decisions_already_taken>

<known_defects>
1. False acceptance (most serious): the host declared a job verified after running 0/2 checks; a flight
   simulator was accepted with its altitude controls inverted. A result must count only when its check ran.
2. A single HTML page took 47 min (generator `main.js`, review as long as the job). Fix in `ai/lavori-veloci`,
   still unverified; plus a «standalone» page importing CDN scripts and a WebKit check without actions passing
   before an animation-loop error.
3. `memory_mode` «one», first start: the app stalled on «preparazione» when free RAM was below the model's need.
4. The engine logged «Unable to restore slot» (HTTP 400).
5. Prompt cache reported zero reused tokens between job calls (67 s to read 7.5K tokens).
</known_defects>

<read_first>
1. AGENTS.md §1 and §4; ROADMAP.md › Now; docs/LEARNINGS.md entries of 2026-11-23 and 2026-11-24.
2. `docs/prompts/handoff-codex-2026-11-24.md`, then the reports listed in <context>.
3. `git log main..ai/lavori-veloci`.
</read_first>

<tasks>
In this order; each ends with real use in the app, not unit tests alone.
1. Defects 1 and 2: rebuild `ai/lavori-veloci` on main, write a failing test for each, fix, then in the app run an
   unseen single-page request and the spinning-top request; measure time to first HTML, to finish and to a
   verified result. Target under 10 min. Merge when green.
2. Defects 3 to 5, each with a failing test first.
3. Model ranking: finish Medium and Light under the decisions above; one table per tier and a RAM rule with
   examples for 16, 32, 64, 128 and 192 GB; bring Giuseppe your recommended defaults for this 64 GB Mac.
4. Live rows still open on final29: chat cards (H-047, H-094, F-070, G-093, G-096…G-098), Fornitori/Modelli
   I-001…I-008, H-046, H-076, A-106, H-060, Concisa, 5+2 unseen routing requests. H-082/G-143 need Giuseppe's
   direct yes to delete the 10 test proposals in Memoria.
5. Docs at every merge: ROADMAP Now, PROGRESS (Italian), LEARNINGS, CHANGELOG, and a new next-session prompt.
</tasks>

<how_to_work>
- Only change what the tasks ask or what is clearly needed to finish them; no extra refactors or features.
- One model job at a time (`pgrep -fl llama-server`, `curl -s localhost:11434/api/ps`), because two at once make
  timings and memory meaningless; builds at nice 15 and half the cores while a model runs.
- Read the evidence of a failure before any hypothesis; a run on a loaded Mac or a restarting engine is invalid,
  not failed.
- Few builds: one integration build per day, real use in between. Commit at every checkpoint and keep progress
  in ROADMAP Now, so a new context window can resume from the files.
- Keep at least 60 GB free on the internal disk; big test weights may live on the external volume.
</how_to_work>

<stop_and_ask>
Ask Giuseppe, in Italian, before: pushing or publishing; installing into /Applications; credentials or keys;
moving or deleting anything (list each path, ask item by item; never empty the Trash; never other projects'
files); changing a model default or `memory_mode`; opening `bench/gate/`.
</stop_and_ask>

<done_when>
Defect 1 fixed and proven by a job that fails when its check fails; `ai/lavori-veloci` merged with a verified
single-page delivery under 10 min; the per-tier ranking and RAM rule handed to Giuseppe with recommended
defaults; open live rows recorded; docs updated. End with a short Italian report: what changed, measured
numbers, what still needs him.
</done_when>

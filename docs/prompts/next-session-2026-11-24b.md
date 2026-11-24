# Next session after Codex's night and morning of 2026-11-24

Paste this into a fresh Claude Code session opened in the Earendel repository. Everything it needs is in the
files named below, not in chat. It replaces `next-session-2026-11-24.md` (kept as history).

---

<context>
Earendel is a local, offline-first macOS workshop (native Swift app, Open WebUI chat, Rust host
`earendel-host`, embedded llama.cpp engine). The founder, Giuseppe, states direction and judges results; reply
to him in Italian, short, without jargon. You are the coordinator: delegate real work to sessions
(start_session, structured XML briefs, never two writers on the same files) and check their results yourself.

State on 2026-11-24, morning:
- `main` = final29 (0.3.1-rc1, commit 3398f6c2): five branches of 2026-11-23 merged, full check.sh green,
  notarized, Gatekeeper accepted. App in `output/dist-031-final29` of worktree laughing-bhabha-ec4ae4.
- Open branches, not on main:
  - `ai/lavori-veloci` (worktree lavori-veloci-notte, head a8334ae8, 29 commits): faster delivery of a single
    HTML page (no generator `main.js`, direct authoring, reasoning cap in the local sampler, browser check,
    proportional review). Not yet verified end to end in the app.
  - `ai/memoria-modelli` (worktree suspicious-mirzakhani-d662b4, 54 commits): `memory_mode` and the model
    ranking campaign (report `output/memoria-modelli/RAPPORTO.md`, campaign in `output/memoria-modelli/finestre/`).
  - `ai/inkling-2-mini` (1 docs commit), `ai/bench-bonus-franzon` (six bonus exercises),
    `ai/research-site-20261124` (published study site). Codex's research repo is on the external volume.
- Codex's handoff: [handoff-codex-2026-11-24.md](handoff-codex-2026-11-24.md). Raw evidence:
  `/Volumes/M2 990 PRO/Earendel-bench-2026-11-24`.
</context>

<decisions_already_taken>
- Light, Medium and Heavy are tiers (slots), never models: always name the model and its configuration.
- Contexts for model tests: 256K for Medium and Heavy candidates; 32K for Light answering in chat; for Light
  routing, the smallest context that holds the real router prompt (`ROUTER_MODEL`, chat_agent.rs). No other
  intermediate windows.
- Q8_0 for every candidate that has it (else the highest that fits); MTP on where the model supports it, memory
  measured with MTP included.
- Earendel must adapt to the machine's RAM (16 to 192 GB): the RAM budget for models (41.2 GB fixed today) and
  the per-tier choice become rules derived from measured memory, not constants.
- Every model comparison includes the bonus Franzon exercises (`ai/bench-bonus-franzon`) besides Arc Bench.
- Ranking criterion: tasks really solved (hidden verifiers, L3 in the browser), then time to the right
  solution, then memory and speed. Defaults per tier: you recommend them from the numbers, Giuseppe confirms.
- Heavy candidates measured at 256K: Inkling 2 Mini Q8 7/8 (~13 min/task), Qwen3.6 35B Q8 + MTP 6/8 (3 min
  45 s, 41.18 GB: at the limit), Gemma 4 26B Q8 6/8 (4 min 24 s, 31 GB), Flint 40B Q6 5/8. Q4 made Inkling
  reason in circles (4/8 to the cap); Q8 fixed it.
- Screen-driven checks need the Mac idle only while the prompt is typed and sent.
</decisions_already_taken>

<read_first>
1. AGENTS.md §1 and §4; ROADMAP.md › Now; docs/LEARNINGS.md entries of 2026-11-23 and 2026-11-24.
2. `handoff-codex-2026-11-24.md`, then `output/memoria-modelli/RAPPORTO.md` and `finestre/README.md`.
3. `git log main..ai/lavori-veloci` and the trottola/gattino reports on the external volume.
</read_first>

<tasks>
In this order; each ends with real use in the app, not unit tests alone.
1. `ai/lavori-veloci`: rebuild on main, reproduce and fix the two open defects (a page declared standalone that
   imports scripts from a CDN; a WebKit check without actions that passes before an animation-loop error).
   Then, in the app, an unseen single-page request plus the spinning-top request: time to first HTML, to
   finish and to verified result. Target under 10 min. Merge when green.
2. Model ranking: finish Medium and Light under the decisions above; one table per tier and a RAM rule with
   examples for 16, 32, 64, 128 and 192 GB; bring Giuseppe your recommended defaults for this 64 GB Mac.
3. Live rows still open on final29: chat cards (H-047, H-094, F-070, G-093, G-096…G-098), Fornitori/Modelli
   I-001…I-008, H-046, H-076, A-106, H-060, Concisa, 5+2 unseen routing requests. H-082/G-143 need Giuseppe's
   direct yes to delete the 10 test proposals in Memoria.
4. Docs at every merge: ROADMAP Now, PROGRESS (Italian), LEARNINGS, CHANGELOG, and a new next-session prompt.
</tasks>

<how_to_work>
- One model job at a time (`pgrep -fl llama-server`, `curl -s localhost:11434/api/ps`); builds at nice 15,
  half the cores, while a model runs.
- Read the evidence of a failure before any hypothesis; a run on a loaded Mac or a restarting engine is
  invalid, not failed.
- Prefer few builds: one integration build per day, real use between them.
- Keep at least 60 GB free on the internal disk; big test weights may live on the external volume.
</how_to_work>

<stop_and_ask>
Ask Giuseppe, in Italian, before: pushing or publishing; installing into /Applications; credentials or keys;
moving or deleting anything (list each path, ask item by item; never empty the Trash; never other projects'
files); changing a model default or `memory_mode`; opening `bench/gate/`.
</stop_and_ask>

<done_when>
`ai/lavori-veloci` merged with a verified single-page delivery under 10 min; the per-tier ranking and RAM rule
handed to Giuseppe with recommended defaults; the open live rows recorded; docs updated. End with a short
Italian report: what changed, measured numbers, what still needs him.
</done_when>

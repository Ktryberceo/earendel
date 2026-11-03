# Memory plan: the host decides what stays loaded

Status: implemented in `host/crates/engine/src/plan.rs` (the budget and the resident set) and
`policy.rs` (every decision), 2026-11-02. Idea from DwarfStar (ds4,
`output/dwarfstar-studio/RAPPORTO.md` §1); no code copied.

## Problem

On final27d (2026-11-02) swap was 19 of 20.5 GB with Heavy loaded, and engine.log shows the
Light/Heavy cycle of LEARNINGS 2026-10-29: «qwen3.6-35b-coding unloaded to make room for qwen3.5-9b
(11.1 GB; 8.4 GB available, 25.4 GB loaded)», then the reverse. The facade's `make_room` asked macOS
how much memory was free. When the Mac swapped because of other apps, the reading said no, and the
two models the chat and the jobs need unloaded each other. The router evicted by itself too:
`--models-max 3` sends the least recently used model away when a fourth one is asked for.

## Footprint

What a model takes (GB, 10^9) is llama-server b11960's own measure at 262144 tokens per slot, q8_0 KV
(`catalog::memory_gb`, LEARNINGS 2026-10-31): Light 11.09, Medium 26.56, Vision 26.73, Heavy
25.35 + 3.61 per extra slot, embedding 3.77 at 4096. It already contains weights, KV and compute
buffers. A file from «Usa per» uses its own measure (`entry_memory_gb`). On disk the weights are Light 5.63 (+0.92
projector), Medium 16.81, Heavy 21.72, Vision 5.03, embedding 2.50.

## Budget

`budget = RAM − reserve`. The reserve covers macOS, Docker's VM (22 GB measured with an 8 GB
setting), Open WebUI, the host and the person's apps. Default `max(16 GB, 40 % of RAM)`, the reserve
the 60 % budget already implied, so no tested number moves; `memory_reserve_gb` in
`model-engine.json` overrides it. On 2026-11-02 the processes outside the models held the 64 GB Mac in
swap (18.0 of 19.5 GB) with only 10.4 GB of llama-server RSS: the reserve is not lowered.

| Mac | RAM GB | reserve | budget |
|---|---|---|---|
| 64 GiB | 68.72 | 27.49 | 41.23 |
| 32 GiB | 34.36 | 16.00 | 18.36 |
| 128 GiB | 137.44 | 54.98 | 82.46 |

## Resident set

Chosen in order until the budget is full, at start and again when «Usa per» changes a level:

1. Light, one slot: always (every chat message and every routing call uses it).
2. Heavy, with the most slots up to its cap (3) that fit beside Light.
3. The embedding model, if it still fits.

64 GiB: Light 11.09 + Heavy 2 slots 28.96 = 40.05 of 41.23; embedding not resident (it runs on
the CPU on request, as today). 32 GiB: Light and embedding (14.86); Heavy (25.35) does not fit the budget even alone.
128 GiB: Light + Heavy 3 slots + embedding = 47.43.

Coordinator's choice (2026-11-02, option B): the embedding model is resident only when it fits
after Light and Heavy; otherwise it loads on request. Embedding before Heavy (always warm) would cost
Heavy its second slot on 64 GiB (11.09 + 3.77 + 25.35 = 40.21); it is one line in `Plan::new`.
On the CPU (the default placement) the facade counts it at 0 GB on the GPU budget, as before: its
2.50 GB of weights are file-backed and pageable without swap. The rest, KV and compute buffers, is
≈1.3 GB (3.77 measured on the GPU less the weights): **da misurare dal vivo** (RSS of its
llama-server child minus its file-backed pages, `footprint` or `vmmap --summary`). If it is larger,
count it in `memory_of` for CPU placement. On the GPU it counts 3.77 and waits when it does not fit.
While swap grows it is judged by its whole size on the CPU too (`Model::cpu_gb`, 3.77 with the
margin against the strict figure), and a document's pieces wait for the growth to pass, one at a
time with growing pauses, for at most two swap windows (final28b: each piece refused on the spot,
«servono 0,0 GB», dozens of engine.log lines within seconds).

## The decisions: one rule (since 2026-11-02, `policy.rs`)

Every decision is a pure function of a view (the models: GB, loaded, busy, resident, kept; what
macOS reads; swap's growth) in `host/crates/engine/src/policy.rs`. The facade only builds the view and
carries the decision out. `tests/memory_sim.rs` runs the same functions over recorded memory
timelines and checks eight invariants on every step (below).

**A load fits** when the model (with Light still to load beside a resident) plus the 5 GB margin
is within the reading plus what idle models that may leave free and the loaded models stay within the
budget; or, while swap is steady, it takes the place of idle models at least as large. The reading is the larger of the strict figure (free + file-backed + purgeable pages
less the loaded weights) and macOS's own estimate (`memory_pressure`'s free percentage) while swap is
steady, the strict figure alone while swap grows (final27r: the strict figure said 3.8 GB with macOS at
53 % free and swap still, under eight compilers of other sessions, and Heavy waited). Each figure is
the lowest room outside the engine of the last two minutes (`ROOM_WINDOW`, sampled by the reaper every
tick; each reading recorded with what the engine's models held then, and not recorded within 20 s of
a change of them, `ENGINE_SETTLE`), less what the engine holds now: room that appears for a moment
outside the engine is not room (final27s: during «Riavvia ora» the old app, host and Open WebUI had
quit, the reaper loaded Light into their memory, the new copies took it back, swap +5.9 GB), and what
the engine frees itself counts at once (final27u: a job unloaded Light and Heavy to bring Heavy back
with two slots, and Heavy waited 2 min 15 s on the readings taken before). Swap growing (> 0.5 GB in
the last minute) leaves only the strict figure: it stops a load that figure cannot hold with the
margin, and a model on the CPU whose own size it cannot hold, but not one that fits in it (final27v: swap had grown 0.9 GB before a
job, from nothing the job loaded, and Heavy waited with 36.4 GB free for its 34.0). The same rule holds for every model, Light included: Light is no longer a floor that loads whatever macOS
reads (final27f: 7.6 GB available, swap +6 GB).

**Who may leave**, only when idle and only as many as needed (none when the load would not fit
anyway): models outside the plan, always (a kept one of 20 GB or more only for a larger model);
residents but Light for the person's explicit choice (a preload, or a chat naming Medium); Light for
Heavy when the two do not fit together and Heavy fits alone (Heavy first, final27h).

**Who answers** a request for a model that does not fit: a loaded chat model (Heavy, Light, Medium;
for images one with a projector), else a resident that fits, with a note that opens the answer;
otherwise 503 with the reason. Nothing waits for memory. Light's own requests (the classifier) while
it yields go, without a note, to the chat model loaded in its place, Heavy or the person's Medium, so
they never send that model away.

**Residents later**: the reaper (`Policy::tick`, only while no request runs) loads Light back beside
a loaded Heavy after it has yielded for 5 minutes and fits, else the first kept resident that fits,
Light first. At a start where Light and Heavy do not fit together but Heavy fits alone, Light yields
before it loads. A resident that waits says «aspetta che il Mac liberi memoria» for 10 minutes
(`WAIT_MAX`); then the note says the resident model answers «finché non si libera memoria».

**Notes** print the decision's own numbers: GB needed and GB left (the smaller of the budget's room
and the reading's less the margin), so needed > left whenever memory refused; while swap grows the
note says so too («lo swap è cresciuto di N GB»). engine.log prints the same sentence.

**Heavy's slots** at a load (`policy::heavy_slots`, used by the facade's `planned_slots` and the
simulator): as many as fit in the settled strict figure beside Light still to load and the margin, and
one while swap grows (final27v: Heavy loaded with two slots right after swap grew, and ran a job under
held pressure for 11 minutes).

**Held pressure** («warn» or worse for 30 s, `relieve_pressure`) unloads an idle Heavy with two slots
to come back with one. A busy Heavy is not cut: it unloads the moment its running requests end, and
requests for it that arrive meanwhile wait for that, then load it with one slot (final27v: a job kept
it busy, and the step-down came after 695 s).

Unchanged and outside the policy: a developer job holding Light out under pressure (`job_open`), the
documents model on the GPU only when it fits (`place_documents_model`), «Libera memoria».

### Invariants the simulator checks

Timelines: idle Mac, the founder's apps (≈23 GB beside Light by the strict figure, 44.6 by macOS's),
the same apps with macOS's figure tight, apps growing during a job, Docker at start (25.9 GB
available), compile load (final27r: strict 3.8 GB, macOS 36.4, swap steady), two app restarts with the old
copy's memory free for a moment (final27s), swap full but steady,
swap growing, memory going up and down, a job that unloads Light and Heavy to bring Heavy back with
two slots (final27u), the same job after swap grew 0.9 GB with 36.4 GB free by the strict figure
(final27v). The simulator takes macOS's figure as memory that can be used
without swap; only live use can confirm that. Requests:
chats on each level, the classifier, a job with chats during it, a document, an image, a cloud chat,
Verifica, held pressure.

1. No load grows swap; while swap grows, a load leaves the margin by the strict figure alone, a
   model on the CPU by its own size.
2. No model serving a running request is unloaded.
3. Light and Heavy swap roles at most once per change of memory; Light's calls never send away the
   chat model the person is using.
4. Every note's numbers are the decision's and say why.
5. Every request is answered in its step; a resident's note stops saying «aspetta» after `WAIT_MAX`.
6. The person's explicit choice loads whenever it fits once idle models but Light left.
7. Heavy, asked by a request, never waits when the memory outside the engine has been the same for
   `ROOM_WINDOW` and Heavy fits once the idle models leave (final27u); while swap grows, by the strict
   figure (final27v).
8. Heavy loads with a second slot only while swap is steady and the strict figure leaves the margin
   beside it (final27v).

Each invariant was checked against a mutation of the policy back to an old behaviour (Light always
loads, growth ignored, waits forever, busy models evicted, the explicit choice unable to unload, the
note printing the budget, Light reloaded under Medium, Light returning without Heavy, swap growth
stopping every load, two slots while swap grows): each breaks it. The step-down of a busy Heavy is
the facade's (`held_pressure_steps_a_busy_heavy_down_as_soon_as_its_running_request_ends`).

## Router flags and host decisions

| Today | With the plan |
|---|---|
| `--models-max 3`: the router evicts the LRU model at the fourth | `--models-max 0` (no count limit): only the host unloads |
| `--models-memory-margin 2048` | unchanged: a last-resort guard at Metal's 53 GiB, never reached within 41.2 |
| keep_alive per request (`facade.rs`) | unchanged; Light and Heavy are kept forever, so the reaper never takes them |
| Heavy's slots from 55 % of RAM, then the reading at load | the plan's slots are the cap; the reading at load may still lower them (`heavy_slots_available`) |
| `make_room` reading-based for every model | one rule for every model: the reading and the budget (`policy::fit`) |

## mlock for Light

llama-server b11960 has `--load-mode mmap+mlock`. A spare router (port 47399, no weights loaded)
accepted `load-mode = mmap+mlock` in a model's preset section and passed it to the child. Light
gets it by default (`mlock_light: false` turns it off). macOS's memlock limit is unlimited. When a
Light load fails, the engine writes the preset again without mlock and retries once. This keeps
Light's 5.6 GB of weights out of swap, the cause of the 14 s first answer. It also takes those
5.6 GB from what macOS can page. Not measured live yet.

## What must be verified live

First: with macOS's figure deciding, Light and Heavy both load beside the founder's apps and under
compile load; watch swap and held pressure for a session (final27h: pressure held at «warn» with both
loaded at two slots). If swap grows after such loads, the stop prevents the next load but does not
undo this one: then lower the share of macOS's figure that counts.

Swap growth over a session with the founder's apps (Light yields, Heavy alone, no swap growth at
start); the classifier on Heavy (target ≈2 s); a Medium chat replacing the idle Heavy and Heavy back
after Medium's keep_alive with no Light reload in between; Docker on at start: Light answers with the
note, «finché non si libera memoria» after 10 minutes, Heavy loads by itself once Docker stops; a
document attached with swap growing waits for it to settle, and loads at once when the strict figure
holds the documents model's 3.77 GB with the margin;
`vmmap`/`footprint` of Light's process shows the weights wired.

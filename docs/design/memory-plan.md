# Memory plan: the host decides what stays loaded

Status: implemented in `host/crates/engine/src/plan.rs` (2026-11-02). Idea from DwarfStar (ds4,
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

## Rules

- A resident never makes room for another model, and never unloads for a non-resident one. A
  resident always loads: the plan reserved its room within the budget, whatever macOS reads now.
- Only idle non-residents (Medium, Vision, a non-resident embedding model) unload to make room,
  idlest first, as before.
- A non-resident chat model that does not fit beside the residents, after the idle non-residents left, is not
  loaded. The chat request goes to a resident chat model (Heavy when loaded, else Light). The answer
  starts with an Italian note, for example «_Arc Medium non entra adesso in memoria accanto ai
  modelli che restano caricati (servono 26,6 GB, ne restano 1,2 dei 41,2 per i modelli): rispondo
  con Arc Heavy._». A non-chat model (vision, embedding on the GPU) gets 503 with the same
  reason and what it waits for: «Non lo carico per non mandare il Mac in swap: aspetto che un
  modello non residente lasci la memoria. Riprova tra qualche minuto.»
- Explicit entry: a preload (Ollama's empty request) of a non-resident model, or a chat that names a
  non-resident chat model (Medium, which only the person picks: the chat's selector, Verifica; final27o), is the person's
  choice. An explicit entry counts macOS's own estimate of what is available too (the larger of it and the strict reading) while swap is not growing, and a model no larger than the idle residents leaving for it always fits the reading (final27p). Idle residents in its way are unloaded and logged as «unloaded explicitly». When the
  non-resident leaves (its keep_alive ends), `rewarm` loads the residents again.
- Unchanged, already explicit and logged: a developer job holding Light out under pressure
  (`job_open`), held pressure bringing Heavy to one slot, «Libera memoria».

## The fixed budget is a ceiling; what macOS has free decides each load

final27f (2026-11-02): with Docker off the plan let Heavy load with 25.9 GB available and Light
then with 7.6, and swap went from 12.4 to 18.4 GB during the 34 s start (≈9 GB wired outside the
models). So a resident other than Light loads only when it fits, beside Light (loaded, or still to
load unless a job holds it out) and the 5 GB margin, in what macOS has available at that moment,
after idle non-residents leave. Heavy's slots are chosen the same way (`planned_slots`). Until it
fits, Heavy is kept and waits: a preload answers `done_reason: "deferred"`, a chat for Heavy is
answered by Light with «_Arc Heavy aspetta che il Mac liberi memoria (servono 41,4 GB insieme ad Arc
Light, macOS ne ha liberi 25,9): rispondo con Arc Light._», and `rewarm` loads Heavy by itself once
it fits. Light is the floor: it always loads. engine.log says each decision («… waits for memory»,
«… preload deferred», «…: N slots for this load»).

### What counts as available (final27g)

On final27g Heavy never loaded: with swap almost full (18.5 of 20.5 GB) the reading was vm_stat's
free + inactive + speculative + purgeable (22.1 GB), while `memory_pressure` said 64 % free and much
of the memory was file pages (a good part Heavy's own GGUF from its previous load). File-backed
pages are dropped, never swapped, so the figure is now free + file-backed + purgeable pages, less the
weight files of the models loaded now (also file-backed, but in use). Heavy's own cached file pages
count as available, which is right: loading Heavy reuses them. The no-swap guarantee is the swap
trend: swap grown by more than 0.5 GB in the last minute keeps a waiting resident out whatever the
reading says. The chat note and engine.log print the same sentence with the same numbers, and
engine.log says «… was waiting for memory: it loads now» when a waiting resident loads.

### When Light and Heavy do not both fit: Heavy first (final27h)

With the founder's apps open (anonymous 17.7 GB, wired 20.2 GB with Light) about 23 GB are left
beside Light for Heavy's 25.4 plus the margin; two better measures of free memory did not change that
(LEARNINGS 2026-11-02). So when Heavy does not fit beside Light but fits alone, Heavy has priority:
an idle Light is unloaded once («roles swapped» in engine.log) and yields its room. Requests for Light,
the classifier's among them, go to Heavy as they are (thinking stays off, no note in the answer), and
a preload of Light answers `deferred`. Light comes back by itself after `light_return_after` (5 min)
once it fits beside Heavy with the margin, within the budget, and swap is not growing. Nothing unloads
Light or Heavy for the other in any other case, so there is at most one swap of roles per change of
memory. The documents and images models still load only when they fit, else they wait and say so.

## Router flags and host decisions

| Today | With the plan |
|---|---|
| `--models-max 3`: the router evicts the LRU model at the fourth | `--models-max 0` (no count limit): only the host unloads |
| `--models-memory-margin 2048` | unchanged: a last-resort guard at Metal's 53 GiB, never reached within 41.2 |
| keep_alive per request (`facade.rs`) | unchanged; Light and Heavy are kept forever, so the reaper never takes them |
| Heavy's slots from 55 % of RAM, then the reading at load | the plan's slots are the cap; the reading at load may still lower them (`heavy_slots_available`) |
| `make_room` reading-based for every model | residents by the budget only; non-residents by the budget and the reading |

## mlock for Light

llama-server b11960 has `--load-mode mmap+mlock`. A spare router (port 47399, no weights loaded)
accepted `load-mode = mmap+mlock` in a model's preset section and passed it to the child. Light
gets it by default (`mlock_light: false` turns it off). macOS's memlock limit is unlimited. When a
Light load fails, the engine writes the preset again without mlock and retries once. This keeps
Light's 5.6 GB of weights out of swap, the cause of the 14 s first answer. It also takes those
5.6 GB from what macOS can page. Not measured live yet.

## What must be verified live

Swap growth over a session with Light and Heavy kept; Light still loaded after a developer job
(first chat answer ≈7 s, not 14); a Medium request answered by Heavy with the note, and a Medium
preload unloading Heavy explicitly and Heavy returning after it; `vmmap`/`footprint` of Light's
process shows the weights wired.

# M1.0 — The chat is an agent with tools, not a router

Date: 2026-10-18. Task: ROADMAP M1.0. Code: `scripts/chat_agent.py`, `task_loop.route_entry`;
evaluation: `bench/routing/`.

## Why

On 2026-10-18 the founder's first request to 0.1.26 failed before any code was written:
"…dei defenders che non permettoo la modifica" matched the keyword exclusion
`non (\w+ ){0,3}modific…`, the request was read as "do not modify", the file-action path
took it, Heavy generated for 90 s behind a blinking cursor and the answer was "no file
created" (LEARNINGS 2026-10-18).

A first fix replaced the keywords with an Arc Light classifier in front of the chat
(commit `33a9a6ec`). The founder redirected it the same day: requests can be phrased in
countless ways and any selector placed in front guesses. Assistants that work have none: the
model reads the request and acts by calling tools. That is the design below.

## Design

1. **First action by the chosen model.** At the task module entry (`route_entry`) the model
   the person selected (Light, Medium or Heavy) receives the recent conversation (last 6
   turns, 1,500 characters each; the saved branch is fetched when the request carries none)
   and three tools through Ollama tool calling, temperature 0, streaming:
   - `start_project(task, runtime, graphical, save_to_desktop)` → the existing developer job
     (tool loop or plan actor per the app setting, build, tests, review, Desktop copy);
   - `create_file(format)` → the existing file-action path (Open WebUI `write_file`);
   - `reply(kind)` → answer in the chat, or ask one short question when the request is
     unclear. Plain text without a tool counts the same; reading stops after 160 characters.
     The normal chat path then writes the answer, so attachments, web search and memory keep
     working. The cost is one extra prompt evaluation of the recent turns plus a short call.
   - Light thinks before choosing (`THINK_MODELS`); Medium and Heavy do not. When Heavy is the
     chat model, Light takes the first action (`AGENT_MODELS`, see Results); Heavy still writes
     the answer and does the project work.
2. **One decision for the whole turn.** The action travels in the body as
   `earendel_route`, bound to the SHA-256 of the user text; the developer runtime, the file
   path, the reasoning choice, the Open WebUI filter and the write_file tool all follow it. A
   route sent by the client is discarded. Routes are also remembered by text in the task
   module, so a follow-up ("procedi, mettilo sul desktop") finds its model-started project.
3. **"Progetto" button** at the top of the chat input (`X-Earendel-Project: 1`): an explicit
   override that offers only `start_project`. Not needed for things to work.
4. **Keywords decide nothing.** `developer_intent`/`file_contract` rules are consulted only
   to log `keyword_route` next to the model's route in diagnostics, flagging mismatches, and
   for direct Open WebUI calls that bypass the task module.
5. **No action in time** (`EARENDEL_AGENT_TIMEOUT_S`, 90 s, model load included): the turn
   continues as chat and the progress line says so.
6. **Visible progress on every path.** The progress line sits right above the message box
   (it was in the bottom-left corner): "Arc legge la richiesta e sceglie cosa fare" while the
   model decides, file phases ("File: il modello scrive il contenuto dell'allegato"), the
   developer phases, elapsed time, and "Percorso: progetto|file|chat (scelto dal modello |
   modalità Progetto | il modello non ha scelto in tempo)".

Requests without credentials get no model call (`route_entry` checks `auth_from` first).
Exact formats keep their parsers and get no route: REA (`Seleziona il progetto…:`), the
frontend prototype entry and the literal TXT export block.

## Method

- **Set**: `bench/routing/requests.json` v2, 105 requests (42 development in many styles,
  17 file, 18 chat, 10 simple instructions, 12 prohibitions addressed to Arc, 6 ambiguous
  where the right action is to ask), Italian and English. 24 are real (founder requests,
  bench U03–U05 requests, requests from tests and `reasoning.py` cases), 81 are paraphrases
  written before any agent run. Frozen; its SHA-256 is in every result.
- **First action correct** = `start_project` with the right runtime for development,
  `create_file` for a file, text otherwise. `expected.accept` widens a few items: a code
  snippet request may also start a project; an ambiguous "fammi un'app" may also be
  `start_project` with runtime unknown, after which the job asks for the runtime.
- **Runner**: `python3 bench/routing/evaluate.py --model <tag>` calls the app's own
  `first_action` (same prompt, tools, options) for each request as a new chat; writes
  `bench/routing/results/<date>-<model>-<git>.json`. Run only with no other model job active.
- **Baseline**: the old keyword rules on the same set: **78/105 (74.3 %)**, even when handed
  the right runtime for free. They lose 9 of 22 v1 development requests, including the
  founder's (sent to the file path, as in the app).

- **Tuning** only on `bench/routing/tuning.json` (33 requests, never in a measured set).
- **Held-out** `bench/routing/heldout-h1.json`, 52 new requests written after the v2 first pass
  and before any run on it: the uncontaminated measurement of the final configuration.

## Results

First action correct (files in `bench/routing/results/`):

| Configuration | Light | Medium | Heavy |
|---|---|---|---|
| Keyword rules (baseline), v2 | 74.3 % | 74.3 % | 74.3 % |
| First prompt, v2 first pass (`e4f059fb`) | 89.5 % | 93.3 % | 91.4 % |
| Final (`efada0c8`), v2 second pass (105, failures seen) | **100 %** | **99.0 %** | 93.3 % |
| Final (`efada0c8`), held-out h1 (52, unseen) | **100 %** | **100 %** | 96.2 % |
| Heavy chat model, first action by Light | = Light: 100 % / 100 % | | |

Latency of the first action (median / p90 on v2): Light 9.8 / 16.2 s (with thinking), Medium
13.4 / 22.4 s, Heavy 1.0 / 1.9 s. Medium loads cold in about 15 s on the M2 Max. The 90 s
timeout covers the worst measured case (32.7 s) with a cold load.

What changed between the first and the final configuration, and why:

1. **Output cap (harness bug).** With `num_predict: 200`, the three longest requests ended with
   `done_reason: length` and nothing emitted: Ollama releases a tool call only when it is
   complete, and the `task` argument did not fit. Cap 600, `task` at most 15 words, a cut-off
   call reported as `truncated`.
2. **Explicit `reply` tool.** "Call a tool before writing text" made Heavy start projects for
   "how do I make tea"; making text the default flipped Light the other way (project edits
   answered in chat). Three explicit tools made the choice symmetric.
3. **Light thinks first**: tuning 28 → 32 of 33 for about 7 s more.

Remaining errors of the final configuration on 157 requests: Medium 1 (a vague "crea qualcosa
di bello" started a Node project with a guessed runtime). Heavy 9: it starts projects for
read-only questions about a named project, a web search, a vague "make it better" and "where
do I start with a Python game", and creates a file for a short message to write. Two attempts
to fix Heavy failed (wording; thinking, which ran 40 s and still emitted no action on 13 of 33
tuning requests), so Heavy hands the first action to Light. Cost: about 9 s per Heavy turn
instead of 1 s.

Judgement calls in the labels: two "explain project X without changing it" requests are labelled
chat; only the project job can read local project files, so starting a read-only job is
defensible. They were left as failures rather than relabelled after seeing the results.

## Not verified yet

- **Native app.** The founder's request and the 50 requests in
  `bench/routing/native-app-sample.json` (20 drawn from v2 with a fixed seed before any result,
  30 written for the release gate and never run) still have to be sent through the real window
  with screenshots: computer-use access was declined in this session. Calls to the task-module
  API on 47321 are not native evidence and must be labelled as API. The installed task module did run this code (revision `040fdc57…`), and the live
  test `EARENDEL_LIVE_AGENT=<model>` passes for Medium and for Heavy→Light.
- Follow-ups without a model-routed ancestor in memory (after an app restart) still fall back
  to the keyword follow-up rules for project reuse.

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
   and two tools through Ollama tool calling, `think: false`, temperature 0, streaming:
   - `start_project(task, runtime, graphical, save_to_desktop)` → the existing developer job
     (tool loop or plan actor per the app setting, build, tests, review, Desktop copy);
   - `create_file(format)` → the existing file-action path (Open WebUI `write_file`);
   - text → answer or ask back. Reading stops after 160 characters of text and the normal chat
     path writes the answer, so attachments, web search and memory keep working. The cost is
     one extra prompt evaluation of the recent turns plus a few tokens.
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

## Results

Filled from `bench/routing/results/` after the runs.

# Cloud models with Arc's tools: what is sent today, what is missing, the plan

Status: 2026-11-02, written before the code. Nothing here was run against a provider, the running
app or the engine: every claim cites the code (`path:line`), the live chat database read in
read-only mode, or an official source. Where a claim could not be checked it says **non
verificato**. The privacy rules are those of [cloud-models.md §5](cloud-models.md) and do not change.

## Riassunto per Giuseppe

- Con una chiave (Anthropic, OpenAI, xAI) il motore sa già passare gli strumenti e riceverne le
  chiamate; i test con risposte registrate lo provano. Ma i modelli cloud in Open WebUI sono
  registrati «spogli»: senza ricerca web accesa di serie, senza `write_file` e la ricerca nelle
  sessioni, e con tutti gli strumenti interni di Open WebUI accesi (memoria, note, canali…). Per
  questo la chat con Grok non aveva la ricerca web e ogni domanda costava ≈8.000 token in ingresso.
  Correzione: il record di un modello cloud copia quello di Arc.
- Con il piano ChatGPT oggi gli strumenti non partono. Il formato si ricava dalla documentazione
  OpenAI e dal sorgente di Codex CLI (Apache-2.0): lo implemento dietro un interruttore, spento;
  una sola chiamata dal vivo lo conferma.
- I progetti restano sul Mac finché tu non dai il consenso per quel progetto, vedendo quale
  cartella esce. Con il consenso il lavoro va al modello cloud scelto, con una stima del costo
  prenotata sul budget del giorno e una riga di uscita per ogni chiamata; senza, resta locale e lo
  dice.

## 1. How a cloud chat travels today

1. The person picks a cloud model in the chat's selector («Nel cloud»), or in the status bar's chip
   (the host rewrites `model` per chat, `host/crates/host/src/cloud_gate.rs:138-146`, applied in
   `task_loop/completion.rs:790`).
2. Open WebUI builds the request from the **model's record** in its database (`meta.toolIds`,
   `meta.builtinTools`, `meta.defaultFeatureIds`, `meta.capabilities`, `params.function_calling`) and
   sends Ollama's `/api/chat` to the engine on 11434 (`OLLAMA_BASE_URL`,
   `host/crates/host/src/chat_server.rs:214`). With `function_calling: native` the tools travel in
   the body's `tools`, and Open WebUI runs the calls that come back.
3. The engine's gate (`host/crates/engine/src/cloud/mod.rs:456-676`) checks switch, provider,
   price, key and budget, converts the body for the provider, streams the answer back as Ollama
   frames, and writes one egress record per call.

## 2. What each provider path sends today

| | Anthropic (key) | OpenAI (key) | xAI (key) | ChatGPT plan |
|---|---|---|---|---|
| Route | `POST /v1/messages` (`anthropic.rs`) | `POST /v1/chat/completions` (`openai.rs`) | same, `max_tokens` (`openai.rs:47-55`) | `POST /v1/responses` (`chatgpt.rs:774`) |
| Function tools | converted to `{name, description, input_schema}` (`anthropic.rs:177-195`) | kept as sent (`openai.rs:12`, `KEPT`) | as OpenAI | **not sent** (`chatgpt.rs:981-986`) |
| Tool calls back | `tool_use` → Ollama `tool_calls`, object arguments (`anthropic.rs` `Events`) | OpenAI deltas → Ollama frames (`translate::Stream`) | as OpenAI | not read |
| Earlier calls and results | `tool_use` / `tool_result` paired by id (`anthropic.rs:109-147`) | `tool_calls` / `tool` with ids | as OpenAI | flattened to text («[strumento …]») |
| Images | base64 `image` blocks | `image_url` data URLs | as OpenAI | `input_image` |
| Attachments (files) | as text Open WebUI puts in the messages (document search, `RAG`) | same | same | same |
| Web search | only through Open WebUI's `search_web` / `fetch_url` function tools | same | same | none |
| Fixture tests | `anthropic_stream_becomes_ollama_frames_with_the_notice_first` | `openai_stream_with_bearer_key_and_tool_call_ids` | `xai_grok_answers_through_the_same_gate_with_its_own_key` | `chatgpt_answers_through_the_public_responses_api…` (asserts no tools) |

So the engine's conversion for API keys exists and is tested. Verified live: **never**.

## 3. What is missing, and why

**3.1 The cloud records in Open WebUI.** Read from the live `webui.db` (read-only, 2026-11-02):
Arc's `qwen3.5:9b` carries `toolIds: ["write_file", "server:mcp:earendel-sessioni"]`,
`defaultFeatureIds: ["web_search"]` and `builtinTools` with only web, files and time on. Every
`cloud/*` record (Anthropic, xAI, ChatGPT) has only `capabilities`, `tags` and `description`.
The records are written by `cloud_gate::selector_record` (`cloud_gate.rs:298-318`) after every
settings change («Collega», keys), which overwrites the fuller record the start-up pinning writes
(`setup/src/pin_chat_models.rs:476-493`, built from Arc's `model_body`). Consequences, from Open
WebUI 0.11.4's own source (the bundled wheel):

- no `defaultFeatureIds` → the web-search feature starts off, and `search_web`/`fetch_url` are only
  added when `features.web_search` is on (`utils/tools.py:677-685`): **no web search in a cloud chat**
  unless the person turns it on by hand;
- no `builtinTools` → every built-in category defaults to on (`utils/tools.py:536-540`): memory,
  knowledge, chats, notes, channels, tasks, automations… are offered to the cloud model. This is
  the likely bulk of the ≈8,000 input tokens per short Haiku turn (LEARNINGS 2026-11-02), and memory
  tools would write Open WebUI memories Earendel turned off;
- no `toolIds` → no `write_file` and no `cerca_sessioni`.

The composer's toggles follow `capabilities` (`MessageInput.svelte`, `getCapableModelIds`, default
true), which the cloud records do have; the toggle the founder did not see on final27l is most likely
the web search that was off by default. **Non verificato** until the live check in §6.

**3.2 The ChatGPT plan.** OpenAI's Sign in with ChatGPT preview limits
([developers.openai.com/siwc](https://developers.openai.com/siwc), «Preview limitations», read
2026-11-02): «Group function/custom tools in namespaces or supply them through `additional_tools`
input items»; hosted tools other than web search are unsupported. The shapes:

- OpenAI's tool-search guide ([tools-tool-search](https://developers.openai.com/api/docs/guides/tools-tool-search)):
  a namespace is `{"type": "namespace", "name", "description", "tools": [{"type": "function", "name",
  "description", "parameters"}]}`; a call from a namespaced tool comes back as a `function_call`
  output item with `"namespace"`; an `additional_tools` input item is
  `{"type": "additional_tools", "role": "developer", "tools": [...]}`, and its tools are available
  only after the item appears in `input`.
- Codex CLI (github.com/openai/codex, Apache-2.0, commit `ba0dfd38`, read 2026-11-02), the client
  OpenAI names for this route: when a model uses "Responses Lite" it puts every function tool in one
  namespace `functions` with an empty description (`codex-rs/tools/src/tool_spec.rs:95-140`,
  `DEFAULT_FUNCTION_NAMESPACE` in `codex-rs/protocol/src/tool_name.rs:7`) and sends that list as an
  `additional_tools` item with `role: "developer"` at the start of `input`, with no top-level `tools`
  (`codex-rs/core/src/client.rs:1053-1068`). Calls are `function_call` items with `name`,
  `namespace`, `arguments` (a JSON string) and `call_id`; results go back as
  `function_call_output` items with `call_id` and `output` (`codex-rs/protocol/src/models.rs:1134-1200`);
  a finished call arrives in `response.output_item.done` (`codex-rs/codex-api/src/sse/responses.rs:386`).

What the sources do not settle: whether `api.openai.com/v1/responses` with a plan token accepts this
for the plan's models today (Codex reads `use_responses_lite` per model from OpenAI's model
metadata). Hence a flag, off, and one live call (§6).

**3.3 Project work.** Developer jobs never reach a cloud model: the runtime admits a job only when
the chat's model is one of Arc's (`developer_runtime/owned.rs:700`, `CHAT_MODELS`), so a project
request in a chat set to a cloud model is refused with 403 «Utente o modello locale non
disponibile.», and a chat whose cloud choice came from the chip runs the job locally without saying
so (the choice is applied after the job is dispatched, `completion.rs:788-790`). There is no
per-project consent (cloud-models.md §5 rule 3).

## 4. The plan (built 2026-11-02 on `ai/cloud-tools`; verified with fakes only)

**Step 2 — chat tools with API keys.**
- `selector_record` copies Arc's tool fields from Arc's own record in Open WebUI (`toolIds`,
  `builtinTools`, `defaultFeatureIds`, `capabilities`), falling back to the same values the start-up
  pinning writes; it keeps the cloud name, group and «esce dal Mac» description. One rule, so the
  composer and the tools sent are Arc's by construction.
- Fixtures with Open WebUI's real tool shapes (`search_web`, `fetch_url`, `write_file`) for each of
  Anthropic, OpenAI and xAI: the request carries them in the provider's format; a recorded answer
  calling `search_web` comes back as an Ollama tool call with object arguments; the next turn with
  the search result reaches the provider paired with its call.

**Step 3 — ChatGPT plan tools, behind `chatgpt_tools` in `cloud.json` (default off).**
- On: function tools go as Codex does — an `additional_tools` item (`role: developer`) with one
  `functions` namespace — and `function_call` items in `response.output_item.done` become Ollama
  tool calls; earlier calls and results are sent as `function_call` / `function_call_output` items
  with their `call_id`, not as text.
- Off: today's behaviour, byte for byte.

**Step 4 — project work on cloud models.**
- Consent: `<project>/.earendel/cloud.json` = `{"format": 1, "cloud_consent": true, "folder": "<abs
  path>", "granted_at": <unix s>}`, host-owned (the sandbox never lets a model write `.earendel`).
  Valid only for the folder it names (a moved project asks again). Set or withdrawn by the
  signed-in owner through `POST /earendel/cloud/projects` (Progetti › «Consenti il cloud…», which shows the
  folder and asks first). When a cloud chat first asks for work on a project without consent, the job
  runs on Arc and the delivery names the folder that would have left the Mac and how to allow it.
- Routing: a project request in a chat set to a cloud model (picked or chosen in the chip) runs on
  that cloud model when the project has consent; otherwise on Arc's model (Heavy when installed),
  and the delivery says why. A request in a chat set to a cloud model in the selector, refused
  before (403), is now admitted this way.
- Cost: before the job the engine estimates it from the job's turn limit (Impostazioni › Limiti di
  Arc) at 20,000 input and 800 output tokens a turn and the model's prices, and holds it in today's
  budget (`POST /earendel/cloud/job`, admin; `held_usd` in the status). Other models' calls cannot
  spend the hold; the job's own calls draw from it as they settle. A job whose estimate does not fit
  stays local and says so; the hold is released when the job ends (or lapses at its time limit).
  Each call still takes its own reservation and writes one egress record, so the limit holds even
  if the estimate is wrong.
- The ChatGPT plan has no dollar budget: a job on a plan model needs consent but no reservation.

## 5. Costs and risks

- **Tokens.** Arc's own tool set (web search, fetch, files, time, `write_file`, sessions) instead of
  every built-in category should shrink a short turn's input well below ≈8,000 tokens (to be
  measured live). A web-search turn is at least two calls (the call, then the answer with results:
  ≈1,000–6,000 more input tokens, Open WebUI's result count and page length decide). With Claude
  Haiku 5.5 ($0.10 / $0.50 per M) that is under $0.005 a turn; Sonnet 5.5 ($2 / $10) about $0.02–0.10.
- **Jobs.** Measured job prompts reach 56,632 tokens (LEARNINGS 2026-11-02); a 40-turn job averaging
  20,000 input and 800 output tokens a turn is ≈800,000 input tokens: ≈$0.10 on Haiku, ≈$1.90 on
  Sonnet, ≈$3.80 on Opus. The estimate makes such a job stay local with a $2 daily budget on Opus.
- **Risks.** Project files leave the Mac (consent per folder, notice, egress records); a cloud
  fallback mid-job lands on Light, weaker than Heavy (the card says it); the plan's tool format may
  be refused (flag off by default; refusal falls back locally and is recorded); Open WebUI's built-in
  web search sends the person's query to the configured search engine, as for Arc.

## 6. Live checks for the coordinator (within the 20 USD budget)

1. After step 2, in a chat set to Claude Haiku 5.5: «Cerca sul web la versione più recente di
   SQLite e dimmi la data di rilascio.» Expect: the web-search pill on by default, one `search_web`
   call, an answer with sources, and in `cloud-egress.jsonl` two Anthropic calls with input tokens
   well below 8,000 for the first. Same with Grok 4.3 and an OpenAI model if one is configured.
   Cost < $0.02.
2. After step 3, with `"chatgpt_tools": true` in `cloud.json` and a ChatGPT model: the same request.
   Expect `response.output_item.done` with a `function_call` (namespace `functions`) and a second
   request carrying `function_call_output`; a 400 naming `additional_tools` or `namespace` disproves
   the format (record it, turn the flag off). Cost: the plan's limit only.
3. After step 4, in a chat on Claude Haiku 5.5 for a scratch project: «Crea un programma Python che
   conta le parole di un file di testo.» Expect first the question naming the folder; after consent,
   the job card on Haiku with the estimate, egress records per call, and the delivered program run.
   Cost < $0.50.

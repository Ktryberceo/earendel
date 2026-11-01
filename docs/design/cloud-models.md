# Cloud models in Earendel: study and recommendation

Status: study only, 2026-10-30. No product code changed. Nothing was run against a provider:
no keys, no paid calls, no GPU. Every claim cites the code (`path:line`) or an official page;
where a claim could not be checked it says **non verificato**.

## Riassunto per Giuseppe

- Oggi Earendel non usa modelli cloud: Open WebUI ha la connessione OpenAI spenta e l'host Rust
  parla solo con Ollama sul Mac.
- Hermes supporta decine di provider, con chiavi in file protetti ma non cifrati, fallback fra
  provider e un modello diverso per ogni compito secondario. Non sceglie il modello da solo in
  base alla difficoltà del compito.
- Open WebUI 0.11.4 saprebbe già collegarsi a OpenAI e ad Anthropic, ma salva le chiavi in chiaro
  nel suo database. Inoltre i suoi compiti di sfondo possono mandare al cloud anche le chat locali.
  Per questo non conviene usarlo per il cloud.
- Proposta: un unico «cancello» nel motore Rust, dove arrivano già tutte le richieste ai modelli.
  Un modello cloud diventa un nome in più nell'elenco, per esempio
  `cloud/anthropic/claude-sonnet-5-5`, e il resto dell'app non cambia.
- Le chiavi vanno nel Portachiavi di macOS, mai in un file.
- Il cloud è spento finché tu non lo accendi. Ogni volta che dei dati escono dal Mac lo dice
  chiaramente, e i file di un progetto escono solo con il tuo consenso per quel progetto.
- Se il cloud non risponde si torna al modello locale. Non succede mai il contrario in automatico.
- C'è un tetto di spesa giornaliero, e i risultati cloud non si mescolano mai ai punteggi locali.

## 1. How Hermes Agent handles providers (v0.22.5, commit bf0203a7, MIT)

Source: the release tarball verified in `docs/research/hermes-agent/ecosystem.md`. Paths are
relative to the source root. The description is neutral; each choice fits Hermes's own goal, a
general agent for many messaging and cloud setups.

**Providers and protocols**
- Built-in registry, `hermes_cli/auth.py:172-247`. It covers:
  - OpenAI and OpenAI Codex (OAuth), and Anthropic;
  - Gemini, xAI, DeepSeek, Kimi, MiniMax, Qwen, Z.AI, NVIDIA NIM, Hugging Face, Ollama Cloud and
    AWS Bedrock;
  - GitHub Copilot and LM Studio, among others.
- More providers come as plugins (`providers/README.md:19-25`).
- Five wire protocols (`hermes_cli/runtime_provider.py:135`): `chat_completions`,
  `codex_responses`, `anthropic_messages`, `bedrock_converse` and `codex_app_server`.
- Some hosts force a protocol. For example `api.anthropic.com` always uses native Messages
  (`runtime_provider.py:128-131`).
- Selection is set in config with `model.provider`, `model.default`, `model.base_url` and
  `model.api_mode` (`website/docs/user-guide/configuring-models.md:21, 142-145`).

**Keys**
- Sources:
  - environment variables per provider (`auth.py:178-245`);
  - `~/.hermes/.env`;
  - OAuth flows;
  - external secret managers such as Bitwarden, 1Password or a command helper
    (`website/docs/user-guide/secrets/index.md:3-19`);
  - borrowed logins from other CLIs, including Claude Code's Keychain entry. This is on by
    default and can be turned off (`website/docs/user-guide/security.md:680-686`,
    `agent/anthropic_credentials.py:261-281`).
- Storage:
  - `.env` is set to mode 0600 (`hermes_cli/config.py:498-505`);
  - `auth.json` is written atomically with mode 0600 in a 0700 folder (`hermes_cli/auth.py:792-798`);
  - no encryption was found for either file. An OS keystore is left to plugins
    (`secrets/index.md:54`).
- Hygiene:
  - log output is redacted (`agent/redact.py:1362`, `hermes_logging.py:407`);
  - `security.redact_secrets` masks key-like strings in tool output before they reach the model
    (`website/docs/user-guide/configuration.md:2887-2894`);
  - provider keys are removed from child processes' environment (`secrets/index.md:48`).
- Credential pools rotate several keys (`agent/credential_pool.py:118-126`). Cooldowns
  (`agent/credential_pool.py:132-138`):
  - 1 h after a 429;
  - 5 min after a 401;
  - 60 s when only one key is left.

**Fallback**
- `fallback_providers` is an ordered list (`website/docs/user-guide/features/fallback-providers.md:59`).
- Triggers (`fallback-providers.md:125-131`, `agent/error_classifier.py:34-64`):
  - 429 or 5xx once retries are used up;
  - 401/403/404 at once;
  - repeated empty or invalid replies.
- A context overflow compresses the conversation instead of falling back.
- Scope: one fallback per turn, and the next turn starts again on the primary
  (`fallback-providers.md:150-152`). The backoff is `min(60·2^n, 14400)` s
  (`agent/fallback_cooldown.py:69`).
- Any entry may be local or cloud, so fallback can go either way (`fallback-providers.md:105-119`).
  A warning specific to local → cloud fallback: **non verificato** (none found).

**Choosing a model per task**
- Each auxiliary task has its own `auxiliary.<task>.{provider,model,…}`, with `auto` meaning the
  main model (`configuring-models.md:91-108, 165-185`). The tasks are vision, compression, web
  extraction, titles, approval and others.
- Subagents have a global `delegation.model/provider`, inherited when unset
  (`features/delegation.md:264-294`). Optional plugin strategies let the model pick one of
  several routes the user has defined (`:296-330`).
- There is no automatic routing by difficulty or cost. The key `smart_model_routing` is written
  disabled by the setup wizard (`hermes_cli/setup_quick.py:202`), and no runtime code reads it
  (grep of the source).

**Privacy and cost**
- Model tiers on which the vendor may train require confirmation
  (`hermes_cli/model_data_policy_guard.py:1-30`).
- A `no_training`/`zero_retention` requirement fails without fallback
  (`agent/error_classifier.py:873-875`).
- A global "local only" switch or a per-request "data leaves the machine" notice: **non
  verificato** (none found).
- Prices come from models.dev (`agent/usage_pricing.py:15-25`). A confirmation is asked above
  $20/M input or $100/M output tokens (`hermes_cli/model_cost_guard.py:7-8`).
- No spend limit for model tokens was found. `spend_limit` covers MCP tool costs only
  (`features/mcp.md:997-1004`).

## 2. What Open WebUI 0.11.4 already supports

Source: the `open-webui==0.11.4` wheel as bundled in a 0.3.x build (`open_webui/…`, METADATA
`Version: 0.11.4`).

- **OpenAI-compatible connections.**
  - Config keys: `ENABLE_OPENAI_API`, `OPENAI_API_BASE_URLS`, `OPENAI_API_KEYS` (separated by `;`)
    and `OPENAI_API_CONFIGS` (`open_webui/config.py:319-359`).
  - Several connections are allowed, each with:
    - a model allow-list (`routers/openai.py:697-722`);
    - a name prefix (`:747-750`, removed upstream at `:1556-1557`);
    - an auth type (`:185-208`).
  - Chat is proxied to `{url}/chat/completions` or `{url}/responses` (`routers/openai.py:1632-1636`).
- **Anthropic.** A connection counts as Anthropic when its URL contains `api.anthropic.com`
  (`utils/anthropic.py:35-37`).
  - Its model list comes from Anthropic's `/v1/models` (`utils/anthropic.py:40-102`).
  - Chat from the web UI goes to `{url}/chat/completions`, Anthropic's OpenAI-compatible layer
    (`routers/openai.py:1632-1636`). Anthropic describes that layer as "primarily intended to
    test and compare model capabilities, and is not considered a long-term or production-ready
    solution" ([OpenAI SDK compatibility](https://platform.claude.com/docs/en/api/openai-sdk)). It
    also ignores `response_format` and `strict`, and does not return thinking.
  - Open WebUI also *serves* an Anthropic Messages endpoint for external clients
    (`main.py:1934, 2003-2045`). That is a different direction.
- **Direct connections** (`ENABLE_DIRECT_CONNECTIONS`, off by default, `config.py:230`). The key is
  saved in the user's settings in the database (`routers/users.py:482`), and the **browser**
  calls the provider itself (`utils/chat.py:49-88`).
- **Key storage.**
  - Rows in the `config` table, plain JSON, not encrypted (`models/config.py:1-10, 101-108`).
  - A database row overrides the environment (`models/config.py:141-147, 241-262`).
  - Any admin can read keys in clear through `GET /openai/config` (`routers/openai.py:544-546`)
    and `GET /api/v1/configs/export` (`routers/configs.py:118-120`).
- **Earendel today.**
  - `ENABLE_OPENAI_API: "false"` (`docker-compose.yml:84`).
  - Persistent config is left on (the default), so an admin could enable a cloud connection from
    the admin UI, and the database row would win. Whether the current database already has such
    a row: **non verificato**.
  - The host proxy only refuses non-local *chat upstreams* (`host/crates/host/src/task_loop/http.rs:242-276`).
    It would not see a call Open WebUI makes to a provider.
  - The host's router uses a fixed list of chat models and replaces any other name with the
    default local model (`host/crates/host/src/chat_agent.rs:485-490`). A cloud model picked in
    Open WebUI would therefore still be routed by a local model.
- **Silent egress risk.** Background tasks pick their model by this rule (`utils/task.py:16-27`):
  - if the chat model is `local`, tasks use `TASK_MODEL`, and nothing checks that it is local;
  - otherwise tasks use `TASK_MODEL_EXTERNAL`, or the chat model.

  A cloud `TASK_MODEL` would send local chats out for search queries, retrieval queries,
  autocomplete and tool selection (`routers/tasks.py:85-97`, `utils/middleware.py:1385, 1578, 2063`).
  The Rust host turns off only titles, follow-ups and tags
  (`host/crates/host/src/task_loop/completion.rs:35-40`).

## 3. Where routing would live

**The Rust host today**
- The developer job opens a plain TCP connection to `127.0.0.1:<port>` and sends Ollama's
  `/api/chat` (`host/crates/job/src/ollama.rs:286-298`; `ChatTurn` at `:350-366`).
- The chat router uses `OLLAMA_URL` (`host/crates/host/src/chat_agent.rs:41-43`).
- The subagent proxy pins one model on the Ollama port (`host/crates/job/src/developer_agents/proxy.rs:27-31`).
- None of these clients speaks TLS. HTTPS exists only in the setup crate: rustls 0.23.43 with
  ring (`host/crates/setup/Cargo.toml:30-33`).

**The embedded engine** (branch `ai/embedded-llama-cpp`, 076f2a52, not merged)
- `earendel-engine` serves Ollama's API on 11434 in front of llama-server
  (`host/crates/engine/src/lib.rs:1-15`).
- Every model name is resolved in a single function, `model()` (`host/crates/engine/src/facade.rs:311-314`).
- `translate.rs` already converts Ollama `/api/chat` to and from OpenAI `/v1/chat/completions`,
  including tool calls and thinking (`host/crates/engine/src/translate.rs:1-15`).
- Ollama stays the default, chosen by `model-engine.json` (`host/crates/engine/src/settings.rs:1-4`).

**Options compared**

| Where | For | Against |
|---|---|---|
| A. Open WebUI connections | No code | Keys in plain text in the database; background tasks can send data out silently; chat only, not the developer job; the router still uses a local model |
| B. Each Rust caller gets a cloud client | Fine-grained control | Four call sites (job, router, plan engine, subagent proxy) to change and keep in step; the frozen Python host and the Rust parity diverge |
| **C. The model gateway on 11434** (the engine facade) gets a cloud backend | One place for keys, consent, egress log and budget; every caller (job, chat, Open WebUI, subagents) is unchanged because a cloud model is just a name; the existing Ollama↔OpenAI translation is reused | Needs the facade in front (embedded mode, or a pass-through to Ollama on another port); the cloud adapters are new code |

## 4. Storing keys: Keychain or file

- Apple: the SecItem API can target the legacy **file-based** keychain (the default) or the
  **data protection** keychain. Apple advises defaulting to the latter.
  [TN3137](https://developer.apple.com/documentation/technotes/tn3137-on-mac-keychains)
- The data protection keychain takes its access groups from code-signing entitlements, which
  "must be authorized by a provisioning profile". The program needs an app-like bundle to embed
  that profile, and it works only in a user login context. (TN3137)
- `kSecAttrAccessibleWhenUnlockedThisDeviceOnly`: the item is readable only while the Mac is
  unlocked, and it "do[es] not migrate to a new device"
  ([Apple](https://developer.apple.com/documentation/security/ksecattraccessiblewhenunlockedthisdeviceonly)).
- Earendel signs `earendel-host` in `Contents/Resources` with Developer ID and hardened runtime,
  with no entitlements (`scripts/build-mac-app.sh:134-137`). It has no provisioning profile today.
- Whether a Developer ID provisioning profile can authorize `keychain-access-groups` for this
  binary: **non verificato**. Obtaining a profile is an Apple-account step for the founder (AGENTS.md §5).
- Rust: `security-framework` 3.7.0, MIT OR Apache-2.0 (crates.io), wraps SecItem. It is not in
  `host/Cargo.lock` today.
- How the file-based keychain's access list behaves when a new signed build of `earendel-host`
  reads an item an older build created (silent read or a prompt): **non verificato**. It needs a
  test with two signed builds.

| | Keychain (file-based, then data protection) | File 0600 (Hermes, the current `web-search-key`) | Encrypted file |
|---|---|---|---|
| At rest | Encrypted by macOS, tied to the login | Plain text; any process running as the user can read it | Encrypted, but the encryption key has to live somewhere, usually the Keychain |
| Backups and copies | The "ThisDeviceOnly" setting is not restored to another device | Copied with the folder | Copied |
| Effort | SecItem calls plus the profile question | Trivial | Moderate, adds no protection beyond the Keychain |

Decision: Keychain. Use the generic-password class, service `it.formray.earendel.cloud`, one
account per provider.
- Phase 1: file-based login keychain, created and read only by `earendel-host`.
- Phase 2: data protection keychain with `WhenUnlockedThisDeviceOnly`, once a profile exists.
- A key is never written to a file, `webui.db`, Postgres, logs, the journal or a child process's
  environment.
- Tests may use `EARENDEL_CLOUD_KEY_FILE` pointing at a fake key. A release build refuses that
  variable.

## 5. Privacy rules

1. **Off by default.** No `cloud.json` means no cloud: no provider is called, listed or resolved.
   Turning a provider on is a deliberate act in Settings and needs its key.
2. **A visible notice whenever data leaves the Mac.**
   - Cloud models are listed with a "(cloud: Anthropic)" suffix.
   - Each turn that goes out shows "Questa richiesta esce dal Mac verso Anthropic" in the status
     stack (docs/design/journal-and-workspace-ui.md, branch `ai/journal-ui-design`).
   - The status bar shows the cloud state.
   - Each call writes an `egress` journal record: provider, model, bytes sent and received,
     tokens, the provider's request id and the estimated cost. It never holds the content.
3. **Project files need consent per project.** A developer job sends file contents through tool
   results, so a cloud model may run a job only on a project with `cloud_consent: true` in its
   `.earendel/` settings. The person sets it once, after seeing which folder is concerned.
   - Without consent, the job stays local and says why.
   - Plain chat needs no project consent, but the notice in rule 2 still applies.
4. **Local fallback only.**
   - Cloud → local happens automatically on a network error, 5xx, 429 or a budget stop, and is
     shown in the status stack.
   - Local → cloud never happens automatically.
   - With the network off, everything works exactly as now.
5. **Secret redaction** of key-like strings in tool output before it is sent (as Hermes does,
   `configuration.md:2887-2894`). Apply it to cloud turns only, so local behaviour does not change.
6. **Open WebUI cannot become a second door.**
   - Keep `ENABLE_OPENAI_API=false`.
   - The host checks at startup that no `openai.enable=true` row and no cloud
     `TASK_MODEL`/`TASK_MODEL_EXTERNAL` exist. If one does, it says so and refuses cloud mode
     until it is removed.
   - `ENABLE_DIRECT_CONNECTIONS` stays off.
7. **Budget.** A daily limit in euros (`cloud.json`). The gateway refuses further calls once the
   estimate reaches it, and the job falls back to local.
8. **Measurement.** Cloud results go to `bench/results.jsonl` with `"engine": "cloud"` and are
   never compared with or counted as the offline north-star score.
9. **Retention.** The provider decides retention, and Earendel shows it next to the switch.
   - OpenAI: API data "is not used to train or improve OpenAI models" by default; abuse logs are
     kept up to 30 days ([OpenAI](https://developers.openai.com/api/docs/guides/your-data)).
   - Anthropic: retained API data "is never used for model training without your express
     permission"; ZDR on request
     ([Anthropic](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention)).
   - Anthropic's standard retention period: **non verificato** here.

## 6. Recommendation

**Option C: a cloud backend in the Rust model gateway, with native adapters, Keychain keys and
the privacy rules above.**

**Why**
- **Every caller stays the same.** The job, the chat router, the subagent proxy and Open WebUI
  already send an Ollama request carrying a model name to 11434. The cloud becomes a name, so
  `cloud/anthropic/<model>` reaches the same place.
- **One gate.** Consent, notices, the egress journal, budget, redaction and fallback live in one
  module. Hermes spreads the equivalent over config, pools and per-task settings, which suits a
  general agent; Earendel needs one gate it can test.
- **Native protocols.**
  - Anthropic Messages: Anthropic's own page advises against its OpenAI layer for production.
  - OpenAI Chat Completions, which most other providers also accept. Each further provider's
    compatibility: **non verificato** until tested.
  - The facade's `translate.rs` is the model for both adapters.
- **Keychain over files**, for the reasons in §4.
- **No dependence on Open WebUI internals** that keep keys in plain text and can send data out
  through background tasks (§2).

**Not recommended:**
- Open WebUI connections, for the reasons in §2.
- Automatic routing by difficulty: Hermes does not do it, and Earendel has no measurement saying
  when cloud is worth it. A per-task choice can come after the C1 comparison measures it.

**Prerequisites and order** (one session each):
1. The facade is in front of models in both engine modes. In Ollama mode that means a
   pass-through with Ollama on another port. This is a decision for the engine owner.
2. A `cloud` crate with the adapters and recorded fixtures, and no network in tests.
3. Keychain storage and the Settings pane.
4. Consent, notices and the egress journal.
5. Budget and fallback.
6. A real-app trial with the founder's own key: an authorization item, since it involves
   credentials and spending.

**Tests**
1. With no `cloud.json`, `/api/tags` lists no cloud model, and a request naming one gets a 404.
   No socket opens to any non-loopback address (checked with a sandbox profile that denies
   network-outbound).
2. The adapters, checked against recorded provider fixtures with no network:
   - Anthropic Messages streaming with `tool_use` and `thinking` produces Ollama `/api/chat` frames
     identical in shape to local ones: tool arguments as objects, one `done:true` frame, counts.
   - The same for OpenAI Chat Completions.
   - Error mapping for 401, 429 (with `retry-after`), 5xx and a stream that ends early.
3. Key hygiene:
   - after a fake key is stored, it appears in none of: `ps eww` of every Earendel process,
     `engine.log`, `task-loop.log`, the journal, `webui.db`/Postgres `config`, `.earendel/`;
   - a release build refuses `EARENDEL_CLOUD_KEY_FILE`.
4. Keychain: an item is created with the expected service, account and accessibility. A second
   signed build reads it, and whether a prompt appears is recorded (closes the **non verificato**
   in §4).
5. Consent: a job on a project without `cloud_consent` and a cloud model runs locally, says why,
   and sends nothing out. With consent it sends, and writes one `egress` record per call.
6. Fallback, through a fake provider server on loopback:
   - 429, 503 and a network error each give exactly one local continuation, shown in the stack;
   - a local failure never produces a cloud call.
7. Budget: with the limit at 0.01 €, the second call is refused before sending, and the job
   finishes locally.
8. Open WebUI door: with `openai.enable=true` or a cloud `TASK_MODEL` in the config table, the
   host refuses cloud mode and shows why.
9. Redaction: a tool output containing `sk-…`/`sk-ant-…` patterns is masked in the cloud request
   and left unchanged in a local one.
10. L3 in the real app, with the network off: the chat and a developer job work exactly as on
    0.3.x, and the cloud models appear disabled with a reason.
11. L3 in the real app, with the founder's key (authorized): the five unseen requests from
    AGENTS.md §4, each showing the notice; the egress records match the provider's usage page;
    and Arc Bench results go under `engine: cloud`.

## 7. Implementation (branch `ai/cloud-models`, 2026-10-30)

Built following option C. Code and tests are written; **not yet compiled or run** (the Mac was
reserved for another project). The first `cargo test` and the app run are the checks still due.

| Piece | Where |
|---|---|
| Cloud gate: config (off by default), Keychain keys, Anthropic Messages and OpenAI adapters, daily budget, egress record, status | `host/crates/engine/src/cloud/` |
| Gate in the model port: cloud names in `/api/tags` and `/api/show`; `/api/chat` and `/api/generate` through the gate, local fallback with the reason; `GET /earendel/cloud`, admin-only `POST /earendel/cloud/config` and `/earendel/cloud/key` | `host/crates/engine/src/facade.rs` |
| Per-chat choice (`cloud-chats.json`), settings proxy with the engine's admin token, status bar state | `host/crates/host/src/cloud_gate.rs`, `task_loop/{handle,completion,workspace,services}.rs` |
| Impostazioni › Modelli (Modelli cloud…), status-bar chip with the per-chat menu and "Dati in uscita dal Mac" | `packaging/CloudModels.swift`, `packaging/CloudSettingsView.swift`, `packaging/SettingsWindow.swift`, `packaging/WorkspaceViews.swift`, `packaging/EarendelWindow.swift` |
| Tests with fake providers | `host/crates/engine/tests/cloud.rs`, unit tests in the cloud modules and `cloud_gate.rs`, `tests/test_cloud_swift.py` + `packaging/CloudCheck.swift` |

Choices made while building, with reasons:

- **The engine owns the Keychain items.** It is the process that calls the providers, so the
  login keychain's access list names one program and no other binary ever reads a key. The app
  hands a key to the host once (signed-in request), the host passes it to the engine with the
  engine's admin token (`engine-admin-key`, 0600), and the engine stores it. The key is never
  written to a file, a log, the egress record or a reply.
- **Budget in dollars.** The providers bill in dollars; converting would add an exchange rate
  that is not verified. The app shows "Oggi 0,12 $ di 2,00 $".
- **The budget reserves before anything leaves.** A call's cost is known only at its end, so the
  gate reserves the prompt's estimated cost (one token per 3 bytes) plus the answer's whole bound,
  under one lock with the calls already in flight. The bound is lowered to what the remaining
  budget pays for, and a call is refused below 256 answer tokens. At the end the reservation
  becomes the real cost. Concurrent calls cannot together pass the budget (security review,
  2026-10-30).
- **Choices are per account.** `cloud-chats/<account>.json`: the account key is the one the
  Projects folder uses. A choice is saved only for a chat Open WebUI shows the caller, and each
  person reads only their own (security review, 2026-10-30).
- **Choice per chat, local unless chosen.** The status bar's chip opens a menu: "Sul Mac" or each
  usable cloud model. The host rewrites only plain chat turns. Developer jobs, skills and
  commands are dispatched before that and stay local until per-project consent (§5 rule 3) exists.
- **Every cloud answer starts with a line saying it left the Mac**, every fallback with the reason
  and "niente esce dal Mac"; JSON answers carry no line (they must parse).
- **Prices shipped for Anthropic only** (from Anthropic's model table, cached 2026-10-06). OpenAI
  ships with no model; the person adds each model with its two prices, and a model without prices
  is never called.

Open points to check at the first run:

1. `cargo build --locked`: `security-framework =3.7.0` was added to the engine with a hand-edited
   `Cargo.lock` line (the crate was already locked through rustls-platform-verifier).
2. Open WebUI 0.11.4 must accept the rewritten `model` (`cloud/...`) for a chat whose saved model is
   local: the engine lists the cloud names in `/api/tags`, but the chat's model menu is pinned by
   `pin_chat_models`. **Non verificato.**
3. Whether a second signed build of `earendel-engine` reads the Keychain item without a prompt
   (§4). **Non verificato.**


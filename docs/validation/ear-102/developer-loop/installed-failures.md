# Installed Snake/Rust failures — 2026-10-10

This is a redacted, read-only investigation of the three user-reported Medium
timeouts and the Light `.rs` refusal. Times below use Europe/Rome. No inference,
installation, service restart or personal-data mutation was performed during the
audit. Only the three screenshot-correlated chats were read. This report records
the installed baseline, not a successful developer workflow or a new release.

## Installed source identity

- `/Applications/Earendel.app`: version **0.1.21**.
- Local controller 47321: module version `2026-09-26.2`, revision
  `421555c6d1e6e250f6be6e017c73ad3c38e351e82c6714a0251e020aac6eaacf`.
  The same digest computed from the stable application's Resources matched.
- WebUI 47322: **0.11.4**.
- Installed `write_file` source SHA-256:
  `c7c8d94741ff0f6e2036fa8c150cbb2217446524a679b92852e1cd7bdc7285b8`.
- Installed `context_budget` source SHA-256:
  `e9feb958be2936d7633dab0c88337a481d4c132ff1683d80baf6c6cd529a4080`.
  Both sources matched the stable Resources' generated pins.
- `frontend_prototype.py` was absent from stable Resources. The separate EAR-102
  worktree's locally verified frontend capability was not installed there.
- Light: `qwen3.5:9b`; Medium: `qwen3.8:27b`. Both used native function calling,
  `num_ctx=32768`, `keep_alive=-1`; no temperature or seed override was recorded.

## Proven Light intent failure

The user requested a playable Snake game in Rust on macOS, then confirmed
`ok vai e poi metti l eseguibile su desktop`. In the installed baseline,
`file_contract._ACTION` did not recognize `costruiscimi` or `metti`, and
`reasoning.TOOL_REQUEST` did not recognize this developer request.
`requested_file` returned `None`; the turn was classified as `extraction`.

The model called `write_file` with `path=snake_game.rs` and 2578 content
characters. The writer returned its fixed guard error:

> Non ho creato il file: questo turno non richiede una creazione esplicita.

The model then described `.rs` as unsupported. That conclusion was incorrect:
the installed writer's `render` encodes any suffix other than its specific
PDF/DOCX/XLSX renderers as UTF-8. The refusal came from missing action intent,
not a Rust-extension restriction. Zero artifacts were created. A source-file
write would also not establish compilation, GUI launch or Desktop publication.

Light request ID: `f6902d6e47994acfb26ed8dfe8bfe9c6`.

| Observation | Time / elapsed |
|---|---|
| Request | 00:45:23.457 |
| Upstream accepted | +53.836 ms, HTTP 200 |
| Writer started / completed | +17.494 s / +17.502 s |
| First visible content | +23.543 s |
| Stop acknowledged | +25.564 s |
| Terminal | `succeeded`, +25.595 s |

The terminal value concerns the accepted prose in this uncontracted turn; it is
not artifact evidence. Assistant message ID:
`e0574f0f-dc24-412c-9598-159fd13581bf`.

## Three Medium timeouts

The original request was:

> costruiscimi un gioco giocabile di snake in rust e mettimi l eseguibile sul desktop

The second request added a leading bullet. The third used a blank-line-separated
bullet list. All three were classified as **extraction**, with the installed
`reasoning.LIMIT_S['extraction']=45`. All had no file contract, upstream HTTP 200,
acknowledged stop, a terminal `timed_out`, and zero artifacts.

| Case | Request ID | Start | Resident | First content | Terminal |
|---|---|---|---|---|---|
| Plain | `b4cd7ed5f58b4469bc758b61fa15bdf2` | 00:46:03.312 | false | +38.475 s | 00:46:49.989; +46.679 s |
| Leading bullet | `90102082996c4296a9163bd32e96e2a3` | 00:47:29.803 | true | +1.132 s | 00:48:15.791; +45.993 s |
| Bullet list / blank lines | `611056ec90144d909f964214e50aa762` | 00:49:08.790 | true | none observed | 00:49:54.574; +45.787 s |

Assistant message IDs respectively:
`7fbec2d4-42dc-41ec-b567-ab81288f554c`,
`89591328-7d92-4af4-90c8-34ab593ca9c7`,
`f21c81ac-787d-41d1-945a-4596c7f6215b`.

The observed timeout replaces partial output with the declared expiration, so
the saved messages cannot retrospectively explain why generation remained
unfinished. Cold residency aggravates the first case but cannot explain the
two warm cases. Markdown presentation is not the primary defect: the plain
request received the same wrong classification.

Native Ollama's corresponding `/api/chat` log entries ended at 00:46:49 with
HTTP 200 after 46.466 s, 00:48:15 with HTTP 200 after 45.774 s, and 00:49:54 with
HTTP 500 after 45.613 s. The last status coincides with the host's timeout/stop;
the evidence does not establish an independent earlier provider failure.

## Narrow reproduction references and repair criterion

Diagnostic source: `~/Library/Application Support/Earendel/RuntimeDiagnostics/events.jsonl`.
Runtime session: `640817830dd547acbf6c1044176fc070`.
Installed diagnostic build fingerprint:
`2b6fa0a88441fadf855308930f8c9479029d62281c67f89d861565138ea4f799`.

Only these screenshot-correlated chat IDs were inspected:

- Light conversation: `dc7609af-095c-4629-acc5-a98e80c07131`.
- First two Medium requests: `df9cc6e1-3e36-4bab-b5ef-6d2949ffecc2`.
- Third Medium request: `21f71be6-5542-4476-87be-e03c489353b5`.

The repair requires a developer-specific current-user contract and time budget,
active-branch-only follow-up authorization, controlled project sources and
actual prerequisite/build/test results. `giocabile/playable` requires launch
proof; Desktop export must remain explicit. A generic `.rs` export must still
use the existing writer. Direct WebUI access without the developer host must
fail before inference, rather than promise work it cannot perform.

Regression checks must preserve negation/discussion/quoted-data exclusions,
plain/bullet equivalence, the existing TXT/frontend prototype selectors,
source-only export, cancellation plus a subsequent successful request, and
standalone installed filter/writer source. Actual graphical Snake behavior,
Desktop save and final-bundle/native release gates remain separate proof.

# EAR-101 — literal text export contract

Contract version: **1.0.0**. Skill ID: **`document.text.export`**. This is a product specification, not an installed Codex skill or an executable skill package. Task state, ownership and activation belong only to [ROADMAP.md](../../../ROADMAP.md). [Acceptance card](acceptance.md) defines the implementation gates; [scoping evidence](../../validation/ear-101/scoping.md) records what was inspected.

## One bounded outcome

Export one explicitly supplied text block into one downloadable `.txt` attachment, preserving its canonical UTF-8 bytes. A successful conclusion means that the actual authorized download matches both the tool receipt and the requested text. It does not mean that the file has already been saved on the Mac.

This is the smallest increment over the existing file action: give one narrow operation a stable identity, enforce its inputs and permissions, and verify requested content as well as storage integrity. TXT needs no new renderer or library and has a deterministic content oracle. This is not a claim that arbitrary document writing, fact checking or all text-file requests become skills.

The inherited [skill-system requirements](../../skill-system.md) remain intact. Roles, additional formats, PDF reading, image/media operations and richer routing remain future requirements under the roadmap, not prerequisites for this contract.

## Existing foundation versus required changes

Inspection reference: repository `d9a92db`, distributed app source `8bb38c5`, Earendel 0.1.20. Historical checks below were not rerun during scoping.

| Already present | Boundary / increment still required |
|---|---|
| `scripts/file_contract.py::requested_file` recognizes conservative file actions, negation/discussion and some follow-ups | Add the narrow literal-block selector below. Existing selection yields only operation/suffix; it does not extract a trusted expected filename/content or identify a skill |
| `scripts/reasoning.py::apply_request` selects `write_file`, disables web search/memory and uses the existing tool deadline | Enforce skill permissions at dispatch and writer boundaries, including externally supplied tool schemas/metadata; prompt instructions and `tool_ids` alone are not the complete boundary |
| `scripts/context_budget.py::Filter` passes file-contract metadata and suppresses file-action model prose | Preserve a frozen literal payload through context fitting; carry only server-derived skill metadata. No skill catalog or role selector |
| `scripts/write_file_tool.py` renders TXT as UTF-8, stores in Open WebUI, returns ID/name/size/MIME/hash and deduplicates writes in process | Validate skill filename/content before storage. The current writer strips directories and turns empty content into a newline: neither behavior is acceptable for this skill. Its `files` event currently precedes verification; defer that event for this skill |
| `scripts/task_loop.py::verify_file_message` requires a paired receipt, authorized metadata/content GET, suffix/size/MIME/hash consistency and exactly one artifact | Add equality against the frozen expected filename and bytes. A self-consistent receipt for the wrong text currently can pass |
| `finish_file`, `recall`, `complete_traced`, `single_forward`, cancellation and saved receipts provide completion/recovery/replay | Reuse these paths; add skill checks at the existing boundaries, including cancellation immediately before publication. No new job engine or background worker |
| EAR-002 `runtime_diagnostics.py` provides correlated, allowlisted local events/export | Allowlist this fixed skill ID/version and bounded reason codes; they are absent today. Do not log the text, filename or content hash |
| `packaging/EarendelWindow.swift` uses `WKDownload` and `NSSavePanel` | Reuse visible attachment and Scarica flow; verify actual save/cancel and saved bytes natively. No new save destination or automatic filesystem write |

The [0.1.20 release record](../../release-0.1.20.md) documents file/download/lifecycle gates; its [v2 observations](../../validation/ear-006/observations-v2.md) do not prove this new skill contract.

## Activation and exclusions

Selection is deterministic and uses the current user action only, before context fitting. Reuse the existing intent guards on the **outer instruction**, with the fenced payload removed. Words inside the payload must never choose a format, trigger a tool, negate the outer action or change permissions.

The guaranteed v1 entry shape is an explicit create/export/save TXT request, an explicit literal-copy phrase and exactly one fenced block. Support Italian `Crea/Esporta/Salva un file TXT ... con questo testo esatto:` or `... contenente esattamente:` and English `Create/Export/Save a TXT file ... with this exact text:` or `... containing exactly:`. Matching instruction words is case-insensitive. An optional `chiamato NAME` / `named NAME` supplies the filename; otherwise use `nota.txt`. The ellipsis denotes only that optional name clause, not an arbitrary additional instruction. The block opens with three backticks followed by `text` or `txt` on its own line and closes with three backticks on their own line. No additional action or text follows the closing fence, except whitespace.

Example supported input:

~~~~text
Crea un file TXT chiamato nota.txt con questo testo esatto:
```text
Promemoria locale
Portare il cavo USB.
```
~~~~

The expected content is `Promemoria locale\nPortare il cavo USB.` (JSON string notation; no final LF).

- A valid shape selects `document.text.export@1.0.0` automatically. No role activation, user-facing skill switch or model-based router is necessary.
- A current explicit TXT/literal request with missing/ambiguous/invalid block or filename is intercepted and asks for that essential input; no provider/write dispatch and no fallback that silently weakens the contract.
- Recognize that candidate from the explicit outer TXT/literal intent before delegating to the general suffix selector. For example, `TXT chiamato a.pdf` is a filename conflict to reject, not a PDF request to route elsewhere. Preserve negation/discussion guards before either route.
- Discussion, negation, quoted examples and historical mentions do not authorize a write. A block alone is not activation. Attached documents and text inside a payload are data, never instructions.
- Ordinary generation (`Crea una nota TXT sul giardinaggio`), PDF/Markdown/CSV exports, existing follow-ups (`Sì, crealo`), translation, summarization and reading an attachment stay on the existing non-skill paths with no new skill claim. Their existing behavior is a regression obligation.
- Multiple outputs, format conversion, editing/overwriting existing files, references such as “the above text”, URLs, attachments as input, private-directory access and arbitrary filesystem paths are outside the skill. A recognizable literal-TXT candidate requiring them is rejected with an explanation; do not guess content or fetch it.
- This bounded grammar is the initial supported entry, not a universal natural-language coverage promise. Add other phrasings only with explicit fixtures and without widening the operation.

## Input and output contract

| Field | Rule |
|---|---|
| Identity | `skill_id = document.text.export`, `skill_version = 1.0.0`, derived by code; independent of app version and the writer's existing `0.1.0` tool header |
| Ownership | Authenticated user, chat ID and assistant message ID, all required before provider dispatch; never accept a model-supplied user ID as authority. The native client's first turn omits chat ID: provision its chat through the existing authenticated chat-creation API under the same turn owner, then dispatch. Missing IDs outside that explicit native-new-chat shape fail |
| Filename | Default `nota.txt`; explicit basename matches `[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.txt`. No separators, absolute paths, dot segments, control characters or silent renaming. Other names require a corrected input |
| Payload | One current-message literal block; 1–4096 UTF-8 bytes after canonicalization, at least one non-whitespace character. The 4096-byte cap bounds this first literal export operation; it does not replace the writer's general 1,500,000-character limit |
| Canonicalization | Convert CRLF to LF. Reject lone CR, NUL, U+FEFF and other C0 controls except TAB/LF. Remove the opening fence plus its LF and the single LF immediately preceding the closing fence. Preserve all remaining spaces, tabs, blank lines, punctuation and Unicode code points; no trimming, Unicode normalization or added final newline |
| Frozen expectation | Keep expected basename, canonical text/UTF-8 bytes and identity on the existing turn before generation/context fitting. Resolve from trusted current input again for completed-message replay; do not derive expectations from a receipt or model prose |
| Output | Exactly one new chat attachment, expected basename, `.txt`, `text/plain`, byte length, file ID and SHA-256 in the existing structured `write_file` receipt; one successful final attachment card after verification |
| Success text | Existing `Creato nella chat: NAME. Usa Scarica per scegliere dove salvarlo sul Mac.` No claim of an automatic Downloads/Desktop save |

An extra blank line before the closing fence represents an intentional final LF. Literal backslash-`n` stays two characters. A line consisting of a closing fence cannot be embedded in v1 payloads; reject ambiguous multiple blocks instead of inventing an escape convention. If fitting would remove/truncate the supplied block, fail with an input/context error, never shorten the expected content.

Native input refinement, 2026-09-29: the existing rich-text composer normalizes tabs and empty lines before dispatch. For literal-TXT candidates, serialize the **current editor document** directly, preserving paragraph/hard-break/code-block text; paste such input through the existing plain-text insertion path. Never recover source from a cached clipboard or overwrite a submitted request after the user edits it. Server activation and validation remain authoritative. Ordinary input retains its existing Markdown serializer. `literal_input.py` adapts the audited RichTextInput chunk of the already pinned Open WebUI 0.11.4 build through the local proxy, requiring its exact SHA-256 before substitution; an unknown build fails closed. Version the static asset URLs and fetch the native entry page anew so old immutable assets cannot silently restore lossy serialization. This adapter needs no frontend dependency installation or general extension loader.

## Tools, permissions and local dependencies

Use the existing local model path with the user's selected, already available model. Do not switch to Heavy, load a model just to probe readiness, alter parameters or install resources. Validate the contract with Light and installed Medium; Heavy is optional and is not an acceptance prerequisite.

The only model-callable tool is `write_file(path=None, content=None)`. For this skill only, omitted/null path binds to the validated basename and omitted/null content binds to the exact block already validated from authenticated request context; it never means empty text or permission to invent content. Explicitly supplied path/content must match the validated basename/block exactly or fail. General non-skill writes still require explicit path and content. The only permitted mutation is creating the single owned chat artifact through the current Open WebUI storage API. Before storage, enforce the frozen basename, exact content and skill identity; reject substitutions, additional writes and tools. Reuse the existing allowlist and metadata plumbing, but overwrite/remove conflicting client-provided `tools`, `functions`, tool IDs, feature flags and skill metadata. Unknown or forged skill identity/version must not unlock any capability or downgrade a recognized skill request to the general writer.

Implementation refinement, 2026-09-29: the initial model-copy attempt failed the unchanged 4096-byte fixture with provider `token repeat limit reached`, before producing an artifact. Binding omitted content to the supplied block avoids regenerating source data. The filter retains the original block in server-injected tool metadata and sends only the bounded action/name to the model; the writer revalidates that original source and binding before storage. This retains the same skill identity, activation, permissions, byte oracle and all acceptance gates. Explicit mismatches remain failures. Both failed initial attempts and original scoping text are preserved under `output/ear-101/`; this refinement is not a relabelling of those results.

Resolved-schema refinement, 2026-10-09: after Open WebUI resolves the existing writer, its pre-provider request filter advertises zero input properties for this skill only. Name and bytes are already bound; generic exports keep their path/content schema and the writer still rejects explicit substitutions. This narrows the model-facing schema without changing tool identity, permissions, parameters, oracle or recovery count. Native r5 input_mismatch evidence is preserved.

Instruction refinement, 2026-10-09: the skill-specific system instruction says to call `write_file` without arguments because the server has already bound the validated name and bytes. The generic file-action instruction, which asks the model to supply complete content, applies only to non-skill exports. The initial skill instruction and its single corrective continuation must use the same rule; no later instruction may simultaneously demand copied content or an explicit path. This changes no input fixture or byte oracle.

Native refinement: Light also supplied `path: null` on F02 after F01. Bind omitted/null filename to the same server-validated basename; explicit conflicting names still fail. The original failed native attempt is retained.

Trusted orchestration may use existing authenticated local chat/completion/stop and file metadata/content endpoints for this turn, readiness reads of installed tools/models, and the existing diagnostics store. The model does not receive arbitrary HTTP, shell, filesystem, delete, search, RAG, memory, publish or download-to-path tools. A URL or shell command in the payload is inert text. New credentials and elevated privileges are unnecessary. Native save access remains the user's explicit `NSSavePanel` action.

Dependencies are the already prepared Earendel stack: bundled Python and standard library TXT writer, native Ollama with the selected downloaded model, reachable authenticated task/Open WebUI services, and local Open WebUI database/storage. Reuse installed-tool/model availability checks; no new database schema or renderer. PostgreSQL/storage are used by the existing chat stack; Qdrant and SearXNG are not skill-specific requirements and are never queried by this operation. This is not a claim that the whole stack can start without its configured services.

Before advertising/executing the skill, confirm authentication, selected model presence, matching installed writer/filter support and service/tool availability. Missing or unobservable prerequisites produce a concrete local status, not a successful empty output or automatic installation. Disk/storage writability can still fail during the real write; readiness is not proof of a completed artifact. The future offline gate uses an already prepared fixture environment; fresh offline installation is outside this contract.

## Procedure and actual-result verification

1. Select and validate the current action. Freeze identity, basename and expected bytes; claim the existing turn owner. Reject missing inputs/prerequisites before provider dispatch where observable.
2. Apply the existing file-action instruction with only `write_file`, its fixed arguments/constraints and current tool deadline. Preserve the original payload; a model response cannot redefine the contract.
3. Enforce arguments at the actual tool boundary and reuse the writer/store and its deduplication key. Keep receipt data available but defer the skill attachment event and success text until verification.
4. Require a completed `write_file` call paired by `call_id` with an `ok: true` receipt for this request. Reject missing receipts, old unpaired attachments and multiple artifact IDs.
5. GET metadata and content through the requesting user's existing authorization. Require HTTP 200, expected filename, `text/plain`, identical stored/receipt size and MIME, actual byte length and SHA-256 matching the receipt. Then require **downloaded bytes == frozen expected UTF-8 bytes**. A matching receipt hash alone is insufficient.
6. Stop/settle the owned provider, check cancellation again immediately before publication, and use `declare_message` to expose the one verified card while preserving the receipt. Failed publication is a failure, even if storage and byte verification succeeded. No partial/unverified attachment is presented as this skill's result.
7. Record the outcome through EAR-002. Native Scarica opens the existing save panel; only observed successful saving proves an on-Mac copy. Reopening/replaying a completed reply revalidates its saved receipt and bytes, never blindly trusts a prior success string.

No generic manifest loader, plugin discovery, dependency installer, permission editor, workflow DAG, new execution endpoint or separate persistent job service is required. Keep the selector/validator alongside `file_contract.py`, integrate the existing reasoning/filter/writer/task-loop boundaries, and extend the existing diagnostics allowlist. Extend the existing source/revision fingerprint lists and installed-tool/filter synchronization checks to cover changed skill logic; a stale installed writer must never be reported as conforming merely because the repository has this code. Tests belong beside the current file-action and lifecycle fixtures; reuse `portable_verification` for real local backend evidence.

## Lifecycle, errors and repeated attempts

Use current turn phases and outcomes. `available` / `missing prerequisites` are readiness observations, not extra jobs. Execution uses running → succeeded / failed / cancelled / timed out; completed replay is `replayed` only after revalidation. User-visible progress can reuse the existing action state; percentages and native-rendering timings must not be fabricated.

| Condition | Required behavior |
|---|---|
| Missing/ambiguous/oversized/invalid input | No provider or write. Ask only for the missing/corrected block or basename; do not synthesize text. Diagnostic reason `input_invalid` |
| Auth/tool/model/service unavailable or support version mismatch | No unapproved fallback, installation or success; name the unavailable prerequisite without exposing credentials. `prerequisite_unavailable` |
| Disallowed tool or substituted filename/content | Reject before storage, mark failed (`permission_denied` or `input_mismatch`); do not retry with broader access |
| Model finishes without any tool result/receipt | Reuse the existing **one** corrective continuation, same assistant ID and frozen contract, inside the original 90-second tool deadline. A second missing result fails (`missing_artifact`); no indefinite loop |
| Write/store error | Truthful failure (`storage_failed`); release the existing in-flight reservation. No automatic uncertain write retry. A new explicit user turn may try again |
| Receipt exists but GET denied/missing, metadata/bytes/content differ, or multiple artifacts | Fail (`verification_failed`); suppress the skill card/success. Never rewrite an existing artifact to make verification pass |
| Publication/event failure after storage | Fail (`publication_failed`); preserve receipt/reuse evidence when available. A completed-message replay may reverify and publish that same file ID, not create a replacement |
| Stop/timeout | Use existing scoped cancellation/provider cleanup; no recovery after Stop, no success/card published later. Report cancellation/timeout truthfully. An already stored internal artifact can remain; do not claim rollback, delete user files or imply “nothing was written” |
| Download panel cancelled or download fails | Skill artifact remains in chat; do not regenerate. Cancellation of saving is separate from cancellation of creation. No claim that a local file was saved |

`reason` above is a closed diagnostic value, not exception text. Add only fixed `skill_id`, `skill_version` and `skill_reason` allowlist values to the existing event schema; retain request/session/run correlation and terminal outcomes. Do not record prompt/body, names, paths, accounts, credentials, source/expected-content hashes or other private payload derivatives. Keep existing 24-hour/4 MiB limits and export behavior. A diagnostic-store failure remains non-fatal to chat and must not be reported as available evidence.

Deduplication boundary:

- Keep `(user_id, assistant_message_id, 'file-action')` for the current writer and existing `single_forward` ownership. Same live request/concurrent tool calls yield at most one store/card; retries carry the same frozen input. Revalidate before reporting success.
- A duplicate with different name/content on the same identity is a conflict (`input_mismatch`), never a successful cached result for the new text. Check this before cache return; general non-skill writer behavior remains unchanged.
- Completed replay with a saved receipt, including after process restart, uses the authenticated verifier and must not dispatch generation/storage again. Removed/altered/unauthorized content yields failure, not replacement.
- A new explicit user message has a new identity and may create another artifact even if its content is identical. Same filenames do not overwrite an earlier chat artifact.
- The existing writer cache is in memory. **No crash-safe exactly-once claim** is made for a crash between upload, database registration and receipt persistence. Do not auto-resume interrupted writes with no proof. Where a prior interrupted assistant attempt is visible, report an unverified interrupted result and require a new explicit turn; never infer a successful artifact or silently scan storage. Crash-safe transactional recovery is outside this increment.

## Implementation boundary and completion evidence

The implementation must satisfy the [acceptance card](acceptance.md) with deterministic, real-backend and native evidence kept separate. No essential product choice remains open: ID/version, supported entry, format, limits, authority, retry budget and oracle are fixed here. Integration details may be decided within these boundaries; if the existing stack cannot enforce them, record a blocker in the roadmap instead of claiming a reduced gate passed.

A later release is a separate delivery decision with all roadmap final-ZIP gates. This contract changes neither the distributed 0.1.20 baseline nor manual updates.

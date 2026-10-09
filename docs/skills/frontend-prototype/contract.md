# frontend.prototype.create@1.0.0 — first frontend increment

ROADMAP.md owns activation/state. This contract defines one bounded operation, not a full frontend or UI/UX role.

## Entry and inputs

Explicit current entry: `Crea un prototipo frontend` optionally `chiamato demo.html`, followed by `con questo brief:` and exactly one fenced `text` block. Default `prototipo.html`; ASCII basename `[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.html`. Brief 1–4096 UTF-8 bytes, nonblank, no BOM/control characters except TAB/LF; CRLF normalizes to LF. No attachment, historical references, file/project access or additional output. Discussion, negation and generic HTML generation retain existing behavior without claiming this skill. Invalid recognizable entry fails before inference.

## Output and bounded capability

One self-contained UTF-8 HTML file generated from the supplied brief using the selected already installed local model. Three trusted layouts: searchable catalog, local form with validation/visible local-only confirmation, and FAQ with native expandable answers. No real account/auth/payment/API/storage service is implemented. The artifact must disclose local form behavior; it never says data was sent. Unsupported capabilities must not be advertised as operational. Offline use after preparation is distinct from fresh offline installation.

## Model design schema

The only tool is `write_file(content)`; content is a JSON string with exact root keys `version:1`, `title`, `description`, `layout:catalog|form|faq`, `accent:indigo|teal|amber|rose`, `items` (1–12). Catalog item exact keys `title`, `description`, `tag`; form `label`, `type:text|email|textarea`, `required:boolean`; FAQ `question`, `answer`. Title/label/question ≤120 characters; description/answer ≤800; tag ≤40. Model JSON is limited to 196608 UTF-8 bytes and canonical HTML to 262144 bytes, covering maximum allowed text and escaped Unicode. Values are plain nonblank text, not code. No additional keys, imported assets, scripts, markup, URL actions or dependencies. The trusted renderer escapes text and supplies all CSS/interactions.

## Authority, execution and proof

Strip caller-supplied tools/features/skill authority before dispatch. Recompute trusted contract from authenticated original request at inlet, model schema and writer. Keep brief for generation, bind filename in server context, require design JSON content; explicit path must match. Unknown IDs/versions/forged contract fail closed. One artifact/idempotency key per owned turn; reuse existing authenticated store, completion/deadline, cancellation and one bounded missing-tool continuation. After authenticated storage of a frontend artifact, the writer marks a server-owned turn boundary. The next model request removes tool schemas for that turn; initial inlet clears caller/stale boundary markers. This prevents repeated tool calls without publishing early: normal provider settlement and retrieved-byte verification remain mandatory. No executable model code, shell/HTTP/fs tools, project mutation, role/model migration, model/dependency install, cloud/search/memory fallback.

Before storage validate schema and render canonical bytes. An unambiguous explicit `Titolo:` line or `intitolato …` clause binds the page title directly from the brief (quoted titles preserve punctuation); the model may generate descriptions but cannot rewrite that declared title. Ambiguous/multiple title declarations do not trigger guessed binding. Explicit item/category clauses (`Trapano e Sega nella categoria Elettrici`) bind the category by exact item names; conflicting or negated clauses do not trigger guessed binding. Hash-based CSP allows only trusted inline style/script; default/connect/frame/object/base/form/network access denied. No external font/assets. Input-derived text is escaped. Embedded inert canonical design data binds brief and filename to this artifact; authenticated retrieval verifies receipt ID/version, name, size, MIME `text/html`, hash and exact deterministic re-render against original contract before attachment publication. Data/hash used for verification must never enter diagnostics. Actual native saved bytes and independent browser behavior prove user-visible success; JSON/HTTP/model prose alone cannot.

## UX and verification

Use existing chat lifecycle and native chosen-destination save. Saved HTML opens in a normal browser without Earendel credentials or server; inspect desktop/mobile, filter/no-results, required/email form validation/local-only confirmation and FAQ keyboard behavior. Do not execute generated content in the parent chat origin; any in-chat preview needs an opaque sandbox and its own verification gates. Minimal scope can use save → browser open.

Diagnostics add only closed skill ID/version/reason values, no brief/design/name/path/hash/credentials. Existing 24-hour/size/privacy limits remain. Ordinary TXT literal/PDF/Markdown/chat/calculation/Stop/typing/history/diagnostic exports must retain behavior.

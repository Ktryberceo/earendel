# «Continua con ChatGPT»: OpenAI's requirements and how Earendel meets them

Earendel lets a person use their ChatGPT Plus or Pro plan for the chat's cloud models, through
OpenAI's "Sign in with ChatGPT" with ChatGPT plan usage for open-source apps. This note records
what OpenAI requires (read 2026-11-01) and where Earendel does each thing.

Code: `host/crates/engine/src/cloud/chatgpt.rs` (sign-in, tokens, models, Responses),
`host/crates/engine/src/cloud/mod.rs` (the gate), `host/crates/host/src/cloud_gate.rs` (the app's
routes), `packaging/ProviderAccounts.swift` and `packaging/CloudModels.swift` (Settings row, chat
menu). Tests: `host/crates/engine/tests/cloud.rs` (`chatgpt_*`, against a fake OpenAI sign-in and
Responses API on loopback) and `packaging/CloudCheck.swift`.

## Sources read

| Source | What it settles |
|---|---|
| [Sign in with ChatGPT Terms](https://openai.com/policies/sign-in-with-chatgpt-terms/), 2026-09-29 | Who may use plan usage and on what conditions |
| [developers.openai.com/siwc](https://developers.openai.com/siwc) (`/siwc/llms-full.txt`): Quickstart, Overview, Registration and sign-in, Accounts and sessions, Models and inference, Errors and recovery, Preview limitations, Token reference, UI/UX guidelines | The protocol |
| [Cookbook: Sign in with ChatGPT](https://developers.openai.com/cookbook/articles/sign-in-with-chatgpt) | Overview of the DevKit example |
| [learn.chatgpt.com/docs/sign-in-with-chatgpt](https://learn.chatgpt.com/docs/sign-in-with-chatgpt) | What the person sees: consent, usage settings, disconnecting |
| [DevKit README and LICENSE](https://github.com/openai/sign-in-with-chatgpt-devkit) | The kit's licence |

## Eligibility

The developer docs: "ChatGPT plan usage is available to all open-source partners"; the overview:
these docs cover "open-source and locally hosted apps", while "a paid or remotely hosted app" must
fill in the interest form. Earendel is open source (AGPL-3.0), runs on the person's Mac and is free.
It needs no client secret and no registration by Formray: the client is registered dynamically
during the person's own sign-in (`client_id=dynamic_agent_client`).

## The DevKit is not used

The DevKit's code is under the "Sign-in with ChatGPT DevKit Noncommercial License v1.0": use only
for a "Noncommercial Purpose", which excludes products "by or for a business", and modified works
only under the same licence. That is not compatible with AGPL-3.0 and Formray is a company, so
Earendel contains none of its code, components or assets. Earendel implements the protocol from
the developer documentation; the licence itself says independently written software that only
talks to the Work through an interface is not a Modified Work. The ChatGPT logo and button assets
are OpenAI's marks and are not used either: the button is a plain «Continua con ChatGPT».

## The terms, one by one

| Term (Sign in with ChatGPT Terms) | How Earendel meets it |
|---|---|
| §1 Use your app's own name; do not impersonate | `agent_name_hint=Earendel`, the User-Agent `Earendel/<version>` |
| §1 Tokens only through OpenAI's supported flow; never ask for ChatGPT passwords or cookies | Authorization Code with PKCE in the system browser; Earendel never sees the password |
| §1 Persistent token storage local and under the user's control | macOS login Keychain, item `chatgpt` of service `it.formray.earendel.cloud`, written and read only by the model engine (`earendel-engine`); never in a file, log, egress record, the app or a model's context |
| §2 User control: requests from the user's local runtime | The engine runs on the person's Mac; nothing is hosted |
| §2 User authorization: only for the authenticated user, from their activity; consent before background use | Only a chat the person set to a ChatGPT model sends requests, for that person's messages. Developer jobs and background work never reach the cloud gate (`cloud_gate.rs`); Open WebUI's title, tag and follow-up generations are turned off by the host for every chat |
| §2 Connected application only, no general-purpose API access | Only Earendel's chat path names `cloud/chatgpt/<model>`. Open point below |
| §2 No charge | Earendel is free; nothing is sold |
| §3 Privacy; collect only what is needed | Kept: email, subject, issued client id, host id, granted scopes (`chatgpt.json`, mode 0600). The egress record keeps provider, model, bytes, tokens, request id, outcome; never content |
| §4 No multiple accounts, pooling, sharing, one user's plan for another | One ChatGPT account per Mac user; no token ever leaves the engine; requests are the signed-in person's own |
| §4 Do not alter or reverse engineer the SIWC software | No OpenAI software is included or modified |
| §5 Names, logos and buttons only as authorized; no implied endorsement | Text only: «ChatGPT (Plus/Pro)», «Continua con ChatGPT»; no logo |

## The protocol, step by step

| Documented step | Earendel |
|---|---|
| Host id chosen and kept before the first sign-in (`urn:uuid:` UUIDv4 accepted) | `ext_agent_host_id` made once, kept in `chatgpt.json` across sign-ins and disconnects |
| Discovery from `https://auth.openai.com/.well-known/openid-configuration`; `iss` must match | Read once per engine run: authorize, token, revocation and JWKS endpoints |
| Callback listener on `127.0.0.1` before opening the browser; only the port may vary; never `localhost` | `http://127.0.0.1:1455/auth/callback`, any free port when 1455 is taken; the engine opens the browser with `/usr/bin/open`, the URL is never logged or shown |
| Fresh `state`, `nonce`, PKCE verifier per attempt; `code_challenge_method=S256` | 32 random bytes each (ring's system RNG) |
| First sign-in: `client_id=dynamic_agent_client`, `agent_name_hint`, `ext_agent_host_id`; scopes `openid profile email offline_access resource.invoke chatgpt.tokens.use.direct`; `resource=https://api.openai.com/v1` | As documented |
| Later sign-ins: the issued `client_id`, no `agent_name_hint`, `id_token_hint` and `login_hint` | As documented |
| Callback: validate `state`; `error=access_denied` stops; a new registration must carry the issued `client_id`, saved before the exchange; a different one on reauthorization is rejected | As documented; a callback with another `state` is answered 400 and the attempt keeps waiting (ten minutes) |
| Code exchange: form POST with `client_id`, `code`, `code_verifier`, the same `redirect_uri` and `resource`, no secret | As documented |
| ID token: signature against the JWKS, issuer, audience = issued client id, expiry, nonce; same subject as the saved account | RS256 verified with ring; five seconds of clock skew |
| Plan usage only when the token response grants `chatgpt.tokens.use.direct`; otherwise keep the sign-in, plan off, offer to enable it | State `plan_disabled`; «Ricollega» asks again with `prompt=consent` and the whole scope set (`force_reconsent` is used only after OpenAI confirms deployment; not used) |
| Refresh near expiry: `grant_type=refresh_token`, issued `client_id`, `resource`, no `scope`; keep the replacement; one refresh at a time | Five minutes before expiry; `earliest_refresh_at` honoured; serialized by a lock |
| Unusable refresh token (`invalid_grant`, `refresh_token_expired`, …): clear and sign in again | Tokens deleted, state `needs_sign_in`, models hidden |
| Sign out: revoke the refresh token at `revocation_endpoint`, retry on network errors and 5xx, then clear; keep client id and host id | Three tries (0, 0.5, 1.5 s); if OpenAI did not confirm, the row says to disconnect Earendel in ChatGPT › Impostazioni › Sicurezza e accesso |
| Models: `GET https://api.openai.com/v1/models`, keep `visibility: "list"`, show `display_name`, send `slug` | Listed as `cloud/chatgpt/<slug>` under «Nel cloud · ChatGPT»; read again every ten minutes, in the background |
| Inference: `POST https://api.openai.com/v1/responses`, Bearer access token, `store: false`, `stream: true`; success only on `response.completed` | As documented; `response.failed`, `response.incomplete` and a stream that just stops end the answer with a note and are recorded as `interrupted` |
| Preview limitations: no system items (use `instructions`), omit `temperature`, `max_output_tokens`, `previous_response_id`, `metadata`, `user`, … | System messages become `instructions`; the whole history goes in `input`; none of the unsupported fields is sent |
| Errors: preserve status and request id; `subscription_sharing_usage_limit_exceeded` → point to ChatGPT settings › Usage; no silent switch to another billing path | Before the answer: the chat is answered by Arc on the Mac and says why (the local model is not a billing path); the egress record keeps the status outcome and `x-request-id`. Usage limit: the reason names `https://chatgpt.com/settings/usage` and the Account row says the limit was reached |

## The gate

The plan is a second kind of credential in the existing cloud gate: the same «Usa i modelli cloud»
switch (off: nothing leaves), the same «Oscura i segreti» redaction, the same egress record
(`provider: "chatgpt"`, `cost_usd: 0`) and the same fallback to the local model. The daily dollar
budget does not apply: the plan's limit does, and the person sees and changes it in ChatGPT ›
Impostazioni › Utilizzo (a weekly limit per app, as a share of the plan). The Account row, the chat
chip («ChatGPT: <modello> · Usa il tuo piano») and the menu's «Gestisci l’utilizzo di ChatGPT…»
say so, as the UI guidelines ask; the first sign-in with plan usage shows «Stai usando il tuo piano
ChatGPT» once.

## Not done, and open points

- **Tools.** On this route function tools must be grouped in namespaces or passed as
  `additional_tools` input items; the documentation does not spell out the format, so tools are not
  sent. A chat on a ChatGPT model answers without Open WebUI's web search; earlier tool calls and
  results stay in the history as text.
- **Connected application only.** The engine's Ollama-compatible port on 127.0.0.1 answers any
  local process of the same user, so another local program could name `cloud/chatgpt/<model>`.
  Earendel offers no such use and documents none, but nothing technical stops it. A fix: the host
  marks the requests it forwards and the engine refuses plan models without the mark.
- **One account.** The docs describe an account picker for several ChatGPT accounts; Earendel keeps
  one. Signing in with a different account under the saved client is refused with a message.
- **Placement.** `ProviderAccountsView` is the page Impostazioni › Fornitori › Account; the
  «impostazioni-complete» session mounts it on `ai/final26-settings`, with the chat selector's
  «Nel cloud · ChatGPT» group in `pin_chat_models.rs`. Until that branch is merged, this branch
  shows the rows nowhere.
- **Live test.** Verified only against fakes; the real sign-in is the founder's live test.

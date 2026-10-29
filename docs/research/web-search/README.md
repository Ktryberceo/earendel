# Web search in the Rust host (2026-10-29)

Web search is a core feature (founder): "offline" means building and verifying need no internet,
not that Earendel never uses it. Until now the chat searched through SearXNG in Docker, called by
Open WebUI; Arc's developer jobs could not search at all. This moves search into the Rust host,
without Docker, for both.

## What was built

`host/crates/web` (crate `earendel-web`, binary `earendel-web` for terminal use):

- **Provider cascade with fallback** (`providers.rs`, `config.rs`). Order: keyed APIs only when the
  person added a key (Brave, Tavily; read from `~/Library/Application Support/Earendel/web-search.json`
  or the environment, never written by Earendel), SearXNG only when an instance URL is configured,
  then DuckDuckGo's HTML endpoint and DuckDuckGo lite, keyless, always present. A provider that
  fails (network, timeout, TLS, HTTP error, unreadable answer, refused key), is rate-limited (429,
  DuckDuckGo's 202 "anomaly" page, any captcha page) or finds nothing hands over to the next one. A
  rate-limited provider rests 30 s, doubling with each further limit up to 8 minutes, cleared by a success. The answer names the provider that gave it and lists every
  attempt with its outcome and time. Per-provider deadline 10 s, 30 s for the whole search.
- **Page reading** (`extract.rs`, `lib.rs`). One public http(s) URL; up to 5 redirects followed by
  hand so every hop is checked; loopback, private, link-local, CGNAT and metadata addresses and
  `localhost`/`.local` names refused (a URL from the web must not reach Ollama or the task module), checked
  again on the addresses actually connected to (a resolver that drops private addresses, so DNS
  rebinding cannot slip through); IPv6 counts as public only as global unicast, with embedded IPv4
  (mapped, compatible, NAT64, 6to4) checked by the IPv4 rules;
  20 s deadline for the whole read; body cut at 5 MB. HTML becomes light Markdown from `<article>` /
  `<main>` / `<body>` (scripts, styles, navigation, headers, footers, forms, hidden and cookie
  elements dropped; headings, lists, code blocks, table rows kept); charset from the header, then
  `<meta>`, then UTF-8. Text, JSON, XML, YAML pass as they are. PDFs, images and archives are
  described (type, size), not dumped. Results are bounded (8,000 characters by default, 40,000 at
  most) and can be continued with `from`; the source URL (after redirects) is always given.
- **Cache** (`cache.rs`): SQLite at `~/Library/Application Support/Earendel/web-cache.sqlite3`, mode
  0600. A search answers from it for 1 hour, a page for 24 hours; after that the network is asked
  again, and when the network is missing the cached answer is given with its date and marked
  offline. Keys are case-folded, whitespace-collapsed queries with the limit bucketed to 5 or 10.
  At most 5,000 searches and 2,000 pages, oldest evicted. Only successful answers are stored.
- **No network**: when every provider failed with a network error or timeout and nothing is cached,
  the result is a status `offline` with "No internet connection: the web could not be searched…",
  not an error.

Wiring:

- **Developer jobs** (`host/crates/job`): two tools, `web_search(query)` and `read_web_page(url,
  from?)`, with short generic descriptions, offered only when the host passes its `Web`. The app's
  jobs get it (`task_loop/runtime_env.rs`); the bench runner (`earendel-job-runner`), the Python
  bridge and the tests do not, so Arc Bench keeps measuring offline and the Python parity texts
  (`TOOLS`, `TOOL_ARGUMENTS`) are unchanged. Every page the job read is appended to its final summary
  as "Fonti web: …" unless the summary already cites it.
- **Chat**: the task module answers `GET /earendel/web/search?q=…` in SearXNG's JSON shape (plus an
  `earendel` object: provider, cache state, attempts, message), so Open WebUI's `searxng` engine can
  point at `http://127.0.0.1:47321/earendel/web/search` and the SearXNG container is no longer
  needed; `GET /earendel/web/page?url=…` returns a page's text. The `Host` header must name this Mac
  (127.0.0.1, localhost, [::1], host.docker.internal), and requests a browser marks as coming from a
  page (`Origin`, `Sec-Fetch-Site` other than `none`) are refused. `EARENDEL_WEB=off` turns the web off for the whole host.

## Crates (pinned, licenses)

| Crate | Version | License | Why |
|---|---|---|---|
| ureq | =3.4.2 | MIT OR Apache-2.0 | blocking HTTP client, gzip, global deadline per request |
| rustls (ring) | =0.23.43 (already in the workspace) | Apache-2.0 OR ISC OR MIT | TLS |
| rustls-platform-verifier (via ureq) | 0.7.1 | MIT OR Apache-2.0 | the macOS trust store, as Safari |
| scraper | =0.27.0 | ISC | HTML parsing (html5ever, MIT OR Apache-2.0) |
| url | =2.5.8 | MIT OR Apache-2.0 | URL parsing, redirects, form encoding |
| encoding_rs | =0.8.35 | (Apache-2.0 OR MIT) AND BSD-3-Clause | legacy charsets |
| rusqlite (bundled) | =0.40.0 (already in the workspace) | MIT; SQLite public domain | cache |

ISC is a permissive BSD-style license, compatible with AGPL-3.0.

## Attribution

Ideas, not code, from Hermes Agent (MIT, `~/.hermes/hermes-agent`): the provider ladder with a
keyless last rung (`tools/web_tools.py`), normalized cache keys with bucketed limits and caching only
successful responses (`tools/web_result_cache.py`), a hard wall-clock cap per search
(`plugins/web/ddgs/provider.py`), a URL access policy (`tools/website_policy.py`). Differences: Hermes
picks one backend and does not fall back when it fails; here every failure moves on to the next
provider, rate-limited providers rest, the cache is persistent and serves offline with dates, and
redirect hops of a page read are re-checked against private addresses. Hermes' DuckDuckGo goes
through the `ddgs` package in a child process; here the two DuckDuckGo HTML endpoints are parsed
directly.

## Tests

`cargo test -p earendel-web` (tests/web.rs) against responses recorded from the real services on
2026-10-29 (`tests/fixtures/README.md`): DuckDuckGo html and lite, Earendel's own SearXNG, a real
captcha page; Brave and Tavily in their documented shape (no key here). Fallback on each kind of
failure, rest after a rate limit, timeouts, cache hits, offline with and without cache, redirects,
loops, timeouts, non-HTML content, bounds and continuation, charsets, address policy. Job tests:
`a_job_with_the_web_searches_reads_and_names_its_sources`, `a_job_without_the_web_is_not_offered_it`.
Host tests: `web_search::tests`.

## Real use

See [real-use-2026-10-29.md](real-use-2026-10-29.md).

`scripts/check.sh` under `lockf … nice -n 19`, isolated HOME, on `46fa1b48`: green (python-suites
1463, python-root 33, node 7 files, rust-sdk, rust-host 658, rust-differentials). No bench run: the
bench runner is not offered the web tools, so no bench task can change.
On `8b380add` (the external-engine endpoint): green again (python-suites 1463, rust-host 662, one
retried alone and passed, rust-differentials).

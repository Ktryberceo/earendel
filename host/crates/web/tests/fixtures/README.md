# Web fixtures

Recorded 2026-10-29 from the real services (`curl` with a Safari user agent), so the parsers are
tested against the markup those services actually send:

| File | Source |
|---|---|
| `ddg_html_serde_json.html` | `POST https://html.duckduckgo.com/html/` with `q=serde_json latest version` |
| `ddg_lite_serde_json.html` | `POST https://lite.duckduckgo.com/lite/` with the same query |
| `searxng_serde_json.json` | Earendel's SearXNG container, `/search?q=serde_json+latest+version&format=json` (re-indented) |
| `captcha_page.html` | `https://www.mojeek.com/search?q=…`: a real captcha page served with status 200 |
| `article_httpbin.html` | `https://httpbin.org/html` (Moby-Dick excerpt, public domain) |
| `page_rust_blog.html` | `https://blog.rust-lang.org/` (MIT/Apache-2.0 content) |
| `ddg_html_node24_lts.html` | `GET https://html.duckduckgo.com/html/?q=node 24 LTS release date`, recorded 2026-10-30 |

Not recorded, because they need an API key Earendel does not hold: `brave.json` and `tavily.json`
follow the response shape in the providers' public API documentation (Brave Web Search API
`web.results[]`, Tavily `/search` `results[]`). Only the fields the parser reads are kept.

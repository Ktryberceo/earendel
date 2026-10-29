//! The host's web search and page reading (earendel-web), shared by the app's developer jobs
//! and the chat.
//!
//! - `GET /earendel/web/search?q=…[&limit=N]` answers in SearXNG's JSON shape (`results[]` with
//!   `url`, `title`, `content`), so a chat that speaks to SearXNG (Open WebUI's `searxng` engine)
//!   can use it unchanged; `earendel` adds which provider answered, the cache state, every
//!   attempt and the message to show when there is no network.
//! - `GET /earendel/web/page?url=…[&from=N][&chars=N]` returns the page's readable text with its
//!   source URL.
//!
//! Only local programs use these endpoints: the `Host` header must name this Mac (127.0.0.1,
//! localhost, [::1], or host.docker.internal for a chat in a container), which stops DNS
//! rebinding, and requests a browser marks as coming from a page (`Origin`, or `Sec-Fetch-Site`
//! other than `none`) are refused. `EARENDEL_WEB=off` turns the web off for the whole host.

use earendel_web::{Config, PageStatus, SearchOutcome, Status, Web};
use serde_json::{json, Value};
use std::sync::OnceLock;

pub const SEARCH_PATH: &str = "/earendel/web/search";
pub const PAGE_PATH: &str = "/earendel/web/page";

/// The app's one Web (providers and cache read once, at first use).
pub fn shared() -> Option<&'static Web> {
    static WEB: OnceLock<Option<Web>> = OnceLock::new();
    WEB.get_or_init(|| (std::env::var("EARENDEL_WEB").as_deref() != Ok("off")).then(|| Web::new(Config::load()))).as_ref()
}

/// The search in SearXNG's shape, plus Earendel's own fields.
pub fn searxng_json(out: &SearchOutcome) -> Value {
    let engine = out.provider.clone().unwrap_or_default();
    json!({
        "query": out.query,
        "number_of_results": out.results.len(),
        "results": out.results.iter().map(|h| json!({
            "url": h.url, "title": h.title, "content": h.snippet, "engine": engine, "engines": [engine],
        })).collect::<Vec<_>>(),
        "earendel": {
            "status": out.status, "provider": out.provider, "cached": out.cached, "stale": out.stale,
            "fetched_at": out.fetched_at, "message": out.message, "attempts": out.attempts, "elapsed_ms": out.elapsed_ms,
        },
    })
}

fn first(query: &[(String, String)], name: &str) -> Option<String> {
    query.iter().find(|(k, _)| k == name).map(|(_, v)| v.clone())
}

fn number(query: &[(String, String)], name: &str, default: usize) -> usize {
    first(query, name).and_then(|v| v.trim().parse().ok()).unwrap_or(default)
}

/// The request's own headers that decide who may call.
#[derive(Debug, Clone, Default)]
pub struct Caller {
    pub host: String,
    pub origin: String,
    pub fetch_site: String,
}

fn local_host(host: &str) -> bool {
    let name = if host.starts_with('[') { host.split(']').next().map(|h| format!("{h}]")).unwrap_or_default() } else { host.split(':').next().unwrap_or("").to_string() };
    ["127.0.0.1", "localhost", "[::1]", "host.docker.internal"].contains(&name.to_ascii_lowercase().as_str())
}

/// (status, JSON body) for one request under `/earendel/web/`. Blocking: run it off the loop.
pub fn answer(web: Option<&Web>, method: &str, route: &str, query: &str, caller: &Caller) -> (i64, String) {
    let reply = |code: i64, v: Value| (code, v.to_string());
    if !local_host(&caller.host) {
        return reply(403, json!({"reason": "host"}));
    }
    if !caller.origin.is_empty() || !(caller.fetch_site.is_empty() || caller.fetch_site == "none") {
        return reply(403, json!({"reason": "browser_origin"}));
    }
    if method != "GET" {
        return reply(405, json!({"reason": "method"}));
    }
    let Some(web) = web else {
        return reply(503, json!({"reason": "web_off", "message": "La ricerca web è disattivata (EARENDEL_WEB=off)."}));
    };
    let pairs: Vec<(String, String)> = url::form_urlencoded::parse(query.as_bytes()).into_owned().collect();
    match route {
        SEARCH_PATH => {
            let q = first(&pairs, "q").unwrap_or_default();
            if q.trim().is_empty() {
                return reply(400, json!({"reason": "empty_query"}));
            }
            let out = web.search(&q, number(&pairs, "limit", 8));
            let code = if matches!(out.status, Status::Ok | Status::NoResults | Status::Offline) { 200 } else { 502 };
            reply(code, searxng_json(&out))
        }
        PAGE_PATH => {
            let target = first(&pairs, "url").unwrap_or_default();
            let out = web.page(&target, number(&pairs, "from", 0), number(&pairs, "chars", earendel_web::DEFAULT_PAGE_CHARS));
            let code = match out.status {
                PageStatus::Ok | PageStatus::Offline | PageStatus::Unsupported => 200,
                PageStatus::Refused => 400,
                PageStatus::Failed => 502,
            };
            reply(code, serde_json::to_value(&out).unwrap_or(Value::Null))
        }
        _ => reply(404, json!({})),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use earendel_web::providers::{Hit, Kind, Provider};

    #[test]
    fn results_keep_searxng_shape_and_name_the_provider() {
        let out = SearchOutcome {
            status: Status::Ok,
            query: "q".into(),
            provider: Some("duckduckgo".into()),
            results: vec![Hit { title: "T".into(), url: "https://example.org/".into(), snippet: "S".into() }],
            cached: false,
            stale: false,
            fetched_at: Some(1),
            attempts: vec![],
            message: "Answered by duckduckgo.".into(),
            elapsed_ms: 5,
        };
        let v = searxng_json(&out);
        assert_eq!(v["results"][0]["url"], "https://example.org/");
        assert_eq!(v["results"][0]["content"], "S");
        assert_eq!(v["results"][0]["engine"], "duckduckgo");
        assert_eq!(v["earendel"]["provider"], "duckduckgo");
        assert_eq!(v["earendel"]["status"], "ok");
    }

    fn local() -> Caller {
        Caller { host: "127.0.0.1:47321".into(), ..Caller::default() }
    }

    #[test]
    fn browsers_rebinding_and_writes_are_refused_before_any_search() {
        // A provider at a closed address: had the request gone out, the answer would be offline.
        let web = Web::new(Config::new(vec![Provider::new(Kind::DuckDuckGo).at("http://127.0.0.1:9")]));
        let page = Caller { origin: "https://evil.example".into(), ..local() };
        assert_eq!(answer(Some(&web), "GET", SEARCH_PATH, "q=x", &page).0, 403);
        let img = Caller { fetch_site: "cross-site".into(), ..local() };
        assert_eq!(answer(Some(&web), "GET", SEARCH_PATH, "q=x", &img).0, 403);
        let rebound = Caller { host: "attacker.example:47321".into(), ..Caller::default() };
        assert_eq!(answer(Some(&web), "GET", SEARCH_PATH, "q=x", &rebound).0, 403);
        assert_eq!(answer(Some(&web), "GET", SEARCH_PATH, "q=x", &Caller::default()).0, 403);
        assert_eq!(answer(Some(&web), "POST", SEARCH_PATH, "q=x", &local()).0, 405);
        assert_eq!(answer(Some(&web), "GET", SEARCH_PATH, "q=+", &local()).0, 400);
        assert_eq!(answer(None, "GET", SEARCH_PATH, "q=x", &local()).0, 503);
        assert_eq!(answer(Some(&web), "GET", PAGE_PATH, "url=http%3A%2F%2F127.0.0.1%3A47321%2F", &local()).0, 400);
    }

    #[test]
    fn local_callers_are_named_by_their_host_header() {
        for host in ["127.0.0.1:47321", "localhost:47321", "[::1]:47321", "host.docker.internal:47321", "LOCALHOST"] {
            assert!(local_host(host), "{host}");
        }
        for host in ["", "127.0.0.1.evil.example", "evil.example", "[::2]:47321", "localhost.evil.example:47321"] {
            assert!(!local_host(host), "{host}");
        }
    }

    #[test]
    fn without_network_the_search_answers_200_with_the_message() {
        let web = Web::new(Config::new(vec![Provider::new(Kind::DuckDuckGo).at("http://127.0.0.1:9")]));
        let (code, body) = answer(Some(&web), "GET", SEARCH_PATH, "q=rust+release", &local());
        assert_eq!(code, 200);
        let v: Value = serde_json::from_str(&body).unwrap();
        assert_eq!(v["earendel"]["status"], "offline");
        assert!(v["earendel"]["message"].as_str().unwrap().contains("No internet connection"));
        assert_eq!(v["results"], json!([]));
    }
}

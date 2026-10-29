//! Search providers: how each is asked and how its answer is read.
//!
//! Keyless by default (DuckDuckGo's HTML and lite endpoints), SearXNG when the person configured
//! an instance, and keyed APIs (Brave, Tavily) only when the person added a key. The idea of a
//! provider ladder with a keyless last rung comes from Hermes Agent (MIT,
//! `tools/web_tools.py`); unlike it, a failing provider here hands over to the next one.

use crate::http::Request;
use scraper::{ElementRef, Html, Selector};
use serde::Serialize;
use serde_json::Value;

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Hit {
    pub title: String,
    pub url: String,
    pub snippet: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Brave,
    Tavily,
    Searxng,
    DuckDuckGo,
    DuckDuckGoLite,
}

impl Kind {
    pub fn name(self) -> &'static str {
        match self {
            Kind::Brave => "brave",
            Kind::Tavily => "tavily",
            Kind::Searxng => "searxng",
            Kind::DuckDuckGo => "duckduckgo",
            Kind::DuckDuckGoLite => "duckduckgo-lite",
        }
    }
    fn default_base(self) -> &'static str {
        match self {
            Kind::Brave => "https://api.search.brave.com",
            Kind::Tavily => "https://api.tavily.com",
            Kind::Searxng => "http://127.0.0.1:8888",
            Kind::DuckDuckGo => "https://html.duckduckgo.com",
            Kind::DuckDuckGoLite => "https://lite.duckduckgo.com",
        }
    }
}

/// Why a provider gave no results. Each one moves the search on to the next provider.
#[derive(Debug, Clone, PartialEq)]
pub enum Fail {
    RateLimited(String),
    KeyRejected(u16),
    Http(u16),
    Parse(String),
}

impl Fail {
    pub fn outcome(&self) -> &'static str {
        match self {
            Fail::RateLimited(_) => "rate_limited",
            Fail::KeyRejected(_) => "key_rejected",
            Fail::Http(_) => "http_error",
            Fail::Parse(_) => "parse_error",
        }
    }
    pub fn detail(&self) -> String {
        match self {
            Fail::RateLimited(d) => d.clone(),
            Fail::KeyRejected(s) => format!("the API key was refused (HTTP {s})"),
            Fail::Http(s) => format!("HTTP {s}"),
            Fail::Parse(d) => d.clone(),
        }
    }
}

#[derive(Clone)]
pub struct Provider {
    pub kind: Kind,
    base: String,
    key: Option<String>,
}

impl std::fmt::Debug for Provider {
    // The key never reaches a log or a result.
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Provider").field("kind", &self.kind).field("base", &self.base).field("key", &self.key.as_ref().map(|_| "set")).finish()
    }
}

impl Provider {
    pub fn new(kind: Kind) -> Provider {
        Provider { kind, base: kind.default_base().to_string(), key: None }
    }
    pub fn searxng(base: &str) -> Provider {
        Provider::new(Kind::Searxng).at(base)
    }
    /// The same provider at another address (a self-hosted instance, or a test server).
    pub fn at(mut self, base: &str) -> Provider {
        self.base = base.trim().trim_end_matches('/').to_string();
        self
    }
    pub fn with_key(mut self, key: &str) -> Provider {
        self.key = Some(key.trim().to_string());
        self
    }
    pub fn name(&self) -> &'static str {
        self.kind.name()
    }
    pub fn base(&self) -> &str {
        &self.base
    }

    pub fn request(&self, query: &str, limit: usize) -> Request {
        let key = self.key.clone().unwrap_or_default();
        let base = &self.base;
        match self.kind {
            Kind::Brave => Request::get(format!("{base}/res/v1/web/search?q={}&count={}", encode(query), limit.clamp(1, 20)))
                .header("Accept", "application/json")
                .header("X-Subscription-Token", &key),
            Kind::Tavily => Request {
                method: "POST",
                url: format!("{base}/search"),
                headers: vec![("Authorization".into(), format!("Bearer {key}")), ("Accept".into(), "application/json".into())],
                form: None,
                json: Some(serde_json::json!({"query": query, "max_results": limit.clamp(1, 20), "search_depth": "basic"})),
            },
            Kind::Searxng => Request::get(format!("{base}/search?q={}&format=json&pageno=1", encode(query))).header("Accept", "application/json"),
            Kind::DuckDuckGo | Kind::DuckDuckGoLite => Request {
                method: "POST",
                url: format!("{base}/{}/", if self.kind == Kind::DuckDuckGo { "html" } else { "lite" }),
                headers: vec![("Accept".into(), "text/html".into()), ("Accept-Language".into(), "en-US,en;q=0.8,it;q=0.6".into())],
                form: Some(vec![("q".into(), query.into()), ("b".into(), String::new())]),
                json: None,
            },
        }
    }
}

fn encode(text: &str) -> String {
    url::form_urlencoded::byte_serialize(text.as_bytes()).collect()
}

/// Pages that ask for a human instead of giving results: the marker found, if any.
fn challenge(body: &str) -> Option<&'static str> {
    let lower = body.to_ascii_lowercase();
    ["anomaly-modal", "bots use duckduckgo too", "<title>captcha", "g-recaptcha", "h-captcha", "challenge-form", "are you a robot"]
        .into_iter()
        .find(|m| lower.contains(m))
}

/// Reads one provider answer. An empty list is a valid answer ("no results").
pub fn parse(kind: Kind, status: u16, body: &[u8]) -> Result<Vec<Hit>, Fail> {
    let text = String::from_utf8_lossy(body);
    if status == 429 {
        return Err(Fail::RateLimited(format!("HTTP {status}")));
    }
    if matches!(kind, Kind::Brave | Kind::Tavily) && matches!(status, 401 | 402 | 403) {
        return Err(Fail::KeyRejected(status));
    }
    if let Some(marker) = challenge(&text) {
        return Err(Fail::RateLimited(format!("the provider asked for a captcha (HTTP {status}, \"{marker}\")")));
    }
    if matches!(kind, Kind::DuckDuckGo | Kind::DuckDuckGoLite) && status == 202 {
        return Err(Fail::RateLimited("HTTP 202 (throttled)".into()));
    }
    if status == 403 {
        return Err(Fail::RateLimited(format!("HTTP {status}")));
    }
    if !(200..300).contains(&status) {
        return Err(Fail::Http(status));
    }
    match kind {
        Kind::Brave => json_hits(&text, &["web", "results"], "description"),
        Kind::Tavily => json_hits(&text, &["results"], "content"),
        Kind::Searxng => {
            let mut hits = json_rows(&text, &["results"])?;
            hits.sort_by(|a, b| score(b).partial_cmp(&score(a)).unwrap_or(std::cmp::Ordering::Equal));
            Ok(hits.iter().filter_map(|r| row_hit(r, "content")).collect())
        }
        Kind::DuckDuckGo => Ok(duckduckgo_html(&text)),
        Kind::DuckDuckGoLite => Ok(duckduckgo_lite(&text)),
    }
}

fn score(row: &Value) -> f64 {
    row.get("score").and_then(Value::as_f64).unwrap_or(0.0)
}

fn json_rows(text: &str, path: &[&str]) -> Result<Vec<Value>, Fail> {
    let value: Value = serde_json::from_str(text).map_err(|e| Fail::Parse(format!("invalid JSON: {e}")))?;
    let mut node = &value;
    for key in path {
        match node.get(key) {
            Some(next) => node = next,
            None => return Ok(Vec::new()),
        }
    }
    Ok(node.as_array().cloned().unwrap_or_default())
}

fn json_hits(text: &str, path: &[&str], snippet: &str) -> Result<Vec<Hit>, Fail> {
    Ok(json_rows(text, path)?.iter().filter_map(|r| row_hit(r, snippet)).collect())
}

fn row_hit(row: &Value, snippet: &str) -> Option<Hit> {
    let field = |k: &str| row.get(k).and_then(Value::as_str).map(clean).unwrap_or_default();
    let url = field("url");
    if !url.starts_with("http") {
        return None;
    }
    Some(Hit { title: field("title"), url, snippet: field(snippet) })
}

/// Collapses whitespace; scraper has already decoded entities.
pub fn clean(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn text_of(element: ElementRef<'_>) -> String {
    clean(&element.text().collect::<String>())
}

/// DuckDuckGo links may go through `/l/?uddg=<target>`; the target is the source.
fn unwrap_link(href: &str) -> Option<String> {
    let absolute = if href.starts_with("//") { format!("https:{href}") } else { href.to_string() };
    let parsed = url::Url::parse(&absolute).ok()?;
    if parsed.host_str().is_some_and(|h| h.ends_with("duckduckgo.com")) && parsed.path().starts_with("/l/") {
        return parsed.query_pairs().find(|(k, _)| k == "uddg").map(|(_, v)| v.into_owned());
    }
    if parsed.host_str().is_some_and(|h| h.ends_with("duckduckgo.com")) && parsed.path().starts_with("/y.js") {
        return None; // an ad click
    }
    matches!(parsed.scheme(), "http" | "https").then_some(absolute)
}

fn selector(css: &str) -> Selector {
    Selector::parse(css).expect("selector")
}

fn duckduckgo_html(text: &str) -> Vec<Hit> {
    let doc = Html::parse_document(text);
    let (result, link, snippet) = (selector("div.result"), selector("a.result__a"), selector(".result__snippet"));
    let mut hits = Vec::new();
    for block in doc.select(&result) {
        let class = block.value().attr("class").unwrap_or("");
        if class.split_whitespace().any(|c| c == "result--ad") {
            continue;
        }
        let Some(a) = block.select(&link).next() else { continue };
        let Some(url) = a.value().attr("href").and_then(unwrap_link) else { continue };
        let snippet = block.select(&snippet).next().map(text_of).unwrap_or_default();
        hits.push(Hit { title: text_of(a), url, snippet });
    }
    hits
}

/// The lite page is a table: a row with the link, then a row with the snippet.
fn duckduckgo_lite(text: &str) -> Vec<Hit> {
    let doc = Html::parse_document(text);
    let row = selector("tr");
    let (link, snippet) = (selector("a.result-link"), selector("td.result-snippet"));
    let mut hits: Vec<Hit> = Vec::new();
    for tr in doc.select(&row) {
        if let Some(a) = tr.select(&link).next() {
            if let Some(url) = a.value().attr("href").and_then(unwrap_link) {
                hits.push(Hit { title: text_of(a), url, snippet: String::new() });
            }
        } else if let Some(td) = tr.select(&snippet).next() {
            if let Some(last) = hits.last_mut().filter(|h| h.snippet.is_empty()) {
                last.snippet = text_of(td);
            }
        }
    }
    hits
}

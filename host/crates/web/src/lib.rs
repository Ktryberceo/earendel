//! Web search and page reading for Arc, without Docker.
//!
//! - **Search** asks the configured providers in order ([`config`]): keyed APIs when the person
//!   added a key, SearXNG when they configured an instance, then DuckDuckGo (keyless). A provider
//!   that fails, times out, is rate-limited or finds nothing hands over to the next one; a
//!   rate-limited provider rests for a while. The answer names the provider that gave it and
//!   lists every attempt.
//! - **Page reading** fetches one public http(s) URL, follows up to five redirects (each hop
//!   checked: never this Mac or its local network), and returns bounded readable text with its
//!   source URL; non-text content is described, not dumped.
//! - **Cache** ([`cache`]): repeated searches and pages answer at once, and without a network the
//!   cached answer is given with its date. Without a network and without a cached answer, the
//!   result says so plainly instead of failing.
//!
//! Ideas taken (not code) from Hermes Agent (MIT), `tools/web_tools.py`, `tools/web_result_cache.py`,
//! `tools/website_policy.py` and `plugins/web/`: a provider ladder with a keyless last rung,
//! normalized cache keys with bucketed limits, a hard wall-clock cap per search, a URL policy.
//! Differences: automatic fallback, provider rest after rate limits, a persistent cache that also
//! serves offline, and redirect hops re-checked against private addresses.

pub mod cache;
pub mod config;
pub mod extract;
pub mod http;
pub mod providers;

use cache::{now, Cache, CachedPage};
use providers::{Fail, Hit, Provider};
use serde::Serialize;
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::Mutex;
use std::time::{Duration, Instant};

pub const MAX_RESULTS: usize = 10;
pub const MAX_REDIRECTS: usize = 5;
pub const DEFAULT_PAGE_CHARS: usize = 8000;
pub const MAX_PAGE_CHARS: usize = 40_000;

pub const OFFLINE: &str = "No internet connection";

#[derive(Debug, Clone)]
pub struct Config {
    pub providers: Vec<Provider>,
    pub cache_path: Option<PathBuf>,
    /// Lets page reads reach private and local addresses (tests only).
    pub allow_private: bool,
    /// Deadline for one provider request.
    pub search_timeout: Duration,
    /// Deadline for a whole search, all providers together.
    pub search_budget: Duration,
    /// Deadline for a whole page read, redirects included.
    pub page_timeout: Duration,
    /// How long a rate-limited provider is first not asked; it doubles with each further limit
    /// (at most 16 times, 8 minutes) and a success clears it. DuckDuckGo's limits measured 2026-10-29 lasted
    /// seconds, so a long fixed rest would only hide a working provider.
    pub rest: Duration,
    /// How long a cached search or page answers without asking the network again.
    pub search_fresh: Duration,
    pub page_fresh: Duration,
    pub max_body: usize,
    /// A name looked up when a page's own name does not resolve, to tell "no network" from "no
    /// such site".
    pub dns_probe: String,
}

impl Config {
    pub fn new(providers: Vec<Provider>) -> Config {
        Config {
            providers,
            cache_path: None,
            allow_private: false,
            search_timeout: Duration::from_secs(10),
            search_budget: Duration::from_secs(30),
            page_timeout: Duration::from_secs(20),
            rest: Duration::from_secs(30),
            search_fresh: Duration::from_secs(3600),
            page_fresh: Duration::from_secs(24 * 3600),
            max_body: 5 * 1024 * 1024,
            dns_probe: "duckduckgo.com".into(),
        }
    }

    /// This Mac's configuration: providers from the environment and settings file, the cache in
    /// Earendel's support folder.
    pub fn load() -> Config {
        let mut cfg = Config::new(config::providers());
        cfg.cache_path = config::cache_path();
        cfg
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    Ok,
    NoResults,
    Offline,
    Failed,
}

#[derive(Debug, Clone, Serialize)]
pub struct Attempt {
    pub provider: String,
    /// ok, no_results, rate_limited, key_rejected, http_error, parse_error, network, timeout,
    /// tls_error, error, resting (not asked: rate-limited recently), skipped (time budget spent).
    pub outcome: String,
    pub detail: String,
    pub ms: u64,
}

#[derive(Debug, Clone, Serialize)]
pub struct SearchOutcome {
    pub status: Status,
    pub query: String,
    /// The provider whose results these are.
    pub provider: Option<String>,
    pub results: Vec<Hit>,
    pub cached: bool,
    /// From the cache because no provider could answer now.
    pub stale: bool,
    pub fetched_at: Option<i64>,
    pub attempts: Vec<Attempt>,
    pub message: String,
    pub elapsed_ms: u64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum PageStatus {
    Ok,
    Offline,
    Failed,
    /// Not a public http(s) address.
    Refused,
    /// Not text (PDF, image, archive, …).
    Unsupported,
}

#[derive(Debug, Clone, Serialize)]
pub struct PageOutcome {
    pub status: PageStatus,
    pub url: String,
    pub final_url: String,
    pub title: String,
    pub content_type: String,
    pub text: String,
    pub from: usize,
    pub truncated: bool,
    pub next_from: Option<usize>,
    pub total_chars: usize,
    pub cached: bool,
    pub stale: bool,
    pub fetched_at: Option<i64>,
    pub message: String,
    pub elapsed_ms: u64,
}

pub struct Web {
    cfg: Config,
    /// Opened at first use, so building a Web touches no file.
    cache: std::sync::OnceLock<Option<Cache>>,
    /// Per provider: until when it rests, and how many limits in a row it hit.
    resting: Mutex<HashMap<String, (Instant, u32)>>,
}

fn ms(since: Instant) -> u64 {
    since.elapsed().as_millis() as u64
}

/// Case-folded, whitespace-collapsed query plus the limit rounded up to 5 or 10, so trivial
/// variants share an entry.
pub fn cache_key(query: &str, limit: usize) -> String {
    format!("{}|{}", providers::clean(query).to_lowercase(), if limit <= 5 { 5 } else { MAX_RESULTS })
}

/// `2026-10-29 14:02 UTC`.
pub fn utc(ts: i64) -> String {
    let days = ts.div_euclid(86_400);
    let secs = ts.rem_euclid(86_400);
    // Howard Hinnant's civil_from_days.
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = yoe + era * 400 + i64::from(month <= 2);
    format!("{year:04}-{month:02}-{day:02} {:02}:{:02} UTC", secs / 3600, secs % 3600 / 60)
}

impl Web {
    pub fn new(cfg: Config) -> Web {
        Web { cfg, cache: std::sync::OnceLock::new(), resting: Mutex::new(HashMap::new()) }
    }

    fn cache(&self) -> Option<&Cache> {
        self.cache.get_or_init(|| self.cfg.cache_path.as_ref().and_then(|p| Cache::open(p).ok())).as_ref()
    }

    pub fn config(&self) -> &Config {
        &self.cfg
    }

    /// A search, with the results on the site of the project the query names first ([`official_first`]).
    pub fn search(&self, query: &str, limit: usize) -> SearchOutcome {
        let mut out = self.search_in_order(query, limit);
        official_first(&out.query, &mut out.results);
        out
    }

    fn search_in_order(&self, query: &str, limit: usize) -> SearchOutcome {
        let started = Instant::now();
        let query = providers::clean(query);
        let limit = limit.clamp(1, MAX_RESULTS);
        let mut out = SearchOutcome {
            status: Status::Failed,
            query: query.clone(),
            provider: None,
            results: Vec::new(),
            cached: false,
            stale: false,
            fetched_at: None,
            attempts: Vec::new(),
            message: String::new(),
            elapsed_ms: 0,
        };
        if query.is_empty() {
            out.message = "The search query is empty.".into();
            return out;
        }
        let key = cache_key(&query, limit);
        let cached = self.cache().and_then(|c| c.search(&key));
        if let Some(hit) = cached.as_ref().filter(|c| now() - c.fetched_at < self.cfg.search_fresh.as_secs() as i64) {
            out.status = Status::Ok;
            out.provider = Some(hit.provider.clone());
            out.results = hit.results.iter().take(limit).cloned().collect();
            out.cached = true;
            out.fetched_at = Some(hit.fetched_at);
            out.message = format!("From the local cache ({}, {}).", hit.provider, utc(hit.fetched_at));
            out.elapsed_ms = ms(started);
            return out;
        }
        for provider in &self.cfg.providers {
            let name = provider.name().to_string();
            let attempt_started = Instant::now();
            let attempt = |outcome: &str, detail: String| Attempt { provider: name.clone(), outcome: outcome.into(), detail, ms: ms(attempt_started) };
            let resting_until = self.resting.lock().ok().and_then(|r| r.get(&rest_key(provider)).map(|(until, _)| *until));
            if resting_until.is_some_and(|until| until > Instant::now()) {
                out.attempts.push(attempt("resting", "rate-limited recently; not asked again yet".into()));
                continue;
            }
            let left = self.cfg.search_budget.saturating_sub(started.elapsed());
            if left < Duration::from_millis(200) {
                out.attempts.push(attempt("skipped", "the search time budget was spent".into()));
                continue;
            }
            let request = provider.request(&query, MAX_RESULTS);
            match http::send(&request, self.cfg.search_timeout.min(left), self.cfg.max_body, false) {
                Err(e) => {
                    let outcome = match e {
                        http::NetError::Network(_) | http::NetError::NameNotFound(_) => "network",
                        http::NetError::Timeout => "timeout",
                        http::NetError::Tls(_) => "tls_error",
                        http::NetError::Refused(_) | http::NetError::Other(_) => "error",
                    };
                    out.attempts.push(attempt(outcome, e.describe()));
                }
                Ok(response) => match providers::parse(provider.kind, response.status, &response.body) {
                    Ok(hits) if hits.is_empty() => out.attempts.push(attempt("no_results", String::new())),
                    Ok(hits) => {
                        let hits: Vec<Hit> = dedupe(hits).into_iter().take(MAX_RESULTS).collect();
                        out.attempts.push(attempt("ok", format!("{} results", hits.len())));
                        if let Ok(mut r) = self.resting.lock() {
                            r.remove(&rest_key(provider));
                        }
                        if let Some(c) = self.cache() {
                            c.put_search(&key, &query, &name, &hits);
                        }
                        out.status = Status::Ok;
                        out.provider = Some(name.clone());
                        out.results = hits.into_iter().take(limit).collect();
                        out.fetched_at = Some(now());
                        out.message = format!("Answered by {name}.");
                        out.elapsed_ms = ms(started);
                        return out;
                    }
                    Err(fail) => {
                        if matches!(fail, Fail::RateLimited(_)) {
                            if let Ok(mut r) = self.resting.lock() {
                                let strikes = r.get(&rest_key(provider)).map_or(0, |(_, n)| *n);
                                let rest = self.cfg.rest * 2u32.pow(strikes.min(4)).min(20);
                                r.insert(rest_key(provider), (Instant::now() + rest, strikes + 1));
                            }
                        }
                        out.attempts.push(attempt(fail.outcome(), fail.detail()));
                    }
                },
            }
        }
        let asked: Vec<&Attempt> = out.attempts.iter().filter(|a| a.outcome != "resting" && a.outcome != "skipped").collect();
        let offline = !asked.is_empty() && asked.iter().all(|a| a.outcome == "network" || a.outcome == "timeout");
        let why = if offline { OFFLINE.to_string() } else { "No search provider could answer now".to_string() };
        if let Some(hit) = cached {
            out.status = Status::Ok;
            out.provider = Some(hit.provider.clone());
            out.results = hit.results.into_iter().take(limit).collect();
            out.cached = true;
            out.stale = true;
            out.fetched_at = Some(hit.fetched_at);
            out.message = format!(
                "{why} (offline): these results come from the local cache of {} and may be out of date.",
                utc(hit.fetched_at)
            );
        } else if out.attempts.iter().any(|a| a.outcome == "no_results") && !offline {
            out.status = Status::NoResults;
            out.message = "The search found no results. Try other words.".into();
        } else if offline {
            out.status = Status::Offline;
            out.message = format!(
                "{OFFLINE}: the web could not be searched. Answer from what you already know and say that it could not be checked online."
            );
        } else {
            out.status = Status::Failed;
            let tried: Vec<String> = out.attempts.iter().map(|a| format!("{} {}", a.provider, a.outcome)).collect();
            out.message = format!("Every search provider failed ({}). Try again in a few minutes.", tried.join(", "));
        }
        out.elapsed_ms = ms(started);
        out
    }

    pub fn page(&self, url: &str, from: usize, max_chars: usize) -> PageOutcome {
        let started = Instant::now();
        let max_chars = max_chars.clamp(100, MAX_PAGE_CHARS);
        let requested = url.trim().to_string();
        let mut out = PageOutcome {
            status: PageStatus::Failed,
            url: requested.clone(),
            final_url: requested.clone(),
            title: String::new(),
            content_type: String::new(),
            text: String::new(),
            from,
            truncated: false,
            next_from: None,
            total_chars: 0,
            cached: false,
            stale: false,
            fetched_at: None,
            message: String::new(),
            elapsed_ms: 0,
        };
        let finish = |mut out: PageOutcome| {
            out.elapsed_ms = ms(started);
            out
        };
        let parsed = match url::Url::parse(&requested) {
            Ok(u) => u,
            Err(_) => {
                out.status = PageStatus::Refused;
                out.message = format!("{requested:?} is not a web address (http:// or https://).");
                return finish(out);
            }
        };
        if let Err(why) = http::check_public(&parsed, self.cfg.allow_private) {
            out.status = PageStatus::Refused;
            out.message = format!("Not read: {why}.");
            return finish(out);
        }
        let key = parsed.to_string();
        let cached = self.cache().and_then(|c| c.page(&key));
        if let Some(page) = cached.as_ref().filter(|p| now() - p.fetched_at < self.cfg.page_fresh.as_secs() as i64) {
            out.cached = true;
            fill(&mut out, page, from, max_chars);
            out.message = format!("From the local cache ({}).", utc(page.fetched_at));
            return finish(out);
        }
        let stale = |mut out: PageOutcome, why: &str| {
            let page = cached.clone().expect("cached");
            out.cached = true;
            out.stale = true;
            fill(&mut out, &page, from, max_chars);
            out.message = format!("{why} (offline): this text comes from the local cache of {} and may be out of date.", utc(page.fetched_at));
            out
        };
        let mut current = parsed;
        let mut hops = 0;
        let response = loop {
            let left = self.cfg.page_timeout.saturating_sub(started.elapsed());
            let request = http::Request::get(current.as_str())
                .header("Accept", "text/html,application/xhtml+xml,text/plain;q=0.9,application/json;q=0.9,*/*;q=0.5")
                .header("Accept-Language", "en-US,en;q=0.8,it;q=0.6");
            let response = match http::send(&request, left.max(Duration::from_millis(100)), self.cfg.max_body, !self.cfg.allow_private) {
                Ok(r) => r,
                Err(http::NetError::Refused(why)) => {
                    out.status = PageStatus::Refused;
                    out.message = format!("Not read: {why}.");
                    return finish(out);
                }
                Err(e) => {
                    let e = match e {
                        http::NetError::NameNotFound(_) if http::names_resolve(&self.cfg.dns_probe) => {
                            out.message = format!("The site {} does not exist (its name is not found).", current.host_str().unwrap_or(""));
                            return finish(out);
                        }
                        http::NetError::NameNotFound(d) => http::NetError::Network(d),
                        other => other,
                    };
                    let why = match &e {
                        http::NetError::Network(_) => OFFLINE.to_string(),
                        http::NetError::Timeout => format!("The page timed out after {} s", self.cfg.page_timeout.as_secs_f64()),
                        other => format!("The page could not be read: {}", other.describe()),
                    };
                    if cached.is_some() && matches!(e, http::NetError::Network(_) | http::NetError::Timeout) {
                        return finish(stale(out, &why));
                    }
                    out.status = if matches!(e, http::NetError::Network(_)) { PageStatus::Offline } else { PageStatus::Failed };
                    out.message = if out.status == PageStatus::Offline { format!("{OFFLINE}: the page could not be read.") } else { format!("{why}.") };
                    return finish(out);
                }
            };
            let redirect = matches!(response.status, 301 | 302 | 303 | 307 | 308);
            match response.location.as_deref().filter(|_| redirect) {
                None => break response,
                Some(location) => {
                    hops += 1;
                    if hops > MAX_REDIRECTS {
                        out.message = format!("Too many redirects (more than {MAX_REDIRECTS}); the last address was {current}.");
                        return finish(out);
                    }
                    let Ok(next) = current.join(location) else {
                        out.message = format!("The page redirected to an invalid address ({location:?}).");
                        return finish(out);
                    };
                    if let Err(why) = http::check_public(&next, self.cfg.allow_private) {
                        out.status = PageStatus::Refused;
                        out.message = format!("Not read: the page redirected to {next}, and {why}.");
                        return finish(out);
                    }
                    current = next;
                }
            }
        };
        out.final_url = current.to_string();
        let mime = response.content_type.split(';').next().unwrap_or("").trim().to_ascii_lowercase();
        out.content_type = mime.clone();
        if response.status >= 400 {
            out.message = if matches!(response.status, 401 | 403 | 429) {
                format!("The site refused to give this page (HTTP {}): it may not allow automated reading. Use another source.", response.status)
            } else {
                format!("The server answered HTTP {} for {}.", response.status, out.final_url)
            };
            return finish(out);
        }
        let sniffed_html = mime.is_empty() && {
            let head = String::from_utf8_lossy(&response.body[..response.body.len().min(512)]).to_ascii_lowercase();
            head.contains("<html") || head.contains("<!doctype html")
        };
        let is_html = mime == "text/html" || mime == "application/xhtml+xml" || sniffed_html;
        let is_text = mime.starts_with("text/")
            || mime.ends_with("+json")
            || mime.ends_with("+xml")
            || ["application/json", "application/xml", "application/javascript", "application/x-yaml", "application/yaml", "application/toml"]
                .contains(&mime.as_str());
        let (title, text) = if is_html {
            let extracted = extract::html(&extract::decode(&response.body, &response.content_type, true));
            (extracted.title, extracted.text)
        } else if is_text {
            (String::new(), extract::plain(&extract::decode(&response.body, &response.content_type, false)))
        } else {
            out.status = PageStatus::Unsupported;
            let kind = if mime.is_empty() { "unknown content".to_string() } else { mime.clone() };
            out.message = format!(
                "{} is {kind} ({} bytes{}), not text: it cannot be read here.",
                out.final_url,
                response.body.len(),
                if response.cut { " or more" } else { "" }
            );
            return finish(out);
        };
        let page = CachedPage { final_url: out.final_url.clone(), content_type: mime, title, text, fetched_at: now() };
        if let Some(c) = self.cache() {
            c.put_page(&key, &page);
        }
        fill(&mut out, &page, from, max_chars);
        if response.cut {
            out.message = format!("The page is larger than {} MB; only its beginning was read.", self.cfg.max_body / (1024 * 1024));
        }
        finish(out)
    }
}

fn rest_key(provider: &Provider) -> String {
    format!("{}|{}", provider.name(), provider.base())
}

fn dedupe(hits: Vec<Hit>) -> Vec<Hit> {
    let mut seen = std::collections::HashSet::new();
    hits.into_iter().filter(|h| seen.insert(h.url.trim_end_matches('/').to_string())).collect()
}

/// One part of the page text: `max_chars` characters from `from`, cut at a line or word end.
fn fill(out: &mut PageOutcome, page: &CachedPage, from: usize, max_chars: usize) {
    out.status = PageStatus::Ok;
    out.final_url = page.final_url.clone();
    out.title = page.title.clone();
    out.content_type = page.content_type.clone();
    out.fetched_at = Some(page.fetched_at);
    let chars: Vec<char> = page.text.chars().collect();
    out.total_chars = chars.len();
    let start = from.min(chars.len());
    let mut end = (start + max_chars).min(chars.len());
    if end < chars.len() {
        let floor = start + max_chars / 2;
        if let Some(cut) = (floor..end).rev().find(|&i| chars[i] == '\n').or_else(|| (floor..end).rev().find(|&i| chars[i] == ' ')) {
            end = cut + 1;
        }
    }
    out.from = start;
    out.text = chars[start..end].iter().collect::<String>().trim_end().to_string();
    out.truncated = end < chars.len();
    out.next_from = out.truncated.then_some(end);
}

/// The search as the model reads it: provider, then numbered results with their URLs.
/// Suffixes a project's domain adds to its name: nodejs.org, golang.org, rust-lang.org.
const PROJECT_SUFFIXES: [&str; 5] = ["", "js", "lang", "-lang", "project"];

/// Whether `url` is on the site of a project the query names: the domain's name (the label before
/// the top-level domain) is a word of the query, or that word plus a usual suffix ("node" →
/// nodejs.org). Words shorter than four letters count only when they are the whole name.
pub fn official(query: &str, url: &str) -> bool {
    let Ok(parsed) = url::Url::parse(url) else { return false };
    let Some(host) = parsed.host_str() else { return false };
    let labels: Vec<&str> = host.split('.').collect();
    // Generic top-level domains only: there the label before it is the registered name (no
    // country second levels like co.uk), and a name under an unusual TLD proves less.
    if labels.len() < 2 || !OFFICIAL_TLDS.contains(&labels[labels.len() - 1].to_lowercase().as_str()) {
        return false;
    }
    let name = labels[labels.len() - 2].to_lowercase();
    let words: Vec<String> = query
        .split(|c: char| !(c.is_alphanumeric() || c == '-'))
        .map(|w| w.trim_matches('-').to_lowercase())
        .filter(|w| w.chars().count() >= 2 && w.chars().any(char::is_alphabetic))
        .collect();
    words.iter().any(|w| {
        PROJECT_SUFFIXES.iter().any(|suffix| {
            let candidate = format!("{w}{suffix}");
            candidate == name && (w.chars().count() >= 4 || suffix.is_empty() || candidate.chars().count() >= 4)
        })
    }) && !GENERIC_NAMES.contains(&name.as_str())
}

/// How a job's results mark the project's own site.
pub const OFFICIAL_SITE: &str = "(official site)";

/// `text` without any form of `marker` (any case), removed until none is left, so a page cannot
/// write the label a result gets ("(official (official site)site)" leaves nothing either).
pub fn unmark(text: &str, marker: &str) -> String {
    let needle: Vec<char> = marker.to_lowercase().chars().collect();
    let mut chars: Vec<char> = text.chars().collect();
    loop {
        let lower: Vec<char> = chars.iter().map(|c| c.to_lowercase().next().unwrap_or(*c)).collect();
        let Some(at) = lower.windows(needle.len()).position(|w| w == needle.as_slice()) else { break };
        chars.drain(at..at + needle.len());
    }
    chars.into_iter().collect()
}

const OFFICIAL_TLDS: [&str; 6] = ["org", "io", "dev", "com", "net", "rs"];

/// Domain names that are ordinary words, not projects (a query word matching them proves nothing).
const GENERIC_NAMES: [&str; 12] = ["release", "news", "blog", "docs", "download", "version", "date", "wiki", "forum", "help", "support", "example"];

/// Moves the official results ([`official`]) to the front, keeping both groups in their order.
pub fn official_first(query: &str, results: &mut Vec<Hit>) {
    let (mut first, rest): (Vec<Hit>, Vec<Hit>) = results.drain(..).partition(|h| official(query, &h.url));
    first.extend(rest);
    *results = first;
}

pub fn render_search(out: &SearchOutcome) -> String {
    let mut text = format!("Web search: {:?}\n", out.query);
    match out.status {
        Status::Ok => {
            let provider = out.provider.as_deref().unwrap_or("?");
            if out.stale {
                text.push_str(&format!("{} [provider: {provider}]\n", out.message));
            } else if out.cached {
                text.push_str(&format!("Answered by {provider} (local cache of {}).\n", utc(out.fetched_at.unwrap_or(0))));
            } else {
                text.push_str(&format!("Answered by {provider} in {:.1} s.\n", out.elapsed_ms as f64 / 1000.0));
            }
            for (i, hit) in out.results.iter().enumerate() {
                let mark = if official(&out.query, &hit.url) { format!(" {OFFICIAL_SITE}") } else { String::new() };
                // A page cannot mark itself: the label is removed from what the page wrote.
                let (title, snippet) = (unmark(&hit.title, OFFICIAL_SITE), unmark(&hit.snippet, OFFICIAL_SITE));
                text.push_str(&format!("\n{}. {title}\n   {}{mark}\n", i + 1, hit.url));
                if !snippet.is_empty() {
                    text.push_str(&format!("   {snippet}\n"));
                }
            }
            text.push_str("\nSnippets can be incomplete: read a page before relying on it. Prefer the official site; check dates and versions against it. Cite the URL of every source you use.");
        }
        _ => text.push_str(&out.message),
    }
    text
}

/// The page as the model reads it: title, source, the part shown, then the text.
pub fn render_page(out: &PageOutcome) -> String {
    if out.status != PageStatus::Ok {
        return format!("Page: {}\n{}", out.url, out.message);
    }
    let mut text = String::new();
    if !out.title.is_empty() {
        text.push_str(&format!("Page: {}\n", out.title));
    }
    text.push_str(&format!("Source: {}\n", out.final_url));
    if out.final_url != out.url {
        text.push_str(&format!("(redirected from {})\n", out.url));
    }
    if out.stale {
        text.push_str(&format!("{}\n", out.message));
    }
    let end = out.from + out.text.chars().count();
    if out.truncated || out.from > 0 {
        text.push_str(&format!("Characters {}–{} of {}.", out.from, end, out.total_chars));
        if let Some(next) = out.next_from {
            text.push_str(&format!(" To read on, call again with from={next}."));
        }
        text.push('\n');
    }
    text.push_str("---\n");
    text.push_str(&out.text);
    text
}

//! Which providers answer, in which order, from the environment and the person's settings file.
//!
//! `~/Library/Application Support/Earendel/web-search.json` (or `EARENDEL_WEB_SETTINGS`), written
//! by the person, never by Earendel:
//!
//! ```json
//! {"searxng_url": "http://127.0.0.1:8888", "keys": {"brave": "…", "tavily": "…"},
//!  "providers": ["searxng", "duckduckgo"]}
//! ```
//!
//! `providers`, optional, picks and orders the available providers by name; names that are not
//! available (no key, no URL) are ignored, and an empty pick keeps the default order.
//!
//! The same values may come from the environment: `EARENDEL_SEARXNG_URL` (or `SEARXNG_URL`),
//! `BRAVE_SEARCH_API_KEY`, `TAVILY_API_KEY`. Order: keyed providers, SearXNG, then the keyless
//! DuckDuckGo endpoints, which are always there.

use crate::providers::{Kind, Provider};
use serde_json::Value;
use std::path::PathBuf;

fn support_dir() -> PathBuf {
    let home = std::env::var("HOME").unwrap_or_else(|_| "/".into());
    PathBuf::from(home).join("Library/Application Support/Earendel")
}

pub fn settings_path() -> PathBuf {
    std::env::var("EARENDEL_WEB_SETTINGS").map(PathBuf::from).unwrap_or_else(|_| support_dir().join("web-search.json"))
}

/// `None` turns the cache off (`EARENDEL_WEB_CACHE=off`).
pub fn cache_path() -> Option<PathBuf> {
    match std::env::var("EARENDEL_WEB_CACHE") {
        Ok(v) if v == "off" => None,
        Ok(v) if !v.trim().is_empty() => Some(PathBuf::from(v)),
        _ => Some(support_dir().join("web-cache.sqlite3")),
    }
}

pub fn read_settings() -> Option<Value> {
    let text = std::fs::read_to_string(settings_path()).ok()?;
    serde_json::from_str(&text).ok()
}

fn present(value: Option<String>) -> Option<String> {
    value.map(|v| v.trim().to_string()).filter(|v| !v.is_empty())
}

pub fn providers_from(env: &dyn Fn(&str) -> Option<String>, settings: Option<&Value>) -> Vec<Provider> {
    let setting = |path: &[&str]| -> Option<String> {
        let mut node = settings?;
        for key in path {
            node = node.get(key)?;
        }
        node.as_str().map(str::to_string)
    };
    let key = |name: &str, vars: &[&str]| present(setting(&["keys", name])).or_else(|| vars.iter().find_map(|v| present(env(v))));
    let mut list = Vec::new();
    if let Some(k) = key("brave", &["BRAVE_SEARCH_API_KEY", "EARENDEL_BRAVE_API_KEY"]) {
        list.push(Provider::new(Kind::Brave).with_key(&k));
    }
    if let Some(k) = key("tavily", &["TAVILY_API_KEY", "EARENDEL_TAVILY_API_KEY"]) {
        list.push(Provider::new(Kind::Tavily).with_key(&k));
    }
    let searxng = present(setting(&["searxng_url"])).or_else(|| present(env("EARENDEL_SEARXNG_URL"))).or_else(|| present(env("SEARXNG_URL")));
    if let Some(url) = searxng {
        list.push(Provider::searxng(&url));
    }
    list.push(Provider::new(Kind::DuckDuckGo));
    list.push(Provider::new(Kind::DuckDuckGoLite));
    let pick: Vec<String> = settings
        .and_then(|s| s.get("providers"))
        .and_then(Value::as_array)
        .map(|names| names.iter().filter_map(Value::as_str).map(|n| n.trim().to_ascii_lowercase()).collect())
        .unwrap_or_default();
    let picked: Vec<Provider> = pick.iter().filter_map(|n| list.iter().find(|p| p.name() == n).cloned()).collect();
    if picked.is_empty() {
        list
    } else {
        picked
    }
}

/// The providers for this Mac, now.
pub fn providers() -> Vec<Provider> {
    let settings = read_settings();
    providers_from(&|k| std::env::var(k).ok(), settings.as_ref())
}

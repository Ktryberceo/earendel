//! Web search and page reading against recorded responses (tests/fixtures/README.md).

mod support;

use earendel_web::providers::{self, Fail, Hit, Kind, Provider};
use earendel_web::{config, render_page, render_search, Config, PageStatus, Status, Web};
use serde_json::json;
use std::time::Duration;
use support::{closed_base, fixture, start, Route};

fn cache_file(name: &str) -> std::path::PathBuf {
    let dir = std::env::temp_dir().join(format!("earendel-web-test-{}-{name}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    dir.join("web-cache.sqlite3")
}

fn web(providers: Vec<Provider>) -> Web {
    let mut cfg = Config::new(providers);
    cfg.allow_private = true;
    Web::new(cfg)
}

fn web_cached(providers: Vec<Provider>, name: &str) -> Web {
    let mut cfg = Config::new(providers);
    cfg.allow_private = true;
    cfg.cache_path = Some(cache_file(name));
    Web::new(cfg)
}

// Parsers ------------------------------------------------------------------

#[test]
fn duckduckgo_html_results_parse() {
    let hits = providers::parse(Kind::DuckDuckGo, 200, &fixture("ddg_html_serde_json.html")).unwrap();
    assert_eq!(hits.len(), 10);
    assert_eq!(hits[0].url, "https://github.com/serde-rs/json/releases");
    assert_eq!(hits[0].title, "Releases: serde-rs/json - GitHub");
    assert!(hits[0].snippet.starts_with("Strongly typed JSON library for Rust."));
    assert!(hits.iter().all(|h| h.url.starts_with("http")));
}

#[test]
fn duckduckgo_redirect_links_are_unwrapped() {
    let page = r#"<div class="result results_links"><a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fa%3Fb%3D1&amp;rut=x">T</a><a class="result__snippet">S</a></div>"#;
    let hits = providers::parse(Kind::DuckDuckGo, 200, page.as_bytes()).unwrap();
    assert_eq!(hits[0].url, "https://example.org/a?b=1");
}

#[test]
fn duckduckgo_ads_are_skipped() {
    let page = r#"<div class="result result--ad"><a class="result__a" href="https://ads.example/">Ad</a></div>
                  <div class="result"><a class="result__a" href="https://real.example/">Real</a></div>"#;
    let hits = providers::parse(Kind::DuckDuckGo, 200, page.as_bytes()).unwrap();
    assert_eq!(hits.len(), 1);
    assert_eq!(hits[0].url, "https://real.example/");
}

#[test]
fn duckduckgo_lite_results_parse() {
    let hits = providers::parse(Kind::DuckDuckGoLite, 200, &fixture("ddg_lite_serde_json.html")).unwrap();
    assert_eq!(hits.len(), 10);
    assert_eq!(hits[0].url, "https://github.com/serde-rs/json/releases");
    assert!(hits[0].snippet.starts_with("Strongly typed JSON library for Rust."));
    assert_eq!(hits[1].url, "https://docs.rs/serde_json/latest/serde_json/");
}

#[test]
fn searxng_results_parse() {
    let hits = providers::parse(Kind::Searxng, 200, &fixture("searxng_serde_json.json")).unwrap();
    assert!(!hits.is_empty());
    assert_eq!(hits[0].url, "https://github.com/serde-rs/json/releases");
    assert!(hits.iter().all(|h| !h.title.is_empty() && h.url.starts_with("http")));
}

#[test]
fn brave_and_tavily_results_parse() {
    let brave = providers::parse(Kind::Brave, 200, &fixture("brave.json")).unwrap();
    assert_eq!(brave[0].url, "https://crates.io/crates/serde_json");
    assert_eq!(brave[0].snippet, "A JSON serialization file format");
    let tavily = providers::parse(Kind::Tavily, 200, &fixture("tavily.json")).unwrap();
    assert_eq!(tavily[0].url, "https://docs.rs/serde_json/latest/serde_json/");
}

#[test]
fn rate_limits_and_captchas_are_recognized() {
    assert!(matches!(providers::parse(Kind::DuckDuckGo, 429, b"slow down"), Err(Fail::RateLimited(_))));
    // DuckDuckGo answers 202 with an "anomaly" page when it throttles.
    let anomaly = br#"<html><body><div class="anomaly-modal__title">Unfortunately, bots use DuckDuckGo too.</div></body></html>"#;
    assert!(matches!(providers::parse(Kind::DuckDuckGo, 202, anomaly), Err(Fail::RateLimited(_))));
    assert!(matches!(providers::parse(Kind::DuckDuckGoLite, 200, anomaly), Err(Fail::RateLimited(_))));
    assert!(matches!(providers::parse(Kind::DuckDuckGo, 200, &fixture("captcha_page.html")), Err(Fail::RateLimited(_))));
    assert!(matches!(providers::parse(Kind::Brave, 401, b"{}"), Err(Fail::KeyRejected(_))));
    assert!(matches!(providers::parse(Kind::Searxng, 500, b"oops"), Err(Fail::Http(500))));
    assert!(matches!(providers::parse(Kind::Searxng, 200, b"not json"), Err(Fail::Parse(_))));
}

#[test]
fn empty_result_pages_are_no_results_not_errors() {
    let page = br#"<html><body><div class="no-results">No results.</div></body></html>"#;
    assert_eq!(providers::parse(Kind::DuckDuckGo, 200, page).unwrap().len(), 0);
}

// Configuration --------------------------------------------------------------

#[test]
fn keyless_duckduckgo_is_the_default() {
    let names: Vec<_> = config::providers_from(&|_| None, None).iter().map(|p| p.name()).collect();
    assert_eq!(names, ["duckduckgo", "duckduckgo-lite"]);
}

#[test]
fn searxng_and_keys_come_first_only_when_configured() {
    let env = |k: &str| match k {
        "EARENDEL_SEARXNG_URL" => Some("http://127.0.0.1:8888/".to_string()),
        "BRAVE_SEARCH_API_KEY" => Some("user-key".to_string()),
        _ => None,
    };
    let list = config::providers_from(&env, None);
    let names: Vec<_> = list.iter().map(|p| p.name()).collect();
    assert_eq!(names, ["brave", "searxng", "duckduckgo", "duckduckgo-lite"]);
    assert_eq!(list[1].base(), "http://127.0.0.1:8888");
    let settings = json!({"searxng_url": "http://searx.local", "keys": {"tavily": "t-key"}});
    let names: Vec<_> = config::providers_from(&|_| None, Some(&settings)).iter().map(|p| p.name()).collect();
    assert_eq!(names, ["tavily", "searxng", "duckduckgo", "duckduckgo-lite"]);
    let blank = json!({"keys": {"brave": "  "}, "searxng_url": ""});
    let names: Vec<_> = config::providers_from(&|_| None, Some(&blank)).iter().map(|p| p.name()).collect();
    assert_eq!(names, ["duckduckgo", "duckduckgo-lite"]);
}

#[test]
fn the_person_can_pick_and_order_providers() {
    let settings = json!({"searxng_url": "http://searx.local", "providers": ["duckduckgo-lite", "searxng", "brave"]});
    let names: Vec<_> = config::providers_from(&|_| None, Some(&settings)).iter().map(|p| p.name()).collect();
    assert_eq!(names, ["duckduckgo-lite", "searxng"]);
    let nothing = json!({"providers": ["brave"]});
    assert_eq!(config::providers_from(&|_| None, Some(&nothing)).len(), 2);
}

#[test]
fn keys_never_appear_in_results() {
    let server = start(vec![("/res/v1/web/search", Route::json(fixture("brave.json")))]);
    let w = web(vec![Provider::new(Kind::Brave).at(&server.base).with_key("secret-user-key")]);
    let out = w.search("serde_json latest version", 5);
    assert_eq!(out.status, Status::Ok);
    let shown = serde_json::to_string(&out).unwrap() + &render_search(&out);
    assert!(!shown.contains("secret-user-key"));
}

// Cascade and fallback ---------------------------------------------------------

#[test]
fn first_provider_answers_and_is_named() {
    let server = start(vec![("/html/", Route::html(fixture("ddg_html_serde_json.html")))]);
    let w = web(vec![Provider::new(Kind::DuckDuckGo).at(&server.base)]);
    let out = w.search("serde_json latest version", 5);
    assert_eq!(out.status, Status::Ok);
    assert_eq!(out.provider.as_deref(), Some("duckduckgo"));
    assert_eq!(out.results.len(), 5);
    assert!(server.hits()[0].starts_with("POST /html/ q=serde_json+latest+version"));
    let text = render_search(&out);
    assert!(text.contains("duckduckgo"));
    assert!(text.contains("https://github.com/serde-rs/json/releases"));
}

#[test]
fn rate_limited_provider_falls_back_to_the_next() {
    let server = start(vec![
        ("/html/", Route::new(429, "text/html", "too many")),
        ("/lite/", Route::html(fixture("ddg_lite_serde_json.html"))),
    ]);
    let w = web(vec![Provider::new(Kind::DuckDuckGo).at(&server.base), Provider::new(Kind::DuckDuckGoLite).at(&server.base)]);
    let out = w.search("serde_json latest version", 5);
    assert_eq!(out.status, Status::Ok);
    assert_eq!(out.provider.as_deref(), Some("duckduckgo-lite"));
    let outcomes: Vec<_> = out.attempts.iter().map(|a| (a.provider.as_str(), a.outcome.as_str())).collect();
    assert_eq!(outcomes, [("duckduckgo", "rate_limited"), ("duckduckgo-lite", "ok")]);
}

#[test]
fn every_kind_of_failure_falls_back() {
    let server = start(vec![
        ("/search", Route::new(500, "text/plain", "boom")),
        ("/res/v1/web/search", Route::new(401, "application/json", "{}")),
        ("/html/", Route::html(fixture("captcha_page.html"))),
        ("/lite/", Route::html(fixture("ddg_lite_serde_json.html"))),
    ]);
    let w = web(vec![
        Provider::new(Kind::Brave).at(&server.base).with_key("k"),
        Provider::searxng(&server.base),
        Provider::new(Kind::DuckDuckGo).at(&server.base),
        Provider::new(Kind::DuckDuckGoLite).at(&server.base),
    ]);
    let out = w.search("serde_json latest version", 3);
    assert_eq!(out.provider.as_deref(), Some("duckduckgo-lite"));
    let outcomes: Vec<_> = out.attempts.iter().map(|a| a.outcome.as_str()).collect();
    assert_eq!(outcomes, ["key_rejected", "http_error", "rate_limited", "ok"]);
    assert_eq!(out.results.len(), 3);
}

#[test]
fn a_slow_provider_times_out_and_the_next_answers() {
    let server = start(vec![
        ("/search", Route::json(fixture("searxng_serde_json.json")).delayed(3000)),
        ("/html/", Route::html(fixture("ddg_html_serde_json.html"))),
    ]);
    let mut cfg = Config::new(vec![Provider::searxng(&server.base), Provider::new(Kind::DuckDuckGo).at(&server.base)]);
    cfg.allow_private = true;
    cfg.search_timeout = Duration::from_millis(500);
    let started = std::time::Instant::now();
    let out = Web::new(cfg).search("serde_json latest version", 5);
    assert!(started.elapsed() < Duration::from_millis(2500), "{:?}", started.elapsed());
    assert_eq!(out.provider.as_deref(), Some("duckduckgo"));
    assert_eq!(out.attempts[0].outcome, "timeout");
}

#[test]
fn a_rate_limited_provider_rests_before_it_is_asked_again() {
    let server = start(vec![
        ("/html/", Route::new(429, "text/html", "too many")),
        ("/lite/", Route::html(fixture("ddg_lite_serde_json.html"))),
    ]);
    let w = web(vec![Provider::new(Kind::DuckDuckGo).at(&server.base), Provider::new(Kind::DuckDuckGoLite).at(&server.base)]);
    w.search("first query", 5);
    let out = w.search("second query", 5);
    assert_eq!(out.provider.as_deref(), Some("duckduckgo-lite"));
    assert_eq!(out.attempts[0].outcome, "resting");
    assert_eq!(server.count("/html/"), 1);
}

#[test]
fn no_results_everywhere_is_reported_as_such() {
    let empty = "<html><body>No results</body></html>";
    let server = start(vec![("/html/", Route::html(empty)), ("/lite/", Route::html(empty))]);
    let w = web(vec![Provider::new(Kind::DuckDuckGo).at(&server.base), Provider::new(Kind::DuckDuckGoLite).at(&server.base)]);
    let out = w.search("zzqqxx nothing", 5);
    assert_eq!(out.status, Status::NoResults);
    assert!(out.results.is_empty());
}

#[test]
fn an_empty_query_is_refused_without_a_request() {
    let server = start(vec![]);
    let w = web(vec![Provider::new(Kind::DuckDuckGo).at(&server.base)]);
    assert_eq!(w.search("   ", 5).status, Status::Failed);
    assert!(server.hits().is_empty());
}

// Cache and offline -------------------------------------------------------------

#[test]
fn a_repeated_search_is_served_from_the_cache() {
    let server = start(vec![("/html/", Route::html(fixture("ddg_html_serde_json.html")))]);
    let w = web_cached(vec![Provider::new(Kind::DuckDuckGo).at(&server.base)], "repeat");
    let first = w.search("serde_json latest version", 5);
    assert!(!first.cached);
    let again = w.search("  Serde_JSON   latest VERSION ", 5);
    assert_eq!(again.status, Status::Ok);
    assert!(again.cached && !again.stale);
    assert_eq!(again.provider.as_deref(), Some("duckduckgo"));
    assert_eq!(again.results, first.results);
    assert_eq!(server.count("/html/"), 1);
}

#[test]
fn without_network_the_answer_says_so() {
    let dead = closed_base();
    let w = web(vec![Provider::new(Kind::DuckDuckGo).at(&dead), Provider::new(Kind::DuckDuckGoLite).at(&dead)]);
    let out = w.search("rust latest version", 5);
    assert_eq!(out.status, Status::Offline);
    assert!(out.results.is_empty());
    assert!(out.message.contains("No internet connection"), "{}", out.message);
    assert!(render_search(&out).contains("No internet connection"));
    assert!(out.attempts.iter().all(|a| a.outcome == "network"));
}

#[test]
fn without_network_cached_results_are_given_with_their_date() {
    let path = cache_file("offline-stale");
    let server = start(vec![("/html/", Route::html(fixture("ddg_html_serde_json.html")))]);
    let mut cfg = Config::new(vec![Provider::new(Kind::DuckDuckGo).at(&server.base)]);
    cfg.allow_private = true;
    cfg.cache_path = Some(path.clone());
    Web::new(cfg).search("serde_json latest version", 5);

    let mut cfg = Config::new(vec![Provider::new(Kind::DuckDuckGo).at(&closed_base())]);
    cfg.allow_private = true;
    cfg.cache_path = Some(path);
    cfg.search_fresh = Duration::from_secs(0);
    let out = Web::new(cfg).search("serde_json latest version", 5);
    assert_eq!(out.status, Status::Ok);
    assert!(out.cached && out.stale);
    // serde.rs, the project's own site, comes first (official_first); the cached order is kept after it.
    assert_eq!(out.results[0].url, "https://serde.rs/");
    assert!(out.results.iter().any(|h| h.url == "https://github.com/serde-rs/json/releases"));
    assert!(render_search(&out).contains("offline"));
}

// Pages -------------------------------------------------------------------------

#[test]
fn a_page_becomes_readable_text_with_its_source() {
    let server = start(vec![("/article", Route::html(fixture("page_rust_blog.html")))]);
    let w = web(vec![]);
    let url = format!("{}/article", server.base);
    let page = w.page(&url, 0, 4000);
    assert_eq!(page.status, PageStatus::Ok, "{}", page.message);
    assert_eq!(page.final_url, url);
    assert!(page.title.contains("Rust Programming Language Blog"), "{}", page.title);
    assert!(!page.text.contains("<div"));
    assert!(!page.text.contains("function("), "scripts leaked");
    assert!(page.text.chars().count() <= 4000);
    assert!(render_page(&page).contains(&url));
}

#[test]
fn article_text_keeps_headings_and_paragraphs() {
    let server = start(vec![("/moby", Route::html(fixture("article_httpbin.html")))]);
    let page = web(vec![]).page(&format!("{}/moby", server.base), 0, 20_000);
    assert!(page.text.starts_with("# Herman Melville - Moby-Dick"), "{}", &page.text[..80]);
    assert!(page.text.contains("Perth, the begrimed, blistered old blacksmith"));
    assert!(!page.text.contains("  "), "whitespace not collapsed");
}

#[test]
fn boilerplate_and_scripts_are_dropped() {
    let html = r#"<html><head><title>T</title><style>.x{}</style></head><body>
        <nav>Home | About</nav><header>Site header</header>
        <main><h2>Install</h2><p>Run <code>cargo add serde_json</code> now.</p>
        <ul><li>one</li><li>two</li></ul><pre>fn main() {
    println!("hi");
}</pre><script>var secret = 1;</script></main>
        <footer>Copyright</footer></body></html>"#;
    let server = start(vec![("/p", Route::html(html))]);
    let page = web(vec![]).page(&format!("{}/p", server.base), 0, 5000);
    assert_eq!(page.title, "T");
    assert!(page.text.contains("## Install"));
    assert!(page.text.contains("Run `cargo add serde_json` now."));
    assert!(page.text.contains("- one\n- two"));
    assert!(page.text.contains("```\nfn main() {\n    println!(\"hi\");\n}\n```"), "{}", page.text);
    for gone in ["Home | About", "Site header", "Copyright", "secret", ".x{}"] {
        assert!(!page.text.contains(gone), "{gone} leaked: {}", page.text);
    }
}

#[test]
fn redirects_are_followed_to_the_final_url() {
    let server = start(vec![
        ("/old", Route::redirect(301, "/moved")),
        ("/moved", Route::redirect(302, "/moby")),
        ("/moby", Route::html(fixture("article_httpbin.html"))),
    ]);
    let page = web(vec![]).page(&format!("{}/old", server.base), 0, 1000);
    assert_eq!(page.status, PageStatus::Ok);
    assert_eq!(page.url, format!("{}/old", server.base));
    assert_eq!(page.final_url, format!("{}/moby", server.base));
}

#[test]
fn a_redirect_loop_stops() {
    let server = start(vec![("/a", Route::redirect(302, "/b")), ("/b", Route::redirect(302, "/a"))]);
    let page = web(vec![]).page(&format!("{}/a", server.base), 0, 1000);
    assert_eq!(page.status, PageStatus::Failed);
    assert!(page.message.contains("redirect"), "{}", page.message);
    assert!(server.hits().len() <= 6);
}

#[test]
fn a_slow_page_times_out() {
    let server = start(vec![("/slow", Route::html("<p>late</p>").delayed(3000))]);
    let mut cfg = Config::new(vec![]);
    cfg.allow_private = true;
    cfg.page_timeout = Duration::from_millis(500);
    let started = std::time::Instant::now();
    let page = Web::new(cfg).page(&format!("{}/slow", server.base), 0, 1000);
    assert!(started.elapsed() < Duration::from_millis(2500));
    assert_eq!(page.status, PageStatus::Failed);
    assert!(page.message.contains("timed out"), "{}", page.message);
}

#[test]
fn a_page_whose_body_arrives_too_slowly_times_out() {
    // Headers at once, then the body stalls: the deadline covers the body too.
    use std::io::Write;
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    std::thread::spawn(move || {
        if let Ok((mut s, _)) = listener.accept() {
            let mut buf = [0u8; 4096];
            let _ = std::io::Read::read(&mut s, &mut buf);
            let _ = s.write_all(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 100000\r\n\r\n<p>start");
            std::thread::sleep(Duration::from_secs(3));
        }
    });
    let mut cfg = Config::new(vec![]);
    cfg.allow_private = true;
    cfg.page_timeout = Duration::from_millis(600);
    let page = Web::new(cfg).page(&format!("{base}/stall"), 0, 1000);
    assert_eq!(page.status, PageStatus::Failed);
    assert!(page.message.contains("timed out"), "{}", page.message);
}

#[test]
fn sites_that_refuse_automated_reading_are_named_as_such() {
    let server = start(vec![("/q", Route::new(403, "text/html", "<html>blocked</html>"))]);
    let page = web(vec![]).page(&format!("{}/q", server.base), 0, 1000);
    assert_eq!(page.status, PageStatus::Failed);
    assert!(page.message.contains("HTTP 403") && page.message.contains("another source"), "{}", page.message);
}

#[test]
fn http_errors_are_reported_with_their_status() {
    let server = start(vec![]);
    let page = web(vec![]).page(&format!("{}/missing", server.base), 0, 1000);
    assert_eq!(page.status, PageStatus::Failed);
    assert!(page.message.contains("404"));
}

#[test]
fn plain_text_and_json_are_returned_as_text() {
    let server = start(vec![
        ("/notes.txt", Route::new(200, "text/plain; charset=utf-8", "line one\nline two\n")),
        ("/data.json", Route::json(r#"{"version": "1.0.154"}"#)),
    ]);
    let w = web(vec![]);
    let text = w.page(&format!("{}/notes.txt", server.base), 0, 1000);
    assert_eq!(text.status, PageStatus::Ok);
    assert_eq!(text.text, "line one\nline two");
    let data = w.page(&format!("{}/data.json", server.base), 0, 1000);
    assert!(data.text.contains("\"version\": \"1.0.154\""));
    assert_eq!(data.content_type, "application/json");
}

#[test]
fn binary_content_is_described_not_dumped() {
    let server = start(vec![
        ("/sheet.pdf", Route::new(200, "application/pdf", b"%PDF-1.7 binary".to_vec())),
        ("/pic.png", Route::new(200, "image/png", vec![0x89, b'P', b'N', b'G'])),
    ]);
    let w = web(vec![]);
    let pdf = w.page(&format!("{}/sheet.pdf", server.base), 0, 1000);
    assert_eq!(pdf.status, PageStatus::Unsupported);
    assert!(pdf.message.contains("application/pdf"));
    assert!(pdf.text.is_empty());
    assert_eq!(w.page(&format!("{}/pic.png", server.base), 0, 1000).status, PageStatus::Unsupported);
}

#[test]
fn long_pages_are_bounded_and_can_be_continued() {
    let body: String = (0..400).map(|i| format!("<p>Paragraph number {i} with some words.</p>")).collect();
    let server = start(vec![("/long", Route::html(format!("<html><body>{body}</body></html>")))]);
    let w = web(vec![]);
    let url = format!("{}/long", server.base);
    let first = w.page(&url, 0, 1000);
    assert!(first.truncated);
    assert!(first.text.chars().count() <= 1000);
    let next = first.next_from.expect("continuation");
    let second = w.page(&url, next, 1000);
    assert!(second.text.contains("Paragraph number"));
    assert_ne!(first.text, second.text);
    assert!(render_page(&first).contains(&format!("from={next}")));
}

#[test]
fn legacy_charsets_are_decoded() {
    let mut body = b"<html><head><meta charset=\"iso-8859-1\"><title>Caf".to_vec();
    body.push(0xE9);
    body.extend_from_slice(b"</title></head><body><p>Perch");
    body.push(0xE9);
    body.extend_from_slice(b"</p></body></html>");
    let server = start(vec![("/latin", Route::new(200, "text/html", body))]);
    let page = web(vec![]).page(&format!("{}/latin", server.base), 0, 1000);
    assert_eq!(page.title, "Café");
    assert!(page.text.contains("Perché"));
}

#[test]
fn private_and_local_addresses_are_refused() {
    let server = start(vec![("/moby", Route::html(fixture("article_httpbin.html")))]);
    let w = Web::new(Config::new(vec![]));
    for url in [
        format!("{}/moby", server.base),
        "http://localhost:11434/api/tags".to_string(),
        "http://10.0.0.1/".to_string(),
        "http://[::1]:47321/".to_string(),
        "http://169.254.169.254/latest/meta-data".to_string(),
        "http://[::ffff:127.0.0.1]:47321/".to_string(),
        "http://[64:ff9b::a00:1]/".to_string(),
        "http://[2002:a00:1::]/".to_string(),
        "http://[fec0::1]/".to_string(),
        "http://[fd00::1]/".to_string(),
        "file:///etc/passwd".to_string(),
        "ftp://example.org/x".to_string(),
        "not a url".to_string(),
    ] {
        let page = w.page(&url, 0, 100);
        assert_eq!(page.status, PageStatus::Refused, "{url}: {}", page.message);
    }
    assert!(server.hits().is_empty());
}

#[test]
fn the_address_checked_is_the_address_connected_to() {
    // A name that is not "localhost" but resolves to this Mac: the request itself refuses it.
    let server = start(vec![("/moby", Route::html(fixture("article_httpbin.html")))]);
    let port = server.base.rsplit(':').next().unwrap();
    let request = earendel_web::http::Request::get(format!("http://localhost:{port}/moby"));
    let refused = earendel_web::http::send(&request, Duration::from_secs(2), 1000, true);
    assert!(matches!(refused, Err(earendel_web::http::NetError::Refused(_))), "{refused:?}");
    assert!(server.hits().is_empty());
    assert_eq!(earendel_web::http::send(&request, Duration::from_secs(2), 1000, false).unwrap().status, 200);
}

#[test]
fn public_addresses_pass_the_policy() {
    use earendel_web::http::is_private;
    for public in ["93.184.215.14", "2606:4700::6810:84e5", "::ffff:93.184.215.14", "2002:5db8:d70e::"] {
        assert!(!is_private(public.parse().unwrap()), "{public}");
    }
}

#[test]
fn a_cached_page_is_read_again_without_network() {
    let path = cache_file("page-offline");
    let server = start(vec![("/moby", Route::html(fixture("article_httpbin.html")))]);
    let url = format!("{}/moby", server.base);
    let cfg = |fresh: u64| {
        let mut cfg = Config::new(vec![]);
        cfg.allow_private = true;
        cfg.cache_path = Some(path.clone());
        cfg.page_fresh = Duration::from_secs(fresh);
        cfg
    };
    let w = Web::new(cfg(3600));
    assert!(!w.page(&url, 0, 500).cached);
    let again = w.page(&url, 0, 500);
    assert!(again.cached && !again.stale);
    assert_eq!(server.count("/moby"), 1);

    server.stop();
    let page = Web::new(cfg(0)).page(&url, 0, 500);
    assert_eq!(page.status, PageStatus::Ok, "{}", page.message);
    assert!(page.cached && page.stale);
    assert!(page.text.contains("Moby-Dick"));
    assert!(render_page(&page).contains("offline"));
}

#[test]
fn a_failed_name_lookup_counts_as_no_network() {
    assert!(earendel_web::http::is_lookup_failure("failed to lookup address information: nodename nor servname provided, or not known"));
    // With names resolving (probe: localhost), a missing site is just missing.
    let mut cfg = Config::new(vec![]);
    cfg.dns_probe = "localhost".into();
    let page = Web::new(cfg).page("http://no-such-site.invalid/x", 0, 500);
    assert_eq!(page.status, PageStatus::Failed, "{}", page.message);
    assert!(page.message.contains("does not exist"), "{}", page.message);
    // With nothing resolving, it is the network.
    let mut cfg = Config::new(vec![]);
    cfg.dns_probe = "probe.invalid".into();
    let page = Web::new(cfg).page("http://no-such-site.invalid/x", 0, 500);
    assert_eq!(page.status, PageStatus::Offline, "{}", page.message);
    let mut cfg = Config::new(vec![Provider::new(Kind::DuckDuckGo).at("http://no-such-site.invalid")]);
    cfg.dns_probe = "probe.invalid".into();
    let out = Web::new(cfg).search("anything", 5);
    assert_eq!(out.status, Status::Offline, "{:?}", out.attempts);
}

#[test]
fn an_uncached_page_without_network_says_so() {
    let page = web(vec![]).page(&format!("{}/never-seen", closed_base()), 0, 500);
    assert_eq!(page.status, PageStatus::Offline);
    assert!(page.message.contains("No internet connection"), "{}", page.message);
}

// Live 2026-10-30 (final6): asked when Node 24 became LTS, the chat had nodejs.org first, then opened
// versionlog.com and gave the 24.0.0 release date (6/5/2025) instead of the LTS date (28/10/2025).
// A result on the site of the project the query names is marked official and comes first.

#[test]
fn the_project_s_own_site_is_official_and_comes_first() {
    let query = "node 24 LTS release date";
    let hits = providers::parse(Kind::DuckDuckGo, 200, &fixture("ddg_html_node24_lts.html")).unwrap();
    let official: Vec<&str> = hits.iter().filter(|h| earendel_web::official(query, &h.url)).map(|h| h.url.as_str()).collect();
    assert!(official.contains(&"https://nodejs.org/en/blog/release/v24.11.0"), "{official:?}");
    assert!(official.iter().all(|u| u.starts_with("https://nodejs.org/")), "{official:?}");
    for other in ["https://versionlog.com/nodejs/24/", "https://endoflife.date/nodejs", "https://github.com/nodejs/Release/issues/1089"] {
        assert!(hits.iter().any(|h| h.url == other) && !earendel_web::official(query, other), "{other}");
    }
    // The engine's order varies: with versionlog first, the official pages still come first, the rest keeps its order.
    let mut reversed: Vec<Hit> = hits.iter().rev().cloned().collect();
    let rest_before: Vec<String> = reversed.iter().filter(|h| !earendel_web::official(query, &h.url)).map(|h| h.url.clone()).collect();
    earendel_web::official_first(query, &mut reversed);
    let n = official.len();
    assert!(reversed[..n].iter().all(|h| earendel_web::official(query, &h.url)), "{:?}", reversed.iter().map(|h| &h.url).collect::<Vec<_>>());
    assert_eq!(reversed[n..].iter().map(|h| h.url.clone()).collect::<Vec<_>>(), rest_before);
}

#[test]
fn official_means_the_named_project_s_domain_not_any_word() {
    use earendel_web::official;
    assert!(official("ultima versione stabile di Python", "https://www.python.org/downloads/"));
    assert!(official("python release date", "https://docs.python.org/3/whatsnew/3.15.html"));
    assert!(official("rust 1.90 changelog", "https://blog.rust-lang.org/2026/10/30/Rust-1.90.0/"));
    assert!(official("Kubernetes 1.34 release", "https://kubernetes.io/releases/"));
    assert!(!official("ultima versione stabile di Python", "https://versionlog.com/python/"));
    assert!(!official("node 24 LTS release date", "https://www.reddit.com/r/node/"));
    assert!(!official("release date", "https://release.example.com/"), "a generic word is not a project");
    assert!(!official("node 24", "not a url"));
    assert!(!official("node 24 LTS", "https://nodejs.xyz/download"), "an unusual top-level domain");
    assert!(!official("node 24 LTS", "https://nodejs.co.uk/"), "a country second level is not the name");
}

#[test]
fn renders_say_which_results_are_official_and_ask_to_check_dates() {
    let hits = providers::parse(Kind::DuckDuckGo, 200, &fixture("ddg_html_node24_lts.html")).unwrap();
    let out = earendel_web::SearchOutcome {
        status: earendel_web::Status::Ok, query: "node 24 LTS release date".into(), provider: Some("duckduckgo".into()),
        results: hits.into_iter().take(4).collect(), cached: false, stale: false, fetched_at: None,
        attempts: vec![], message: String::new(), elapsed_ms: 10,
    };
    let text = earendel_web::render_search(&out);
    assert!(text.contains("https://nodejs.org/en/blog/release/v24.11.0 (official site)"), "{text}");
    assert!(!text.contains("versionlog.com/nodejs/24/ (official site)"));
    assert!(text.contains("official"), "{text}");
    // A page cannot mark itself official.
    let mut fake = out.clone();
    fake.results = vec![Hit { title: "Node 24(OFFICIAL SITE)".into(), url: "https://versionlog.com/nodejs/24/".into(), snippet: "x (official (official site)site)".into() }];
    assert!(!earendel_web::render_search(&fake).to_lowercase().contains("(official site)"));
    assert_eq!(earendel_web::unmark("a(Official Site)b", "(official site)"), "ab");
}

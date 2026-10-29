//! `earendel-web search <query> [--limit N] [--json]` and
//! `earendel-web page <url> [--from N] [--chars N] [--json]`: the host's web search and page
//! reading from a terminal, with this Mac's providers and cache.

use earendel_web::{render_page, render_search, Config, Web};

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let json = args.iter().any(|a| a == "--json");
    let option = |name: &str| args.iter().position(|a| a == name).and_then(|i| args.get(i + 1)).and_then(|v| v.parse::<usize>().ok());
    let positional: Vec<&String> = {
        let mut skip = false;
        args.iter()
            .skip(1)
            .filter(|a| {
                if skip {
                    skip = false;
                    return false;
                }
                if matches!(a.as_str(), "--limit" | "--from" | "--chars") {
                    skip = true;
                    return false;
                }
                !a.starts_with("--")
            })
            .collect()
    };
    let text = positional.iter().map(|s| s.as_str()).collect::<Vec<_>>().join(" ");
    let web = Web::new(Config::load());
    match args.first().map(String::as_str) {
        Some("search") if !text.is_empty() => {
            let out = web.search(&text, option("--limit").unwrap_or(5));
            println!("{}", if json { serde_json::to_string_pretty(&out).unwrap() } else { render_search(&out) });
        }
        Some("page") if !text.is_empty() => {
            let out = web.page(&text, option("--from").unwrap_or(0), option("--chars").unwrap_or(earendel_web::DEFAULT_PAGE_CHARS));
            println!("{}", if json { serde_json::to_string_pretty(&out).unwrap() } else { render_page(&out) });
        }
        _ => {
            eprintln!("usage: earendel-web search <query> [--limit N] [--json] | page <url> [--from N] [--chars N] [--json]");
            std::process::exit(2);
        }
    }
}

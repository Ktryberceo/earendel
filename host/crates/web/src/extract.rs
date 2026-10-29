//! Readable text from a fetched page.
//!
//! HTML becomes light Markdown: headings as `#`, list items as `- `, code blocks fenced, inline
//! code in backticks, table cells separated by ` | `. Scripts, styles, navigation, headers,
//! footers, forms and hidden elements are dropped; the text comes from `<article>` or `<main>`
//! when the page has one with real content, else from `<body>`. Text and JSON pass as they are.

use scraper::{ElementRef, Html, Node, Selector};

/// Elements whose content is never part of the readable text.
const SKIP: [&str; 21] = [
    "script", "style", "noscript", "template", "svg", "canvas", "iframe", "object", "embed", "nav", "header", "footer",
    "aside", "form", "button", "select", "input", "textarea", "dialog", "head", "menu",
];
const BLOCK: [&str; 24] = [
    "p", "div", "section", "article", "main", "ul", "ol", "dl", "dt", "dd", "table", "thead", "tbody", "tr", "blockquote",
    "figure", "figcaption", "hr", "address", "details", "summary", "center", "body", "html",
];

pub struct Extracted {
    pub title: String,
    pub text: String,
}

/// Decodes `body` with the charset from the Content-Type header, else from a `<meta>` tag in
/// the first bytes of an HTML page, else UTF-8 (a byte order mark wins over all of them).
pub fn decode(body: &[u8], content_type: &str, html: bool) -> String {
    let label = charset_param(content_type).or_else(|| if html { meta_charset(body) } else { None });
    let encoding = label.and_then(|l| encoding_rs::Encoding::for_label(l.as_bytes())).unwrap_or(encoding_rs::UTF_8);
    let (text, _, _) = encoding.decode(body);
    text.into_owned()
}

fn charset_param(content_type: &str) -> Option<String> {
    content_type.split(';').skip(1).find_map(|p| {
        let (k, v) = p.split_once('=')?;
        k.trim().eq_ignore_ascii_case("charset").then(|| v.trim().trim_matches('"').to_string())
    })
}

fn meta_charset(body: &[u8]) -> Option<String> {
    let head = String::from_utf8_lossy(&body[..body.len().min(4096)]).to_ascii_lowercase();
    let at = head.find("charset=")? + "charset=".len();
    let rest = head[at..].trim_start_matches(['"', '\'']);
    let label: String = rest.chars().take_while(|c| c.is_ascii_alphanumeric() || *c == '-' || *c == '_').collect();
    (!label.is_empty()).then_some(label)
}

pub fn html(text: &str) -> Extracted {
    let doc = Html::parse_document(text);
    let title = doc
        .select(&Selector::parse("title").expect("selector"))
        .next()
        .map(|t| crate::providers::clean(&t.text().collect::<String>()))
        .filter(|t| !t.is_empty())
        .or_else(|| {
            doc.select(&Selector::parse(r#"meta[property="og:title"]"#).expect("selector"))
                .next()
                .and_then(|m| m.value().attr("content"))
                .map(crate::providers::clean)
        })
        .unwrap_or_default();
    let mut root = None;
    for css in ["article", "main", "[role=main]"] {
        let candidates: Vec<_> = doc.select(&Selector::parse(css).expect("selector")).collect();
        if let Some(best) = candidates.into_iter().max_by_key(|e| e.text().map(str::len).sum::<usize>()) {
            if best.text().map(str::len).sum::<usize>() >= 400 {
                root = Some(best);
                break;
            }
        }
    }
    let root = root.or_else(|| doc.select(&Selector::parse("body").expect("selector")).next()).unwrap_or_else(|| doc.root_element());
    let mut out = Writer::default();
    walk(root, &mut out, false);
    Extracted { title, text: tidy(&out.text) }
}

#[derive(Default)]
struct Writer {
    text: String,
    list_depth: usize,
}

impl Writer {
    fn newline(&mut self, count: usize) {
        let have = self.text.chars().rev().take_while(|c| *c == '\n').count();
        if self.text.is_empty() {
            return;
        }
        let trimmed = self.text.trim_end_matches([' ', '\t']).len();
        self.text.truncate(trimmed);
        for _ in have..count {
            self.text.push('\n');
        }
    }
    fn words(&mut self, raw: &str) {
        let collapsed = crate::providers::clean(raw);
        if collapsed.is_empty() {
            if raw.chars().any(char::is_whitespace) && !self.text.ends_with([' ', '\n']) && !self.text.is_empty() {
                self.text.push(' ');
            }
            return;
        }
        if raw.starts_with(char::is_whitespace) && !self.text.ends_with([' ', '\n']) && !self.text.is_empty() {
            self.text.push(' ');
        }
        self.text.push_str(&collapsed);
        if raw.ends_with(char::is_whitespace) {
            self.text.push(' ');
        }
    }
}

fn hidden(element: &ElementRef<'_>) -> bool {
    let v = element.value();
    if v.attr("hidden").is_some() || v.attr("aria-hidden") == Some("true") {
        return true;
    }
    let style = v.attr("style").unwrap_or("").replace(' ', "").to_ascii_lowercase();
    if style.contains("display:none") || style.contains("visibility:hidden") {
        return true;
    }
    let marks = format!("{} {}", v.attr("class").unwrap_or(""), v.attr("id").unwrap_or("")).to_ascii_lowercase();
    ["cookie", "consent", "newsletter", "skip-link", "sr-only", "visually-hidden"].iter().any(|m| marks.contains(m))
}

fn walk(element: ElementRef<'_>, out: &mut Writer, in_pre: bool) {
    for child in element.children() {
        match child.value() {
            Node::Text(t) => {
                if in_pre {
                    out.text.push_str(t);
                } else {
                    out.words(t);
                }
            }
            Node::Element(_) => {
                let Some(el) = ElementRef::wrap(child) else { continue };
                let name = el.value().name();
                if SKIP.contains(&name) || hidden(&el) {
                    continue;
                }
                element_text(el, name, out, in_pre);
            }
            _ => {}
        }
    }
}

fn element_text(el: ElementRef<'_>, name: &str, out: &mut Writer, in_pre: bool) {
    match name {
        "h1" | "h2" | "h3" | "h4" | "h5" | "h6" => {
            out.newline(2);
            let level = name[1..].parse::<usize>().unwrap_or(1);
            out.text.push_str(&"#".repeat(level));
            out.text.push(' ');
            walk(el, out, false);
            out.newline(2);
        }
        "br" => out.newline(1),
        "pre" => {
            out.newline(2);
            out.text.push_str("```\n");
            let start = out.text.len();
            walk(el, out, true);
            let body = out.text[start..].trim_matches('\n').to_string();
            out.text.truncate(start);
            out.text.push_str(&body);
            out.text.push_str("\n```");
            out.newline(2);
        }
        "code" | "kbd" | "samp" if !in_pre => {
            let start = out.text.len();
            walk(el, out, false);
            let inner = out.text[start..].trim().to_string();
            out.text.truncate(start);
            if !inner.is_empty() {
                out.text.push('`');
                out.text.push_str(&inner);
                out.text.push('`');
            }
        }
        "li" => {
            out.newline(1);
            out.text.push_str(&"  ".repeat(out.list_depth.saturating_sub(1)));
            out.text.push_str("- ");
            walk(el, out, false);
            out.newline(1);
        }
        "ul" | "ol" => {
            out.newline(if out.list_depth == 0 { 2 } else { 1 });
            out.list_depth += 1;
            walk(el, out, false);
            out.list_depth -= 1;
            out.newline(if out.list_depth == 0 { 2 } else { 1 });
        }
        "td" | "th" => {
            if !out.text.ends_with('\n') && !out.text.is_empty() {
                out.text.push_str(" | ");
            }
            walk(el, out, false);
        }
        "tr" => {
            out.newline(1);
            walk(el, out, false);
            out.newline(1);
        }
        "img" => {
            if let Some(alt) = el.value().attr("alt").map(crate::providers::clean).filter(|a| !a.is_empty()) {
                out.words(&format!(" [image: {alt}] "));
            }
        }
        _ if in_pre => walk(el, out, true),
        _ if BLOCK.contains(&name) => {
            out.newline(2);
            walk(el, out, false);
            out.newline(2);
        }
        _ => walk(el, out, false),
    }
}

/// Trims each line and keeps at most one empty line between blocks (inside code fences, lines
/// keep their indentation).
pub fn tidy(text: &str) -> String {
    let mut lines: Vec<String> = Vec::new();
    let mut fenced = false;
    for line in text.lines() {
        if line.trim() == "```" {
            fenced = !fenced;
            lines.push("```".into());
            continue;
        }
        let line = if fenced { line.trim_end().to_string() } else { line.trim().to_string() };
        if line.is_empty() && !fenced && lines.last().is_none_or(|l| l.is_empty()) {
            continue;
        }
        lines.push(line);
    }
    while lines.last().is_some_and(|l| l.is_empty()) {
        lines.pop();
    }
    lines.join("\n")
}

/// Plain text (text/plain, JSON, XML, Markdown): line endings normalized, outer blank lines removed.
pub fn plain(text: &str) -> String {
    text.replace("\r\n", "\n").trim_matches(['\n', '\r', ' ', '\u{feff}']).to_string()
}

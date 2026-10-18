// Deliberately broken: the lines of fenced code blocks are copied without HTML escaping.
// Markdown subset to HTML: fenced code, ATX headings, nested lists, paragraphs, inline code,
// links, emphasis and strong. Reads stdin, writes stdout.
use std::io::{self, Read, Write};

const ESCAPABLE: &str = "\\`*_[]()#-";

fn is_space(c: char) -> bool {
    c == ' ' || c == '\t' || c == '\n'
}

fn push_escaped(out: &mut String, c: char) {
    match c {
        '&' => out.push_str("&amp;"),
        '<' => out.push_str("&lt;"),
        '>' => out.push_str("&gt;"),
        '"' => out.push_str("&quot;"),
        _ => out.push(c),
    }
}

fn escape(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    text.chars().for_each(|c| push_escaped(&mut out, c));
    out
}

fn escaped_char(t: &[char], i: usize) -> bool {
    t[i] == '\\' && i + 1 < t.len() && ESCAPABLE.contains(t[i + 1])
}

/// Index just after the backtick closing a code span that opens at `i`.
fn code_end(t: &[char], i: usize) -> Option<usize> {
    t[i + 1..].iter().position(|&c| c == '`').map(|p| i + p + 2)
}

/// Position of the delimiter closing an opener whose content starts at `start`.
fn closer(t: &[char], start: usize, double: bool) -> Option<usize> {
    let mut j = start;
    while j < t.len() {
        if escaped_char(t, j) {
            j += 2;
        } else if t[j] == '`' && code_end(t, j).is_some() {
            j = code_end(t, j).unwrap();
        } else if t[j] == '*' && t.get(j + 1) == Some(&'*') {
            if double && !is_space(t[j - 1]) {
                return Some(j);
            }
            j += 2;
        } else if t[j] == '*' {
            if !double && !is_space(t[j - 1]) {
                return Some(j);
            }
            j += 1;
        } else {
            j += 1;
        }
    }
    None
}

/// (index of the closing ']', index of the closing ')') for a link opening at `i`.
fn link(t: &[char], i: usize) -> Option<(usize, usize)> {
    let mut k = i + 1;
    while k < t.len() && !(t[k] == ']' && t[k - 1] != '\\') {
        k += 1;
    }
    if t.get(k + 1) != Some(&'(') {
        return None;
    }
    let close = (k + 2..t.len()).find(|&p| t[p] == ')')?;
    if t[k + 2..close].iter().any(|&c| is_space(c)) {
        return None;
    }
    Some((k, close))
}

fn inline(t: &[char]) -> String {
    let mut out = String::new();
    let mut i = 0;
    while i < t.len() {
        let c = t[i];
        if escaped_char(t, i) {
            push_escaped(&mut out, t[i + 1]);
            i += 2;
            continue;
        }
        if c == '`' {
            if let Some(end) = code_end(t, i) {
                out.push_str("<code>");
                t[i + 1..end - 1].iter().for_each(|&ch| push_escaped(&mut out, ch));
                out.push_str("</code>");
                i = end;
                continue;
            }
        }
        if c == '[' {
            if let Some((bracket, close)) = link(t, i) {
                let url: String = t[bracket + 2..close].iter().collect();
                out.push_str(&format!("<a href=\"{}\">{}</a>", escape(&url), inline(&t[i + 1..bracket])));
                i = close + 1;
                continue;
            }
        }
        if c == '*' {
            let double = t.get(i + 1) == Some(&'*');
            let width = if double { 2 } else { 1 };
            let after = i + width;
            if after < t.len() && !is_space(t[after]) {
                if let Some(end) = closer(t, after, double) {
                    let tag = if double { "strong" } else { "em" };
                    out.push_str(&format!("<{}>{}</{}>", tag, inline(&t[after..end]), tag));
                    i = end + width;
                    continue;
                }
            }
            out.push_str(if double { "**" } else { "*" });
            i += width;
            continue;
        }
        push_escaped(&mut out, c);
        i += 1;
    }
    out
}

fn render(text: &str) -> String {
    let chars: Vec<char> = text.chars().collect();
    inline(&chars)
}

fn is_blank(line: &str) -> bool {
    line.trim_matches(' ').is_empty()
}

fn fence(line: &str) -> Option<&str> {
    let lang = line.strip_prefix("```")?;
    lang.chars().all(|c| c.is_ascii_alphanumeric() || "_+-".contains(c)).then_some(lang)
}

fn heading(line: &str) -> Option<(usize, &str)> {
    let level = line.chars().take_while(|&c| c == '#').count();
    if (1..=6).contains(&level) && line[level..].starts_with(' ') {
        Some((level, line[level + 1..].trim_matches(' ')))
    } else {
        None
    }
}

/// (level, ordered, text) for a list item line.
fn item(line: &str) -> Option<(usize, bool, &str)> {
    let indent = line.chars().take_while(|&c| c == ' ').count();
    if indent % 2 != 0 {
        return None;
    }
    let rest = &line[indent..];
    if let Some(text) = rest.strip_prefix("- ") {
        return Some((indent / 2, false, text.trim_matches(' ')));
    }
    let digits = rest.chars().take_while(|c| c.is_ascii_digit()).count();
    if digits > 0 {
        if let Some(text) = rest[digits..].strip_prefix(". ") {
            return Some((indent / 2, true, text.trim_matches(' ')));
        }
    }
    None
}

struct List {
    ordered: bool,
    items: Vec<(String, Vec<usize>)>,
}

fn render_list(lists: &[List], index: usize, out: &mut Vec<String>) {
    let tag = if lists[index].ordered { "ol" } else { "ul" };
    out.push(format!("<{}>", tag));
    for (text, children) in &lists[index].items {
        if children.is_empty() {
            out.push(format!("<li>{}</li>", render(text)));
        } else {
            out.push(format!("<li>{}", render(text)));
            for &child in children {
                render_list(lists, child, out);
            }
            out.push("</li>".to_string());
        }
    }
    out.push(format!("</{}>", tag));
}

fn convert(source: &str) -> String {
    let mut lines: Vec<&str> = source.split('\n').collect();
    if lines.last() == Some(&"") {
        lines.pop();
    }
    let mut out: Vec<String> = Vec::new();
    let mut i = 0;
    while i < lines.len() {
        let line = lines[i];
        if is_blank(line) {
            i += 1;
        } else if let Some(lang) = fence(line) {
            let mut block = if lang.is_empty() {
                "<pre><code>".to_string()
            } else {
                format!("<pre><code class=\"language-{}\">", escape(lang))
            };
            i += 1;
            while i < lines.len() && lines[i] != "```" {
                block.push_str(lines[i]);
                block.push('\n');
                i += 1;
            }
            i += 1;
            block.push_str("</code></pre>");
            out.push(block);
        } else if let Some((level, text)) = heading(line) {
            out.push(format!("<h{}>{}</h{}>", level, render(text), level));
            i += 1;
        } else if item(line).is_some() {
            let mut lists: Vec<List> = Vec::new();
            let mut tops: Vec<usize> = Vec::new();
            let mut stack: Vec<usize> = Vec::new();
            while let Some((level, ordered, text)) = lines.get(i).and_then(|l| item(l)) {
                stack.truncate(level + 1);
                if stack.len() == level + 1 && lists[stack[level]].ordered != ordered {
                    stack.pop();
                }
                if stack.len() == level {
                    lists.push(List { ordered, items: Vec::new() });
                    let new = lists.len() - 1;
                    if level == 0 {
                        tops.push(new);
                    } else {
                        let parent = stack[level - 1];
                        lists[parent].items.last_mut().unwrap().1.push(new);
                    }
                    stack.push(new);
                }
                lists[stack[level]].items.push((text.to_string(), Vec::new()));
                i += 1;
            }
            for top in tops {
                render_list(&lists, top, &mut out);
            }
        } else {
            let mut paragraph: Vec<&str> = Vec::new();
            while i < lines.len() {
                let l = lines[i];
                if is_blank(l) || fence(l).is_some() || heading(l).is_some() || item(l).is_some() {
                    break;
                }
                paragraph.push(l.trim_matches(' '));
                i += 1;
            }
            out.push(format!("<p>{}</p>", render(&paragraph.join("\n"))));
        }
    }
    out.iter().map(|block| format!("{}\n", block)).collect()
}

fn main() {
    let mut source = String::new();
    io::stdin().read_to_string(&mut source).expect("input is not UTF-8");
    io::stdout().write_all(convert(&source).as_bytes()).unwrap();
}

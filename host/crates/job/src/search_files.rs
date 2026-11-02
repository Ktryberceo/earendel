//! `search_files`: find files by name and lines by pattern in the project (docs/design/tool-parity.md
//! G1, Claude Code's Glob and Grep in one tool). It reads only what `list_files` and `read_file`
//! read, so it never sees build/ or anything outside the project, and it changes nothing.

use pycompat::re::Re;
use serde_json::{json, Value};
use std::sync::OnceLock;

pub const NAME: &str = "search_files";
/// (required, optional), all strings as every tool argument.
pub const ARGUMENTS: (&[&str], &[&str]) = (&[], &["pattern", "glob"]);
/// A broad pattern costs at most this many lines of the view.
pub const MAX_LINES: usize = 50;
pub const LINE_CHARS: usize = 200;
pub const MAX_PATHS: usize = 100;

/// The entry of the job's tool table (one schema for local and cloud models).
pub fn tool() -> &'static Value {
    static CELL: OnceLock<Value> = OnceLock::new();
    CELL.get_or_init(|| {
        json!({"type": "function", "function": {
            "name": NAME,
            "description": "Search the project's files. With glob only: the matching file paths. With pattern: the matching lines as path:line: text. Use it to find where something is defined or used before reading whole files.",
            "parameters": {"type": "object", "properties": {
                "pattern": {"type": "string", "description": "Regular expression searched in each line, e.g. fn parse_\\w+ or (?i)todo."},
                "glob": {"type": "string", "description": "Only files whose path matches, e.g. **/*.rs or src/*.{js,ts}. Without a /, the file name is matched at any depth."}
            }, "required": []}}})
    })
}

/// A glob as an anchored regular expression over the workspace-relative path: `**` any depth,
/// `*` and `?` within one path part, `{a,b}` alternatives. Without a `/` it matches the file name.
pub fn glob_regex(glob: &str) -> Result<Re, String> {
    let mut out = String::from(if glob.contains('/') { "^" } else { "^(?:.*/)?" });
    let chars: Vec<char> = glob.chars().collect();
    let (mut i, mut depth) = (0, 0usize);
    while i < chars.len() {
        let c = chars[i];
        match c {
            '*' if chars.get(i + 1) == Some(&'*') => {
                if chars.get(i + 2) == Some(&'/') {
                    out.push_str("(?:.*/)?");
                    i += 1;
                } else {
                    out.push_str(".*");
                }
                i += 1;
            }
            '*' => out.push_str("[^/]*"),
            '?' => out.push_str("[^/]"),
            '{' => {
                depth += 1;
                out.push_str("(?:");
            }
            '}' if depth > 0 => {
                depth -= 1;
                out.push(')');
            }
            ',' if depth > 0 => out.push('|'),
            _ => {
                if "\\.+()|[]^$}".contains(c) {
                    out.push('\\');
                }
                out.push(c);
            }
        }
        i += 1;
    }
    if depth > 0 {
        return Err("unclosed { in glob".into());
    }
    out.push('$');
    Re::new(&out, 0).map_err(|e| e.to_string())
}

fn refused(reason: &str, detail: &str) -> Value {
    json!({"ok": false, "reason": reason, "detail": detail})
}

/// The search over `files` (path, text; None for a file that is not text), in path order.
pub fn search(files: &[(String, Option<String>)], pattern: &str, glob: &str) -> Value {
    if pattern.is_empty() && glob.is_empty() {
        return refused("missing_pattern", "Give pattern, glob or both.");
    }
    let glob_re = match glob {
        "" => None,
        g => match glob_regex(g) {
            Ok(r) => Some(r),
            Err(e) => return refused("invalid_glob", &e),
        },
    };
    let mut paths: Vec<&(String, Option<String>)> = files.iter().filter(|(p, _)| glob_re.as_ref().map_or(true, |r| r.is_search(p))).collect();
    paths.sort_by(|a, b| a.0.cmp(&b.0));
    if pattern.is_empty() {
        let shown: Vec<&str> = paths.iter().take(MAX_PATHS).map(|(p, _)| p.as_str()).collect();
        let mut out = json!({"ok": true, "files": shown, "count": paths.len()});
        if paths.len() > MAX_PATHS {
            out["truncated"] = json!(true);
        }
        return out;
    }
    let line_re = match Re::new(pattern, 0) {
        Ok(r) => r,
        Err(e) => return refused("invalid_pattern", &e.to_string()),
    };
    let (mut lines, mut count, mut in_files, mut skipped) = (Vec::new(), 0usize, 0usize, 0usize);
    for (path, text) in paths {
        let Some(text) = text else {
            skipped += 1;
            continue;
        };
        let before = count;
        for (n, line) in text.lines().enumerate() {
            if line_re.is_search(line) {
                count += 1;
                if lines.len() < MAX_LINES {
                    let shown: String = line.trim().chars().take(LINE_CHARS).collect();
                    lines.push(format!("{path}:{}: {shown}", n + 1));
                }
            }
        }
        in_files += usize::from(count > before);
    }
    let mut out = json!({"ok": true, "matches": lines, "count": count, "files": in_files});
    if count > MAX_LINES {
        out["truncated"] = json!(true);
        out["note"] = json!(format!("Showing {MAX_LINES} of {count} lines: narrow pattern or glob."));
    } else if count == 0 {
        out["note"] = json!("No line matches.");
    }
    if skipped > 0 {
        out["not_text"] = json!(skipped);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn files() -> Vec<(String, Option<String>)> {
        vec![
            ("src/main.rs".into(), Some("fn main() {\n    let total = parse_total(\"3\");\n}\n".into())),
            ("src/parse.rs".into(), Some("pub fn parse_total(s: &str) -> u32 {\n    s.parse().unwrap()\n}\n// TODO: errors\n".into())),
            ("README.md".into(), Some("# Tool\nRun parse_total on a file.\n".into())),
            ("assets/logo.png".into(), None),
        ]
    }

    #[test]
    fn a_pattern_returns_path_line_and_text() {
        let out = search(&files(), r"fn parse_\w+", "");
        assert_eq!(out["matches"], json!(["src/parse.rs:1: pub fn parse_total(s: &str) -> u32 {"]), "{out}");
        assert_eq!((out["count"].clone(), out["files"].clone(), out["not_text"].clone()), (json!(1), json!(1), json!(1)));
    }

    #[test]
    fn a_glob_alone_lists_paths_and_a_glob_narrows_a_pattern() {
        assert_eq!(search(&files(), "", "**/*.rs")["files"], json!(["src/main.rs", "src/parse.rs"]));
        assert_eq!(search(&files(), "", "*.md")["files"], json!(["README.md"]));
        assert_eq!(search(&files(), "", "src/*.{rs,md}")["count"], json!(2));
        let narrowed = search(&files(), "parse_total", "*.rs");
        assert_eq!((narrowed["count"].clone(), narrowed["files"].clone()), (json!(2), json!(2)), "{narrowed}");
        assert_eq!(search(&files(), "(?i)todo", "")["matches"], json!(["src/parse.rs:4: // TODO: errors"]));
    }

    #[test]
    fn a_broad_pattern_is_capped_with_its_total() {
        let big: String = (0..120).map(|i| format!("line {i}\n")).collect();
        let out = search(&[("big.txt".into(), Some(big))], "line", "");
        assert_eq!((out["matches"].as_array().unwrap().len(), out["count"].clone(), out["truncated"].clone()), (MAX_LINES, json!(120), json!(true)));
        let long = "x".repeat(1000);
        let cut = search(&[("one.txt".into(), Some(long))], "x", "");
        assert_eq!(cut["matches"][0].as_str().unwrap().len(), "one.txt:1: ".len() + LINE_CHARS);
    }

    #[test]
    fn bad_input_is_refused_with_a_reason() {
        assert_eq!(search(&files(), "", "")["reason"], json!("missing_pattern"));
        assert_eq!(search(&files(), "(", "")["reason"], json!("invalid_pattern"));
        assert_eq!(search(&files(), "", "src/{a,b")["reason"], json!("invalid_glob"));
        let none = search(&files(), "nowhere", "");
        assert_eq!((none["ok"].clone(), none["count"].clone(), none["note"].clone()), (json!(true), json!(0), json!("No line matches.")));
    }

    #[test]
    fn glob_metacharacters_of_the_path_are_literal() {
        assert!(glob_regex("a.b").unwrap().is_search("a.b"));
        assert!(!glob_regex("a.b").unwrap().is_search("axb"));
        assert!(glob_regex("src/**/x.rs").unwrap().is_search("src/x.rs"));
        assert!(glob_regex("src/**/x.rs").unwrap().is_search("src/a/b/x.rs"));
        assert!(!glob_regex("src/*.rs").unwrap().is_search("src/a/x.rs"));
    }
}

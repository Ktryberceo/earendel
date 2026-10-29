//! Diagnostics after a write (Rust host only): after write_file or apply_edit the host runs the
//! compiler's own fast check of the file (the sandbox's `diagnose` profile) and attaches its
//! errors to the write result, so the model sees a type error in the same turn instead of after
//! its next build (Hermes runs language servers after each write; inventory row 88).
//!
//! Offline only: the checkers are the compilers already on the Mac (rustc, the interpreter,
//! Xcode's clang and swiftc), run once per write; no language server stays running. A check over
//! its time budget is stopped and the result says so.

use crate::jobs_py::{dict, s};
use serde_json::{json, Value};

/// Seconds one check may take. Measured 2026-10-29 on the M2 Max with a load average of
/// 250-300 (a GPU bench running): rustc 0.2-0.5 s, Python 0.3 s, C 0.2-0.6 s, C++ with the
/// standard library 2.9-6.8 s, Swift 0.5-1.6 s with a warm module cache (15 s cold for
/// Foundation, 97 s for SwiftUI). About twice the slowest warm check.
pub const BUDGET_S: f64 = 15.0;
/// After this many checks over budget in a row for one language, the job stops trying it.
pub const OVER_BUDGET_LIMIT: i64 = 2;
pub const MAX_LINES: usize = 6;
pub const LINE_CHARS: usize = 240;
/// `EARENDEL_WRITE_DIAGNOSTICS=off` turns them off (the bench compares with and without).
pub const SWITCH_ENV: &str = "EARENDEL_WRITE_DIAGNOSTICS";

pub fn enabled() -> bool {
    !matches!(std::env::var(SWITCH_ENV).as_deref().map(str::trim), Ok("off" | "0" | "false" | "no"))
}

/// The language of a written file, None when no checker applies.
pub fn language(path: &str) -> Option<&'static str> {
    earendel_sandbox::runs::diagnose_language(path)
}

pub fn tool(language: &str) -> &'static str {
    match language {
        "rust" => "rustc --emit=metadata",
        "python" => "python compile (syntax only)",
        "swift" => "swiftc -typecheck",
        _ => "clang -fsyntax-only",
    }
}

const NOISE: [&str; 4] = ["aborting due to", "could not compile", "Compilation failed", "emit-module command failed"];

fn is_kind(rest: &str) -> bool {
    rest.starts_with("error:") || rest.starts_with("error[") || rest.starts_with("fatal error:")
}

/// `path:line:col` or `path:line`.
fn located(head: &str) -> bool {
    let mut parts = head.rsplitn(3, ':');
    let (Some(last), Some(middle)) = (parts.next(), parts.next()) else { return false };
    let number = |p: &str| !p.is_empty() && p.bytes().all(|b| b.is_ascii_digit());
    match parts.next() {
        Some(path) if number(middle) && number(last) => !path.is_empty(),
        _ => number(last) && !middle.is_empty(),
    }
}

/// A compiler error line: `path:line:col: error...`, or an unlocated `error: ...` that is not
/// the compiler's closing count. Source excerpts and notes (indented or not errors) are not.
pub fn error_line(line: &str) -> bool {
    if line.is_empty() || line.starts_with(char::is_whitespace) || NOISE.iter().any(|n| line.contains(n)) {
        return false;
    }
    is_kind(line) || line.match_indices(": ").any(|(at, _)| is_kind(&line[at + 2..]) && located(&line[..at]))
}

fn shortened(line: &str) -> String {
    if line.chars().count() <= LINE_CHARS {
        return line.to_string();
    }
    let cut: String = line.chars().take(LINE_CHARS - 1).collect();
    format!("{cut}…")
}

/// The compact result attached to the write: errors in the written file first, at most
/// MAX_LINES lines of at most LINE_CHARS characters, paths relative to the project.
pub fn summary(language: &str, path: &str, report: &Value, root: &str, seconds: f64) -> Value {
    let mut out = dict(vec![("tool", s(tool(language)))]);
    let map = out.as_object_mut().expect("dict");
    let flag = |key: &str| report.get(key).and_then(Value::as_bool).unwrap_or(false);
    if flag("cancelled") {
        map.insert("skipped".into(), s("cancelled"));
        return out;
    }
    if flag("timed_out") {
        map.insert("skipped".into(), s("over_budget"));
        map.insert("budget_seconds".into(), json!(BUDGET_S));
        return out;
    }
    if let Some(reason) = report.get("reason").and_then(Value::as_str) {
        map.insert("skipped".into(), s(reason));
        return out;
    }
    map.insert("seconds".into(), json!((seconds * 10.0).round() / 10.0));
    let prefix = format!("{}/", root.trim_end_matches('/'));
    let text = |key: &str| report.get(key).and_then(Value::as_str).unwrap_or("").replace(&prefix, "");
    let both = format!("{}\n{}", text("stderr"), text("stdout"));
    let mut lines: Vec<String> = Vec::new();
    for line in both.lines().map(str::trim_end).filter(|l| error_line(l)) {
        if !lines.iter().any(|seen| seen == line) {
            lines.push(line.to_string());
        }
    }
    let ok = flag("ok");
    if ok && lines.is_empty() {
        map.insert("errors".into(), json!(0));
        return out;
    }
    if lines.is_empty() {
        // Failed without a located error: the checker itself broke (say how, briefly).
        let detail = both.lines().map(str::trim).find(|l| !l.is_empty()).unwrap_or("no output");
        map.insert("skipped".into(), s("checker_failed"));
        map.insert("detail".into(), s(&shortened(detail)));
        return out;
    }
    let own = format!("{path}:");
    lines.sort_by_key(|line| !line.starts_with(&own));
    map.insert("errors".into(), json!(lines.len()));
    let shown: Vec<Value> = lines.iter().take(MAX_LINES).map(|l| s(&shortened(l))).collect();
    map.insert("lines".into(), Value::Array(shown));
    if lines.len() > MAX_LINES {
        map.insert("more".into(), json!(lines.len() - MAX_LINES));
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    const ROOT: &str = "/w/project";

    fn report(ok: bool, stderr: &str) -> Value {
        json!({"ok": ok, "exit_code": if ok { 0 } else { 1 }, "stdout": "", "stderr": stderr, "timed_out": false, "cancelled": false})
    }

    /// Real outputs of the four checkers on the fixtures in host/crates/sandbox/fixtures/diagnostics.
    #[test]
    fn located_errors_become_short_relative_lines() {
        let rust = "/w/project/main.rs:2:24: error[E0308]: mismatched types: expected `i32`, found `&str`\n\
/w/project/main.rs:10:40: error[E0425]: cannot find value `missing` in this scope\n\
error: aborting due to 2 previous errors\n\nSome errors have detailed explanations: E0308, E0425.\n";
        let found = summary("rust", "main.rs", &report(false, rust), ROOT, 0.43);
        assert_eq!(
            found,
            json!({"tool": "rustc --emit=metadata", "seconds": 0.4, "errors": 2, "lines": [
                "main.rs:2:24: error[E0308]: mismatched types: expected `i32`, found `&str`",
                "main.rs:10:40: error[E0425]: cannot find value `missing` in this scope",
            ]})
        );
        let swift = "/w/project/main.swift:2:20: error: cannot convert value of type 'String' to specified type 'Int'\n\
1 | func total(_ values: [Int]) -> Int {\n  |                    `- error: cannot convert value of type 'String' to specified type 'Int'\n";
        let found = summary("swift", "main.swift", &report(false, swift), ROOT, 1.0);
        assert_eq!(found["lines"], json!(["main.swift:2:20: error: cannot convert value of type 'String' to specified type 'Int'"]));
        let clang = "/w/project/main.c:4:9: error: incompatible pointer to integer conversion initializing 'int' with an expression of type 'char[5]' [-Wint-conversion]\n\
/w/project/main.c:11:39: error: use of undeclared identifier 'missing'\n/w/project/main.c:3:1: warning: unused [-Wunused]\n2 errors generated.\n";
        let found = summary("c", "main.c", &report(false, clang), ROOT, 0.2);
        assert_eq!(found["errors"], json!(2));
        assert_eq!(found["tool"], json!("clang -fsyntax-only"));
    }

    #[test]
    fn a_clean_file_is_one_short_line() {
        assert_eq!(summary("python", "main.py", &report(true, ""), ROOT, 0.31), json!({"tool": "python compile (syntax only)", "seconds": 0.3, "errors": 0}));
    }

    #[test]
    fn errors_in_the_written_file_come_first_and_the_list_is_bounded() {
        let mut stderr = String::new();
        for n in 1..=9 {
            stderr.push_str(&format!("/w/project/other.rs:{n}:1: error[E0425]: cannot find value `x{n}` in this scope\n"));
        }
        stderr.push_str(&format!("/w/project/main.rs:3:1: error: {}\n", "long ".repeat(80)));
        let found = summary("rust", "main.rs", &report(false, &stderr), ROOT, 0.5);
        assert_eq!(found["errors"], json!(10));
        assert_eq!(found["more"], json!(4));
        let lines = found["lines"].as_array().unwrap();
        assert_eq!(lines.len(), MAX_LINES);
        assert!(lines[0].as_str().unwrap().starts_with("main.rs:3:1: error:"));
        assert!(lines.iter().all(|l| l.as_str().unwrap().chars().count() <= LINE_CHARS));
        assert!(serde_json::to_string(&found).unwrap().len() < 1600);
    }

    #[test]
    fn over_budget_unavailable_and_broken_checkers_are_said_not_hidden() {
        let timed_out = json!({"ok": false, "timed_out": true, "stdout": "", "stderr": ""});
        assert_eq!(summary("cpp", "a.cpp", &timed_out, ROOT, 15.0), json!({"tool": "clang -fsyntax-only", "skipped": "over_budget", "budget_seconds": BUDGET_S}));
        let missing = json!({"ok": false, "reason": "missing_rustc", "stdout": "", "stderr": ""});
        assert_eq!(summary("rust", "main.rs", &missing, ROOT, 0.0)["skipped"], json!("missing_rustc"));
        let broken = report(false, "\nswift-frontend: could not load the standard library\n");
        let found = summary("swift", "main.swift", &broken, ROOT, 0.1);
        assert_eq!(found["skipped"], json!("checker_failed"));
        assert_eq!(found["detail"], json!("swift-frontend: could not load the standard library"));
    }

    #[test]
    fn only_compiler_error_lines_count() {
        for yes in ["a.rs:1:2: error[E0308]: x", "a.c:3:4: fatal error: 'x.h' file not found", "error: could not read file", "a.py:2: error: invalid syntax"] {
            assert!(error_line(yes), "{yes}");
        }
        for no in ["  |  `- error: x", "error: aborting due to 2 previous errors", "a.c:1:2: warning: x", "note: error: inside", "2 errors generated."] {
            assert!(!error_line(no), "{no}");
        }
    }

    #[test]
    fn languages_and_the_switch() {
        assert_eq!(language("src/main.rs"), Some("rust"));
        assert_eq!(language("tool.py"), Some("python"));
        assert_eq!(language("lib/x.h"), Some("c"));
        assert_eq!(language("x.cc"), Some("cpp"));
        assert_eq!(language("App.swift"), Some("swift"));
        assert_eq!(language("README.md"), None);
        assert_eq!(language("Makefile"), None);
    }
}

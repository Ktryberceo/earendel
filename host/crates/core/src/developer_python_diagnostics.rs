//! Port of `scripts/developer_python_diagnostics.py`.
//!
//! Read-only, bounded data projection of ordinary Python tracebacks.
//!
//! This does not determine check success, execute source, or interpret exception
//! text as instructions. The caller retains raw output and uses its existing
//! excerpts when ``fallback`` is true. Exception groups and non-traceback compiler
//! output deliberately remain on that path.

use crate::developer_context::pyobj::{self, PyErr, PyResult};
use pycompat::{pyre, text};
use serde_json::{Map, Value};

pub const PYTHON_DIAGNOSTIC_BYTES: i128 = 768;
pub const MAX_PARSE_BYTES: usize = 262144;
const TRACEBACK: &str = "Traceback (most recent call last):";

fn frame_re() -> &'static pycompat::re::Re {
    pyre!(r#"^  File "(.+)", line ([1-9][0-9]*)(?:, in .+)?$"#)
}
fn exception_re() -> &'static pycompat::re::Re {
    pyre!(r"^(?:[A-Za-z_][A-Za-z_0-9]*\.)*[A-Z][A-Za-z_0-9]*(?::.*)?$")
}
fn test_re() -> &'static pycompat::re::Re {
    pyre!(r"^(?:ERROR|FAIL): (.+)$")
}
fn boundary_re() -> &'static pycompat::re::Re {
    pyre!(r"^(?:[=-]{3,}|Ran [0-9]+ tests?\b.*|FAILED \(.*\)|OK)$")
}

/// `str.splitlines()`: every Python line boundary, `\r\n` as one.
pub fn splitlines(s: &str) -> Vec<&str> {
    let mut lines = Vec::new();
    let mut start = 0;
    let mut chars = s.char_indices().peekable();
    while let Some((i, c)) = chars.next() {
        let boundary = matches!(
            c,
            '\n' | '\r' | '\u{0b}' | '\u{0c}' | '\u{1c}' | '\u{1d}' | '\u{1e}' | '\u{85}' | '\u{2028}' | '\u{2029}'
        );
        if boundary {
            lines.push(&s[start..i]);
            let mut end = i + c.len_utf8();
            if c == '\r' {
                if let Some(&(_, '\n')) = chars.peek() {
                    chars.next();
                    end += 1;
                }
            }
            start = end;
        }
    }
    if start < s.len() {
        lines.push(&s[start..]);
    }
    lines
}

fn size(value: &Value) -> usize {
    // Also fits callers using default json.dumps separators.
    pycompat::json::dumps_utf8(value).len()
}

fn location(path: &str, line: &str, workspace_root: Option<&str>) -> Option<String> {
    let mut path = path;
    if let Some(root) = workspace_root {
        let root = format!("{}/", text::rstrip_chars(root, "/"));
        if let Some(rest) = path.strip_prefix(root.as_str()) {
            path = rest;
        }
    }
    // PurePosixPath(path): relative parts drop empty and '.' components.
    let absolute = path.starts_with('/');
    let parts: Vec<&str> = path.split('/').filter(|p| !p.is_empty() && *p != ".").collect();
    if absolute
        || parts.is_empty()
        || parts.contains(&"..")
        || path.starts_with('<')
        || path.contains('\\')
        || path.chars().any(|c| (c as u32) < 32)
    {
        return None;
    }
    Some(format!("{}:{}", parts.join("/"), line))
}

/// Yield each ordinary traceback cause; reject ambiguous tail formatting.
/// One traceback cause: exception text, last workspace location, test label.
type Cause = (String, Option<String>, Option<String>);

fn parse(stderr: &str, workspace_root: Option<&str>) -> (Vec<Cause>, bool) {
    let lines = splitlines(stderr);
    let (mut test, mut errors, mut malformed): (Option<String>, Vec<_>, bool) = (None, Vec::new(), false);
    let mut index = 0;
    while index < lines.len() {
        if let Some(label) = test_re().fullmatch(lines[index]) {
            test = label.group(1).map(String::from);
        }
        if lines[index] != TRACEBACK {
            index += 1;
            continue;
        }
        index += 1;
        let (mut frames, mut found) = (0, None);
        while index < lines.len() {
            let line = lines[index];
            if let Some(frame) = frame_re().fullmatch(line) {
                frames += 1;
                let candidate = location(frame.group(1).unwrap_or(""), frame.group(2).unwrap_or(""), workspace_root);
                if candidate.is_some() {
                    found = candidate;
                }
            } else if line.starts_with("    ") && frames > 0 {
                // Source/caret display is data, not another cause.
            } else {
                break;
            }
            index += 1;
        }
        if index >= lines.len()
            || frames == 0
            || boundary_re().is_fullmatch(lines[index])
            || !exception_re().is_fullmatch(lines[index])
        {
            malformed = true;
            continue;
        }
        errors.push((lines[index].to_string(), found, test.clone()));
        index += 1;
        // Multi-line messages/notes are not silently shortened into a cause.
        if index < lines.len() && !lines[index].is_empty() && !boundary_re().is_fullmatch(lines[index]) {
            malformed = true;
        }
        test = None;
    }
    (errors, malformed)
}

fn set(summary: &mut Value, key: &str, value: Value) {
    summary.as_object_mut().expect("summary").insert(key.into(), value);
}

fn add(summary: &mut Value, key: &str, delta: i64) {
    let v = summary[key].as_i64().unwrap_or(0) + delta;
    set(summary, key, Value::from(v));
}

/// Return a JSON-safe projection within max_bytes; never mutate stderr.
///
/// ``parsed`` counts ordinary traceback blocks, ``unique`` distinct exact
/// exception texts. Grouped causes keep every distinct last workspace location.
/// Labels are optional and explicitly counted when omitted. Duplicate causes
/// retain their distinct test labels.
/// ``fallback`` means raw excerpts are still required (unknown/malformed
/// format, oversized input or no cause fits); it is never a success verdict.
pub fn python_traceback_summary(stderr: &Value, workspace_root: &Value, max_bytes: &Value) -> PyResult<Value> {
    let limit = match pyobj::int_i128(max_bytes) {
        Some(n) if n >= 512 => n,
        _ => return Err(PyErr::value("invalid_diagnostic_limit")),
    };
    let stderr = match stderr {
        Value::String(s) => s.as_str(),
        _ => return Err(PyErr::value("invalid_python_diagnostic_output")),
    };
    let root = match workspace_root {
        Value::Null => None,
        Value::String(s) => Some(s.as_str()),
        _ => return Err(PyErr::unsupported("workspace_root must reach the bridge as a str")),
    };
    let raw = stderr.as_bytes();
    let mut summary = serde_json::json!({
        "fallback": true, "raw_bytes": raw.len(), "raw_sha256": text::sha256_hex(raw), "parsed": 0,
        "unique": 0, "duplicates": 0, "omitted": 0, "omitted_test_labels": 0,
        "max_bytes": max_bytes.clone(), "errors": []});
    if raw.len() > MAX_PARSE_BYTES {
        set(&mut summary, "reason", Value::String("input_too_large".into()));
        return Ok(summary);
    }
    let fits = |summary: &Value| (size(summary) as i128) <= limit;
    let (errors, malformed) = parse(stderr, root);
    // unique: exception -> (locations, tests), in first-seen order.
    let mut unique: Vec<(String, Vec<String>, Vec<String>)> = Vec::new();
    for (exception, found, test) in &errors {
        let at = match unique.iter().position(|r| r.0 == *exception) {
            Some(at) => at,
            None => {
                unique.push((exception.clone(), Vec::new(), Vec::new()));
                unique.len() - 1
            }
        };
        let record = &mut unique[at];
        if let Some(location) = found {
            if !record.1.contains(location) {
                record.1.push(location.clone());
            }
        }
        if let Some(test) = test {
            if !record.2.contains(test) {
                record.2.push(test.clone());
            }
        }
    }
    set(&mut summary, "parsed", Value::from(errors.len()));
    set(&mut summary, "unique", Value::from(unique.len()));
    set(&mut summary, "duplicates", Value::from(errors.len() - unique.len()));
    set(&mut summary, "omitted", Value::from(unique.len()));
    set(&mut summary, "omitted_test_labels", Value::from(unique.iter().map(|r| r.2.len()).sum::<usize>()));
    let reason = if malformed {
        "malformed_traceback"
    } else if errors.is_empty() {
        "unrecognized_output"
    } else {
        "tracebacks"
    };
    set(&mut summary, "reason", Value::String(reason.into()));
    set(&mut summary, "fallback", Value::Bool(malformed || errors.is_empty()));
    let mut records = Vec::new();
    for record in &unique {
        let mut error = Map::new();
        error.insert("exception".into(), Value::String(record.0.clone()));
        error.insert("locations".into(), Value::Array(record.1.iter().cloned().map(Value::String).collect()));
        summary["errors"].as_array_mut().expect("errors").push(Value::Object(error));
        add(&mut summary, "omitted", -1);
        if !fits(&summary) {
            summary["errors"].as_array_mut().expect("errors").pop();
            add(&mut summary, "omitted", 1);
            // Preserve cause order; never replace an earlier oversized cause.
            break;
        }
        records.push(record);
    }
    if !errors.is_empty() && summary["errors"].as_array().is_some_and(|a| a.is_empty()) {
        set(&mut summary, "fallback", Value::Bool(true));
        set(&mut summary, "reason", Value::String("causes_too_large".into()));
    }
    for (index, record) in records.iter().enumerate() {
        for label in &record.2 {
            {
                let retained = summary["errors"][index].as_object_mut().expect("error");
                let tests = retained.entry("tests").or_insert_with(|| Value::Array(Vec::new()));
                tests.as_array_mut().expect("tests").push(Value::String(label.clone()));
            }
            add(&mut summary, "omitted_test_labels", -1);
            if !fits(&summary) {
                let retained = summary["errors"][index].as_object_mut().expect("error");
                let tests = retained["tests"].as_array_mut().expect("tests");
                tests.pop();
                if tests.is_empty() {
                    retained.shift_remove("tests");
                }
                add(&mut summary, "omitted_test_labels", 1);
                break;
            }
        }
    }
    Ok(summary)
}

pub fn bridge(function: &str, params: &Value, _state: &Value) -> Result<Value, String> {
    match function {
        "python_traceback_summary" => pyobj::reply(python_traceback_summary(
            &params["stderr"],
            &params["workspace_root"],
            &params["max_bytes"],
        )),
        _ => Err(format!("developer_python_diagnostics.{function} is not ported")),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn trace(exception: &str, path: &str) -> String {
        format!("----------------------------------------------------------------------\nTraceback (most recent call last):\n  File \"{path}\", line 12, in test_value\n    operation()\n{exception}\n\n")
    }

    #[test]
    fn splitlines_matches_python_boundaries() {
        assert_eq!(splitlines("a\r\nb\rc\u{2028}d\n"), vec!["a", "b", "c", "d"]);
        assert_eq!(splitlines(""), Vec::<&str>::new());
        assert_eq!(splitlines("a\n\nb"), vec!["a", "", "b"]);
    }

    #[test]
    fn groups_causes_and_keeps_workspace_locations() {
        let raw = trace("ValueError: one", "/owned/tests/a.py") + &trace("ValueError: one", "/owned/b.py");
        let s = python_traceback_summary(&json!(raw), &json!("/owned"), &json!(768)).unwrap();
        assert_eq!(s["fallback"], json!(false));
        assert_eq!(s["errors"][0]["locations"], json!(["tests/a.py:12", "b.py:12"]));
        assert_eq!((s["parsed"].as_u64(), s["unique"].as_u64()), (Some(2), Some(1)));
    }

    #[test]
    fn rejects_limits_and_non_text() {
        assert_eq!(python_traceback_summary(&json!(""), &json!(null), &json!(true)).unwrap_err().msg, "invalid_diagnostic_limit");
        assert_eq!(python_traceback_summary(&json!(null), &json!(null), &json!(768)).unwrap_err().msg, "invalid_python_diagnostic_output");
    }
}

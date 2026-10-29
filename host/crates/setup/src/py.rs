//! Small Python formatting rules the scripts' output depends on: `repr(str)`, `str(float)`,
//! `f"{x:.Nf}"`, the stderr text of an uncaught exception and of `SystemExit(text)`.

use earendel_data::pyjson::Val;
use earendel_host::resident_model::io::PyExc;
use num_traits::ToPrimitive;

/// `repr(str)`.
pub fn repr_str(s: &str) -> String {
    let quote = if s.contains('\'') && !s.contains('"') { '"' } else { '\'' };
    let mut out = String::new();
    out.push(quote);
    for c in s.chars() {
        match c {
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if c == quote => {
                out.push('\\');
                out.push(c);
            }
            c if pycompat::text::is_printable(c) => out.push(c),
            c if (c as u32) < 0x100 => out.push_str(&format!("\\x{:02x}", c as u32)),
            c if (c as u32) < 0x10000 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push_str(&format!("\\U{:08x}", c as u32)),
        }
    }
    out.push(quote);
    out
}

/// `repr(value)` of a JSON-shaped value (dict and list reprs, `True`, `None`, floats).
pub fn repr(v: &Val) -> String {
    match v {
        Val::Null => "None".into(),
        Val::Bool(true) => "True".into(),
        Val::Bool(false) => "False".into(),
        Val::Int(i) => i.to_string(),
        Val::Float(f) => float_repr(*f),
        Val::Str(s) => repr_str(s),
        Val::List(items) => format!("[{}]", items.iter().map(repr).collect::<Vec<_>>().join(", ")),
        Val::Dict(pairs) => format!("{{{}}}", pairs.iter().map(|(k, v)| format!("{}: {}", repr_str(k), repr(v))).collect::<Vec<_>>().join(", ")),
    }
}

/// `str(value)`.
pub fn str_of(v: &Val) -> String {
    match v {
        Val::Str(s) => s.clone(),
        other => repr(other),
    }
}

/// `repr(float)` / `str(float)`.
pub fn float_repr(f: f64) -> String {
    if f.is_nan() {
        return "nan".into();
    }
    if f.is_infinite() {
        return if f > 0.0 { "inf".into() } else { "-inf".into() };
    }
    pycompat::json::float_repr(f, true)
}

/// `f"{x:.{digits}f}"` (correctly rounded, half to even on the exact binary value, as CPython).
pub fn fixed(x: f64, digits: usize) -> String {
    if x.is_nan() {
        return "nan".into();
    }
    if x.is_infinite() {
        return if x > 0.0 { "inf".into() } else { "-inf".into() };
    }
    format!("{x:.digits$}")
}

/// `json.dumps(value, ensure_ascii=…, indent=…)` with Python's default separators.
pub fn dumps(v: &Val, ensure_ascii: bool, indent: Option<usize>) -> String {
    fn nl(out: &mut String, indent: Option<usize>, level: usize) {
        if let Some(n) = indent {
            out.push('\n');
            out.push_str(&" ".repeat(n * level));
        }
    }
    fn write(out: &mut String, v: &Val, ascii: bool, indent: Option<usize>, level: usize) {
        let item_sep = if indent.is_some() { "," } else { ", " };
        match v {
            Val::Null => out.push_str("null"),
            Val::Bool(true) => out.push_str("true"),
            Val::Bool(false) => out.push_str("false"),
            Val::Int(i) => out.push_str(&i.to_string()),
            Val::Float(f) if f.is_nan() => out.push_str("NaN"),
            Val::Float(f) if f.is_infinite() => out.push_str(if *f > 0.0 { "Infinity" } else { "-Infinity" }),
            Val::Float(f) => out.push_str(&float_repr(*f)),
            Val::Str(s) => pycompat::json::write_str(out, s, ascii),
            Val::List(items) => {
                if items.is_empty() {
                    out.push_str("[]");
                    return;
                }
                out.push('[');
                for (i, item) in items.iter().enumerate() {
                    if i > 0 {
                        out.push_str(item_sep);
                    }
                    nl(out, indent, level + 1);
                    write(out, item, ascii, indent, level + 1);
                }
                nl(out, indent, level);
                out.push(']');
            }
            Val::Dict(pairs) => {
                if pairs.is_empty() {
                    out.push_str("{}");
                    return;
                }
                out.push('{');
                for (i, (k, item)) in pairs.iter().enumerate() {
                    if i > 0 {
                        out.push_str(item_sep);
                    }
                    nl(out, indent, level + 1);
                    pycompat::json::write_str(out, k, ascii);
                    out.push_str(": ");
                    write(out, item, ascii, indent, level + 1);
                }
                nl(out, indent, level);
                out.push('}');
            }
        }
    }
    let mut out = String::new();
    write(&mut out, v, ensure_ascii, indent, 0);
    out
}

/// A dict literal.
pub fn dict(pairs: Vec<(&str, Val)>) -> Val {
    Val::dict(pairs)
}

/// A str value.
pub fn s(text: &str) -> Val {
    Val::Str(text.to_string())
}

/// A Python number as f64 (for arithmetic that is float in Python anyway).
pub fn as_f64(v: &Val) -> Option<f64> {
    match v {
        Val::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
        Val::Int(i) => i.to_f64(),
        Val::Float(f) => Some(*f),
        _ => None,
    }
}

/// The qualified name CPython prints for an exception class in a traceback's last line.
pub fn qualified(kind: &str) -> String {
    match kind {
        "HTTPError" | "URLError" => format!("urllib.error.{kind}"),
        "JSONDecodeError" => "json.decoder.JSONDecodeError".into(),
        "RemoteDisconnected" | "IncompleteRead" | "BadStatusLine" | "InvalidURL" => format!("http.client.{kind}"),
        "ReadError" | "CompressionError" | "HeaderError" | "OutsideDestinationError" | "AbsolutePathError" | "SpecialFileError"
        | "AbsoluteLinkError" | "LinkOutsideDestinationError" | "FilterError" | "ExtractError" => format!("tarfile.{kind}"),
        "InvalidFileException" => "plistlib.InvalidFileException".into(),
        "gaierror" => "socket.gaierror".into(),
        "BadGzipFile" => "gzip.BadGzipFile".into(),
        "ExpatError" => "xml.parsers.expat.ExpatError".into(),
        other => other.to_string(),
    }
}

/// The last line(s) of the traceback CPython prints for an uncaught `error` (the part a
/// differential compares; the frames above it are interpreter detail).
pub fn traceback_tail(error: &PyExc) -> String {
    let kind = qualified(error.kind());
    if error.message.is_empty() {
        kind
    } else {
        format!("{kind}: {}", error.message)
    }
}

/// What the interpreter does when an exception leaves `main`: `SystemExit(text)` prints the text
/// and exits 1, `SystemExit(int)` exits with it, anything else is a traceback and exit 1.
pub fn exit_with(error: &PyExc) -> i32 {
    if error.kind() == "SystemExit" {
        match error.args.first() {
            Some(serde_json::Value::Number(n)) => return n.as_i64().unwrap_or(1) as i32,
            Some(serde_json::Value::Null) | None => return 0,
            _ => {}
        }
        eprintln!("{}", error.message);
        return 1;
    }
    eprintln!("Traceback (most recent call last):");
    eprintln!("{}", traceback_tail(error));
    1
}

/// `raise SystemExit(text)`.
pub fn system_exit(text: impl Into<String>) -> PyExc {
    let text = text.into();
    let mut e = PyExc::new("SystemExit", text.clone());
    e.args = vec![serde_json::Value::String(text)];
    e
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn formats_like_cpython() {
        assert_eq!(repr_str("it's"), "\"it's\"");
        assert_eq!(repr_str("a\u{7}b"), "'a\\x07b'");
        assert_eq!(fixed(0.045, 2), "0.04");
        assert_eq!(fixed(2.675, 2), "2.67");
        assert_eq!(float_repr(45.0), "45.0");
    }
}

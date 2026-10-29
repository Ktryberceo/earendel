//! `json.loads` with CPython 3.12's exact `JSONDecodeError` messages and positions.
//!
//! The setup scripts print `str(error)` of a failed `json.loads` (prepare_models' error report,
//! tracebacks of the backup helpers), so the message is part of their output:
//! `"{msg}: line {lineno} column {colno} (char {pos})"` with positions in code points, as the C
//! scanner (`Modules/_json.c`, strict mode) reports them. Values are
//! [`earendel_data::pyjson::Val`] (arbitrary-size ints, `NaN`/`Infinity`, duplicate keys keep the
//! first position and the last value).

use earendel_data::pyjson::Val;
use earendel_host::resident_model::io::PyExc;
use num_bigint::BigInt;

/// `json.JSONDecodeError(msg, doc, pos)` as a [`PyExc`] (its `str()` carries line and column).
pub fn decode_error(msg: &str, doc: &[char], pos: usize) -> PyExc {
    let before = &doc[..pos.min(doc.len())];
    let lineno = before.iter().filter(|c| **c == '\n').count() + 1;
    let colno = match before.iter().rposition(|c| *c == '\n') {
        Some(i) => pos - i,
        None => pos + 1,
    };
    PyExc::new("JSONDecodeError", format!("{msg}: line {lineno} column {colno} (char {pos})"))
}

/// The deepest `[`/`{` nesting outside strings (a quick scan; strings are skipped roughly).
fn nesting(text: &str) -> usize {
    let (mut depth, mut max, mut in_str, mut escaped) = (0usize, 0usize, false, false);
    for b in text.bytes() {
        if in_str {
            match (escaped, b) {
                (true, _) => escaped = false,
                (false, b'\\') => escaped = true,
                (false, b'"') => in_str = false,
                _ => {}
            }
            continue;
        }
        match b {
            b'"' => in_str = true,
            b'[' | b'{' => {
                depth += 1;
                max = max.max(depth);
            }
            b']' | b'}' => depth = depth.saturating_sub(1),
            _ => {}
        }
    }
    max
}

/// `json.loads(text)`. Deeply nested documents are parsed on a thread with a large stack, so the
/// recursion reaches CPython's limit (`RecursionError`) instead of the thread's stack end.
pub fn loads_str(text: &str) -> Result<Val, PyExc> {
    if nesting(text) > 500 {
        let owned = text.to_string();
        let worker = std::thread::Builder::new().stack_size(1 << 30).spawn(move || loads_inner(&owned));
        return match worker {
            Ok(handle) => handle.join().unwrap_or_else(|_| Err(PyExc::new("RecursionError", "maximum recursion depth exceeded"))),
            Err(_) => Err(PyExc::new("MemoryError", "")),
        };
    }
    loads_inner(text)
}

fn loads_inner(text: &str) -> Result<Val, PyExc> {
    let doc: Vec<char> = text.chars().collect();
    if doc.first() == Some(&'\u{feff}') {
        return Err(decode_error("Unexpected UTF-8 BOM (decode using utf-8-sig)", &doc, 0));
    }
    let mut p = Parser { s: &doc, depth: 0 };
    let start = p.ws(0);
    let (value, end) = match p.scan_once(start) {
        Ok(v) => v,
        Err(Fail::Stop(i)) => return Err(decode_error("Expecting value", &doc, i)),
        Err(Fail::Error(e)) => return Err(e),
    };
    let end = p.ws(end);
    if end != doc.len() {
        return Err(decode_error("Extra data", &doc, end));
    }
    Ok(value)
}

/// `json.loads(bytes)`: `json.detect_encoding`, then the text.
pub fn loads_bytes(data: &[u8]) -> Result<Val, PyExc> {
    let text = decode_detected(data)?;
    loads_str(&text)
}

/// The text `json.loads(bytes)` decodes (UTF-8, `utf-8-sig`; UTF-16/32 by their NUL pattern).
pub fn decode_detected(b: &[u8]) -> Result<String, PyExc> {
    if b.starts_with(&[0xef, 0xbb, 0xbf]) {
        return utf8(&b[3..], 3);
    }
    let encoding = if b.starts_with(&[0xff, 0xfe, 0, 0]) || b.starts_with(&[0, 0, 0xfe, 0xff]) {
        "utf-32"
    } else if b.starts_with(&[0xff, 0xfe]) || b.starts_with(&[0xfe, 0xff]) {
        "utf-16"
    } else if b.len() >= 4 {
        match (b[0] == 0, b[1] == 0, b[2] == 0, b[3] == 0) {
            (true, false, _, _) => "utf-16-be",
            (true, true, _, _) => "utf-32-be",
            (false, true, false, _) => "utf-16-le",
            (false, true, true, true) => "utf-32-le",
            (false, true, true, false) => "utf-16-le",
            _ => "utf-8",
        }
    } else if b.len() == 2 {
        if b[0] == 0 {
            "utf-16-be"
        } else if b[1] == 0 {
            "utf-16-le"
        } else {
            "utf-8"
        }
    } else {
        "utf-8"
    };
    match encoding {
        "utf-8" => utf8(b, 0),
        other => decode_utf16_32(b, other),
    }
}

fn utf8(b: &[u8], offset: usize) -> Result<String, PyExc> {
    match std::str::from_utf8(b) {
        Ok(s) => Ok(s.to_string()),
        Err(e) => Err(unicode_error("utf-8", b, e.valid_up_to(), e.error_len(), offset)),
    }
}

/// `UnicodeDecodeError` as CPython words it for UTF-8 input.
pub fn unicode_error(codec: &str, b: &[u8], at: usize, len: Option<usize>, offset: usize) -> PyExc {
    let byte = b[at];
    let reason = match len {
        None => "unexpected end of data",
        Some(_) if (0x80..0xc2).contains(&byte) || byte > 0xf4 => "invalid start byte",
        Some(_) => "invalid continuation byte",
    };
    let position = at + offset;
    let text = match len {
        Some(n) if n > 1 => format!("'{codec}' codec can't decode bytes in position {position}-{}: {reason}", position + n - 1),
        None if b.len() - at > 1 => format!("'{codec}' codec can't decode bytes in position {position}-{}: {reason}", offset + b.len() - 1),
        _ => format!("'{codec}' codec can't decode byte 0x{byte:02x} in position {position}: {reason}"),
    };
    PyExc::new("UnicodeDecodeError", text)
}

fn decode_utf16_32(b: &[u8], encoding: &str) -> Result<String, PyExc> {
    let (unit, big) = match encoding {
        "utf-16" => (2, b.starts_with(&[0xfe, 0xff])),
        "utf-32" => (4, b.starts_with(&[0, 0, 0xfe, 0xff])),
        "utf-16-be" => (2, true),
        "utf-16-le" => (2, false),
        "utf-32-be" => (4, true),
        _ => (4, false),
    };
    let body = if encoding == "utf-16" || encoding == "utf-32" { &b[unit..] } else { b };
    let fail = || PyExc::new("UnicodeDecodeError", format!("'{encoding}' codec can't decode the data"));
    if body.len() % unit != 0 {
        return Err(fail());
    }
    let words: Vec<u32> = body
        .chunks(unit)
        .map(|c| {
            let mut v = 0u32;
            for i in 0..unit {
                let byte = if big { c[i] } else { c[unit - 1 - i] };
                v = (v << 8) | u32::from(byte);
            }
            v
        })
        .collect();
    if unit == 4 {
        return words.iter().map(|w| char::from_u32(*w).ok_or_else(fail)).collect();
    }
    let units: Vec<u16> = words.iter().map(|w| *w as u16).collect();
    String::from_utf16(&units).map_err(|_| fail())
}

enum Fail {
    /// `StopIteration(idx)`: the caller reports "Expecting value" at idx.
    Stop(usize),
    Error(PyExc),
}

struct Parser<'a> {
    s: &'a [char],
    depth: usize,
}

const MAX_DEPTH: usize = earendel_data::pyjson::MAX_DEPTH;

impl Parser<'_> {
    fn err(&self, msg: &str, pos: usize) -> Fail {
        Fail::Error(decode_error(msg, self.s, pos))
    }

    fn ws(&self, mut i: usize) -> usize {
        while i < self.s.len() && matches!(self.s[i], ' ' | '\t' | '\n' | '\r') {
            i += 1;
        }
        i
    }

    fn at(&self, i: usize) -> Option<char> {
        self.s.get(i).copied()
    }

    fn starts(&self, i: usize, lit: &str) -> bool {
        let n = lit.chars().count();
        i + n <= self.s.len() && self.s[i..i + n].iter().copied().eq(lit.chars())
    }

    fn scan_once(&mut self, i: usize) -> Result<(Val, usize), Fail> {
        let Some(c) = self.at(i) else { return Err(Fail::Stop(i)) };
        match c {
            '"' => {
                let (s, end) = self.scanstring(i + 1)?;
                Ok((Val::Str(s), end))
            }
            '{' | '[' => {
                self.depth += 1;
                if self.depth > MAX_DEPTH {
                    let what = if c == '{' { "object" } else { "array" };
                    return Err(Fail::Error(PyExc::new(
                        "RecursionError",
                        format!("maximum recursion depth exceeded while decoding a JSON {what} from a unicode string"),
                    )));
                }
                let r = if c == '{' { self.object(i + 1) } else { self.array(i + 1) };
                self.depth -= 1;
                r
            }
            'n' if self.starts(i, "null") => Ok((Val::Null, i + 4)),
            't' if self.starts(i, "true") => Ok((Val::Bool(true), i + 4)),
            'f' if self.starts(i, "false") => Ok((Val::Bool(false), i + 5)),
            'N' if self.starts(i, "NaN") => Ok((Val::Float(f64::NAN), i + 3)),
            'I' if self.starts(i, "Infinity") => Ok((Val::Float(f64::INFINITY), i + 8)),
            '-' if self.starts(i, "-Infinity") => Ok((Val::Float(f64::NEG_INFINITY), i + 9)),
            _ => self.number(i),
        }
    }

    fn number(&self, start: usize) -> Result<(Val, usize), Fail> {
        let digit = |i: usize| self.at(i).is_some_and(|c| c.is_ascii_digit());
        let mut i = start;
        if self.at(i) == Some('-') {
            i += 1;
        }
        match self.at(i) {
            Some('1'..='9') => {
                i += 1;
                while digit(i) {
                    i += 1;
                }
            }
            Some('0') => i += 1,
            _ => return Err(Fail::Stop(start)),
        }
        let mut float = false;
        if self.at(i) == Some('.') && digit(i + 1) {
            float = true;
            i += 2;
            while digit(i) {
                i += 1;
            }
        }
        if matches!(self.at(i), Some('e' | 'E')) {
            let e = i;
            i += 1;
            if matches!(self.at(i), Some('+' | '-')) {
                i += 1;
            }
            if digit(i) {
                float = true;
                while digit(i) {
                    i += 1;
                }
            } else {
                i = e;
            }
        }
        let text: String = self.s[start..i].iter().collect();
        if float {
            return Ok((Val::Float(text.parse::<f64>().unwrap_or(f64::NAN)), i));
        }
        let digits = text.trim_start_matches('-').len();
        if digits > 4300 {
            return Err(Fail::Error(PyExc::new(
                "ValueError",
                format!(
                    "Exceeds the limit (4300 digits) for integer string conversion: value has {digits} digits; use sys.set_int_max_str_digits() to increase the limit"
                ),
            )));
        }
        Ok((Val::Int(text.parse::<BigInt>().unwrap_or_default()), i))
    }

    fn object(&mut self, mut i: usize) -> Result<(Val, usize), Fail> {
        let mut pairs: Vec<(String, Val)> = Vec::new();
        i = self.ws(i);
        if self.at(i) != Some('}') {
            loop {
                if self.at(i) != Some('"') {
                    return Err(self.err("Expecting property name enclosed in double quotes", i));
                }
                let (key, end) = self.scanstring(i + 1)?;
                i = self.ws(end);
                if self.at(i) != Some(':') {
                    return Err(self.err("Expecting ':' delimiter", i));
                }
                i = self.ws(i + 1);
                let (value, end) = self.scan_once(i)?;
                match pairs.iter_mut().find(|(k, _)| *k == key) {
                    Some(slot) => slot.1 = value,
                    None => pairs.push((key, value)),
                }
                i = self.ws(end);
                if self.at(i) == Some('}') {
                    break;
                }
                if self.at(i) != Some(',') {
                    return Err(self.err("Expecting ',' delimiter", i));
                }
                i = self.ws(i + 1);
            }
        }
        Ok((Val::Dict(pairs), i + 1))
    }

    fn array(&mut self, mut i: usize) -> Result<(Val, usize), Fail> {
        let mut items = Vec::new();
        i = self.ws(i);
        if self.at(i) != Some(']') {
            loop {
                let (value, end) = self.scan_once(i)?;
                items.push(value);
                i = self.ws(end);
                if self.at(i) == Some(']') {
                    break;
                }
                if self.at(i) != Some(',') {
                    return Err(self.err("Expecting ',' delimiter", i));
                }
                i = self.ws(i + 1);
            }
        }
        Ok((Val::List(items), i + 1))
    }

    /// `scanstring(s, end)` with `strict=True`; `end` is just past the opening quote.
    fn scanstring(&self, mut end: usize) -> Result<(String, usize), Fail> {
        let begin = end - 1;
        let len = self.s.len();
        let mut out = String::new();
        loop {
            let mut next = end;
            let mut c = '\0';
            while next < len {
                c = self.s[next];
                if c == '"' || c == '\\' {
                    break;
                }
                if (c as u32) <= 0x1f {
                    return Err(self.err("Invalid control character at", next));
                }
                next += 1;
            }
            if next >= len {
                return Err(self.err("Unterminated string starting at", begin));
            }
            out.extend(&self.s[end..next]);
            if c == '"' {
                return Ok((out, next + 1));
            }
            next += 1;
            if next == len {
                return Err(self.err("Unterminated string starting at", begin));
            }
            let e = self.s[next];
            if e != 'u' {
                end = next + 1;
                let decoded = match e {
                    '"' => '"',
                    '\\' => '\\',
                    '/' => '/',
                    'b' => '\u{8}',
                    'f' => '\u{c}',
                    'n' => '\n',
                    'r' => '\r',
                    't' => '\t',
                    _ => return Err(self.err("Invalid \\escape", end - 2)),
                };
                out.push(decoded);
                continue;
            }
            next += 1;
            end = next + 4;
            if end >= len {
                return Err(self.err("Invalid \\uXXXX escape", next - 1));
            }
            let hex4 = |from: usize, to: usize| -> Option<u32> {
                let text: String = self.s[from..to].iter().collect();
                if text.chars().all(|c| c.is_ascii_hexdigit()) {
                    u32::from_str_radix(&text, 16).ok()
                } else {
                    None
                }
            };
            let Some(mut code) = hex4(next, end) else { return Err(self.err("Invalid \\uXXXX escape", end - 5)) };
            if (0xd800..0xdc00).contains(&code) && end + 6 < len && self.s[end] == '\\' && self.s[end + 1] == 'u' {
                let Some(low) = hex4(end + 2, end + 6) else { return Err(self.err("Invalid \\uXXXX escape", end + 1)) };
                if (0xdc00..0xe000).contains(&low) {
                    code = 0x10000 + ((code - 0xd800) << 10) + (low - 0xdc00);
                    end += 6;
                }
            }
            match char::from_u32(code) {
                Some(ch) => out.push(ch),
                // A lone surrogate: Rust strings cannot hold it (STATE D4). Python would load it.
                None => return Err(Fail::Error(PyExc::new("ValueError", "lone surrogate in JSON string (D4)"))),
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn msg(text: &str) -> String {
        loads_str(text).err().map(|e| e.message.clone()).unwrap_or_default()
    }

    #[test]
    fn messages_match_cpython_3_12() {
        assert_eq!(msg(""), "Expecting value: line 1 column 1 (char 0)");
        assert_eq!(msg("\n"), "Expecting value: line 2 column 1 (char 1)");
        assert_eq!(msg("{\"a\" 1}"), "Expecting ':' delimiter: line 1 column 6 (char 5)");
        assert_eq!(msg("{\"a\":1,}"), "Expecting property name enclosed in double quotes: line 1 column 8 (char 7)");
        assert_eq!(msg("[1,]"), "Expecting value: line 1 column 4 (char 3)");
        assert_eq!(msg("[1 2]"), "Expecting ',' delimiter: line 1 column 4 (char 3)");
        assert_eq!(msg("\"abc"), "Unterminated string starting at: line 1 column 1 (char 0)");
        assert_eq!(msg("{} x"), "Extra data: line 1 column 4 (char 3)");
        assert_eq!(msg("\"\\x\""), "Invalid \\escape: line 1 column 2 (char 1)");
    }

    #[test]
    fn values_keep_python_semantics() {
        let v = loads_str("{\"a\": 1, \"b\": 2.5, \"a\": 3}").unwrap();
        assert_eq!(earendel_data::pyjson::dumps(&v, false), "{\"a\":3,\"b\":2.5}");
    }
}

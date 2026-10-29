//! JSON values with CPython 3.12 semantics, for receipts and runner reports.
//!
//! `json.loads` (C scanner): `NaN`/`Infinity`, arbitrary-size ints (4300-digit limit), duplicate
//! keys keep the first position and the last value, `bytes` input with BOM/null-pattern
//! encoding detection, a `str` starting with U+FEFF is refused, nesting deeper than the C
//! recursion limit raises `RecursionError` (not a `ValueError`). Python equality: `True == 1 ==
//! 1.0`, dicts ignore order. `json.dumps(sort_keys=True, separators=(',', ':'))` with
//! `ensure_ascii`. Lone surrogates cannot be held by Rust strings: every input containing one
//! fails to parse, which is what every caller in this crate already reports for such input
//! (no receipt or report holding a lone surrogate can pass validation).

use num_bigint::BigInt;
use num_traits::{ToPrimitive, Zero};

#[derive(Clone, Debug)]
pub enum Val {
    Null,
    Bool(bool),
    Int(BigInt),
    Float(f64),
    Str(String),
    List(Vec<Val>),
    Dict(Vec<(String, Val)>),
}

/// Why `json.loads` failed: a `ValueError` (caught by the callers) or a `RecursionError`.
#[derive(Debug, PartialEq, Eq)]
pub enum LoadError {
    Value,
    Recursion,
}

/// Deepest nesting `json.loads` accepts at the top of a CPython 3.12.14 stack (measured: 9,997
/// nested arrays or objects parse, 9,998 raise RecursionError).
pub const MAX_DEPTH: usize = 9997;

impl Val {
    pub fn int(v: i64) -> Val {
        Val::Int(BigInt::from(v))
    }

    pub fn str(s: impl Into<String>) -> Val {
        Val::Str(s.into())
    }

    pub fn dict(pairs: Vec<(&str, Val)>) -> Val {
        Val::Dict(pairs.into_iter().map(|(k, v)| (k.to_string(), v)).collect())
    }

    /// `d[key]` for a dict; `None` for a missing key or a non-dict.
    pub fn get(&self, key: &str) -> Option<&Val> {
        match self {
            Val::Dict(pairs) => pairs.iter().find(|(k, _)| k == key).map(|(_, v)| v),
            _ => None,
        }
    }

    /// `d[key] = value` keeping the first position (Python dict assignment).
    pub fn set(&mut self, key: &str, value: Val) {
        if let Val::Dict(pairs) = self {
            if let Some(slot) = pairs.iter_mut().find(|(k, _)| k == key) {
                slot.1 = value;
            } else {
                pairs.push((key.to_string(), value));
            }
        }
    }

    pub fn as_str(&self) -> Option<&str> {
        match self {
            Val::Str(s) => Some(s),
            _ => None,
        }
    }

    /// `type(v) is int` (bool excluded).
    pub fn as_exact_int(&self) -> Option<&BigInt> {
        match self {
            Val::Int(i) => Some(i),
            _ => None,
        }
    }

    pub fn is_none(&self) -> bool {
        matches!(self, Val::Null)
    }

    /// Python truthiness.
    pub fn truthy(&self) -> bool {
        match self {
            Val::Null => false,
            Val::Bool(b) => *b,
            Val::Int(i) => !i.is_zero(),
            Val::Float(f) => *f != 0.0,
            Val::Str(s) => !s.is_empty(),
            Val::List(l) => !l.is_empty(),
            Val::Dict(d) => !d.is_empty(),
        }
    }

    /// The set of keys (dict) as Python's `set(value)` would see them; `None` when the value
    /// is not a dict (`set()` of lists/strings never matches a key set *and* indexes like a
    /// dict afterwards, so every caller fails either way).
    pub fn key_set_is(&self, keys: &[&str]) -> bool {
        match self {
            Val::Dict(pairs) => pairs.len() == keys.len() && keys.iter().all(|k| pairs.iter().any(|(p, _)| p == k)),
            _ => false,
        }
    }
}

impl Drop for Val {
    /// Iterative, so dropping a 9,997-level value cannot overflow a thread's stack.
    fn drop(&mut self) {
        fn children(v: &mut Val, stack: &mut Vec<Val>) {
            match v {
                Val::List(items) => stack.append(items),
                Val::Dict(pairs) => stack.extend(std::mem::take(pairs).into_iter().map(|(_, v)| v)),
                _ => {}
            }
        }
        let mut stack = Vec::new();
        children(self, &mut stack);
        while let Some(mut v) = stack.pop() {
            children(&mut v, &mut stack);
        }
    }
}

fn num_eq_int_float(i: &BigInt, f: f64) -> bool {
    if !f.is_finite() || f.fract() != 0.0 {
        return false;
    }
    // Exact comparison, like CPython's int/float rich compare: Rust prints an integral f64
    // with its exact decimal expansion.
    format!("{f:.0}").parse::<BigInt>().map(|v| v == *i).unwrap_or(false)
}

/// Python `==` for JSON-shaped values.
pub fn py_eq(a: &Val, b: &Val) -> bool {
    use Val::*;
    let num = |v: &Val| -> Option<Result<BigInt, f64>> {
        match v {
            Bool(x) => Some(Ok(BigInt::from(*x as i64))),
            Int(i) => Some(Ok(i.clone())),
            Float(f) => Some(Err(*f)),
            _ => None,
        }
    };
    if let (Some(x), Some(y)) = (num(a), num(b)) {
        return match (x, y) {
            (Ok(x), Ok(y)) => x == y,
            (Ok(i), Err(f)) | (Err(f), Ok(i)) => num_eq_int_float(&i, f),
            (Err(x), Err(y)) => x == y,
        };
    }
    match (a, b) {
        (Null, Null) => true,
        (Str(x), Str(y)) => x == y,
        (List(x), List(y)) => x.len() == y.len() && x.iter().zip(y).all(|(p, q)| py_eq(p, q)),
        (Dict(x), Dict(y)) => {
            x.len() == y.len()
                && x.iter().all(|(k, v)| y.iter().any(|(k2, v2)| k == k2 && py_eq(v, v2)))
        }
        _ => false,
    }
}

// ----------------------------------------------------------------------------- loads

/// `json.loads(bytes)`: `detect_encoding` + `decode(..., 'surrogatepass')`.
pub fn loads_bytes(raw: &[u8]) -> Result<Val, LoadError> {
    let text = decode_detected(raw).ok_or(LoadError::Value)?;
    parse(&text)
}

/// `json.loads(str)`.
pub fn loads_str(text: &str) -> Result<Val, LoadError> {
    if text.starts_with('\u{feff}') {
        return Err(LoadError::Value);
    }
    parse(text)
}

fn decode_detected(b: &[u8]) -> Option<String> {
    const BOM32_BE: &[u8] = &[0, 0, 0xfe, 0xff];
    const BOM32_LE: &[u8] = &[0xff, 0xfe, 0, 0];
    if b.starts_with(BOM32_BE) || b.starts_with(BOM32_LE) {
        let le = b.starts_with(BOM32_LE);
        return decode_utf32(&b[4..], le);
    }
    if b.starts_with(&[0xfe, 0xff]) || b.starts_with(&[0xff, 0xfe]) {
        let le = b.starts_with(&[0xff, 0xfe]);
        return decode_utf16(&b[2..], le);
    }
    if let Some(rest) = b.strip_prefix(&[0xef, 0xbb, 0xbf]) {
        return String::from_utf8(rest.to_vec()).ok();
    }
    if b.len() >= 4 {
        if b[0] == 0 {
            return if b[1] != 0 { decode_utf16(b, false) } else { decode_utf32(b, false) };
        }
        if b[1] == 0 {
            return if b[2] != 0 || b[3] != 0 { decode_utf16(b, true) } else { decode_utf32(b, true) };
        }
    } else if b.len() == 2 {
        if b[0] == 0 {
            return decode_utf16(b, false);
        }
        if b[1] == 0 {
            return decode_utf16(b, true);
        }
    }
    String::from_utf8(b.to_vec()).ok()
}

fn decode_utf16(b: &[u8], le: bool) -> Option<String> {
    if !b.len().is_multiple_of(2) {
        return None;
    }
    let units = b.chunks(2).map(|c| if le { u16::from_le_bytes([c[0], c[1]]) } else { u16::from_be_bytes([c[0], c[1]]) });
    // surrogatepass would keep lone surrogates; they can never validate (module doc).
    char::decode_utf16(units).collect::<Result<String, _>>().ok()
}

fn decode_utf32(b: &[u8], le: bool) -> Option<String> {
    if !b.len().is_multiple_of(4) {
        return None;
    }
    b.chunks(4)
        .map(|c| {
            let v = if le { u32::from_le_bytes([c[0], c[1], c[2], c[3]]) } else { u32::from_be_bytes([c[0], c[1], c[2], c[3]]) };
            char::from_u32(v)
        })
        .collect()
}

struct Parser<'a> {
    s: &'a [u8],
    text: &'a str,
    i: usize,
}

fn parse(text: &str) -> Result<Val, LoadError> {
    let mut p = Parser { s: text.as_bytes(), text, i: 0 };
    p.ws();
    let v = p.value()?;
    p.ws();
    if p.i != p.s.len() {
        return Err(LoadError::Value);
    }
    Ok(v)
}

/// An open container of the iterative parser (no recursion: 9,997 levels must parse on any
/// thread's stack).
enum Frame {
    List(Vec<Val>),
    Dict(Vec<(String, Val)>, String),
}

impl Parser<'_> {
    fn ws(&mut self) {
        while self.i < self.s.len() && matches!(self.s[self.i], b' ' | b'\t' | b'\n' | b'\r') {
            self.i += 1;
        }
    }

    fn starts(&self, lit: &str) -> bool {
        self.s[self.i..].starts_with(lit.as_bytes())
    }

    fn peek(&self) -> Option<u8> {
        self.s.get(self.i).copied()
    }

    /// `"key"` `:` with the surrounding whitespace, positioned on the value.
    fn key(&mut self) -> Result<String, LoadError> {
        if self.peek() != Some(b'"') {
            return Err(LoadError::Value);
        }
        self.i += 1;
        let key = self.string()?;
        self.ws();
        if self.peek() != Some(b':') {
            return Err(LoadError::Value);
        }
        self.i += 1;
        self.ws();
        Ok(key)
    }

    fn value(&mut self) -> Result<Val, LoadError> {
        let mut stack: Vec<Frame> = Vec::new();
        'value: loop {
            // Parse one value start; containers push a frame and loop for their first item.
            let Some(c) = self.peek() else { return Err(LoadError::Value) };
            let mut value = match c {
                b'[' | b'{' => {
                    if stack.len() >= MAX_DEPTH {
                        return Err(LoadError::Recursion);
                    }
                    self.i += 1;
                    self.ws();
                    if c == b'[' {
                        if self.peek() == Some(b']') {
                            self.i += 1;
                            Val::List(Vec::new())
                        } else {
                            stack.push(Frame::List(Vec::new()));
                            continue 'value;
                        }
                    } else if self.peek() == Some(b'}') {
                        self.i += 1;
                        Val::Dict(Vec::new())
                    } else {
                        let key = self.key()?;
                        stack.push(Frame::Dict(Vec::new(), key));
                        continue 'value;
                    }
                }
                _ => self.scalar(c)?,
            };
            // Attach the finished value to its parents, closing containers as they end.
            loop {
                match stack.last_mut() {
                    None => return Ok(value),
                    Some(Frame::List(items)) => {
                        items.push(value);
                        self.ws();
                        match self.peek() {
                            Some(b',') => {
                                self.i += 1;
                                self.ws();
                                continue 'value;
                            }
                            Some(b']') => {
                                self.i += 1;
                                let Some(Frame::List(items)) = stack.pop() else { unreachable!() };
                                value = Val::List(items);
                            }
                            _ => return Err(LoadError::Value),
                        }
                    }
                    Some(Frame::Dict(pairs, key)) => {
                        let key = std::mem::take(key);
                        if let Some(slot) = pairs.iter_mut().find(|(k, _)| *k == key) {
                            slot.1 = value;
                        } else {
                            pairs.push((key, value));
                        }
                        self.ws();
                        match self.peek() {
                            Some(b',') => {
                                self.i += 1;
                                self.ws();
                                let next = self.key()?;
                                if let Some(Frame::Dict(_, key)) = stack.last_mut() {
                                    *key = next;
                                }
                                continue 'value;
                            }
                            Some(b'}') => {
                                self.i += 1;
                                let Some(Frame::Dict(pairs, _)) = stack.pop() else { unreachable!() };
                                value = Val::Dict(pairs);
                            }
                            _ => return Err(LoadError::Value),
                        }
                    }
                }
            }
        }
    }

    fn scalar(&mut self, c: u8) -> Result<Val, LoadError> {
        match c {
            b'"' => {
                self.i += 1;
                Ok(Val::Str(self.string()?))
            }
            b'n' if self.starts("null") => {
                self.i += 4;
                Ok(Val::Null)
            }
            b't' if self.starts("true") => {
                self.i += 4;
                Ok(Val::Bool(true))
            }
            b'f' if self.starts("false") => {
                self.i += 5;
                Ok(Val::Bool(false))
            }
            b'N' if self.starts("NaN") => {
                self.i += 3;
                Ok(Val::Float(f64::NAN))
            }
            b'I' if self.starts("Infinity") => {
                self.i += 8;
                Ok(Val::Float(f64::INFINITY))
            }
            b'-' if self.starts("-Infinity") => {
                self.i += 9;
                Ok(Val::Float(f64::NEG_INFINITY))
            }
            _ => self.number(),
        }
    }

    fn number(&mut self) -> Result<Val, LoadError> {
        let s = self.s;
        let start = self.i;
        let mut i = self.i;
        if s.get(i) == Some(&b'-') {
            i += 1;
        }
        match s.get(i) {
            Some(b'0') => i += 1,
            Some(b'1'..=b'9') => {
                while matches!(s.get(i), Some(b'0'..=b'9')) {
                    i += 1;
                }
            }
            _ => return Err(LoadError::Value),
        }
        let mut float = false;
        if s.get(i) == Some(&b'.') && matches!(s.get(i + 1), Some(b'0'..=b'9')) {
            float = true;
            i += 1;
            while matches!(s.get(i), Some(b'0'..=b'9')) {
                i += 1;
            }
        }
        if matches!(s.get(i), Some(b'e' | b'E')) {
            let mut j = i + 1;
            if matches!(s.get(j), Some(b'+' | b'-')) {
                j += 1;
            }
            if matches!(s.get(j), Some(b'0'..=b'9')) {
                float = true;
                while matches!(s.get(j), Some(b'0'..=b'9')) {
                    j += 1;
                }
                i = j;
            }
        }
        self.i = i;
        let text = &self.text[start..i];
        if float {
            text.parse::<f64>().map(Val::Float).map_err(|_| LoadError::Value)
        } else {
            let digits = text.trim_start_matches('-').len();
            if digits > 4300 {
                return Err(LoadError::Value); // int max_str_digits
            }
            text.parse::<BigInt>().map(Val::Int).map_err(|_| LoadError::Value)
        }
    }

    fn hex4(&mut self) -> Result<u32, LoadError> {
        let h = self.s.get(self.i..self.i + 4).ok_or(LoadError::Value)?;
        let mut v = 0u32;
        for &c in h {
            v = v * 16 + (c as char).to_digit(16).ok_or(LoadError::Value)?;
        }
        self.i += 4;
        Ok(v)
    }

    fn string(&mut self) -> Result<String, LoadError> {
        let mut out = String::new();
        loop {
            let start = self.i;
            while self.i < self.s.len() && self.s[self.i] != b'"' && self.s[self.i] != b'\\' {
                if self.s[self.i] < 0x20 {
                    return Err(LoadError::Value);
                }
                self.i += 1;
            }
            out.push_str(&self.text[start..self.i]);
            let Some(&c) = self.s.get(self.i) else { return Err(LoadError::Value) };
            self.i += 1;
            if c == b'"' {
                return Ok(out);
            }
            let Some(&e) = self.s.get(self.i) else { return Err(LoadError::Value) };
            self.i += 1;
            match e {
                b'"' => out.push('"'),
                b'\\' => out.push('\\'),
                b'/' => out.push('/'),
                b'b' => out.push('\x08'),
                b'f' => out.push('\x0c'),
                b'n' => out.push('\n'),
                b'r' => out.push('\r'),
                b't' => out.push('\t'),
                b'u' => {
                    let mut u = self.hex4()?;
                    if (0xd800..0xdc00).contains(&u) && self.starts("\\u") {
                        let save = self.i;
                        self.i += 2;
                        let low = self.hex4()?;
                        if (0xdc00..0xe000).contains(&low) {
                            u = 0x10000 + ((u - 0xd800) << 10) + (low - 0xdc00);
                        } else {
                            self.i = save;
                        }
                    }
                    // A lone surrogate: see the module doc.
                    out.push(char::from_u32(u).ok_or(LoadError::Value)?);
                }
                _ => return Err(LoadError::Value),
            }
        }
    }
}

// ----------------------------------------------------------------------------- dumps

/// `json.dumps(value, sort_keys=sort, separators=(',', ':'))` (ensure_ascii, allow_nan).
pub fn dumps(value: &Val, sort: bool) -> String {
    let mut out = String::new();
    write(&mut out, value, sort);
    out
}

fn write(out: &mut String, value: &Val, sort: bool) {
    match value {
        Val::Null => out.push_str("null"),
        Val::Bool(true) => out.push_str("true"),
        Val::Bool(false) => out.push_str("false"),
        Val::Int(i) => out.push_str(&i.to_string()),
        Val::Float(f) => out.push_str(&pycompat::json::float_repr(*f, true)),
        Val::Str(s) => pycompat::json::write_str(out, s, true),
        Val::List(items) => {
            out.push('[');
            for (n, item) in items.iter().enumerate() {
                if n > 0 {
                    out.push(',');
                }
                write(out, item, sort);
            }
            out.push(']');
        }
        Val::Dict(pairs) => {
            let mut refs: Vec<&(String, Val)> = pairs.iter().collect();
            if sort {
                refs.sort_by(|a, b| a.0.cmp(&b.0));
            }
            out.push('{');
            for (n, (k, v)) in refs.into_iter().enumerate() {
                if n > 0 {
                    out.push(',');
                }
                pycompat::json::write_str(out, k, true);
                out.push(':');
                write(out, v, sort);
            }
            out.push('}');
        }
    }
}

/// `int` → `i64` when it fits.
pub fn small(i: &BigInt) -> Option<i64> {
    i.to_i64()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn python_loads_and_equality() {
        let v = loads_str(r#"{"a":1,"b":[true,1.0,NaN,-Infinity],"a":2}"#).unwrap();
        assert_eq!(dumps(&v, false), r#"{"a":2,"b":[true,1.0,NaN,-Infinity]}"#);
        assert!(py_eq(&Val::Bool(true), &Val::Float(1.0)));
        assert!(py_eq(&Val::int(3), &Val::Float(3.0)));
        assert!(!py_eq(&Val::Float(f64::NAN), &Val::Float(f64::NAN)));
        assert!(!py_eq(&loads_str("9007199254740993").unwrap(), &Val::Float(9007199254740992.0)));
        assert!(loads_str("\u{feff}1").is_err());
        assert!(loads_bytes(b"\xef\xbb\xbf1").is_ok());
        assert!(loads_bytes(&[b'1', 0]).is_ok()); // utf-16-le "1"
        assert!(matches!(loads_str(&"1".repeat(4301)), Err(LoadError::Value)));
        assert!(matches!(loads_str(&("[".repeat(9998) + &"]".repeat(9998))), Err(LoadError::Recursion)));
        assert!(loads_str(&("[".repeat(9997) + &"]".repeat(9997))).is_ok());
        assert!(loads_str("\"\\ud800\"").is_err());
        assert_eq!(dumps(&loads_str("\"\\ud83d\\ude00\\u007f\"").unwrap(), true), "\"\\ud83d\\ude00\\u007f\"");
        assert!(loads_str("[1,]").is_err());
        assert!(loads_str("01").is_err());
        assert!(loads_str("1.").is_err());
    }
}

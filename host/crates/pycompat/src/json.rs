//! `json.dumps` byte for byte. The host hashes, counts and sends JSON as prompts, so its bytes are
//! part of the behaviour (rust-migration README §2.2 item 6): Python's separators, `ensure_ascii`
//! escapes (surrogate pairs for astral characters), float `repr` (`1e+16`, `1e-05`, `1.0`) and
//! insertion order (serde_json `preserve_order`).

use serde_json::{Map, Number, Value};

#[derive(Debug, Clone)]
pub struct Dumps {
    pub ensure_ascii: bool,
    pub sort_keys: bool,
    pub indent: Option<usize>,
    pub item_sep: String,
    pub key_sep: String,
    pub allow_nan: bool,
}

impl Default for Dumps {
    fn default() -> Self {
        Dumps { ensure_ascii: true, sort_keys: false, indent: None, item_sep: ", ".into(), key_sep: ": ".into(), allow_nan: true }
    }
}

impl Dumps {
    pub fn new() -> Self {
        Self::default()
    }
    pub fn ascii(mut self, on: bool) -> Self {
        self.ensure_ascii = on;
        self
    }
    pub fn sorted(mut self, on: bool) -> Self {
        self.sort_keys = on;
        self
    }
    /// `indent=n`: Python then uses `','` between items unless separators are given.
    pub fn indent(mut self, n: usize) -> Self {
        self.indent = Some(n);
        self.item_sep = ",".into();
        self
    }
    pub fn separators(mut self, item: &str, key: &str) -> Self {
        self.item_sep = item.into();
        self.key_sep = key.into();
        self
    }
    /// `separators=(',', ':')`.
    pub fn compact(self) -> Self {
        self.separators(",", ":")
    }
    pub fn no_nan(mut self) -> Self {
        self.allow_nan = false;
        self
    }

    pub fn dumps(&self, value: &Value) -> String {
        let mut out = String::new();
        self.write(&mut out, value, 0);
        out
    }

    fn newline(&self, out: &mut String, level: usize) {
        if let Some(n) = self.indent {
            out.push('\n');
            for _ in 0..n * level {
                out.push(' ');
            }
        }
    }

    fn write(&self, out: &mut String, value: &Value, level: usize) {
        match value {
            Value::Null => out.push_str("null"),
            Value::Bool(true) => out.push_str("true"),
            Value::Bool(false) => out.push_str("false"),
            Value::Number(n) => out.push_str(&number(n, self.allow_nan)),
            Value::String(s) => write_str(out, s, self.ensure_ascii),
            Value::Array(items) => {
                if items.is_empty() {
                    out.push_str("[]");
                    return;
                }
                out.push('[');
                self.newline(out, level + 1);
                for (i, item) in items.iter().enumerate() {
                    if i > 0 {
                        out.push_str(&self.item_sep);
                        self.newline(out, level + 1);
                    }
                    self.write(out, item, level + 1);
                }
                self.newline(out, level);
                out.push(']');
            }
            Value::Object(map) => {
                if map.is_empty() {
                    out.push_str("{}");
                    return;
                }
                out.push('{');
                self.newline(out, level + 1);
                let mut keys: Vec<&String> = map.keys().collect();
                if self.sort_keys {
                    // Python sorts str keys by code point; UTF-8 byte order is the same order.
                    keys.sort();
                }
                for (i, key) in keys.into_iter().enumerate() {
                    if i > 0 {
                        out.push_str(&self.item_sep);
                        self.newline(out, level + 1);
                    }
                    write_str(out, key, self.ensure_ascii);
                    out.push_str(&self.key_sep);
                    self.write(out, &map[key], level + 1);
                }
                self.newline(out, level);
                out.push('}');
            }
        }
    }
}

/// `json.dumps(value)` with Python's defaults.
pub fn dumps(value: &Value) -> String {
    Dumps::default().dumps(value)
}

/// `json.dumps(value, ensure_ascii=False)`.
pub fn dumps_utf8(value: &Value) -> String {
    Dumps::default().ascii(false).dumps(value)
}

pub fn write_str(out: &mut String, s: &str, ensure_ascii: bool) {
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\x08' => out.push_str("\\b"),
            '\x0c' => out.push_str("\\f"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c if ensure_ascii && (c as u32) > 0x7e => {
                let mut units = [0u16; 2];
                for unit in c.encode_utf16(&mut units) {
                    out.push_str(&format!("\\u{:04x}", unit));
                }
            }
            c => out.push(c),
        }
    }
    out.push('"');
}

fn number(n: &Number, allow_nan: bool) -> String {
    let text = n.to_string();
    if text.bytes().all(|b| b.is_ascii_digit() || b == b'-') {
        // An integer, any size; Python's int has no negative zero (`json.loads("-0")` is 0).
        return if text == "-0" { "0".into() } else { text };
    }
    float_repr(text.parse::<f64>().expect("number"), allow_nan)
}

/// Python `float.__repr__`: shortest round-trip digits; scientific outside 1e-4 ≤ |x| < 1e16.
pub fn float_repr(x: f64, allow_nan: bool) -> String {
    if x.is_nan() || x.is_infinite() {
        assert!(allow_nan, "Out of range float values are not JSON compliant");
        return if x.is_nan() { "NaN".into() } else if x > 0.0 { "Infinity".into() } else { "-Infinity".into() };
    }
    if x == 0.0 {
        return if x.is_sign_negative() { "-0.0".into() } else { "0.0".into() };
    }
    let sci = format!("{:e}", x); // shortest digits, e.g. "-1.25e-5"
    let (mantissa, exp) = sci.split_once('e').unwrap();
    let exp: i32 = exp.parse().unwrap();
    let negative = mantissa.starts_with('-');
    let digits: String = mantissa.chars().filter(|c| c.is_ascii_digit()).collect();
    let mut out = String::new();
    if negative {
        out.push('-');
    }
    if (-4..16).contains(&exp) {
        if exp < 0 {
            out.push_str("0.");
            for _ in 0..(-exp - 1) {
                out.push('0');
            }
            out.push_str(&digits);
        } else {
            let point = exp as usize + 1;
            if digits.len() <= point {
                out.push_str(&digits);
                for _ in digits.len()..point {
                    out.push('0');
                }
                out.push_str(".0");
            } else {
                out.push_str(&digits[..point]);
                out.push('.');
                out.push_str(&digits[point..]);
            }
        }
    } else {
        out.push_str(&digits[..1]);
        if digits.len() > 1 {
            out.push('.');
            out.push_str(&digits[1..]);
        }
        out.push('e');
        out.push(if exp < 0 { '-' } else { '+' });
        out.push_str(&format!("{:02}", exp.abs()));
    }
    out
}

/// A JSON number from an `f64`, kept as Python would print it.
pub fn float(x: f64) -> Value {
    Value::Number(float_repr(x, true).parse::<Number>().unwrap_or_else(|_| Number::from(0)))
}

pub fn obj(pairs: Vec<(&str, Value)>) -> Value {
    let mut map = Map::new();
    for (k, v) in pairs {
        map.insert(k.to_string(), v);
    }
    Value::Object(map)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn python_defaults() {
        let v: Value = serde_json::from_str(r#"{"b": [1, 2.5, "è😀"], "a": {"x": null, "y": true}}"#).unwrap();
        assert_eq!(dumps(&v), r#"{"b": [1, 2.5, "\u00e8\ud83d\ude00"], "a": {"x": null, "y": true}}"#);
        assert_eq!(Dumps::new().ascii(false).sorted(true).compact().dumps(&v), r#"{"a":{"x":null,"y":true},"b":[1,2.5,"è😀"]}"#);
        assert_eq!(Dumps::new().indent(2).dumps(&json!({"a": [1], "e": []})), "{\n  \"a\": [\n    1\n  ],\n  \"e\": []\n}");
    }

    #[test]
    fn floats_like_repr() {
        for (x, s) in [(1e16, "1e+16"), (1e-5, "1e-05"), (1.0, "1.0"), (0.0001, "0.0001"), (123456.789, "123456.789"),
                       (1e15, "1000000000000000.0"), (-2.5e-7, "-2.5e-07"), (0.1 + 0.2, "0.30000000000000004"), (1.5e300, "1.5e+300")] {
            assert_eq!(float_repr(x, true), s);
        }
    }

    #[test]
    fn control_characters() {
        assert_eq!(dumps(&json!("a\u{1}\u{7f}\u{8}")), "\"a\\u0001\\u007f\\b\"");
        assert_eq!(dumps_utf8(&json!("a\u{1}\u{7f}")), "\"a\\u0001\u{7f}\"");
    }
}

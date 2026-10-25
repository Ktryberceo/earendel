//! Probe of every Unicode-dependent pycompat function over all code points, for
//! `tests/rust_port/unicode_diff.py` (CPython 3.12.14 = Unicode 15.0 is the reference, D6).
//! Test tooling only: no host code calls it.

use pycompat::re::{self, Re};
use pycompat::{decimal, text};
use serde_json::{json, Map, Value};

/// Every code point a Rust `char` can hold.
fn chars() -> impl Iterator<Item = char> {
    (0..=0x10FFFFu32).filter_map(char::from_u32)
}

fn ranges(mut pred: impl FnMut(char) -> bool) -> Value {
    let mut out: Vec<(u32, u32)> = Vec::new();
    for c in chars() {
        if pred(c) {
            let n = c as u32;
            match out.last_mut() {
                Some(last) if last.1 + 1 == n || (last.1 == 0xD7FF && n == 0xE000) => last.1 = n,
                _ => out.push((n, n)),
            }
        }
    }
    json!(out)
}

/// `[[cp, result]]` for every code point whose result differs from the character itself.
fn mapping(f: impl Fn(char) -> String) -> Value {
    let mut out = Vec::new();
    for c in chars() {
        let r = f(c);
        if r.chars().ne(std::iter::once(c)) {
            out.push(json!([c as u32, r]));
        }
    }
    Value::Array(out)
}

fn dump() -> Value {
    let mut pred = Map::new();
    let mut map = Map::new();
    pred.insert("is_space".into(), ranges(text::is_space));
    pred.insert("split_ws".into(), ranges(|c| text::split_ws(&format!("a{c}b")).len() == 2));
    pred.insert("strip".into(), ranges(|c| text::strip(&format!("{c}a{c}")) == "a"));
    pred.insert("is_alnum".into(), ranges(text::is_alnum));
    pred.insert("is_digit".into(), ranges(text::is_digit));
    pred.insert("is_decimal".into(), ranges(text::is_decimal));
    pred.insert("is_printable".into(), ranges(text::is_printable));
    pred.insert("is_cased".into(), ranges(text::is_cased));
    pred.insert("is_case_ignorable".into(), ranges(text::is_case_ignorable));
    // Final sigma context: ς when a cased character precedes and none follows, skipping
    // case-ignorable characters.
    pred.insert("sigma_after".into(), ranges(|c| text::lower(&format!("{c}\u{3a3}")).ends_with('\u{3c2}')));
    pred.insert("sigma_skip".into(), ranges(|c| text::lower(&format!("A{c}\u{3a3}")).ends_with('\u{3c2}')));
    pred.insert("sigma_before".into(), ranges(|c| text::lower(&format!("A\u{3a3}{c}")).starts_with("a\u{3c2}")));
    pred.insert("title_cased".into(), ranges(|c| text::title(&format!("{c}a")).ends_with('a')));
    map.insert("lower".into(), mapping(|c| text::lower(&c.to_string())));
    map.insert("upper".into(), mapping(|c| text::upper(&c.to_string())));
    map.insert("title".into(), mapping(|c| text::title(&c.to_string())));
    map.insert("casefold".into(), mapping(|c| text::casefold(&c.to_string())));
    map.insert("nfc".into(), mapping(|c| text::nfc(&c.to_string())));
    map.insert("nfd".into(), mapping(|c| text::nfd(&c.to_string())));
    map.insert("nfkd".into(), mapping(|c| text::nfkd(&c.to_string())));
    let digits: Vec<Value> =
        chars().filter_map(|c| decimal::digit_value(c).map(|v| json!([c as u32, v]))).collect();
    map.insert("digit_value".into(), Value::Array(digits));
    // Not compared: characters Rust std treats as cased (newer Unicode), to widen the pool
    // `icase` tests against.
    let std_cased = ranges(|c| {
        c.is_lowercase() || c.is_uppercase() || c.to_lowercase().ne(std::iter::once(c)) || c.to_uppercase().ne(std::iter::once(c))
    });
    json!({"pred": pred, "map": map, "aux": {"std_cased": std_cased}})
}

/// Normalization of two- and three-character sequences given by the caller.
fn normalize(p: &Value) -> Result<Value, String> {
    let texts = p["texts"].as_array().ok_or("texts must be a list")?;
    let mut out = Vec::new();
    for t in texts {
        let t = t.as_str().ok_or("texts must be strings")?;
        out.push(json!([text::nfc(t), text::nfd(t), text::nfkd(t), text::lower(t), text::title(t)]));
    }
    Ok(Value::Array(out))
}

/// For each `{pattern, flags, prefix}`: the code points `c` for which `fullmatch(prefix + c)`.
fn regex_ranges(p: &Value) -> Result<Value, String> {
    let cases = p["cases"].as_array().ok_or("cases must be a list")?;
    let mut out = Vec::new();
    for case in cases {
        let pattern = case["pattern"].as_str().ok_or("pattern")?;
        let flags = case["flags"].as_u64().unwrap_or(0) as u32;
        let prefix = case["prefix"].as_str().unwrap_or("");
        let re = Re::new(pattern, flags).map_err(|e| format!("{pattern:?}: {e}"))?;
        let mut buf = String::new();
        out.push(ranges(|c| {
            buf.clear();
            buf.push_str(prefix);
            buf.push(c);
            re.is_fullmatch(&buf)
        }));
    }
    Ok(Value::Array(out))
}

/// `re.IGNORECASE` for one pattern character `p` in the given form, over all code points:
/// for `p` in `pool`, the pool members it matches when that is not exactly `[p]`; for `p`
/// outside the pool, a difference when the translation is not the case-sensitive one.
fn icase(p: &Value) -> Result<Value, String> {
    let pool: Vec<u32> = p["pool"].as_array().ok_or("pool")?.iter().filter_map(Value::as_u64).map(|v| v as u32).collect();
    let mut sorted = pool.clone();
    sorted.sort_unstable();
    let form = p["form"].as_str().unwrap_or("lit");
    let pattern = |c: char| match form {
        "lit" => re::escape(&c.to_string()),
        "class" => format!(r"[\x00\U{:08x}]", c as u32),
        "negclass" => format!(r"[^\x00\U{:08x}]", c as u32),
        other => panic!("unknown form {other}"),
    };
    let pool_chars: Vec<(u32, String)> =
        sorted.iter().filter_map(|&u| char::from_u32(u).map(|c| (u, c.to_string()))).collect();
    let mut out = Vec::new();
    for c in chars() {
        let pat = pattern(c);
        if sorted.binary_search(&(c as u32)).is_ok() {
            let re = Re::compile(&pat, re::I);
            let hits: Vec<u32> = pool_chars.iter().filter(|(_, s)| re.is_fullmatch(s)).map(|(u, _)| *u).collect();
            let expected_plain = if form == "negclass" {
                pool_chars.iter().filter(|(u, _)| *u != c as u32 && *u != 0).map(|(u, _)| *u).collect::<Vec<_>>()
            } else {
                vec![c as u32]
            };
            if hits != expected_plain {
                out.push(json!([c as u32, hits]));
            }
        } else if re::translate(&pat, re::I) != re::translate(&pat, 0) {
            out.push(json!([c as u32, "case-insensitive translation of an uncased character"]));
        }
    }
    Ok(Value::Array(out))
}

pub fn bridge(function: &str, p: &Value, state: &Value) -> Result<Value, String> {
    let _ = state;
    match function {
        "dump" => Ok(dump()),
        "normalize" => normalize(p),
        "regex_ranges" => regex_ranges(p),
        "icase" => icase(p),
        "translate" => Ok(Value::String(re::translate(
            p["pattern"].as_str().ok_or("pattern")?,
            p["flags"].as_u64().unwrap_or(0) as u32,
        ))),
        _ => Err(format!("unknown function {function}")),
    }
}

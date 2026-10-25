//! JSON-in, JSON-out entry points used by the differential tests (`tests/rust_port/`), which run
//! the unchanged Python test modules with these functions in place of the Python ones.

use pycompat::re::Re;
use serde_json::{json, Value};

fn char_offset(text: &str, byte: usize) -> usize {
    text[..byte].chars().count()
}

fn re_probe(args: &[Value]) -> Result<Value, String> {
    let pattern = args[0].as_str().ok_or("pattern")?;
    let flags = args[1].as_u64().ok_or("flags")? as u32;
    let texts = args[2].as_array().ok_or("texts")?;
    let re = Re::new(pattern, flags).map_err(|e| format!("compile: {e}"))?;
    let mut out = Vec::with_capacity(texts.len());
    for text in texts {
        let text = text.as_str().ok_or("text")?;
        let spans: Vec<Value> = re
            .finditer(text)
            .iter()
            .map(|m| {
                (0..=m.groups_len())
                    .map(|g| match m.span(g) {
                        Some((s, e)) => json!([char_offset(text, s), char_offset(text, e)]),
                        None => Value::Null,
                    })
                    .collect::<Vec<_>>()
                    .into()
            })
            .collect();
        let matched = re.match_(text).map(|m| char_offset(text, m.end()));
        let full = re.is_fullmatch(text);
        out.push(json!({"iter": spans, "match": matched, "full": full}));
    }
    Ok(Value::Array(out))
}

pub fn call(name: &str, args: &[Value]) -> Result<Value, String> {
    match name {
        "re.probe" => re_probe(args),
        _ => Err(format!("unknown function {name}")),
    }
}

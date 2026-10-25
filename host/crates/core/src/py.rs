//! Python value semantics over `serde_json::Value`: truthiness, `dict.get`, `isinstance`.

use serde_json::{Map, Value};

pub static NULL: Value = Value::Null;

/// `bool(value)`.
pub fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|x| x != 0.0).unwrap_or(true),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}

/// `value.get(key)` when `value` is a dict; `None` otherwise.
pub fn get<'a>(v: &'a Value, key: &str) -> &'a Value {
    match v {
        Value::Object(o) => o.get(key).unwrap_or(&NULL),
        _ => &NULL,
    }
}

pub fn get_str<'a>(v: &'a Value, key: &str) -> Option<&'a str> {
    get(v, key).as_str()
}

/// `x in ('a', 'b')` for a string-valued field.
pub fn str_in(v: &Value, options: &[&str]) -> bool {
    v.as_str().map(|s| options.contains(&s)).unwrap_or(false)
}

/// Items of `value or []` when it is a list (other iterables never hold dicts in practice).
pub fn list(v: &Value) -> &[Value] {
    match v {
        Value::Array(a) => a,
        _ => &[],
    }
}

pub fn obj(v: &Value) -> Option<&Map<String, Value>> {
    v.as_object()
}

pub fn s(text: &str) -> Value {
    Value::String(text.to_string())
}

/// `str(value)` for JSON values (Python's spelling of None/True/False and floats).
pub fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::String(s) => s.clone(),
        Value::Number(_) => pycompat::json::dumps(v),
        other => pycompat::json::dumps(other),
    }
}

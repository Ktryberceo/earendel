//! Python-compatible values, exceptions and model-call plumbing that the job modules share:
//! [`pyv`] (Python value semantics), [`PyFail`] (a Python exception), [`Fut`] and [`Generated`]
//! (a model step's future and result), [`Chat`] / [`ChatCall`] (a chat transport) and [`PyChat`]
//! (one passed from Python as a handle). They lived in `developer_review_v2.rs`, the static
//! reviewer the host no longer uses to judge a delivery (founder, 2026-11-25); moved here so the
//! brief, the tool loop, the journal and the previous engine do not depend on the reviewer.

use std::future::Future;
use std::pin::Pin;

use earendel_core::developer_context::pyobj;
use earendel_core::rpc::{PyErr, PyObject};
use serde_json::{json, Map, Value};

/// Python value semantics the job modules need beyond `earendel_core::py`.
pub mod pyv {
    use super::PyFail;
    use earendel_core::developer_context::pyobj;
    use pycompat::text;
    use serde_json::Value;

    /// `str(v)` as an f-string prints it.
    pub fn fstr(v: &Value) -> String {
        match pyobj::py_str(v) {
            Some(s) => s.lossy(),
            None => pyobj::repr(v),
        }
    }

    /// `repr(s)` for a `str`, with CPython's `isprintable` (Unicode 15).
    pub fn repr_str(s: &str) -> String {
        let quote = if s.contains('\'') && !s.contains('"') { '"' } else { '\'' };
        let mut out = String::with_capacity(s.len() + 2);
        out.push(quote);
        for c in s.chars() {
            let u = c as u32;
            match c {
                '\\' => out.push_str("\\\\"),
                '\t' => out.push_str("\\t"),
                '\n' => out.push_str("\\n"),
                '\r' => out.push_str("\\r"),
                c if c == quote => {
                    out.push('\\');
                    out.push(c);
                }
                c if (0x20..0x7f).contains(&u) => out.push(c),
                c if u >= 0x7f && text::is_printable(c) => out.push(c),
                _ if u < 0x100 => out.push_str(&format!("\\x{u:02x}")),
                _ if u < 0x10000 => out.push_str(&format!("\\u{u:04x}")),
                _ => out.push_str(&format!("\\U{u:08x}")),
            }
        }
        out.push(quote);
        out
    }

    /// `repr(v)`: strings with [`repr_str`], everything else as `pyobj::repr`.
    pub fn repr(v: &Value) -> String {
        match v {
            Value::String(s) => repr_str(s),
            _ => pyobj::repr(v),
        }
    }

    pub fn type_name(v: &Value) -> String {
        pyobj::type_name(v)
    }

    /// The str inside `v`, or the TypeError Python raises when it is used as one.
    pub fn as_str<'a>(v: &'a Value, what: &str) -> Result<&'a str, PyFail> {
        v.as_str().ok_or_else(|| PyFail::raise("TypeError", format!("{what}, not {}", type_name(v))))
    }

    /// `v.method(...)` on a str: AttributeError for other types.
    pub fn str_method<'a>(v: &'a Value, method: &str) -> Result<&'a str, PyFail> {
        v.as_str().ok_or_else(|| {
            PyFail::raise("AttributeError", format!("'{}' object has no attribute '{method}'", type_name(v)))
        })
    }

    /// `v.get(key)` (or `v.get(key, default)`): AttributeError when `v` is not a dict.
    pub fn get<'a>(v: &'a Value, key: &str) -> Result<Option<&'a Value>, PyFail> {
        if pyobj::is_dict(v) && pyobj::kind(v).is_none() {
            return Ok(v.as_object().and_then(|m| m.get(key)));
        }
        if pyobj::is_dict(v) {
            return Ok(None);
        }
        Err(PyFail::raise("AttributeError", format!("'{}' object has no attribute 'get'", type_name(v))))
    }

    /// `v.get(key)` with None for a missing key.
    pub fn get_or_null<'a>(v: &'a Value, key: &str) -> Result<&'a Value, PyFail> {
        Ok(get(v, key)?.unwrap_or(&Value::Null))
    }

    /// `v[key]` for a str key.
    pub fn idx<'a>(v: &'a Value, key: &str) -> Result<&'a Value, PyFail> {
        match v {
            Value::Object(m) if pyobj::kind(v).is_none() => {
                m.get(key).ok_or_else(|| PyFail::raise("KeyError", repr_str(key)))
            }
            Value::Object(_) if pyobj::is_dict(v) => Err(PyFail::raise("KeyError", repr_str(key))),
            Value::Array(_) => Err(PyFail::raise("TypeError", "list indices must be integers or slices, not str")),
            Value::String(_) => Err(PyFail::raise("TypeError", "string indices must be integers, not 'str'")),
            _ => Err(PyFail::raise("TypeError", format!("'{}' object is not subscriptable", type_name(v)))),
        }
    }

    /// The items of a tagged tuple.
    pub fn tuple_items(v: &Value) -> Option<&Vec<Value>> {
        if pyobj::kind(v) == Some("tuple") {
            v["items"].as_array()
        } else {
            None
        }
    }

    /// `for item in v` over a list or tuple; a str yields its characters, a dict its keys.
    pub fn iter(v: &Value) -> Result<Vec<Value>, PyFail> {
        if let Some(items) = tuple_items(v) {
            return Ok(items.clone());
        }
        match v {
            Value::Array(items) => Ok(items.clone()),
            Value::String(s) => Ok(s.chars().map(|c| Value::String(c.to_string())).collect()),
            Value::Object(m) if pyobj::kind(v).is_none() => Ok(m.keys().map(|k| Value::String(k.clone())).collect()),
            _ => Err(PyFail::raise("TypeError", format!("'{}' object is not iterable", type_name(v)))),
        }
    }

    /// `v[:n]` iterated: a list, tuple or str (characters); KeyError for a dict (3.12 slices are
    /// hashable), TypeError otherwise.
    pub fn head_items(v: &Value, n: i128) -> Result<Vec<Value>, PyFail> {
        match v {
            Value::Array(_) | Value::String(_) => {
                let items = iter(v)?;
                let end = head_n(items.len(), n);
                Ok(items[..end].to_vec())
            }
            _ if tuple_items(v).is_some() => {
                let items = iter(v)?;
                let end = head_n(items.len(), n);
                Ok(items[..end].to_vec())
            }
            Value::Object(_) if pyobj::is_dict(v) => Err(PyFail::raise("KeyError", format!("slice(None, {n}, None)"))),
            _ => Err(PyFail::raise("TypeError", format!("'{}' object is not subscriptable", type_name(v)))),
        }
    }

    /// The value as `json.dumps` sees it: tagged tuples become lists.
    pub fn json_ready(v: &Value) -> Value {
        if let Some(items) = tuple_items(v) {
            return Value::Array(items.iter().map(json_ready).collect());
        }
        match v {
            Value::Array(items) => Value::Array(items.iter().map(json_ready).collect()),
            Value::Object(m) if pyobj::kind(v).is_none() => {
                Value::Object(m.iter().map(|(k, x)| (k.clone(), json_ready(x))).collect())
            }
            other => other.clone(),
        }
    }

    /// `len(v)`.
    pub fn len(v: &Value) -> Result<usize, PyFail> {
        if let Some(items) = tuple_items(v) {
            return Ok(items.len());
        }
        match v {
            Value::Array(items) => Ok(items.len()),
            Value::String(s) => Ok(text::len(s)),
            Value::Object(m) if pyobj::kind(v).is_none() => Ok(m.len()),
            _ => match pyobj::py_str(v) {
                Some(s) => Ok(s.units().len()),
                None => Err(PyFail::raise("TypeError", format!("object of type '{}' has no len()", type_name(v)))),
            },
        }
    }

    /// A Python number as f64 (bool is an int).
    pub fn num(v: &Value) -> Option<f64> {
        match v {
            Value::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
            Value::Number(n) => n.as_f64(),
            _ => None,
        }
    }

    /// `a == b` with Python's numeric equality (`1 == 1.0 == True`).
    pub fn eq(a: &Value, b: &Value) -> bool {
        match (a, b) {
            (Value::Number(_) | Value::Bool(_), Value::Number(_) | Value::Bool(_)) => {
                if pyobj::is_int(a) && pyobj::is_int(b) {
                    let (x, y) = (pyobj::int_i128(a), pyobj::int_i128(b));
                    let saturated = |v: Option<i128>| v.is_some_and(|n| n == i128::MAX || n == i128::MIN);
                    if saturated(x) || saturated(y) {
                        return a.as_number().map(|n| n.to_string()) == b.as_number().map(|n| n.to_string());
                    }
                    return x == y;
                }
                num(a) == num(b)
            }
            (Value::Array(x), Value::Array(y)) => x.len() == y.len() && x.iter().zip(y).all(|(p, q)| eq(p, q)),
            (Value::Object(x), Value::Object(y)) => {
                x.len() == y.len() && x.iter().all(|(k, v)| y.get(k).is_some_and(|w| eq(v, w)))
            }
            _ => a == b,
        }
    }

    /// `s[:n]` for a Python int `n` (negative counts from the end).
    pub fn head_n(len: usize, n: i128) -> usize {
        if n < 0 {
            (len as i128 + n).max(0) as usize
        } else {
            (n as usize).min(len)
        }
    }
}

/// A Python exception: one raised by Python code this module called (the bridge re-raises that
/// very object), or one this code raises itself.
#[derive(Debug, Clone, PartialEq)]
pub enum PyFail {
    /// From a callback: its class and base class names (most derived first), `str(error)`, and
    /// the bridge's id of the original exception object.
    Callback { kinds: Vec<String>, message: String, id: Option<u64> },
    /// Raised here: a Python exception type name and its argument.
    Raise { kind: String, message: String },
}

/// Base classes of the exceptions this code raises itself.
fn bases(kind: &str) -> &'static [&'static str] {
    match kind {
        "OutputLimit" => &["ValueError", "Exception"],
        "JSONDecodeError" | "UnicodeDecodeError" | "UnicodeEncodeError" => &["ValueError", "Exception"],
        "KeyError" | "IndexError" => &["LookupError", "Exception"],
        "TimeoutError" | "FileNotFoundError" | "NotADirectoryError" | "FileExistsError" | "PermissionError" => {
            &["OSError", "Exception"]
        }
        "RecursionError" => &["RuntimeError", "Exception"],
        _ => &["Exception"],
    }
}

impl PyFail {
    pub fn raise(kind: &str, message: impl Into<String>) -> PyFail {
        PyFail::Raise { kind: kind.to_string(), message: message.into() }
    }

    /// `OutputLimit(message)`: the model hit its output cap (or produced invalid JSON).
    pub fn output_limit(message: &str) -> PyFail {
        PyFail::raise("OutputLimit", message)
    }

    /// `isinstance(error, kind)`.
    pub fn is(&self, kind: &str) -> bool {
        match self {
            PyFail::Callback { kinds, .. } => kinds.iter().any(|k| k == kind),
            PyFail::Raise { kind: own, .. } => own == kind || bases(own).contains(&kind),
        }
    }

    /// `str(error)`.
    pub fn message(&self) -> &str {
        match self {
            PyFail::Callback { message, .. } | PyFail::Raise { message, .. } => message,
        }
    }

    /// The bridge reply that raises this exception in the Python caller.
    pub fn into_reply(self) -> Value {
        match self {
            PyFail::Callback { id: Some(id), .. } => json!({pyobj::RAISE: "callback", "id": id}),
            PyFail::Callback { kinds, message, id: None } => {
                json!({pyobj::RAISE: kinds.first().cloned().unwrap_or_else(|| "Exception".into()), "msg": message})
            }
            PyFail::Raise { kind, message } => json!({pyobj::RAISE: kind, "msg": message}),
        }
    }
}

impl From<PyErr> for PyFail {
    /// The bridge's guard names an exception `Kind|Base|...|#id` (tests/rust_port/job_handles.py);
    /// an unguarded callback gives only its class name.
    fn from(error: PyErr) -> PyFail {
        let mut kinds: Vec<String> = error.kind.split('|').map(str::to_string).collect();
        let id = match kinds.last().and_then(|k| k.strip_prefix('#')).and_then(|n| n.parse().ok()) {
            Some(id) => {
                kinds.pop();
                Some(id)
            }
            None => None,
        };
        PyFail::Callback { kinds, message: error.message, id }
    }
}

impl From<pyobj::PyErr> for PyFail {
    fn from(error: pyobj::PyErr) -> PyFail {
        PyFail::raise(error.kind, error.msg)
    }
}

pub type Fut<'a, T> = Pin<Box<dyn Future<Output = T> + 'a>>;
/// `(value, metrics)` from a generation step.
pub type Generated = Result<(Value, Value), PyFail>;

/// How a chat transport is called: `chat(model, messages, tools, timeout, ...)` with the
/// keywords each caller passes (a Python fake accepts exactly those).
#[derive(Debug, Clone)]
pub struct ChatCall {
    pub timeout: Value,
    /// `timeout=` as a keyword (ollama_generate) or positionally (make_brief).
    pub timeout_keyword: bool,
    pub port: Option<Value>,
    pub format_schema: Value,
    pub think: Option<Value>,
    pub num_predict: Value,
    /// Thinking bytes before the answer, past which the stream stops (`thinking_budget`).
    pub think_budget: Option<f64>,
}

/// `chat_turn(model, messages, tools, timeout, ...) -> (reply, metrics)`.
pub trait Chat {
    fn chat<'a>(&'a self, model: &'a Value, messages: Value, tools: Value, call: ChatCall) -> Fut<'a, Generated>;
}

/// A Python chat transport passed as a handle; `schema` replaces `format_schema` with the
/// caller's own schema object when the bridge has one.
pub struct PyChat {
    pub obj: PyObject,
    pub schema: Option<Value>,
}

impl Chat for PyChat {
    fn chat<'a>(&'a self, model: &'a Value, messages: Value, tools: Value, call: ChatCall) -> Fut<'a, Generated> {
        Box::pin(async move {
            let mut args = vec![model.clone(), messages, tools];
            let mut kwargs = Map::new();
            if call.timeout_keyword {
                kwargs.insert("timeout".into(), call.timeout);
            } else {
                args.push(call.timeout);
            }
            if let Some(port) = call.port {
                kwargs.insert("port".into(), port);
            }
            kwargs.insert("format_schema".into(), self.schema.clone().unwrap_or(call.format_schema));
            if let Some(think) = call.think {
                kwargs.insert("think".into(), think);
            }
            kwargs.insert("num_predict".into(), call.num_predict);
            unpack(self.obj.invoke(args, kwargs)?)
        })
    }
}

pub fn handle(p: &Value, name: &str) -> Result<PyObject, String> {
    PyObject::from_value(&p[name]).ok_or_else(|| format!("{name} must be a handle"))
}


/// `(value, metrics) = result`, with Python's unpacking errors.
pub fn unpack(result: Value) -> Generated {
    match result {
        Value::Array(mut items) if items.len() == 2 => {
            let metrics = items.pop().unwrap_or(Value::Null);
            Ok((items.pop().unwrap_or(Value::Null), metrics))
        }
        Value::Array(items) if items.len() > 2 => Err(PyFail::raise("ValueError", "too many values to unpack (expected 2)")),
        Value::Array(items) => Err(PyFail::raise("ValueError", format!("not enough values to unpack (expected 2, got {})", items.len()))),
        other => Err(PyFail::raise("TypeError", format!("cannot unpack non-iterable {} object", pyv::type_name(&other)))),
    }
}


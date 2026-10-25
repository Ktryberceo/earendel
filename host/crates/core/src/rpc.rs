//! Calls from Rust back into Python objects during a bridge call (test tooling, S3/S4).
//!
//! The white-box Python tests drive host code with Python fakes (a fake Workspace, a fake chat
//! turn). The bridge sends such objects as handles `{"__handle__": n}`; Rust code calls their
//! methods through [`PyObject`], and the Python side runs the method (awaiting it on the test's
//! event loop when it is a coroutine) and answers. Production code never sees a `PyObject`: the
//! host's own traits get a Python-backed implementation only in the bridge.

use serde_json::{json, Map, Value};
use std::sync::OnceLock;

/// A Python exception raised by a callback, with its type name and `str()`.
#[derive(Debug, Clone, PartialEq)]
pub struct PyErr {
    pub kind: String,
    pub message: String,
}

impl std::fmt::Display for PyErr {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}: {}", self.kind, self.message)
    }
}

type Transport = Box<dyn Fn(Value) -> Value + Send + Sync>;
static TRANSPORT: OnceLock<Transport> = OnceLock::new();

/// Installed once by the bridge binary: sends a callback request, returns Python's answer.
pub fn set_transport(transport: Transport) {
    let _ = TRANSPORT.set(transport);
}

/// A Python object passed by handle.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PyObject {
    pub handle: u64,
}

impl PyObject {
    pub fn from_value(v: &Value) -> Option<PyObject> {
        let o = v.as_object()?;
        if o.len() != 1 {
            return None;
        }
        Some(PyObject { handle: o.get("__handle__")?.as_u64()? })
    }

    pub fn to_value(&self) -> Value {
        json!({"__handle__": self.handle})
    }

    fn send(&self, op: &str, name: &str, args: Vec<Value>, kwargs: Map<String, Value>) -> Result<Value, PyErr> {
        let transport = TRANSPORT.get().ok_or_else(|| PyErr { kind: "RuntimeError".into(), message: "no Python callback transport".into() })?;
        let reply = transport(json!({"callback": {"handle": self.handle, "op": op, "name": name, "args": args, "kwargs": kwargs}}));
        if let Some(raised) = reply.get("raise").and_then(Value::as_array) {
            return Err(PyErr {
                kind: raised.first().and_then(Value::as_str).unwrap_or("Exception").to_string(),
                message: raised.get(1).and_then(Value::as_str).unwrap_or("").to_string(),
            });
        }
        Ok(reply.get("result").cloned().unwrap_or(Value::Null))
    }

    /// `obj.name(*args, **kwargs)`, awaited when it returns an awaitable.
    pub fn call(&self, name: &str, args: Vec<Value>, kwargs: Map<String, Value>) -> Result<Value, PyErr> {
        self.send("call", name, args, kwargs)
    }

    /// `obj(*args, **kwargs)` for a callable object.
    pub fn invoke(&self, args: Vec<Value>, kwargs: Map<String, Value>) -> Result<Value, PyErr> {
        self.send("invoke", "", args, kwargs)
    }

    /// `getattr(obj, name)`; an object attribute comes back as another handle.
    pub fn getattr(&self, name: &str) -> Result<Value, PyErr> {
        self.send("getattr", name, vec![], Map::new())
    }

    /// `hasattr(obj, name)`.
    pub fn hasattr(&self, name: &str) -> Result<bool, PyErr> {
        Ok(self.send("hasattr", name, vec![], Map::new())?.as_bool().unwrap_or(false))
    }

    /// `setattr(obj, name, value)`.
    pub fn setattr(&self, name: &str, value: Value) -> Result<(), PyErr> {
        self.send("setattr", name, vec![value], Map::new()).map(|_| ())
    }
}

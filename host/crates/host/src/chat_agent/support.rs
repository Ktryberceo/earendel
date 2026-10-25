//! Python semantics the chat modules share: `time.monotonic()`, `str(value)`, `pathlib`
//! spelling of a path, and exceptions that leave a function unhandled (they propagate in
//! Python, so they propagate here as [`Raise`]).

use earendel_core::developer_context::pyobj;
use serde_json::{json, Value};

/// `time.monotonic()` as CPython 3.12 reads it on macOS (`mach_absolute_time`, which is
/// `CLOCK_UPTIME_RAW`): a turn's `started_at` and `deadline` are compared with the task loop's
/// own clock, so both must read the same one.
#[cfg(target_os = "macos")]
pub fn monotonic() -> f64 {
    let mut now = libc::timespec { tv_sec: 0, tv_nsec: 0 };
    // SAFETY: `now` is a valid timespec the call fills in.
    #[allow(unsafe_code)]
    unsafe {
        libc::clock_gettime(libc::CLOCK_UPTIME_RAW, &mut now);
    }
    // pytime: _PyTime_AsSecondsDouble divides the nanosecond count by 1e9.
    (now.tv_sec * 1_000_000_000 + now.tv_nsec) as f64 / 1e9
}

#[cfg(not(target_os = "macos"))]
pub fn monotonic() -> f64 {
    use std::sync::OnceLock;
    static START: OnceLock<std::time::Instant> = OnceLock::new();
    START.get_or_init(std::time::Instant::now).elapsed().as_secs_f64()
}

/// An exception the Python function does not handle: it leaves the function as it is.
/// `object` carries the original Python exception when it came from a callback (bridge only),
/// so the caller can raise that very object again.
#[derive(Debug, Clone, PartialEq)]
pub struct Raise {
    pub kind: String,
    pub message: String,
    pub object: Option<Value>,
}

impl Raise {
    pub fn new(kind: &str, message: impl Into<String>) -> Raise {
        Raise { kind: kind.into(), message: message.into(), object: None }
    }

    /// `'<type>' object has no attribute 'get'`, for `x.get(...)` on a non-dict.
    pub fn no_get(value: &Value) -> Raise {
        Raise::new("AttributeError", format!("'{}' object has no attribute 'get'", pyobj::type_name(value)))
    }

    pub fn key(key: &str) -> Raise {
        Raise::new("KeyError", pyobj::repr(&Value::String(key.into())))
    }

    pub fn to_json(&self) -> Value {
        let mut out = json!({"kind": self.kind, "message": self.message});
        if let Some(object) = &self.object {
            out["object"] = object.clone();
        }
        out
    }
}

/// `str(value)` for a value that came from JSON (Python spelling of None, floats, containers).
pub fn py_str(value: &Value) -> String {
    pyobj::lossy(&pyobj::str_units(value))
}

/// `str(Path(text))`: pathlib's normal form (repeated and trailing slashes and `.` parts
/// dropped; a leading `//` kept; `..` kept as it is).
pub fn py_path(text: &str) -> String {
    if text.is_empty() {
        return ".".into();
    }
    let root = if text.starts_with("//") && !text.starts_with("///") {
        "//"
    } else if text.starts_with('/') {
        "/"
    } else {
        ""
    };
    let parts: Vec<&str> = text.split('/').filter(|p| !p.is_empty() && *p != ".").collect();
    let joined = parts.join("/");
    if joined.is_empty() {
        return if root.is_empty() { ".".into() } else { root.into() };
    }
    format!("{root}{joined}")
}

/// `Path(text).name`.
pub fn path_name(text: &str) -> String {
    let normal = py_path(text);
    if normal == "." || normal == "/" || normal == "//" {
        return String::new();
    }
    normal.rsplit('/').next().unwrap_or("").to_string()
}

/// Python's `bool(x)` for a JSON value or a handle (any object handle is truthy).
pub fn truthy(value: &Value) -> bool {
    earendel_core::py::truthy(value)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn chat_support_pathlib_spelling() {
        assert_eq!(py_path("a//b/./c/"), "a/b/c");
        assert_eq!(py_path("//x"), "//x");
        assert_eq!(py_path("///x"), "/x");
        assert_eq!(py_path(""), ".");
        assert_eq!(py_path("a/.."), "a/..");
        assert_eq!(path_name("../../etc/passwd"), "passwd");
        assert_eq!(path_name("/"), "");
        assert_eq!(path_name(".."), "..");
        assert_eq!(path_name("a/."), "a");
        assert_eq!(py_str(&json!([1.0, "a", null])), "[1.0, 'a', None]");
    }
}

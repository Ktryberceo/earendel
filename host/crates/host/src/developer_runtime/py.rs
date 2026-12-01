//! Python value semantics `developer_runtime` needs over `serde_json::Value` (with the bridge's
//! `pyobj` tags): exceptions as data, `dict.get`/`d[k]` on plain values, `str()`, equality,
//! membership, `pathlib` names and the file operations of `private_write` and the receipt reads.

use super::{RtErr, R};
use earendel_core::developer_context::pyobj;
use earendel_job::jobs_py as jp;
use serde_json::{json, Map, Value};

pub static NONE: Value = Value::Null;

/// The tag of a `pathlib.Path` value (`tests/rust_port/runtime/glue.py` encodes paths this way).
pub fn path_value(text: &str) -> Value {
    json!({"\u{0}py": "path", "value": text})
}

/// `os.fspath(path)` for a Path value, else the AttributeError the Path method would raise.
pub fn path_of(v: &Value, method: &str) -> R<String> {
    if pyobj::kind(v) == Some("path") {
        return Ok(v["value"].as_str().unwrap_or("").to_string());
    }
    Err(RtErr::raise("AttributeError", format!("'{}' object has no attribute '{method}'", type_name(v))))
}

pub fn type_name(v: &Value) -> String {
    match pyobj::kind(v) {
        Some("path") => "PosixPath".into(),
        _ => pyobj::type_name(v),
    }
}

/// `pathlib.PurePosixPath(text)` spelling: no trailing or doubled slashes, no `.` parts.
pub fn normalize(text: &str) -> String {
    crate::chat_agent::support::py_path(text)
}

/// `Path(base) / name`.
pub fn join(base: &str, name: &str) -> String {
    let base = normalize(base);
    if name.starts_with('/') {
        return normalize(name);
    }
    if base == "." {
        return normalize(name);
    }
    if base.ends_with('/') { format!("{base}{name}") } else { format!("{base}/{name}") }
}

/// `Path(path).name`.
pub fn name(path: &str) -> String {
    let path = normalize(path);
    if path == "/" || path == "." {
        return String::new();
    }
    path.rsplit('/').next().unwrap_or("").to_string()
}

/// `Path(path).parent`.
pub fn parent(path: &str) -> String {
    let path = normalize(path);
    match path.rfind('/') {
        Some(0) => "/".into(),
        Some(i) => path[..i].to_string(),
        None => ".".into(),
    }
}

/// `Path(path).stem` (CPython 3.12: a suffix needs a dot after the first character and before
/// the last).
pub fn stem(path: &str) -> String {
    let name = name(path);
    let chars: Vec<char> = name.chars().collect();
    match chars.iter().rposition(|&c| c == '.') {
        Some(i) if i > 0 && i < chars.len() - 1 => chars[..i].iter().collect(),
        _ => name,
    }
}

/// `Path(path).with_name(new)`.
pub fn with_name(path: &str, new: &str) -> R<String> {
    if name(path).is_empty() {
        return Err(RtErr::value(format!("{:?} has an empty name", normalize(path))));
    }
    let parent = parent(path);
    Ok(if parent == "." { new.to_string() } else { join(&parent, new) })
}

/// `(base, *base.parents)` of a pure path.
pub fn with_parents(path: &str) -> Vec<String> {
    let mut out = vec![normalize(path)];
    loop {
        let last = out.last().unwrap().clone();
        let up = parent(&last);
        if up == last {
            break;
        }
        out.push(up);
    }
    out
}

/// `bool(v)`; host objects (tagged references) are truthy, as every object this module tests is.
pub fn truthy(v: &Value) -> bool {
    jp::truthy(v)
}

/// `a == b`.
pub fn eq(a: &Value, b: &Value) -> bool {
    jp::eq(a, b)
}

/// `isinstance(v, str)` for an encodable str.
pub fn as_str(v: &Value) -> Option<&str> {
    match v {
        Value::String(s) => Some(s.as_str()),
        _ => None,
    }
}

pub fn is_str(v: &Value) -> bool {
    jp::is_str(v)
}

pub fn is_dict(v: &Value) -> bool {
    jp::is_dict(v)
}

pub fn is_ref(v: &Value) -> bool {
    pyobj::kind(v) == Some("object")
}

/// `type(v) is int` (never bool).
pub fn is_int(v: &Value) -> bool {
    pyobj::is_int(v)
}

/// `str(v)` for plain values.
pub fn str_of(v: &Value) -> String {
    match pyobj::kind(v) {
        Some("path") => v["value"].as_str().unwrap_or("").to_string(),
        _ => jp::str_of(v),
    }
}

/// `hash(v)` raises for unhashable values.
pub fn hashable(v: &Value) -> R<()> {
    match v {
        Value::Array(_) => Err(RtErr::raise("TypeError", "unhashable type: 'list'")),
        Value::Object(_) if is_dict(v) => Err(RtErr::raise("TypeError", "unhashable type: 'dict'")),
        _ if pyobj::kind(v) == Some("set") => Err(RtErr::raise("TypeError", "unhashable type: 'set'")),
        _ => Ok(()),
    }
}

/// A JSON object or a bridge dictionary with keys of arbitrary types.
pub(super) enum DictRef<'a> {
    Plain(&'a Map<String, Value>),
    Tagged(&'a Value),
}

impl<'a> DictRef<'a> {
    pub(super) fn from_value(value: &'a Value) -> Option<Self> {
        match (value, pyobj::kind(value)) {
            (Value::Object(map), None) => Some(Self::Plain(map)),
            (_, Some("dict")) => Some(Self::Tagged(value)),
            _ => None,
        }
    }

    pub(super) fn get(&self, key: &str) -> Option<&'a Value> {
        match self {
            Self::Plain(map) => map.get(key),
            Self::Tagged(dict) => tagged_dict_get(dict, &json!(key)),
        }
    }
}

/// `d.get(key)` on a plain value (AttributeError when it has no `get`).
pub fn dget(d: &Value, key: &str) -> R<Value> {
    if let Some(dict) = DictRef::from_value(d) {
        return Ok(dict.get(key).cloned().unwrap_or(Value::Null));
    }
    Err(RtErr::raise("AttributeError", format!("'{}' object has no attribute 'get'", type_name(d))))
}

/// `d.get(key)` with any hashable key.
pub fn dget_any(d: &Value, key: &Value) -> R<Value> {
    if !is_dict(d) {
        return Err(RtErr::raise("AttributeError", format!("'{}' object has no attribute 'get'", type_name(d))));
    }
    hashable(key)?;
    match key {
        Value::String(s) => dget(d, s),
        _ if pyobj::kind(d) == Some("dict") => Ok(tagged_dict_get(d, key).cloned().unwrap_or(Value::Null)),
        _ => Ok(Value::Null),
    }
}

fn tagged_dict_get<'a>(d: &'a Value, key: &Value) -> Option<&'a Value> {
    d["items"].as_array()?.iter().find(|pair| eq(&pair[0], key)).map(|pair| &pair[1])
}

/// `d[key]` on a plain value.
pub fn ditem(d: &Value, key: &str) -> R<Value> {
    if let Some(dict) = DictRef::from_value(d) {
        return dict.get(key).cloned().ok_or_else(|| RtErr::key(key));
    }
    match d {
        Value::Null => Err(RtErr::raise("TypeError", "'NoneType' object is not subscriptable")),
        Value::Array(_) | Value::String(_) => Err(RtErr::raise("TypeError", format!("{} indices must be integers or slices, not str", type_name(d)))),
        _ => Err(RtErr::raise("TypeError", format!("'{}' object is not subscriptable", type_name(d)))),
    }
}

/// `key in d` for a plain dict.
pub fn dhas(d: &Value, key: &str) -> bool {
    jp::plain_dict(d).is_some_and(|m| m.contains_key(key))
}

/// `item in container`.
pub fn contains(container: &Value, item: &Value) -> R<bool> {
    match container {
        Value::Object(map) if pyobj::kind(container).is_none() => {
            hashable(item)?;
            Ok(item.as_str().is_some_and(|k| map.contains_key(k)))
        }
        Value::Array(items) => Ok(items.iter().any(|x| eq(x, item))),
        Value::String(s) => match item.as_str() {
            Some(sub) => Ok(s.contains(sub)),
            None => Err(RtErr::raise("TypeError", format!("'in <string>' requires string as left operand, not {}", type_name(item)))),
        },
        _ => match pyobj::kind(container) {
            Some("tuple") | Some("set") => Ok(container["items"].as_array().is_some_and(|a| a.iter().any(|x| eq(x, item)))),
            Some("dict") => Ok(tagged_dict_get(container, item).is_some()),
            _ => Err(RtErr::raise("TypeError", format!("argument of type '{}' is not iterable", type_name(container)))),
        },
    }
}

/// The items of a list or tuple value.
pub fn items(v: &Value) -> Option<Vec<Value>> {
    match v {
        Value::Array(items) => Some(items.clone()),
        _ if pyobj::kind(v) == Some("tuple") => v["items"].as_array().cloned(),
        _ => None,
    }
}

pub fn tuple(items: Vec<Value>) -> Value {
    json!({"\u{0}py": "tuple", "items": items})
}

pub fn bytes_value(data: &[u8]) -> Value {
    jp::bytes_value(data)
}

/// The bytes of a `bytes` value (not bytearray: `isinstance(v, bytes)`).
pub fn bytes_strict(v: &Value) -> Option<Vec<u8>> {
    if pyobj::kind(v) == Some("bytes") { pyobj::bytes_of(v) } else { None }
}

/// The bytes of a bytes-like value (`bytes` or `bytearray`).
pub fn bytes_like(v: &Value) -> Option<Vec<u8>> {
    pyobj::bytes_of(v)
}

/// `json.loads(raw)` for bytes or str (TypeError otherwise), errors as Python raises them.
pub fn loads(raw: &Value) -> R<Value> {
    let parsed = if let Some(b) = bytes_like(raw) {
        pyobj::loads_bytes(&b, &pyobj::Loads::default())
    } else if let Some(units) = pyobj::py_str(raw) {
        pyobj::loads_units(&units.units(), &pyobj::Loads::default())
    } else {
        return Err(RtErr::raise(
            "TypeError",
            format!("the JSON object must be str, bytes or bytearray, not {}", type_name(raw)),
        ));
    };
    parsed.map_err(json_error)
}

/// `json.loads(data)` for bytes read from a file.
pub fn loads_file(data: &[u8]) -> R<Value> {
    pyobj::loads_bytes(data, &pyobj::Loads::default()).map_err(json_error)
}

fn json_error(e: pyobj::PyErr) -> RtErr {
    match e.kind {
        "JSONDecodeError" => RtErr::new(&["JSONDecodeError", "ValueError", "Exception", "BaseException"], e.msg),
        "UnicodeDecodeError" => RtErr::new(&["UnicodeDecodeError", "UnicodeError", "ValueError", "Exception", "BaseException"], e.msg),
        "ValueError" => RtErr::value(e.msg),
        "RecursionError" => RtErr::new(&["RecursionError", "RuntimeError", "Exception", "BaseException"], e.msg),
        kind => RtErr::raise(kind, e.msg),
    }
}

/// `json.dumps(value, ...)` refusing what Python cannot serialise.
pub fn dumps(value: &Value, opts: &pycompat::json::Dumps) -> R<String> {
    if !pyobj::has_wrapped(value) {
        return Ok(opts.dumps(value));
    }
    let plain = jsonable(value)?;
    Ok(opts.dumps(&plain))
}

/// The value `json.dumps` serialises: tuples become lists; bytes, sets, paths and objects raise.
fn jsonable(value: &Value) -> R<Value> {
    match value {
        Value::Array(items) => Ok(Value::Array(items.iter().map(jsonable).collect::<R<_>>()?)),
        Value::Object(map) => match pyobj::kind(value) {
            None => {
                let mut out = Map::new();
                for (k, v) in map {
                    out.insert(k.clone(), jsonable(v)?);
                }
                Ok(Value::Object(out))
            }
            Some("tuple") => Ok(Value::Array(
                value["items"].as_array().map(|a| a.iter().map(jsonable).collect::<R<Vec<_>>>()).transpose()?.unwrap_or_default(),
            )),
            Some("float") => Ok(value.clone()),
            _ => Err(RtErr::raise("TypeError", format!("Object of type {} is not JSON serializable", type_name(value)))),
        },
        other => Ok(other.clone()),
    }
}

/// `text.encode()` (UTF-8; lone surrogates raise UnicodeEncodeError).
pub fn encode(v: &Value) -> R<Vec<u8>> {
    match pyobj::py_str(v) {
        Some(pyobj::PyStr::Plain(s)) => Ok(s.as_bytes().to_vec()),
        Some(pyobj::PyStr::Lone(_)) => Err(RtErr::new(
            &["UnicodeEncodeError", "UnicodeError", "ValueError", "Exception", "BaseException"],
            "'utf-8' codec can't encode character: surrogates not allowed",
        )),
        None => Err(RtErr::raise("AttributeError", format!("'{}' object has no attribute 'encode'", type_name(v)))),
    }
}

/// `hashlib.sha256(text.encode()).hexdigest()`.
pub fn sha_text(v: &Value) -> R<String> {
    Ok(pycompat::text::sha256_hex(&encode(v)?))
}

/// `urllib.parse.quote(value, safe='')`.
pub fn quote(v: &Value) -> R<String> {
    match v {
        Value::String(s) => Ok(crate::chat_commands::quote(s)),
        _ => match bytes_like(v) {
            Some(b) => Ok(b
                .iter()
                .map(|&c| {
                    if c.is_ascii_alphanumeric() || matches!(c, b'_' | b'.' | b'-' | b'~') { (c as char).to_string() } else { format!("%{c:02X}") }
                })
                .collect()),
            None => Err(RtErr::raise("TypeError", format!("quote() doesn't support '{}' objects", type_name(v)))),
        },
    }
}

/// `re.fullmatch(r'[0-9a-f]{64}', text)`.
pub fn hex64(v: &Value) -> bool {
    v.as_str().is_some_and(|s| s.chars().count() == 64 && s.chars().all(|c| c.is_ascii_digit() || ('a'..='f').contains(&c)))
}

/// `re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', text)`.
pub fn slug_ok(v: &Value) -> bool {
    let Some(s) = v.as_str() else { return false };
    let chars: Vec<char> = s.chars().collect();
    !chars.is_empty()
        && chars.len() <= 64
        && chars[0].is_ascii_alphanumeric()
        && chars[1..].iter().all(|c| c.is_ascii_alphanumeric() || *c == '_' || *c == '-')
}

/// Python numbers: `a - b` and `a + b` for int/float values; TypeError otherwise.
pub fn number(v: &Value) -> R<f64> {
    match v {
        Value::Number(n) => Ok(n.as_f64().unwrap_or(f64::NAN)),
        Value::Bool(b) => Ok(if *b { 1.0 } else { 0.0 }),
        _ if pyobj::kind(v) == Some("float") => Ok(match v["repr"].as_str() {
            Some("inf") => f64::INFINITY,
            Some("-inf") => f64::NEG_INFINITY,
            _ => f64::NAN,
        }),
        _ => Err(RtErr::raise("TypeError", format!("unsupported operand type(s) for -: '{}' and 'float'", type_name(v)))),
    }
}

/// `min(a, b)` for numbers (the first wins ties, as Python's `min`).
pub fn py_min(a: &Value, b: &Value) -> R<Value> {
    let (x, y) = (number(a)?, number(b)?);
    Ok(if y < x { b.clone() } else { a.clone() })
}

/// `a + b` keeping ints exact.
pub fn py_add(a: &Value, b: &Value) -> R<Value> {
    if let (Some(x), Some(y)) = (pyobj::int_i128(a), pyobj::int_i128(b)) {
        if let Some(sum) = x.checked_add(y) {
            if let Ok(n) = sum.to_string().parse::<serde_json::Number>() {
                return Ok(Value::Number(n));
            }
        }
    }
    Ok(pycompat::json::float(number(a)? + number(b)?))
}

// ---------------------------------------------------------------------------------------------
// Files

fn os_error(error: &std::io::Error, path: &str) -> RtErr {
    let errno = error.raw_os_error().unwrap_or(0);
    let kind = match errno {
        libc::ENOENT => "FileNotFoundError",
        libc::EEXIST => "FileExistsError",
        libc::EACCES | libc::EPERM => "PermissionError",
        libc::EISDIR => "IsADirectoryError",
        libc::ENOTDIR => "NotADirectoryError",
        _ => "OSError",
    };
    // SAFETY: strerror returns a pointer to a static, NUL-terminated message.
    #[allow(unsafe_code)]
    let message = unsafe { std::ffi::CStr::from_ptr(libc::strerror(errno)) }.to_string_lossy().into_owned();
    let mut kinds = vec![kind];
    if kind != "OSError" {
        kinds.push("OSError");
    }
    kinds.extend(["Exception", "BaseException"]);
    RtErr::new(&kinds, format!("[Errno {errno}] {message}: {}", repr_path(path)))
}

fn repr_path(path: &str) -> String {
    pyobj::repr(&Value::String(path.to_string()))
}

/// `path.is_symlink()` (False when the path cannot be read).
pub fn is_symlink(path: &str) -> bool {
    std::fs::symlink_metadata(path).map(|m| m.file_type().is_symlink()).unwrap_or(false)
}

/// `path.is_file()`.
pub fn is_file(path: &str) -> bool {
    std::fs::metadata(path).map(|m| m.is_file()).unwrap_or(false)
}

/// `path.exists()`.
pub fn exists(path: &str) -> bool {
    std::fs::metadata(path).is_ok()
}

/// `path.stat().st_size`.
pub fn size(path: &str) -> R<u64> {
    std::fs::metadata(path).map(|m| m.len()).map_err(|e| os_error(&e, path))
}

/// `path.read_bytes()`.
pub fn read_bytes(path: &str) -> R<Vec<u8>> {
    std::fs::read(path).map_err(|e| os_error(&e, path))
}

/// `path.mkdir(mode=mode, parents=parents, exist_ok=True)`.
pub fn mkdir(path: &str, mode: u32, parents: bool) -> R<()> {
    use std::os::unix::fs::DirBuilderExt;
    match std::fs::DirBuilder::new().mode(mode).create(path) {
        Ok(()) => Ok(()),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound && parents => {
            let up = parent(path);
            if up != path {
                mkdir(&up, 0o777, true)?;
            }
            mkdir(path, mode, false)
        }
        Err(e) => {
            if std::fs::metadata(path).map(|m| m.is_dir()).unwrap_or(false) {
                Ok(())
            } else {
                Err(os_error(&e, path))
            }
        }
    }
}

/// `path.glob('*.json')` names in directory order (dot files included, as pathlib does).
pub fn glob_json(dir: &str) -> R<Vec<String>> {
    let entries = std::fs::read_dir(dir).map_err(|e| os_error(&e, dir))?;
    let mut out = Vec::new();
    for entry in entries.flatten() {
        let name = entry.file_name().to_string_lossy().into_owned();
        if name.ends_with(".json") {
            out.push(join(dir, &name));
        }
    }
    Ok(out)
}

/// The atomic private write: an exclusive 0600 temporary next to the target, then a rename.
pub fn write_private(path: &str, raw: &[u8], suffix: &str) -> R<()> {
    use std::io::Write;
    use std::os::unix::fs::OpenOptionsExt;
    let temporary = with_name(path, &format!("{}.tmp-{suffix}", name(path)))?;
    let result = (|| -> R<()> {
        let mut file = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(&temporary)
            .map_err(|e| os_error(&e, &temporary))?;
        file.write_all(raw).map_err(|e| os_error(&e, &temporary))?;
        drop(file);
        std::fs::rename(&temporary, path).map_err(|e| os_error(&e, &temporary))
    })();
    // finally: temporary.unlink(missing_ok=True)
    if let Err(e) = std::fs::remove_file(&temporary) {
        if e.kind() != std::io::ErrorKind::NotFound && result.is_ok() {
            return Err(os_error(&e, &temporary));
        }
    }
    result
}

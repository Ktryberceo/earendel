//! Host-owned static REA schemas, source references and inert report export
//! (ported from the removed `scripts/rea_contract.py`; its tests are in `tests/rea_contract_*.rs`).
//!
//! This module performs no inference, target execution, filesystem reads or upload.
//! The caller supplies bytes through its already-authorized no-follow workspace reader.
//! Evidence JSON is retained completely; display prose is never execution authority.
//!
//! Values are `serde_json::Value`s with Python's semantics: [`pyv`] reproduces the operations the
//! Python code performs on them (`dict.get`, subscripts, iteration, `==`, hashing, `str()`), and
//! [`Exc`] the exception each operation raises, so a malformed report fails exactly as in Python.

use num_bigint::BigInt;
use pycompat::json::Dumps;
use pycompat::text;
use serde_json::{json, Map, Value};

pub const CAPABILITY: &str = "rea.static.feature/1.0.0";
pub const MAX_RECORD_BYTES: usize = 8 * 1024 * 1024;
pub const MAX_RECORDS_BYTES: usize = 24 * 1024 * 1024;
pub const MAX_ZIP_BYTES: usize = 32 * 1024 * 1024;
pub const REVIEW_TEXT_MAX_CHARS: usize = 4096;
pub const REVIEW_FIELDS: [&str; 8] = [
    "feature_path_review",
    "input_transformations_review",
    "main_window_creation_review",
    "main_window_document_load_call_review",
    "main_window_preload_configuration_review",
    "renderer_async_completion_review",
    "renderer_result_property_use_review",
    "disk_write_operations_review",
];
const FIELDS: [&str; 16] = [
    "evidence_id",
    "subject",
    "provider",
    "analysis_profile",
    "predicate_type",
    "operation",
    "parameters",
    "raw_result",
    "normalized_result",
    "confidence",
    "authority",
    "environment",
    "limitations",
    "relationship_coverage",
    "locations",
    "evidence_links",
];
pub const MAIN_REVIEWS: [&str; 3] =
    ["main_window_creation_review", "main_window_document_load_call_review", "main_window_preload_configuration_review"];
pub const CALLER_REVIEWS: [&str; 2] = ["renderer_async_completion_review", "renderer_result_property_use_review"];
pub const DISK_REVIEWS: [&str; 1] = ["disk_write_operations_review"];

/// Module limits the tests patch (`patch.object(contract, 'MAX_RECORD_BYTES', …)`).
#[derive(Debug, Clone, Copy)]
pub struct Limits {
    pub max_record_bytes: usize,
    pub max_records_bytes: usize,
    pub max_zip_bytes: usize,
}

impl Default for Limits {
    fn default() -> Self {
        Limits { max_record_bytes: MAX_RECORD_BYTES, max_records_bytes: MAX_RECORDS_BYTES, max_zip_bytes: MAX_ZIP_BYTES }
    }
}

/// A Python exception: `ValueError(reason)` carries the reason the host reports; the others
/// are the built-in errors malformed data provokes in the Python code.
#[derive(Debug, Clone, PartialEq)]
pub enum Exc {
    Value(String),
    Type,
    Attribute,
    Key,
    Index,
    Unicode,
    Recursion,
    /// An exception a Python callback (`read_fn`) raised: type name and `str()`, re-raised as is.
    Raised(String, String),
}

impl Exc {
    pub fn kind(&self) -> &str {
        match self {
            Exc::Value(_) => "ValueError",
            Exc::Type => "TypeError",
            Exc::Attribute => "AttributeError",
            Exc::Key => "KeyError",
            Exc::Index => "IndexError",
            Exc::Unicode => "UnicodeError",
            Exc::Recursion => "RecursionError",
            Exc::Raised(kind, _) => kind,
        }
    }
    pub fn message(&self) -> String {
        match self {
            Exc::Value(reason) => reason.clone(),
            Exc::Raised(_, message) => message.clone(),
            _ => String::new(),
        }
    }
    /// `{"raise": [kind, message]}` for the bridge.
    pub fn to_value(&self) -> Value {
        json!({"raise": [self.kind(), self.message()]})
    }
    /// `except (KeyError, TypeError, IndexError, UnicodeError, AttributeError)` plus every
    /// ValueError: what `semantic_review_projection` turns into `invalid_evidence`.
    fn is_data_error(&self) -> bool {
        !matches!(self, Exc::Recursion | Exc::Raised(..))
    }
}

pub type R<T> = Result<T, Exc>;

pub fn ve<T>(reason: &str) -> R<T> {
    Err(Exc::Value(reason.to_string()))
}

fn invalid<T>() -> R<T> {
    ve("invalid_evidence")
}

/// Python value semantics for JSON values.
pub mod pyv {
    use super::{Exc, R};
    use num_bigint::BigInt;
    use num_traits::{FromPrimitive, Zero};
    use serde_json::{Map, Number, Value};
    use std::cmp::Ordering;

    pub static NONE: Value = Value::Null;

    enum Num {
        Int(BigInt),
        Float(f64),
    }

    fn num(n: &Number) -> Num {
        let text = n.to_string();
        if text.bytes().all(|b| b.is_ascii_digit() || b == b'-') {
            Num::Int(text.parse().unwrap_or_default())
        } else {
            Num::Float(text.parse().unwrap_or(f64::NAN))
        }
    }

    fn numeric(v: &Value) -> Option<Num> {
        match v {
            Value::Bool(b) => Some(Num::Int(BigInt::from(*b as u8))),
            Value::Number(n) => Some(num(n)),
            _ => None,
        }
    }

    /// `type(v) is int`.
    pub fn is_int(v: &Value) -> bool {
        matches!(v, Value::Number(n) if matches!(num(n), Num::Int(_)))
    }

    /// The value of an exact int.
    pub fn int(v: &Value) -> Option<BigInt> {
        match v {
            Value::Number(n) => match num(n) {
                Num::Int(i) => Some(i),
                Num::Float(_) => None,
            },
            _ => None,
        }
    }

    /// An exact int that fits i64 (larger ones saturate; callers compare them to small bounds).
    pub fn small(v: &BigInt) -> i64 {
        i64::try_from(v).unwrap_or(if v.sign() == num_bigint::Sign::Minus { i64::MIN } else { i64::MAX })
    }

    pub fn big(n: i64) -> BigInt {
        BigInt::from(n)
    }

    /// A JSON number for an exact int of any size.
    pub fn int_value(v: &BigInt) -> Value {
        serde_json::from_str(&v.to_string()).unwrap_or(Value::Null)
    }

    fn float_int(x: f64) -> Option<BigInt> {
        if x.is_finite() && x.fract() == 0.0 {
            BigInt::from_f64(x)
        } else {
            None
        }
    }

    fn num_eq(a: &Num, b: &Num) -> bool {
        match (a, b) {
            (Num::Int(x), Num::Int(y)) => x == y,
            (Num::Float(x), Num::Float(y)) => x == y,
            (Num::Int(i), Num::Float(f)) | (Num::Float(f), Num::Int(i)) => float_int(*f).is_some_and(|g| &g == i),
        }
    }

    /// Python `a == b` (`True == 1 == 1.0`, dicts by key set, lists elementwise).
    pub fn eq(a: &Value, b: &Value) -> bool {
        match (a, b) {
            (Value::Null, Value::Null) => true,
            (Value::String(x), Value::String(y)) => x == y,
            (Value::Array(x), Value::Array(y)) => x.len() == y.len() && x.iter().zip(y).all(|(p, q)| eq(p, q)),
            (Value::Object(x), Value::Object(y)) => {
                x.len() == y.len() && x.iter().all(|(k, v)| y.get(k).is_some_and(|w| eq(v, w)))
            }
            _ => match (numeric(a), numeric(b)) {
                (Some(x), Some(y)) => num_eq(&x, &y),
                _ => false,
            },
        }
    }

    /// Python `a < b` for two exact ints.
    pub fn lt(a: &BigInt, b: &BigInt) -> bool {
        a.cmp(b) == Ordering::Less
    }

    /// Hash identity of a hashable value (`True`, `1` and `1.0` collide, as in a Python set);
    /// lists and dicts are unhashable: TypeError.
    pub fn hkey(v: &Value) -> R<String> {
        Ok(match v {
            Value::Null => "n".into(),
            Value::String(s) => format!("s{s}"),
            Value::Bool(_) | Value::Number(_) => match numeric(v).unwrap() {
                Num::Int(i) => format!("i{i}"),
                Num::Float(f) => match float_int(f) {
                    Some(i) => format!("i{i}"),
                    None if f.is_nan() => "fnan".into(),
                    None => format!("f{}", f.to_bits()),
                },
            },
            Value::Array(_) | Value::Object(_) => return Err(Exc::Type),
        })
    }

    /// `v.get(key, default)`: AttributeError when `v` is not a dict.
    pub fn get<'a>(v: &'a Value, key: &str, default: &'a Value) -> R<&'a Value> {
        match v {
            Value::Object(o) => Ok(o.get(key).unwrap_or(default)),
            _ => Err(Exc::Attribute),
        }
    }

    /// `v.get(key)`.
    pub fn get_none<'a>(v: &'a Value, key: &str) -> R<&'a Value> {
        get(v, key, &NONE)
    }

    /// `v[key]` with a str key: KeyError for a dict without it, TypeError for anything else.
    pub fn item<'a>(v: &'a Value, key: &str) -> R<&'a Value> {
        match v {
            Value::Object(o) => o.get(key).ok_or(Exc::Key),
            _ => Err(Exc::Type),
        }
    }

    /// `for x in v`: list items, str characters, dict keys; other values are not iterable.
    pub fn iter(v: &Value) -> R<Vec<Value>> {
        Ok(match v {
            Value::Array(a) => a.clone(),
            Value::String(s) => s.chars().map(|c| Value::String(c.to_string())).collect(),
            Value::Object(o) => o.keys().map(|k| Value::String(k.clone())).collect(),
            _ => return Err(Exc::Type),
        })
    }

    /// `isinstance(v, dict) and set(v) == keys`.
    pub fn key_set_is(v: &Value, keys: &[&str]) -> bool {
        match v {
            Value::Object(o) => o.len() == keys.len() && keys.iter().all(|k| o.contains_key(*k)),
            _ => false,
        }
    }

    pub fn truthy(v: &Value) -> bool {
        match v {
            Value::Number(n) => match num(n) {
                Num::Int(i) => !i.is_zero(),
                Num::Float(f) => f != 0.0,
            },
            other => crate::py::truthy(other),
        }
    }

    /// `str(v)` (Python's repr inside containers).
    pub fn py_str(v: &Value) -> String {
        match v {
            Value::String(s) => s.clone(),
            other => repr(other),
        }
    }

    /// `repr(v)`.
    pub fn repr(v: &Value) -> String {
        match v {
            Value::Null => "None".into(),
            Value::Bool(true) => "True".into(),
            Value::Bool(false) => "False".into(),
            Value::Number(_) => pycompat::json::Dumps::new().dumps(v),
            Value::String(s) => str_repr(s),
            Value::Array(a) => format!("[{}]", a.iter().map(repr).collect::<Vec<_>>().join(", ")),
            Value::Object(o) => {
                let items: Vec<String> = o.iter().map(|(k, v)| format!("{}: {}", str_repr(k), repr(v))).collect();
                format!("{{{}}}", items.join(", "))
            }
        }
    }

    /// `repr(s)` for a str: CPython's quote choice and escapes of non-printable characters.
    pub fn str_repr(s: &str) -> String {
        let quote = if s.contains('\'') && !s.contains('"') { '"' } else { '\'' };
        let mut out = String::with_capacity(s.len() + 2);
        out.push(quote);
        for c in s.chars() {
            match c {
                '\\' => out.push_str("\\\\"),
                '\t' => out.push_str("\\t"),
                '\n' => out.push_str("\\n"),
                '\r' => out.push_str("\\r"),
                c if c == quote => {
                    out.push('\\');
                    out.push(c);
                }
                c if (c as u32) < 0x7f && (c as u32) >= 0x20 => out.push(c),
                c if (c as u32) < 0x80 || !pycompat::text::is_printable(c) => {
                    let n = c as u32;
                    if n < 0x100 {
                        out.push_str(&format!("\\x{n:02x}"));
                    } else if n < 0x10000 {
                        out.push_str(&format!("\\u{n:04x}"));
                    } else {
                        out.push_str(&format!("\\U{n:08x}"));
                    }
                }
                c => out.push(c),
            }
        }
        out.push(quote);
        out
    }

    pub fn obj(v: &Value) -> Option<&Map<String, Value>> {
        v.as_object()
    }
}

use pyv::{eq, get, get_none, hkey, int, is_int, item, iter, key_set_is, truthy};

fn s(text: &str) -> Value {
    Value::String(text.to_string())
}

fn is_str(v: &Value) -> bool {
    v.is_string()
}

fn non_empty_str(v: &Value) -> bool {
    v.as_str().is_some_and(|s| !s.is_empty())
}

fn is_sha(v: &str) -> bool {
    v.len() == 64 && v.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

/// `re.fullmatch(SHA, v)`: TypeError for a non-str.
fn sha_match(v: &Value) -> R<bool> {
    match v {
        Value::String(t) => Ok(is_sha(t)),
        _ => Err(Exc::Type),
    }
}

fn is_evidence_id(v: &str) -> bool {
    v.strip_prefix("ev_").is_some_and(is_sha)
}

/// `json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':')) + '\n'`.
pub fn canonical_json(value: &Value) -> Vec<u8> {
    let mut text = Dumps::new().ascii(false).sorted(true).compact().no_nan().dumps(value);
    text.push('\n');
    text.into_bytes()
}

pub fn sha(payload: &[u8]) -> String {
    text::sha256_hex(payload)
}

/// `str.splitlines(keepends=True)`.
pub fn splitlines_keepends(s: &str) -> Vec<&str> {
    let mut out = Vec::new();
    let mut start = 0;
    let bytes: Vec<(usize, char)> = s.char_indices().collect();
    let mut i = 0;
    while i < bytes.len() {
        let (at, c) = bytes[i];
        let end = match c {
            '\r' => {
                if i + 1 < bytes.len() && bytes[i + 1].1 == '\n' {
                    i += 1;
                    Some(at + 2)
                } else {
                    Some(at + 1)
                }
            }
            '\n' | '\x0b' | '\x0c' | '\x1c' | '\x1d' | '\x1e' | '\u{85}' | '\u{2028}' | '\u{2029}' => Some(at + c.len_utf8()),
            _ => None,
        };
        if let Some(end) = end {
            out.push(&s[start..end]);
            start = end;
        }
        i += 1;
    }
    if start < s.len() {
        out.push(&s[start..]);
    }
    out
}

/// `len(s.encode('utf-16-le')) // 2`.
pub fn utf16_len(s: &str) -> usize {
    s.chars().map(char::len_utf16).sum()
}

fn path(value: &Value) -> R<String> {
    let Some(v) = value.as_str() else { return invalid() };
    if v.is_empty()
        || text::len(v) > 512
        || v.starts_with('/')
        || v.contains('\\')
        || v.contains(':')
        || v.chars().any(|c| (c as u32) < 32 || c as u32 == 127)
        || text::nfc(v) != v
        || v.split('/').any(|p| p.is_empty() || p == "." || p == "..")
    {
        return invalid();
    }
    Ok(v.to_string())
}

/// `_path(value)`.
pub fn checked_path(value: &Value) -> R<String> {
    path(value)
}

/// Validate the public Evidence envelope, preserving every original field.
///
/// REA itself authenticates semantic IDs when re-importing Evidence. Here IDs
/// are syntax-checked and bound to retained records; the host hashes full JSON.
/// This is not an independent implementation of REA's RFC8785 semantic digest.
pub fn validate_evidence(record: &Value, limits: &Limits) -> R<()> {
    if !key_set_is(record, &FIELDS) {
        return invalid();
    }
    let f = |k: &str| &record[k];
    if !f("evidence_id").as_str().is_some_and(is_evidence_id) {
        return invalid();
    }
    for key in ["predicate_type", "operation"] {
        if !non_empty_str(f(key)) {
            return invalid();
        }
    }
    let provider = f("provider");
    if !key_set_is(provider, &["id", "name", "version"])
        || ["id", "name"].iter().any(|k| !non_empty_str(&provider[*k]))
        || !provider["version"].is_null() && !is_str(&provider["version"])
    {
        return invalid();
    }
    if !pyv_in(f("confidence"), &["observed", "derived", "inferred"])
        || !pyv_in(
            f("authority"),
            &["shipped-artifact", "controlled-replay", "historical-reference", "external-service", "analyst-inference"],
        )
    {
        return invalid();
    }
    if !f("parameters").is_object() {
        return invalid();
    }
    for key in ["limitations", "locations", "evidence_links"] {
        if !f(key).is_array() {
            return invalid();
        }
    }
    if f("limitations").as_array().unwrap().iter().any(|s| !is_str(s)) {
        return invalid();
    }
    if f("evidence_links").as_array().unwrap().iter().any(|s| !s.as_str().is_some_and(is_evidence_id)) {
        return invalid();
    }
    let subject = f("subject");
    if !subject.is_null()
        && (!key_set_is(subject, &["name", "digest", "local_path", "format", "architecture"])
            || !key_set_is(&subject["digest"], &["sha256"])
            || !subject["digest"]["sha256"].as_str().is_some_and(is_sha)
            || ["name", "local_path", "format"].iter().any(|k| !non_empty_str(&subject[*k]))
            || subject["local_path"].as_str().unwrap().contains('\0'))
    {
        return invalid();
    }
    let profile = f("analysis_profile");
    if !profile.is_null() && (!profile.is_object() || !eq(&profile.as_object().unwrap().get("provider").cloned().unwrap_or(Value::Null), provider)) {
        return invalid();
    }
    if !f("normalized_result").is_object() {
        return invalid();
    }
    if canonical_json(record).len() > limits.max_record_bytes {
        return ve("analysis_resource_limit");
    }
    Ok(())
}

/// `x in ('a', 'b')` (equality, never hashing).
fn pyv_in(v: &Value, options: &[&str]) -> bool {
    v.as_str().is_some_and(|t| options.contains(&t))
}

/// `list(records.values()) if isinstance(records, dict) else list(records)`, validated.
fn records_list(records: &Value, limits: &Limits) -> R<Vec<Value>> {
    let values: Vec<Value> = match records {
        Value::Object(o) => o.values().cloned().collect(),
        other => iter(other)?,
    };
    let mut ids = std::collections::HashSet::new();
    let mut total = 0;
    for record in &values {
        validate_evidence(record, limits)?;
        let id = record["evidence_id"].as_str().unwrap().to_string();
        if !ids.insert(id) {
            return invalid();
        }
        total += canonical_json(record).len();
    }
    if total > limits.max_records_bytes {
        return ve("analysis_resource_limit");
    }
    Ok(values)
}

fn empty_graph() -> Value {
    json!({"nodes": [], "edges": []})
}

/// `_graph(record)`.
pub fn graph_of(record: &Value) -> R<Value> {
    let result = &record["normalized_result"];
    let graph = get_none(result, "graph")?;
    if !graph.is_object() {
        return Ok(empty_graph());
    }
    if !get_none(graph, "nodes")?.is_array() || !get_none(graph, "edges")?.is_array() {
        return invalid();
    }
    Ok(graph.clone())
}

/// `re.fullmatch(r'jag_node_[0-9a-f]{64}', v)`; TypeError for a non-str.
fn node_id_match(v: &Value) -> R<bool> {
    match v {
        Value::String(t) => Ok(t.strip_prefix("jag_node_").is_some_and(is_sha)),
        _ => Err(Exc::Type),
    }
}

/// Only graph-derived literal channels/API/module/node IDs can be selected.
pub fn seed_candidates(application: &Value, view: &Value, limits: &Limits) -> R<Value> {
    validate_evidence(application, limits)?;
    if !view.is_null() {
        validate_evidence(view, limits)?;
    }
    let mut found: Vec<Value> = Vec::new();
    let mut seen = std::collections::HashSet::new();
    let empty_list = json!([]);
    let empty_dict = json!({});
    let empty_str = s("");
    for node in iter(&graph_of(application)?["nodes"])? {
        if !node.is_object() || !node_id_match(get(&node, "node_id", &empty_str)?)? {
            return invalid();
        }
        let kind = get_none(&node, "kind")?.clone();
        let identity = {
            let v = get_none(&node, "identity")?;
            if truthy(v) {
                v.clone()
            } else {
                json!({})
            }
        };
        let (mut value, mut seed_kind): (Value, Option<&str>) = (Value::Null, None);
        // artifact-local-key.key is often a composite identity such as
        // "main:handle:<channel>:3:39-5:1", not the literal trace seed.
        // Prefer the parser's real channel/API property irrespective of identity.
        for observation in iter(get(&node, "observations", &empty_list)?)? {
            let properties = get(&observation, "properties", &empty_dict)?;
            if pyv_in(&kind, &["ipc-channel", "ipc-handler"]) && get_none(properties, "channel")?.is_string() {
                value = properties["channel"].clone();
                seed_kind = Some("channel");
                break;
            }
            if kind == "context-bridge-api" && get_none(properties, "api_key")?.is_string() {
                value = properties["api_key"].clone();
                seed_kind = Some("api");
                break;
            }
        }
        // Older records can encode a literal channel directly as their key.
        // Accept that only for the channel-specific namespace, never handlers.
        if value.is_null() && kind == "ipc-channel" && get_none(&identity, "namespace")? == "electron-ipc-channel" {
            value = get_none(&identity, "key")?.clone();
            seed_kind = Some("channel");
        }
        if !value.is_string() || seed_kind.is_none() {
            value = node["node_id"].clone();
            seed_kind = Some("node-id");
        }
        let seed_kind = seed_kind.unwrap();
        let key = (seed_kind, value.as_str().unwrap().to_string());
        if !seen.insert(key) {
            continue;
        }
        let mut label = value.clone();
        for o in iter(get(&node, "observations", &empty_list)?)? {
            if get_none(&o, "label")?.is_string() {
                label = item(&o, "label")?.clone();
                break;
            }
        }
        found.push(json!({
            "candidate_id": format!("s{}", found.len() + 1),
            "seed": {"kind": seed_kind, "value": value, "match": "exact", "case_sensitive": true},
            "evidence_id": application["evidence_id"], "node_id": node["node_id"], "label": label,
        }));
    }
    Ok(Value::Array(found))
}

pub fn seed_schema(candidates: &Value) -> R<Value> {
    let mut ids = Vec::new();
    for row in iter(candidates)? {
        ids.push(item(&row, "candidate_id")?.clone());
    }
    ids.push(s(""));
    Ok(json!({"type": "object", "additionalProperties": false,
        "properties": {"candidate_id": {"type": "string", "enum": ids},
                       "found": {"type": "boolean"}}, "required": ["candidate_id", "found"]}))
}

/// `_range_coordinates(value)`: (source, start line, end line).
fn range_coordinates(value: &Value) -> R<(Value, BigInt, BigInt)> {
    if !key_set_is(value, &["kind", "source", "start", "end"]) {
        return invalid();
    }
    for key in ["start", "end"] {
        let point = &value[key];
        if !key_set_is(point, &["line", "column"])
            || !is_int(&point["line"])
            || int(&point["line"]).unwrap() < BigInt::from(1)
            || !is_int(&point["column"])
            || int(&point["column"]).unwrap() < BigInt::from(0)
        {
            return invalid();
        }
    }
    let p = |k: &str, c: &str| int(&value[k][c]).unwrap();
    if (p("end", "line"), p("end", "column")) < (p("start", "line"), p("start", "column")) {
        return invalid();
    }
    Ok((value["source"].clone(), p("start", "line"), p("end", "line")))
}

/// A source authorized for citation: its digest and exact lines.
struct Source {
    digest: String,
    lines: Vec<String>,
}

struct Citer<'a> {
    sources: Vec<(String, Source)>,
    refs: Vec<Value>,
    keys: std::collections::HashSet<Vec<String>>,
    _p: std::marker::PhantomData<&'a ()>,
}

impl Citer<'_> {
    fn source(&self, path: &str) -> Option<&Source> {
        self.sources.iter().find(|(p, _)| p == path).map(|(_, s)| s)
    }

    #[allow(clippy::too_many_arguments)]
    fn add(
        &mut self,
        record: &Value,
        path_value: &Value,
        start: BigInt,
        end: BigInt,
        kind: &str,
        fact: Option<&Value>,
        source_range: Option<&Value>,
        ids: Option<(&str, Value)>,
    ) -> R<()> {
        let path = path(path_value)?;
        let Some(source) = self.source(&path) else { return invalid() };
        let digest = source.digest.clone();
        let lines = source.lines.clone();
        let n = BigInt::from(lines.len());
        let mut end = end;
        // Babel/REA coordinates have an exclusive end. A complete module with
        // its final newline ends at (N+1,0), which is not a source line N+1.
        if let Some(range) = source_range {
            let empty = json!({});
            let start_column = get_none(get(range, "start", &empty)?, "column")?;
            let end_column = get_none(get(range, "end", &empty)?, "column")?;
            if !is_int(start_column) || !is_int(end_column) {
                return invalid();
            }
            let (start_column, end_column) = (int(start_column).unwrap(), int(end_column).unwrap());
            if start_column.clone().min(end_column.clone()) < BigInt::from(0) {
                return invalid();
            }
            if end > start && end_column == BigInt::from(0) {
                end -= 1;
            }
            let end_line = int(&range["end"]["line"]).ok_or(Exc::Type)?;
            for (line_number, column) in [(start.clone(), start_column), (end_line, end_column)] {
                if line_number == &n + 1
                    && column == BigInt::from(0)
                    && !lines.is_empty()
                    && lines.last().unwrap().ends_with(['\n', '\r'])
                {
                    continue;
                }
                if !(BigInt::from(1) <= line_number && line_number <= n) {
                    return invalid();
                }
                let index = pyv::small(&line_number) as usize - 1;
                let content = text::rstrip_chars(&lines[index], "\r\n");
                if column > BigInt::from(utf16_len(content)) {
                    return invalid();
                }
            }
        }
        if start < BigInt::from(1) || end < start || end > n {
            return invalid();
        }
        if let Some(fact) = fact {
            if truthy(fact) {
                let empty = json!({});
                let artifact = get(fact, "artifact", &empty)?;
                if truthy(get_none(artifact, "available")?) && !eq(get_none(&fact["artifact"], "sha256")?, &s(&digest)) {
                    return invalid();
                }
            }
        }
        let (a, b) = (pyv::small(&start) as usize, pyv::small(&end) as usize);
        let mut key = vec![hkey(&record["evidence_id"])?, path.clone(), a.to_string(), b.to_string()];
        if let Some((_, id)) = &ids {
            key.push(hkey(id)?);
        }
        if !self.keys.insert(key) {
            return Ok(());
        }
        // Direct source identity follows its validated path, independently of
        // how many graph spans REA emitted. Graph IDs retain their existing cN
        // sequence; canonical validators/export also accept older opaque IDs.
        let citation_id = if kind == "source" { format!("source:{path}") } else { format!("c{}", self.refs.len() + 1) };
        let state = match fact {
            Some(f) if truthy(f) => get(f, "state", &s("unknown"))?.clone(),
            _ => s("source"),
        };
        let mut row = Map::new();
        row.insert("citation_id".into(), s(&citation_id));
        row.insert("evidence_id".into(), record["evidence_id"].clone());
        row.insert("kind".into(), s(kind));
        row.insert("path".into(), s(&path));
        row.insert("start_line".into(), json!(a));
        row.insert("end_line".into(), json!(b));
        row.insert("sha256".into(), s(&digest));
        row.insert("text".into(), s(&lines[a - 1..b].concat()));
        row.insert("state".into(), state);
        if let Some(range) = source_range {
            row.insert("source_range".into(), range.clone());
        }
        if let Some((name, id)) = ids {
            row.insert(name.into(), id);
        }
        self.refs.push(Value::Object(row));
        Ok(())
    }
}

/// What `read_fn(path)` returned: bytes, or any other value.
pub enum Read {
    Bytes(Vec<u8>),
    NotBytes,
}

/// Hash authorized source bytes and project real graph ranges onto them.
///
/// Direct source references are explicitly separate from graph observations.
/// Their whole-file line ranges support honest inference when REA has no edge.
pub fn source_citations(
    source_rows: &Value,
    read_fn: &mut dyn FnMut(&str) -> R<Read>,
    evidence_records: &Value,
    limits: &Limits,
) -> R<Value> {
    let records = records_list(evidence_records, limits)?;
    if records.is_empty() {
        return invalid();
    }
    let mut citer = Citer { sources: Vec::new(), refs: Vec::new(), keys: Default::default(), _p: Default::default() };
    let mut seen = std::collections::HashSet::new();
    let rows = match source_rows {
        Value::Array(rows) if rows.len() <= 128 => rows,
        _ => return ve("analysis_resource_limit"),
    };
    let mut total_source_bytes = 0;
    for row in rows {
        if !row.is_object() {
            return invalid();
        }
        let path = path(get_none(row, "path")?)?;
        let alias = text::casefold(&path);
        if !seen.insert(alias) {
            return invalid();
        }
        let digest = get_none(row, "sha256")?;
        let Some(digest) = digest.as_str().filter(|d| is_sha(d)) else { return invalid() };
        let raw = match read_fn(&path)? {
            Read::Bytes(raw) if sha(&raw) == digest => raw,
            _ => return ve("project_changed"),
        };
        total_source_bytes += raw.len();
        if raw.len() > 128 * 1024 || total_source_bytes > 1024 * 1024 {
            return ve("analysis_resource_limit");
        }
        let Ok(text) = String::from_utf8(raw) else { return invalid() };
        if text.contains('\0') {
            return invalid();
        }
        // splitlines(keepends=True) retains exact line bytes, including CRLF.
        let lines = splitlines_keepends(&text).into_iter().map(str::to_string).collect();
        if let Some(existing) = citer.sources.iter_mut().find(|(p, _)| *p == path) {
            existing.1 = Source { digest: digest.to_string(), lines };
        } else {
            citer.sources.push((path, Source { digest: digest.to_string(), lines }));
        }
    }
    let empty_list = json!([]);
    let empty_dict = json!({});
    for record in &records {
        let graph = graph_of(record)?;
        let mut node_ids = std::collections::HashSet::new();
        for n in graph["nodes"].as_array().unwrap() {
            if n.is_object() {
                node_ids.insert(hkey(get_none(n, "node_id")?)?);
            }
        }
        for node in graph["nodes"].as_array().unwrap() {
            for observation in iter(get(node, "observations", &empty_list)?)? {
                let fact = get(&observation, "evidence", &empty_dict)?.clone();
                let location = get(&fact, "location", &empty_dict)?;
                let value = if truthy(get_none(location, "available")?) { get(location, "value", &empty_dict)?.clone() } else { json!({}) };
                if get_none(&value, "kind")? == "source-range" {
                    let (source, start, end) = range_coordinates(&value)?;
                    let id = item(node, "node_id")?.clone();
                    citer.add(record, &source, start, end, "graph", Some(&fact), Some(&value), Some(("node_id", id)))?;
                }
            }
        }
        for edge in graph["edges"].as_array().unwrap() {
            if !node_ids.contains(&hkey(get_none(edge, "source_node_id")?)?)
                || !node_ids.contains(&hkey(get_none(edge, "target_node_id")?)?)
            {
                return invalid();
            }
            let fact = get(edge, "evidence", &empty_dict)?.clone();
            let loc = get(&fact, "location", &empty_dict)?;
            let value = if truthy(get_none(loc, "available")?) { get(loc, "value", &empty_dict)?.clone() } else { json!({}) };
            if get_none(&value, "kind")? == "source-range" {
                let (source, start, end) = range_coordinates(&value)?;
                let id = item(edge, "edge_id")?.clone();
                citer.add(record, &source, start, end, "graph", Some(&fact), Some(&value), Some(("edge_id", id)))?;
            }
        }
    }
    let paths: Vec<(String, usize)> = citer.sources.iter().map(|(p, s)| (p.clone(), s.lines.len())).collect();
    for (path, count) in paths {
        if count > 0 {
            citer.add(&records[0], &s(&path), BigInt::from(1), BigInt::from(count), "source", None, None, None)?;
        }
    }
    Ok(Value::Array(citer.refs))
}

/// JavaScript line terminators: `re.split(r'\r\n|[\n\r\u2028\u2029]', text)` and the end of
/// each terminator.
fn js_lines(text: &str) -> (Vec<&str>, Vec<usize>) {
    let mut parts = Vec::new();
    let mut ends = Vec::new();
    let mut start = 0;
    let b = text.as_bytes();
    let mut i = 0;
    while i < text.len() {
        let c = text[i..].chars().next().unwrap();
        let len = if c == '\r' && b.get(i + 1) == Some(&b'\n') {
            2
        } else if matches!(c, '\n' | '\r' | '\u{2028}' | '\u{2029}') {
            c.len_utf8()
        } else {
            0
        };
        if len > 0 {
            parts.push(&text[start..i]);
            ends.push(i + len);
            start = i + len;
            i += len;
        } else {
            i += c.len_utf8();
        }
    }
    parts.push(&text[start..]);
    (parts, ends)
}

struct SemSource {
    index: usize,
    sha256: String,
    boundaries: Vec<std::collections::HashSet<i64>>,
    utf16: Vec<u16>,
    /// Line starts in UTF-16 code units (Python keeps byte offsets: twice these).
    line_offsets: Vec<usize>,
}

fn deep(v: &Value) -> Value {
    v.clone()
}

/// Project existing REA syntax, preserving qualifications rather than judging prose.
///
/// Table indices are reversible through provenance. No source is parsed or
/// executed; ranges use REA/Babel UTF-16 columns, not Python character indices.
/// Omitted graph material remains in the complete original Evidence.
pub fn semantic_review_projection(application: &Value, citations: &Value, limits: &Limits) -> R<Value> {
    validate_evidence(application, limits)?;
    let graph = get_none(&application["normalized_result"], "semantic_graph")?;
    let mut provenance = Map::new();
    provenance.insert("application_evidence_id".into(), application["evidence_id"].clone());
    if graph.is_null() {
        provenance.insert("available".into(), json!(false));
        provenance.insert("reason".into(), s("semantic_graph_unavailable"));
        return Ok(json!({"view": {"available": false, "reason": "semantic_graph_unavailable",
                         "limitations": ["Unavailable syntax metadata does not establish absence of operations."]},
                "provenance": provenance}));
    }
    match project(application, graph, citations, provenance) {
        Ok(v) => Ok(v),
        Err(e) if e.is_data_error() => invalid(),
        Err(e) => Err(e),
    }
}

fn project(application: &Value, graph: &Value, citations: &Value, mut provenance: Map<String, Value>) -> R<Value> {
    if !graph.is_object() || item(graph, "schema")? != "JavaScriptSemanticRelationGraph" {
        return invalid();
    }
    let normalized = &application["normalized_result"];
    if !non_empty_str(item(graph, "graph_id")?)
        || !eq(item(graph, "application_graph_id")?, item(item(normalized, "graph")?, "graph_id")?)
        || !eq(item(graph, "root_artifact_sha256")?, item(normalized, "root_artifact_sha256")?)
    {
        return invalid();
    }
    let mut source_rows = Vec::new();
    let mut sources: Vec<(String, SemSource)> = Vec::new();
    review_inputs(citations, &Value::Null)?;
    for row in iter(citations)? {
        if get_none(&row, "kind")? != "source" {
            continue;
        }
        let path = path(item(&row, "path")?)?;
        let text = item(&row, "text")?.as_str().ok_or(Exc::Attribute)?.to_string();
        if sources.iter().any(|(p, _)| *p == path)
            || !eq(get(&row, "start_line", &json!(1))?, &json!(1))
            || !get_none(&row, "sha256")?.is_string()
            || sha(text.as_bytes()) != row["sha256"].as_str().unwrap()
        {
            return invalid();
        }
        // JavaScript line terminators and UTF-16 boundaries, including EOF.
        let (lines, ends) = js_lines(&text);
        let mut boundaries = Vec::new();
        for line in lines {
            let mut columns = std::collections::HashSet::from([0i64]);
            let mut count = 0i64;
            for c in line.chars() {
                count += c.len_utf16() as i64;
                columns.insert(count);
            }
            boundaries.push(columns);
        }
        let mut line_offsets = vec![0usize];
        let (mut offset, mut previous) = (0usize, 0usize);
        for end in ends {
            offset += utf16_len(&text[previous..end]);
            line_offsets.push(offset);
            previous = end;
        }
        let sha256 = row["sha256"].as_str().unwrap().to_string();
        sources.push((
            path.clone(),
            SemSource { index: source_rows.len(), sha256: sha256.clone(), boundaries, utf16: text.encode_utf16().collect(), line_offsets },
        ));
        source_rows.push(json!([item(&row, "citation_id")?, path, sha256]));
    }
    let find = |p: &str| sources.iter().find(|(q, _)| q == p).map(|(_, s)| s);
    let in_sources = |v: &Value| -> R<bool> {
        hkey(v)?;
        Ok(v.as_str().is_some_and(|p| find(p).is_some()))
    };

    fn indexed(rows: &Value, key: &str) -> R<Vec<(String, Value)>> {
        let Value::Array(rows) = rows else { return invalid() };
        let mut result: Vec<(String, Value)> = Vec::new();
        for row in rows {
            let identity = item(row, key)?;
            match identity.as_str() {
                Some(id) if !id.is_empty() && !result.iter().any(|(k, _)| k == id) => result.push((id.to_string(), row.clone())),
                _ => return invalid(),
            }
        }
        Ok(result)
    }

    let nodes = indexed(item(graph, "nodes")?, "node_id")?;
    let contexts = indexed(item(graph, "evidence_contexts")?, "context_id")?;
    let unknowns = indexed(item(graph, "unknowns")?, "unknown_id")?;
    let node_keys: std::collections::HashSet<&str> = nodes.iter().map(|(k, _)| k.as_str()).collect();
    let in_nodes = |v: &Value| -> R<bool> {
        hkey(v)?;
        Ok(v.as_str().is_some_and(|k| node_keys.contains(k)))
    };
    for (_, row) in &unknowns {
        if !in_nodes(item(row, "node_id")?)? || !item(row, "candidate_node_ids")?.is_array() {
            return invalid();
        }
        for value in row["candidate_node_ids"].as_array().unwrap() {
            if !in_nodes(value)? {
                return invalid();
            }
        }
    }
    if !item(graph, "relations")?.is_array() || !item(graph, "limitations")?.is_array() {
        return invalid();
    }
    if graph["limitations"].as_array().unwrap().iter().any(|v| !is_str(v)) {
        return invalid();
    }
    let mut coverage = deep(item(graph, "coverage")?);
    if !coverage.is_object()
        || !item(&coverage, "status")?.is_string()
        || !item(&coverage, "truncated")?.is_boolean()
        || ["omitted_nodes", "omitted_relations"]
            .iter()
            .map(|k| item(&coverage, k))
            .collect::<R<Vec<_>>>()?
            .iter()
            .any(|v| !is_int(v) || int(v).unwrap() < BigInt::from(0))
        || !item(&coverage, "families")?.is_array()
    {
        return invalid();
    }
    let unknown_keys: std::collections::HashSet<&str> = unknowns.iter().map(|(k, _)| k.as_str()).collect();
    let mut omitted_coverage_ids = 0usize;
    for family in coverage["families"].as_array_mut().unwrap() {
        let values = match family {
            Value::Object(o) => o.shift_remove("unknown_ids").unwrap_or(json!([])),
            _ => return Err(Exc::Type),
        };
        let Value::Array(values) = values else { return invalid() };
        for v in &values {
            hkey(v)?;
            if !v.as_str().is_some_and(|k| unknown_keys.contains(k)) {
                return invalid();
            }
        }
        omitted_coverage_ids += values.len();
    }
    let mut context_ids: Vec<String> = Vec::new();
    let mut context_rows: Vec<Value> = Vec::new();

    let bound = |evidence: &Value, path: &str, context_ids: &mut Vec<String>, context_rows: &mut Vec<Value>| -> R<(Vec<i64>, usize)> {
        let location = item(evidence, "location")?;
        let value = item(location, "value")?;
        if item(location, "available")? != &Value::Bool(true) || item(value, "kind")? != "source-range" || item(value, "source")? != path {
            return invalid();
        }
        let positions = [item(value, "start")?, item(value, "end")?];
        let source = find(path).ok_or(Exc::Key)?;
        let boundaries = &source.boundaries;
        for pos in positions {
            let (line, column) = (item(pos, "line")?, item(pos, "column")?);
            if !is_int(line) || !is_int(column) {
                return invalid();
            }
            let (l, c) = (int(line).unwrap(), int(column).unwrap());
            if !(BigInt::from(1) <= l && l <= BigInt::from(boundaries.len())) {
                return invalid();
            }
            if !boundaries[pyv::small(&l) as usize - 1].contains(&pyv::small(&c)) {
                return invalid();
            }
        }
        let coordinates: Vec<i64> =
            positions.iter().flat_map(|p| ["line", "column"].map(|k| pyv::small(&int(&p[k]).unwrap()))).collect();
        if (coordinates[0], coordinates[1]) > (coordinates[2], coordinates[3]) {
            return invalid();
        }
        let context_id = item(evidence, "context_id")?;
        hkey(context_id)?;
        let context = context_id.as_str().and_then(|id| contexts.iter().find(|(k, _)| k == id)).map(|(_, v)| v).ok_or(Exc::Key)?;
        let context_id = context_id.as_str().unwrap().to_string();
        let artifact = item(context, "artifact")?;
        if item(artifact, "available")? != &Value::Bool(true)
            || item(artifact, "sha256")? != source.sha256.as_str()
            || ["authority", "state", "confidence"].iter().map(|k| item(context, k)).collect::<R<Vec<_>>>()?.iter().any(|v| !non_empty_str(v))
            || !item(context, "coverage")?.is_object()
            || !item(context, "limitations")?.is_array()
            || context["limitations"].as_array().unwrap().iter().any(|v| !is_str(v))
        {
            return invalid();
        }
        if !context_ids.contains(&context_id) {
            context_ids.push(context_id.clone());
            context_rows.push(Value::Array(
                ["authority", "state", "confidence", "artifact", "coverage", "limitations"].iter().map(|k| deep(&context[*k])).collect(),
            ));
        }
        Ok((coordinates, context_ids.iter().position(|c| *c == context_id).unwrap()))
    };

    let mut selected: Vec<String> = Vec::new();
    let mut node_rows = Vec::new();
    let mut unknown_rows = Vec::new();
    let mut unknown_ids: Vec<String> = Vec::new();
    let empty = json!({});
    for (node_id, node) in &nodes {
        let (props, identity) = (item(node, "properties")?, item(node, "identity")?);
        if !props.is_object() || !identity.is_object() {
            return invalid();
        }
        let kind = item(node, "kind")?;
        if !((kind == "expression" && pyv_in(get_none(props, "operation_kind")?, &["read", "write"])) || kind == "task") {
            continue;
        }
        let path_value = item(identity, "module_path")?;
        let evidence = item(node, "evidence")?;
        let location_path = get_none(get(get(evidence, "location", &empty)?, "value", &empty)?, "source")?;
        if !in_sources(path_value)? {
            if in_sources(location_path)? {
                return invalid();
            }
            continue;
        }
        let path = path_value.as_str().unwrap().to_string();
        let (coordinates, context_index) = bound(evidence, &path, &mut context_ids, &mut context_rows)?;
        let value = &evidence["location"]["value"];
        let source = find(&path).unwrap();
        let mut range = Map::new();
        range.insert("start".into(), value["start"].clone());
        range.insert("end".into(), value["end"].clone());
        if item(identity, "artifact_sha256")? != source.sha256.as_str() || !eq(item(identity, "source_range")?, &Value::Object(range)) {
            return invalid();
        }
        let node_index = selected.len();
        selected.push(node_id.clone());
        let (first, column, last, end_column) =
            (coordinates[0] as usize, coordinates[1] as usize, coordinates[2] as usize, coordinates[3] as usize);
        let a = (source.line_offsets[first - 1] + column).min(source.utf16.len());
        let b = (source.line_offsets[last - 1] + end_column).min(source.utf16.len()).max(a);
        let expression_text = String::from_utf16(&source.utf16[a..b]).map_err(|_| Exc::Unicode)?;
        node_rows.push(json!([source.index, coordinates, kind, get_none(node, "label")?, deep(props), context_index, expression_text]));
        for (unknown_id, unknown) in &unknowns {
            if item(unknown, "node_id")? != node_id.as_str() {
                continue;
            }
            let (span, qualification) = bound(item(unknown, "evidence")?, &path, &mut context_ids, &mut context_rows)?;
            let strs = ["family", "reason", "detail"].iter().map(|k| item(unknown, k)).collect::<R<Vec<_>>>()?;
            if strs.iter().any(|v| !is_str(v))
                || !item(unknown, "relation_kinds")?.is_array()
                || unknown["relation_kinds"].as_array().unwrap().iter().any(|v| !is_str(v))
                || !item(unknown, "candidate_node_ids")?.is_array()
            {
                return invalid();
            }
            for v in unknown["candidate_node_ids"].as_array().unwrap() {
                if !in_nodes(v)? {
                    return invalid();
                }
            }
            unknown_ids.push(unknown_id.clone());
            let mut row = vec![json!(node_index)];
            for k in ["family", "relation_kinds", "reason", "detail", "candidate_node_ids"] {
                row.push(deep(&unknown[k]));
            }
            row.push(json!(qualification));
            row.push(json!(span));
            unknown_rows.push(Value::Array(row));
        }
    }
    let mut candidate_associations = 0;
    for (_, unknown) in &unknowns {
        let owner = &unknown["node_id"];
        if selected.iter().any(|n| owner == n.as_str()) {
            continue;
        }
        for candidate in unknown["candidate_node_ids"].as_array().unwrap() {
            if selected.iter().any(|n| candidate == n.as_str()) {
                candidate_associations += 1;
            }
        }
    }
    let descriptor = json!({"selected_nodes": selected.len(), "omitted_nodes": nodes.len() - selected.len(),
        "omitted_relations": graph["relations"].as_array().unwrap().len(), "retained_unknowns": unknown_ids.len(),
        "omitted_unknowns": unknowns.len() - unknown_ids.len(),
        "omitted_candidate_associations": candidate_associations,
        "omitted_coverage_unknown_ids": omitted_coverage_ids,
        "unknown_scope": "Direct node ownership only; candidate associations and all relations omitted.",
        "scope": "Read/write expression and task syntax only; no runtime, receiver resolution or absence inferred. Original IDs and omitted graph material retained in provenance and complete Evidence."});
    let view = json!({"available": true, "source_columns": ["citation_id", "path", "sha256"], "sources": source_rows,
        "node_columns": ["source", "range", "kind", "label", "properties", "context", "expression_text"], "nodes": node_rows,
        "unknown_columns": ["node", "family", "relation_kinds", "reason", "detail", "candidate_nodes", "context", "range"],
        "unknowns": unknown_rows, "context_columns": ["authority", "state", "confidence", "artifact", "coverage", "limitations"],
        "contexts": context_rows, "coverage": coverage, "limitations": deep(&graph["limitations"]),
        "projection": descriptor.clone()});
    provenance.insert("available".into(), json!(true));
    provenance.insert("projection".into(), descriptor);
    provenance.insert("semantic_graph_id".into(), graph["graph_id"].clone());
    provenance.insert("semantic_graph_sha256".into(), s(&sha(&canonical_json(graph))));
    provenance.insert(
        "hash_policy".into(),
        s("SHA-256 of host canonical JSON with LF; complete original CLI bytes retained separately"),
    );
    provenance.insert("node_ids".into(), json!(selected));
    provenance.insert("unknown_ids".into(), json!(unknown_ids));
    provenance.insert("context_ids".into(), json!(context_ids));
    Ok(json!({"view": view, "provenance": provenance}))
}

/// One authorized source citation for review inputs: (start, end, lines as UTF-8).
#[derive(Clone)]
pub struct ReviewSource {
    pub start: BigInt,
    pub end: BigInt,
    pub lines: Vec<String>,
}

pub type ReviewSources = Vec<(String, ReviewSource)>;

fn rs_get<'a>(sources: &'a ReviewSources, id: &str) -> Option<&'a ReviewSource> {
    sources.iter().find(|(k, _)| k == id).map(|(_, v)| v)
}

/// Only authorized source identity/coordinates; no source-content verdict.
pub fn review_inputs(citations: &Value, review_sources: &Value) -> R<(ReviewSources, Map<String, Value>)> {
    let mut sources: ReviewSources = Vec::new();
    let mut ids = std::collections::HashSet::new();
    for row in iter(citations)? {
        let cid = match get_none_if_dict(&row) {
            Some(Value::String(c)) if !c.is_empty() && !ids.contains(c) => c.clone(),
            _ => return invalid(),
        };
        ids.insert(cid.clone());
        if get_none(&row, "kind")? != "source" {
            continue;
        }
        let Some(text) = get_none(&row, "text")?.as_str() else { return invalid() };
        let lines: Vec<String> = splitlines_keepends(text).into_iter().map(str::to_string).collect();
        let start = get(&row, "start_line", &json!(1))?.clone();
        let end = if is_int(&start) {
            let default = pyv::int_value(&(int(&start).unwrap() + BigInt::from(lines.len()) - 1));
            get(&row, "end_line", &default)?.clone()
        } else {
            Value::Null
        };
        if !is_int(&start) || !is_int(&end) {
            return invalid();
        }
        let (start, end) = (int(&start).unwrap(), int(&end).unwrap());
        if start < BigInt::from(1) || lines.is_empty() || &end - &start + 1 != BigInt::from(lines.len()) {
            return invalid();
        }
        if let Some(existing) = sources.iter_mut().find(|(k, _)| *k == cid) {
            existing.1 = ReviewSource { start, end, lines };
        } else {
            sources.push((cid, ReviewSource { start, end, lines }));
        }
    }
    if sources.is_empty() {
        return invalid();
    }
    let review_sources = if review_sources.is_null() { json!({}) } else { review_sources.clone() };
    let Value::Object(review_sources) = review_sources else { return invalid() };
    let allowed: Vec<&str> = MAIN_REVIEWS.iter().chain(&CALLER_REVIEWS).chain(&DISK_REVIEWS).copied().collect();
    if review_sources.keys().any(|k| !allowed.contains(&k.as_str())) {
        return invalid();
    }
    for values in review_sources.values() {
        let Value::Array(values) = values else { return invalid() };
        if values.is_empty() || values.iter().any(|v| !v.as_str().is_some_and(|id| rs_get(&sources, id).is_some())) {
            return invalid();
        }
        let unique: std::collections::HashSet<&str> = values.iter().map(|v| v.as_str().unwrap()).collect();
        if unique.len() != values.len() {
            return invalid();
        }
    }
    Ok((sources, review_sources))
}

/// `row.get('citation_id')` when `row` is a dict (`isinstance(row, dict)` guard).
fn get_none_if_dict(row: &Value) -> Option<&Value> {
    row.as_object().map(|o| o.get("citation_id").unwrap_or(&Value::Null))
}

/// Allowed citation ids: a bound list, or every source (`review_sources.get(name, sources)`).
fn allowed_ids(review_sources: &Map<String, Value>, name: &str, sources: &ReviewSources) -> Vec<String> {
    match review_sources.get(name) {
        Some(Value::Array(ids)) => ids.iter().filter_map(|v| v.as_str().map(str::to_string)).collect(),
        _ => sources.iter().map(|(k, _)| k.clone()).collect(),
    }
}

fn materialize_source_range(value: &Value, allowed: &[String], sources: &ReviewSources) -> R<Value> {
    if !key_set_is(value, &["citation_id", "start_line", "end_line"])
        || !value["citation_id"].as_str().is_some_and(|c| allowed.iter().any(|a| a == c))
        || !is_int(&value["start_line"])
        || !is_int(&value["end_line"])
    {
        return ve("model_output_invalid");
    }
    let cid = value["citation_id"].as_str().unwrap();
    let source = rs_get(sources, cid).ok_or(Exc::Key)?;
    let (first, last) = (int(&value["start_line"]).unwrap(), int(&value["end_line"]).unwrap());
    if !(source.start <= first && first <= last && last <= source.end) {
        return ve("model_output_invalid");
    }
    let a = pyv::small(&(&first - &source.start)) as usize;
    let b = pyv::small(&(&last - &source.start + 1)) as usize;
    let raw: String = source.lines[a.min(source.lines.len())..b.min(source.lines.len())].concat();
    if raw.is_empty() || raw.len() > 2048 || text::strip(&raw).is_empty() {
        return ve("model_output_invalid");
    }
    Ok(json!({"citation_id": cid, "expression": raw}))
}

pub fn explanation_schema(citations: &Value, review_sources: &Value) -> R<Value> {
    let (sources, review_sources) = review_inputs(citations, review_sources)?;
    let source_ids: Vec<String> = sources.iter().map(|(k, _)| k.clone()).collect();
    let range_schema = |ids: &[String]| -> Value {
        let maximum = ids.iter().map(|id| rs_get(&sources, id).unwrap().end.clone()).max().unwrap();
        json!({"type": "object", "additionalProperties": false, "properties": {
            "citation_id": {"type": "string", "enum": ids},
            "start_line": {"type": "integer", "minimum": 1, "maximum": pyv::int_value(&maximum)},
            "end_line": {"type": "integer", "minimum": 1, "maximum": pyv::int_value(&maximum)}},
            "required": ["citation_id", "start_line", "end_line"]})
    };
    let review_schema = |name: &str| -> Value {
        // Assessment precedes model-selected coordinates; bytes come from source.
        let primary = allowed_ids(&review_sources, name, &sources);
        json!({"type": "object", "additionalProperties": false, "properties": {
            "claim": {"type": "object", "additionalProperties": false, "properties": {
                "type": {"type": "string", "enum": ["observation", "inference", "unknown"]},
                "text": {"type": "string", "minLength": 1, "maxLength": REVIEW_TEXT_MAX_CHARS}},
                "required": ["type", "text"]},
            "primary_source": range_schema(&primary),
            "supporting_sources": {"type": "array", "minItems": 0, "maxItems": 3,
                                   "items": range_schema(&source_ids)}},
            "required": ["claim", "primary_source", "supporting_sources"]})
    };
    let mut properties = Map::new();
    for name in REVIEW_FIELDS {
        properties.insert(name.into(), review_schema(name));
    }
    // No item can occur in either mandatory empty array. Keep a valid
    // unconstrained item schema without unreachable claim definitions.
    properties.insert("claims".into(), json!({"type": "array", "minItems": 0, "maxItems": 0, "items": {}}));
    properties.insert("limitations".into(), json!({"type": "array", "maxItems": 0, "items": {}}));
    let mut required: Vec<Value> = REVIEW_FIELDS.iter().map(|n| s(n)).collect();
    required.push(s("claims"));
    required.push(s("limitations"));
    Ok(json!({"type": "object", "additionalProperties": false, "properties": properties, "required": required}))
}

fn review_shape_ok(review: &Value) -> bool {
    key_set_is(review, &["primary_source", "supporting_sources", "claim"])
        && key_set_is(&review["claim"], &["type", "text"])
        && review["claim"]["text"].as_str().is_some_and(|t| (1..=REVIEW_TEXT_MAX_CHARS).contains(&text::len(t)))
        && review["supporting_sources"].as_array().is_some_and(|a| a.len() <= 3)
}

/// The typed claim of one review with its materialized source expressions.
fn review_claim(review: &Value, primary_allowed: &[String], sources: &ReviewSources) -> R<Value> {
    let all: Vec<String> = sources.iter().map(|(k, _)| k.clone()).collect();
    let mut expressions = vec![materialize_source_range(&review["primary_source"], primary_allowed, sources)?];
    for item in review["supporting_sources"].as_array().unwrap() {
        expressions.push(materialize_source_range(item, &all, sources)?);
    }
    let mut citation_ids: Vec<Value> = Vec::new();
    for e in &expressions {
        if !citation_ids.contains(&e["citation_id"]) {
            citation_ids.push(e["citation_id"].clone());
        }
    }
    let mut claim = review["claim"].as_object().unwrap().clone();
    claim.insert("citation_ids".into(), Value::Array(citation_ids));
    claim.insert("source_expressions".into(), Value::Array(expressions));
    Ok(Value::Object(claim))
}

/// Validate mandatory generic reviews and append their exact typed claims.
///
/// This checks schema/references, never an oracle or the truth/completeness of
/// prose. Return the existing bare canonical claim format for the ordinary
/// validator/export path; reference expansion happens once at that boundary.
/// `range_provenance`: `None`, or the caller's dict (it must be empty), filled only after
/// global validation succeeded.
pub fn validate_explanation(
    value: &Value,
    citations: &Value,
    review_sources: &Value,
    range_provenance: Option<&mut Value>,
) -> R<Value> {
    let mut expected: Vec<&str> = vec!["claims", "limitations"];
    expected.extend(REVIEW_FIELDS);
    if !key_set_is(value, &expected)
        || !value["claims"].as_array().is_some_and(|a| a.is_empty())
        || !value["limitations"].as_array().is_some_and(|a| a.is_empty())
    {
        return ve("model_output_invalid");
    }
    let (sources, review_sources) = review_inputs(citations, review_sources)?;
    if let Some(p) = &range_provenance {
        if !p.as_object().is_some_and(|o| o.is_empty()) {
            return invalid();
        }
    }
    let mut merged = Vec::new();
    let mut selected_ranges = Map::new();
    for key in REVIEW_FIELDS {
        let review = &value[key];
        if !review_shape_ok(review) {
            return ve("model_output_invalid");
        }
        merged.push(review_claim(review, &allowed_ids(&review_sources, key, &sources), &sources)?);
        selected_ranges.insert(
            key.into(),
            json!({"primary_source": review["primary_source"], "supporting_sources": review["supporting_sources"]}),
        );
    }
    validate_claims(&json!({"claims": merged, "limitations": value["limitations"]}), citations)?;
    // Publish only after global validation; retain exactly the model's choices
    // without sharing mutable model objects or leaving partial failure state.
    if let Some(p) = range_provenance {
        let o = p.as_object_mut().unwrap();
        for (k, v) in selected_ranges {
            o.insert(k, v);
        }
    }
    Ok(json!({"claims": merged, "limitations": value["limitations"]}))
}

fn review_name_ok(name: &Value) -> R<&str> {
    match name.as_str() {
        Some(n) if REVIEW_FIELDS.contains(&n) => Ok(n),
        _ => invalid(),
    }
}

/// Return one fixed review schema, with the same host source binding.
pub fn explanation_review_schema(review_name: &Value, citations: &Value, review_sources: &Value) -> R<Value> {
    let name = review_name_ok(review_name)?;
    Ok(explanation_schema(citations, review_sources)?["properties"][name].clone())
}

/// Authenticate one raw review without judging or rewriting its prose.
///
/// No placeholder reviews are created. The caller assembles the eight real
/// model outputs and uses the unchanged full validator for final provenance.
pub fn validate_explanation_review(review_name: &Value, value: &Value, citations: &Value, review_sources: &Value) -> R<Value> {
    let name = review_name_ok(review_name)?;
    let (sources, review_sources) = review_inputs(citations, review_sources)?;
    if !review_shape_ok(value) {
        return ve("model_output_invalid");
    }
    let claim = review_claim(value, &allowed_ids(&review_sources, name, &sources), &sources)?;
    validate_claims(&json!({"claims": [claim], "limitations": []}), citations)?;
    Ok(value.clone())
}

/// Name the single expected review without changing its bare schema.
pub fn named_explanation_review_schema(review_name: &Value, citations: &Value, review_sources: &Value) -> R<Value> {
    let bare = explanation_review_schema(review_name, citations, review_sources)?;
    let name = review_name.as_str().unwrap();
    Ok(json!({"type": "object", "additionalProperties": false, "properties": {name: bare}, "required": [name]}))
}

/// Return the exact validated wrapped review, with no renaming or repair.
pub fn validate_named_explanation_review(review_name: &Value, value: &Value, citations: &Value, review_sources: &Value) -> R<Value> {
    let name = review_name_ok(review_name)?;
    if !key_set_is(value, &[name]) {
        return ve("model_output_invalid");
    }
    let bare = validate_explanation_review(review_name, &value[name], citations, review_sources)?;
    Ok(json!({name: bare}))
}

/// Authenticate literal model quotes, never their interpretation or callee.
fn validate_source_expressions(expressions: &Value, citation_ids: &[Value], lookup: &Lookup) -> R<()> {
    let Some(expressions) = expressions.as_array().filter(|a| (1..=4).contains(&a.len())) else {
        return ve("model_output_invalid");
    };
    for quote in expressions {
        if !key_set_is(quote, &["citation_id", "expression"])
            || !quote["citation_id"].is_string()
            || !citation_ids.contains(&quote["citation_id"])
            || !quote["expression"].as_str().is_some_and(|e| (1..=2048).contains(&text::len(e)) && !text::strip(e).is_empty())
        {
            return ve("model_output_invalid");
        }
        let reference = lookup.get(quote["citation_id"].as_str().unwrap()).unwrap();
        let ref_text = get_none(reference, "text")?;
        if get_none(reference, "kind")? != "source"
            || !ref_text.is_string()
            || !ref_text.as_str().unwrap().contains(quote["expression"].as_str().unwrap())
        {
            return ve("model_output_invalid");
        }
    }
    Ok(())
}

/// `{row['citation_id']: row for row in citations}` (keys hashed as Python hashes them).
pub struct Lookup {
    rows: std::collections::HashMap<String, Value>,
}

impl Lookup {
    fn get(&self, id: &str) -> Option<&Value> {
        self.rows.get(&format!("s{id}"))
    }
}

fn lookup_of(citations: &Value) -> R<(Lookup, usize)> {
    let rows = iter(citations)?;
    let mut keys = std::collections::HashMap::new();
    for row in &rows {
        keys.insert(hkey(item(row, "citation_id")?)?, row.clone());
    }
    let n = keys.len();
    Ok((Lookup { rows: keys }, rows.len() - n))
}

pub fn validate_claims(value: &Value, citations: &Value) -> R<Value> {
    let (lookup, duplicates) = lookup_of(citations)?;
    if duplicates != 0 {
        return invalid();
    }
    if !key_set_is(value, &["claims", "limitations"])
        || !value["claims"].as_array().is_some_and(|a| (1..=32).contains(&a.len()))
        || !value["limitations"].as_array().is_some_and(|a| a.len() <= 32)
        || value["limitations"].as_array().unwrap().iter().any(|t| !t.as_str().is_some_and(|t| (1..=4096).contains(&text::len(t))))
    {
        return ve("model_output_invalid");
    }
    let mut claims = Vec::new();
    for row in value["claims"].as_array().unwrap() {
        let ok = (key_set_is(row, &["type", "text", "citation_ids"]) || key_set_is(row, &["type", "text", "citation_ids", "source_expressions"]))
            && pyv_in(&row["type"], &["observation", "inference", "unknown"])
            && row["text"].as_str().is_some_and(|t| (1..=4096).contains(&text::len(t)))
            && row["citation_ids"].as_array().is_some_and(|ids| {
                ids.len() <= 16
                    && ids.iter().all(|c| c.as_str().is_some_and(|c| lookup.get(c).is_some()))
                    && ids.iter().map(|c| c.as_str().unwrap()).collect::<std::collections::HashSet<_>>().len() == ids.len()
            })
            && (row["type"] == "unknown" || !row["citation_ids"].as_array().unwrap().is_empty());
        if !ok {
            return ve("model_output_invalid");
        }
        let ids = row["citation_ids"].as_array().unwrap();
        let references: Vec<Value> = ids.iter().map(|c| lookup.get(c.as_str().unwrap()).unwrap().clone()).collect();
        if row.as_object().unwrap().contains_key("source_expressions") {
            if ids.is_empty() {
                return ve("model_output_invalid");
            }
            for reference in &references {
                if get_none(reference, "kind")? != "source" {
                    return ve("model_output_invalid");
                }
            }
            validate_source_expressions(&row["source_expressions"], ids, &lookup)?;
        }
        if row["type"] == "observation" {
            for reference in &references {
                if get_none(reference, "kind")? == "graph" && get_none(reference, "state")? != "observed" {
                    return ve("model_output_invalid");
                }
            }
        }
        let mut claim = row.as_object().unwrap().clone();
        claim.insert("references".into(), Value::Array(references));
        claims.push(Value::Object(claim));
    }
    Ok(json!({"claims": claims, "limitations": value["limitations"]}))
}

/// All target/model text becomes escaped plain text: no HTML, links, fences,
/// image fetches, autolinks, headings or executable Markdown destinations.
pub fn inert(value: &Value) -> String {
    let text = pyv::py_str(value);
    // html.escape(str(value), quote=True), then re.sub(r'([\\`*_{}\[\]()!#|>+\-.])', r'\\\1', ...).
    let mut escaped = String::with_capacity(text.len() + 8);
    for c in text.chars() {
        match c {
            '&' => escaped.push_str("&amp;"),
            '<' => escaped.push_str("&lt;"),
            '>' => escaped.push_str("&gt;"),
            '"' => escaped.push_str("&quot;"),
            '\'' => escaped.push_str("&#x27;"),
            c => escaped.push(c),
        }
    }
    let mut out = String::with_capacity(escaped.len() * 2);
    for c in escaped.chars() {
        if "\\`*_{}[]()!#|>+-.".contains(c) {
            out.push('\\');
        }
        out.push(c);
    }
    out
}

/// Python `json.loads(raw)` for raw CLI bytes, then `== expected` (see [`pyjson`]).
pub fn raw_matches(raw: &[u8], expected: &Value) -> R<bool> {
    match pyjson::loads(raw) {
        Ok(original) => Ok(original.eq_value(expected)),
        Err(()) => invalid(),
    }
}

/// `json.loads` on bytes with CPython's rules, producing a value only for equality with a
/// record that came through JSON: NaN, infinities and lone surrogates never equal such a record.
pub mod pyjson {
    use num_bigint::BigInt;
    use num_traits::FromPrimitive;
    use serde_json::Value;

    pub enum PyVal {
        None,
        Bool(bool),
        Int(BigInt),
        Float(f64),
        Str(String),
        /// A value no JSON-carried record can equal (NaN, inf, a str with a lone surrogate).
        Poison,
        List(Vec<PyVal>),
        Dict(Vec<(String, PyVal)>, bool),
    }

    const MAX_DEPTH: usize = 900;

    fn detect(b: &[u8]) -> &'static str {
        if b.starts_with(&[0, 0, 0xfe, 0xff]) || b.starts_with(&[0xff, 0xfe, 0, 0]) {
            return "utf-32";
        }
        if b.starts_with(&[0xfe, 0xff]) || b.starts_with(&[0xff, 0xfe]) {
            return "utf-16";
        }
        if b.starts_with(&[0xef, 0xbb, 0xbf]) {
            return "utf-8-sig";
        }
        if b.len() >= 4 {
            if b[0] == 0 {
                return if b[1] != 0 { "utf-16-be" } else { "utf-32-be" };
            }
            if b[1] == 0 {
                return if b[2] != 0 || b[3] != 0 { "utf-16-le" } else { "utf-32-le" };
            }
        } else if b.len() == 2 {
            if b[0] == 0 {
                return "utf-16-be";
            }
            if b[1] == 0 {
                return "utf-16-le";
            }
        }
        "utf-8"
    }

    /// UTF-8 with `surrogatepass`: code points, surrogates allowed.
    fn utf8(b: &[u8]) -> Result<Vec<u32>, ()> {
        let mut out = Vec::with_capacity(b.len());
        let mut i = 0;
        while i < b.len() {
            let c = b[i];
            let (len, min, init) = match c {
                0x00..=0x7f => {
                    out.push(c as u32);
                    i += 1;
                    continue;
                }
                0xc2..=0xdf => (2, 0x80, (c & 0x1f) as u32),
                0xe0..=0xef => (3, 0x800, (c & 0x0f) as u32),
                0xf0..=0xf4 => (4, 0x10000, (c & 0x07) as u32),
                _ => return Err(()),
            };
            if i + len > b.len() {
                return Err(());
            }
            let mut v = init;
            for k in 1..len {
                let d = b[i + k];
                if d & 0xc0 != 0x80 {
                    return Err(());
                }
                v = (v << 6) | (d & 0x3f) as u32;
            }
            if v < min || v > 0x10ffff {
                return Err(());
            }
            out.push(v);
            i += len;
        }
        Ok(out)
    }

    fn utf16(b: &[u8], big: bool, surrogatepass: bool) -> Result<Vec<u32>, ()> {
        if !b.len().is_multiple_of(2) {
            return Err(());
        }
        let units: Vec<u16> =
            b.chunks(2).map(|c| if big { u16::from_be_bytes([c[0], c[1]]) } else { u16::from_le_bytes([c[0], c[1]]) }).collect();
        let mut out = Vec::new();
        let mut i = 0;
        while i < units.len() {
            let u = units[i] as u32;
            if (0xd800..0xdc00).contains(&u) && i + 1 < units.len() && (0xdc00..0xe000).contains(&(units[i + 1] as u32)) {
                out.push(0x10000 + ((u - 0xd800) << 10) + (units[i + 1] as u32 - 0xdc00));
                i += 2;
                continue;
            }
            if (0xd800..0xe000).contains(&u) && !surrogatepass {
                return Err(());
            }
            out.push(u);
            i += 1;
        }
        Ok(out)
    }

    fn utf32(b: &[u8], big: bool) -> Result<Vec<u32>, ()> {
        if !b.len().is_multiple_of(4) {
            return Err(());
        }
        b.chunks(4)
            .map(|c| {
                let v = if big { u32::from_be_bytes([c[0], c[1], c[2], c[3]]) } else { u32::from_le_bytes([c[0], c[1], c[2], c[3]]) };
                if v > 0x10ffff {
                    Err(())
                } else {
                    Ok(v)
                }
            })
            .collect()
    }

    fn decode(b: &[u8]) -> Result<Vec<u32>, ()> {
        match detect(b) {
            "utf-32" => {
                let big = b.starts_with(&[0, 0, 0xfe, 0xff]);
                utf32(&b[4..], big)
            }
            "utf-16" => {
                let big = b.starts_with(&[0xfe, 0xff]);
                utf16(&b[2..], big, true)
            }
            "utf-8-sig" => utf8(&b[3..]),
            "utf-16-be" => utf16(b, true, true),
            "utf-16-le" => utf16(b, false, true),
            "utf-32-be" => utf32(b, true),
            "utf-32-le" => utf32(b, false),
            _ => utf8(b),
        }
    }

    struct P<'a> {
        s: &'a [u32],
        i: usize,
    }

    fn ws(c: u32) -> bool {
        matches!(c, 0x20 | 0x09 | 0x0a | 0x0d)
    }

    impl P<'_> {
        fn skip(&mut self) {
            while self.i < self.s.len() && ws(self.s[self.i]) {
                self.i += 1;
            }
        }
        fn peek(&self) -> Option<u32> {
            self.s.get(self.i).copied()
        }
        fn lit(&mut self, word: &str) -> bool {
            let w: Vec<u32> = word.chars().map(|c| c as u32).collect();
            if self.s[self.i..].starts_with(&w) {
                self.i += w.len();
                true
            } else {
                false
            }
        }
        fn value(&mut self, depth: usize) -> Result<PyVal, ()> {
            if depth > MAX_DEPTH {
                return Err(());
            }
            let c = self.peek().ok_or(())?;
            match c {
                0x22 => {
                    self.i += 1;
                    self.string()
                }
                0x7b => {
                    self.i += 1;
                    self.object(depth)
                }
                0x5b => {
                    self.i += 1;
                    self.array(depth)
                }
                _ if self.lit("null") => Ok(PyVal::None),
                _ if self.lit("true") => Ok(PyVal::Bool(true)),
                _ if self.lit("false") => Ok(PyVal::Bool(false)),
                _ if self.lit("NaN") || self.lit("Infinity") || self.lit("-Infinity") => Ok(PyVal::Poison),
                _ => self.number(),
            }
        }
        fn number(&mut self) -> Result<PyVal, ()> {
            let start = self.i;
            let digit = |c: Option<u32>| c.is_some_and(|c| (0x30..=0x39).contains(&c));
            if self.peek() == Some(0x2d) {
                self.i += 1;
            }
            match self.peek() {
                Some(0x30) => self.i += 1,
                Some(0x31..=0x39) => {
                    while digit(self.peek()) {
                        self.i += 1;
                    }
                }
                _ => return Err(()),
            }
            let mut float = false;
            if self.peek() == Some(0x2e) && digit(self.s.get(self.i + 1).copied()) {
                float = true;
                self.i += 1;
                while digit(self.peek()) {
                    self.i += 1;
                }
            }
            if matches!(self.peek(), Some(0x65 | 0x45)) {
                let save = self.i;
                self.i += 1;
                if matches!(self.peek(), Some(0x2b | 0x2d)) {
                    self.i += 1;
                }
                if digit(self.peek()) {
                    float = true;
                    while digit(self.peek()) {
                        self.i += 1;
                    }
                } else {
                    self.i = save;
                }
            }
            let text: String = self.s[start..self.i].iter().map(|&c| char::from_u32(c).unwrap()).collect();
            if float {
                let x: f64 = text.parse().map_err(|_| ())?;
                Ok(if x.is_finite() { PyVal::Float(x) } else { PyVal::Poison })
            } else {
                let digits = text.trim_start_matches('-').len();
                if digits > 4300 {
                    return Err(());
                }
                Ok(PyVal::Int(text.parse().map_err(|_| ())?))
            }
        }
        fn hex4(&mut self) -> Result<u32, ()> {
            let mut v = 0;
            for _ in 0..4 {
                let c = self.peek().ok_or(())?;
                let d = char::from_u32(c).and_then(|c| c.to_digit(16)).ok_or(())?;
                v = v * 16 + d;
                self.i += 1;
            }
            Ok(v)
        }
        fn string_units(&mut self) -> Result<Vec<u32>, ()> {
            let mut out = Vec::new();
            loop {
                let c = self.peek().ok_or(())?;
                self.i += 1;
                match c {
                    0x22 => return Ok(out),
                    0x5c => {
                        let e = self.peek().ok_or(())?;
                        self.i += 1;
                        match e {
                            0x22 => out.push(0x22),
                            0x5c => out.push(0x5c),
                            0x2f => out.push(0x2f),
                            0x62 => out.push(8),
                            0x66 => out.push(12),
                            0x6e => out.push(10),
                            0x72 => out.push(13),
                            0x74 => out.push(9),
                            0x75 => {
                                let mut u = self.hex4()?;
                                if (0xd800..0xdc00).contains(&u) && self.s.get(self.i) == Some(&0x5c) && self.s.get(self.i + 1) == Some(&0x75) {
                                    let save = self.i;
                                    self.i += 2;
                                    let low = self.hex4()?;
                                    if (0xdc00..0xe000).contains(&low) {
                                        u = 0x10000 + ((u - 0xd800) << 10) + (low - 0xdc00);
                                    } else {
                                        self.i = save;
                                    }
                                }
                                out.push(u);
                            }
                            _ => return Err(()),
                        }
                    }
                    c if c < 0x20 => return Err(()),
                    c => out.push(c),
                }
            }
        }
        fn string(&mut self) -> Result<PyVal, ()> {
            let units = self.string_units()?;
            Ok(to_str(&units).map(PyVal::Str).unwrap_or(PyVal::Poison))
        }
        fn object(&mut self, depth: usize) -> Result<PyVal, ()> {
            let mut items: Vec<(String, PyVal)> = Vec::new();
            let mut poison = false;
            self.skip();
            if self.peek() == Some(0x7d) {
                self.i += 1;
                return Ok(PyVal::Dict(items, false));
            }
            loop {
                if self.peek() != Some(0x22) {
                    return Err(());
                }
                self.i += 1;
                let key = self.string_units()?;
                self.skip();
                if self.peek() != Some(0x3a) {
                    return Err(());
                }
                self.i += 1;
                self.skip();
                let value = self.value(depth + 1)?;
                match to_str(&key) {
                    Some(k) => {
                        if let Some(slot) = items.iter_mut().find(|(q, _)| *q == k) {
                            slot.1 = value;
                        } else {
                            items.push((k, value));
                        }
                    }
                    None => poison = true,
                }
                self.skip();
                match self.peek() {
                    Some(0x7d) => {
                        self.i += 1;
                        return Ok(PyVal::Dict(items, poison));
                    }
                    Some(0x2c) => {
                        self.i += 1;
                        self.skip();
                    }
                    _ => return Err(()),
                }
            }
        }
        fn array(&mut self, depth: usize) -> Result<PyVal, ()> {
            let mut items = Vec::new();
            self.skip();
            if self.peek() == Some(0x5d) {
                self.i += 1;
                return Ok(PyVal::List(items));
            }
            loop {
                items.push(self.value(depth + 1)?);
                self.skip();
                match self.peek() {
                    Some(0x5d) => {
                        self.i += 1;
                        return Ok(PyVal::List(items));
                    }
                    Some(0x2c) => {
                        self.i += 1;
                        self.skip();
                    }
                    _ => return Err(()),
                }
            }
        }
    }

    fn to_str(units: &[u32]) -> Option<String> {
        units.iter().map(|&u| char::from_u32(u)).collect()
    }

    /// The text `json.loads(raw)` parses (encoding detected as Python does); `None` when it does
    /// not decode or holds a lone surrogate (a str Rust cannot hold).
    pub fn decode_str(raw: &[u8]) -> Option<String> {
        to_str(&decode(raw).ok()?)
    }

    #[allow(clippy::result_unit_err)]
    /// `json.loads(raw)`; `Err` for every error Python raises there (ValueError, UnicodeError,
    /// RecursionError).
    pub fn loads(raw: &[u8]) -> Result<PyVal, ()> {
        let text = decode(raw)?;
        let mut p = P { s: &text, i: 0 };
        p.skip();
        let v = p.value(0)?;
        p.skip();
        if p.i != text.len() {
            return Err(());
        }
        Ok(v)
    }

    impl PyVal {
        /// Python `self == value`.
        pub fn eq_value(&self, value: &Value) -> bool {
            match (self, value) {
                (PyVal::Poison, _) => false,
                (PyVal::None, Value::Null) => true,
                (PyVal::Str(a), Value::String(b)) => a == b,
                (PyVal::List(a), Value::Array(b)) => a.len() == b.len() && a.iter().zip(b).all(|(x, y)| x.eq_value(y)),
                (PyVal::Dict(a, poison), Value::Object(b)) => {
                    !poison && a.len() == b.len() && a.iter().all(|(k, v)| b.get(k).is_some_and(|w| v.eq_value(w)))
                }
                (PyVal::Bool(_) | PyVal::Int(_) | PyVal::Float(_), Value::Bool(_) | Value::Number(_)) => {
                    let mine = match self {
                        PyVal::Bool(b) => Value::Bool(*b),
                        PyVal::Int(i) => super::pyv::int_value(i),
                        PyVal::Float(f) => {
                            // Compare exactly: an integral float equals the int of the same value.
                            match BigInt::from_f64(*f).filter(|_| f.fract() == 0.0) {
                                Some(i) if !value.is_boolean() && super::pyv::is_int(value) => {
                                    return super::pyv::int(value).is_some_and(|j| i == j);
                                }
                                _ => serde_json::Number::from_f64(*f).map(Value::Number).unwrap_or(Value::Null),
                            }
                        }
                        _ => unreachable!(),
                    };
                    super::pyv::eq(&mine, value)
                }
                _ => false,
            }
        }
    }
}

/// System zlib (the library the app's CPython links): raw deflate and CRC-32 as `zipfile` uses.
mod zlib {
    use std::ffi::{c_char, c_int, c_uint, c_ulong, c_void};

    #[repr(C)]
    struct ZStream {
        next_in: *const u8,
        avail_in: c_uint,
        total_in: c_ulong,
        next_out: *mut u8,
        avail_out: c_uint,
        total_out: c_ulong,
        msg: *const c_char,
        state: *mut c_void,
        zalloc: *const c_void,
        zfree: *const c_void,
        opaque: *mut c_void,
        data_type: c_int,
        adler: c_ulong,
        reserved: c_ulong,
    }

    #[link(name = "z")]
    extern "C" {
        fn zlibVersion() -> *const c_char;
        fn deflateInit2_(s: *mut ZStream, level: c_int, method: c_int, bits: c_int, mem: c_int, strategy: c_int, v: *const c_char, size: c_int) -> c_int;
        fn deflate(s: *mut ZStream, flush: c_int) -> c_int;
        fn deflateEnd(s: *mut ZStream) -> c_int;
        fn crc32(crc: c_ulong, buf: *const u8, len: c_uint) -> c_ulong;
    }

    /// `zlib.compressobj(-1, DEFLATED, -15)`, `.compress(data)` then `.flush()`.
    pub fn raw_deflate(data: &[u8]) -> Vec<u8> {
        let mut stream = ZStream {
            next_in: std::ptr::null(),
            avail_in: 0,
            total_in: 0,
            next_out: std::ptr::null_mut(),
            avail_out: 0,
            total_out: 0,
            msg: std::ptr::null(),
            state: std::ptr::null_mut(),
            zalloc: std::ptr::null(),
            zfree: std::ptr::null(),
            opaque: std::ptr::null_mut(),
            data_type: 0,
            adler: 0,
            reserved: 0,
        };
        // SAFETY: a zeroed z_stream with default allocators; libz's own version string.
        let code = unsafe { deflateInit2_(&mut stream, -1, 8, -15, 8, 0, zlibVersion(), std::mem::size_of::<ZStream>() as c_int) };
        assert_eq!(code, 0, "deflateInit2");
        let mut out = Vec::new();
        let mut chunk = vec![0u8; 64 * 1024];
        for (input, flush) in [(data, 0), (&[][..], 4)] {
            stream.next_in = input.as_ptr();
            stream.avail_in = input.len() as c_uint;
            loop {
                stream.next_out = chunk.as_mut_ptr();
                stream.avail_out = chunk.len() as c_uint;
                // SAFETY: next_in/avail_in describe `input`, next_out/avail_out `chunk`.
                let code = unsafe { deflate(&mut stream, flush) };
                out.extend_from_slice(&chunk[..chunk.len() - stream.avail_out as usize]);
                if code == 1 || (stream.avail_out != 0 && flush == 0) {
                    break;
                }
                assert!(code == 0 || code == -5, "deflate");
            }
        }
        // SAFETY: initialised above, ended once.
        unsafe { deflateEnd(&mut stream) };
        out
    }

    pub fn crc(data: &[u8]) -> u32 {
        let mut value: c_ulong = 0;
        for part in data.chunks(1 << 30) {
            // SAFETY: the pointer and length describe `part`.
            value = unsafe { crc32(value, part.as_ptr(), part.len() as c_uint) };
        }
        value as u32
    }
}

/// `zipfile.ZipFile(BytesIO(), 'w', ZIP_DEFLATED)` with one `writestr(ZipInfo(name,
/// date_time=(2026, 10, 15, 0, 0, 0)), raw)` per member, external_attr 0o100600 << 16.
pub fn zip_members(members: &[(String, Vec<u8>)]) -> Vec<u8> {
    let dosdate: u16 = ((2026 - 1980) << 9) | (10 << 5) | 15;
    let dostime: u16 = 0;
    let mut out = Vec::new();
    let mut central = Vec::new();
    for (name, raw) in members {
        let (filename, flags): (&[u8], u16) = if name.is_ascii() { (name.as_bytes(), 0) } else { (name.as_bytes(), 0x800) };
        let compressed = zlib::raw_deflate(raw);
        let crc = zlib::crc(raw);
        let offset = out.len() as u32;
        out.extend_from_slice(b"PK\x03\x04");
        out.extend_from_slice(&[20, 0]);
        out.extend_from_slice(&flags.to_le_bytes());
        out.extend_from_slice(&8u16.to_le_bytes());
        out.extend_from_slice(&dostime.to_le_bytes());
        out.extend_from_slice(&dosdate.to_le_bytes());
        out.extend_from_slice(&crc.to_le_bytes());
        out.extend_from_slice(&(compressed.len() as u32).to_le_bytes());
        out.extend_from_slice(&(raw.len() as u32).to_le_bytes());
        out.extend_from_slice(&(filename.len() as u16).to_le_bytes());
        out.extend_from_slice(&0u16.to_le_bytes());
        out.extend_from_slice(filename);
        out.extend_from_slice(&compressed);
        central.extend_from_slice(b"PK\x01\x02");
        central.extend_from_slice(&[20, 3, 20, 0]);
        central.extend_from_slice(&flags.to_le_bytes());
        central.extend_from_slice(&8u16.to_le_bytes());
        central.extend_from_slice(&dostime.to_le_bytes());
        central.extend_from_slice(&dosdate.to_le_bytes());
        central.extend_from_slice(&crc.to_le_bytes());
        central.extend_from_slice(&(compressed.len() as u32).to_le_bytes());
        central.extend_from_slice(&(raw.len() as u32).to_le_bytes());
        central.extend_from_slice(&(filename.len() as u16).to_le_bytes());
        central.extend_from_slice(&[0, 0, 0, 0, 0, 0, 0, 0]);
        central.extend_from_slice(&((0o100600u32) << 16).to_le_bytes());
        central.extend_from_slice(&offset.to_le_bytes());
        central.extend_from_slice(filename);
    }
    let start = out.len() as u32;
    out.extend_from_slice(&central);
    out.extend_from_slice(b"PK\x05\x06");
    out.extend_from_slice(&[0, 0, 0, 0]);
    out.extend_from_slice(&(members.len() as u16).to_le_bytes());
    out.extend_from_slice(&(members.len() as u16).to_le_bytes());
    out.extend_from_slice(&(central.len() as u32).to_le_bytes());
    out.extend_from_slice(&start.to_le_bytes());
    out.extend_from_slice(&[0, 0]);
    out
}

/// The exact CLI bytes of each record (`raw_records`); `None` marks a value that is not bytes.
pub type RawRecords = [(String, Option<Vec<u8>>)];

/// The result of [`export_report`].
pub struct Export {
    pub payload: Vec<u8>,
    pub sha256: String,
    pub name: String,
    pub sources: Value,
    pub manifest: Value,
}

fn job_id_ok(v: &Value) -> R<bool> {
    match v {
        Value::String(t) => Ok((1..=96).contains(&t.chars().count()) && t.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')),
        _ => Err(Exc::Type),
    }
}

const NOTICE: &str = "> REA sperimentale: le spiegazioni possono contenere errori o citazioni insufficienti. Verifica le affermazioni sui sorgenti; l\u{2019}integrit\u{e0} di questo rapporto non ne certifica la correttezza.";
/// [`NOTICE`] and the report's own words in the English app (2026-11-29).
const NOTICE_EN: &str = "> Experimental REA: the explanations may contain errors or insufficient citations. Check the statements against the sources; this report's integrity does not certify their correctness.";

/// Build an in-memory ZIP; only authenticated upload can publish success.
///
/// raw_records carries the exact complete CLI stdout bytes collected by the
/// adapter. When supplied, every record must match and its original whitespace
/// and encoding are retained verbatim; manifest hashes commit those raw bytes.
/// The ZIP's own digest is returned externally, never placed inside itself.
/// Manifest hashes cover every other member (manifest cannot hash itself).
pub fn export_report(
    metadata: &Value,
    records: &Value,
    claims: &Value,
    citations: &Value,
    raw_records: Option<&RawRecords>,
    limits: &Limits,
) -> R<Export> {
    if !metadata.is_object() || !job_id_ok(get(metadata, "job_id", &s(""))?)? {
        return invalid();
    }
    let Some(record_map) = records.as_object().filter(|o| o.keys().all(|k| ["application", "view", "trace"].contains(&k.as_str())))
    else {
        return invalid();
    };
    records_list(records, limits)?;
    if let Some(raw_records) = raw_records {
        if raw_records.len() != record_map.len() || raw_records.iter().any(|(k, _)| !record_map.contains_key(k)) {
            return invalid();
        }
        let mut total_raw = 0;
        for (key, raw) in raw_records {
            let Some(raw) = raw else { return invalid() };
            total_raw += raw.len();
            if raw.len() > limits.max_record_bytes || total_raw > limits.max_records_bytes {
                return ve("analysis_resource_limit");
            }
            if !raw_matches(raw, &record_map[key])? {
                return invalid();
            }
        }
    }
    let mut clean_claims = Vec::new();
    for row in iter(item(claims, "claims")?)? {
        let mut c = Map::new();
        for k in ["type", "text", "citation_ids"] {
            c.insert(k.into(), item(&row, k)?.clone());
        }
        if row.as_object().is_some_and(|o| o.contains_key("source_expressions")) {
            c.insert("source_expressions".into(), row["source_expressions"].clone());
        }
        clean_claims.push(Value::Object(c));
    }
    let clean = json!({"claims": clean_claims, "limitations": item(claims, "limitations")?});
    let validated = validate_claims(&clean, citations)?;
    let used: std::collections::HashSet<String> = validated["claims"]
        .as_array()
        .unwrap()
        .iter()
        .flat_map(|row| row["citation_ids"].as_array().unwrap().iter().map(|c| c.as_str().unwrap().to_string()))
        .collect();
    let mut selected = Vec::new();
    for row in iter(citations)? {
        if item(&row, "citation_id")?.as_str().is_some_and(|c| used.contains(c)) {
            selected.push(row);
        }
    }
    let record_ids: std::collections::HashSet<String> =
        record_map.values().map(|r| r["evidence_id"].as_str().unwrap().to_string()).collect();
    let mut members: Vec<(String, Vec<u8>)> = Vec::new();
    let mut evidence_rows = Vec::new();
    let mut source_members = Vec::new();
    for (key, record) in record_map {
        let name = format!("evidence/{key}.json");
        let raw = match raw_records {
            Some(raws) => raws.iter().find(|(k, _)| k == key).unwrap().1.clone().unwrap(),
            None => canonical_json(record),
        };
        evidence_rows.push(json!({"evidence_id": record["evidence_id"], "file": name, "sha256": sha(&raw)}));
        members.push((name, raw));
    }
    for reference in &selected {
        let path = path(item(reference, "path")?)?;
        let (start, end) = (get_none(reference, "start_line")?, get_none(reference, "end_line")?);
        let ok_types = is_int(start) && is_int(end);
        let text_value = get_none(reference, "text")?;
        if !ok_types
            || int(start).unwrap() < BigInt::from(1)
            || int(end).unwrap() < int(start).unwrap()
            || !pyv_in(get_none(reference, "kind")?, &["source", "graph"])
            || !text_value.is_string()
            || BigInt::from(splitlines_keepends(text_value.as_str().unwrap()).len()) != int(end).unwrap() - int(start).unwrap() + 1
        {
            return invalid();
        }
        let evidence_id = item(reference, "evidence_id")?;
        let matching = record_map.values().find(|r| eq(&r["evidence_id"], evidence_id));
        if let Some(matching) = matching {
            if reference["kind"] == "graph" {
                let graph = graph_of(matching)?;
                let r = reference.as_object().unwrap();
                let mut bad = false;
                if r.contains_key("node_id") {
                    let mut any = false;
                    for n in graph["nodes"].as_array().unwrap() {
                        if eq(get_none(n, "node_id")?, &r["node_id"]) {
                            any = true;
                            break;
                        }
                    }
                    bad = !any;
                }
                if !bad && r.contains_key("edge_id") {
                    let mut any = false;
                    for e in graph["edges"].as_array().unwrap() {
                        if eq(get_none(e, "edge_id")?, &r["edge_id"]) {
                            any = true;
                            break;
                        }
                    }
                    bad = !any;
                }
                if bad || !(r.contains_key("node_id") || r.contains_key("edge_id")) {
                    return invalid();
                }
            }
        }
        hkey(evidence_id)?;
        if !evidence_id.as_str().is_some_and(|e| record_ids.contains(e)) || !sha_match(item(reference, "sha256")?)? {
            return invalid();
        }
        // One separately labelled excerpt per citation; never copy uncited file
        // bytes or concatenate ranges while pretending to preserve source lines.
        let name = format!("sources/{path}.L{}-{}.txt", int(start).unwrap(), int(end).unwrap());
        let raw = text_value.as_str().unwrap().as_bytes().to_vec();
        if let Some(existing) = members.iter_mut().find(|(n, _)| *n == name) {
            if existing.1 != raw {
                return invalid();
            }
            existing.1 = raw.clone();
        } else {
            members.push((name.clone(), raw.clone()));
        }
        let mut m = reference.as_object().unwrap().clone();
        m.insert("file".into(), s(&name));
        m.insert("excerpt_sha256".into(), s(&sha(&raw)));
        source_members.push(Value::Object(m));
    }
    let mut lines: Vec<String> = vec![
        earendel_i18n::pick("# Rapporto REA statico", "# Static REA report").into(),
        "".into(),
        earendel_i18n::pick(NOTICE, NOTICE_EN).into(),
        "".into(),
        format!("{} {}", earendel_i18n::pick("Domanda:", "Question:"), inert(get(metadata, "question", &s(""))?)),
        "".into(),
        earendel_i18n::pick("Analisi di sorgenti senza esecuzione del target. Le citazioni descrivono dati statici,", "Analysis of sources without running the target. The citations describe static data,").into(),
        earendel_i18n::pick("non provano salvataggio di file o funzionamento runtime.", "they do not prove that files are saved or how it works at runtime.").into(),
        "".into(),
    ];
    let model_ranges = truthy(get_none(metadata, "model_source_ranges")?);
    for (kind, title) in [
        ("observation", earendel_i18n::pick("Osservazioni statiche", "Static observations")),
        ("inference", earendel_i18n::pick("Inferenze", "Inferences")),
        ("unknown", earendel_i18n::pick("Incognite", "Unknowns")),
    ] {
        lines.push(format!("## {title}"));
        lines.push("".into());
        for row in validated["claims"].as_array().unwrap() {
            if row["type"] == kind {
                let ids: Vec<&str> = row["citation_ids"].as_array().unwrap().iter().map(|c| c.as_str().unwrap()).collect();
                lines.push(format!("- {} ({})", inert(&row["text"]), ids.join(", ")));
                for quote in row.get("source_expressions").and_then(Value::as_array).map(Vec::as_slice).unwrap_or(&[]) {
                    let label = if model_ranges {
                        earendel_i18n::pick("Estratto del sorgente materializzato da righe scelte dal modello", "Source excerpt materialised from lines the model chose")
                    } else {
                        earendel_i18n::pick("Estratto letterale del modello", "The model's literal excerpt")
                    };
                    lines.push(format!("  {label} ({}): {}", inert(&quote["citation_id"]), inert(&quote["expression"])));
                }
            }
        }
        lines.push("".into());
    }
    lines.push(earendel_i18n::pick("## Limiti", "## Limits").into());
    lines.push("".into());
    for t in validated["limitations"].as_array().unwrap() {
        lines.push(format!("- {}", inert(t)));
    }
    lines.extend(["".into(), earendel_i18n::pick("## Riferimenti", "## References").into(), "".into()]);
    for reference in &selected {
        let cid = reference["citation_id"].as_str().ok_or(Exc::Type)?;
        let sha256 = reference["sha256"].as_str().ok_or(Exc::Type)?;
        lines.push(format!(
            "- {cid}: {}; {}:{}-{}; SHA-256 {sha256}; {}.",
            inert(&reference["evidence_id"]),
            inert(&reference["path"]),
            int(&reference["start_line"]).unwrap(),
            int(&reference["end_line"]).unwrap(),
            reference["kind"].as_str().unwrap()
        ));
    }
    lines.extend([
        "".into(),
        earendel_i18n::pick("## Procedura", "## Procedure").into(),
        "".into(),
        earendel_i18n::pick(
            "Importazione controllata \u{2192} analisi REA locale \u{2192} selezione seed \u{2192} trace \u{2192} spiegazione verificata.",
            "Controlled import \u{2192} local REA analysis \u{2192} seed selection \u{2192} trace \u{2192} verified explanation.",
        )
        .into(),
        earendel_i18n::pick(
            "Prontezza, confinamento e identificativi del job sono nel manifest; questo ZIP non attesta un Save nativo.",
            "Readiness, confinement and the job's identifiers are in the manifest; this ZIP does not attest a native Save.",
        )
        .into(),
        "".into(),
    ]);
    let report = lines.join("\n").into_bytes();
    if let Some(existing) = members.iter_mut().find(|(n, _)| n == "rapporto.md") {
        existing.1 = report;
    } else {
        members.push(("rapporto.md".into(), report));
    }
    let mut sorted = members.clone();
    sorted.sort_by(|a, b| a.0.cmp(&b.0));
    let files: Vec<Value> = sorted.iter().map(|(n, raw)| json!({"path": n, "bytes": raw.len(), "sha256": sha(raw)})).collect();
    let manifest = json!({"schema": "earendel.rea.report/1", "capability": CAPABILITY,
                "metadata": metadata, "claims": validated, "citations": source_members,
                "evidence": evidence_rows, "files": files,
                "manifest_hash_policy": "manifest.json excluded to avoid self-reference; ZIP SHA-256 in external receipt"});
    let manifest_raw = canonical_json(&manifest);
    if let Some(existing) = members.iter_mut().find(|(n, _)| n == "manifest.json") {
        existing.1 = manifest_raw;
    } else {
        members.push(("manifest.json".into(), manifest_raw));
    }
    if members.iter().map(|(_, r)| r.len()).sum::<usize>() > limits.max_zip_bytes {
        return ve("analysis_resource_limit");
    }
    members.sort_by(|a, b| a.0.cmp(&b.0));
    for (name, _) in &members {
        path(&s(name))?;
    }
    let payload = zip_members(&members);
    if payload.len() > limits.max_zip_bytes {
        return ve("analysis_resource_limit");
    }
    let job_id = metadata["job_id"].as_str().unwrap();
    Ok(Export {
        sha256: sha(&payload),
        payload,
        name: format!("analisi-rea-{job_id}.zip"),
        sources: Value::Array(source_members),
        manifest,
    })
}

// ---- bridge ------------------------------------------------------------------------------------

/// Base64 (standard alphabet, padded) for bytes that cross the JSON bridge.
pub fn b64encode(data: &[u8]) -> String {
    const T: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(data.len().div_ceil(3) * 4);
    for chunk in data.chunks(3) {
        let b = [chunk[0], *chunk.get(1).unwrap_or(&0), *chunk.get(2).unwrap_or(&0)];
        let n = (b[0] as u32) << 16 | (b[1] as u32) << 8 | b[2] as u32;
        out.push(T[(n >> 18) as usize & 63] as char);
        out.push(T[(n >> 12) as usize & 63] as char);
        out.push(if chunk.len() > 1 { T[(n >> 6) as usize & 63] as char } else { '=' });
        out.push(if chunk.len() > 2 { T[n as usize & 63] as char } else { '=' });
    }
    out
}

pub fn b64decode(text: &str) -> Option<Vec<u8>> {
    let mut out = Vec::with_capacity(text.len() / 4 * 3);
    let value = |c: u8| -> Option<u32> {
        Some(match c {
            b'A'..=b'Z' => c - b'A',
            b'a'..=b'z' => c - b'a' + 26,
            b'0'..=b'9' => c - b'0' + 52,
            b'+' => 62,
            b'/' => 63,
            _ => return None,
        } as u32)
    };
    let bytes = text.as_bytes();
    if !bytes.len().is_multiple_of(4) {
        return None;
    }
    for chunk in bytes.chunks(4) {
        let pad = chunk.iter().rev().take_while(|&&c| c == b'=').count();
        let mut n = 0u32;
        for (i, &c) in chunk.iter().enumerate() {
            n = (n << 6) | if i >= 4 - pad { 0 } else { value(c)? };
        }
        out.push((n >> 16) as u8);
        if pad < 2 {
            out.push((n >> 8) as u8);
        }
        if pad < 1 {
            out.push(n as u8);
        }
    }
    Some(out)
}

/// `{"__bytes__": base64}` → bytes; anything else → `None` (not bytes).
pub fn bytes_of(v: &Value) -> Option<Vec<u8>> {
    v.as_object().filter(|o| o.len() == 1).and_then(|o| o.get("__bytes__")).and_then(Value::as_str).and_then(b64decode)
}

pub fn bytes_value(raw: &[u8]) -> Value {
    json!({"__bytes__": b64encode(raw)})
}

fn limits_of(state: &Value) -> Limits {
    let n = |k: &str, d: usize| state.get(k).and_then(Value::as_u64).map(|v| v as usize).unwrap_or(d);
    Limits {
        max_record_bytes: n("MAX_RECORD_BYTES", MAX_RECORD_BYTES),
        max_records_bytes: n("MAX_RECORDS_BYTES", MAX_RECORDS_BYTES),
        max_zip_bytes: n("MAX_ZIP_BYTES", MAX_ZIP_BYTES),
    }
}

fn wrap(result: R<Value>) -> Value {
    match result {
        Ok(v) => json!({"result": v}),
        Err(e) => e.to_value(),
    }
}

/// `read_fn` handed over as a Python handle: its answer is `{"__bytes__": …}` for bytes.
fn python_reader(handle: &Value) -> impl FnMut(&str) -> R<Read> + '_ {
    move |path: &str| {
        let object = crate::rpc::PyObject::from_value(handle).ok_or(Exc::Type)?;
        match object.invoke(vec![s(path)], Map::new()) {
            Ok(v) => Ok(bytes_of(&v).map(Read::Bytes).unwrap_or(Read::NotBytes)),
            Err(e) => Err(Exc::Raised(e.kind, e.message)),
        }
    }
}

pub fn export_value(e: Export) -> Value {
    json!({"payload": bytes_value(&e.payload), "sha256": e.sha256, "name": e.name, "sources": e.sources, "manifest": e.manifest})
}

pub fn bridge(function: &str, p: &Value, state: &Value) -> Result<Value, String> {
    let limits = limits_of(state);
    let rs = |k: &str| p.get(k).cloned().unwrap_or(Value::Null);
    Ok(match function {
        "validate_evidence" => wrap(validate_evidence(&p["record"], &limits).map(|()| Value::Null)),
        "_records" => wrap(records_list(&p["records"], &limits).map(Value::Array)),
        "_graph" => wrap(graph_of(&p["record"])),
        "_path" => wrap(path(&p["value"]).map(Value::String)),
        "_json" => json!({"result": bytes_value(&canonical_json(&p["value"]))}),
        "_inert" => json!({"result": inert(&p["value"])}),
        "seed_candidates" => wrap(seed_candidates(&p["application"], &rs("view"), &limits)),
        "seed_schema" => wrap(seed_schema(&p["candidates"])),
        "source_citations" => {
            let mut reader = python_reader(&p["read_fn"]);
            wrap(source_citations(&p["source_rows"], &mut reader, &p["evidence_records"], &limits))
        }
        "semantic_review_projection" => wrap(semantic_review_projection(&p["application"], &p["citations"], &limits)),
        "explanation_schema" => wrap(explanation_schema(&p["citations"], &rs("review_sources"))),
        "validate_explanation" => {
            let mut provenance = rs("range_provenance");
            let has = !provenance.is_null();
            match validate_explanation(&p["value"], &p["citations"], &rs("review_sources"), if has { Some(&mut provenance) } else { None }) {
                Ok(v) => json!({"result": v, "range_provenance": if has { provenance } else { Value::Null }}),
                Err(e) => e.to_value(),
            }
        }
        "explanation_review_schema" => wrap(explanation_review_schema(&p["review_name"], &p["citations"], &rs("review_sources"))),
        "validate_explanation_review" => {
            wrap(validate_explanation_review(&p["review_name"], &p["value"], &p["citations"], &rs("review_sources")))
        }
        "named_explanation_review_schema" => {
            wrap(named_explanation_review_schema(&p["review_name"], &p["citations"], &rs("review_sources")))
        }
        "validate_named_explanation_review" => {
            wrap(validate_named_explanation_review(&p["review_name"], &p["value"], &p["citations"], &rs("review_sources")))
        }
        "validate_claims" => wrap(validate_claims(&p["value"], &p["citations"])),
        "export_report" => {
            let raw: Option<Vec<(String, Option<Vec<u8>>)>> = match &p["raw_records"] {
                Value::Null => None,
                Value::Object(o) => Some(o.iter().map(|(k, v)| (k.clone(), bytes_of(v))).collect()),
                // Not a dict: Python raises invalid_evidence after the record checks.
                _ => Some(vec![("\u{0}not-a-dict".into(), None)]),
            };
            wrap(export_report(&p["metadata"], &p["records"], &p["claims"], &p["citations"], raw.as_deref(), &limits).map(export_value))
        }
        _ => return Err(format!("unknown function rea_contract.{function}")),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn splitlines_matches_python() {
        assert_eq!(splitlines_keepends("a\r\nb\rc\nd"), vec!["a\r\n", "b\r", "c\n", "d"]);
        assert_eq!(splitlines_keepends("x\u{2028}y\x0c"), vec!["x\u{2028}", "y\x0c"]);
        assert!(splitlines_keepends("").is_empty());
    }

    #[test]
    fn inert_escapes_html_then_markdown() {
        assert_eq!(inert(&s("<a href='x'>[1](y)</a> *b* #c")), "&lt;a href=&\\#x27;x&\\#x27;&gt;\\[1\\]\\(y\\)&lt;/a&gt; \\*b\\* \\#c");
        assert_eq!(inert(&json!(["a", 1.5, null])), "\\[&\\#x27;a&\\#x27;, 1\\.5, None\\]");
    }

    #[test]
    fn python_equality_and_hashing() {
        assert!(pyv::eq(&json!(1), &json!(1.0)));
        assert!(pyv::eq(&json!(true), &json!(1)));
        assert!(!pyv::eq(&json!("1"), &json!(1)));
        assert_eq!(pyv::hkey(&json!(1.0)).unwrap(), pyv::hkey(&json!(true)).unwrap());
        assert_eq!(pyv::hkey(&json!([1])), Err(Exc::Type));
    }

    #[test]
    fn loads_follows_python() {
        assert!(raw_matches(b" \n{\"a\": [1, 2.0, true]}\n\n", &json!({"a": [1, 2, 1]})).unwrap());
        assert!(!raw_matches(b"{\"a\": NaN}", &json!({"a": 1})).unwrap());
        assert!(raw_matches(b"{\"a\": NaN, \"a\": 1}", &json!({"a": 1})).unwrap());
        assert!(raw_matches(b"{\"a\": 1,}", &json!({"a": 1})).is_err());
        assert!(!raw_matches(b"\"\\ud800\"", &json!("x")).unwrap());
    }

    #[test]
    fn base64_round_trip() {
        for n in 0..20 {
            let data: Vec<u8> = (0..n).map(|i| (i * 37) as u8).collect();
            assert_eq!(b64decode(&b64encode(&data)).unwrap(), data);
        }
    }
}

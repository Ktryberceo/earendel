//! Bounded static REA jobs on the existing authenticated project lifecycle
//! (ported from the removed `scripts/rea_job.py`).
//!
//! Target bytes are data. This capability never uses DeveloperJob source writes,
//! checks, package installation, preview, target execution or an online provider.
//!
//! The job reaches everything outside itself through two traits: [`Collab`] (workspace,
//! adapter, generator, notifier, cancel event, clock and the module globals the Python job reads
//! at call time) and, for [`run_owned`], [`OwnedHost`] (developer_runtime, the chat loop and
//! the turn). The bridge implements both with Python handles; the host implements them natively.
//! The Python job awaits its collaborators on one asyncio loop; here every collaborator call
//! blocks until it completes, which keeps the same order of effects.
//!
//! Prompt texts come from `rea_job/texts.json`, generated from the Python module by
//! `tests/rust_port/rea/extract_texts.py`; the skill text is `docs/skills/rea-static/SKILL.md`.

use earendel_core::rea_contract::{self as contract, pyv, Exc, Limits, REVIEW_FIELDS};
use earendel_core::rpc::PyObject;
use pycompat::json::Dumps;
use pycompat::text;
use serde_json::{json, Map, Value};
use std::collections::HashMap;
use std::sync::{Mutex, OnceLock};

pub const AGGREGATE_EXPLANATION_MODE: &str = "aggregate-eight-reviews-v1";
pub const NAMED_EXPLANATION_MODE: &str = "named-review-wrapper-v1";
pub const EXPLANATION_REVIEW_ORDER: [&str; 8] = [
    REVIEW_FIELDS[1],
    REVIEW_FIELDS[2],
    REVIEW_FIELDS[3],
    REVIEW_FIELDS[4],
    REVIEW_FIELDS[5],
    REVIEW_FIELDS[6],
    REVIEW_FIELDS[7],
    REVIEW_FIELDS[0],
];
pub const MODEL_CALL_LIMIT: usize = 1 + EXPLANATION_REVIEW_ORDER.len();
pub const CAPABILITY: &str = "rea.static.feature";

static TEXTS: &str = include_str!("rea_job/texts.json");
/// [`TEXTS`] in the English app: the same keys, the model told in English and asked to answer in
/// English, the person's messages in English (2026-11-29).
static TEXTS_EN: &str = include_str!("rea_job/texts_en.json");
/// The common skill context of every phase (`docs/skills/rea-static/SKILL.md`).
pub static SKILL: &str = include_str!("../../../../docs/skills/rea-static/SKILL.md");
const _: () = assert!(!SKILL.is_empty() && SKILL.len() <= 16384);
/// `host_sources_sha256`: the code that runs this job (this module, the report contract) and the
/// chat plug-in that routes its requests, embedded at compile time.
static HOST_SOURCES: [(&str, &[u8]); 3] = [
    ("rea_job.rs", include_bytes!("rea_job.rs")),
    ("rea_contract.rs", include_bytes!("../../core/src/rea_contract.rs")),
    ("rea_intent.py", include_bytes!("../../../../scripts/rea_intent.py")),
];

/// `host_sources_sha256` of a job: name → sha256 of each of [`HOST_SOURCES`].
fn host_sources() -> Map<String, Value> {
    HOST_SOURCES.iter().map(|(name, raw)| (name.to_string(), s(&sha(raw)))).collect()
}

fn texts() -> &'static Value {
    static PARSED: OnceLock<Value> = OnceLock::new();
    static PARSED_EN: OnceLock<Value> = OnceLock::new();
    if earendel_i18n::english() {
        PARSED_EN.get_or_init(|| serde_json::from_str(TEXTS_EN).expect("rea_job English texts"))
    } else {
        PARSED.get_or_init(|| serde_json::from_str(TEXTS).expect("rea_job texts"))
    }
}

fn t(key: &str) -> &'static str {
    texts()[key].as_str().unwrap_or_else(|| panic!("text {key}"))
}

fn s(v: &str) -> Value {
    Value::String(v.to_string())
}

fn sha(data: &[u8]) -> String {
    text::sha256_hex(data)
}

// ---- errors ------------------------------------------------------------------------------------

/// A Python exception that came out of a collaborator, kept so it can be raised again unchanged.
#[derive(Debug, Clone, PartialEq)]
pub struct Raised {
    /// Class names, most derived first (`type(error).__mro__`).
    pub kinds: Vec<String>,
    pub message: String,
    /// `error.detail`, `error.response_value`, `error.metrics` when the object has them.
    pub attrs: Map<String, Value>,
    /// The bridge reference of the exception object (`Value::Null` natively).
    pub handle: Value,
}

/// Exceptions the job raises or lets through.
#[derive(Debug, Clone, PartialEq)]
pub enum JobErr {
    /// `ValueError(reason)` raised by host code.
    Value(String),
    /// `TimeoutError(message)` raised by host code (`'deadline'`, or empty from a timeout scope).
    Timeout(String),
    /// `asyncio.CancelledError()` raised by host code.
    Cancelled,
    /// A built-in error of malformed data: type name and message.
    Builtin(String, String),
    /// A collaborator's exception, unchanged.
    Py(Box<Raised>),
}

pub type JR<T> = Result<T, JobErr>;

/// `JobErr::Py` for a collaborator's exception.
pub fn py_raised(r: Raised) -> JobErr {
    JobErr::Py(Box::new(r))
}

impl From<Exc> for JobErr {
    fn from(e: Exc) -> Self {
        match e {
            Exc::Value(reason) => JobErr::Value(reason),
            Exc::Raised(kind, message) => JobErr::Builtin(kind, message),
            other => JobErr::Builtin(other.kind().to_string(), String::new()),
        }
    }
}

impl JobErr {
    fn kinds(&self) -> Vec<&str> {
        match self {
            JobErr::Value(_) => vec!["ValueError", "Exception"],
            JobErr::Timeout(_) => vec!["TimeoutError", "OSError", "Exception"],
            JobErr::Cancelled => vec!["CancelledError", "BaseException"],
            JobErr::Builtin(kind, _) => match kind.as_str() {
                "UnicodeError" => vec!["UnicodeError", "ValueError", "Exception"],
                "KeyError" | "IndexError" => vec![kind, "LookupError", "Exception"],
                other => vec![other, "Exception"],
            },
            JobErr::Py(r) => r.kinds.iter().map(String::as_str).collect(),
        }
    }
    pub fn is(&self, kind: &str) -> bool {
        self.kinds().contains(&kind)
    }
    /// `except (OSError, ValueError, TimeoutError)`.
    pub fn os_value_timeout(&self) -> bool {
        self.is("OSError") || self.is("ValueError") || self.is("TimeoutError")
    }
    pub fn cancelled(&self) -> bool {
        self.is("CancelledError")
    }
    /// `str(error)`.
    pub fn message(&self) -> String {
        match self {
            JobErr::Value(m) | JobErr::Timeout(m) => m.clone(),
            JobErr::Cancelled => String::new(),
            JobErr::Builtin(_, m) => m.clone(),
            JobErr::Py(r) => r.message.clone(),
        }
    }
    fn attr(&self, name: &str) -> Option<&Value> {
        match self {
            JobErr::Py(r) => r.attrs.get(name),
            _ => None,
        }
    }
    /// `{"raise": [kind, message]}` or, for a collaborator's exception, `{"raise_ref": handle}`.
    pub fn to_value(&self) -> Value {
        match self {
            JobErr::Py(r) if !r.handle.is_null() => json!({"raise_ref": r.handle, "raise": [r.kinds.first(), r.message]}),
            other => json!({"raise": [other.kinds()[0], other.message()]}),
        }
    }
}

fn ve<T>(reason: &str) -> JR<T> {
    Err(JobErr::Value(reason.to_string()))
}

fn type_error<T>() -> JR<T> {
    Err(JobErr::Builtin("TypeError".into(), String::new()))
}

// ---- texts and pure functions --------------------------------------------------------------------

pub fn criteria(name: &str) -> Option<&'static str> {
    texts()["criteria"][name].as_str()
}

fn review_name(name: &Value) -> JR<&str> {
    pyv::hkey(name).map_err(JobErr::from)?;
    match name.as_str() {
        Some(n) if criteria(n).is_some() => Ok(n),
        _ => ve("invalid_evidence"),
    }
}

pub fn explanation_review_instructions(name: &Value) -> JR<String> {
    let name = review_name(name)?;
    Ok(texts()["review_instructions"][name].as_str().unwrap().to_string())
}

pub fn explanation_review_user_content(name: &Value, formatted: &Value) -> JR<String> {
    let (Some(n), Some(f)) = (name.as_str(), formatted.as_str()) else { return ve("invalid_evidence") };
    if criteria(n).is_none() {
        return ve("invalid_evidence");
    }
    let parts = &texts()["review_user"][n];
    Ok(format!("{}{}{}", parts["prefix"].as_str().unwrap(), f, parts["suffix"].as_str().unwrap()))
}

pub fn aggregate_explanation_schema(citations: &Value, review_sources: &Value) -> JR<Value> {
    let mut schema = contract::explanation_schema(citations, review_sources)?;
    let names: Vec<&str> = EXPLANATION_REVIEW_ORDER.iter().copied().chain(["claims", "limitations"]).collect();
    let mut properties = Map::new();
    for name in &names {
        properties.insert(name.to_string(), schema["properties"][*name].clone());
    }
    schema["properties"] = Value::Object(properties);
    schema["required"] = json!(names);
    Ok(schema)
}

pub fn aggregate_explanation_instructions() -> String {
    t("aggregate_instructions").to_string()
}

pub fn aggregate_explanation_user_content(formatted: &Value) -> JR<String> {
    let Some(f) = formatted.as_str() else { return ve("invalid_evidence") };
    let parts = &texts()["aggregate_user"];
    Ok(format!("{}{}{}", parts["prefix"].as_str().unwrap(), f, parts["suffix"].as_str().unwrap()))
}

pub fn error_text(reason: &Value) -> JR<String> {
    pyv::hkey(reason).map_err(JobErr::from)?;
    Ok(reason
        .as_str()
        .and_then(|r| texts()["errors"][r].as_str())
        .unwrap_or_else(|| t("error_default"))
        .to_string())
}

/// `json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)`.
pub fn canonical(value: &Value) -> String {
    Dumps::new().ascii(false).sorted(true).compact().no_nan().dumps(value)
}

/// The same without sort_keys: binds insertion order.
fn insertion(value: &Value) -> String {
    Dumps::new().ascii(false).compact().no_nan().dumps(value)
}

pub fn skill_instructions() -> (String, String) {
    (SKILL.to_string(), sha(SKILL.as_bytes()))
}

/// `model_identity(model)`: the model's digest from the local engine's `/api/tags`.
pub fn model_identity(model: &Value) -> JR<Value> {
    model_identity_at(&format!("127.0.0.1:{}", earendel_address::port()), model)
}

/// `model_identity` against the engine at `address`.
pub fn model_identity_at(address: &str, model: &Value) -> JR<Value> {
    let missing = || JobErr::Value("model_prerequisite_missing".into());
    let tags = http_get_json(address, "/api/tags", std::time::Duration::from_secs(3)).map_err(|_| missing())?;
    let row = tags["models"].as_array().and_then(|rows| rows.iter().find(|r| pyv::eq(pyv::get_none(r, "name").unwrap_or(&Value::Null), model))).ok_or_else(missing)?;
    let digest = row.get("digest").and_then(Value::as_str).filter(|d| d.len() == 64 && d.bytes().all(|b| b"0123456789abcdef".contains(&b))).ok_or_else(missing)?;
    Ok(json!({"id": model, "digest": digest}))
}

fn http_get_json(address: &str, path: &str, timeout: std::time::Duration) -> std::io::Result<Value> {
    use std::io::{Read, Write};
    let mut stream = std::net::TcpStream::connect_timeout(&address.parse().map_err(std::io::Error::other)?, timeout)?;
    stream.set_read_timeout(Some(timeout))?;
    stream.set_write_timeout(Some(timeout))?;
    // urllib's request head (urlopen without data or headers).
    let head = format!("GET {path} HTTP/1.1\r\nAccept-Encoding: identity\r\nHost: {address}\r\nUser-Agent: {}\r\nConnection: close\r\n\r\n", crate::ollama::URLLIB_AGENT);
    stream.write_all(head.as_bytes())?;
    let mut raw = Vec::new();
    stream.take(1024 * 1024 + 65536).read_to_end(&mut raw)?;
    let split = raw.windows(4).position(|w| w == b"\r\n\r\n").ok_or_else(|| std::io::Error::other("head"))?;
    let head = String::from_utf8_lossy(&raw[..split]).to_string();
    if !head.starts_with("HTTP/1.1 200") && !head.starts_with("HTTP/1.0 200") {
        return Err(std::io::Error::other("status"));
    }
    let body = &raw[split + 4..];
    serde_json::from_slice(&body[..body.len().min(1024 * 1024)]).map_err(std::io::Error::other)
}

// -- Python sets of hashable JSON values ---------------------------------------------------------

#[derive(Clone, Default)]
struct PySet {
    items: Vec<(String, Value)>,
}

impl PySet {
    fn insert(&mut self, v: &Value) -> JR<()> {
        let key = pyv::hkey(v)?;
        if !self.items.iter().any(|(k, _)| *k == key) {
            self.items.push((key, v.clone()));
        }
        Ok(())
    }
    fn contains(&self, v: &Value) -> JR<bool> {
        let key = pyv::hkey(v)?;
        Ok(self.items.iter().any(|(k, _)| *k == key))
    }
    fn len(&self) -> usize {
        self.items.len()
    }
    fn union(&mut self, other: &PySet) {
        for (k, v) in &other.items {
            if !self.items.iter().any(|(q, _)| q == k) {
                self.items.push((k.clone(), v.clone()));
            }
        }
    }
    fn intersects(&self, other: &PySet) -> bool {
        self.items.iter().any(|(k, _)| other.items.iter().any(|(q, _)| q == k))
    }
    fn minus(&self, other: &PySet) -> PySet {
        PySet { items: self.items.iter().filter(|(k, _)| !other.items.iter().any(|(q, _)| q == k)).cloned().collect() }
    }
    /// `sorted(set)`: str values by code point, numbers numerically; mixed types: TypeError.
    fn sorted(&self) -> JR<Vec<Value>> {
        let mut values: Vec<Value> = self.items.iter().map(|(_, v)| v.clone()).collect();
        if values.iter().all(Value::is_string) {
            values.sort_by(|a, b| a.as_str().unwrap().cmp(b.as_str().unwrap()));
            return Ok(values);
        }
        if values.iter().all(|v| v.is_number() || v.is_boolean()) {
            let f = |v: &Value| v.as_f64().or_else(|| v.as_bool().map(|b| b as u8 as f64)).unwrap_or(0.0);
            values.sort_by(|a, b| f(a).partial_cmp(&f(b)).unwrap_or(std::cmp::Ordering::Equal));
            return Ok(values);
        }
        type_error()
    }
}

/// `(value or {})`.
fn or_empty(v: &Value) -> Value {
    if pyv::truthy(v) {
        v.clone()
    } else {
        json!({})
    }
}

fn get<'a>(v: &'a Value, key: &str) -> JR<&'a Value> {
    Ok(pyv::get_none(v, key)?)
}

fn get_or<'a>(v: &'a Value, key: &str, default: &'a Value) -> JR<&'a Value> {
    Ok(pyv::get(v, key, default)?)
}

fn item<'a>(v: &'a Value, key: &str) -> JR<&'a Value> {
    Ok(pyv::item(v, key)?)
}

fn iter(v: &Value) -> JR<Vec<Value>> {
    Ok(pyv::iter(v)?)
}

/// Select source support by engine topology, never source names or callees.
///
/// Inventory containment must not turn a seed traversal into every artifact.
/// Real entrypoints remain contextual roots even when REA cannot connect their
/// UI/bridge to the seed. Sparse metadata falls back explicitly to inventory.
pub fn explanation_source_selection(trace: &Value, citations: &Value, application: &Value) -> JR<Value> {
    let empty_list = json!([]);
    let result = or_empty(get(&or_empty(trace), "normalized_result")?);
    let app_graph = get(&or_empty(get(&or_empty(application), "normalized_result")?), "graph")?.clone();
    let graph = if pyv::truthy(&app_graph) {
        app_graph
    } else {
        or_empty(get(&result, "graph")?)
    };
    let mut nodes: Vec<(String, Value, Value)> = Vec::new();
    for node in iter(get_or(&graph, "nodes", &empty_list)?)? {
        let id = item(&node, "node_id")?.clone();
        let key = pyv::hkey(&id)?;
        if let Some(slot) = nodes.iter_mut().find(|(k, _, _)| *k == key) {
            slot.2 = node;
        } else {
            nodes.push((key, id, node));
        }
    }
    let node_index = |v: &Value| -> JR<Option<usize>> {
        let key = pyv::hkey(v)?;
        Ok(nodes.iter().position(|(k, _, _)| *k == key))
    };
    let mut sources = Vec::new();
    for reference in iter(citations)? {
        if get(&reference, "kind")? == "source" {
            sources.push(reference);
        }
    }
    let mut authorized = PySet::default();
    for reference in &sources {
        authorized.insert(item(reference, "path")?)?;
    }
    let mut paths: Vec<PySet> = Vec::new();
    let empty = json!({});
    for (_, _, node) in &nodes {
        let mut found = PySet::default();
        for observation in iter(get_or(node, "observations", &empty_list)?)? {
            let location = or_empty(get(&or_empty(get(&observation, "evidence")?), "location")?);
            let value = if pyv::truthy(get(&location, "available")?) { or_empty(get(&location, "value")?) } else { empty.clone() };
            let properties = or_empty(get(&observation, "properties")?);
            for path in [get(&value, "source")?, get(&value, "path")?, get(&properties, "resolved_path")?, get(&properties, "path")?] {
                if path.is_string() && authorized.contains(path)? {
                    found.insert(path)?;
                }
            }
        }
        paths.push(found);
    }
    let mut seeds: Vec<usize> = Vec::new();
    for row in iter(get_or(&result, "seed_matches", &empty_list)?)? {
        if row.is_object() && get(&row, "node_id")?.is_string() {
            if let Some(i) = node_index(&row["node_id"])? {
                if !seeds.contains(&i) {
                    seeds.push(i);
                }
            }
        }
    }
    let mut entrypoints = Vec::new();
    for (i, (_, _, node)) in nodes.iter().enumerate() {
        let kind = get(node, "kind")?;
        if kind.as_str().is_some_and(|k| ["electron-main", "electron-renderer", "preload-entrypoint", "browser-window"].contains(&k)) {
            entrypoints.push(i);
        }
    }
    let uses = ["handles", "invokes", "calls", "exposes", "maps_to", "loads"];
    let mut adjacency: Vec<Vec<usize>> = vec![Vec::new(); nodes.len()];
    for edge in iter(get_or(&graph, "edges", &empty_list)?)? {
        let (source, target) = (get(&edge, "source_node_id")?, get(&edge, "target_node_id")?);
        let (Some(a), Some(b)) = (node_index(source)?, node_index(target)?) else { return ve("invalid_evidence") };
        let relation = get(&edge, "relation")?;
        pyv::hkey(relation)?;
        let used = relation.as_str().is_some_and(|r| uses.contains(&r));
        let bidirectional = used || (relation == "contains" && paths[a].intersects(&paths[b]));
        if (bidirectional || relation == "imports") && !adjacency[a].contains(&b) {
            adjacency[a].push(b);
        }
        if bidirectional && !adjacency[b].contains(&a) {
            adjacency[b].push(a);
        }
    }
    let closure = |roots: &[usize]| -> Vec<usize> {
        let mut selected: Vec<usize> = roots.to_vec();
        let mut pending: Vec<usize> = roots.to_vec();
        while let Some(n) = pending.pop() {
            for &target in &adjacency[n] {
                if !selected.contains(&target) {
                    selected.push(target);
                    pending.push(target);
                }
            }
        }
        selected
    };
    let union = |set: &[usize]| {
        let mut out = PySet::default();
        for &n in set {
            out.union(&paths[n]);
        }
        out
    };
    let feature_nodes = closure(&seeds);
    let feature_paths = union(&feature_nodes);
    let roots: Vec<usize> = seeds.iter().chain(entrypoints.iter().filter(|e| !seeds.contains(e))).copied().collect();
    let mut selected_nodes = closure(&roots);
    let mut selected_paths = union(&selected_nodes);
    let fallback = if seeds.is_empty() {
        Some("missing_seed_node_metadata")
    } else if feature_paths.len() == 0 {
        Some("seed_component_has_no_authorized_source")
    } else if entrypoints.is_empty() {
        Some("missing_entrypoint_context_metadata")
    } else {
        None
    };
    if fallback.is_some() {
        selected_paths = authorized.clone();
        selected_nodes = (0..nodes.len()).collect();
    }
    let mut ids = Vec::new();
    for reference in &sources {
        if selected_paths.contains(&reference["path"])? {
            ids.push(item(reference, "citation_id")?.clone());
        }
    }
    let mut node_set = PySet::default();
    for &n in &selected_nodes {
        node_set.insert(&nodes[n].1)?;
    }
    Ok(json!({"citation_ids": ids,
            "node_ids": node_set.sorted()?, "coverage": {
                "method": "REA topology and entrypoint context; not source-text matching",
                "fallback": fallback, "selected_paths": selected_paths.sorted()?,
                "omitted_paths": authorized.minus(&selected_paths).sorted()?,
                "seed_component_paths": feature_paths.sorted()?,
                "entrypoint_context_paths": if fallback.is_none() { selected_paths.minus(&feature_paths).sorted()? } else { vec![] },
                "seed_nodes": seeds.len(), "entrypoint_context_nodes": entrypoints.len(),
                "selected_nodes": selected_nodes.len(), "inventory_nodes": nodes.len(),
                "scope": "Full application/trace summaries include unselected inventory components. Entrypoint context does not prove a connection to the feature. Selection is source support, not complete feature reachability or runtime proof."}}))
}

/// Bind bootstrap reviews to verified resolved main-role paths, not labels.
pub fn explanation_review_sources(application: &Value, citations: &Value) -> JR<(Value, Value)> {
    let empty_list = json!([]);
    let mut by_path = PySet::default();
    for reference in iter(citations)? {
        if get(&reference, "kind")? == "source" {
            by_path.insert(item(&reference, "path")?)?;
            item(&reference, "citation_id")?;
        }
    }
    let graph = or_empty(get(&or_empty(get(&or_empty(application), "normalized_result")?), "graph")?);
    let mut paths = PySet::default();
    for node in iter(get_or(&graph, "nodes", &empty_list)?)? {
        if get(&node, "kind")? != "electron-main" {
            continue;
        }
        for observation in iter(get_or(&node, "observations", &empty_list)?)? {
            let properties = or_empty(get(&observation, "properties")?);
            let path = get(&properties, "resolved_path")?;
            if get(&properties, "resolution_status")? == "resolved" && path.is_string() && by_path.contains(path)? {
                paths.insert(path)?;
            }
        }
    }
    let mut ids = Vec::new();
    for reference in iter(citations)? {
        if paths.contains(get(&reference, "path")?)? {
            ids.push(item(&reference, "citation_id")?.clone());
        }
    }
    let mut bindings = Map::new();
    if !ids.is_empty() {
        for key in contract::MAIN_REVIEWS {
            bindings.insert(key.into(), json!(ids));
        }
    }
    let descriptor = json!({"resolved_main_paths": paths.sorted()?, "primary_source_ids": ids,
        "fallback": if ids.is_empty() { s("no_verified_resolved_main_role; primary may use any selected source") } else { Value::Null },
        "scope": "Role-to-source binding only; neither feature connection, absence nor runtime behavior inferred."});
    Ok((Value::Object(bindings), descriptor))
}

/// Associate renderer-loaded script bytes with caller reviews, not features.
pub fn explanation_caller_sources(application: &Value, citations: &Value) -> JR<(Value, Value)> {
    let empty_list = json!([]);
    let mut sources: Vec<(String, Value)> = Vec::new();
    for reference in iter(citations)? {
        if get(&reference, "kind")? == "source" {
            let key = pyv::hkey(item(&reference, "path")?)?;
            if let Some(slot) = sources.iter_mut().find(|(k, _)| *k == key) {
                slot.1 = reference;
            } else {
                sources.push((key, reference));
            }
        }
    }
    let source = |path: &Value| -> JR<Option<Value>> {
        let key = pyv::hkey(path)?;
        Ok(sources.iter().find(|(k, _)| *k == key).map(|(_, v)| v.clone()))
    };
    let graph = or_empty(get(&or_empty(get(&or_empty(application), "normalized_result")?), "graph")?);
    let mut nodes: Vec<(String, Value)> = Vec::new();
    for node in iter(get_or(&graph, "nodes", &empty_list)?)? {
        if node.is_object() {
            let key = pyv::hkey(get(&node, "node_id")?)?;
            if let Some(slot) = nodes.iter_mut().find(|(k, _)| *k == key) {
                slot.1 = node;
            } else {
                nodes.push((key, node));
            }
        }
    }
    let mut roles = PySet::default();
    let mut role_paths = PySet::default();
    for (_, node) in &nodes {
        if get(node, "kind")? != "electron-renderer" {
            continue;
        }
        for observation in iter(get_or(node, "observations", &empty_list)?)? {
            let properties = or_empty(get(&observation, "properties")?);
            let path = get(&properties, "resolved_path")?;
            if get(&properties, "resolution_status")? == "resolved" && path.is_string() && source(path)?.is_some() {
                roles.insert(get(node, "node_id")?)?;
                role_paths.insert(path)?;
            }
        }
    }
    let mut eligible = PySet::default();
    let mut resolved_loads = 0;
    for edge in iter(get_or(&graph, "edges", &empty_list)?)? {
        let properties = or_empty(get(&edge, "properties")?);
        let path = get(&properties, "resolved_path")?;
        if !roles.contains(get(&edge, "source_node_id")?)?
            || get(&edge, "relation")? != "loads"
            || get(&properties, "resolution_status")? != "resolved"
            || !path.is_string()
        {
            continue;
        }
        resolved_loads += 1;
        let target_id = get(&edge, "target_node_id")?;
        let key = pyv::hkey(target_id)?;
        let target = or_empty(&nodes.iter().find(|(k, _)| *k == key).map(|(_, v)| v.clone()).unwrap_or(Value::Null));
        let reference = source(path)?;
        let Some(reference) = reference.filter(|_| get(&target, "kind").map(|k| k == "javascript-asset").unwrap_or(false)) else {
            if get(&target, "kind")? != "javascript-asset" {
                continue;
            }
            continue;
        };
        let Some(text_value) = get(&reference, "text")?.as_str() else { continue };
        let raw = text_value.as_bytes();
        let digest = sha(raw);
        if get(&reference, "sha256")? != digest.as_str() || get(&or_empty(get(&target, "identity")?), "sha256")? != digest.as_str() {
            continue;
        }
        for observation in iter(get_or(&target, "observations", &empty_list)?)? {
            let asset = or_empty(get(&observation, "properties")?);
            let evidence = or_empty(get(&observation, "evidence")?);
            let artifact = or_empty(get(&evidence, "artifact")?);
            let bytes = get(&asset, "bytes")?;
            if pyv::eq(get(&asset, "path")?, path)
                && get(&asset, "file_kind")? == "javascript"
                && pyv::is_int(bytes)
                && pyv::int(bytes) == Some(raw.len().into())
                && get(&evidence, "state")? == "observed"
                && get(&artifact, "available")? == &Value::Bool(true)
                && get(&artifact, "sha256")? == digest.as_str()
            {
                eligible.insert(path)?;
            }
        }
    }
    let fallback = if roles.len() == 0 {
        Some("no_resolved_renderer_role")
    } else if resolved_loads == 0 {
        Some("no_resolved_renderer_script_load")
    } else if eligible.len() == 0 {
        Some("no_verified_renderer_script_source")
    } else {
        None
    };
    let mut ids = Vec::new();
    for reference in iter(citations)? {
        if get(&reference, "kind")? == "source" && (fallback.is_some() || eligible.contains(item(&reference, "path")?)?) {
            ids.push(item(&reference, "citation_id")?.clone());
        }
    }
    let mut bindings = Map::new();
    if !ids.is_empty() {
        for name in contract::CALLER_REVIEWS {
            bindings.insert(name.into(), json!(ids));
        }
    }
    Ok((Value::Object(bindings), json!({"resolved_renderer_role_paths": role_paths.sorted()?,
        "eligible_script_paths": eligible.sorted()?, "primary_source_ids": ids,
        "resolved_loads": resolved_loads, "fallback": fallback,
        "scope": "Static role/load association only, not feature reachability, runtime execution or a semantic verdict. Without a verified script association, every authorized source remains available."})))
}

fn optional_object(parent: &Value, key: &str) -> JR<Value> {
    match parent.as_object().and_then(|o| o.get(key)) {
        None => {
            if parent.is_object() {
                Ok(json!({}))
            } else {
                // `key in parent` on a non-dict: lists/str compare by equality, never a dict.
                Ok(json!({}))
            }
        }
        Some(v) if v.is_object() => Ok(v.clone()),
        Some(_) => ve("invalid_evidence"),
    }
}

/// Bind source identity, not effects, from a selected seed's handles edges.
///
/// Older evidence without trace identity metadata remains explicitly unbound.
/// Supplied but inconsistent identities/ranges fail closed, never become absence.
pub fn explanation_disk_sources(application: &Value, trace: &Value, citations: &Value) -> JR<(Value, Value)> {
    let mut descriptor = json!({
        "status": "unknown_binding",
        "method": "selected seed handles to observed handler source; verified hash/range",
        "primary_source_ids": [], "proofs": [],
        "fallback": "no_proven_selected_seed_handler; no source-role restriction",
        "scope": "Only static handler source identity. No complete callee closure, absence of writes or runtime execution inferred. Imports are not calls; unknown binding is not absence."});
    if application.is_null() || trace.is_null() {
        return Ok((json!({}), descriptor));
    }
    if !application.is_object() || !trace.is_object() || !citations.is_array() {
        return ve("invalid_evidence");
    }
    let app = optional_object(application, "normalized_result")?;
    let result = optional_object(trace, "normalized_result")?;
    let graph = optional_object(&app, "graph")?;
    for key in ["nodes", "edges"] {
        if graph.get(key).is_some_and(|v| !v.is_array()) {
            return ve("invalid_evidence");
        }
    }
    let empty_list = json!([]);
    let mut nodes: Vec<(String, Value)> = Vec::new();
    for row in graph.get("nodes").unwrap_or(&empty_list).as_array().unwrap() {
        match row.get("node_id").and_then(Value::as_str) {
            Some(id) if row.is_object() && !id.is_empty() && !nodes.iter().any(|(k, _)| k == id) => nodes.push((id.into(), row.clone())),
            _ => return ve("invalid_evidence"),
        }
    }
    let node = |id: &str| nodes.iter().find(|(k, _)| k == id).map(|(_, v)| v);
    let mut edge_ids: Vec<String> = Vec::new();
    let edges = graph.get("edges").unwrap_or(&empty_list).as_array().unwrap().clone();
    for edge in &edges {
        let ok = edge.is_object()
            && edge.get("edge_id").and_then(Value::as_str).is_some_and(|id| !id.is_empty() && !edge_ids.iter().any(|e| e == id))
            && edge.get("source_node_id").and_then(Value::as_str).is_some_and(|id| node(id).is_some())
            && edge.get("target_node_id").and_then(Value::as_str).is_some_and(|id| node(id).is_some());
        if !ok {
            return ve("invalid_evidence");
        }
        edge_ids.push(edge["edge_id"].as_str().unwrap().into());
    }
    let mut sources: Vec<(String, Value)> = Vec::new();
    let mut source_ids: Vec<String> = Vec::new();
    for row in citations.as_array().unwrap() {
        if !row.is_object() {
            return ve("invalid_evidence");
        }
        if get(row, "kind")? != "source" {
            continue;
        }
        let (path, cid) = (get(row, "path")?, get(row, "citation_id")?);
        match (path.as_str(), cid.as_str()) {
            (Some(p), Some(c)) if !p.is_empty() && !c.is_empty() && !sources.iter().any(|(k, _)| k == p) && !source_ids.iter().any(|k| k == c) => {
                sources.push((p.into(), row.clone()));
                source_ids.push(c.into());
            }
            _ => return ve("invalid_evidence"),
        }
    }
    let identity_keys = ["source_evidence_id", "source_graph_id"];
    let r = result.as_object().unwrap();
    if !identity_keys.iter().any(|k| r.contains_key(*k)) {
        return Ok((json!({}), descriptor));
    }
    let id_ok = |k: &str| r.get(k).and_then(Value::as_str).is_some_and(|v| !v.is_empty());
    if !identity_keys.iter().all(|k| r.contains_key(*k))
        || !id_ok("source_evidence_id")
        || !id_ok("source_graph_id")
        || !pyv::eq(&r["source_evidence_id"], get(application, "evidence_id")?)
        || !pyv::eq(&r["source_graph_id"], get(&graph, "graph_id")?)
    {
        return ve("invalid_evidence");
    }
    let Some(matches) = r.get("seed_matches") else { return Ok((json!({}), descriptor)) };
    let Some(matches) = matches.as_array() else { return ve("invalid_evidence") };
    let mut seeds: Vec<String> = Vec::new();
    for row in matches {
        let ok = row.is_object()
            && row.get("node_id").and_then(Value::as_str).is_some_and(|id| node(id).is_some() && !seeds.iter().any(|s| s == id))
            && (!row.as_object().unwrap().contains_key("kind")
                || pyv::eq(&row["kind"], node(row["node_id"].as_str().unwrap()).unwrap().get("kind").unwrap_or(&Value::Null)));
        if !ok {
            return ve("invalid_evidence");
        }
        seeds.push(row["node_id"].as_str().unwrap().into());
    }
    let source_of = |path: &str| sources.iter().find(|(k, _)| k == path).map(|(_, v)| v.clone());

    type Bound = Option<(Value, [(i64, i64); 2])>;
    let location = |evidence: &Value| -> JR<Bound> {
        if !evidence.as_object().is_some_and(|o| o.contains_key("location")) {
            return Ok(None);
        }
        let supplied = optional_object(evidence, "location")?;
        let Some(available) = supplied.get("available").and_then(Value::as_bool) else { return ve("invalid_evidence") };
        let value = supplied.get("value").cloned().unwrap_or(Value::Null);
        if !available {
            if !value.is_null() {
                return ve("invalid_evidence");
            }
            return Ok(None);
        }
        if !value.is_object() || value.get("kind").map(|k| k == "source-range") != Some(true) {
            return ve("invalid_evidence");
        }
        let Some(source) = value.get("source").and_then(Value::as_str).and_then(source_of) else { return ve("invalid_evidence") };
        if !evidence.as_object().unwrap().contains_key("artifact") {
            return Ok(None);
        }
        let artifact = optional_object(evidence, "artifact")?;
        let Some(available) = artifact.get("available").and_then(Value::as_bool) else { return ve("invalid_evidence") };
        if !available {
            return Ok(None);
        }
        let Some(text_value) = source.get("text").and_then(Value::as_str) else { return ve("invalid_evidence") };
        let digest = sha(text_value.as_bytes());
        if !pyv::eq(artifact.get("sha256").unwrap_or(&Value::Null), &s(&digest)) || !pyv::eq(source.get("sha256").unwrap_or(&Value::Null), &s(&digest)) {
            return ve("invalid_evidence");
        }
        let lines = contract::splitlines_keepends(text_value);
        let (first, last) = (source.get("start_line").unwrap_or(&Value::Null), source.get("end_line").unwrap_or(&Value::Null));
        if !pyv::is_int(first) || !pyv::is_int(last) {
            return ve("invalid_evidence");
        }
        let (first, last) = (pyv::int(first).unwrap(), pyv::int(last).unwrap());
        if first < 1.into() || last != &first + lines.len() as i64 - 1 {
            return ve("invalid_evidence");
        }
        let mut positions = [(0i64, 0i64); 2];
        for (i, key) in ["start", "end"].iter().enumerate() {
            let point = value.get(*key).unwrap_or(&Value::Null);
            if !point.is_object() {
                return ve("invalid_evidence");
            }
            let (line, column) = (point.get("line").unwrap_or(&Value::Null), point.get("column").unwrap_or(&Value::Null));
            if !pyv::is_int(line) || !pyv::is_int(column) {
                return ve("invalid_evidence");
            }
            let (l, c) = (pyv::int(line).unwrap(), pyv::int(column).unwrap());
            if !(first <= l && l <= last) {
                return ve("invalid_evidence");
            }
            let mut content = lines[pyv::small(&(&l - &first)) as usize];
            for ending in ["\r\n", "\n", "\r", "\u{2028}", "\u{2029}"] {
                if let Some(stripped) = content.strip_suffix(ending) {
                    content = stripped;
                    break;
                }
            }
            let mut boundaries = vec![0i64];
            let mut offset = 0i64;
            for character in content.chars() {
                offset += if (character as u32) > 0xffff { 2 } else { 1 };
                boundaries.push(offset);
            }
            let c = pyv::small(&c);
            if !boundaries.contains(&c) || c == i64::MAX || c == i64::MIN {
                return ve("invalid_evidence");
            }
            positions[i] = (pyv::small(&l), c);
        }
        if positions[0] > positions[1] {
            return ve("invalid_evidence");
        }
        Ok(Some((source, positions)))
    };
    let state = |evidence: &Value| -> JR<Value> {
        let st = evidence.get("state").cloned().unwrap_or(Value::Null);
        if !(st.is_null() || ["observed", "inferred", "unknown"].iter().any(|k| st == *k)) {
            return ve("invalid_evidence");
        }
        Ok(st)
    };
    let mut proofs = Vec::new();
    let mut paths: Vec<String> = Vec::new();
    for edge in &edges {
        if edge.get("relation").map(|r| r == "handles") != Some(true) || !seeds.iter().any(|s| edge["target_node_id"] == s.as_str()) {
            continue;
        }
        let handler = node(edge["source_node_id"].as_str().unwrap()).unwrap().clone();
        if handler.get("kind").map(|k| k == "ipc-handler") != Some(true) {
            continue;
        }
        let relation = optional_object(edge, "evidence")?;
        let relation_state = state(&relation)?;
        if !(relation_state == "observed" || relation_state == "inferred") {
            continue;
        }
        let Some((edge_ref, edge_extent)) = location(&relation)? else { continue };
        let observations = handler.get("observations").cloned().unwrap_or(json!([]));
        let Some(observations) = observations.as_array() else { return ve("invalid_evidence") };
        for observation in observations {
            if !observation.is_object() {
                return ve("invalid_evidence");
            }
            let evidence = optional_object(observation, "evidence")?;
            if state(&evidence)? != "observed" {
                continue;
            }
            let Some((reference, extent)) = location(&evidence)? else { continue };
            if reference["path"] != edge_ref["path"] || extent[0] < edge_extent[0] || extent[1] > edge_extent[1] {
                return ve("invalid_evidence");
            }
            let path = reference["path"].as_str().unwrap().to_string();
            if !paths.contains(&path) {
                paths.push(path.clone());
            }
            proofs.push(json!({"citation_id": reference["citation_id"], "path": path,
                "sha256": reference["sha256"], "handler_node_id": handler["node_id"],
                "edge_id": edge["edge_id"], "handler_location": evidence["location"]["value"],
                "handler_state": evidence["state"], "relation_state": relation["state"],
                "relation_authority": relation.get("authority").cloned().unwrap_or(Value::Null),
                "relation_limitations": relation.get("limitations").cloned().unwrap_or(json!([]))}));
        }
    }
    let ids: Vec<Value> = citations
        .as_array()
        .unwrap()
        .iter()
        .filter(|row| row.get("kind").map(|k| k == "source") == Some(true) && row["path"].as_str().is_some_and(|p| paths.iter().any(|q| q == p)))
        .map(|row| row["citation_id"].clone())
        .collect();
    if !ids.is_empty() {
        descriptor["status"] = s("bound_source_identity");
        descriptor["primary_source_ids"] = json!(ids);
        descriptor["proofs"] = json!(proofs);
        descriptor["fallback"] = Value::Null;
    }
    // Return independent JSON data; never expose aliases into the original Evidence.
    let bindings = if ids.is_empty() { json!({}) } else { json!({"disk_write_operations_review": ids}) };
    Ok((bindings, descriptor))
}

/// Lossless references plus a bounded model view, never the raw graph frame.
///
/// Evidence is exported separately byte for byte. The host supplies source text
/// once, avoiding repeated whole-file payloads across graph node/edge citations.
pub fn explanation_context(trace: &Value, citations: &Value, selection: &Value, review_binding: &Value, caller_binding: &Value) -> JR<Value> {
    let result = or_empty(get(trace, "normalized_result")?);
    let mut out = Map::new();
    if !caller_binding.is_null() {
        out.insert("caller_source_binding".into(), caller_binding.clone());
    }
    out.insert("projection".into(), json!({
        "omitted_fields": ["entrypoint_roles", "edges", "edge_columns", "application_overview",
                           "view_coverage", "trace.summary", "trace.coverage", "trace.limitations",
                           "semantic_operations"],
        "scope": "Role/graph details and global application/view/trace overview omitted only from this model view; complete original Evidence remains in the report/audit. Omission establishes neither absence, completeness nor runtime behavior. Full selected source bytes and source bindings remain unchanged. Semantic operations, contexts, coverage, limitations and unknowns are omitted together from model input and retained intact in report/audit; omission is not absence."}));
    out.insert(
        "source_selection".into(),
        if selection.is_null() {
            json!({"fallback": "selection_not_calculated_for_standalone_projection",
                   "scope": "Caller-provided references; no feature-path coverage inferred. Application and trace summaries concern their full inventory."})
        } else {
            item(selection, "coverage")?.clone()
        },
    );
    out.insert(
        "review_source_binding".into(),
        if review_binding.is_null() { json!({"fallback": "role binding not calculated; no primary source role inferred"}) } else { review_binding.clone() },
    );
    out.insert("trace".into(), json!({"seed": get(&result, "seed")?}));
    // Each full source is its own readable reference; no duplicate ID/path
    // table competes with source bytes for the unchanged context budget.
    let mut sources = Vec::new();
    for c in iter(citations)? {
        if get(&c, "kind")? != "source" {
            continue;
        }
        let start = get_or(&c, "start_line", &json!(1))?.clone();
        let text_value = item(&c, "text")?.as_str().ok_or(JobErr::Builtin("AttributeError".into(), String::new()))?.to_string();
        let start = pyv::int(&start).ok_or(JobErr::Builtin("TypeError".into(), String::new()))?;
        let lines: Vec<Value> = contract::splitlines_keepends(&text_value)
            .into_iter()
            .enumerate()
            .map(|(i, line)| json!([pyv::int_value(&(&start + i as i64)), line]))
            .collect();
        sources.push(json!({"citation_id": item(&c, "citation_id")?, "path": item(&c, "path")?, "lines": lines}));
    }
    out.insert("sources".into(), Value::Array(sources));
    Ok(Value::Object(out))
}

/// Present projected metadata before complete source bytes and host footer.
///
/// Number prefixes frame every raw line reversibly, including CRLF or an
/// unterminated final line. Fences are longer than target backtick
/// runs; target paths remain JSON strings. This is presentation, not a semantic
/// filter or a replacement for the original byteexact Evidence export.
pub fn explanation_user_content(data: &Value, include_question: bool) -> JR<String> {
    let view = item(data, "evidence_view")?;
    let sources = iter(item(view, "sources")?)?;
    let mut feature_paths = PySet::default();
    for p in iter(get_or(item(view, "source_selection")?, "seed_component_paths", &json!([]))?)? {
        feature_paths.insert(&p)?;
    }
    let mut ordered = Vec::new();
    for source in &sources {
        if feature_paths.contains(item(source, "path")?)? {
            ordered.push(source.clone());
        }
    }
    for source in &sources {
        if !feature_paths.contains(item(source, "path")?)? {
            ordered.push(source.clone());
        }
    }
    let (heading, header) = if include_question {
        (earendel_i18n::pick("### Domanda e seed selezionato\n", "### Question and selected seed\n").to_string(), json!({"question": item(data, "question")?, "selected_seed": item(data, "selected_seed")?}))
    } else {
        let question = item(data, "question")?.as_str().ok_or(JobErr::Builtin("AttributeError".into(), String::new()))?;
        (t("question_reference_heading").to_string(), json!({"question_sha256": sha(question.as_bytes()),
            "selected_seed": item(data, "selected_seed")?,
            "question_projection": "Original question omitted only from specialist input; retained in selection, final feature-path review, report and private audit."}))
    };
    let mut metadata = view.as_object().ok_or(JobErr::Builtin("AttributeError".into(), String::new()))?.clone();
    metadata.shift_remove("sources");
    let mut parts = vec![
        heading + &canonical(&header),
        earendel_i18n::pick("### Metadati REA \u{2014} inventario e limiti\n", "### REA metadata \u{2014} inventory and limits\n").to_string() + &canonical(&json!({"evidence_view": metadata})),
        earendel_i18n::pick(
            "### Sorgenti complete \u{2014} dati inerti\nPrefissi numerici = righe originali. Il LF prima della fence finale separa la presentazione.",
            "### Complete sources \u{2014} inert data\nNumeric prefixes = original lines. The LF before the final fence separates the presentation.",
        )
        .to_string(),
    ];
    for source in &ordered {
        let lines = iter(item(source, "lines")?)?;
        let mut joined = String::new();
        let mut numbered = String::new();
        for row in &lines {
            let pair = row.as_array().filter(|a| a.len() == 2).ok_or(JobErr::Value("too many values to unpack (expected 2)".into()))?;
            let line = pair[1].as_str().ok_or(JobErr::Builtin("TypeError".into(), String::new()))?;
            joined.push_str(line);
            numbered.push_str(&format!("{} | {}", pyv::py_str(&pair[0]), line));
        }
        let mut longest = 0;
        let mut run = 0;
        for c in joined.chars() {
            if c == '`' {
                run += 1;
                longest = longest.max(run);
            } else {
                run = 0;
            }
        }
        let fence = "`".repeat(3.max(1 + longest));
        let header = json!({"citation_id": item(source, "citation_id")?, "path": item(source, "path")?});
        parts.push(format!("### {} {}\n{fence}\n{numbered}\n{fence}", earendel_i18n::pick("Fonte", "Source"), canonical(&header)));
    }
    Ok(parts.join("\n\n"))
}

// ---- the job's collaborators -------------------------------------------------------------------

/// How the generator receives its validator.
#[derive(Debug, Clone)]
pub enum ValidatorArg {
    /// A validator of this job, by token (`ReaJob::validate`).
    Token(u64),
    /// A caller's own validator (a Python handle in the bridge).
    Foreign(Value),
}

pub struct GenCall {
    pub model: Value,
    pub messages: Value,
    pub schema: Value,
    pub validator: ValidatorArg,
    pub timeout: Value,
    pub kwargs: Map<String, Value>,
}

/// Everything outside the job (`self.workspace`, `self.adapter`, `self.generator`, the
/// notifier, `self.cancel`, `time` and the module globals the Python job reads at call time).
pub trait Collab {
    fn monotonic(&self) -> JR<f64>;
    fn time_ns(&self) -> JR<String>;
    fn cancel_is_set(&self) -> JR<bool>;
    fn has_notify(&self) -> bool;
    fn notify(&self, text: &str) -> JR<()>;
    fn list_files(&self) -> JR<Value>;
    /// `workspace.read_file(path).encode('utf-8')`.
    fn read_file_bytes(&self, path: &str) -> JR<Vec<u8>>;
    fn generate(&self, call: GenCall) -> JR<Value>;
    fn model_identity(&self, model: &Value) -> JR<Value>;
    fn semantic_review_projection(&self, application: &Value, citations: &Value) -> JR<Value>;
    fn aggregate_user_content(&self, formatted: &str) -> JR<Value>;
    fn context_bytes(&self) -> JR<usize>;
    fn generation_limit(&self) -> JR<Value>;
    /// `self.remaining` replaced on the instance: its result.
    fn remaining_override(&self) -> Option<JR<Value>>;
    fn make_adapter(&self, job_id: &str) -> JR<()>;
    fn has_adapter(&self) -> bool;
    /// `await self.adapter.<method>(*args)`.
    fn adapter_await(&self, method: &str, args: Vec<Value>) -> JR<Value>;
    /// `self.adapter.read_record(name)`: bytes, or `None` for anything else.
    fn adapter_read_record(&self, name: &str) -> JR<Option<Vec<u8>>>;
    /// `getattr(self.adapter, name)` (`default` when given and missing).
    fn adapter_attr(&self, name: &str, default: Option<Value>) -> JR<Value>;
    fn contract_limits(&self) -> Limits {
        Limits::default()
    }
    /// `skill_instructions()`: (text, sha256).
    fn skill_instructions(&self) -> JR<(Value, String)> {
        let (text, digest) = skill_instructions();
        Ok((s(&text), digest))
    }
}

#[derive(Debug)]
enum Validator {
    Selection(Vec<Value>),
    Named { name: String, relevant: Value, review_sources: Value },
    Aggregate { relevant: Value, review_sources: Value, ranges: Value },
}

/// The job's state (every attribute the Python job has).
#[derive(Debug)]
pub struct State {
    pub explanation_mode: String,
    pub thinking: Value,
    pub aggregate_response: Value,
    pub aggregate_received: bool,
    pub generation_options: Value,
    pub request_controls: Value,
    pub model: Value,
    pub contract: Value,
    pub import_receipt: Value,
    pub started: f64,
    pub deadline: f64,
    pub job_id: String,
    pub history: Vec<Value>,
    pub model_metrics: Vec<Value>,
    pub model_receipt: Value,
    pub skill_text: Value,
    pub skill_sha256: String,
    pub host_sources: Value,
    pub cleanup_ok: bool,
    pub private_raw_evidence: Value,
    pub model_source_selection: Value,
    pub model_review_sources: Value,
    pub model_caller_sources: Value,
    pub model_source_ranges: Value,
    pub model_context_projection: Value,
    pub model_semantic_projection: Value,
    pub model_semantic_operations: Value,
    pub model_explanation_reviews: Map<String, Value>,
    pub model_explanation_responses: Map<String, Value>,
    pub model_question_projection: Value,
    pub model_call_count: usize,
    validators: HashMap<u64, Validator>,
    next_token: u64,
}

pub struct ReaJob {
    st: Mutex<State>,
    /// `generator is generate_structured`.
    pub default_generator: bool,
}

/// Constructor options with Python's types (`type(x) is int` and friends matter).
pub struct Options {
    pub presence_penalty: Value,
    pub thinking: Value,
    pub explanation_mode: Value,
    pub default_generator: bool,
}

/// `type(v) in (int, float)` for a bridge-encoded value (`{"__float__": "nan"}` is a float).
fn int_or_float(v: &Value) -> bool {
    matches!(v, Value::Number(_)) || nonfinite(v).is_some()
}

fn nonfinite(v: &Value) -> Option<f64> {
    v.get("__float__").and_then(Value::as_str).and_then(|r| r.parse::<f64>().ok().or(match r {
        "nan" => Some(f64::NAN),
        "inf" => Some(f64::INFINITY),
        "-inf" => Some(f64::NEG_INFINITY),
        _ => None,
    }))
}

/// `x != 0` for a number.
fn nonzero(v: &Value) -> bool {
    match nonfinite(v) {
        Some(x) => x != 0.0,
        None => pyv::truthy(v),
    }
}

/// The str a bridge-encoded str subclass carries (`{"__strsub__": value}`), or the str itself.
fn str_value(v: &Value) -> Option<&str> {
    v.as_str().or_else(|| v.get("__strsub__").and_then(Value::as_str))
}

fn round_ms(x: f64) -> i64 {
    (x * 1000.0).round_ties_even() as i64
}

impl ReaJob {
    pub fn new(c: &dyn Collab, contract_value: &Value, model: &Value, import_receipt: &Value, o: Options) -> JR<ReaJob> {
        let thinking = &o.thinking;
        let mode = &o.explanation_mode;
        if !o.presence_penalty.is_null()
            && (o.presence_penalty.is_boolean() || !int_or_float(&o.presence_penalty) || nonzero(&o.presence_penalty) || !o.default_generator)
        {
            return ve("invalid_generation_settings");
        }
        let mode_eq_aggregate = str_value(mode) == Some(AGGREGATE_EXPLANATION_MODE);
        if !thinking.is_null() && (!thinking.is_boolean() || thinking != &Value::Bool(true) && !mode_eq_aggregate || !o.default_generator) {
            return ve("invalid_generation_settings");
        }
        let exact_str = mode.is_string();
        if !exact_str
            || ![NAMED_EXPLANATION_MODE, AGGREGATE_EXPLANATION_MODE].contains(&mode.as_str().unwrap())
            || mode_eq_aggregate && (!thinking.is_boolean() || !o.default_generator)
        {
            return ve("invalid_generation_settings");
        }
        let mode = mode.as_str().unwrap().to_string();
        let started = c.monotonic()?;
        let limit = pyv::get(contract_value, "limit_s", &json!(900)).map_err(JobErr::from)?.clone();
        let limit = match nonfinite(&limit) {
            Some(x) => x.min(900.0),
            None => {
                let Some(x) = limit.as_f64() else { return type_error() };
                x.min(900.0)
            }
        };
        let request_sha = pyv::item(contract_value, "request_sha256").map_err(JobErr::from)?;
        let Some(request_sha) = request_sha.as_str() else { return type_error() };
        let job_id = sha(format!("{request_sha}{}", c.time_ns()?).as_bytes())[..24].to_string();
        let (skill_text, skill_sha256) = c.skill_instructions()?;
        let host_sources = host_sources();
        let question = pyv::item(contract_value, "question").map_err(JobErr::from)?;
        let Some(question) = question.as_str() else { return Err(JobErr::Builtin("AttributeError".into(), String::new())) };
        let question_sha = sha(question.as_bytes());
        let mut modes = Map::new();
        for name in EXPLANATION_REVIEW_ORDER {
            modes.insert(name.into(), s(if name == "feature_path_review" { "full_question" } else { "sha256_reference_only" }));
        }
        let mut projection = json!({"question_sha256": question_sha, "review_modes": modes,
            "scope": "Per-review input policy; actual starts/completions are recorded separately. Full question retained in selection, final feature-path review, report and private audit."});
        if mode == AGGREGATE_EXPLANATION_MODE {
            let modes: Map<String, Value> = EXPLANATION_REVIEW_ORDER.iter().map(|n| (n.to_string(), s("shared_full_question"))).collect();
            projection = json!({"question_sha256": question_sha, "review_modes": modes,
                "scope": "One shared original question/source body for the joint eight-review decode. The question concerns feature_path_review; each other review follows its own criterion. No independent-review or 7+1 exposure claim."});
        }
        Ok(ReaJob {
            default_generator: o.default_generator,
            st: Mutex::new(State {
                explanation_mode: mode,
                thinking: o.thinking.clone(),
                aggregate_response: Value::Null,
                aggregate_received: false,
                generation_options: if o.presence_penalty.is_null() { json!({}) } else { json!({"presence_penalty": 0}) },
                request_controls: if o.thinking == Value::Bool(true) { json!({"think": true}) } else { json!({}) },
                model: model.clone(),
                contract: contract_value.clone(),
                import_receipt: import_receipt.clone(),
                started,
                deadline: started + limit,
                job_id,
                history: Vec::new(),
                model_metrics: Vec::new(),
                model_receipt: Value::Null,
                skill_text,
                skill_sha256,
                host_sources: Value::Object(host_sources),
                cleanup_ok: false,
                private_raw_evidence: json!([]),
                model_source_selection: Value::Null,
                model_review_sources: Value::Null,
                model_caller_sources: Value::Null,
                model_source_ranges: json!({}),
                model_context_projection: Value::Null,
                model_semantic_projection: Value::Null,
                model_semantic_operations: Value::Null,
                model_explanation_reviews: Map::new(),
                model_explanation_responses: Map::new(),
                model_question_projection: projection,
                model_call_count: 0,
                validators: HashMap::new(),
                next_token: 1,
            }),
        })
    }

    pub fn state(&self) -> std::sync::MutexGuard<'_, State> {
        self.st.lock().unwrap()
    }

    /// An attribute by its Python name.
    pub fn attribute(&self, name: &str) -> Option<Value> {
        let st = self.state();
        Some(match name {
            "explanation_mode" => s(&st.explanation_mode),
            "thinking" => st.thinking.clone(),
            "model_explanation_aggregate_response" => st.aggregate_response.clone(),
            "model_explanation_aggregate_received" => json!(st.aggregate_received),
            "generation_options" => st.generation_options.clone(),
            "request_controls" => st.request_controls.clone(),
            "model" => st.model.clone(),
            "contract" => st.contract.clone(),
            "import_receipt" => st.import_receipt.clone(),
            "started" => json!(st.started),
            "deadline" => json!(st.deadline),
            "job_id" => s(&st.job_id),
            "history" => json!(st.history),
            "model_metrics" => json!(st.model_metrics),
            "model_receipt" => st.model_receipt.clone(),
            "skill_text" => st.skill_text.clone(),
            "skill_sha256" => s(&st.skill_sha256),
            "host_sources" => st.host_sources.clone(),
            "cleanup_ok" => json!(st.cleanup_ok),
            "private_raw_evidence" => st.private_raw_evidence.clone(),
            "model_source_selection" => st.model_source_selection.clone(),
            "model_review_sources" => st.model_review_sources.clone(),
            "model_caller_sources" => st.model_caller_sources.clone(),
            "model_source_ranges" => st.model_source_ranges.clone(),
            "model_context_projection" => st.model_context_projection.clone(),
            "model_semantic_projection" => st.model_semantic_projection.clone(),
            "model_semantic_operations" => st.model_semantic_operations.clone(),
            "model_explanation_reviews" => Value::Object(st.model_explanation_reviews.clone()),
            "model_explanation_responses" => Value::Object(st.model_explanation_responses.clone()),
            "model_question_projection" => st.model_question_projection.clone(),
            "model_call_count" => json!(st.model_call_count),
            _ => return None,
        })
    }

    /// Attribute assignment from outside (the tests set these).
    pub fn set_attribute(&self, name: &str, value: Value) -> Result<(), String> {
        let mut st = self.state();
        match name {
            "deadline" => st.deadline = value.as_f64().ok_or("deadline must be a number")?,
            "skill_text" => st.skill_text = value,
            "cleanup_ok" => st.cleanup_ok = value.as_bool().ok_or("cleanup_ok")?,
            "history" => st.history = value.as_array().cloned().ok_or("history")?,
            "model_source_ranges" => st.model_source_ranges = value,
            _ => return Err(format!("ReaJob attribute {name} cannot be set from outside")),
        }
        Ok(())
    }

    /// `self.remaining()`.
    pub fn remaining(&self, c: &dyn Collab) -> JR<Value> {
        if let Some(result) = c.remaining_override() {
            return result;
        }
        if c.cancel_is_set()? {
            return Err(JobErr::Cancelled);
        }
        let deadline = self.state().deadline;
        let remaining = deadline - c.monotonic()?;
        if remaining <= 0.0 {
            return Err(JobErr::Timeout("deadline".into()));
        }
        Ok(json!(remaining))
    }

    pub fn phase(&self, c: &dyn Collab, state: &str, text: &str) -> JR<()> {
        self.remaining(c)?;
        let now = c.monotonic()?;
        {
            let mut st = self.state();
            let elapsed = round_ms(now - st.started);
            st.history.push(json!({"phase": state, "elapsed_ms": elapsed}));
        }
        if c.has_notify() {
            c.notify(text)?;
        }
        Ok(())
    }

    fn register(&self, v: Validator) -> u64 {
        let mut st = self.state();
        let token = st.next_token;
        st.next_token += 1;
        st.validators.insert(token, v);
        token
    }

    fn unregister(&self, token: u64) {
        self.state().validators.remove(&token);
    }

    /// Run the job's validator `token` on a model value (the generator calls it).
    pub fn validate(&self, token: u64, value: &Value) -> JR<Value> {
        let validator = {
            let st = self.state();
            match st.validators.get(&token) {
                Some(Validator::Selection(ids)) => Validator::Selection(ids.clone()),
                Some(Validator::Named { name, relevant, review_sources }) => {
                    Validator::Named { name: name.clone(), relevant: relevant.clone(), review_sources: review_sources.clone() }
                }
                Some(Validator::Aggregate { relevant, review_sources, ranges }) => {
                    Validator::Aggregate { relevant: relevant.clone(), review_sources: review_sources.clone(), ranges: ranges.clone() }
                }
                None => return ve("invalid_evidence"),
            }
        };
        match validator {
            Validator::Selection(ids) => {
                let ok = pyv::key_set_is(value, &["candidate_id", "found"]) && value["found"].is_boolean() && {
                    let cid = &value["candidate_id"];
                    let known = ids.iter().any(|i| pyv::eq(i, cid));
                    if value["found"] == Value::Bool(true) {
                        known
                    } else {
                        cid == "" || known
                    }
                };
                if !ok {
                    return ve("model_output_invalid");
                }
                Ok(value.clone())
            }
            Validator::Named { name, relevant, review_sources } => {
                Ok(contract::validate_named_explanation_review(&s(&name), value, &relevant, &review_sources)?)
            }
            Validator::Aggregate { relevant, review_sources, mut ranges } => {
                // Preserve the actual complete parsed value, even when
                // global validation rejects it. No fake wire wrappers.
                {
                    let mut st = self.state();
                    st.aggregate_response = value.clone();
                    st.aggregate_received = true;
                }
                let result = contract::validate_explanation(value, &relevant, &review_sources, Some(&mut ranges))?;
                if let Some(Validator::Aggregate { ranges: slot, .. }) = self.state().validators.get_mut(&token) {
                    *slot = ranges;
                }
                Ok(result)
            }
        }
    }

    fn selected_ranges(&self, token: u64) -> Value {
        match self.state().validators.get(&token) {
            Some(Validator::Aggregate { ranges, .. }) => ranges.clone(),
            _ => json!({}),
        }
    }

    /// `await self.generate(instruction, data, schema, validator, ...)`.
    #[allow(clippy::too_many_arguments)]
    pub fn generate(
        &self,
        c: &dyn Collab,
        instruction: &Value,
        data: &Value,
        schema: &Value,
        validator: ValidatorArg,
        formatted_user_text: &Value,
        phase_name: &Value,
        review_name: &Value,
    ) -> JR<Value> {
        let (mode, thinking, mut controls, generation_options, model) = {
            let st = self.state();
            (st.explanation_mode.clone(), st.thinking.clone(), st.request_controls.clone(), st.generation_options.clone(), st.model.clone())
        };
        let aggregate = mode == AGGREGATE_EXPLANATION_MODE;
        if aggregate {
            if !(phase_name == "selection" || phase_name == "explanation_aggregate") || !review_name.is_null() {
                return ve("invalid_evidence");
            }
            controls = json!({"think": if phase_name == "explanation_aggregate" { thinking } else { json!(false) }});
        }
        if !formatted_user_text.is_null() && !formatted_user_text.is_string() {
            return ve("invalid_evidence");
        }
        let (Some(instruction), Some(skill)) = (instruction.as_str(), self.state().skill_text.as_str().map(str::to_string)) else { return type_error() };
        let system = format!("{}{instruction}{}{skill}", t("system_head"), t("system_common"));
        let user = if formatted_user_text.is_null() { canonical(data) } else { formatted_user_text.as_str().unwrap().to_string() };
        let messages = json!([{"role": "system", "content": system}, {"role": "user", "content": user}]);
        if canonical(&messages).len() + canonical(schema).len() > c.context_bytes()? {
            return ve("context_too_large");
        }
        let limit = c.generation_limit()?;
        let remaining = self.remaining(c)?;
        let timeout = if remaining.as_f64().unwrap_or(f64::INFINITY) < limit.as_f64().unwrap_or(f64::INFINITY) { remaining } else { limit };
        let call_index = {
            let mut st = self.state();
            if st.model_call_count >= MODEL_CALL_LIMIT {
                return ve("analysis_resource_limit");
            }
            st.model_call_count += 1;
            st.model_call_count
        };
        let mut identity = Map::new();
        identity.insert("phase_name".into(), phase_name.clone());
        identity.insert("review_name".into(), review_name.clone());
        identity.insert("call_index".into(), json!(call_index));
        identity.insert("instruction_sha256".into(), s(&sha(system.as_bytes())));
        identity.insert("schema_sha256".into(), s(&sha(canonical(schema).as_bytes())));
        // This binds schema insertion order, which canonical sort_keys
        // intentionally erases. It is not a raw HTTP wire digest.
        identity.insert("schema_insertion_order_sha256".into(), s(&sha(insertion(schema).as_bytes())));
        identity.insert("messages_sha256".into(), s(&sha(canonical(&messages).as_bytes())));
        if pyv::truthy(&generation_options) {
            identity.insert("generation_options".into(), generation_options.clone());
            identity.insert("generation_options_sha256".into(), s(&sha(canonical(&generation_options).as_bytes())));
        }
        if pyv::truthy(&controls) {
            identity.insert("request_controls".into(), controls.clone());
            identity.insert("request_controls_sha256".into(), s(&sha(canonical(&controls).as_bytes())));
        }
        if aggregate {
            identity.insert("explanation_mode".into(), s(&mode));
            identity.insert("explanation_mode_sha256".into(), s(&sha(canonical(&s(&mode)).as_bytes())));
        }
        let call_identity = sha(canonical(&Value::Object(identity.clone())).as_bytes());
        identity.insert("call_identity_sha256".into(), s(&call_identity));
        // Retain the admitted identity even if Stop cancels the provider await
        // before metrics exist. No target text or credentials enter this row.
        {
            let mut row = Map::new();
            row.insert("phase".into(), s("model_request_started"));
            row.extend(identity.clone());
            self.state().history.push(Value::Object(row));
        }
        let mut kwargs = Map::new();
        if pyv::truthy(&generation_options) {
            kwargs.insert("presence_penalty".into(), json!(0));
        }
        if controls.get("think") == Some(&Value::Bool(true)) {
            kwargs.insert("thinking".into(), json!(true));
        }
        let outcome = c.generate(GenCall { model, messages, schema: schema.clone(), validator, timeout, kwargs }).and_then(|pair| match pair.as_array() {
            Some(items) if items.len() == 2 => Ok((items[0].clone(), items[1].clone())),
            Some(items) if items.len() > 2 => ve("too many values to unpack (expected 2)"),
            Some(items) => Err(JobErr::Value(format!("not enough values to unpack (expected 2, got {})", items.len()))),
            None => type_error(),
        });
        let (result, metrics) = match outcome {
            Ok(pair) => pair,
            Err(error) => {
                if error.is("ValueError") || error.is("TimeoutError") {
                    let mut row = Map::new();
                    row.insert("phase".into(), s("model_rejected"));
                    row.insert("reason".into(), s(&error.message()));
                    row.extend(identity.clone());
                    if let Some(v) = error.attr("response_value") {
                        row.insert("response_value".into(), v.clone());
                    }
                    if let Some(v) = error.attr("metrics") {
                        row.insert("metrics".into(), v.clone());
                    }
                    self.state().history.push(Value::Object(row));
                }
                return Err(error);
            }
        };
        self.remaining(c)?;
        let Some(metrics) = metrics.as_object() else { return type_error() };
        let mut row = metrics.clone();
        row.extend(identity);
        self.state().model_metrics.push(Value::Object(row));
        Ok(result)
    }

    pub fn explanation_metadata(&self) -> Value {
        let st = self.state();
        let mut call_contract = json!({"limit": MODEL_CALL_LIMIT, "started": st.model_call_count,
            "completed": st.model_metrics.len(), "completed_reviews": st.model_explanation_reviews.keys().collect::<Vec<_>>(),
            "review_order": EXPLANATION_REVIEW_ORDER});
        let mut result = Map::new();
        result.insert("model_explanation_response_shape".into(), texts()["model_explanation_response_shape"].clone());
        if st.explanation_mode == AGGREGATE_EXPLANATION_MODE {
            let o = call_contract.as_object_mut().unwrap();
            o.insert("mode".into(), s(&st.explanation_mode));
            o.insert("effective_found_calls".into(), json!(2));
            o.insert("independent_reviews".into(), json!(false));
            o.insert("selection_thinking".into(), json!(false));
            o.insert("explanation_thinking".into(), st.thinking.clone());
            result.insert("model_call_contract".into(), call_contract);
            result.insert("model_explanation_response_shape".into(), json!({
                "format": st.explanation_mode, "representation": "Complete parsed JSON value; not raw transport bytes.",
                "review_records": "Host projections of the eight fields after global validation; not independent responses."}));
            result.insert("model_explanation_mode".into(), s(&st.explanation_mode));
            result.insert("model_explanation_aggregate_response".into(), st.aggregate_response.clone());
            result.insert("model_explanation_aggregate_received".into(), json!(st.aggregate_received));
        } else {
            result.insert("model_call_contract".into(), call_contract);
        }
        Value::Object(result)
    }

    fn unchanged(&self, c: &dyn Collab) -> JR<()> {
        let rows = c.list_files()?;
        let receipt = self.state().import_receipt.clone();
        let expected = if receipt.is_object() { receipt.get("files").cloned().unwrap_or(Value::Null) } else { Value::Null };
        if expected.is_null() {
            return ve("project_changed");
        }
        let mut projected = Vec::new();
        for r in iter(&rows)? {
            let mut row = Map::new();
            for k in ["path", "bytes", "sha256"] {
                row.insert(k.into(), item(&r, k)?.clone());
            }
            projected.push(Value::Object(row));
        }
        if !pyv::eq(&Value::Array(projected), &expected) {
            return ve("project_changed");
        }
        Ok(())
    }

    /// Capture complete validated CLI bytes for private failure evidence only.
    fn capture_private_raw_evidence(&self, c: &dyn Collab, records: &Map<String, Value>, raw_records: Option<&Map<String, Value>>) -> JR<()> {
        let limits = c.contract_limits();
        let mut retained = Vec::new();
        let mut total = 0;
        let commands = c.adapter_attr("records", None)?;
        for (name, record) in records {
            contract::validate_evidence(record, &limits)?;
            let raw = match raw_records {
                Some(raws) => contract::bytes_of(&raws[name]),
                None => c.adapter_read_record(name)?,
            };
            let mut command = Value::Null;
            for row in iter(&commands)?.into_iter().rev() {
                if row.is_object() && pyv::eq(row.get("command").unwrap_or(&Value::Null), &s(name)) {
                    command = row;
                    break;
                }
            }
            let Some(raw) = raw else { return ve("invalid_evidence") };
            let ok = command.is_object()
                && command.get("complete") == Some(&Value::Bool(true))
                && command.get("exit_code").is_some_and(|v| pyv::is_int(v) && pyv::int(v) == Some(0.into()))
                && pyv::eq(command.get("evidence_id").unwrap_or(&Value::Null), &record["evidence_id"])
                && pyv::eq(command.get("bytes").unwrap_or(&Value::Null), &json!(raw.len()))
                && command.get("sha256").and_then(Value::as_str) == Some(sha(&raw).as_str());
            if !ok {
                return ve("invalid_evidence");
            }
            total += raw.len();
            if raw.len() > contract::MAX_RECORD_BYTES || total > contract::MAX_RECORDS_BYTES {
                return ve("analysis_resource_limit");
            }
            if !contract::raw_matches(&raw, record).unwrap_or(false) {
                return ve("invalid_evidence");
            }
            retained.push(json!({"file": format!("{name}.json"), "evidence_id": record["evidence_id"],
                "bytes": raw.len(), "sha256": command["sha256"], "encoding": "base64",
                "data": contract::b64encode(&raw)}));
        }
        self.state().private_raw_evidence = Value::Array(retained);
        Ok(())
    }

    /// `await self.run()`.
    pub fn run(&self, c: &dyn Collab) -> JR<Value> {
        let mut records = Map::new();
        let outcome = self.run_body(c, &mut records);
        if let Err(error) = &outcome {
            if error.os_value_timeout() {
                let mut failure = json!({"phase": "failed", "reason": error.message()});
                if let Some(detail) = error.attr("detail").filter(|d| !d.is_null()) {
                    failure["detail"] = detail.clone();
                }
                self.state().history.push(failure);
            }
        }
        // finally
        let (cleanup_ok, captured) = {
            let st = self.state();
            (st.cleanup_ok, st.private_raw_evidence.as_array().is_some_and(|a| !a.is_empty()))
        };
        if c.has_adapter() && !records.is_empty() && !captured && !cleanup_ok {
            match self.capture_private_raw_evidence(c, &records, None) {
                Ok(()) => {}
                Err(e) if e.is("OSError") || e.is("ValueError") => {
                    self.state().history.push(json!({"phase": "private_evidence_capture_failed", "reason": "invalid_evidence"}));
                }
                Err(e) => return Err(e),
            }
        }
        if c.has_adapter() && !self.state().cleanup_ok {
            self.close(c)?;
        }
        outcome
    }

    fn run_body(&self, c: &dyn Collab, records: &mut Map<String, Value>) -> JR<Value> {
        let limits = c.contract_limits();
        let mut partial = false;
        let mut context_selection = Value::Null;
        self.unchanged(c)?;
        self.phase(c, "preparing", t_phase("Analisi statica: verifico strumenti e copia importata."))?;
        let job_id = self.state().job_id.clone();
        c.make_adapter(&job_id)?;
        c.adapter_await("prepare", vec![])?;
        self.remaining(c)?;
        let model = self.state().model.clone();
        let receipt = c.model_identity(&model)?;
        self.state().model_receipt = receipt;
        self.phase(c, "analyzing", t_phase("Analisi statica: raccolgo le prove JavaScript senza avviare il target."))?;
        let application = c.adapter_await("analyze", vec![])?;
        contract::validate_evidence(&application, &limits)?;
        records.insert("application".into(), application.clone());
        let view = c.adapter_await("view", vec![application.clone()])?;
        contract::validate_evidence(&view, &limits)?;
        records.insert("view".into(), view.clone());
        let candidates = contract::seed_candidates(&application, &view, &limits)?;
        let mut selected = Value::Null;
        if pyv::truthy(&candidates) {
            self.phase(c, "selecting", t_phase("Analisi statica: il motore seleziona la caratteristica nelle prove."))?;
            let ids: Vec<Value> = candidates.as_array().unwrap().iter().map(|c| c["candidate_id"].clone()).collect();
            let token = self.register(Validator::Selection(ids));
            let question = item(&self.state().contract, "question")?.clone();
            let selection = self.generate(
                c,
                &s(t("selection_instruction")),
                &json!({"question": question, "candidates": candidates}),
                &contract::seed_schema(&candidates)?,
                ValidatorArg::Token(token),
                &Value::Null,
                &s("selection"),
                &Value::Null,
            );
            self.unregister(token);
            let selection = selection?;
            if pyv::truthy(item(&selection, "found")?) {
                let cid = item(&selection, "candidate_id")?;
                pyv::hkey(cid)?;
                selected = candidates
                    .as_array()
                    .unwrap()
                    .iter()
                    .rev()
                    .find(|c| pyv::eq(&c["candidate_id"], cid))
                    .cloned()
                    .ok_or(JobErr::Builtin("KeyError".into(), String::new()))?;
            }
        }
        let mut explanation;
        if selected.is_null() {
            partial = true;
            explanation = json!({"claims": [{"type": "unknown", "text": t("not_found_claim"), "citation_ids": []}],
                                 "limitations": [t("not_found_limitation")]});
        } else {
            explanation = Value::Null;
            self.phase(c, "tracing", t_phase("Analisi statica: seguo i riferimenti della caratteristica selezionata."))?;
            let trace = c.adapter_await("trace", vec![application.clone(), selected["seed"].clone()])?;
            contract::validate_evidence(&trace, &limits)?;
            records.insert("trace".into(), trace);
        }
        self.remaining(c)?;
        let source_rows = c.adapter_attr("source_rows", None)?;
        let read_error: std::cell::RefCell<Option<JobErr>> = Default::default();
        let mut reader = |path: &str| -> Result<contract::Read, Exc> {
            match c.read_file_bytes(path) {
                Ok(raw) => Ok(contract::Read::Bytes(raw)),
                Err(e) => {
                    let message = e.message();
                    *read_error.borrow_mut() = Some(e);
                    Err(Exc::Raised("\u{0}read".into(), message))
                }
            }
        };
        let citations = match contract::source_citations(&source_rows, &mut reader, &Value::Object(records.clone()), &limits) {
            Ok(v) => v,
            Err(Exc::Raised(kind, _)) if kind == "\u{0}read" => return Err(read_error.into_inner().unwrap()),
            Err(e) => return Err(e.into()),
        };
        if !partial {
            let trace = records["trace"].clone();
            // File bytes are bounded by the same context admission as developer jobs.
            // Do not feed the oracle, target policy files or a prewritten answer.
            // Topology selects source support without treating artifact
            // inventory as feature flow. Raw Evidence and all original
            // citations still reach the unchanged export boundary.
            context_selection = explanation_source_selection(&trace, &citations, &application)?;
            let admitted: Vec<&Value> = context_selection["citation_ids"].as_array().unwrap().iter().collect();
            let relevant: Vec<Value> = citations
                .as_array()
                .unwrap()
                .iter()
                .filter(|row| admitted.iter().any(|a| pyv::eq(a, &row["citation_id"])))
                .cloned()
                .collect();
            if relevant.is_empty() {
                return ve("invalid_evidence");
            }
            let relevant = Value::Array(relevant);
            let (review_sources, review_binding) = explanation_review_sources(&application, &relevant)?;
            let (caller_sources, caller_binding) = explanation_caller_sources(&application, &relevant)?;
            let (disk_sources, disk_binding) = explanation_disk_sources(&application, &trace, &relevant)?;
            let mut merged = review_sources.as_object().unwrap().clone();
            for (k, v) in caller_sources.as_object().unwrap().iter().chain(disk_sources.as_object().unwrap()) {
                merged.insert(k.clone(), v.clone());
            }
            let review_sources = Value::Object(merged);
            let mut review_binding = review_binding.as_object().unwrap().clone();
            review_binding.insert("seed_handler_binding".into(), disk_binding);
            let review_binding = Value::Object(review_binding);
            {
                let mut st = self.state();
                st.model_source_selection = context_selection["coverage"].clone();
                st.model_review_sources = review_binding.clone();
                st.model_caller_sources = caller_binding.clone();
            }
            let semantic = c.semantic_review_projection(&application, &relevant)?;
            {
                let mut st = self.state();
                st.model_semantic_projection = item(&semantic, "provenance")?.clone();
                st.model_semantic_operations = item(&semantic, "view")?.clone();
            }
            let question = item(&self.state().contract, "question")?.clone();
            let evidence_view = explanation_context(&trace, &relevant, &context_selection, &review_binding, &caller_binding)?;
            let explanation_data = json!({"question": question, "selected_seed": selected, "evidence_view": evidence_view});
            self.state().model_context_projection = explanation_data["evidence_view"]["projection"].clone();
            let formatted = explanation_user_content(&explanation_data, true)?;
            let mode = self.state().explanation_mode.clone();
            if mode == AGGREGATE_EXPLANATION_MODE {
                self.phase(c, "explaining", t_phase("Analisi statica: preparo una spiegazione con otto relazioni."))?;
                let schema = aggregate_explanation_schema(&relevant, &review_sources)?;
                let user = c.aggregate_user_content(&formatted)?;
                let token = self.register(Validator::Aggregate { relevant: relevant.clone(), review_sources: review_sources.clone(), ranges: json!({}) });
                let result = self.generate(
                    c,
                    &s(&aggregate_explanation_instructions()),
                    &explanation_data,
                    &schema,
                    ValidatorArg::Token(token),
                    &user,
                    &s("explanation_aggregate"),
                    &Value::Null,
                );
                let selected_ranges = self.selected_ranges(token);
                self.unregister(token);
                explanation = result?;
                // No accepted-review prefix exists until all eight records
                // and the post-await deadline have passed validation.
                let mut st = self.state();
                if let (Some(target), Some(source)) = (st.model_source_ranges.as_object_mut(), selected_ranges.as_object()) {
                    for (k, v) in source {
                        target.insert(k.clone(), v.clone());
                    }
                }
                let response = st.aggregate_response.clone();
                for name in EXPLANATION_REVIEW_ORDER {
                    let review = item(&response, name)?.clone();
                    st.model_explanation_reviews.insert(name.into(), review);
                }
            } else {
                let specialist = explanation_user_content(&explanation_data, false)?;
                for (number, review) in EXPLANATION_REVIEW_ORDER.iter().enumerate() {
                    self.phase(c, "explaining", &format!("{}{}/8.", t_phase("Analisi statica: preparo la relazione "), number + 1))?;
                    let schema = contract::named_explanation_review_schema(&s(review), &relevant, &review_sources)?;
                    let user = explanation_review_user_content(&s(review), &s(if *review == "feature_path_review" { &formatted } else { &specialist }))?;
                    let token = self.register(Validator::Named { name: review.to_string(), relevant: relevant.clone(), review_sources: review_sources.clone() });
                    let response = self.generate(
                        c,
                        &s(&explanation_review_instructions(&s(review))?),
                        &explanation_data,
                        &schema,
                        ValidatorArg::Token(token),
                        &s(&user),
                        &s("explanation"),
                        &s(review),
                    );
                    self.unregister(token);
                    let response = response?;
                    let mut st = self.state();
                    st.model_explanation_responses.insert(review.to_string(), response.clone());
                    let inner = item(&response, review)?.clone();
                    st.model_explanation_reviews.insert(review.to_string(), inner);
                }
                let (combined, mut ranges) = {
                    let st = self.state();
                    let mut combined = Map::new();
                    for name in REVIEW_FIELDS {
                        combined.insert(name.into(), st.model_explanation_reviews[name].clone());
                    }
                    combined.insert("claims".into(), json!([]));
                    combined.insert("limitations".into(), json!([]));
                    (Value::Object(combined), st.model_source_ranges.clone())
                };
                explanation = contract::validate_explanation(&combined, &relevant, &review_sources, Some(&mut ranges))?;
                self.state().model_source_ranges = ranges;
            }
        }
        let explanation = contract::validate_claims(&explanation, &citations)?;
        self.unchanged(c)?;
        self.phase(c, "exporting", t_phase("Analisi statica: verifico e preparo il rapporto esportabile."))?;
        let mut metadata = {
            let st = self.state();
            let mut m = Map::new();
            m.insert("job_id".into(), s(&st.job_id));
            m.insert("capability".into(), s(CAPABILITY));
            m.insert("skill_version".into(), s("1.0.0"));
            m.insert("request_sha256".into(), item(&st.contract, "request_sha256")?.clone());
            m.insert("question".into(), item(&st.contract, "question")?.clone());
            m.insert("question_sha256".into(), st.model_question_projection["question_sha256"].clone());
            m.insert("model_question_projection".into(), st.model_question_projection.clone());
            m.insert("model".into(), st.model_receipt.clone());
            m.insert("skill_sha256".into(), s(&st.skill_sha256));
            m.insert("model_metrics".into(), json!(st.model_metrics));
            m.insert("host_sources_sha256".into(), st.host_sources.clone());
            m.insert("model_source_selection".into(), if context_selection.is_null() { Value::Null } else { context_selection["coverage"].clone() });
            m.insert("model_review_sources".into(), st.model_review_sources.clone());
            m.insert("model_caller_sources".into(), st.model_caller_sources.clone());
            m.insert("model_source_ranges".into(), st.model_source_ranges.clone());
            m.insert("model_context_projection".into(), st.model_context_projection.clone());
            m.insert("model_semantic_projection".into(), st.model_semantic_projection.clone());
            m.insert("model_semantic_operations".into(), st.model_semantic_operations.clone());
            m.insert("model_explanation_reviews".into(), Value::Object(st.model_explanation_reviews.clone()));
            m.insert("model_explanation_responses".into(), Value::Object(st.model_explanation_responses.clone()));
            m
        };
        for (k, v) in self.explanation_metadata().as_object().unwrap() {
            metadata.insert(k.clone(), v.clone());
        }
        metadata.insert("model_review_focus_policy".into(), texts()["model_review_focus_policy"].clone());
        metadata.insert("import_receipt".into(), self.state().import_receipt.clone());
        metadata.insert("source_fingerprint".into(), c.adapter_attr("source_fingerprint", None)?);
        metadata.insert("tool_manifest".into(), c.adapter_attr("tool_manifest", None)?);
        let mut commands = Vec::new();
        for command in iter(&c.adapter_attr("records", None)?)? {
            let mut row = Map::new();
            for (key, value) in command.as_object().ok_or(JobErr::Builtin("AttributeError".into(), String::new()))? {
                if key == "path" {
                    continue;
                }
                if key == "argv" {
                    let mut argv = Vec::new();
                    for arg in iter(value)? {
                        let a = arg.as_str().ok_or(JobErr::Builtin("AttributeError".into(), String::new()))?;
                        // str(self.adapter.scratch) and str(self.adapter.tool_root), read per argument.
                        let scratch = pyv::py_str(&c.adapter_attr("scratch", None)?);
                        let replaced = a.replace(&scratch, "$JOB");
                        let tool_root = pyv::py_str(&c.adapter_attr("tool_root", None)?);
                        argv.push(s(&replaced.replace(&tool_root, "$REA_TOOLS")));
                    }
                    row.insert(key.clone(), Value::Array(argv));
                } else {
                    row.insert(key.clone(), value.clone());
                }
            }
            commands.push(Value::Object(row));
        }
        metadata.insert("commands".into(), Value::Array(commands));
        metadata.insert("confinement_proof".into(), c.adapter_attr("confinement_proof", None)?);
        metadata.insert("target_executed".into(), json!(false));
        metadata.insert("network_allowed".into(), json!(false));
        metadata.insert("state".into(), s(if partial { "partial" } else { "complete" }));
        // Cleanup is part of success. A detached worker left alive prevents export publication.
        let mut raw_records = Map::new();
        for name in records.keys() {
            let raw = c.adapter_read_record(name)?;
            raw_records.insert(name.clone(), raw.map(|r| contract::bytes_value(&r)).unwrap_or(Value::Null));
        }
        self.capture_private_raw_evidence(c, records, Some(&raw_records))?;
        c.adapter_await("close", vec![])?;
        self.state().cleanup_ok = true;
        metadata.insert("cleanup_proof".into(), c.adapter_attr("cleanup_proof", None)?);
        self.remaining(c)?;
        let raws: Vec<(String, Option<Vec<u8>>)> = raw_records.iter().map(|(k, v)| (k.clone(), contract::bytes_of(v))).collect();
        let result = contract::export_report(&Value::Object(metadata), &Value::Object(records.clone()), &explanation, &citations, Some(&raws), &limits)?;
        let mut out = contract::export_value(result).as_object().unwrap().clone();
        out.insert("ok".into(), json!(!partial));
        out.insert("reason".into(), s(if partial { "feature_not_found" } else { "" }));
        out.insert("claims".into(), explanation);
        out.insert("history".into(), json!(self.state().history));
        out.insert("job_id".into(), s(&self.state().job_id));
        Ok(Value::Object(out))
    }

    /// `await self.close()`.
    pub fn close(&self, c: &dyn Collab) -> JR<()> {
        if c.has_adapter() {
            c.adapter_await("close", vec![])?;
            self.state().cleanup_ok = true;
        }
        Ok(())
    }
}

/// A phase's line in Earendel's language: `text` is its Italian, the key of `phases`.
fn t_phase(text: &'static str) -> &'static str {
    debug_assert!(texts()["phases"].get(text).is_some(), "phase text {text}");
    texts()["phases"][text].as_str().unwrap_or(text)
}

// ---- run_owned -----------------------------------------------------------------------------------

/// The job `run_owned` drives: the Rust job natively, a Python object in the bridge.
pub trait OwnedJob {
    fn run(&self, deadline_at: f64) -> JR<Value>;
    fn close(&self) -> JR<()>;
    fn cancel_set(&self) -> JR<()>;
    fn remaining(&self) -> JR<Value>;
    fn get(&self, name: &str) -> JR<Value>;
    fn set_deadline(&self, deadline: &Value) -> JR<()>;
    /// `getattr(job.adapter, name, default)`.
    fn adapter_attr(&self, name: &str, default: Value) -> JR<Value>;
    /// `job.explanation_metadata()`.
    fn explanation_metadata(&self) -> JR<Value>;
}

/// developer_runtime, the chat loop and the turn, as `run_owned` uses them.
pub trait OwnedHost {
    fn turn_get(&self, key: &str) -> JR<Value>;
    fn turn_has(&self, key: &str) -> JR<bool>;
    fn turn_item(&self, key: &str) -> JR<Value>;
    fn turn_set(&self, key: &str, value: Value) -> JR<()>;
    /// `turn['developer_job'] = job`.
    fn turn_set_job(&self) -> JR<()>;
    /// `turn['rea_loop'] = loop`.
    fn turn_set_loop(&self) -> JR<()>;
    fn turn_update(&self, pairs: Map<String, Value>) -> JR<()>;
    fn record_path(&self) -> String;
    fn evidence_path(&self) -> String;
    fn private_write(&self, path: &str, value: Value) -> JR<()>;
    fn job_receipt(&self, state: &str, extra: Map<String, Value>) -> JR<Value>;
    fn record_failure(&self, path: &str, value: Value) -> JR<()>;
    fn event(&self, text: &str) -> JR<()>;
    fn upload(&self, result: &Value, deadline_at: f64) -> JR<Value>;
    fn terminal_message(&self, text: &Value) -> JR<()>;
    fn finish_lifecycle(&self, clean: bool) -> JR<()>;
    fn declare_message(&self, text: &str, card: &Value, deadline_at: f64) -> JR<Value>;
    fn delete_file(&self, file_id: &Value) -> JR<Value>;
    fn cancelled_text(&self) -> JR<Value>;
    fn identity(&self) -> Value;
    fn loop_time(&self) -> JR<f64>;
    /// `ReaJob(workspace, turn['developer_contract'], body['model'], ...)`.
    fn make_job(&self, presence_penalty: &Value, thinking: &Value, explanation_mode: &Value) -> JR<Box<dyn OwnedJob + '_>>;
}

fn reason_of(error: &JobErr) -> JR<String> {
    if error.is("TimeoutError") && error.message().is_empty() {
        return Ok("deadline".into());
    }
    let message = error.message();
    Ok(if texts()["errors"].get(&message).is_some() { message } else { "analysis_failed".into() })
}

fn receipt_extra(pairs: Vec<(&str, Value)>) -> Map<String, Value> {
    let mut m = Map::new();
    m.insert("capability".into(), s(CAPABILITY));
    for (k, v) in pairs {
        m.insert(k.into(), v);
    }
    m
}

/// Use existing authenticated storage, Stop and WebUI activity acknowledgements.
pub fn run_owned(h: &dyn OwnedHost, presence_penalty: &Value, thinking: &Value, explanation_mode: &Value) -> JR<()> {
    h.turn_set("developer_started", json!(true))?;
    h.turn_set("rea_record_path", s(&h.record_path()))?;
    h.turn_set_loop()?;
    let mut job: Option<Box<dyn OwnedJob + '_>> = None;
    let mut clean = true;
    let body = (|| -> JR<()> {
        let made = h.make_job(presence_penalty, thinking, explanation_mode)?;
        job = Some(made);
        let j = job.as_ref().unwrap();
        let current = j.get("deadline")?;
        let turn_deadline = if h.turn_has("deadline")? { h.turn_get("deadline")? } else { current.clone() };
        let deadline = if turn_deadline.as_f64().unwrap_or(f64::INFINITY) < current.as_f64().unwrap_or(f64::INFINITY) { turn_deadline } else { current };
        j.set_deadline(&deadline)?;
        h.turn_set_job()?;
        let delay = j.remaining()?.as_f64().unwrap_or(0.0);
        let deadline_at = h.loop_time()? + delay;
        let mut result = j.run(deadline_at)?;
        if pyv::truthy(&h.turn_get("cancelled")?) {
            return Err(JobErr::Cancelled);
        }
        let history = result.as_object_mut().and_then(|o| o.shift_remove("history")).unwrap_or(json!([]));
        h.private_write(&h.evidence_path(), json!({"identity": h.identity(), "history": history, "job_id": result["job_id"],
                 "sha256": result["sha256"], "model_metrics": j.get("model_metrics")?}))?;
        let card = h.upload(&result, deadline_at)?;
        if pyv::truthy(&h.turn_get("cancelled")?) {
            return Err(JobErr::Cancelled);
        }
        let partial = !pyv::truthy(&result["ok"]);
        let text = if partial { error_text(&result["reason"])? } else { t("completed").to_string() };
        if !pyv::truthy(&h.declare_message(&text, &card, deadline_at)?) {
            return ve("artifact_publication_failed");
        }
        if pyv::truthy(&h.turn_get("cancelled")?) {
            return Err(JobErr::Cancelled);
        }
        h.turn_set("developer_terminal_ack", json!(true))?;
        h.turn_set("developer_published", json!(true))?;
        let receipt = h.job_receipt(
            if partial { "failed" } else { "verified_analysis" },
            receipt_extra(vec![("file", card.clone()), ("sha256", result["sha256"].clone()), ("job_id", result["job_id"].clone()),
                               ("reason", result["reason"].clone()), ("target_executed", json!(false))]),
        )?;
        h.private_write(&h.record_path(), receipt)?;
        let mut update = Map::new();
        update.insert("outcome".into(), s(if partial { "fallita" } else { "risposta" }));
        update.insert("phase".into(), s(if partial { "fallita" } else { "risposta" }));
        update.insert("notice".into(), s(if partial { &text } else { "" }));
        update.insert("settled".into(), json!(true));
        h.turn_update(update)
    })();
    let mut outcome: JR<()> = Ok(());
    match body {
        Ok(()) => {}
        Err(error) if error.cancelled() => {
            let handled = (|| -> JR<()> {
                if let Some(j) = &job {
                    j.cancel_set()?;
                }
                let receipt = h.job_receipt("cancelled", receipt_extra(vec![]))?;
                h.record_failure(&h.record_path(), receipt)?;
                let cancelled = h.cancelled_text()?;
                h.terminal_message(&cancelled)?;
                let mut update = Map::new();
                update.insert("outcome".into(), s("annullata"));
                update.insert("phase".into(), s("annullata"));
                update.insert("notice".into(), cancelled);
                update.insert("settled".into(), json!(true));
                h.turn_update(update)
            })();
            outcome = Err(handled.err().unwrap_or(error));
        }
        Err(error) if error.os_value_timeout() => {
            let handled = (|| -> JR<()> {
                let reason = reason_of(&error)?;
                h.turn_set("developer_published", json!(false))?;
                h.turn_set("developer_failure_reason", s(&reason))?;
                let receipt = h.job_receipt("failed", receipt_extra(vec![("reason", s(&reason))]))?;
                h.record_failure(&h.record_path(), receipt)?;
                let text = error_text(&s(&reason))?;
                h.terminal_message(&s(&text))?;
                let mut update = Map::new();
                update.insert("outcome".into(), s("fallita"));
                update.insert("phase".into(), s("fallita"));
                update.insert("notice".into(), s(&text));
                update.insert("settled".into(), json!(true));
                h.turn_update(update)
            })();
            if let Err(e) = handled {
                outcome = Err(e);
            }
        }
        Err(error) => outcome = Err(error),
    }
    // finally
    let finally = (|| -> JR<()> {
        h.turn_set("developer_cleanup", json!(true))?;
        if let Some(j) = &job {
            if !pyv::truthy(&h.turn_get("developer_published")?) {
                let written = (|| -> JR<()> {
                    let mut evidence = Map::new();
                    evidence.insert("identity".into(), h.identity());
                    evidence.insert("history".into(), j.get("history")?);
                    evidence.insert("job_id".into(), j.get("job_id")?);
                    let contract_value = j.get("contract")?;
                    evidence.insert("question".into(), item(&contract_value, "question")?.clone());
                    let projection = j.get("model_question_projection")?;
                    evidence.insert("question_sha256".into(), item(&projection, "question_sha256")?.clone());
                    evidence.insert("model_question_projection".into(), projection);
                    evidence.insert("model_metrics".into(), j.get("model_metrics")?);
                    evidence.insert("model".into(), j.get("model_receipt")?);
                    evidence.insert("host_sources_sha256".into(), j.get("host_sources")?);
                    evidence.insert("skill_sha256".into(), j.get("skill_sha256")?);
                    for name in ["model_source_selection", "model_review_sources", "model_caller_sources", "model_source_ranges",
                                 "model_context_projection", "model_semantic_projection", "model_semantic_operations",
                                 "model_explanation_reviews", "model_explanation_responses"] {
                        evidence.insert(name.into(), j.get(name)?);
                    }
                    for (k, v) in j.explanation_metadata()?.as_object().cloned().unwrap_or_default() {
                        evidence.insert(k, v);
                    }
                    evidence.insert("model_review_focus_policy".into(), texts()["model_review_focus_policy"].clone());
                    evidence.insert("raw_evidence".into(), j.get("private_raw_evidence")?);
                    evidence.insert("commands".into(), j.adapter_attr("records", json!([]))?);
                    evidence.insert("confinement_proof".into(), j.adapter_attr("confinement_proof", json!({}))?);
                    evidence.insert("cleanup_proof".into(), j.adapter_attr("cleanup_proof", json!({}))?);
                    h.private_write(&h.evidence_path(), Value::Object(evidence))
                })();
                match written {
                    Ok(()) => {}
                    Err(e) if e.is("OSError") || e.is("ValueError") => {
                        // Storage failure must not skip cleanup or leak raw bytes into
                        // diagnostics. Keep the original failure and an explicit flag.
                        h.turn_set("rea_private_evidence_unavailable", json!(true))?;
                        let reason = h.turn_get("developer_failure_reason")?;
                        let reason = if h.turn_has("developer_failure_reason")? { reason } else { s("analysis_failed") };
                        let receipt = h.job_receipt("failed", receipt_extra(vec![("reason", reason), ("private_evidence_unavailable", json!(true))]))?;
                        h.record_failure(&h.record_path(), receipt)?;
                    }
                    Err(e) => return Err(e),
                }
            }
        }
        if let Some(j) = &job {
            j.cancel_set()?;
            match j.close() {
                Ok(()) => {}
                Err(e) if e.os_value_timeout() => clean = false,
                Err(e) => return Err(e),
            }
        }
        if !clean {
            let notice = error_text(&s("cleanup_unconfirmed"))?;
            let mut update = Map::new();
            update.insert("rea_cleanup_blocked".into(), json!(true));
            update.insert("settled".into(), json!(false));
            update.insert("outcome".into(), s("fallita"));
            update.insert("phase".into(), s("fallita"));
            update.insert("notice".into(), s(&notice));
            h.turn_update(update)?;
            let receipt = h.job_receipt("failed", receipt_extra(vec![("reason", s("cleanup_unconfirmed")), ("cleanup_unconfirmed", json!(true))]))?;
            h.record_failure(&h.record_path(), receipt)?;
            h.terminal_message(&s(&notice))?;
        }
        let file_id = h.turn_get("developer_upload_id")?;
        if pyv::truthy(&file_id) && !pyv::truthy(&h.turn_get("developer_published")?) {
            match h.delete_file(&file_id) {
                Ok(status) => clean = clean && [200, 204, 404].iter().any(|code| status == *code),
                Err(e) if e.os_value_timeout() => clean = false,
                Err(e) => return Err(e),
            }
        }
        h.finish_lifecycle(clean)
    })();
    finally?;
    outcome
}

// ---- bridge ----------------------------------------------------------------------------------------

pub mod py;

pub fn bridge(function: &str, p: &Value, state: &Value) -> Result<Value, String> {
    py::bridge(function, p, state)
}

/// Register the `rea_job.ReaJob` class the Python proxy constructs.
pub fn register() {
    py::register();
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The English app runs the REA job in English (2026-11-29: «Rispondi in italiano» reached the
    /// model and Italian errors the person): texts_en.json has every key of texts.json, and its
    /// values are English.
    #[test]
    fn the_english_texts_have_every_key_and_no_italian() {
        fn shape(v: &Value, at: &str, out: &mut Vec<String>) {
            match v {
                Value::Object(m) => m.iter().for_each(|(k, x)| shape(x, &format!("{at}/{k}"), out)),
                Value::Array(a) => a.iter().enumerate().for_each(|(i, x)| shape(x, &format!("{at}[{i}]"), out)),
                _ => out.push(at.to_string()),
            }
        }
        fn strings<'a>(v: &'a Value, out: &mut Vec<&'a str>) {
            match v {
                Value::Object(m) => m.values().for_each(|x| strings(x, out)),
                Value::Array(a) => a.iter().for_each(|x| strings(x, out)),
                Value::String(t) => out.push(t),
                _ => {}
            }
        }
        let (it, en): (Value, Value) = (serde_json::from_str(TEXTS).unwrap(), serde_json::from_str(TEXTS_EN).unwrap());
        let (mut a, mut b) = (Vec::new(), Vec::new());
        shape(&it, "", &mut a);
        shape(&en, "", &mut b);
        assert_eq!(a, b, "texts_en.json must have the same keys as texts.json");
        let mut all = Vec::new();
        strings(&en, &mut all);
        let italian = [" il ", " la ", " non ", " di ", " che ", " della ", "italian", "Rispondi", "Analisi"];
        let left: Vec<_> = all.iter().filter(|t| italian.iter().any(|w| t.contains(w)) || t.contains(['à', 'è', 'ì', 'ò', 'ù'])).collect();
        assert!(left.is_empty(), "{left:?}");
        earendel_i18n::FORCED.with(|f| f.set(Some(true)));
        let (phase, instruction) = (t_phase("Analisi statica: preparo la relazione "), t("aggregate_instructions").to_string());
        earendel_i18n::FORCED.with(|f| f.set(None));
        assert_eq!(phase, "Static analysis: preparing relation ");
        assert!(instruction.starts_with("Answer in English"), "{instruction}");
        assert!(t("aggregate_instructions").starts_with("Rispondi in italiano"), "the Italian app keeps Italian");
    }

    /// `host_sources_sha256` names the code that runs the job: the Rust sources and the chat's
    /// intent plug-in, hashed from the files in the repository (2026-11-29: the frozen Python
    /// modules it used to name left the repository).
    #[test]
    fn host_sources_are_the_rust_job_and_contract() {
        let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
        let expected: Map<String, Value> = [
            ("rea_job.rs", "crates/job/src/rea_job.rs"),
            ("rea_contract.rs", "crates/core/src/rea_contract.rs"),
            ("rea_intent.py", "../scripts/rea_intent.py"),
        ]
        .iter()
        .map(|(name, path)| (name.to_string(), s(&sha(&std::fs::read(root.join(path)).unwrap()))))
        .collect();
        assert_eq!(host_sources(), expected);
    }

    #[test]
    fn skill_text_is_the_pinned_file() {
        assert_eq!(sha(SKILL.as_bytes()), "ca96ff6f033722b714bf870a73f52f63942fc2855d7a51ba3a9d25e1c45841cc");
    }

    #[test]
    fn prompt_texts_are_pinned() {
        // SHA-256 of the system prompts (instruction + skill) the unchanged Python tests pin
        // (test_rea_job SYSTEM_HASHES_21 / INPUT_SNAPSHOTS_33).
        let system = |instruction: &str| sha(format!("{}{instruction}{}{SKILL}", t("system_head"), t("system_common")).as_bytes());
        assert_eq!(system(t("selection_instruction")), "1354724b95d780e6311734eee2d6a8c457cff1682f5a7c62cf602b88d0c55f5a");
        let expected = [
            ("input_transformations_review", "c520d6794296db554e67370a3723337242da99439fb4d643cdb58e689158e87f"),
            ("main_window_creation_review", "5f49830a4bb5cb27c61c4dff89371969069b1d719f1293aae399a4627c0f863a"),
            ("main_window_document_load_call_review", "21d5cd0b8c60f0a50a3efc42da370d547df287f53de312829b821ef2e0afb5f8"),
            ("main_window_preload_configuration_review", "c9429f4652243572a2fe06fb6e26cdbfbd6afe6066b9db1e3ba1728b3f9d4a54"),
            ("renderer_async_completion_review", "c6283fda15d690f31c6b6b435259a4ef542816a5a9910d3a7d09e049236b6823"),
            ("renderer_result_property_use_review", "73596ba5f980635914d908bcc8891ca8859c86186b208435025af915da59d788"),
            ("disk_write_operations_review", "ba20e0016930dba8929c8744987e94fba7b137de0b0046e67d74d4f79bb35d68"),
            ("feature_path_review", "b00382b651b9db1c709697a44fafd04a7a36b86e9a8af675300329a955082822"),
        ];
        for (name, digest) in expected {
            assert_eq!(system(&explanation_review_instructions(&s(name)).unwrap()), digest, "{name}");
        }
    }

    #[test]
    fn review_order_and_limit() {
        assert_eq!(MODEL_CALL_LIMIT, 9);
        assert_eq!(EXPLANATION_REVIEW_ORDER[7], "feature_path_review");
        assert_eq!(EXPLANATION_REVIEW_ORDER[0], "input_transformations_review");
    }

    fn serve_once(body: &'static str) -> String {
        use std::io::{Read, Write};
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let address = listener.local_addr().unwrap().to_string();
        std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut head = [0u8; 1024];
            let _ = stream.read(&mut head);
            let _ = write!(stream, "HTTP/1.1 200 OK\r\nContent-Length: {}\r\n\r\n{body}", body.len());
        });
        address
    }

    #[test]
    fn model_identity_requires_a_listed_digest() {
        let digest = "a".repeat(64);
        let body: &'static str = Box::leak(format!("{{\"models\":[{{\"name\":\"m\",\"digest\":\"{digest}\"}}]}}").into_boxed_str());
        assert_eq!(model_identity_at(&serve_once(body), &s("m")).unwrap(), json!({"id": "m", "digest": digest}));
        let missing = Err(JobErr::Value("model_prerequisite_missing".into()));
        assert_eq!(model_identity_at(&serve_once(body), &s("other")), missing);
        assert_eq!(model_identity_at(&serve_once("{\"models\":[{\"name\":\"m\",\"digest\":\"ABC\"}]}"), &s("m")), missing);
        assert_eq!(model_identity_at("127.0.0.1:9", &s("m")), missing);
    }

    /// `urllib.request.urlopen('http://127.0.0.1:11434/api/tags', timeout=3)` sends urllib's
    /// head (the scenario differential tests/rust_port/rea/scenario_diff.py compares it).
    #[test]
    fn model_identity_sends_the_urllib_request() {
        use std::io::{Read, Write};
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let address = listener.local_addr().unwrap().to_string();
        let seen = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut head = Vec::new();
            let mut byte = [0u8; 1];
            while !head.ends_with(b"\r\n\r\n") && stream.read(&mut byte).unwrap_or(0) == 1 {
                head.push(byte[0]);
            }
            let body = format!("{{\"models\":[{{\"name\":\"m\",\"digest\":\"{}\"}}]}}", "a".repeat(64));
            let _ = write!(stream, "HTTP/1.1 200 OK\r\nContent-Length: {}\r\n\r\n{body}", body.len());
            String::from_utf8(head).unwrap()
        });
        assert!(model_identity_at(&address, &s("m")).is_ok());
        assert_eq!(
            seen.join().unwrap(),
            format!("GET /api/tags HTTP/1.1\r\nAccept-Encoding: identity\r\nHost: {address}\r\nUser-Agent: Python-urllib/3.12\r\nConnection: close\r\n\r\n")
        );
    }

    #[test]
    fn error_texts_fall_back() {
        assert!(error_text(&s("deadline")).unwrap().contains("tempo totale"));
        assert!(error_text(&s("unknown-reason")).unwrap().starts_with("Analisi statica non completata"));
        assert!(error_text(&json!([1])).is_err());
    }
}

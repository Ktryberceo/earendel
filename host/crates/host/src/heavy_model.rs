//! Port of `scripts/heavy_model.py`: read-only Heavy availability and cross-process ownership of
//! its optional pull.
//!
//! No inference, model removal, automatic pull or warm operation lives here.
//!
//! Ollama's inventory and the registry manifest are read through [`System::urlopen`]; the module
//! functions a Python test may replace go through the [`Overrides`] of [`Heavy::resident`].

use crate::resident_model::io::{self, HttpRequest, Overrides, PyExc, PyResult, Val};
use crate::resident_model::{py_eq, Bridged, Config, Resident, System, CHAT_MODELS};
use serde_json::{json, Map, Value};
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Mutex, OnceLock};

/// `MODEL = resident.CHAT_MODELS[2]`
pub const MODEL: &str = CHAT_MODELS[2];
pub const MANIFEST_URL: &str = "https://registry.ollama.ai/v2/library/qwen3.6/manifests/35b-a3b-mtp-q8_0";
/// Earendel's explicit disk safety margin, not a measured model requirement.
pub const RESERVE_BYTES: i128 = 5_000_000_000;

pub const BUSY: &str = "Download di Arc Heavy già in corso in un’altra finestra.";
/// Heavy missing under the embedded engine: what the panel says instead of an Ollama download size.
pub const EMBEDDED_ABSENT: &str = "Arc Heavy non è ancora su questo Mac. Prepara lo porta sul Mac con il motore integrato.";

/// `status(details=True)` asks the Ollama registry for the download size only for Ollama, and only
/// when Heavy is known to be missing.
pub fn metadata_wanted(details: bool, installed: &Value, embedded: bool) -> bool {
    details && !embedded && *installed == json!(false)
}

pub struct Heavy<'a> {
    pub resident: Resident<'a>,
    pub model: String,
    pub manifest_url: String,
    pub reserve_bytes: i128,
}

/// The lock `ownership()` holds; dropping it releases the lock (the `with` block's end).
pub struct Ownership {
    file: std::fs::File,
}

impl Drop for Ownership {
    fn drop(&mut self) {
        io::flock_release(&self.file);
    }
}

fn sys<'a>(h: &'a Heavy<'a>) -> &'a dyn System {
    h.resident.sys
}

fn over<'a>(h: &'a Heavy<'a>) -> &'a Overrides {
    h.resident.over
}

/// `inventory()`: name → item. Names are kept as JSON values (Python keeps any truthy hashable).
pub type Inventory = Vec<(Value, Val)>;

fn inventory_from(v: &Val) -> PyResult<Inventory> {
    match v {
        Val::Dict(pairs) => Ok(pairs.iter().map(|(k, item)| (key_value(k), item.clone())).collect()),
        other => Err(PyExc::new("AttributeError", format!("'{}' object has no attribute 'get'", io::val_type(other)))),
    }
}

/// A dict key from `io::value_to_val` (non-str keys carry a NUL prefix and their JSON text).
fn key_value(k: &str) -> Value {
    match k.strip_prefix('\u{0}') {
        Some(json) => serde_json::from_str(json).unwrap_or(Value::Null),
        None => Value::String(k.to_string()),
    }
}

/// What a request for Arc Heavy reads when the engine skipped it for this Mac's memory
/// (`/earendel/downloads`, state «skipped»): it is listed for choice, but it will never download by
/// itself, so «still downloading» would be false. None when Heavy is not skipped.
pub fn skipped_heavy_text(downloads: &Value) -> Option<String> {
    let rows = downloads.get("models")?.as_array()?;
    let heavy = rows.iter().find(|r| r["role"] == "heavy" && r["state"] == "skipped" && r["usable"] != json!(true))?;
    let named = |r: &Value| match r["title"].as_str().filter(|t| !t.is_empty()) {
        Some(title) => format!("{} ({title})", r["label"].as_str().unwrap_or("")),
        None => r["label"].as_str().unwrap_or("").to_string(),
    };
    let usable: Vec<String> = ["medium", "light"]
        .iter()
        .filter_map(|role| rows.iter().find(|r| r["role"] == *role && r["usable"] == json!(true)))
        .map(named)
        .collect();
    let heavy = named(heavy);
    Some(if usable.is_empty() {
        crate::language::trf!("{} non è su questo Mac: non entra nella sua memoria, quindi non l’ho scaricato, e nessun altro modello è ancora pronto. Riprova quando la preparazione dei modelli è finita.", heavy)
    } else {
        crate::language::trf!("{} non è su questo Mac: non entra nella sua memoria, quindi non l’ho scaricato. Scegli {} nel selettore del modello e rimanda il messaggio.", heavy, usable.join(crate::language::tr(" o ")))
    })
}

/// An `/api/tags` item the embedded engine lists while the model is still downloading.
pub fn pending_item(item: &Value) -> bool {
    item["details"]["format"] == "pending"
}

fn inventory_get<'v>(inventory: &'v Inventory, model: &str) -> Option<&'v Val> {
    inventory.iter().rev().find(|(k, _)| py_eq(k, &json!(model))).map(|(_, v)| v)
}

/// `isinstance(v, int)` (bool included) as an i128.
fn as_int(v: &Val) -> Option<i128> {
    match v {
        Val::Bool(b) => Some(i128::from(*b)),
        Val::Int(i) => Some(i128::try_from(i).unwrap_or(if i.to_string().starts_with('-') { i128::MIN } else { i128::MAX })),
        _ => None,
    }
}

impl Heavy<'_> {
    pub fn directory(&self) -> PyResult<PathBuf> {
        if let Some(r) = over(self).call("directory", vec![]) {
            return io::path_param(&r?).ok_or_else(|| PyExc::new("TypeError", "expected a path"));
        }
        self.resident.support_dir()
    }

    pub fn inventory(&self) -> PyResult<Inventory> {
        if let Some(r) = over(self).call("inventory", vec![]) {
            return inventory_from(&io::value_to_val(&r?));
        }
        let request = HttpRequest::get(format!("{}/api/tags", self.resident.cfg.ollama_url), 5.0);
        let data = io::loads_bytes(&sys(self).urlopen(&request)?)?;
        let models = match io::val_get(&data, "models")? {
            Some(Val::List(items)) => items,
            _ => return Err(PyExc::new("ValueError", "Inventory unavailable")),
        };
        let mut out: Inventory = Vec::new();
        for item in models {
            if !matches!(item, Val::Dict(_)) {
                continue;
            }
            let Some(name) = io::val_get(item, "name")?.filter(|n| n.truthy()) else { continue };
            if matches!(name, Val::List(_) | Val::Dict(_)) {
                return Err(PyExc::new("TypeError", format!("unhashable type: '{}'", io::val_type(name))));
            }
            let key = io::val_to_value(name);
            match out.iter_mut().find(|(k, _)| py_eq(k, &key)) {
                Some(slot) => slot.1 = item.clone(),
                None => out.push((key, item.clone())),
            }
        }
        Ok(out)
    }

    pub fn read_state(&self) -> PyResult<Val> {
        if let Some(r) = over(self).call("read_state", vec![]) {
            return Ok(io::value_to_val(&r?));
        }
        let outcome = self.directory().and_then(|d| io::read_text(&d.join("heavy-download.json"))).and_then(|t| io::loads_str(&t));
        match outcome {
            Ok(v @ Val::Dict(_)) => Ok(v),
            Ok(_) => Ok(Val::Dict(vec![])),
            Err(e) if e.is("OSError") || e.is("ValueError") => Ok(Val::Dict(vec![])),
            Err(e) => Err(e),
        }
    }

    pub fn write_state(&self, phase: &Value, message: &Value, detail: &Value, percent: &Value) -> PyResult<()> {
        if let Some(r) = over(self).call("write_state", vec![phase.clone(), message.clone(), detail.clone(), percent.clone()]) {
            return r.map(|_| ());
        }
        let path = self.directory()?.join("heavy-download.json");
        let temp = path.with_extension("tmp");
        let text = pycompat::json::dumps(&pycompat::json::obj(vec![
            ("phase", phase.clone()),
            ("message", message.clone()),
            ("detail", detail.clone()),
            ("percent", percent.clone()),
            ("at", pycompat::json::float(io::now())),
        ]));
        io::write_text(&temp, &text)?;
        io::chmod(&temp, 0o600)?;
        std::fs::rename(&temp, &path).map_err(|e| PyExc::from_io(&e, Some(&temp)))
    }

    /// Never unlink the lock: waiters must always use the same inode.
    pub fn ownership(&self) -> PyResult<Ownership> {
        let path = self.directory()?.join("heavy-download.lock");
        let file = io::open_append(&path)?;
        if !io::flock_try(&file)? {
            return Err(PyExc::new("RuntimeError", crate::language::tr(BUSY)));
        }
        Ok(Ownership { file })
    }

    pub fn busy(&self) -> PyResult<bool> {
        if let Some(r) = over(self).call("busy", vec![]) {
            return Ok(earendel_core::py::truthy(&r?));
        }
        match self.ownership() {
            Ok(held) => {
                drop(held);
                Ok(false)
            }
            Err(e) if e.is("RuntimeError") => Ok(true),
            Err(e) => Err(e),
        }
    }

    /// Match Ollama's configured storage when explicitly supplied. The native default uses
    /// ~/.ollama/models; a custom daemon path cannot be inferred.
    pub fn disk_location(&self) -> PyResult<PathBuf> {
        if let Some(r) = over(self).call("disk_location", vec![]) {
            return io::path_param(&r?).ok_or_else(|| PyExc::new("TypeError", "expected a path"));
        }
        let configured = std::env::var("OLLAMA_MODELS").unwrap_or_else(|_| io::home().join(".ollama/models").to_string_lossy().into_owned());
        let mut path = expanduser(&configured);
        while !path.exists() {
            match path.parent() {
                Some(parent) if !parent.as_os_str().is_empty() => path = parent.to_path_buf(),
                _ => {
                    path = PathBuf::from(".");
                    break;
                }
            }
        }
        Ok(path)
    }

    /// The models are served by Earendel's embedded engine: its `/api/version` names an `engine`
    /// (Ollama's does not). Unreachable or unreadable is "not embedded". The Python module has no
    /// such probe, so a bridge call (the parity tests) never makes it.
    pub fn embedded_engine(&self) -> bool {
        if io::bridge_mode() {
            return false;
        }
        let request = HttpRequest::get(format!("{}/api/version", self.resident.cfg.ollama_url), 3.0);
        sys(self)
            .urlopen(&request)
            .ok()
            .and_then(|body| serde_json::from_slice::<Value>(&body).ok())
            .and_then(|v| v.get("engine").cloned())
            .is_some_and(|e| !matches!(e, Value::Null | Value::Bool(false)) && e != json!(""))
    }

    pub fn download_metadata(&self) -> PyResult<Value> {
        if let Some(r) = over(self).call("download_metadata", vec![]) {
            return r;
        }
        let request = HttpRequest {
            url: self.manifest_url.clone(),
            method: None,
            data: None,
            headers: vec![("Accept".into(), "application/vnd.docker.distribution.manifest.v2+json".into())],
            timeout: Some(15.0),
            as_request: true,
            read_limit: None,
        };
        let manifest = io::loads_bytes(&sys(self).urlopen(&request)?)?;
        let empty_dict = Val::Dict(vec![]);
        let empty_list = Val::List(vec![]);
        let config = io::val_get(&manifest, "config")?.unwrap_or(&empty_dict).clone();
        let layers = io::val_get(&manifest, "layers")?.unwrap_or(&empty_list);
        let mut parts = vec![config];
        match layers {
            Val::List(items) => parts.extend(items.iter().cloned()),
            Val::Str(s) => parts.extend(s.chars().map(|c| Val::Str(c.to_string()))),
            Val::Dict(pairs) => parts.extend(pairs.iter().map(|(k, _)| Val::Str(k.clone()))),
            other => return Err(PyExc::new("TypeError", format!("'{}' object is not iterable", io::val_type(other)))),
        }
        let unavailable = || PyExc::new("ValueError", crate::language::tr("Dimensione del download non disponibile."));
        if parts.len() < 2 {
            return Err(unavailable());
        }
        let mut size: i128 = 0;
        for p in &parts {
            match io::val_get(p, "size")?.and_then(as_int) {
                Some(n) if n >= 0 => size = size.saturating_add(n),
                _ => return Err(unavailable()),
            }
        }
        if size <= 0 {
            return Err(unavailable());
        }
        let free = match over(self).call("disk_usage", vec![json!(self.disk_location()?.to_string_lossy())]) {
            Some(r) => r?,
            None => json!(io::disk_free(&self.disk_location()?)?),
        };
        Ok(pycompat::json::obj(vec![
            ("download_bytes", int(size)),
            ("reserve_bytes", int(self.reserve_bytes)),
            ("required_free_bytes", int(size + self.reserve_bytes)),
            ("size_source", json!(self.manifest_url)),
            ("free_bytes", free),
        ]))
    }

    pub fn status(&self, details: bool) -> PyResult<Value> {
        let mut result = Map::new();
        result.insert("model".into(), json!(self.model));
        result.insert("state".into(), json!("unknown"));
        result.insert("installed".into(), Value::Null);
        let busy = self.busy()?;
        result.insert("busy".into(), json!(busy));
        let saved = self.read_state()?;
        let saved_get = |key: &str| -> PyResult<Option<Value>> { Ok(io::val_get(&saved, key)?.map(io::val_to_value)) };
        let outcome: PyResult<()> = (|| {
            let inventory = self.inventory()?;
            let item = inventory_get(&inventory, &self.model).filter(|v| !v.is_none()).cloned();
            result.insert("installed".into(), json!(item.is_some()));
            match item {
                Some(item) if item.truthy() && pending_item(&io::val_to_value(&item)) => {
                    // The embedded engine lists Heavy while it downloads it in the background: a
                    // chat may choose it (a stand-in answers), but it is not installed yet.
                    result.insert("state".into(), json!("downloading"));
                    result.insert("pending".into(), json!(true));
                }
                Some(item) if item.truthy() => {
                    let size = io::val_get(&item, "size")?.map(io::val_to_value).unwrap_or(Value::Null);
                    result.insert("state".into(), json!("installed"));
                    result.insert("installed_bytes".into(), size);
                    // Installed is observed; residency is not.
                    if let Ok(names) = self.resident.loaded_names() {
                        if names.iter().any(|n| py_eq(n, &json!(self.model))) {
                            result.insert("state".into(), json!("ready"));
                        }
                    }
                }
                _ if busy => {
                    result.insert("state".into(), json!("downloading"));
                    result.insert("detail".into(), saved_get("detail")?.unwrap_or(json!("")));
                    result.insert("percent".into(), saved_get("percent")?.unwrap_or(Value::Null));
                }
                _ => {
                    let phase = saved_get("phase")?;
                    let state = match phase.as_ref().and_then(Value::as_str) {
                        Some("error") => "error",
                        Some("downloading") | Some("checking") => "interrupted",
                        _ => "absent",
                    };
                    result.insert("state".into(), json!(state));
                    if state == "error" || state == "interrupted" {
                        result.insert("detail".into(), saved_get("detail")?.unwrap_or(json!("")));
                    }
                }
            }
            Ok(())
        })();
        match outcome {
            Ok(()) => {}
            Err(e) if e.is("Exception") => {
                result.insert("detail".into(), json!(crate::language::tr("Inventario non disponibile. Controlla Ollama e riprova.")));
            }
            Err(e) => return Err(e),
        }
        // The embedded engine downloads nothing from the Ollama registry: no manifest is read and
        // the panel offers its own preparation instead of an Ollama download.
        let embedded = self.embedded_engine();
        if embedded {
            result.insert("engine".into(), json!("embedded"));
            if result["state"] == json!("absent") {
                result.insert("detail".into(), json!(crate::language::tr(EMBEDDED_ABSENT)));
            }
        }
        if metadata_wanted(details, &result["installed"], embedded) {
            match self.download_metadata() {
                Ok(Value::Object(meta)) => result.extend(meta),
                Ok(_) => {
                    result.insert("size_error".into(), json!(crate::language::tr("Dimensione non disponibile: riconnettiti e riprova. Nessun download avviato.")));
                }
                Err(e) if e.is("Exception") => {
                    result.insert("size_error".into(), json!(crate::language::tr("Dimensione non disponibile: riconnettiti e riprova. Nessun download avviato.")));
                }
                Err(e) => return Err(e),
            }
        }
        Ok(Value::Object(result))
    }
}

fn int(n: i128) -> Value {
    n.to_string().parse::<serde_json::Number>().map(Value::Number).unwrap_or(Value::Null)
}

/// `Path(text).expanduser()` for `~` and `~/…` (and `~user/…` via the password database).
fn expanduser(text: &str) -> PathBuf {
    let Some(rest) = text.strip_prefix('~') else { return PathBuf::from(text) };
    let (user, tail) = match rest.find('/') {
        Some(i) => (&rest[..i], &rest[i + 1..]),
        None => (rest, ""),
    };
    let home = if user.is_empty() {
        io::home()
    } else {
        let Ok(name) = std::ffi::CString::new(user) else { return PathBuf::from(text) };
        // SAFETY: getpwnam returns static storage or null; read at once.
        unsafe {
            let pw = libc::getpwnam(name.as_ptr());
            if pw.is_null() {
                return PathBuf::from(text);
            }
            let dir = std::ffi::CStr::from_ptr((*pw).pw_dir);
            PathBuf::from(<std::ffi::OsStr as std::os::unix::ffi::OsStrExt>::from_bytes(dir.to_bytes()))
        }
    };
    if tail.is_empty() {
        home
    } else {
        home.join(tail)
    }
}

// ----------------------------------------------------------------------------- bridge

/// Locks held by Python `with heavy_model.ownership():` blocks, by id.
fn held() -> &'static Mutex<HashMap<u64, Ownership>> {
    static HELD: OnceLock<Mutex<HashMap<u64, Ownership>>> = OnceLock::new();
    HELD.get_or_init(Default::default)
}
static NEXT: AtomicU64 = AtomicU64::new(1);

fn inventory_value(inventory: &Inventory) -> Value {
    if inventory.iter().all(|(k, _)| k.is_string()) {
        let mut map = Map::new();
        for (k, v) in inventory {
            map.insert(k.as_str().unwrap_or("").to_string(), io::val_to_value(v));
        }
        Value::Object(map)
    } else {
        json!({"\u{0}py": "dict", "items": inventory.iter().map(|(k, v)| json!([k, io::val_to_value(v)])).collect::<Vec<_>>()})
    }
}

pub fn bridge(function: &str, p: &Value, state: &Value) -> Result<Value, String> {
    io::set_bridge_mode();
    let over = Overrides::from_params(p);
    let sys = Bridged(&over);
    let cfg = Config::from_state(&p["_resident"]).map_err(|e| e.message.clone())?;
    let h = Heavy {
        resident: Resident { cfg, sys: &sys, over: &over },
        model: state["MODEL"].as_str().unwrap_or(MODEL).to_string(),
        manifest_url: state["MANIFEST_URL"].as_str().unwrap_or(MANIFEST_URL).to_string(),
        reserve_bytes: state["RESERVE_BYTES"].as_i64().map(i128::from).unwrap_or(RESERVE_BYTES),
    };
    let path = |v: PyResult<PathBuf>| v.map(|p| json!(p.to_string_lossy()));
    Ok(io::reply(match function {
        "directory" => path(h.directory()),
        "inventory" => h.inventory().map(|i| inventory_value(&i)),
        "read_state" => h.read_state().map(|v| io::val_to_value(&v)),
        "write_state" => h.write_state(&p["phase"], &p["message"], &p["detail"], &p["percent"]).map(|_| Value::Null),
        // The context manager object; the lock is taken by ownership_enter (the generator's body).
        "ownership" => Ok(Value::Null),
        "ownership_enter" => h.ownership().map(|held_lock| {
            let id = NEXT.fetch_add(1, Ordering::Relaxed);
            held().lock().unwrap().insert(id, held_lock);
            json!(id)
        }),
        "ownership_exit" => {
            let id = p["id"].as_u64().ok_or("id")?;
            held().lock().unwrap().remove(&id);
            Ok(Value::Null)
        }
        "busy" => h.busy().map(Value::Bool),
        "disk_location" => path(h.disk_location()),
        "download_metadata" => h.download_metadata(),
        "status" => h.status(earendel_core::py::truthy(&p["details"])),
        _ => return Err(format!("heavy_model.{function} is not ported")),
    }))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::resident_model::Native;

    struct Manifest(&'static str);
    impl System for Manifest {
        fn urlopen(&self, request: &HttpRequest) -> PyResult<Vec<u8>> {
            assert_eq!(request.url, MANIFEST_URL);
            Ok(self.0.as_bytes().to_vec())
        }
    }

    fn heavy<'a>(sys: &'a dyn System, over: &'a Overrides) -> Heavy<'a> {
        Heavy {
            resident: Resident { cfg: Config::from_env().unwrap(), sys, over },
            model: MODEL.into(),
            manifest_url: MANIFEST_URL.into(),
            reserve_bytes: RESERVE_BYTES,
        }
    }

    /// test_heavy_discovery.HeavyTests.test_metadata_is_from_manifest_and_unavailable_is_not_estimated (first half)
    #[test]
    fn metadata_is_from_manifest_and_unavailable_is_not_estimated() {
        let over = Overrides::none();
        let sys = Manifest(r#"{"config": {"size": 5}, "layers": [{"size": 100}, {"size": 200}]}"#);
        let meta = heavy(&sys, &over).download_metadata().unwrap();
        assert_eq!(meta["download_bytes"], json!(305));
        assert_eq!(meta["required_free_bytes"], json!(305 + 5_000_000_000_i64));
        for bad in [r#"{"config": {"size": 5}}"#, r#"{"config": {"size": -1}, "layers": [{"size": 1}]}"#, r#"{"config": {"size": 0}, "layers": [{"size": 0}]}"#, r#"{"config": {"size": 1.5}, "layers": [{"size": 1}]}"#] {
            let sys = Manifest(bad);
            assert!(heavy(&sys, &over).download_metadata().unwrap_err().is("ValueError"), "{bad}");
        }
        let sys = Manifest(r#"{"config": {"size": true}, "layers": [{"size": 1}]}"#);
        assert_eq!(heavy(&sys, &over).download_metadata().unwrap()["download_bytes"], json!(2));
    }

    /// First start on a 32 GB Mac (2026-11-26): the engine skips Heavy for memory but lists it in
    /// /api/tags as «pending», so the chat offered Arc Heavy and answered with Light «still downloading».
    /// A request for it is answered with what is true: Heavy does not fit, which levels can answer.
    #[test]
    fn a_heavy_skipped_for_memory_is_said_so_with_the_levels_that_answer() {
        let downloads = json!({"models": [
            {"role": "light", "label": "Arc Light", "title": "Qwen3.5 4B", "usable": true, "state": "loaded"},
            {"role": "medium", "label": "Arc Medium", "title": "Gemma 4 26B-A4B", "usable": true, "state": "downloaded"},
            {"role": "heavy", "label": "Arc Heavy", "title": "Qwen3.6 35B-A3B coding", "usable": false, "state": "skipped"},
        ]});
        let text = skipped_heavy_text(&downloads).expect("skipped");
        for word in ["Arc Heavy (Qwen3.6 35B-A3B coding)", "memoria", "Arc Medium (Gemma 4 26B-A4B)", "Arc Light (Qwen3.5 4B)"] {
            assert!(text.contains(word), "{word}: {text}");
        }
        let english = crate::language::FORCED.with(|f| f.replace(Some(true)));
        let en = skipped_heavy_text(&downloads).unwrap();
        crate::language::FORCED.with(|f| f.set(english));
        assert!(en.contains("does not fit") && en.contains("Arc Light (Qwen3.5 4B)") && !en.contains("memoria"), "{en}");
        let mut downloading = downloads.clone();
        downloading["models"][2]["state"] = json!("downloading");
        assert!(skipped_heavy_text(&downloading).is_none(), "a Heavy really downloading keeps the engine's stand-in");
        assert!(skipped_heavy_text(&json!({})).is_none());
    }

    #[test]
    fn a_heavy_listed_while_it_downloads_is_not_installed() {
        assert!(pending_item(&json!({"name": MODEL, "details": {"format": "pending"}})));
        assert!(!pending_item(&json!({"name": MODEL, "details": {"format": "gguf"}})));
        assert!(!pending_item(&json!({"name": MODEL})));
    }

    /// Answers the engine's /api/version; any registry request fails the test.
    struct Engine(Option<&'static str>);
    impl System for Engine {
        fn urlopen(&self, request: &HttpRequest) -> PyResult<Vec<u8>> {
            assert!(!request.url.contains("registry.ollama.ai"), "{}", request.url);
            assert!(request.url.ends_with("/api/version"), "{}", request.url);
            match self.0 {
                Some(body) => Ok(body.as_bytes().to_vec()),
                None => Err(PyExc::new("URLError", "refused")),
            }
        }
    }

    #[test]
    fn the_embedded_engine_is_recognised_by_its_version_answer() {
        let over = Overrides::none();
        let embedded = Engine(Some(r#"{"version": "0.20.0", "engine": "earendel-engine llama.cpp b11960"}"#));
        assert!(heavy(&embedded, &over).embedded_engine());
        let ollama = Engine(Some(r#"{"version": "0.20.0"}"#));
        assert!(!heavy(&ollama, &over).embedded_engine());
        assert!(!heavy(&Engine(None), &over).embedded_engine(), "unreachable is not embedded");
    }

    /// With the embedded engine the panel never asks the Ollama registry for Heavy's size.
    #[test]
    fn the_registry_is_asked_only_for_ollama_and_only_when_heavy_is_missing() {
        assert!(metadata_wanted(true, &json!(false), false));
        assert!(!metadata_wanted(true, &json!(false), true));
        assert!(!metadata_wanted(false, &json!(false), false));
        assert!(!metadata_wanted(true, &json!(true), false));
        assert!(!metadata_wanted(true, &Value::Null, false));
    }

    #[test]
    fn ownership_is_exclusive_across_descriptors() {
        let dir = std::env::temp_dir().join(format!("earendel-heavy-{}", io::uuid4_hex()));
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("heavy-download.lock");
        let first = io::open_append(&path).unwrap();
        assert!(io::flock_try(&first).unwrap());
        let second = io::open_append(&path).unwrap();
        assert!(!io::flock_try(&second).unwrap());
        io::flock_release(&first);
        assert!(io::flock_try(&second).unwrap());
        let _ = Native;
        std::fs::remove_dir_all(&dir).unwrap();
    }
}

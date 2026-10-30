//! Ollama's HTTP API on 127.0.0.1:11434, served from llama-server's router.
//!
//! Every caller (the Rust host, the frozen Python host, Open WebUI and its image filter, the
//! setup) keeps using Ollama's endpoints. Names are the catalog's (or an alias made with
//! `/api/copy`); the router knows each model by [`Entry::router_id`]. Ollama's keep-alive is kept
//! here: each request sets its model's deadline (`keep_alive`, default 5 minutes; negative means
//! forever, 0 means unload after this request) and a reaper unloads models whose deadline passed
//! while no request uses them. `--models-max` and `--models-memory-margin` on the router evict
//! the least recently used model when a new one does not fit.

use crate::catalog::{Catalog, Entry, Role};
use crate::http::{self, Request, Response};
use crate::slots::{self, SlotCache};
use crate::store::{Resolved, Store};
use crate::translate::{self, Mode, Stream};
use serde_json::{json, Map, Value};
use std::collections::HashMap;
use std::net::TcpListener;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread::JoinHandle;
use std::time::{Duration, Instant, SystemTime};

/// The Ollama API level this facade answers like (the Ollama the founder runs, 0.40.13).
pub const OLLAMA_API_VERSION: &str = "0.40.13";

pub type StatusFn = Arc<dyn Fn() -> Value + Send + Sync>;

pub struct FacadeConfig {
    pub catalog: Catalog,
    pub store: Store,
    pub router_port: u16,
    /// How long a request waits for a router that refuses connections (starting, or restarted
    /// by the supervisor after a crash) before it fails.
    pub router_wait: Duration,
    pub listen_port: u16,
    /// For requests that set no `keep_alive`; `None` keeps the model loaded until evicted.
    pub keep_alive_default: Option<Duration>,
    pub reaper_interval: Duration,
    /// Where `/api/pull` downloads from; empty turns downloads off.
    pub registry: String,
    /// How long a preload waits for the router to report the model loaded.
    pub load_timeout: Duration,
    /// The supervisor's state, for `GET /earendel/engine`.
    pub status: Option<StatusFn>,
    /// Called after a pull added a model (the router's preset is rewritten and reloaded).
    pub on_models_changed: Option<Arc<dyn Fn() + Send + Sync>>,
    /// Chats' slots saved after each answer and restored for their next question (`slots`).
    pub slots: Option<Arc<SlotCache>>,
}

impl FacadeConfig {
    pub fn new(catalog: Catalog, store: Store, router_port: u16) -> FacadeConfig {
        FacadeConfig {
            catalog,
            store,
            router_port,
            router_wait: Duration::from_secs(90),
            listen_port: crate::OLLAMA_PORT,
            keep_alive_default: Some(Duration::from_secs(300)),
            reaper_interval: Duration::from_secs(5),
            registry: crate::REGISTRY.into(),
            load_timeout: Duration::from_secs(900),
            status: None,
            on_models_changed: None,
            slots: None,
        }
    }
}

/// When a model may be unloaded: `None` never.
#[derive(Debug, Clone, Default)]
struct Keep {
    deadline: Option<Instant>,
    forever: bool,
    inflight: u32,
}

struct Inner {
    cfg: FacadeConfig,
    keep: Mutex<HashMap<String, Keep>>,
    meta: Mutex<HashMap<std::path::PathBuf, Option<Map<String, Value>>>>,
}

pub struct Facade {
    port: u16,
    stop: Arc<AtomicBool>,
    threads: Vec<JoinHandle<()>>,
}

impl Facade {
    pub fn start(cfg: FacadeConfig) -> std::io::Result<Facade> {
        let listener = TcpListener::bind(("127.0.0.1", cfg.listen_port))?;
        let port = listener.local_addr()?.port();
        let interval = cfg.reaper_interval;
        let inner = Arc::new(Inner { cfg, keep: Mutex::new(HashMap::new()), meta: Mutex::new(HashMap::new()) });
        let stop = Arc::new(AtomicBool::new(false));
        let handler_inner = inner.clone();
        let handler: http::Handler = Arc::new(move |req| handle(&handler_inner, req));
        let s = stop.clone();
        let server = std::thread::Builder::new().name("ollama facade".into()).spawn(move || http::serve(listener, handler, s))?;
        let s = stop.clone();
        let reaper_inner = inner.clone();
        let reaper = std::thread::Builder::new().name("keep-alive reaper".into()).spawn(move || {
            while !s.load(Ordering::SeqCst) {
                std::thread::sleep(interval);
                reap(&reaper_inner);
            }
        })?;
        Ok(Facade { port, stop, threads: vec![server, reaper] })
    }

    pub fn port(&self) -> u16 {
        self.port
    }

    pub fn stop(mut self) {
        self.shutdown();
    }

    fn shutdown(&mut self) {
        if self.stop.swap(true, Ordering::SeqCst) {
            return;
        }
        let _ = std::net::TcpStream::connect(("127.0.0.1", self.port));
        for t in self.threads.drain(..) {
            let _ = t.join();
        }
    }
}

impl Drop for Facade {
    fn drop(&mut self) {
        self.shutdown();
    }
}

/// Ollama's `keep_alive`: seconds as a number, or a duration string (`5m`, `1h30m`, `-1`).
/// `Some(None)` is forever, `Some(Some(0))` unload now, `None` the default.
pub fn keep_alive(v: &Value) -> Option<Option<Duration>> {
    let secs: f64 = match v {
        Value::Number(n) => n.as_f64()?,
        Value::String(s) => {
            let s = s.trim();
            if let Ok(n) = s.parse::<f64>() {
                n
            } else {
                let (neg, body) = s.strip_prefix('-').map(|b| (true, b)).unwrap_or((false, s));
                let mut total = 0.0;
                let mut num = String::new();
                for c in body.chars() {
                    match c {
                        '0'..='9' | '.' => num.push(c),
                        'h' | 'm' | 's' => {
                            let n: f64 = num.parse().ok().filter(|n: &f64| n.is_finite())?;
                            num.clear();
                            total += n * match c {
                                'h' => 3600.0,
                                'm' => 60.0,
                                _ => 1.0,
                            };
                        }
                        _ => return None,
                    }
                }
                if !num.is_empty() {
                    return None;
                }
                if neg {
                    -total
                } else {
                    total
                }
            }
        }
        _ => return None,
    };
    if secs.is_nan() {
        return None;
    }
    // Negative means forever; so does anything beyond ten years (no overflow on Instant).
    Some(if secs < 0.0 || secs > MAX_KEEP_S { None } else { Duration::try_from_secs_f64(secs).ok() })
}

const MAX_KEEP_S: f64 = 10.0 * 365.0 * 86_400.0;

/// One request to the router; "connection refused" (not listening yet) is retried until
/// `router_wait` has passed.
fn router_call(inner: &Inner, method: &str, target: &str, body: Option<&[u8]>, timeout: Option<Duration>) -> std::io::Result<http::Upstream> {
    let until = Instant::now() + inner.cfg.router_wait;
    loop {
        match http::call(inner.cfg.router_port, method, target, body, timeout) {
            Err(e) if e.kind() == std::io::ErrorKind::ConnectionRefused && Instant::now() < until => std::thread::sleep(Duration::from_millis(250)),
            other => return other,
        }
    }
}

fn router_get(inner: &Inner, path: &str) -> Result<Value, String> {
    let r = router_call(inner, "GET", path, None, Some(Duration::from_secs(10))).map_err(|e| format!("llama-server: {e}"))?;
    let status = r.status;
    let body = r.read_all().map_err(|e| e.to_string())?;
    if status != 200 {
        return Err(format!("llama-server {path}: HTTP {status}"));
    }
    serde_json::from_slice(&body).map_err(|e| e.to_string())
}

fn router_post(inner: &Inner, path: &str, body: &Value) -> Result<(u16, Vec<u8>), String> {
    let r = router_call(inner, "POST", path, Some(body.to_string().as_bytes()), Some(Duration::from_secs(30))).map_err(|e| format!("llama-server: {e}"))?;
    let status = r.status;
    Ok((status, r.read_all().map_err(|e| e.to_string())?))
}

/// The router's model ids with their status (`loaded`, `loading`, `unloaded`, …).
fn router_models(inner: &Inner) -> Result<Vec<(String, String)>, String> {
    let v = router_get(inner, "/models")?;
    Ok(v["data"]
        .as_array()
        .map(|d| {
            d.iter()
                .filter_map(|m| {
                    let status = match &m["status"] {
                        Value::Object(s) => s.get("value").and_then(Value::as_str).unwrap_or("").to_string(),
                        Value::String(s) => s.clone(),
                        _ => String::new(),
                    };
                    Some((m["id"].as_str()?.to_string(), status))
                })
                .collect()
        })
        .unwrap_or_default())
}

fn unload(inner: &Inner, id: &str) {
    if let Some(c) = &inner.cfg.slots {
        c.forget(id);
    }
    let _ = router_post(inner, "/models/unload", &json!({"model": id}));
}

fn reap(inner: &Inner) {
    let now = Instant::now();
    let due: Vec<String> = {
        let mut keep = inner.keep.lock().unwrap_or_else(|e| e.into_inner());
        let due: Vec<String> = keep.iter().filter(|(_, k)| !k.forever && k.inflight == 0 && k.deadline.is_some_and(|d| d <= now)).map(|(id, _)| id.clone()).collect();
        for id in &due {
            keep.remove(id);
        }
        due
    };
    for id in due {
        unload(inner, &id);
    }
}

/// Marks a request on `id`; the guard sets the deadline when the request ends.
struct InFlight<'a> {
    inner: &'a Inner,
    id: String,
    keep: Option<Option<Duration>>,
}

impl<'a> InFlight<'a> {
    fn new(inner: &'a Inner, id: &str, requested: &Value) -> InFlight<'a> {
        inner.keep.lock().unwrap_or_else(|e| e.into_inner()).entry(id.into()).or_default().inflight += 1;
        InFlight { inner, id: id.into(), keep: keep_alive(requested) }
    }
}

impl Drop for InFlight<'_> {
    fn drop(&mut self) {
        let default = self.inner.cfg.keep_alive_default;
        let unload_now = {
            let mut keep = self.inner.keep.lock().unwrap_or_else(|e| e.into_inner());
            let k = keep.entry(self.id.clone()).or_default();
            k.inflight = k.inflight.saturating_sub(1);
            match self.keep {
                Some(None) => {
                    k.forever = true;
                    k.deadline = None;
                }
                Some(Some(d)) => {
                    k.deadline = Instant::now().checked_add(d);
                    k.forever = k.deadline.is_none();
                }
                None => {
                    if !k.forever {
                        k.deadline = default.and_then(|d| Instant::now().checked_add(d));
                        k.forever = k.deadline.is_none();
                    }
                }
            }
            let now = matches!(self.keep, Some(Some(d)) if d.is_zero()) && k.inflight == 0;
            if now {
                keep.remove(&self.id);
            }
            now
        };
        if unload_now {
            unload(self.inner, &self.id);
        }
    }
}

fn not_found(name: &str) -> Response {
    Response::error(404, &format!("model '{name}' not found"))
}

fn parse(req: &Request) -> Result<Value, Response> {
    if req.body.is_empty() {
        return Ok(json!({}));
    }
    serde_json::from_slice(&req.body).map_err(|e| Response::error(400, &format!("invalid JSON: {e}")))
}

/// The entry and files for a caller's model name.
fn model(inner: &Inner, name: &str) -> Result<Resolved, Response> {
    let e = inner.cfg.store.canonical(name, &inner.cfg.catalog).ok_or_else(|| not_found(name))?;
    inner.cfg.store.resolve(e).map_err(|_| not_found(name))
}

fn metadata(inner: &Inner, r: &Resolved) -> Option<Map<String, Value>> {
    let mut cache = inner.meta.lock().unwrap_or_else(|e| e.into_inner());
    cache.entry(r.model.clone()).or_insert_with(|| crate::gguf::metadata(&r.model).ok()).clone()
}

fn capabilities(inner: &Inner, r: &Resolved) -> Vec<&'static str> {
    if r.entry.embedding {
        return vec!["embedding"];
    }
    let template = metadata(inner, r).and_then(|m| m.get("tokenizer.chat_template").and_then(Value::as_str).map(str::to_string));
    let chat = matches!(r.entry.role, Role::Light | Role::Medium | Role::Heavy);
    let mut caps = vec!["completion"];
    if template.as_deref().map_or(chat, |t| t.contains("tools")) {
        caps.push("tools");
    }
    if template.as_deref().map_or(chat, |t| t.contains("<think>")) {
        caps.push("thinking");
    }
    if r.projector.is_some() {
        caps.push("vision");
    }
    caps
}

fn modified_at(r: &Resolved) -> String {
    let t = std::fs::metadata(&r.model).and_then(|m| m.modified()).unwrap_or(SystemTime::UNIX_EPOCH);
    let d = t.duration_since(SystemTime::UNIX_EPOCH).unwrap_or_default();
    translate::rfc3339(d.as_secs() as i64, d.subsec_nanos())
}

fn details(inner: &Inner, r: &Resolved) -> Value {
    let family = metadata(inner, r).and_then(|m| m.get("general.architecture").and_then(Value::as_str).map(str::to_string)).unwrap_or_default();
    json!({"parent_model": "", "format": "gguf", "family": family, "families": [family], "parameter_size": "", "quantization_level": "Q4_K_M"})
}

fn tag_of(inner: &Inner, name: &str, r: &Resolved) -> Value {
    json!({"name": name, "model": name, "modified_at": modified_at(r), "size": r.size, "digest": r.entry.manifest_digest, "details": details(inner, r)})
}

fn tags(inner: &Inner) -> Response {
    let mut models = vec![];
    for e in &inner.cfg.catalog.entries {
        if let Ok(r) = inner.cfg.store.resolve(e) {
            models.push(tag_of(inner, &e.name, &r));
        }
    }
    for (alias, target) in inner.cfg.store.aliases() {
        if let Some(r) = target.as_str().and_then(|t| inner.cfg.catalog.find(t)).and_then(|e| inner.cfg.store.resolve(e).ok()) {
            models.push(tag_of(inner, &alias, &r));
        }
    }
    Response::json(200, &json!({"models": models}))
}

fn ps(inner: &Inner) -> Response {
    let loaded = match router_models(inner) {
        Ok(m) => m,
        Err(e) => return Response::error(500, &e),
    };
    let keep = inner.keep.lock().unwrap_or_else(|e| e.into_inner()).clone();
    let mut models = vec![];
    for (id, status) in loaded {
        if status != "loaded" && status != "sleeping" {
            continue;
        }
        let Some(e) = inner.cfg.catalog.entries.iter().find(|e| e.router_id() == id) else { continue };
        let Ok(r) = inner.cfg.store.resolve(e) else { continue };
        let kv = metadata(inner, &r).and_then(|m| crate::gguf::kv_bytes_per_token(&m)).unwrap_or(0) * u64::from(e.ctx);
        let expires = match keep.get(&id) {
            Some(k) if k.forever => "2318-01-01T00:00:00.000000000Z".to_string(),
            Some(Keep { deadline: Some(d), .. }) => {
                let left = d.saturating_duration_since(Instant::now());
                let at = SystemTime::now() + left;
                let d = at.duration_since(SystemTime::UNIX_EPOCH).unwrap_or_default();
                translate::rfc3339(d.as_secs() as i64, d.subsec_nanos())
            }
            _ => translate::now_rfc3339(),
        };
        let mut m = tag_of(inner, &e.name, &r);
        m["size"] = json!(r.size + kv);
        m["size_vram"] = json!(r.size + kv);
        m["expires_at"] = json!(expires);
        m["context_length"] = json!(e.ctx);
        models.push(m);
    }
    Response::json(200, &json!({"models": models}))
}

fn show(inner: &Inner, body: &Value) -> Response {
    let name = body["model"].as_str().or_else(|| body["name"].as_str()).unwrap_or("");
    let r = match model(inner, name) {
        Ok(r) => r,
        Err(resp) => return resp,
    };
    let parameters: Vec<String> = r.params.iter().map(|(k, v)| format!("{k:<30} {v}")).collect();
    let arch = metadata(inner, &r).and_then(|m| m.get("general.architecture").and_then(Value::as_str).map(str::to_string)).unwrap_or_default();
    let mut info = Map::new();
    info.insert("general.architecture".into(), json!(arch));
    info.insert(format!("{arch}.context_length"), json!(r.entry.ctx));
    Response::json(
        200,
        &json!({
            "modelfile": "", "parameters": parameters.join("\n"), "template": "", "license": "",
            "details": details(inner, &r), "model_info": info, "capabilities": capabilities(inner, &r),
            "modified_at": modified_at(&r),
        }),
    )
}

/// Waits until the router reports `id` loaded (Ollama's preload answers after the load).
fn load(inner: &Inner, id: &str) -> Result<(), String> {
    if let Some(c) = &inner.cfg.slots {
        c.forget(id);
    }
    let (status, body) = router_post(inner, "/models/load", &json!({"model": id}))?;
    if status != 200 {
        let text = String::from_utf8_lossy(&body).to_string();
        if !text.contains("already") {
            return Err(format!("llama-server could not load {id}: {text}"));
        }
    }
    let t = Instant::now();
    while t.elapsed() < inner.cfg.load_timeout {
        match router_models(inner)?.into_iter().find(|(m, _)| m == id).map(|(_, s)| s) {
            Some(s) if s == "loaded" => return Ok(()),
            Some(s) if s == "failed" || s == "error" => return Err(format!("llama-server failed to load {id}")),
            _ => std::thread::sleep(Duration::from_millis(250)),
        }
    }
    Err(format!("{id} not loaded after {:?}", inner.cfg.load_timeout))
}

fn upstream_error(status: u16, body: &[u8]) -> Response {
    let v: Value = serde_json::from_slice(body).unwrap_or(Value::Null);
    let msg = v["error"]["message"].as_str().or_else(|| v["error"].as_str()).map(str::to_string).unwrap_or_else(|| String::from_utf8_lossy(body).to_string());
    Response::error(if status == 400 || status == 404 { status } else { 500 }, &msg)
}

/// `/api/chat` and `/api/generate`.
fn complete(inner: &Arc<Inner>, body: Value, mode: Mode) -> Response {
    let name = body["model"].as_str().unwrap_or("").to_string();
    let r = match model(inner, &name) {
        Ok(r) => r,
        Err(resp) => return resp,
    };
    if r.entry.embedding {
        return Response::error(400, &format!("\"{name}\" does not support {}", if mode == Mode::Chat { "chat" } else { "generate" }));
    }
    let id = r.entry.router_id();
    let empty = match mode {
        Mode::Chat => body["messages"].as_array().is_none_or(|m| m.is_empty()),
        Mode::Generate => body["prompt"].as_str().is_none_or(str::is_empty) && body["images"].as_array().is_none_or(|i| i.is_empty()),
    };
    if empty {
        // A preload, or with keep_alive 0 an unload (Ollama's own conventions).
        let unloading = matches!(keep_alive(&body["keep_alive"]), Some(Some(d)) if d.is_zero());
        let reason = if unloading {
            inner.keep.lock().unwrap_or_else(|e| e.into_inner()).remove(&id);
            unload(inner, &id);
            "unload"
        } else {
            let guard = InFlight::new(inner, &id, &body["keep_alive"]);
            if let Err(e) = load(inner, &id) {
                drop(guard);
                return Response::error(500, &e);
            }
            drop(guard);
            "load"
        };
        let mut f = json!({"model": name, "created_at": translate::now_rfc3339(), "done": true, "done_reason": reason});
        match mode {
            Mode::Chat => f["message"] = json!({"role": "assistant", "content": ""}),
            Mode::Generate => f["response"] = json!(""),
        }
        return Response::json(200, &f);
    }
    let request = match mode {
        Mode::Chat => translate::chat_request(&body, &r.params, &id),
        Mode::Generate => translate::generate_request(&body, &r.params, &id),
    };
    let request = match request {
        Ok(v) => v,
        Err(e) => return Response::error(400, &e),
    };
    let streaming = request["stream"] == true;
    let guard = InFlight::new(inner, &id, &body["keep_alive"]);
    // The chat this request continues; its saved slot is restored if the model holds another one.
    let chat = match (&inner.cfg.slots, mode) {
        (Some(c), Mode::Chat) => slots::prefix_key(&id, &request).map(|k| (c.clone(), k)),
        _ => None,
    };
    if let Some((c, key)) = &chat {
        if let Some(what) = c.before(inner.cfg.router_port, &id, key) {
            eprintln!("[earendel-engine] {what}");
        }
    }
    let mut up = match router_call(inner, "POST", "/v1/chat/completions", Some(request.to_string().as_bytes()), None) {
        Ok(u) => u,
        Err(e) => return Response::error(500, &format!("llama-server: {e}")),
    };
    if up.status != 200 {
        let status = up.status;
        let b = up.read_all().unwrap_or_default();
        return upstream_error(status, &b);
    }
    if !streaming {
        let b = match up.read_all() {
            Ok(b) => b,
            Err(e) => return Response::error(500, &e.to_string()),
        };
        drop(guard);
        let v: Value = match serde_json::from_slice(&b) {
            Ok(v) => v,
            Err(e) => return Response::error(500, &format!("llama-server answered something that is not JSON: {e}")),
        };
        let mut s = Stream::new(&name, mode);
        s.push(&v);
        save_slot(&inner.cfg, &id, &chat, prompt_tokens(&v));
        return Response::json(200, &s.response());
    }
    let inner = inner.clone();
    drop(guard);
    Response::stream(
        "application/x-ndjson",
        Box::new(move |out| {
            let _guard = InFlight::new(&inner, &id, &body["keep_alive"]);
            let mut s = Stream::new(&name, mode);
            let mut prompt = 0;
            loop {
                let line = match up.line() {
                    Ok(Some(l)) => l,
                    Ok(None) => break,
                    Err(e) => {
                        return out.send(format!("{}\n", json!({"error": format!("llama-server stream ended: {e}")})).as_bytes());
                    }
                };
                let Some(data) = line.strip_prefix("data:").map(str::trim) else { continue };
                if data == "[DONE]" {
                    break;
                }
                let Ok(v) = serde_json::from_str::<Value>(data) else { continue };
                prompt = prompt_tokens(&v).max(prompt);
                if let Some(err) = v.get("error") {
                    let msg = err["message"].as_str().map(str::to_string).unwrap_or_else(|| err.to_string());
                    return out.send(format!("{}\n", json!({"error": msg})).as_bytes());
                }
                for f in s.push(&v) {
                    out.send(format!("{f}\n").as_bytes())?;
                }
            }
            out.send(format!("{}\n", s.finish()).as_bytes())?;
            // After the last frame: the caller has the answer while the slot is written.
            save_slot(&inner.cfg, &id, &chat, prompt);
            Ok(())
        }),
    )
}

/// The whole prompt of an answer: tokens processed plus tokens taken from the cache.
fn prompt_tokens(v: &Value) -> i64 {
    let t = &v["timings"];
    match (t["prompt_n"].as_i64(), t["cache_n"].as_i64()) {
        (None, None) => v["usage"]["prompt_tokens"].as_i64().unwrap_or(0),
        (p, c) => p.unwrap_or(0) + c.unwrap_or(0),
    }
}

fn save_slot(cfg: &FacadeConfig, id: &str, chat: &Option<(Arc<SlotCache>, String)>, prompt: i64) {
    if let Some((c, key)) = chat {
        if let Some(what) = c.after(cfg.router_port, id, key, prompt) {
            eprintln!("[earendel-engine] {what}");
        }
    }
}

fn embed(inner: &Inner, body: &Value, legacy: bool) -> Response {
    let name = body["model"].as_str().unwrap_or("");
    let r = match model(inner, name) {
        Ok(r) => r,
        Err(resp) => return resp,
    };
    let id = r.entry.router_id();
    let request = match translate::embed_request(body, &id) {
        Ok(v) => v,
        Err(e) => return Response::error(400, &e),
    };
    let _guard = InFlight::new(inner, &id, &body["keep_alive"]);
    match router_post(inner, "/v1/embeddings", &request) {
        Ok((200, b)) => match serde_json::from_slice::<Value>(&b) {
            Ok(v) => Response::json(200, &translate::embed_response(&v, name, legacy)),
            Err(e) => Response::error(500, &e.to_string()),
        },
        Ok((status, b)) => upstream_error(status, &b),
        Err(e) => Response::error(500, &e),
    }
}

fn models_changed(inner: &Inner) {
    if let Some(f) = &inner.cfg.on_models_changed {
        f();
    }
}

fn pull(inner: &Arc<Inner>, body: &Value) -> Response {
    let name = body["model"].as_str().or_else(|| body["name"].as_str()).unwrap_or("").to_string();
    let Some(entry) = inner.cfg.store.canonical(&name, &inner.cfg.catalog).cloned() else {
        return Response::error(400, &format!("pull model manifest: {name} is not one of Earendel's pinned models"));
    };
    let inner = inner.clone();
    if body["stream"] == false {
        let result = crate::pull::pull(&entry, &inner.cfg.store, &inner.cfg.registry, &mut |_| {});
        if result.is_ok() {
            models_changed(&inner);
        }
        return match result {
            Ok(()) => Response::json(200, &json!({"status": "success"})),
            Err(e) => Response::error(500, &e),
        };
    }
    Response::stream(
        "application/x-ndjson",
        Box::new(move |out| {
            let mut send_err = None;
            let result = crate::pull::pull(&entry, &inner.cfg.store, &inner.cfg.registry, &mut |ev| {
                if send_err.is_none() {
                    if let Err(e) = out.send(format!("{ev}\n").as_bytes()) {
                        send_err = Some(e);
                    }
                }
            });
            if let Some(e) = send_err {
                return Err(e);
            }
            match result {
                Ok(()) => {
                    models_changed(&inner);
                    Ok(())
                }
                Err(e) => out.send(format!("{}\n", json!({"error": e})).as_bytes()),
            }
        }),
    )
}

/// `/v1/*` (OpenAI-compatible clients): the model name rewritten to the router's id.
fn passthrough(inner: &Inner, req: &Request) -> Response {
    if req.method == "GET" && req.path() == "/v1/models" {
        let data: Vec<Value> = inner
            .cfg
            .catalog
            .entries
            .iter()
            .filter(|e| inner.cfg.store.resolve(e).is_ok())
            .map(|e| json!({"id": e.name, "object": "model", "created": 0, "owned_by": "earendel"}))
            .collect();
        return Response::json(200, &json!({"object": "list", "data": data}));
    }
    let mut body = req.body.clone();
    let mut id = None;
    if let Ok(mut v) = serde_json::from_slice::<Value>(&req.body) {
        if let Some(name) = v["model"].as_str().map(str::to_string) {
            match model(inner, &name) {
                Ok(r) => {
                    let rid = r.entry.router_id();
                    v["model"] = json!(rid);
                    id = Some(rid);
                    body = v.to_string().into_bytes();
                }
                Err(resp) => return resp,
            }
        }
    }
    let guard = id.as_ref().map(|i| InFlight::new(inner, i, &Value::Null));
    let mut up = match router_call(inner, &req.method, &req.target, (!body.is_empty()).then_some(&body[..]), None) {
        Ok(u) => u,
        Err(e) => return Response::error(500, &format!("llama-server: {e}")),
    };
    let ctype = up.header("content-type").unwrap_or("application/json").to_string();
    let status = up.status;
    if !ctype.contains("event-stream") {
        let b = up.read_all().unwrap_or_default();
        drop(guard);
        return Response::raw(status, &ctype, b);
    }
    drop(guard);
    let mut resp = Response::stream(
        &ctype,
        Box::new(move |out| {
            let mut buf = vec![0u8; 16 * 1024];
            loop {
                let n = up.read(&mut buf)?;
                if n == 0 {
                    return Ok(());
                }
                out.send(&buf[..n])?;
            }
        }),
    );
    resp.status = status;
    resp
}

fn engine_status(inner: &Inner) -> Response {
    let models: Vec<Value> = inner
        .cfg
        .catalog
        .entries
        .iter()
        .map(|e: &Entry| match inner.cfg.store.resolve(e) {
            Ok(r) => json!({"name": e.name, "role": e.role.as_str(), "ctx": e.ctx, "origin": r.origin.as_str(), "model": r.model, "projector": r.projector}),
            Err(why) => json!({"name": e.name, "role": e.role.as_str(), "missing": why}),
        })
        .collect();
    let supervisor = inner.cfg.status.as_ref().map(|f| f()).unwrap_or(Value::Null);
    Response::json(200, &json!({"engine": "embedded", "llama_cpp": crate::LLAMA_CPP_RELEASE, "router_port": inner.cfg.router_port, "supervisor": supervisor, "models": models}))
}

/// The host part of a `Host` header or an origin's authority, without port or brackets.
fn host_name(authority: &str) -> String {
    let a = authority.trim().to_ascii_lowercase();
    if let Some(rest) = a.strip_prefix('[') {
        return rest.split(']').next().unwrap_or("").to_string();
    }
    a.rsplit_once(':').filter(|(_, p)| p.bytes().all(|b| b.is_ascii_digit())).map(|(h, _)| h.to_string()).unwrap_or(a)
}

fn local_name(h: &str) -> bool {
    matches!(h, "127.0.0.1" | "localhost" | "::1" | "0.0.0.0")
}

/// Ollama's own protection against web pages (DNS rebinding, cross-site requests): the `Host`
/// must be a loopback name (or Docker's `host.docker.internal`, how Open WebUI reaches it), and
/// an `Origin`, when a browser sends one, must be a loopback page or an app scheme.
fn allowed(req: &Request) -> bool {
    if let Some(host) = req.header("host") {
        let h = host_name(host);
        if !local_name(&h) && h != "host.docker.internal" {
            return false;
        }
    }
    match req.header("origin") {
        None => true,
        Some(o) => {
            let o = o.trim().to_ascii_lowercase();
            if ["app://", "file://", "tauri://", "vscode-webview://"].iter().any(|p| o.starts_with(p)) {
                return true;
            }
            match o.strip_prefix("http://").or_else(|| o.strip_prefix("https://")) {
                Some(authority) => local_name(&host_name(authority.split('/').next().unwrap_or(""))),
                None => false,
            }
        }
    }
}

fn handle(inner: &Arc<Inner>, req: Request) -> Response {
    if !allowed(&req) {
        return Response::error(403, "forbidden: this address serves only Earendel on this Mac");
    }
    let body = match (req.method.as_str(), req.path()) {
        ("POST", _) | ("DELETE", _) => match parse(&req) {
            Ok(v) => v,
            Err(resp) => return resp,
        },
        _ => Value::Null,
    };
    match (req.method.as_str(), req.path()) {
        ("GET" | "HEAD", "/") => Response::raw(200, "text/plain; charset=utf-8", b"Ollama is running".to_vec()),
        ("GET", "/api/version") => Response::json(200, &json!({"version": OLLAMA_API_VERSION, "engine": format!("llama.cpp {}", crate::LLAMA_CPP_RELEASE)})),
        ("GET", "/api/tags") => tags(inner),
        ("GET", "/api/ps") => ps(inner),
        ("POST", "/api/show") => show(inner, &body),
        ("POST", "/api/chat") => complete(inner, body, Mode::Chat),
        ("POST", "/api/generate") => complete(inner, body, Mode::Generate),
        ("POST", "/api/embed") => embed(inner, &body, false),
        ("POST", "/api/embeddings") => embed(inner, &body, true),
        ("POST", "/api/pull") => pull(inner, &body),
        ("POST", "/api/copy") => {
            let (s, d) = (body["source"].as_str().unwrap_or(""), body["destination"].as_str().unwrap_or(""));
            match inner.cfg.store.copy(s, d, &inner.cfg.catalog) {
                Ok(()) => Response::raw(200, "application/json", vec![]),
                Err(e) => Response::error(404, &e),
            }
        }
        ("DELETE", "/api/delete") => {
            let name = body["model"].as_str().or_else(|| body["name"].as_str()).unwrap_or("");
            match inner.cfg.store.delete(name, &inner.cfg.catalog) {
                Ok(()) => Response::raw(200, "application/json", vec![]),
                Err(e) => Response::error(if e.contains("not found") { 404 } else { 400 }, &e),
            }
        }
        ("GET", "/earendel/engine") => engine_status(inner),
        (_, p) if p.starts_with("/v1/") => passthrough(inner, &req),
        (_, p) if p.starts_with("/api/") => Response::error(501, &format!("{p} is not served by Earendel's embedded engine")),
        _ => Response::error(404, "not found"),
    }
}

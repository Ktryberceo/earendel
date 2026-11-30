//! `ModelProxy`: loopback HTTP proxy to Ollama that admits only `PROXY_ROUTES` for the pinned
//! model.
//!
//! With thinking=False (the host policy Earendel's own actors use) it also turns
//! model thinking off on every inference request, whatever the agent sends: Ollama's
//! OpenAI-compatible routes ignore think:false and otherwise reason at length.
//!
//! The Python proxy is an `asyncio.start_server` on the host's loop; here the server runs on its
//! own thread with a current-thread tokio runtime, so it serves while the job (or the bridge
//! caller) blocks. Parsing follows the Python code and asyncio's `StreamReader` exactly: the head
//! is `readuntil(b'\r\n\r\n')` under the 64 KiB limit, decoded as ISO-8859-1; the rewritten
//! request is that text encoded as UTF-8; every error in a connection closes it without a reply,
//! as the handler's `except (ValueError, OSError, IncompleteReadError, LimitOverrunError)` and the
//! uncaught ones (a non-dict JSON body, a non-mapping `reasoning`) do.

use super::{AGENT_CONTEXT_TOKENS, PROXY_BODY_BYTES, PROXY_ROUTES};
use crate::jobs_py as py;
use earendel_core::developer_context::pyobj;
use pycompat::json::Dumps;
use serde_json::{json, Map, Value};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream};

/// asyncio's `StreamReader` default limit.
const LIMIT: usize = 64 * 1024;
const INFERENCE: [&str; 3] = ["/v1/chat/completions", "/v1/responses", "/api/chat"];

/// Test tooling sets this: the bridge never opens the engine's live ports (other sessions' model
/// jobs use them, earendel-address `live_ports`) unless `EARENDEL_BRIDGE_ALLOW_OLLAMA=1`.
pub static BRIDGE: AtomicBool = AtomicBool::new(false);

fn upstream_refused(port: u16) -> bool {
    BRIDGE.load(Ordering::Relaxed) && earendel_address::is_live(port) && std::env::var("EARENDEL_BRIDGE_ALLOW_OLLAMA").as_deref() != Ok("1")
}

#[derive(Default)]
struct Counters {
    refused: Vec<String>,
    requests: Vec<(String, i64)>,
}

struct Config {
    model: Value,
    upstream_port: u16,
    thinking: bool,
    counters: Mutex<Counters>,
}

pub struct ModelProxy {
    config: Arc<Config>,
    port: u16,
    shutdown: Mutex<Option<tokio::sync::oneshot::Sender<()>>>,
    thread: Mutex<Option<std::thread::JoinHandle<()>>>,
}

impl ModelProxy {
    /// `await ModelProxy(model, upstream_port, thinking).start()`
    pub fn start(model: Value, upstream_port: u16, thinking: bool) -> std::io::Result<ModelProxy> {
        let listener = std::net::TcpListener::bind("127.0.0.1:0")?;
        listener.set_nonblocking(true)?;
        let port = listener.local_addr()?.port();
        let config = Arc::new(Config { model, upstream_port, thinking, counters: Mutex::default() });
        let (tx, rx) = tokio::sync::oneshot::channel();
        let served = config.clone();
        // Deep JSON bodies (9,997 levels decode, as in CPython) recurse in the parser and writer.
        let thread = std::thread::Builder::new().name("earendel-model-proxy".into()).stack_size(512 << 20).spawn(move || {
            let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().expect("tokio runtime");
            runtime.block_on(serve(listener, served, rx));
        })?;
        Ok(ModelProxy { config, port, shutdown: Mutex::new(Some(tx)), thread: Mutex::new(Some(thread)) })
    }

    pub fn port(&self) -> u16 {
        self.port
    }

    /// `proxy.refused`
    pub fn refused(&self) -> Vec<String> {
        self.config.counters.lock().unwrap_or_else(|e| e.into_inner()).refused.clone()
    }

    /// `proxy.requests` in insertion order.
    pub fn requests(&self) -> Vec<(String, i64)> {
        self.config.counters.lock().unwrap_or_else(|e| e.into_inner()).requests.clone()
    }

    pub fn model(&self) -> &Value {
        &self.config.model
    }
    pub fn upstream_port(&self) -> u16 {
        self.config.upstream_port
    }
    pub fn thinking(&self) -> bool {
        self.config.thinking
    }

    /// Stop at once: closing in-flight upstream streams makes Ollama cancel the
    /// generation, so an abandoned agent request cannot hold the single model slot.
    pub fn close(&self) {
        if let Some(tx) = self.shutdown.lock().unwrap_or_else(|e| e.into_inner()).take() {
            let _ = tx.send(());
        }
        if let Some(thread) = self.thread.lock().unwrap_or_else(|e| e.into_inner()).take() {
            let _ = thread.join();
        }
    }
}

impl Drop for ModelProxy {
    fn drop(&mut self) {
        self.close();
    }
}

async fn serve(listener: std::net::TcpListener, config: Arc<Config>, mut shutdown: tokio::sync::oneshot::Receiver<()>) {
    let Ok(listener) = TcpListener::from_std(listener) else { return };
    let mut connections = tokio::task::JoinSet::new();
    loop {
        tokio::select! {
            _ = &mut shutdown => break,
            accepted = listener.accept() => {
                if let Ok((stream, _)) = accepted {
                    connections.spawn(handle(stream, config.clone()));
                }
            }
            Some(_) = connections.join_next(), if !connections.is_empty() => {}
        }
    }
    // server.close(); every open stream closed; wait_closed() at most 5 s.
    drop(listener);
    connections.abort_all();
    let _ = tokio::time::timeout(Duration::from_secs(5), async { while connections.join_next().await.is_some() {} }).await;
}

/// The connection ended without a reply (the handler's `except ...: pass`).
struct Quiet;

impl From<std::io::Error> for Quiet {
    fn from(_: std::io::Error) -> Quiet {
        Quiet
    }
}

async fn handle(mut client: TcpStream, config: Arc<Config>) {
    let _ = exchange(&mut client, &config).await;
    let _ = client.flush().await;
}

fn refuse_bytes(config: &Config, status: u16, reason: &str) -> Vec<u8> {
    config.counters.lock().unwrap_or_else(|e| e.into_inner()).refused.push(reason.to_string());
    let body = format!("{{\"error\": \"earendel_proxy_{reason}\"}}");
    let mut out = format!("HTTP/1.1 {status} Refused\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", body.len()).into_bytes();
    out.extend_from_slice(body.as_bytes());
    out
}

async fn refuse(client: &mut TcpStream, config: &Config, status: u16, reason: &str) -> Result<(), Quiet> {
    let data = refuse_bytes(config, status, reason);
    client.write_all(&data).await?;
    Ok(())
}

/// `reader.readuntil(b'\r\n\r\n')` with asyncio's limit: the head and what followed it.
async fn read_head(client: &mut TcpStream) -> Result<(Vec<u8>, Vec<u8>), Quiet> {
    let mut buffer = Vec::new();
    let mut offset = 0usize;
    let mut chunk = vec![0u8; 256 * 1024];
    loop {
        if buffer.len() >= offset + 4 {
            if let Some(at) = buffer[offset..].windows(4).position(|w| w == b"\r\n\r\n") {
                let isep = offset + at;
                if isep > LIMIT {
                    return Err(Quiet);
                }
                let rest = buffer.split_off(isep + 4);
                return Ok((buffer, rest));
            }
            offset = buffer.len() + 1 - 4;
            if offset > LIMIT {
                return Err(Quiet);
            }
        }
        let n = client.read(&mut chunk).await?;
        if n == 0 {
            return Err(Quiet);
        }
        buffer.extend_from_slice(&chunk[..n]);
    }
}

/// `reader.readexactly(n)` after the head.
async fn read_exactly(client: &mut TcpStream, mut rest: Vec<u8>, n: usize) -> Result<Vec<u8>, Quiet> {
    let mut chunk = vec![0u8; 256 * 1024];
    while rest.len() < n {
        let got = client.read(&mut chunk).await?;
        if got == 0 {
            return Err(Quiet);
        }
        rest.extend_from_slice(&chunk[..got]);
    }
    rest.truncate(n);
    Ok(rest)
}

/// `int(text)` for a `str` (Python 3.12): surrounding whitespace, a sign, decimal digits with
/// single underscores between them, at most 4300 digits.
pub fn py_int(text: &str) -> Option<i128> {
    let t = pycompat::text::strip(text);
    let (negative, digits) = match t.chars().next() {
        Some('-') => (true, &t[1..]),
        Some('+') => (false, &t[1..]),
        _ => (false, t),
    };
    if digits.is_empty() || digits.starts_with('_') || digits.ends_with('_') || digits.contains("__") {
        return None;
    }
    let mut value: i128 = 0;
    let mut count = 0usize;
    for c in digits.chars() {
        if c == '_' {
            continue;
        }
        if !pycompat::text::is_decimal(c) {
            return None;
        }
        count += 1;
        value = value.saturating_mul(10).saturating_add(digit_value(c) as i128);
    }
    if count > 4300 {
        return None;
    }
    Some(if negative { -value } else { value })
}

fn digit_value(c: char) -> u32 {
    let code = c as u32;
    let mut start = code;
    while start > 0 && char::from_u32(start - 1).is_some_and(pycompat::text::is_decimal) && code - (start - 1) < 100 {
        start -= 1;
    }
    (code - start) % 10
}

/// `d.get(key)` on a dict in either form.
fn dict_get<'a>(v: &'a Value, key: &str) -> Option<&'a Value> {
    match pyobj::kind(v) {
        None => v.as_object()?.get(key),
        Some("dict") => v["items"].as_array()?.iter().rev().find(|pair| pair[0].as_str() == Some(key)).map(|pair| &pair[1]),
        _ => None,
    }
}

/// Go's `bytes.EqualFold` for the ASCII names below: ASCII case, plus U+212A (Kelvin) for `k`
/// and U+017F (long s) for `s`, the only other members of those letters' fold orbits.
fn go_fold(text: &str) -> String {
    text.chars()
        .map(|c| match c {
            '\u{212a}' => 'k',
            '\u{17f}' => 's',
            c => c.to_ascii_lowercase(),
        })
        .collect()
}

const CONTROLLED: [&str; 5] = ["model", "name", "think", "reasoning_effort", "reasoning"];

/// The keys of a dict in either form (a tagged key with a lone surrogate never folds to ASCII).
fn keys(v: &Value) -> Vec<String> {
    match pyobj::kind(v) {
        None => v.as_object().map(|m| m.keys().cloned().collect()).unwrap_or_default(),
        _ => v["items"].as_array().map(|items| items.iter().filter_map(|pair| pair[0].as_str().map(String::from)).collect()).unwrap_or_default(),
    }
}

fn variant(keys: &[String], names: &[&str]) -> bool {
    keys.iter().any(|key| names.iter().any(|name| key != name && go_fold(key) == *name))
}

/// A key Ollama would read as a controlled field but this proxy would not (top level, and
/// `effort` inside `reasoning`).
pub fn ambiguous(value: &Value) -> bool {
    if variant(&keys(value), &CONTROLLED) {
        return true;
    }
    match dict_get(value, "reasoning") {
        Some(reasoning) if pyobj::is_dict(reasoning) => variant(&keys(reasoning), &["effort"]),
        _ => false,
    }
}

/// `d[key] = value` keeping an existing key's place.
fn dict_set(v: &mut Value, key: &str, value: Value) {
    match pyobj::kind(v) {
        None => {
            if let Some(m) = v.as_object_mut() {
                m.insert(key.to_string(), value);
            }
        }
        _ => {
            if let Some(items) = v["items"].as_array_mut() {
                match items.iter_mut().find(|pair| pair[0].as_str() == Some(key)) {
                    Some(pair) => pair[1] = value,
                    None => items.push(json!([key, value])),
                }
            }
        }
    }
}

/// Python truthiness of a tagged value.
fn truthy(v: &Value) -> bool {
    match pyobj::kind(v) {
        Some("str") => !pyobj::py_str(v).map(|s| s.units().is_empty()).unwrap_or(true),
        Some("dict") | Some("tuple") | Some("set") => v["items"].as_array().is_some_and(|a| !a.is_empty()),
        Some("bytes") | Some("bytearray") => v["hex"].as_str().is_some_and(|h| !h.is_empty()),
        Some(_) => true,
        None => earendel_core::py::truthy(v),
    }
}

/// The request rewritten for Ollama, or `None` when it is refused or dropped.
async fn exchange(client: &mut TcpStream, config: &Config) -> Result<(), Quiet> {
    let (head, rest) = read_head(client).await?;
    let text: String = head.iter().map(|&b| b as char).collect();
    let lines: Vec<&str> = text.split("\r\n").collect();
    let first: Vec<&str> = lines[0].split(' ').collect();
    if first.len() < 2 {
        return Err(Quiet);
    }
    let (method, target) = (first[0], first[1]);
    let path = target.split_once('?').map(|(p, _)| p).unwrap_or(target);
    let mut headers: Vec<(String, String)> = Vec::new();
    for line in &lines[1..] {
        if let Some((key, value)) = line.split_once(':') {
            let key = pycompat::text::lower(pycompat::text::strip(key));
            let value = pycompat::text::strip(value).to_string();
            match headers.iter_mut().find(|(k, _)| *k == key) {
                Some(slot) => slot.1 = value,
                None => headers.push((key, value)),
            }
        }
    }
    let header = |name: &str| headers.iter().find(|(k, _)| k == name).map(|(_, v)| v.as_str());
    if !PROXY_ROUTES.contains(&(method, path)) {
        return refuse(client, config, 403, "route").await;
    }
    if pycompat::text::lower(header("transfer-encoding").unwrap_or("")).contains("chunked") {
        return refuse(client, config, 411, "chunked_request").await;
    }
    let raw_length = header("content-length").unwrap_or("0");
    let length = if raw_length.is_empty() { 0 } else { py_int(raw_length).ok_or(Quiet)? };
    if length > PROXY_BODY_BYTES {
        return refuse(client, config, 413, "body_size").await;
    }
    if length < 0 {
        return Err(Quiet);
    }
    let mut body = if length != 0 { read_exactly(client, rest, length as usize).await? } else { Vec::new() };
    if method == "POST" {
        let source: &[u8] = if body.is_empty() { b"{}" } else { &body };
        let mut value = pyobj::loads_bytes(source, &pyobj::Loads::default()).map_err(|_| Quiet)?;
        if !pyobj::is_dict(&value) {
            return Err(Quiet);
        }
        // D11 (stricter than Python): Ollama decodes with Go's encoding/json, which matches keys
        // case-insensitively (with Unicode simple folding: "thinK" is "think") and keeps the
        // last match. Measured (go1.27): {"model":"pinned","Model":"other"} runs "other", and
        // {"think":false,"Think":true} thinks. A body whose controlled keys could mean
        // something else to Ollama than to this check is refused.
        if ambiguous(&value) {
            return refuse(client, config, 403, "ambiguous_field").await;
        }
        let model = dict_get(&value, "model").or_else(|| dict_get(&value, "name")).cloned().unwrap_or(Value::Null);
        if !py::eq(&model, &config.model) {
            return refuse(client, config, 403, "model").await;
        }
        let context = crate::developer_tools::fallback_context(model.as_str().unwrap_or(""), AGENT_CONTEXT_TOKENS);
        if INFERENCE.contains(&path) && length > i128::from(context) * 4 {
            return refuse(client, config, 413, "context_size").await;
        }
        if !config.thinking && INFERENCE.contains(&path) {
            if path == "/v1/chat/completions" {
                dict_set(&mut value, "reasoning_effort", Value::String("none".into()));
            } else if path == "/v1/responses" {
                let current = dict_get(&value, "reasoning").cloned().unwrap_or(Value::Null);
                let mut merged = if truthy(&current) {
                    if !pyobj::is_dict(&current) {
                        return Err(Quiet);
                    }
                    current
                } else {
                    Value::Object(Map::new())
                };
                dict_set(&mut merged, "effort", Value::String("none".into()));
                dict_set(&mut value, "reasoning", merged);
            } else {
                dict_set(&mut value, "think", Value::Bool(false));
            }
            body = py::dumps(&value, &Dumps::new()).map_err(|_| Quiet)?.into_bytes();
        }
    }
    {
        let mut counters = config.counters.lock().unwrap_or_else(|e| e.into_inner());
        match counters.requests.iter_mut().find(|(p, _)| p == path) {
            Some(slot) => slot.1 += 1,
            None => counters.requests.push((path.to_string(), 1)),
        }
    }
    let dropped = ["connection", "keep-alive", "proxy-connection", "host", "content-length"];
    let mut kept: Vec<String> = lines[1..]
        .iter()
        .filter(|line| !line.is_empty() && !dropped.contains(&pycompat::text::lower(pycompat::text::strip(line.split(':').next().unwrap_or(line))).as_str()))
        .map(|line| line.to_string())
        .collect();
    kept.push(format!("Content-Length: {}", body.len()));
    let mut parts = vec![format!("{method} {target} HTTP/1.1"), format!("Host: 127.0.0.1:{}", config.upstream_port)];
    parts.extend(kept);
    parts.push("Connection: close".into());
    parts.push(String::new());
    parts.push(String::new());
    let mut request = parts.join("\r\n").into_bytes();
    request.extend_from_slice(&body);
    if upstream_refused(config.upstream_port) {
        return Err(Quiet);
    }
    let mut upstream = TcpStream::connect(("127.0.0.1", config.upstream_port)).await?;
    upstream.write_all(&request).await?;
    let mut chunk = vec![0u8; 65536];
    loop {
        let n = upstream.read(&mut chunk).await?;
        if n == 0 {
            break;
        }
        client.write_all(&chunk[..n]).await?;
    }
    Ok(())
}

//! One client connection (`handle`), the listener (`serve`) and the health payload.

use super::completion::handle_completion;
use super::http::{forward_response, read_body, read_head, reply_json, tunnel};
use super::services::{ControlIo, Reader, Sink, Writer};
use super::state::{lock, turn_busy, Host};
use super::turns::{cancel_turns, stop_provider, stop_window};
use super::view::{self, auth_from, dumps, header, header_map, is_upgrade, request_target, step_line, Headers};
use super::{monotonic, web, Fail, Res, HEALTH_TIMEOUT, MODULE_PATH, MODULE_VERSION, WINDOW_HEADER};
use crate::literal_input;
use earendel_core::py::{get, truthy};
use earendel_core::reasoning::{CANCELLED, EXPIRED, FAILED};
use serde_json::{json, Value};
use std::sync::Arc;
use tokio::net::tcp::OwnedReadHalf;
use tokio::net::{TcpListener, TcpStream};

/// `reasoning.PHASE_LABEL`
pub fn phase_label(phase: &str) -> &'static str {
    match phase {
        "inoltro" => "Invio la richiesta.",
        "attesa" => "In attesa della risposta.",
        "calcolo" => "Verifico il calcolo.",
        "strumento" => "Eseguo l'azione.",
        "pensiero" => "Sto ragionando.",
        "risposta" => "",
        "scaduta" => EXPIRED,
        "annullata" => CANCELLED,
        "fallita" => FAILED,
        "instradamento" => "Arc legge la richiesta e sceglie cosa fare.",
        _ => "",
    }
}

/// `reasoning.FILE_PHASE_LABEL`
pub fn file_phase_label(phase: &str) -> Option<&'static str> {
    Some(match phase {
        "inoltro" => "File: invio la richiesta al modello.",
        "attesa" => "File: il modello scrive il contenuto dell'allegato.",
        "pensiero" => "File: il modello sta ragionando sul contenuto.",
        "strumento" => "File: creo e verifico l'allegato.",
        _ => return None,
    })
}

fn or_empty(v: &Value) -> Value {
    if truthy(v) {
        v.clone()
    } else {
        json!("")
    }
}

/// `reasoning.progress_of(turn, now)`
pub fn progress_of(turn: &Value, now: f64, developer_progress: Option<Value>) -> Value {
    let started = get(turn, "started_at");
    let started = if truthy(started) { started.as_f64().unwrap_or(now) } else { now };
    let phase = or_empty(get(turn, "phase"));
    let notice = or_empty(get(turn, "notice"));
    let phase_text = phase.as_str().unwrap_or("");
    let label = if truthy(&notice) {
        ""
    } else {
        let file = if truthy(get(turn, "file_contract")) { file_phase_label(phase_text) } else { None };
        file.unwrap_or_else(|| phase_label(phase_text))
    };
    let limit = get(turn, "limit_s");
    let limit_s = if truthy(limit) { limit.as_f64().map(|l| l.trunc() as i64).or_else(|| limit.as_str().and_then(|s| web::py_int(s, 10)).map(|v| v as i64)).unwrap_or(0) } else { 0 };
    let mut out = serde_json::Map::new();
    if let Some(progress) = developer_progress.filter(truthy) {
        out.insert("developer_progress".into(), progress);
    }
    out.insert("kind".into(), or_empty(get(turn, "kind")));
    out.insert("phase".into(), phase.clone());
    out.insert("outcome".into(), or_empty(get(turn, "outcome")));
    out.insert("label".into(), json!(label));
    out.insert("route".into(), or_empty(get(turn, "route")));
    out.insert("route_source".into(), or_empty(get(turn, "route_source")));
    out.insert("notice".into(), notice);
    out.insert("elapsed_ms".into(), json!((((now - started) * 1000.0).trunc() as i64).max(0)));
    out.insert("limit_s".into(), json!(limit_s));
    Value::Object(out)
}

pub fn health_payload(host: &Host, upstream_ok: bool) -> (i64, Value) {
    let now = monotonic();
    let notice = {
        let last = lock(&host.last);
        if !last.notice.is_empty() && now - last.at < 45.0 {
            last.notice.clone()
        } else {
            String::new()
        }
    };
    let mut turns: Vec<Value> = host.routing_values().iter().map(|r| progress_of(r, now, None)).collect();
    for turn in host.active_values() {
        let progress = host.services.runtime.progress(&turn, now);
        let data = lock(&turn.data).clone();
        turns.push(progress_of(&data, now, progress));
    }
    (
        if upstream_ok { 200 } else { 503 },
        json!({
            "steps": host.step_ceiling,
            "upstream": upstream_ok,
            "version": MODULE_VERSION,
            "revision": host.revision,
            "diagnostics_storage_errors": host.diagnostics.errors(),
            "turns": turns,
            "notice": notice,
        }),
    )
}

fn text(v: &Value) -> String {
    String::from_utf8(dumps(v)).unwrap_or_default()
}

/// `re.fullmatch(r"[0-9a-fA-F-]{36}", value)`
fn window_ok(value: &str) -> bool {
    value.chars().count() == 36 && value.chars().all(|c| c.is_ascii_hexdigit() || c == '-')
}

async fn authenticated(host: &Host, headers: &Headers) -> Res<bool> {
    let ex = host.exchange("GET", "/api/v1/auths/", &auth_from(headers), None, 3.0).await?;
    Ok(ex.status == 200)
}

/// One request on one connection (always closed afterwards).
pub async fn handle(host: &Arc<Host>, reader: &Reader, writer: &Writer) {
    if let Err(error) = route(host, reader, writer).await {
        host.record(&step_line(0, error.name()));
        let _ = writer.write(&reply_json(502, &text(&json!({"detail": "Il modulo non ha raggiunto la chat."})))).await;
    }
}

async fn route(host: &Arc<Host>, shared: &Reader, writer: &Writer) -> Res<()> {
    let mut guard = shared.lock().await;
    let reader: &mut OwnedReadHalf = &mut guard;
    let (head, rest) = read_head(reader).await?;
    if head.is_empty() {
        return Ok(());
    }
    let head_text = head.text()?.to_string();
    let (method, path) = request_target(&head_text)?;
    let headers = header_map(&head_text);
    let route = web::path_of(&path)?;
    if route.starts_with("/earendel/projects") {
        drop(guard);
        let io = ControlIo { reader: shared.clone(), writer: writer.clone(), method, route, headers, rest };
        return host.services.sessions.handle_control(host, io).await;
    }
    if method == "GET" && route == "/earendel/models/heavy" {
        if !authenticated(host, &headers).await? {
            writer.write(&reply_json(403, "{}")).await?;
        } else {
            let query = web::urlparse(&path)?.query;
            let details = web::parse_qs_get(&query, "details") == Some(vec!["1".to_string()]);
            let host2 = host.clone();
            let value = tokio::task::spawn_blocking(move || host2.services.heavy.status(details)).await.map_err(|e| Fail::new("RuntimeError", e.to_string()))??;
            writer.write(&reply_json(200, &text(&value))).await?;
        }
        return Ok(());
    }
    if route.starts_with("/earendel/verification") {
        // Native controls use the authenticated local account; no CORS mutation.
        let auth = auth_from(&headers);
        if !authenticated(host, &headers).await? {
            writer.write(&reply_json(403, &text(&json!({"reason": "authentication_required"})))).await?;
        } else {
            let runner = &host.services.verification;
            let window = header(&headers, WINDOW_HEADER).to_string();
            if method == "GET" && route == "/earendel/verification" {
                writer.write(&reply_json(200, &text(&runner.status()))).await?;
            } else if method == "POST" && route == "/earendel/verification/start" && window_ok(&window) {
                let body = read_body(reader, &headers, rest).await?;
                let body = if body.is_empty() { b"{}".to_vec() } else { body };
                let profile = match view::loads_bytes(&body) {
                    Ok(v) if view::is_dict(&v) => v.get("profile").cloned().unwrap_or(json!("quick")),
                    Ok(_) => json!("invalid"),
                    Err(e) if e.is("ValueError") => json!("invalid"),
                    Err(e) => return Err(e),
                };
                let (code, result) = runner.start(host, &auth, &window, &profile).await;
                writer.write(&reply_json(code, &text(&result))).await?;
            } else if method == "POST" && (route == "/earendel/verification/stop" || route == "/earendel/verification/activity") {
                let permitted = route.ends_with("/activity") || json!(window) == runner.owner() || !runner.busy();
                if permitted {
                    let ok = runner.try_stop(if route.ends_with("/activity") { "user_activity" } else { "stop" }).await?;
                    writer.write(&reply_json(if ok { 200 } else { 503 }, &text(&json!({"stopped": ok})))).await?;
                } else {
                    writer.write(&reply_json(403, &text(&json!({"reason": "other_window"})))).await?;
                }
            } else {
                writer.write(&reply_json(404, "{}")).await?;
            }
        }
        return Ok(());
    }
    if method == "POST" && route == "/earendel/stop" {
        let window_id = header(&headers, WINDOW_HEADER).to_string();
        if !window_ok(&window_id) {
            writer.write(&reply_json(403, &text(&json!({"detail": "Missing window identity"})))).await?;
        } else {
            let runner = &host.services.verification;
            if runner.busy() && runner.owner() == json!(window_id) {
                runner.try_stop("window_closed").await?;
            }
            let result = stop_window(host, &window_id).await?;
            let ok = truthy(get(&result, "stopped"));
            writer.write(&reply_json(if ok { 200 } else { 502 }, &text(&result))).await?;
        }
        return Ok(());
    }
    if method == "GET" && route == MODULE_PATH {
        let up = host.exchange("GET", "/api/version", &Headers::new(), None, HEALTH_TIMEOUT).await?;
        let (code, payload) = health_payload(host, up.status == 200);
        writer.write(&reply_json(code, &text(&payload))).await?;
        return Ok(());
    }
    if is_upgrade(&headers) {
        let mut inner = writer.inner().lock().await;
        let Sink::Tcp(half) = &mut *inner else { return Err(Fail::new("OSError", "not a socket")) };
        let mut both = Joined { read: reader, write: half };
        return tunnel(&mut both, &head_text, &rest).await;
    }
    let body = read_body(reader, &headers, rest).await?;
    if let Some((kind, value)) = view::stop_target(&method, &path)? {
        let owned: Vec<_> = host
            .active_values()
            .into_iter()
            .filter(|t| {
                t.truthy("developer_contract")
                    && ((kind == "task" && t.provider_tasks().contains(&value)) || (kind == "chat" && t.get("chat_id") == json!(value)))
            })
            .collect();
        if !owned.is_empty() {
            let auth = Value::Object(auth_from(&headers));
            let window = json!(header(&headers, WINDOW_HEADER));
            if owned.iter().any(|t| t.get("auth") != auth || t.get("window_id") != window) {
                writer.write(&reply_json(403, &text(&json!({"detail": "Il progetto appartiene a un\u{2019}altra finestra."})))).await?;
            } else {
                cancel_turns(host, kind, &value);
                let results = super::turns::gather(owned.iter().map(|t| stop_provider(host, t)).collect()).await?;
                let all = results.iter().all(|r| *r);
                writer.write(&reply_json(if all { 200 } else { 503 }, &text(&json!({"status": all})))).await?;
            }
            return Ok(());
        }
        if kind == "task" && value.starts_with("earendel-project-") {
            writer.write(&reply_json(404, &text(&json!({"status": false})))).await?;
            return Ok(());
        }
        cancel_turns(host, kind, &value);
        host.record(&step_line(0, "stop"));
    }
    if method == "POST" && view::completion_path(&path)? {
        return handle_completion(host, writer, &path, &headers, body).await;
    }
    let asset = literal_input::asset_path(&route);
    let mut headers = headers;
    if asset != route || route == literal_input::CHUNK || header(&headers, "accept").contains("text/html") {
        // Transformed resources cannot use upstream conditional/cache validators.
        headers.retain(|k, _| k != "if-none-match" && k != "if-modified-since");
    }
    let forwarded_path = web::replace_first(&path, &route, &asset);
    let ex = host.exchange(&method, &forwarded_path, &headers, if body.is_empty() { None } else { Some(&body) }, super::CHAT_TIMEOUT).await?;
    let (status, mut response_headers, mut payload) = (ex.status, ex.headers, ex.payload);
    if method == "GET" && asset == literal_input::CHUNK && status == 200 {
        payload = literal_input::patch_chunk(&payload).map_err(super::fail_of_exc)?;
        response_headers.retain(|k, _| k != "etag" && k != "last-modified");
        response_headers.insert("cache-control".into(), json!("no-store"));
    }
    if method == "GET" && route == "/api/config" {
        payload = view::shown_name(&payload);
    } else if header(&response_headers, "content-type").contains("text/html") {
        payload = replace_all(&payload, b"<title>Open WebUI</title>", b"<title>earendel</title>");
        payload = literal_input::html(&payload);
        response_headers.retain(|k, _| k != "etag" && k != "last-modified");
        response_headers.insert("cache-control".into(), json!("no-store"));
    }
    let length = if method == "HEAD" { Some(response_headers.get("content-length").map(view::py_str).unwrap_or_else(|| "0".into())) } else { None };
    writer.write(&forward_response(status, &response_headers, &payload, length.as_deref())?).await
}

/// `bytes.replace(old, new)`
pub fn replace_all(data: &[u8], old: &[u8], new: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(data.len());
    let mut i = 0;
    while i < data.len() {
        if data[i..].starts_with(old) {
            out.extend_from_slice(new);
            i += old.len();
        } else {
            out.push(data[i]);
            i += 1;
        }
    }
    out
}

/// The connection's two halves as one stream for the tunnel.
struct Joined<'a> {
    read: &'a mut OwnedReadHalf,
    write: &'a mut tokio::net::tcp::OwnedWriteHalf,
}

impl tokio::io::AsyncRead for Joined<'_> {
    fn poll_read(mut self: std::pin::Pin<&mut Self>, cx: &mut std::task::Context<'_>, buf: &mut tokio::io::ReadBuf<'_>) -> std::task::Poll<std::io::Result<()>> {
        std::pin::Pin::new(&mut *self.read).poll_read(cx, buf)
    }
}

impl tokio::io::AsyncWrite for Joined<'_> {
    fn poll_write(mut self: std::pin::Pin<&mut Self>, cx: &mut std::task::Context<'_>, buf: &[u8]) -> std::task::Poll<std::io::Result<usize>> {
        std::pin::Pin::new(&mut *self.write).poll_write(cx, buf)
    }
    fn poll_flush(mut self: std::pin::Pin<&mut Self>, cx: &mut std::task::Context<'_>) -> std::task::Poll<std::io::Result<()>> {
        std::pin::Pin::new(&mut *self.write).poll_flush(cx)
    }
    fn poll_shutdown(mut self: std::pin::Pin<&mut Self>, cx: &mut std::task::Context<'_>) -> std::task::Poll<std::io::Result<()>> {
        std::pin::Pin::new(&mut *self.write).poll_shutdown(cx)
    }
}

/// Serve one accepted connection, then close it as `writer.close()` does (no half-close: the
/// socket closes at once, like Python's transport).
pub async fn connection(host: Arc<Host>, stream: TcpStream) {
    let (reader, write) = stream.into_split();
    let reader: Reader = Arc::new(tokio::sync::Mutex::new(reader));
    let writer = Writer::tcp(write);
    handle(&host, &reader, &writer).await;
    let half = {
        let mut inner = writer.inner().lock().await;
        std::mem::replace(&mut *inner, Sink::Buffer(Vec::new()))
    };
    if let (Sink::Tcp(write), Ok(reader)) = (half, Arc::try_unwrap(reader)) {
        if let Ok(stream) = reader.into_inner().reunite(write) {
            if let Ok(std) = stream.into_std() {
                drop(std);
            }
        }
    }
}

/// Bind the module's address, retrying while the previous instance lets it go (50 × 0.2 s).
pub async fn bind(address: (&str, u16)) -> Result<TcpListener, String> {
    let mut last_error = String::new();
    for _ in 0..50 {
        match TcpListener::bind(address).await {
            Ok(listener) => return Ok(listener),
            Err(error) => {
                last_error = error.to_string();
                tokio::time::sleep(std::time::Duration::from_millis(200)).await;
            }
        }
    }
    Err(format!("La porta {} è occupata. {last_error}", address.1))
}

/// `serve()`: prepare the sessions, load the route memo, listen, prune diagnostics every minute.
pub async fn serve(host: Arc<Host>, address: (&str, u16)) -> Result<(), String> {
    {
        let host2 = host.clone();
        tokio::task::spawn_blocking(move || host2.services.sessions.prepare()).await.map_err(|e| e.to_string())?.map_err(|e| e.to_string())?;
    }
    let routes = super::services::projects_dir();
    if routes.is_dir() {
        let file = routes.join(".earendel-routes.json");
        let mut memo = host.routes();
        let path = crate::chat_agent::load_routes(&file.to_string_lossy(), &mut memo);
        *lock(&host.routes) = memo;
        *lock(&host.routes_file) = Some(path);
    }
    let listener = bind(address).await?;
    host.record(&step_line(0, "ascolto"));
    let mut runtime = vec![("event".to_string(), crate::resident_model::io::value_to_val(&json!("runtime"))), ("session_id".to_string(), crate::resident_model::io::value_to_val(&json!(host.diagnostics.session)))];
    runtime.extend(host.diagnostics.identifiers());
    let _ = host.diagnostics.emit_pairs(runtime);
    let maintenance = {
        let host = host.clone();
        tokio::task::spawn_local(async move {
            loop {
                let host2 = host.clone();
                let _ = tokio::task::spawn_blocking(move || {
                    let _ = lock(&host2.diagnostics.store).prune(host2.diagnostics.seams.as_ref());
                })
                .await;
                tokio::time::sleep(std::time::Duration::from_secs(60)).await;
            }
        })
    };
    let _maintenance = maintenance;
    loop {
        match listener.accept().await {
            Ok((stream, _)) => {
                tokio::task::spawn_local(connection(host.clone(), stream));
            }
            Err(_) => {
                tokio::time::sleep(std::time::Duration::from_millis(10)).await;
            }
        }
    }
}

/// `turn_busy` for the developer runtime and the sessions adapter.
pub fn busy(turn: &super::state::TurnRef) -> bool {
    turn_busy(Some(turn))
}

//! Port of `scripts/developer_preview.py`: host-only frontend snapshot preview over retained
//! Workspace capabilities.
//!
//! "This module serves admitted text, never executes a project server or accepts a
//! caller-selected network target. A backend capability must belong to the same Workspace;
//! cross-workspace authority requires a separate host session contract."
//!
//! The Python server is `http.server.HTTPServer` with a `BaseHTTPRequestHandler` on the lease's
//! listener, one request at a time on one thread; [`http`] and [`client`] reproduce the CPython
//! 3.12 parsing and the bytes it writes (status line, `Server`, `Date`, the security headers).
//! Python's `ws._lock` is the workspace's own mutex ([`SharedWorkspace`]): the preview holds it
//! where Python holds the lock. One Rust addition: while it proxies, the preview also holds a
//! duplicate of the API listener, because in Rust `LoopbackLease::close` does not wait for the
//! workspace mutex as Python's `close` waits for `ws._lock`; the port therefore stays reserved
//! (it cannot be rebound to another listener) until the proxied exchange ends.

pub mod client;
pub mod http;

use std::io::Write;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Condvar, Mutex, MutexGuard};
use std::thread::JoinHandle;
use std::time::Duration;

use earendel_sandbox::leases::LoopbackLease;
use earendel_sandbox::sessions::LeaseBinding;
use earendel_sandbox::workspace::{Error as WsError, Row};
use earendel_sandbox::{Workspace, WorkspaceError, MAX_FILE_BYTES};
use serde_json::{json, Value};
use socket2::Socket;

use client::ClientError;
use http::{Message, Reader};

/// The owner's workspace and its lock (Python's `workspace._lock`).
pub type SharedWorkspace = Arc<Mutex<Workspace>>;

/// `_TYPES`
pub const TYPES: &[(&str, &str)] = &[
    (".html", "text/html; charset=utf-8"),
    (".css", "text/css; charset=utf-8"),
    (".js", "text/javascript; charset=utf-8"),
    (".mjs", "text/javascript; charset=utf-8"),
    (".json", "application/json; charset=utf-8"),
    (".txt", "text/plain; charset=utf-8"),
    (".svg", "image/svg+xml"),
];
/// `_MAX_REQUEST = 64 * 1024`
pub const MAX_REQUEST: i128 = 64 * 1024;
/// `_MAX_RESPONSE = 1024 * 1024`
pub const MAX_RESPONSE: usize = 1024 * 1024;
/// `_CSP`
pub const CSP: &str = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; object-src 'none'; frame-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; worker-src 'none'";

/// Socket timeout of a preview connection and of the proxied API connection (seconds).
const IO_SECONDS: u64 = 2;
/// Total lifetime of one preview connection (`threading.Timer(3, _close_connection)`).
const CONNECTION_SECONDS: u64 = 3;
/// Total lifetime of one proxied API exchange (`threading.Timer(2, expire)`).
const PROXY_SECONDS: u64 = 2;
/// `server.timeout = 0.1`: how often the serving thread re-validates its lease.
const POLL_MILLIS: i32 = 100;
/// `thread.join(timeout=4)` in `stop()`.
const STOP_SECONDS: u64 = 4;

/// What preview methods raise: `PreviewError(code)` (a `WorkspaceError` in Python), a
/// `WorkspaceError` or `OSError` from the workspace passed through.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum PreviewError {
    Preview(&'static str),
    Workspace(WsError),
}

impl PreviewError {
    pub fn code(&self) -> String {
        match self {
            PreviewError::Preview(code) => (*code).to_owned(),
            PreviewError::Workspace(error) => error.to_string(),
        }
    }
}

impl From<WsError> for PreviewError {
    fn from(error: WsError) -> Self {
        PreviewError::Workspace(error)
    }
}

impl From<WorkspaceError> for PreviewError {
    fn from(error: WorkspaceError) -> Self {
        PreviewError::Workspace(WsError::Workspace(error))
    }
}

fn lock(workspace: &SharedWorkspace) -> MutexGuard<'_, Workspace> {
    workspace.lock().unwrap_or_else(|e| e.into_inner())
}

/// `_close_connection(connection)`: shutdown both directions (the owner closes on drop).
fn close_connection(socket: &Socket) {
    let _ = socket.shutdown(std::net::Shutdown::Both);
}

/// `PurePosixPath(path).suffix.lower()` and its `_TYPES` entry.
fn content_type_of(path: &str) -> Option<&'static str> {
    let name = path.rsplit('/').next().unwrap_or(path);
    let suffix = pycompat::text::lower(earendel_sandbox::paths::py_suffix(name));
    TYPES.iter().find(|(known, _)| *known == suffix).map(|(_, kind)| *kind)
}

/// `_content_type(value)`: at most 256 characters of `[A-Za-z0-9!#$&^_.+*/;= "-]`.
pub fn valid_content_type(value: &str) -> bool {
    !value.is_empty()
        && pycompat::text::len(value) <= 256
        && value.chars().all(|c| c.is_ascii_alphanumeric() || "!#$&^_.+*/;= \"-".contains(c))
}

/// The `_sources` rows as `json.dumps(rows, sort_keys=True, separators=(',', ':'))` hashes them.
pub fn rows_fingerprint(rows: &[Row]) -> String {
    let rows = Value::Array(rows.iter().map(Row::to_json).collect());
    pycompat::text::sha256_hex(pycompat::json::Dumps::new().sorted(true).compact().dumps(&rows).as_bytes())
}

// ---------------------------------------------------------------------------------------------
// Small timer and thread bookkeeping

/// A one-shot timer thread (`threading.Timer`): runs `action` after `seconds` unless cancelled.
struct Timer {
    cancelled: Arc<(Mutex<bool>, Condvar)>,
}

impl Timer {
    fn start(seconds: u64, action: impl FnOnce() + Send + 'static) -> Timer {
        let cancelled = Arc::new((Mutex::new(false), Condvar::new()));
        let watch = cancelled.clone();
        std::thread::spawn(move || {
            let (flag, signal) = &*watch;
            let held = flag.lock().unwrap_or_else(|e| e.into_inner());
            let (held, _) = signal.wait_timeout_while(held, Duration::from_secs(seconds), |cancelled| !*cancelled).unwrap_or_else(|e| e.into_inner());
            if !*held {
                drop(held);
                action();
            }
        });
        Timer { cancelled }
    }

    fn cancel(&self) {
        let (flag, signal) = &*self.cancelled;
        *flag.lock().unwrap_or_else(|e| e.into_inner()) = true;
        signal.notify_all();
    }
}

impl Drop for Timer {
    fn drop(&mut self) {
        self.cancel();
    }
}

/// Whether the serving thread still runs (`thread.is_alive()`), with a timed wait for its end.
#[derive(Default)]
pub struct ThreadFlag {
    done: Mutex<bool>,
    signal: Condvar,
}

impl ThreadFlag {
    pub fn is_alive(&self) -> bool {
        !*self.done.lock().unwrap_or_else(|e| e.into_inner())
    }

    fn finish(&self) {
        *self.done.lock().unwrap_or_else(|e| e.into_inner()) = true;
        self.signal.notify_all();
    }

    /// `thread.join(timeout)`; true when the thread ended.
    pub fn wait(&self, timeout: Duration) -> bool {
        let done = self.done.lock().unwrap_or_else(|e| e.into_inner());
        let (done, _) = self.signal.wait_timeout_while(done, timeout, |done| !*done).unwrap_or_else(|e| e.into_inner());
        *done
    }
}

/// `self._connections` under `self._io_lock`: open client and proxied sockets, so `stop()` can
/// interrupt them.
#[derive(Default)]
struct Connections {
    open: Mutex<Vec<(u64, Arc<Socket>)>>,
    next: AtomicU64,
}

impl Connections {
    fn add(&self, socket: &Arc<Socket>) -> u64 {
        let id = self.next.fetch_add(1, Ordering::SeqCst);
        self.open.lock().unwrap_or_else(|e| e.into_inner()).push((id, socket.clone()));
        id
    }
    fn discard(&self, id: u64) {
        self.open.lock().unwrap_or_else(|e| e.into_inner()).retain(|(known, _)| *known != id);
    }
    fn close_all(&self) {
        for (_, socket) in self.open.lock().unwrap_or_else(|e| e.into_inner()).iter() {
            close_connection(socket);
        }
    }
    fn len(&self) -> usize {
        self.open.lock().unwrap_or_else(|e| e.into_inner()).len()
    }
}

// ---------------------------------------------------------------------------------------------
// FrontendPreview

/// One started preview: what Python keeps in `_snapshot`, `_rows`, `_url`, `_changed`, `_lease`.
struct Session {
    snapshot: Vec<(String, Vec<u8>)>,
    rows: Vec<Row>,
    url: String,
    changed: AtomicBool,
    lease: LoopbackLease,
}

struct Shared {
    workspace: SharedWorkspace,
    api: Option<LoopbackLease>,
    api_binding: Option<LeaseBinding>,
    stop: AtomicBool,
    connections: Connections,
}

#[derive(Default)]
struct State {
    session: Option<Arc<Session>>,
    thread: Option<(JoinHandle<()>, Arc<ThreadFlag>)>,
    /// `self._lease` (kept after the session ends, as Python keeps it until `stop()`).
    lease: Option<LoopbackLease>,
}

/// `FrontendPreview(workspace, api=lease)`
pub struct FrontendPreview {
    shared: Arc<Shared>,
    /// `self._state_lock`
    state: Mutex<State>,
}

/// `start()`'s receipt.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Receipt {
    pub url: String,
    pub source_fingerprint: String,
}

impl Receipt {
    pub fn to_json(&self) -> Value {
        json!({"url": self.url, "source_fingerprint": self.source_fingerprint})
    }
}

impl Shared {
    /// `_validate_lease(lease)`: this workspace's current lease, in its snapshot, and for the
    /// API lease the same descriptors as at construction (`_binding`).
    fn validate_lease(&self, workspace: &Workspace, lease: &LoopbackLease, is_api: bool) -> Result<(String, u16), PreviewError> {
        let endpoint = workspace.current_lease(lease).ok_or(PreviewError::Preview("invalid_preview_capability"))?;
        if is_api {
            if let Some(binding) = &self.api_binding {
                if Workspace::lease_binding(lease).as_ref() != Some(binding) {
                    return Err(PreviewError::Preview("invalid_preview_capability"));
                }
            }
        }
        Ok(endpoint)
    }

    /// `_check_source()`: any difference, or a listing failure, latches the refusal (Python's
    /// `PreviewError` is itself caught by its `except WorkspaceError`).
    fn check_source(&self, workspace: &Workspace, session: &Session) -> Result<(), PreviewError> {
        let unchanged = !session.changed.load(Ordering::SeqCst) && workspace.list_files().is_ok_and(|rows| rows == session.rows);
        if !unchanged {
            session.changed.store(true, Ordering::SeqCst);
            return Err(PreviewError::Preview("preview_source_changed"));
        }
        Ok(())
    }
}

impl FrontendPreview {
    /// `FrontendPreview(workspace, api=api)`: the API capability is validated and its descriptor
    /// binding recorded under the workspace lock.
    pub fn new(workspace: SharedWorkspace, api: Option<LoopbackLease>) -> Result<FrontendPreview, PreviewError> {
        let mut shared = Shared { workspace, api: None, api_binding: None, stop: AtomicBool::new(false), connections: Connections::default() };
        if let Some(lease) = api {
            {
                let ws = lock(&shared.workspace);
                shared.validate_lease(&ws, &lease, false)?;
                shared.api_binding = Some(Workspace::lease_binding(&lease).ok_or(PreviewError::Preview("invalid_preview_capability"))?);
            }
            shared.api = Some(lease);
        }
        Ok(FrontendPreview { shared: Arc::new(shared), state: Mutex::new(State::default()) })
    }

    fn state(&self) -> MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(|e| e.into_inner())
    }

    /// `busy`: the serving thread is alive.
    pub fn busy(&self) -> bool {
        self.state().thread.as_ref().is_some_and(|(_, flag)| flag.is_alive())
    }

    /// `self._lease`
    pub fn lease(&self) -> Option<LoopbackLease> {
        self.state().lease.clone()
    }

    /// `self._thread`
    pub fn thread(&self) -> Option<Arc<ThreadFlag>> {
        self.state().thread.as_ref().map(|(_, flag)| flag.clone())
    }

    /// `len(self._connections)`
    pub fn connection_count(&self) -> usize {
        self.shared.connections.len()
    }

    /// `start()`: snapshot the admitted frontend files, lease a listener and serve it.
    pub fn start(&self) -> Result<Receipt, PreviewError> {
        let mut state = self.state();
        let mut ws = lock(&self.shared.workspace);
        if state.thread.as_ref().is_some_and(|(_, flag)| flag.is_alive()) {
            return Err(PreviewError::Preview("preview_busy"));
        }
        if ws.running() {
            return Err(PreviewError::Preview("workspace_busy"));
        }
        if let Some(api) = &self.shared.api {
            self.shared.validate_lease(&ws, api, true)?;
        }
        let rows = ws.list_files()?;
        let mut snapshot = Vec::new();
        for row in &rows {
            let payload = ws.bytes(&row.path, false, MAX_FILE_BYTES)?;
            if pycompat::text::sha256_hex(&payload) != row.sha256 {
                return Err(PreviewError::Preview("preview_source_changed"));
            }
            if content_type_of(&row.path).is_some() {
                snapshot.push((row.path.clone(), payload));
            }
        }
        if !snapshot.iter().any(|(path, _)| path == "index.html") {
            return Err(PreviewError::Preview("preview_index_missing"));
        }
        if ws.list_files()? != rows {
            return Err(PreviewError::Preview("preview_source_changed"));
        }
        let fingerprint = rows_fingerprint(&rows);
        let lease = ws.lease_loopback_listener(false)?;
        drop(ws);
        let url = format!("http://127.0.0.1:{}", lease.endpoint().1);
        let session = Arc::new(Session { snapshot, rows, url: url.clone(), changed: AtomicBool::new(false), lease: lease.clone() });
        self.shared.stop.store(false, Ordering::SeqCst);
        let flag = Arc::new(ThreadFlag::default());
        let (shared, serving, finished) = (self.shared.clone(), session.clone(), flag.clone());
        let spawned = std::thread::Builder::new().name("earendel-preview".into()).spawn(move || {
            serve(&shared, &serving);
            finished.finish();
        });
        match spawned {
            Ok(handle) => {
                state.session = Some(session);
                state.lease = Some(lease);
                state.thread = Some((handle, flag));
                Ok(Receipt { url: url + "/", source_fingerprint: fingerprint })
            }
            Err(_) => {
                lease.close();
                state.session = None;
                state.lease = None;
                state.thread = None;
                Err(PreviewError::Workspace(WsError::Os(libc::EAGAIN)))
            }
        }
    }

    /// `stop()`: end the serving thread (interrupting open connections) and release the lease.
    pub fn stop(&self) -> Result<(), PreviewError> {
        let flag = {
            let state = self.state();
            self.shared.stop.store(true, Ordering::SeqCst);
            state.thread.as_ref().map(|(_, flag)| flag.clone())
        };
        self.shared.connections.close_all();
        if let Some(flag) = flag {
            if !flag.wait(Duration::from_secs(STOP_SECONDS)) {
                return Err(PreviewError::Preview("preview_stop_pending"));
            }
        }
        let mut state = self.state();
        if let Some((handle, _)) = state.thread.take() {
            let _ = handle.join();
        }
        if let Some(lease) = state.lease.take() {
            lease.close();
        }
        state.session = None;
        Ok(())
    }
}

impl Drop for FrontendPreview {
    fn drop(&mut self) {
        let _ = self.stop();
    }
}

/// `_serve()`: one request at a time while the lease stays valid; the lease closes at the end.
fn serve(shared: &Arc<Shared>, session: &Arc<Session>) {
    while !shared.stop.load(Ordering::SeqCst) {
        {
            let ws = lock(&shared.workspace);
            if shared.validate_lease(&ws, &session.lease, false).is_err() {
                break;
            }
        }
        // `handle_request()` with `timeout = 0.1`: wait for a connection, accept it, serve it.
        let accepted = session.lease.with_listener(|listener| {
            let readable = {
                let mut fds = [rustix::event::PollFd::new(listener, rustix::event::PollFlags::IN)];
                let timeout = rustix::event::Timespec { tv_sec: 0, tv_nsec: i64::from(POLL_MILLIS) * 1_000_000 };
                rustix::event::poll(&mut fds, Some(&timeout)).map(|n| n > 0)
            };
            match readable {
                Ok(true) => listener.accept().ok().map(|(socket, _)| socket),
                _ => None,
            }
        });
        match accepted {
            None => break,
            Some(None) => continue,
            Some(Some(socket)) => {
                let socket = Arc::new(socket);
                handle_connection(shared, session, &socket);
                // `shutdown_request`: SHUT_WR, then close.
                let _ = socket.shutdown(std::net::Shutdown::Write);
            }
        }
    }
    shared.stop.store(true, Ordering::SeqCst);
    session.lease.close();
}

// ---------------------------------------------------------------------------------------------
// The request handler

/// The per-request state of `BaseHTTPRequestHandler` that changes what `_reply` writes.
struct Exchange<'a> {
    socket: &'a Arc<Socket>,
    reader: Reader,
    /// `self.request_version` (`'HTTP/0.9'` until a version was accepted).
    version: String,
    /// `self.command` (`None` until the request line was accepted).
    command: Option<String>,
}

/// An exception leaving `_request` or `handle_one_request`: the connection just closes.
struct Abandon;

impl From<std::io::Error> for Abandon {
    fn from(_: std::io::Error) -> Self {
        Abandon
    }
}

impl Exchange<'_> {
    /// `_reply(status, payload, content_type)`
    fn reply(&mut self, status: u16, payload: &[u8], content_type: &str) -> Result<(), Abandon> {
        let mut writer = &**self.socket;
        if self.version != "HTTP/0.9" {
            let reason = http::reason(status);
            let mut head = format!("HTTP/1.0 {status} {reason}\r\nServer: {}\r\nDate: {}\r\n", http::SERVER_VERSION, http::now_date());
            for (name, value) in [
                ("Content-Type", content_type),
                ("Content-Length", &payload.len().to_string()),
                ("Content-Security-Policy", CSP),
                ("X-Content-Type-Options", "nosniff"),
                ("Cache-Control", "no-store"),
                ("Referrer-Policy", "no-referrer"),
                ("Cross-Origin-Resource-Policy", "same-origin"),
                ("Permissions-Policy", "camera=(), microphone=(), geolocation=()"),
                ("Connection", "close"),
            ] {
                head.push_str(name);
                head.push_str(": ");
                head.push_str(value);
                head.push_str("\r\n");
            }
            head.push_str("\r\n");
            let head = http::latin1_bytes(&head).ok_or(Abandon)?;
            writer.write_all(&head)?;
        }
        if self.command.as_deref() != Some("HEAD") {
            writer.write_all(payload)?;
        }
        Ok(())
    }

    /// `send_error(code)`: the overridden handler answers every protocol error this way.
    fn send_error(&mut self, code: u16) -> Result<(), Abandon> {
        self.reply(code, b"preview_request_invalid", "text/plain; charset=utf-8")
    }

    fn plain(&mut self, status: u16, payload: &[u8]) -> Result<(), Abandon> {
        self.reply(status, payload, "text/plain; charset=utf-8")
    }
}

/// `setup()`, `handle()`, `finish()` for one accepted connection.
fn handle_connection(shared: &Arc<Shared>, session: &Arc<Session>, socket: &Arc<Socket>) {
    let _ = socket.set_nosigpipe(true);
    let _ = socket.set_read_timeout(Some(Duration::from_secs(IO_SECONDS)));
    let _ = socket.set_write_timeout(Some(Duration::from_secs(IO_SECONDS)));
    let id = shared.connections.add(socket);
    let deadline = {
        let socket = socket.clone();
        Timer::start(CONNECTION_SECONDS, move || close_connection(&socket))
    };
    let mut exchange = Exchange { socket, reader: Reader::new(socket.clone()), version: "HTTP/0.9".into(), command: None };
    let _ = handle_one_request(shared, session, &mut exchange);
    deadline.cancel();
    shared.connections.discard(id);
}

/// The accepted request line and headers (`parse_request()` returning True).
struct Request {
    command: String,
    path: String,
    headers: Message,
}

/// `handle_one_request()`
fn handle_one_request(shared: &Arc<Shared>, session: &Arc<Session>, exchange: &mut Exchange<'_>) -> Result<(), Abandon> {
    let raw = exchange.reader.readline(65537)?;
    if raw.len() > 65536 {
        exchange.version = String::new();
        exchange.command = Some(String::new());
        return exchange.send_error(414);
    }
    if raw.is_empty() {
        return Ok(());
    }
    let Some(request) = parse_request(exchange, &raw)? else { return Ok(()) };
    if !["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"].contains(&request.command.as_str()) {
        return exchange.send_error(501);
    }
    handle_request(shared, session, exchange, &request)
}

/// `parse_request()`: `None` when it answered (or ignored) the request itself.
fn parse_request(exchange: &mut Exchange<'_>, raw: &[u8]) -> Result<Option<Request>, Abandon> {
    let line = http::latin1(raw);
    let line = line.trim_end_matches(['\r', '\n']);
    let words = http::split(line, None);
    if words.is_empty() {
        return Ok(None);
    }
    if words.len() >= 3 {
        let version = words[words.len() - 1];
        let number = version.strip_prefix("HTTP/").and_then(|base| {
            let components: Vec<&str> = base.split('.').collect();
            if components.len() != 2 || !components.iter().all(|c| http::isdigit(c)) || components.iter().any(|c| pycompat::text::len(c) > 10) {
                return None;
            }
            Some((http::int10(components[0])?, http::int10(components[1])?))
        });
        let Some(number) = number else {
            exchange.send_error(400)?;
            return Ok(None);
        };
        if number >= (2, 0) {
            exchange.send_error(505)?;
            return Ok(None);
        }
        exchange.version = version.to_owned();
    }
    if !(2..=3).contains(&words.len()) {
        exchange.send_error(400)?;
        return Ok(None);
    }
    let (command, mut path) = (words[0].to_owned(), words[1].to_owned());
    if words.len() == 2 && command != "GET" {
        exchange.send_error(400)?;
        return Ok(None);
    }
    exchange.command = Some(command.clone());
    if path.starts_with("//") {
        path = format!("/{}", path.trim_start_matches('/'));
    }
    let headers = match http::read_header_lines(&mut exchange.reader) {
        Ok(lines) => Message::from_lines(&lines),
        Err(http::HeadersError::LineTooLong | http::HeadersError::TooMany) => {
            exchange.send_error(431)?;
            return Ok(None);
        }
        Err(http::HeadersError::Os(_)) => return Err(Abandon),
    };
    Ok(Some(Request { command, path, headers }))
}

/// `preview._path(target)`: the admitted relative path and the target forwarded to the API.
fn preview_path(target: &str) -> Result<(String, String), PreviewError> {
    let invalid = PreviewError::Preview("invalid_preview_path");
    if pycompat::text::len(target) > 2048 || !target.starts_with('/') {
        return Err(invalid);
    }
    let (path, query, fragment) = http::split_target(target);
    if !fragment.is_empty() {
        return Err(invalid);
    }
    let path = http::unquote_strict(&path).ok_or(invalid.clone())?;
    if path.contains(['%', '\\']) || path.chars().any(|c| (c as u32) < 32 || c as u32 == 127) {
        return Err(invalid);
    }
    let relative = if path != "/" { path[1..].to_owned() } else { "index.html".to_owned() };
    if earendel_sandbox::paths::parts(&relative, false).is_err() {
        return Err(invalid);
    }
    let forwarded = if query.is_empty() { format!("/{relative}") } else { format!("/{relative}?{query}") };
    Ok((relative, forwarded))
}

/// The `do_*` methods (`_request`).
fn handle_request(shared: &Arc<Shared>, session: &Arc<Session>, exchange: &mut Exchange<'_>, request: &Request) -> Result<(), Abandon> {
    match answer(shared, session, exchange, request) {
        Ok(()) => Ok(()),
        Err(Failure::Preview(code)) => {
            let status = match code {
                "preview_source_changed" => 409,
                "invalid_preview_path" => 400,
                _ => 502,
            };
            exchange.plain(status, code.as_bytes())
        }
        Err(Failure::Abandon) => Err(Abandon),
    }
}

/// Inside `_request`: a `PreviewError` is answered, anything else closes the connection.
enum Failure {
    Preview(&'static str),
    Abandon,
}

impl From<PreviewError> for Failure {
    fn from(error: PreviewError) -> Self {
        match error {
            PreviewError::Preview(code) => Failure::Preview(code),
            PreviewError::Workspace(_) => Failure::Abandon,
        }
    }
}

impl From<Abandon> for Failure {
    fn from(_: Abandon) -> Self {
        Failure::Abandon
    }
}

fn answer(shared: &Arc<Shared>, session: &Arc<Session>, exchange: &mut Exchange<'_>, request: &Request) -> Result<(), Failure> {
    let headers = &request.headers;
    let host = session.url.trim_start_matches("http://");
    if headers.get_all("Host") != [host] || headers.get("Origin").unwrap_or(&session.url) != session.url || headers.get("Sec-Fetch-Site") == Some("cross-site") {
        return Ok(exchange.plain(403, b"preview_origin_denied")?);
    }
    if headers.get("Transfer-Encoding").is_some() {
        return Ok(exchange.plain(400, b"preview_body_invalid")?);
    }
    let lengths = headers.get_all("Content-Length");
    if lengths.len() > 1 || lengths.first().is_some_and(|l| !http::isdigit(l)) {
        return Ok(exchange.plain(400, b"preview_body_invalid")?);
    }
    let length = match lengths.first() {
        Some(text) => http::int10(text).ok_or(Failure::Abandon)?,
        None => 0,
    };
    if length > MAX_REQUEST {
        return Ok(exchange.plain(413, b"preview_body_limit")?);
    }
    let content_type = headers.get("Content-Type");
    if content_type.is_some_and(|value| !valid_content_type(value)) {
        return Ok(exchange.plain(400, b"preview_body_invalid")?);
    }
    let (relative, target) = preview_path(&request.path)?;
    {
        let ws = lock(&shared.workspace);
        shared.validate_lease(&ws, &session.lease, false)?;
        shared.check_source(&ws, session)?;
    }
    if relative.starts_with("api/") {
        let body = exchange.reader.read(length as usize).map_err(|_| Failure::Abandon)?;
        if body.len() as i128 != length {
            return Ok(exchange.plain(400, b"preview_body_invalid")?);
        }
        let (status, content_type, payload) = proxy(shared, session, &request.command, &target, &body, content_type)?;
        let ws = lock(&shared.workspace);
        shared.check_source(&ws, session)?;
        exchange.reply(status, &payload, &content_type)?;
        drop(ws);
        Ok(())
    } else if !["GET", "HEAD"].contains(&request.command.as_str()) {
        Ok(exchange.plain(405, b"preview_method_denied")?)
    } else {
        let Some((_, payload)) = session.snapshot.iter().find(|(path, _)| *path == relative) else {
            return Ok(exchange.plain(404, b"preview_file_not_found")?);
        };
        let kind = content_type_of(&relative).unwrap_or("text/plain; charset=utf-8");
        let ws = lock(&shared.workspace);
        shared.check_source(&ws, session)?;
        exchange.reply(200, payload, kind)?;
        drop(ws);
        Ok(())
    }
}

/// `_proxy(method, path, body, content_type)`: one bounded exchange with the API capability,
/// under the workspace lock from validation to the final checks.
fn proxy(shared: &Arc<Shared>, session: &Arc<Session>, method: &str, path: &str, body: &[u8], content_type: Option<&str>) -> Result<(u16, String, Vec<u8>), Failure> {
    let api = shared.api.as_ref().ok_or(Failure::Preview("preview_api_unavailable"))?;
    let ws = lock(&shared.workspace);
    let (host, port) = shared.validate_lease(&ws, api, true)?;
    // Keep the port reserved for the whole exchange (see the module comment).
    let reserved = api.with_listener(|listener| listener.try_clone().ok()).flatten().ok_or(Failure::Preview("invalid_preview_capability"))?;
    let failed = || Failure::Preview("preview_api_failed");
    let socket = client::connect(&host, port, Duration::from_secs(IO_SECONDS)).map_err(|_| failed())?;
    if shared.stop.load(Ordering::SeqCst) {
        return Err(failed());
    }
    let id = shared.connections.add(&socket);
    let expired = Arc::new(AtomicBool::new(false));
    let timer = {
        let (socket, expired) = (socket.clone(), expired.clone());
        Timer::start(PROXY_SECONDS, move || {
            expired.store(true, Ordering::SeqCst);
            close_connection(&socket);
        })
    };
    let result = (|| -> Result<(u16, String, Vec<u8>), Failure> {
        let mut headers = vec![("Connection", "close")];
        if let Some(value) = content_type.filter(|v| !v.is_empty()) {
            headers.push(("Content-Type", value));
        }
        let client_error = |error: ClientError| match error {
            ClientError::Value(_) => Failure::Abandon,
            ClientError::Os(_) | ClientError::Http(_) => failed(),
        };
        client::send_request(&socket, &host, port, method, path, &headers, Some(body)).map_err(client_error)?;
        let mut reader = Reader::new(socket.clone());
        let mut response = client::read_response(&mut reader, method).map_err(client_error)?;
        let payload = response.read(&mut reader, MAX_RESPONSE + 1).map_err(client_error)?;
        if expired.load(Ordering::SeqCst) || shared.stop.load(Ordering::SeqCst) || !matches!(response.length, None | Some(0)) {
            return Err(failed());
        }
        if payload.len() > MAX_RESPONSE {
            return Err(Failure::Preview("preview_api_response_limit"));
        }
        shared.validate_lease(&ws, api, true)?;
        shared.check_source(&ws, session)?;
        let content_type = response.getheader("Content-Type").unwrap_or_else(|| "application/octet-stream".to_owned());
        if !valid_content_type(&content_type) {
            return Err(failed());
        }
        Ok((response.status, content_type, payload))
    })();
    timer.cancel();
    shared.connections.discard(id);
    drop(socket);
    drop(reserved);
    result
}

// ---------------------------------------------------------------------------------------------
// Bridge (differential tooling: the pure parts)

pub fn bridge(function: &str, p: &Value, _state: &Value) -> Result<Value, String> {
    match function {
        "_path" => match preview_path(p["target"].as_str().unwrap_or("")) {
            Ok((relative, target)) => Ok(json!({"$tuple": [relative, target]})),
            Err(error) => Err(format!("PreviewError: {}", error.code())),
        },
        "_content_type" => Ok(json!(p["value"].as_str().is_some_and(valid_content_type))),
        other => Err(format!("developer_preview.{other} is not ported as a function")),
    }
}

#[cfg(test)]
mod tests;

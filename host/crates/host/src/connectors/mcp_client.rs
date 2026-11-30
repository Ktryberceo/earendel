//! An MCP client (protocol 2025-06-18): JSON-RPC 2.0 over Streamable HTTP or stdio.
//!
//! Only what the connectors need: `initialize`, `tools/list` with its pages, `tools/call`. Each
//! request waits for its own answer; anything else the server sends meanwhile (notifications,
//! requests to the client) is skipped. Bytes each way are counted for the egress journal.

use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Stdio};
use std::sync::mpsc::{self, Receiver, RecvTimeoutError};
use std::time::{Duration, Instant};

pub const PROTOCOL: &str = "2025-06-18";
/// The largest answer read from a service.
pub const MAX_BODY: usize = 8 * 1024 * 1024;
/// `tools/list` pages followed at most.
const MAX_PAGES: usize = 20;

#[derive(Debug, Clone, PartialEq)]
pub enum McpError {
    /// 401 or 403: the credential is missing, expired or revoked.
    Unauthorized,
    Network(String),
    Timeout,
    /// A JSON-RPC error object: code and message.
    Rpc(i64, String),
    Protocol(String),
}

impl std::fmt::Display for McpError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            McpError::Unauthorized => write!(f, "unauthorized"),
            McpError::Network(e) => write!(f, "network: {e}"),
            McpError::Timeout => write!(f, "timed out"),
            McpError::Rpc(code, message) => write!(f, "error {code}: {message}"),
            McpError::Protocol(e) => write!(f, "protocol: {e}"),
        }
    }
}

/// One way to reach a server.
pub trait Wire: Send {
    /// Sends one message; with `reply`, waits for the answer with the same id.
    fn exchange(&mut self, message: &Value, reply: bool) -> Result<Option<Value>, McpError>;
    /// Bytes sent and received so far.
    fn bytes(&self) -> (u64, u64);
}

/// The answer to `id` among the messages a server sent (one JSON value or SSE events).
pub fn answer_for(id: &Value, messages: &[Value]) -> Option<Value> {
    messages.iter().find(|m| m.get("id") == Some(id) && (m.get("result").is_some() || m.get("error").is_some())).cloned()
}

/// The JSON messages in a `text/event-stream` body: each event's `data` lines joined.
pub fn sse_messages(body: &str) -> Vec<Value> {
    fn flush(data: &mut Vec<&str>, out: &mut Vec<Value>) {
        if !data.is_empty() {
            if let Ok(value) = serde_json::from_str::<Value>(&data.join("\n")) {
                out.push(value);
            }
            data.clear();
        }
    }
    let mut out = Vec::new();
    let mut data: Vec<&str> = Vec::new();
    for line in body.lines() {
        let line = line.strip_suffix('\r').unwrap_or(line);
        if line.is_empty() {
            flush(&mut data, &mut out);
        } else if let Some(rest) = line.strip_prefix("data:") {
            data.push(rest.strip_prefix(' ').unwrap_or(rest));
        }
    }
    flush(&mut data, &mut out);
    out
}

// ---------------------------------------------------------------------------------------------
// Streamable HTTP

pub struct HttpWire {
    url: String,
    token: Option<String>,
    session: Option<String>,
    protocol: Option<String>,
    timeout: Duration,
    public_only: bool,
    sent: u64,
    received: u64,
}

impl HttpWire {
    pub fn new(url: &str, token: Option<String>, timeout: Duration, public_only: bool) -> HttpWire {
        HttpWire { url: url.to_string(), token, session: None, protocol: None, timeout, public_only, sent: 0, received: 0 }
    }
}

impl Wire for HttpWire {
    fn exchange(&mut self, message: &Value, reply: bool) -> Result<Option<Value>, McpError> {
        use earendel_web::http::{send, NetError, Request};
        let mut request = Request { method: "POST", url: self.url.clone(), headers: Vec::new(), form: None, json: Some(message.clone()) };
        request.headers.push(("Accept".into(), "application/json, text/event-stream".into()));
        if let Some(token) = &self.token {
            request.headers.push(("Authorization".into(), format!("Bearer {token}")));
        }
        if let Some(session) = &self.session {
            request.headers.push(("Mcp-Session-Id".into(), session.clone()));
        }
        if let Some(protocol) = &self.protocol {
            request.headers.push(("MCP-Protocol-Version".into(), protocol.clone()));
        }
        self.sent += message.to_string().len() as u64;
        let response = send(&request, self.timeout, MAX_BODY, self.public_only).map_err(|e| match e {
            NetError::Timeout => McpError::Timeout,
            other => McpError::Network(other.describe()),
        })?;
        self.received += response.body.len() as u64;
        if response.status == 401 || response.status == 403 {
            return Err(McpError::Unauthorized);
        }
        if response.status == 404 && self.session.is_some() {
            self.session = None;
            return Err(McpError::Protocol("session_expired".into()));
        }
        if !(200..300).contains(&response.status) {
            return Err(McpError::Protocol(format!("HTTP {}", response.status)));
        }
        if let Some((_, session)) = response.headers.iter().find(|(k, _)| k == "mcp-session-id") {
            self.session = Some(session.clone());
        }
        if message.get("method").and_then(Value::as_str) == Some("initialize") {
            self.protocol = Some(PROTOCOL.into());
        }
        if !reply {
            return Ok(None);
        }
        if response.cut {
            return Err(McpError::Protocol("answer too large".into()));
        }
        let text = String::from_utf8_lossy(&response.body);
        let messages = if response.content_type.starts_with("text/event-stream") {
            sse_messages(&text)
        } else {
            serde_json::from_str::<Value>(&text).map(|v| vec![v]).map_err(|_| McpError::Protocol("not JSON".into()))?
        };
        let id = message.get("id").cloned().unwrap_or(Value::Null);
        answer_for(&id, &messages).map(Some).ok_or_else(|| McpError::Protocol("no answer to the request".into()))
    }

    fn bytes(&self) -> (u64, u64) {
        (self.sent, self.received)
    }
}

// ---------------------------------------------------------------------------------------------
// stdio

/// A local server: one JSON message per line each way. The child gets a filtered environment
/// (what a program needs to run, plus `extra`) and is stopped with the wire.
pub struct StdioWire {
    child: Child,
    stdin: ChildStdin,
    lines: Receiver<String>,
    timeout: Duration,
    sent: u64,
    received: u64,
    /// The sandboxed server's only way out (sandbox.rs); its byte counts are the egress.
    proxy: Option<super::sandbox::Proxy>,
}

impl StdioWire {
    pub fn spawn(program: &Path, args: &[String], extra: &[(String, String)], dir: &Path, timeout: Duration) -> Result<StdioWire, String> {
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
        let mut command = earendel_child::command(program);
        command.args(args).current_dir(dir).env_clear().stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null());
        for key in ["HOME", "USER", "LOGNAME", "LANG", "TMPDIR"] {
            if let Some(value) = std::env::var_os(key) {
                command.env(key, value);
            }
        }
        command.env("PATH", "/usr/bin:/bin");
        for (key, value) in extra {
            command.env(key, value);
        }
        let mut child = command.spawn().map_err(|e| e.to_string())?;
        let stdin = child.stdin.take().ok_or("no stdin")?;
        let stdout = child.stdout.take().ok_or("no stdout")?;
        let (sender, lines) = mpsc::channel();
        std::thread::spawn(move || {
            for line in BufReader::new(stdout).lines() {
                let Ok(line) = line else { break };
                if sender.send(line).is_err() {
                    break;
                }
            }
        });
        Ok(StdioWire { child, stdin, lines, timeout, sent: 0, received: 0, proxy: None })
    }

    /// [`StdioWire::spawn`] under `sandbox-exec` (sandbox.rs): the program reads and writes only
    /// `dir`, and reaches the network only through a proxy that lets it connect to `hosts`.
    pub fn spawn_sandboxed(
        program: &Path,
        args: &[String],
        extra: &[(String, String)],
        dir: &Path,
        hosts: &[(String, u16)],
        timeout: Duration,
        public_only: bool,
    ) -> Result<StdioWire, String> {
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
        // The sandbox matches real paths (/var is /private/var).
        let program = std::fs::canonicalize(program).map_err(|e| e.to_string())?;
        let dir = std::fs::canonicalize(dir).map_err(|e| e.to_string())?;
        let proxy = super::sandbox::Proxy::start(hosts.to_vec(), public_only).map_err(|e| e.to_string())?;
        let profile = super::sandbox::profile(&program, &dir, proxy.port());
        let mut full: Vec<String> = vec!["-p".into(), profile, program.to_string_lossy().into_owned()];
        full.extend(args.iter().cloned());
        let address = format!("http://127.0.0.1:{}", proxy.port());
        let mut env = extra.to_vec();
        for key in ["HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"] {
            env.push((key.to_string(), address.clone()));
        }
        env.push(("NO_PROXY".into(), String::new()));
        let mut wire = StdioWire::spawn(Path::new(super::sandbox::SANDBOX_EXEC), &full, &env, &dir, timeout)?;
        wire.proxy = Some(proxy);
        Ok(wire)
    }

    /// A desktop connector's server under `sandbox-exec` (desktop.rs): it reads `reads`, writes only
    /// `own` (its working folder) and connects only to `ports` on this Mac; no proxy, no other network.
    pub fn spawn_local(program: &Path, args: &[String], extra: &[(String, String)], own: &Path, reads: &[PathBuf], ports: &[u16], timeout: Duration) -> Result<StdioWire, String> {
        std::fs::create_dir_all(own).map_err(|e| e.to_string())?;
        let program = std::fs::canonicalize(program).map_err(|e| e.to_string())?;
        let own = std::fs::canonicalize(own).map_err(|e| e.to_string())?;
        // A folder that does not exist yet (Unity's port files before Unity ran) keeps its own path.
        let reads: Vec<PathBuf> = reads.iter().map(|p| std::fs::canonicalize(p).unwrap_or_else(|_| p.clone())).collect();
        let profile = super::desktop::profile(&program, &reads, &own, ports);
        let mut full: Vec<String> = vec!["-p".into(), profile, program.to_string_lossy().into_owned()];
        full.extend(args.iter().cloned());
        StdioWire::spawn(Path::new(super::sandbox::SANDBOX_EXEC), &full, extra, &own, timeout)
    }
}

impl StdioWire {
    fn send_line(&mut self, mut bytes: &[u8]) -> Result<(), McpError> {
        use rustix::event::{poll, PollFd, PollFlags, Timespec};
        use std::io::ErrorKind;
        let network = |e: std::io::Error| McpError::Network(format!("the server stopped ({e})"));
        // Only this wire writes to the pipe. A blocking write can fill it before the
        // response timeout even starts when the connector stops reading its input.
        rustix::fs::fcntl_setfl(&self.stdin, rustix::fs::OFlags::NONBLOCK).map_err(|e| network(e.into()))?;
        let mut deadline = Instant::now() + self.timeout;
        while !bytes.is_empty() {
            match self.stdin.write(bytes) {
                Ok(0) => return Err(McpError::Network("the server stopped reading".into())),
                Ok(n) => {
                    self.sent += n as u64;
                    bytes = &bytes[n..];
                    deadline = Instant::now() + self.timeout;
                }
                Err(e) if e.kind() == ErrorKind::Interrupted => continue,
                Err(e) if e.kind() == ErrorKind::WouldBlock => {
                    let left = deadline.saturating_duration_since(Instant::now());
                    let mut fds = [PollFd::new(&self.stdin, PollFlags::OUT)];
                    let wait = Timespec::try_from(left).map_err(|e| McpError::Protocol(e.to_string()))?;
                    match poll(&mut fds, Some(&wait)) {
                        Ok(0) => {
                            // A partial JSON line cannot be reused for a later request.
                            let _ = self.child.kill();
                            return Err(McpError::Timeout);
                        }
                        Ok(_) | Err(rustix::io::Errno::INTR) => continue,
                        Err(e) => return Err(network(e.into())),
                    }
                }
                Err(e) => return Err(network(e)),
            }
        }
        Ok(())
    }
}

impl Wire for StdioWire {
    fn exchange(&mut self, message: &Value, reply: bool) -> Result<Option<Value>, McpError> {
        let line = format!("{message}\n");
        self.send_line(line.as_bytes())?;
        if !reply {
            return Ok(None);
        }
        let id = message.get("id").cloned().unwrap_or(Value::Null);
        let deadline = Instant::now() + self.timeout;
        loop {
            let left = deadline.saturating_duration_since(Instant::now());
            match self.lines.recv_timeout(left) {
                Ok(text) => {
                    self.received += text.len() as u64 + 1;
                    let Ok(value) = serde_json::from_str::<Value>(&text) else { continue };
                    if let Some(answer) = answer_for(&id, std::slice::from_ref(&value)) {
                        return Ok(Some(answer));
                    }
                }
                Err(RecvTimeoutError::Timeout) => return Err(McpError::Timeout),
                Err(RecvTimeoutError::Disconnected) => return Err(McpError::Network("the server stopped".into())),
            }
        }
    }

    /// Network bytes when sandboxed (what left the Mac), else the pipe's.
    fn bytes(&self) -> (u64, u64) {
        match &self.proxy {
            Some(proxy) => (proxy.sent.load(std::sync::atomic::Ordering::Relaxed), proxy.received.load(std::sync::atomic::Ordering::Relaxed)),
            None => (self.sent, self.received),
        }
    }
}

impl Drop for StdioWire {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

// ---------------------------------------------------------------------------------------------
// The client

pub struct Client {
    wire: Box<dyn Wire>,
    next: u64,
    /// The server's `initialize` result.
    pub server: Value,
}

impl Client {
    /// `initialize`, then `notifications/initialized`.
    pub fn connect(wire: Box<dyn Wire>) -> Result<Client, McpError> {
        let mut client = Client { wire, next: 1, server: Value::Null };
        client.server = client.request(
            "initialize",
            json!({"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": "earendel", "version": env!("CARGO_PKG_VERSION")}}),
        )?;
        client.wire.exchange(&json!({"jsonrpc": "2.0", "method": "notifications/initialized"}), false)?;
        Ok(client)
    }

    fn request(&mut self, method: &str, params: Value) -> Result<Value, McpError> {
        let id = self.next;
        self.next += 1;
        let message = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params});
        let answer = self.wire.exchange(&message, true)?.ok_or_else(|| McpError::Protocol("no answer".into()))?;
        if let Some(error) = answer.get("error") {
            let code = error.get("code").and_then(Value::as_i64).unwrap_or(0);
            let text = error.get("message").and_then(Value::as_str).unwrap_or("").chars().take(300).collect();
            return Err(McpError::Rpc(code, text));
        }
        Ok(answer.get("result").cloned().unwrap_or(Value::Null))
    }

    /// Every tool, following `nextCursor`.
    pub fn list_tools(&mut self) -> Result<Vec<Value>, McpError> {
        let mut tools = Vec::new();
        let mut cursor: Option<String> = None;
        for _ in 0..MAX_PAGES {
            let params = match &cursor {
                Some(c) => json!({"cursor": c}),
                None => json!({}),
            };
            let page = self.request("tools/list", params)?;
            let listed = page.get("tools").and_then(Value::as_array).ok_or_else(|| McpError::Protocol("tools/list without tools".into()))?;
            tools.extend(listed.iter().filter(|t| t.get("name").and_then(Value::as_str).is_some()).cloned());
            cursor = page.get("nextCursor").and_then(Value::as_str).filter(|c| !c.is_empty()).map(str::to_string);
            if cursor.is_none() {
                break;
            }
        }
        Ok(tools)
    }

    /// `tools/call`: the result as the server gave it (`content`, `isError`, `structuredContent`).
    pub fn call_tool(&mut self, name: &str, arguments: &Value) -> Result<Value, McpError> {
        self.request("tools/call", json!({"name": name, "arguments": arguments}))
    }

    pub fn bytes(&self) -> (u64, u64) {
        self.wire.bytes()
    }
}

/// Where a stdio connector keeps its own files.
pub fn server_dir(support: &Path, id: &str) -> PathBuf {
    support.join("connectors").join(id)
}

//! Open WebUI's HTTP API as `task_loop.exchange` speaks it: one `Connection: close` request per
//! call to the local chat (`EARENDEL_CHAT_UPSTREAM`, default `http://127.0.0.1:47322`), the
//! request bytes `encode_request` builds (headers in the caller's order, hop-by-hop headers
//! dropped, `Host`, `Connection: close`, `Content-Length` last), and the response read as
//! `read_head` + `read_response_body` read it (chunked, sized or close-delimited).
//!
//! Outcomes as Python sees them: a failed or slow connect (5 s) and a timeout of any later phase
//! answer `(504, {}, b"")`; a closed connection before any head answers 502; other socket errors
//! and malformed status lines raise.

use super::{py, RtErr, R};
use serde_json::{Map, Value};
use std::io::{ErrorKind, Read, Write};
use std::net::{SocketAddr, TcpStream, ToSocketAddrs};
use std::time::{Duration, Instant};

pub const CONNECT_TIMEOUT: f64 = 5.0;
pub const CHAT_TIMEOUT: f64 = 20.0;
const HOP: [&str; 9] = ["connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding", "upgrade", "accept-encoding"];
const LOCAL_HOSTS: [&str; 3] = ["127.0.0.1", "localhost", "::1"];

/// One reply: status, lower-cased headers (last one wins), body.
#[derive(Debug, Clone, PartialEq)]
pub struct Reply {
    pub status: i64,
    pub headers: Vec<(String, String)>,
    pub body: Vec<u8>,
}

impl Reply {
    fn short(status: i64) -> Reply {
        Reply { status, headers: Vec::new(), body: Vec::new() }
    }

    fn header(&self, name: &str) -> Option<&str> {
        self.headers.iter().rev().find(|(k, _)| k == name).map(|(_, v)| v.as_str())
    }
}

/// The chat upstream.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OpenWebUi {
    pub host: String,
    pub port: u16,
}

impl OpenWebUi {
    /// `upstream()`: the URL's host (only this Mac) and port (default 47322).
    pub fn from_url(raw: &str) -> Result<OpenWebUi, String> {
        let rest = raw.split_once("://").map(|(_, r)| r).unwrap_or("");
        let authority = rest.split(['/', '?', '#']).next().unwrap_or("");
        let authority = authority.rsplit_once('@').map(|(_, a)| a).unwrap_or(authority);
        let (host, port) = if let Some(inner) = authority.strip_prefix('[') {
            let (h, tail) = inner.split_once(']').unwrap_or((inner, ""));
            (h.to_string(), tail.strip_prefix(':').unwrap_or(""))
        } else {
            match authority.rsplit_once(':') {
                Some((h, p)) => (h.to_string(), p),
                None => (authority.to_string(), ""),
            }
        };
        let host = if host.is_empty() { "127.0.0.1".to_string() } else { host.to_ascii_lowercase() };
        if !LOCAL_HOSTS.contains(&host.as_str()) {
            return Err(crate::language::tr("Il modulo parla solo con la chat su questo Mac.").into());
        }
        let port = if port.is_empty() { 47322 } else { port.parse::<u16>().map_err(|_| format!("Port could not be cast to integer value as {port:?}"))? };
        Ok(OpenWebUi { host, port })
    }

    pub fn from_env() -> Result<OpenWebUi, String> {
        OpenWebUi::from_url(&std::env::var("EARENDEL_CHAT_UPSTREAM").unwrap_or_else(|_| "http://127.0.0.1:47322".into()))
    }

    /// `exchange(method, path, headers, body, timeout)`.
    pub fn exchange(&self, method: &str, path: &str, headers: &Map<String, Value>, body: Option<&[u8]>, timeout: f64) -> R<Reply> {
        let request = encode_request(method, path, headers, body, &format!("{}:{}", self.host, self.port))?;
        let Some(mut stream) = self.connect() else { return Ok(Reply::short(504)) };
        let phase = |_: &mut TcpStream| Instant::now() + Duration::from_secs_f64(timeout.clamp(0.0, 86_400.0));
        let write_deadline = phase(&mut stream);
        if let Err(e) = write_all(&mut stream, &request, write_deadline) {
            return timed_out_or(e);
        }
        let head_deadline = phase(&mut stream);
        let (head, rest) = match read_head(&mut stream, head_deadline) {
            Ok(v) => v,
            Err(e) => return timed_out_or(e),
        };
        let head = match head {
            Head::Empty => return Ok(Reply::short(502)),
            Head::Raw => return Err(RtErr::raise("TypeError", "a bytes-like object is required, not 'str'")),
            Head::Text(text) => text,
        };
        let status_text = head.split(' ').nth(1).ok_or_else(|| RtErr::raise("IndexError", "list index out of range"))?;
        let status = parse_int(status_text)?;
        let headers = header_map(&head);
        let mut reply = Reply { status, headers, body: Vec::new() };
        let body_deadline = phase(&mut stream);
        match read_response_body(&mut stream, &reply, rest, body_deadline) {
            Ok(body) => reply.body = body,
            Err(e) => return timed_out_or(e),
        }
        Ok(reply)
    }

    fn connect(&self) -> Option<TcpStream> {
        // Never another program's server on the chat port (chat_server::owner).
        if crate::chat_server::upstream_refusal().is_some() {
            return None;
        }
        let deadline = Instant::now() + Duration::from_secs_f64(CONNECT_TIMEOUT);
        let addresses: Vec<SocketAddr> = (self.host.as_str(), self.port).to_socket_addrs().ok()?.collect();
        for address in addresses {
            let left = deadline.saturating_duration_since(Instant::now());
            if left.is_zero() {
                return None;
            }
            if let Ok(stream) = TcpStream::connect_timeout(&address, left) {
                return Some(stream);
            }
        }
        None
    }
}

/// A socket failure while reading or writing.
enum Io {
    Timeout,
    Error(RtErr),
}

fn timed_out_or(e: Io) -> R<Reply> {
    match e {
        Io::Timeout => Ok(Reply::short(504)),
        Io::Error(err) => Err(err),
    }
}

fn io_error(e: std::io::Error) -> Io {
    match e.kind() {
        ErrorKind::TimedOut | ErrorKind::WouldBlock => Io::Timeout,
        ErrorKind::ConnectionReset => Io::Error(RtErr::new(
            &["ConnectionResetError", "ConnectionError", "OSError", "Exception", "BaseException"],
            "[Errno 54] Connection reset by peer",
        )),
        ErrorKind::BrokenPipe => Io::Error(RtErr::new(&["BrokenPipeError", "ConnectionError", "OSError", "Exception", "BaseException"], "[Errno 32] Broken pipe")),
        _ => Io::Error(RtErr::new(&["OSError", "Exception", "BaseException"], e.to_string())),
    }
}

fn left(deadline: Instant) -> Result<Duration, Io> {
    let left = deadline.saturating_duration_since(Instant::now());
    if left.is_zero() { Err(Io::Timeout) } else { Ok(left) }
}

fn write_all(stream: &mut TcpStream, data: &[u8], deadline: Instant) -> Result<(), Io> {
    stream.set_write_timeout(Some(left(deadline)?)).map_err(io_error)?;
    stream.write_all(data).map_err(io_error)
}

fn read_some(stream: &mut TcpStream, buffer: &mut [u8], deadline: Instant) -> Result<usize, Io> {
    stream.set_read_timeout(Some(left(deadline)?)).map_err(io_error)?;
    loop {
        match stream.read(buffer) {
            Ok(n) => return Ok(n),
            Err(e) if e.kind() == ErrorKind::Interrupted => continue,
            Err(e) => return Err(io_error(e)),
        }
    }
}

enum Head {
    /// The connection closed before any byte.
    Empty,
    /// The connection closed before the blank line: Python returns the bytes undecoded.
    Raw,
    Text(String),
}

fn read_head(stream: &mut TcpStream, deadline: Instant) -> Result<(Head, Vec<u8>), Io> {
    let mut data = Vec::new();
    let mut chunk = [0u8; 4096];
    loop {
        if let Some(i) = data.windows(4).position(|w| w == b"\r\n\r\n") {
            let head: String = data[..i].iter().map(|&b| b as char).collect();
            return Ok((Head::Text(head), data[i + 4..].to_vec()));
        }
        let n = read_some(stream, &mut chunk, deadline)?;
        if n == 0 {
            return Ok((if data.is_empty() { Head::Empty } else { Head::Raw }, Vec::new()));
        }
        data.extend_from_slice(&chunk[..n]);
        if data.len() > 1024 * 1024 {
            return Err(Io::Error(RtErr::value("header troppo lungo")));
        }
    }
}

fn read_response_body(stream: &mut TcpStream, reply: &Reply, mut rest: Vec<u8>, deadline: Instant) -> Result<Vec<u8>, Io> {
    if reply.header("transfer-encoding").unwrap_or("").to_lowercase().contains("chunked") {
        return read_chunked(stream, rest, deadline);
    }
    if let Some(value) = reply.header("content-length") {
        let length = content_length(value);
        let mut chunk = vec![0u8; 65536];
        while (rest.len() as i64) < length {
            let want = ((length - rest.len() as i64) as usize).min(chunk.len());
            let n = read_some(stream, &mut chunk[..want], deadline)?;
            if n == 0 {
                break;
            }
            rest.extend_from_slice(&chunk[..n]);
        }
        let keep = length.clamp(0, rest.len() as i64) as usize;
        rest.truncate(keep);
        return Ok(rest);
    }
    let mut chunk = vec![0u8; 65536];
    loop {
        let n = read_some(stream, &mut chunk, deadline)?;
        if n == 0 {
            return Ok(rest);
        }
        rest.extend_from_slice(&chunk[..n]);
    }
}

fn read_chunked(stream: &mut TcpStream, mut data: Vec<u8>, deadline: Instant) -> Result<Vec<u8>, Io> {
    let mut out = Vec::new();
    let mut chunk = vec![0u8; 4096];
    loop {
        while !data.windows(2).any(|w| w == b"\r\n") {
            let n = read_some(stream, &mut chunk, deadline)?;
            if n == 0 {
                return Ok(out);
            }
            data.extend_from_slice(&chunk[..n]);
        }
        let i = data.windows(2).position(|w| w == b"\r\n").unwrap();
        let line = data[..i].to_vec();
        data.drain(..i + 2);
        let size_text = line.split(|&b| b == b';').next().unwrap_or(b"");
        let size_text = if size_text.is_empty() { b"0".as_slice() } else { size_text };
        let size = parse_hex(size_text).map_err(Io::Error)?;
        if size == 0 {
            return Ok(out);
        }
        while data.len() < size + 2 {
            let want = (size + 2 - data.len()).min(65536);
            if chunk.len() < want {
                chunk.resize(want, 0);
            }
            let n = read_some(stream, &mut chunk[..want], deadline)?;
            if n == 0 {
                out.extend_from_slice(&data);
                return Ok(out);
            }
            data.extend_from_slice(&chunk[..n]);
        }
        out.extend_from_slice(&data[..size]);
        data.drain(..size + 2);
        if out.len() > 32 * 1024 * 1024 {
            return Err(Io::Error(RtErr::value(crate::language::tr("risposta troppo lunga"))));
        }
    }
}

/// `int(text, 16)` for a chunk size (whitespace allowed around it, `_` between digits).
fn parse_hex(text: &[u8]) -> R<usize> {
    let s = String::from_utf8_lossy(text);
    let trimmed = s.trim();
    let digits = trimmed.strip_prefix("0x").or_else(|| trimmed.strip_prefix("0X")).unwrap_or(trimmed).replace('_', "");
    usize::from_str_radix(&digits, 16).map_err(|_| RtErr::value(format!("invalid literal for int() with base 16: {}", py_bytes_repr(text))))
}

fn py_bytes_repr(b: &[u8]) -> String {
    let mut out = String::from("b'");
    for &c in b {
        match c {
            b'\\' => out.push_str("\\\\"),
            b'\'' => out.push_str("\\'"),
            b'\t' => out.push_str("\\t"),
            b'\n' => out.push_str("\\n"),
            b'\r' => out.push_str("\\r"),
            0x20..=0x7e => out.push(c as char),
            _ => out.push_str(&format!("\\x{c:02x}")),
        }
    }
    out.push('\'');
    out
}

/// `int(text)` for the status code.
fn parse_int(text: &str) -> R<i64> {
    let trimmed = text.trim();
    let digits = trimmed.replace('_', "");
    let ok = !digits.is_empty() && digits.trim_start_matches(['+', '-']).chars().all(|c| c.is_ascii_digit()) && !trimmed.starts_with('_') && !trimmed.ends_with('_');
    if ok {
        if let Ok(n) = digits.parse::<i64>() {
            return Ok(n);
        }
    }
    Err(RtErr::value(format!("invalid literal for int() with base 10: {}", earendel_core::developer_context::pyobj::repr(&Value::String(text.to_string())))))
}

/// `content_length(headers)`: 0 when it is not an int.
fn content_length(value: &str) -> i64 {
    parse_int(value).unwrap_or(0)
}

/// `header_map(head)`.
pub fn header_map(head: &str) -> Vec<(String, String)> {
    let mut found: Vec<(String, String)> = Vec::new();
    for line in head.split("\r\n").skip(1) {
        let Some((name, value)) = line.split_once(':') else { continue };
        let name = pycompat::text::strip(name).to_lowercase();
        let value = pycompat::text::strip(value).to_string();
        match found.iter_mut().find(|(k, _)| *k == name) {
            Some(slot) => slot.1 = value,
            None => found.push((name, value)),
        }
    }
    found
}

/// `encode_request(method, path, headers, body, host)`.
pub fn encode_request(method: &str, path: &str, headers: &Map<String, Value>, body: Option<&[u8]>, host: &str) -> R<Vec<u8>> {
    let mut lines = vec![format!("{method} {path} HTTP/1.1")];
    for (name, value) in headers {
        if HOP.contains(&name.as_str()) || name == "host" || name == "content-length" {
            continue;
        }
        lines.push(format!("{name}: {}", py::str_of(value)));
    }
    lines.push(format!("Host: {host}"));
    lines.push("Connection: close".into());
    if let Some(body) = body {
        lines.push(format!("Content-Length: {}", body.len()));
    }
    lines.push(String::new());
    lines.push(String::new());
    let text = lines.join("\r\n");
    let mut out = Vec::with_capacity(text.len() + body.map_or(0, <[u8]>::len));
    for c in text.chars() {
        let code = c as u32;
        if code > 0xff {
            return Err(RtErr::new(
                &["UnicodeEncodeError", "UnicodeError", "ValueError", "Exception", "BaseException"],
                "'latin-1' codec can't encode character",
            ));
        }
        out.push(code as u8);
    }
    if let Some(body) = body {
        out.extend_from_slice(body);
    }
    Ok(out)
}

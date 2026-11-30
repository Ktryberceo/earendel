//! Minimal HTTP/1.1 on loopback: the facade's server (one thread per connection, one request per
//! connection, chunked streaming answers) and the client it uses towards llama-server.

use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{Shutdown, TcpListener, TcpStream};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::Duration;

const MAX_HEAD: usize = 64 * 1024;
/// Requests carry images in base64; 256 MiB is far above any real one.
const MAX_BODY: usize = 256 << 20;

#[derive(Debug, Clone)]
pub struct Request {
    pub method: String,
    pub target: String,
    pub headers: Vec<(String, String)>,
    pub body: Vec<u8>,
    /// The caller's connection, to notice when it goes away.
    pub peer: Option<Arc<TcpStream>>,
}

/// Whether the caller closed its connection (a peek that reads the end of the stream).
pub fn gone(peer: &TcpStream) -> bool {
    use std::os::fd::AsRawFd;
    let mut b = [0u8; 1];
    // SAFETY: a one-byte peek into a buffer we own; the descriptor stays open while borrowed.
    let n = unsafe { libc::recv(peer.as_raw_fd(), b.as_mut_ptr().cast(), 1, libc::MSG_PEEK | libc::MSG_DONTWAIT) };
    if n == 0 {
        return true;
    }
    n < 0 && !matches!(io::Error::last_os_error().raw_os_error(), Some(libc::EAGAIN) | Some(libc::EINTR))
}

/// Why a [`Watch`] ended the upstream request.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Ended {
    Running,
    CallerGone,
    TimeLimit,
}

/// How long a model's server may send nothing before its request is taken for stuck (founder,
/// 2026-11-29: a slow model is never cut, only a stuck or dead server is). `first` holds until the
/// first piece arrives (a model load, a wait behind other requests, the first reading step);
/// `between` after it (one reading step, a token). While `queued` says the model has other requests
/// in flight, the request waits behind them in llama-server and its first silence does not count.
pub struct Silence {
    pub first: Duration,
    pub between: Duration,
    pub queued: Option<Box<dyn Fn() -> bool + Send>>,
    /// Asked every `probe_every` while nothing arrives: true when the server is alive and working
    /// although it sends nothing (reasoning, a long prompt batch, a slot restore, a tool call written
    /// whole). Each true answer starts the silence again; only a server that is not alive for the
    /// whole limit is stopped.
    pub alive: Option<Box<dyn Fn() -> bool + Send>>,
    pub probe_every: Duration,
}

/// Closes an upstream request as soon as its caller goes away or its server sends nothing for its
/// [`Silence`], so llama-server stops and frees the slot. Stops watching when dropped. Each piece of
/// the answer that arrives ([`Watch::touch`]) starts the silence again: a server still sending is
/// never stopped, however long the answer.
pub struct Watch {
    stop: Arc<AtomicBool>,
    ended: Arc<std::sync::Mutex<Ended>>,
    last: Arc<std::sync::Mutex<Option<std::time::Instant>>>,
}

impl Watch {
    pub fn start(peer: Option<Arc<TcpStream>>, upstream: TcpStream, silence: Option<Silence>) -> Watch {
        let stop = Arc::new(AtomicBool::new(false));
        let ended = Arc::new(std::sync::Mutex::new(Ended::Running));
        let last: Arc<std::sync::Mutex<Option<std::time::Instant>>> = Arc::default();
        let (s, e, l) = (stop.clone(), ended.clone(), last.clone());
        // The last time the server was seen alive while it sent nothing ([`Silence::alive`]), asked on a
        // thread of its own so a slow look never delays noticing a caller that went away.
        let seen_alive: Arc<std::sync::Mutex<Option<std::time::Instant>>> = Arc::default();
        let mut silence = silence;
        if let Some(alive) = silence.as_mut().and_then(|silence| silence.alive.take()) {
            let every = silence.as_ref().map_or(Duration::from_secs(5), |silence| silence.probe_every.max(Duration::from_millis(10)));
            let (s2, l2, a2) = (stop.clone(), last.clone(), seen_alive.clone());
            std::thread::spawn(move || {
                let started = std::time::Instant::now();
                while !s2.load(Ordering::SeqCst) {
                    std::thread::sleep(Duration::from_millis(10).min(every));
                    let piece = *l2.lock().unwrap_or_else(|p| p.into_inner());
                    let seen = *a2.lock().unwrap_or_else(|p| p.into_inner());
                    let quiet_since = [Some(started), piece, seen].into_iter().flatten().max().unwrap_or(started);
                    if quiet_since.elapsed() >= every && !s2.load(Ordering::SeqCst) && alive() {
                        *a2.lock().unwrap_or_else(|p| p.into_inner()) = Some(std::time::Instant::now());
                    }
                }
            });
        }
        std::thread::spawn(move || {
            let mut since = std::time::Instant::now();
            while !s.load(Ordering::SeqCst) {
                let seen = *seen_alive.lock().unwrap_or_else(|p| p.into_inner());
                if let Some(at) = seen.filter(|at| *at > since) {
                    // Alive before the first piece: the wait for it starts again, with its own limit.
                    since = at;
                }
                let piece = (*l.lock().unwrap_or_else(|p| p.into_inner())).map(|at| seen.map_or(at, |s| s.max(at)));
                let stuck = silence.as_ref().is_some_and(|silence| match piece {
                    Some(at) => at.elapsed() >= silence.between,
                    None => {
                        if silence.queued.as_ref().is_some_and(|q| q()) {
                            since = std::time::Instant::now();
                        }
                        since.elapsed() >= silence.first
                    }
                });
                let why = if peer.as_deref().is_some_and(gone) {
                    Ended::CallerGone
                } else if stuck {
                    Ended::TimeLimit
                } else {
                    std::thread::sleep(Duration::from_millis(100));
                    continue;
                };
                *e.lock().unwrap_or_else(|p| p.into_inner()) = why;
                let _ = upstream.shutdown(Shutdown::Both);
                break;
            }
        });
        Watch { stop, ended, last }
    }

    /// A piece of the answer arrived: the silence starts again, now with its `between` limit.
    pub fn touch(&self) {
        *self.last.lock().unwrap_or_else(|p| p.into_inner()) = Some(std::time::Instant::now());
    }

    pub fn ended(&self) -> Ended {
        *self.ended.lock().unwrap_or_else(|p| p.into_inner())
    }
}

impl Drop for Watch {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
    }
}

impl Request {
    pub fn path(&self) -> &str {
        self.target.split('?').next().unwrap_or("")
    }

    pub fn header(&self, name: &str) -> Option<&str> {
        self.headers.iter().find(|(k, _)| k.eq_ignore_ascii_case(name)).map(|(_, v)| v.as_str())
    }
}

/// Writes one chunk per call and flushes it, so each frame reaches the client at once.
pub struct Chunks<'a> {
    w: &'a mut dyn Write,
}

impl Chunks<'_> {
    pub fn send(&mut self, bytes: &[u8]) -> io::Result<()> {
        if bytes.is_empty() {
            return Ok(());
        }
        write!(self.w, "{:x}\r\n", bytes.len())?;
        self.w.write_all(bytes)?;
        self.w.write_all(b"\r\n")?;
        self.w.flush()
    }
}

pub type Streamer = Box<dyn FnOnce(&mut Chunks) -> io::Result<()> + Send>;

pub enum Body {
    Bytes(Vec<u8>),
    Stream(Streamer),
}

pub struct Response {
    pub status: u16,
    pub content_type: String,
    pub body: Body,
}

impl Response {
    pub fn json(status: u16, v: &serde_json::Value) -> Response {
        Response { status, content_type: "application/json; charset=utf-8".into(), body: Body::Bytes(v.to_string().into_bytes()) }
    }

    pub fn raw(status: u16, content_type: &str, bytes: Vec<u8>) -> Response {
        Response { status, content_type: content_type.into(), body: Body::Bytes(bytes) }
    }

    pub fn stream(content_type: &str, f: Streamer) -> Response {
        Response { status: 200, content_type: content_type.into(), body: Body::Stream(f) }
    }

    pub fn error(status: u16, message: &str) -> Response {
        Response::json(status, &serde_json::json!({"error": message}))
    }
}

fn reason(status: u16) -> &'static str {
    match status {
        200 => "OK",
        206 => "Partial Content",
        400 => "Bad Request",
        403 => "Forbidden",
        404 => "Not Found",
        405 => "Method Not Allowed",
        413 => "Content Too Large",
        500 => "Internal Server Error",
        502 => "Bad Gateway",
        503 => "Service Unavailable",
        _ => "Status",
    }
}

/// One line of at most `budget` bytes (the rest of the head's allowance); a longer one or one
/// without its newline is an error, never buffered further.
fn bounded_line(r: &mut impl BufRead, budget: usize) -> io::Result<String> {
    let mut buf = vec![];
    let n = r.take(budget as u64).read_until(b'\n', &mut buf)?;
    if n > 0 && buf.last() != Some(&b'\n') {
        return Err(io::Error::other("HTTP line too long or cut off"));
    }
    Ok(String::from_utf8_lossy(&buf).into_owned())
}

fn read_head(r: &mut impl BufRead) -> io::Result<Option<(String, Vec<(String, String)>)>> {
    let first = bounded_line(r, MAX_HEAD)?;
    if first.is_empty() {
        return Ok(None);
    }
    let mut headers = vec![];
    let mut total = first.len();
    loop {
        let line = bounded_line(r, MAX_HEAD.saturating_sub(total))?;
        let n = line.len();
        total += n;
        if n == 0 || total > MAX_HEAD {
            return Err(io::Error::other("bad HTTP head"));
        }
        let line = line.trim_end();
        if line.is_empty() {
            break;
        }
        if let Some((k, v)) = line.split_once(':') {
            headers.push((k.trim().to_string(), v.trim().to_string()));
        }
    }
    Ok(Some((first.trim_end().to_string(), headers)))
}

fn header<'a>(headers: &'a [(String, String)], name: &str) -> Option<&'a str> {
    headers.iter().find(|(k, _)| k.eq_ignore_ascii_case(name)).map(|(_, v)| v.as_str())
}

/// A message body: by `Content-Length`, chunked, or until the peer closes.
pub struct BodyReader<R: BufRead> {
    inner: R,
    mode: Mode,
}

enum Mode {
    Length(u64),
    Chunk { left: u64, done: bool },
    Eof,
}

impl<R: BufRead> BodyReader<R> {
    fn new(inner: R, headers: &[(String, String)], request: bool) -> BodyReader<R> {
        let chunked = header(headers, "transfer-encoding").is_some_and(|v| v.to_ascii_lowercase().contains("chunked"));
        let mode = if chunked {
            Mode::Chunk { left: 0, done: false }
        } else if let Some(n) = header(headers, "content-length").and_then(|v| v.parse().ok()) {
            Mode::Length(n)
        } else if request {
            Mode::Length(0)
        } else {
            Mode::Eof
        };
        BodyReader { inner, mode }
    }
}

impl<R: BufRead> Read for BodyReader<R> {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        match &mut self.mode {
            Mode::Length(0) => Ok(0),
            Mode::Length(left) => {
                let want = buf.len().min(*left as usize);
                let n = self.inner.read(&mut buf[..want])?;
                if n == 0 {
                    return Err(io::Error::new(io::ErrorKind::UnexpectedEof, "body shorter than Content-Length"));
                }
                *left -= n as u64;
                Ok(n)
            }
            Mode::Eof => self.inner.read(buf),
            Mode::Chunk { left, done } => {
                if *done {
                    return Ok(0);
                }
                if *left == 0 {
                    let mut line = bounded_line(&mut self.inner, 1024)?;
                    if line.trim().is_empty() {
                        // The CRLF after the previous chunk.
                        line = bounded_line(&mut self.inner, 1024)?;
                    }
                    let size = u64::from_str_radix(line.trim().split(';').next().unwrap_or("").trim(), 16).map_err(|_| io::Error::other(format!("bad chunk size {line:?}")))?;
                    if size == 0 {
                        *done = true;
                        // Trailers end with an empty line.
                        for _ in 0..64 {
                            let t = bounded_line(&mut self.inner, MAX_HEAD)?;
                            if t.trim().is_empty() {
                                break;
                            }
                        }
                        return Ok(0);
                    }
                    *left = size;
                }
                let want = buf.len().min(*left as usize);
                let n = self.inner.read(&mut buf[..want])?;
                if n == 0 {
                    return Err(io::Error::new(io::ErrorKind::UnexpectedEof, "truncated chunk"));
                }
                *left -= n as u64;
                Ok(n)
            }
        }
    }
}

pub fn read_request(stream: &TcpStream) -> io::Result<Option<Request>> {
    let mut r = BufReader::new(stream.try_clone()?);
    let Some((first, headers)) = read_head(&mut r)? else { return Ok(None) };
    let mut parts = first.split_whitespace();
    let method = parts.next().unwrap_or("").to_string();
    let target = parts.next().unwrap_or("/").to_string();
    let mut body = vec![];
    BodyReader::new(&mut r, &headers, true).take(MAX_BODY as u64 + 1).read_to_end(&mut body)?;
    if body.len() > MAX_BODY {
        return Err(io::Error::other("request body too large"));
    }
    Ok(Some(Request { method, target, headers, body, peer: stream.try_clone().ok().map(Arc::new) }))
}

pub fn write_response(stream: &mut TcpStream, resp: Response) -> io::Result<()> {
    let status = resp.status;
    match resp.body {
        Body::Bytes(b) => {
            write!(stream, "HTTP/1.1 {status} {}\r\nContent-Type: {}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", reason(status), resp.content_type, b.len())?;
            stream.write_all(&b)?;
            stream.flush()
        }
        Body::Stream(f) => {
            write!(stream, "HTTP/1.1 {status} {}\r\nContent-Type: {}\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n", reason(status), resp.content_type)?;
            stream.flush()?;
            let result = f(&mut Chunks { w: stream });
            stream.write_all(b"0\r\n\r\n")?;
            stream.flush()?;
            result
        }
    }
}

pub type Handler = Arc<dyn Fn(Request) -> Response + Send + Sync>;

/// Serves until `stop` is set (checked between connections; the caller wakes the listener by
/// connecting to it).
pub fn serve(listener: TcpListener, handler: Handler, stop: Arc<AtomicBool>) {
    for conn in listener.incoming() {
        if stop.load(Ordering::SeqCst) {
            break;
        }
        let Ok(mut stream) = conn else { continue };
        let handler = handler.clone();
        std::thread::spawn(move || {
            let _ = stream.set_nodelay(true);
            let _ = stream.set_read_timeout(Some(Duration::from_secs(120)));
            if let Ok(Some(req)) = read_request(&stream) {
                let _ = stream.set_read_timeout(None);
                let resp = handler(req);
                let _ = write_response(&mut stream, resp);
            }
            let _ = stream.shutdown(Shutdown::Both);
        });
    }
}

/// A response from llama-server, its body still to be read.
pub struct Upstream {
    pub status: u16,
    pub headers: Vec<(String, String)>,
    body: BufReader<BodyReader<BufReader<TcpStream>>>,
    socket: TcpStream,
}

impl Upstream {
    /// A handle on the connection that can close it from another thread ([`Watch`]).
    pub fn socket(&self) -> io::Result<TcpStream> {
        self.socket.try_clone()
    }

    pub fn header(&self, name: &str) -> Option<&str> {
        header(&self.headers, name)
    }

    pub fn read_all(mut self) -> io::Result<Vec<u8>> {
        let mut out = vec![];
        self.body.read_to_end(&mut out)?;
        Ok(out)
    }

    /// The next line without its end, `None` at the end of the body.
    pub fn line(&mut self) -> io::Result<Option<String>> {
        let mut buf = vec![];
        if self.body.read_until(b'\n', &mut buf)? == 0 {
            return Ok(None);
        }
        while buf.last().is_some_and(|b| *b == b'\n' || *b == b'\r') {
            buf.pop();
        }
        Ok(Some(String::from_utf8_lossy(&buf).into_owned()))
    }

    /// Reads raw body bytes (pass-through).
    pub fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        self.body.read(buf)
    }
}

/// A request sent to `127.0.0.1:port` whose response is not read yet: its socket can be
/// watched while the server works (a non-streamed answer sends no head until it is done).
pub struct Sent {
    reader: BufReader<TcpStream>,
    socket: TcpStream,
}

impl Sent {
    pub fn socket(&self) -> io::Result<TcpStream> {
        self.socket.try_clone()
    }

    pub fn response(self) -> io::Result<Upstream> {
        let mut r = self.reader;
        let (first, headers) = read_head(&mut r)?.ok_or_else(|| io::Error::new(io::ErrorKind::UnexpectedEof, "no response"))?;
        let status = first.split_whitespace().nth(1).and_then(|c| c.parse().ok()).ok_or_else(|| io::Error::other(format!("bad status line {first:?}")))?;
        let reader = BodyReader::new(r, &headers, false);
        Ok(Upstream { status, headers, body: BufReader::new(reader), socket: self.socket })
    }
}

/// Connects and sends one request. `timeout` bounds connecting and each read.
pub fn send(port: u16, method: &str, target: &str, body: Option<&[u8]>, timeout: Option<Duration>) -> io::Result<Sent> {
    let addr = std::net::SocketAddr::from(([127, 0, 0, 1], port));
    let mut s = match timeout {
        Some(t) => TcpStream::connect_timeout(&addr, t)?,
        None => TcpStream::connect(addr)?,
    };
    s.set_read_timeout(timeout)?;
    s.set_nodelay(true)?;
    let b = body.unwrap_or(&[]);
    let ctype = if body.is_some() { "Content-Type: application/json\r\n" } else { "" };
    write!(s, "{method} {target} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{ctype}Content-Length: {}\r\nConnection: close\r\n\r\n", b.len())?;
    s.write_all(b)?;
    s.flush()?;
    let socket = s.try_clone()?;
    Ok(Sent { reader: BufReader::new(s), socket })
}

/// One request to `127.0.0.1:port`. `timeout` bounds connecting and each read.
pub fn call(port: u16, method: &str, target: &str, body: Option<&[u8]>, timeout: Option<Duration>) -> io::Result<Upstream> {
    send(port, method, target, body, timeout)?.response()
}

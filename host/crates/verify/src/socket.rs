//! `LocalSocket`: small bounded Socket.IO receiver for the installed websocket-only backend.
//!
//! Same Engine.IO handshake as the existing delivery probe; no dependency, browser,
//! Accessibility access or stored token required.
//!
//! Decision (S4, 2026-10-25): the few frames are written by hand on `std::net::TcpStream`, as the
//! Python does with asyncio streams. `rust_socketio` is unmaintained (analysis §3) and
//! `tokio-tungstenite` would add a dependency tree for what is ~150 lines here: the client only
//! needs the RFC 6455 upgrade, masked client frames, unmasked server frames with fragmentation,
//! ping/pong and close, and the Engine.IO `0`/`2`/`3` and Socket.IO `40`/`44` packets.
//! `tests/rust_port/verify/frames_diff.py` runs both clients against scripted fake servers.

use earendel_data::pyjson::{self, Val};
use earendel_host::resident_model::io::PyExc;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{Shutdown, TcpStream, ToSocketAddrs};
use std::time::{Duration, Instant};

/// asyncio's default `StreamReader` limit (`readuntil`).
pub const STREAM_LIMIT: usize = 64 * 1024;
/// Largest message `receive` assembles.
pub const MAX_MESSAGE: u64 = 16 * 1024 * 1024;
const GUID: &str = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11";

/// What `open`/`receive` raise, by the Python exception they correspond to.
#[derive(Debug)]
pub enum SocketError {
    /// `RuntimeError(<reason>)`: handshake, engine, auth, frame, closed, opcode.
    Runtime(&'static str),
    /// `asyncio.IncompleteReadError` (the peer closed mid-read).
    Incomplete,
    /// `asyncio.LimitOverrunError` (an HTTP head longer than the stream limit).
    Limit,
    /// `UnicodeDecodeError` of a message that is not UTF-8.
    Decode,
    /// The sid packet: `json.loads` failed (ValueError) or `['sid']` failed (KeyError/TypeError).
    Py(PyExc),
    /// The connection (OSError) or the open deadline (TimeoutError).
    Io(std::io::Error),
    Timeout,
}

impl SocketError {
    pub fn to_exc(&self) -> PyExc {
        match self {
            SocketError::Runtime(reason) => PyExc::new("RuntimeError", *reason),
            SocketError::Incomplete => PyExc::new("IncompleteReadError", "incomplete read"),
            SocketError::Limit => PyExc::new("LimitOverrunError", "Separator is not found, and chunk exceed the limit"),
            SocketError::Decode => PyExc::new("UnicodeDecodeError", "'utf-8' codec can't decode"),
            SocketError::Py(e) => e.clone(),
            SocketError::Io(e) => PyExc::from_io(e, None),
            SocketError::Timeout => PyExc::new("TimeoutError", ""),
        }
    }

    /// A short name for differential comparisons.
    pub fn name(&self) -> String {
        match self {
            SocketError::Runtime(reason) => format!("RuntimeError:{reason}"),
            SocketError::Incomplete => "IncompleteReadError".into(),
            SocketError::Limit => "LimitOverrunError".into(),
            SocketError::Decode => "UnicodeDecodeError".into(),
            SocketError::Py(e) => e.kind().to_string(),
            SocketError::Io(_) => "OSError".into(),
            SocketError::Timeout => "TimeoutError".into(),
        }
    }
}

fn io_error(e: std::io::Error) -> SocketError {
    match e.kind() {
        std::io::ErrorKind::UnexpectedEof => SocketError::Incomplete,
        std::io::ErrorKind::WouldBlock | std::io::ErrorKind::TimedOut => SocketError::Timeout,
        _ => SocketError::Io(e),
    }
}

fn random(n: usize) -> Vec<u8> {
    let mut bytes = vec![0u8; n];
    if let Ok(mut f) = std::fs::File::open("/dev/urandom") {
        let _ = f.read_exact(&mut bytes);
    }
    bytes
}

/// `base64.b64encode`.
pub fn b64(data: &[u8]) -> String {
    const ABC: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::new();
    for chunk in data.chunks(3) {
        let n = chunk.len();
        let v = (chunk[0] as u32) << 16 | (*chunk.get(1).unwrap_or(&0) as u32) << 8 | *chunk.get(2).unwrap_or(&0) as u32;
        for i in 0..4 {
            if i <= n {
                out.push(ABC[(v >> (18 - 6 * i) & 63) as usize] as char);
            } else {
                out.push('=');
            }
        }
    }
    out
}

/// `hashlib.sha1(data).digest()` (RFC 3174), for the `Sec-WebSocket-Accept` check only.
pub fn sha1(data: &[u8]) -> [u8; 20] {
    let mut h: [u32; 5] = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0];
    let mut message = data.to_vec();
    message.push(0x80);
    while message.len() % 64 != 56 {
        message.push(0);
    }
    message.extend_from_slice(&((data.len() as u64) * 8).to_be_bytes());
    for block in message.chunks(64) {
        let mut w = [0u32; 80];
        for (i, word) in block.chunks(4).enumerate() {
            w[i] = u32::from_be_bytes([word[0], word[1], word[2], word[3]]);
        }
        for i in 16..80 {
            w[i] = (w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16]).rotate_left(1);
        }
        let [mut a, mut b, mut c, mut d, mut e] = h;
        for (i, wi) in w.iter().enumerate() {
            let (f, k) = match i {
                0..=19 => ((b & c) | (!b & d), 0x5A827999),
                20..=39 => (b ^ c ^ d, 0x6ED9EBA1),
                40..=59 => ((b & c) | (b & d) | (c & d), 0x8F1BBCDC),
                _ => (b ^ c ^ d, 0xCA62C1D6),
            };
            let t = a.rotate_left(5).wrapping_add(f).wrapping_add(e).wrapping_add(k).wrapping_add(*wi);
            e = d;
            d = c;
            c = b.rotate_left(30);
            b = a;
            a = t;
        }
        for (x, y) in h.iter_mut().zip([a, b, c, d, e]) {
            *x = x.wrapping_add(y);
        }
    }
    let mut out = [0u8; 20];
    for (i, x) in h.iter().enumerate() {
        out[4 * i..4 * i + 4].copy_from_slice(&x.to_be_bytes());
    }
    out
}

/// One masked client frame, as `LocalSocket.send` builds it.
pub fn client_frame(payload: &[u8], opcode: u8, mask: [u8; 4]) -> Vec<u8> {
    let size = payload.len();
    let mut frame = vec![0x80 | opcode];
    if size < 126 {
        frame.push(0x80 | size as u8);
    } else if size < 65536 {
        frame.push(0xfe);
        frame.extend_from_slice(&(size as u16).to_be_bytes());
    } else {
        frame.push(0xff);
        frame.extend_from_slice(&(size as u64).to_be_bytes());
    }
    frame.extend_from_slice(&mask);
    frame.extend(payload.iter().enumerate().map(|(i, v)| v ^ mask[i % 4]));
    frame
}

/// The client: a buffered reader and a writer on the same connection.
pub struct LocalSocket {
    reader: BufReader<TcpStream>,
    writer: TcpStream,
    deadline: Option<Instant>,
}

/// The background `drain()` of an open socket (Python's `poll_task`).
pub struct Drain {
    stream: TcpStream,
    thread: Option<std::thread::JoinHandle<SocketError>>,
}

impl Drain {
    /// `poll_task.cancel()` + `gather(return_exceptions=True)`: stop reading and wait.
    pub fn cancel(mut self) {
        let _ = self.stream.shutdown(Shutdown::Read);
        if let Some(t) = self.thread.take() {
            let _ = t.join();
        }
    }
}

impl LocalSocket {
    fn connect(host: &str, port: u16, deadline: Option<Instant>) -> Result<TcpStream, SocketError> {
        let addrs: Vec<_> = (host, port).to_socket_addrs().map_err(SocketError::Io)?.collect();
        let mut last = None;
        for addr in addrs {
            let attempt = match deadline {
                Some(d) => TcpStream::connect_timeout(&addr, d.saturating_duration_since(Instant::now()).max(Duration::from_millis(1))),
                None => TcpStream::connect(addr),
            };
            match attempt {
                Ok(s) => return Ok(s),
                Err(e) => last = Some(e),
            }
        }
        Err(last.map(io_error).unwrap_or(SocketError::Runtime("handshake")))
    }

    fn arm(&mut self) -> Result<(), SocketError> {
        if let Some(d) = self.deadline {
            let left = d.saturating_duration_since(Instant::now());
            if left.is_zero() {
                return Err(SocketError::Timeout);
            }
            self.reader.get_ref().set_read_timeout(Some(left)).map_err(SocketError::Io)?;
        }
        Ok(())
    }

    fn read_exact(&mut self, buf: &mut [u8]) -> Result<(), SocketError> {
        let mut filled = 0;
        while filled < buf.len() {
            self.arm()?;
            match self.reader.read(&mut buf[filled..]) {
                Ok(0) => return Err(SocketError::Incomplete),
                Ok(n) => filled += n,
                Err(e) if e.kind() == std::io::ErrorKind::Interrupted => {}
                Err(e) => return Err(io_error(e)),
            }
        }
        Ok(())
    }

    /// `reader.readuntil(b'\r\n\r\n')` with asyncio's limit rules.
    fn read_head(&mut self) -> Result<Vec<u8>, SocketError> {
        let mut head: Vec<u8> = Vec::new();
        loop {
            self.arm()?;
            let available = match self.reader.fill_buf() {
                Ok(b) => b.to_vec(),
                Err(e) if e.kind() == std::io::ErrorKind::Interrupted => continue,
                Err(e) => return Err(io_error(e)),
            };
            if available.is_empty() {
                return Err(SocketError::Incomplete);
            }
            let before = head.len();
            head.extend_from_slice(&available);
            let from = before.saturating_sub(3);
            if let Some(p) = head[from..].windows(4).position(|w| w == b"\r\n\r\n") {
                let isep = from + p;
                let keep = isep + 4 - before;
                self.reader.consume(keep);
                head.truncate(isep + 4);
                if isep > STREAM_LIMIT {
                    return Err(SocketError::Limit);
                }
                return Ok(head);
            }
            self.reader.consume(available.len());
            if head.len() - 3 > STREAM_LIMIT {
                return Err(SocketError::Limit);
            }
        }
    }

    /// `open(upstream, token)`: the upgrade, Engine.IO open, Socket.IO connect; the sid.
    pub fn open(host: &str, port: u16, token: &str, deadline: Option<Instant>) -> Result<(LocalSocket, Val), SocketError> {
        let stream = Self::connect(host, port, deadline)?;
        let writer = stream.try_clone().map_err(SocketError::Io)?;
        let mut socket = LocalSocket { reader: BufReader::with_capacity(STREAM_LIMIT, stream), writer, deadline };
        let key = b64(&random(16));
        let request = format!(
            "GET /ws/socket.io/?EIO=4&transport=websocket HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        );
        socket.writer.write_all(request.as_bytes()).map_err(SocketError::Io)?;
        let head = socket.read_head()?;
        let accept = b64(&sha1(format!("{key}{GUID}").as_bytes()));
        let first = head.split(|b| *b == b'\r').next().unwrap_or(&[]);
        let first = match head.windows(2).position(|w| w == b"\r\n") {
            Some(p) => &head[..p],
            None => first,
        };
        let has = |data: &[u8], needle: &[u8]| data.windows(needle.len()).any(|w| w == needle);
        if !has(first, b" 101 ") || !has(&head, accept.as_bytes()) {
            return Err(SocketError::Runtime("handshake"));
        }
        if !socket.receive()?.starts_with('0') {
            return Err(SocketError::Runtime("engine"));
        }
        let mut connect = String::from("40");
        connect.push_str(&crate::val::dumps(&Val::dict(vec![("token", Val::Str(token.to_string()))])));
        socket.send(connect.as_bytes(), 1)?;
        loop {
            let packet = socket.receive()?;
            if packet == "2" {
                socket.send(b"3", 1)?;
            } else if let Some(rest) = packet.strip_prefix("40") {
                let value = pyjson::loads_str(rest).map_err(|_| SocketError::Py(PyExc::new("JSONDecodeError", "Expecting value")))?;
                let sid = match &value {
                    Val::Dict(_) => value.get("sid").cloned().ok_or_else(|| SocketError::Py(PyExc::new("KeyError", "'sid'")))?,
                    Val::List(_) | Val::Str(_) => return Err(SocketError::Py(PyExc::new("TypeError", "indices must be integers or slices, not str"))),
                    _ => return Err(SocketError::Py(PyExc::new("TypeError", "object is not subscriptable"))),
                };
                socket.deadline = None;
                let _ = socket.reader.get_ref().set_read_timeout(None);
                return Ok((socket, sid));
            } else if packet.starts_with("44") {
                return Err(SocketError::Runtime("auth"));
            }
        }
    }

    /// `send(text, opcode)`: one masked frame.
    pub fn send(&mut self, payload: &[u8], opcode: u8) -> Result<(), SocketError> {
        let mut mask = [0u8; 4];
        mask.copy_from_slice(&random(4));
        self.writer.write_all(&client_frame(payload, opcode, mask)).map_err(SocketError::Io)
    }

    /// `receive()`: one text message (fragments joined, pings answered, pongs skipped).
    pub fn receive(&mut self) -> Result<String, SocketError> {
        let mut chunks: Vec<u8> = Vec::new();
        loop {
            let mut ab = [0u8; 2];
            self.read_exact(&mut ab)?;
            let (a, b) = (ab[0], ab[1]);
            let mut size = (b & 127) as u64;
            if size == 126 {
                let mut n = [0u8; 2];
                self.read_exact(&mut n)?;
                size = u16::from_be_bytes(n) as u64;
            } else if size == 127 {
                let mut n = [0u8; 8];
                self.read_exact(&mut n)?;
                size = u64::from_be_bytes(n);
            }
            if b & 128 != 0 || size.saturating_add(chunks.len() as u64) > MAX_MESSAGE {
                return Err(SocketError::Runtime("frame"));
            }
            let mut payload = vec![0u8; size as usize];
            self.read_exact(&mut payload)?;
            let opcode = a & 15;
            match opcode {
                8 => return Err(SocketError::Runtime("closed")),
                9 => {
                    self.send(&payload, 10)?;
                    continue;
                }
                10 => continue,
                0..=2 => {}
                _ => return Err(SocketError::Runtime("opcode")),
            }
            chunks.extend_from_slice(&payload);
            if a & 128 != 0 {
                return String::from_utf8(chunks).map_err(|_| SocketError::Decode);
            }
        }
    }

    /// `drain()` until the connection fails (the error ends it).
    pub fn drain_forever(&mut self) -> SocketError {
        loop {
            match self.receive() {
                Ok(packet) if packet == "2" => {
                    if let Err(e) = self.send(b"3", 1) {
                        return e;
                    }
                }
                Ok(_) => {}
                Err(e) => return e,
            }
        }
    }

    /// `asyncio.create_task(socket.drain())`.
    pub fn spawn_drain(mut self) -> Result<Drain, SocketError> {
        let stream = self.writer.try_clone().map_err(SocketError::Io)?;
        let thread = std::thread::Builder::new()
            .name("earendel-verify-drain".into())
            .spawn(move || self.drain_forever())
            .map_err(SocketError::Io)?;
        Ok(Drain { stream, thread: Some(thread) })
    }

    /// `close()`.
    pub fn close(self) {
        let _ = self.writer.shutdown(Shutdown::Both);
    }
}

/// `close()` of a socket whose reader runs in a [`Drain`].
pub fn close_drained(drain: &Drain) {
    let _ = drain.stream.shutdown(Shutdown::Both);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn accept_key_of_rfc_6455() {
        let accept = b64(&sha1(format!("dGhlIHNhbXBsZSBub25jZQ=={GUID}").as_bytes()));
        assert_eq!(accept, "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=");
        assert_eq!(b64(b"ab"), "YWI=");
    }

    #[test]
    fn frame_lengths() {
        assert_eq!(client_frame(b"3", 1, [0; 4]), vec![0x81, 0x81, 0, 0, 0, 0, b'3']);
        assert_eq!(&client_frame(&[0; 126], 1, [0; 4])[..4], &[0x81, 0xfe, 0, 126]);
        assert_eq!(&client_frame(&vec![0; 65536], 2, [0; 4])[..2], &[0x82, 0xff]);
    }
}

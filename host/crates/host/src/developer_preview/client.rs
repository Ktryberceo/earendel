//! `http.client.HTTPConnection` (CPython 3.12) as the preview proxy and the owned API's
//! readiness check use it: one request with `Connection`/`Content-Type` headers on a fresh
//! connection, the response head, and `response.read(amt)` with fixed-length, until-EOF and
//! chunked bodies.

use std::io::{self, Write};
use std::net::{IpAddr, SocketAddr};
use std::sync::Arc;
use std::time::Duration;

use socket2::{Domain, Socket, Type};

use super::http::{self, latin1, latin1_bytes, read_header_lines, HeadersError, Message, Reader, MAX_HEADERS, MAX_LINE};

/// `_MIN_READ_BUF_SIZE`
const MIN_READ: i128 = 1 << 20;
/// `_MAXINTERIMRESPONSES`
const MAX_INTERIM: usize = 100;

/// What escapes `http.client`.
#[derive(Debug)]
pub enum ClientError {
    /// `OSError` (connection refused, timeouts, closed sockets).
    Os(io::Error),
    /// An `HTTPException` (`InvalidURL`, `BadStatusLine`, `LineTooLong`, `IncompleteRead`,
    /// `UnknownProtocol`, `RemoteDisconnected`, too many headers).
    Http(&'static str),
    /// `ValueError` (a method with control characters, a non-ASCII request line, an illegal
    /// header value): Python's callers do not catch it.
    Value(&'static str),
}

impl From<io::Error> for ClientError {
    fn from(error: io::Error) -> Self {
        ClientError::Os(error)
    }
}

impl From<HeadersError> for ClientError {
    fn from(error: HeadersError) -> Self {
        match error {
            HeadersError::LineTooLong => ClientError::Http("line_too_long"),
            HeadersError::TooMany => ClientError::Http("too_many_headers"),
            HeadersError::Os(error) => ClientError::Os(error),
        }
    }
}

/// `HTTPConnection(host, port, timeout).connect()`: `socket.create_connection` (the socket's
/// timeout applies to every later operation) and `TCP_NODELAY`.
pub fn connect(host: &str, port: u16, timeout: Duration) -> Result<Arc<Socket>, ClientError> {
    let address: IpAddr = host.parse().map_err(|_| ClientError::Os(io::Error::from(io::ErrorKind::InvalidInput)))?;
    let address = SocketAddr::new(address, port);
    let socket = Socket::new(if address.is_ipv6() { Domain::IPV6 } else { Domain::IPV4 }, Type::STREAM, None)?;
    socket.set_nosigpipe(true)?;
    socket.connect_timeout(&address.into(), timeout)?;
    socket.set_read_timeout(Some(timeout))?;
    socket.set_write_timeout(Some(timeout))?;
    socket.set_tcp_nodelay(true)?;
    Ok(Arc::new(socket))
}

/// `connection.request(method, url, body=body, headers=headers)` on a connected socket whose
/// peer is `host:port` (for the automatic `Host` header).
pub fn send_request(socket: &Socket, host: &str, port: u16, method: &str, url: &str, headers: &[(&str, &str)], body: Option<&[u8]>) -> Result<(), ClientError> {
    // putrequest: _validate_method, _validate_path, the ASCII request line.
    if method.chars().any(|c| c <= '\x1f') {
        return Err(ClientError::Value("method_control_character"));
    }
    let url = if url.is_empty() { "/" } else { url };
    if url.chars().any(|c| c <= '\x20' || c == '\x7f') {
        return Err(ClientError::Http("invalid_url"));
    }
    let request_line = format!("{method} {url} HTTP/1.1");
    if !request_line.is_ascii() {
        return Err(ClientError::Value("request_line_not_ascii"));
    }
    let mut buffer: Vec<Vec<u8>> = vec![request_line.into_bytes()];
    let names: Vec<String> = headers.iter().map(|(name, _)| name.to_ascii_lowercase()).collect();
    if !names.iter().any(|n| n == "host") {
        let wrapped = if host.contains(':') { format!("[{host}]") } else { host.to_owned() };
        let value = if port == 80 { wrapped } else { format!("{wrapped}:{port}") };
        buffer.push(header("Host", &value)?);
    }
    if !names.iter().any(|n| n == "accept-encoding") {
        buffer.push(header("Accept-Encoding", "identity")?);
    }
    if !names.iter().any(|n| n == "content-length") && !names.iter().any(|n| n == "transfer-encoding") {
        // _get_content_length: bytes give their length; no body gives 0 for PATCH/POST/PUT.
        let length = match body {
            Some(body) => Some(body.len()),
            None if ["PATCH", "POST", "PUT"].contains(&py_upper(method).as_str()) => Some(0),
            None => None,
        };
        if let Some(length) = length {
            buffer.push(header("Content-Length", &length.to_string())?);
        }
    }
    for (name, value) in headers {
        buffer.push(header(name, value)?);
    }
    // _send_output: head and body in separate sends; an empty body is not sent.
    buffer.push(Vec::new());
    buffer.push(Vec::new());
    let head = buffer.join(&b"\r\n"[..]);
    let mut writer = socket;
    writer.write_all(&head)?;
    if let Some(body) = body.filter(|b| !b.is_empty()) {
        writer.write_all(body)?;
    }
    Ok(())
}

/// `method.upper()` for the ASCII-or-Latin-1 methods the preview forwards.
fn py_upper(method: &str) -> String {
    pycompat::text::upper(method)
}

/// `putheader(name, value)`: `_is_legal_header_name`, Latin-1 values, `_is_illegal_header_value`.
fn header(name: &str, value: &str) -> Result<Vec<u8>, ClientError> {
    if !name.is_ascii() {
        return Err(ClientError::Value("header_name_not_ascii"));
    }
    let legal_name = {
        let bytes = name.as_bytes();
        let space = |b: u8| matches!(b, b' ' | b'\t' | b'\n' | b'\r' | b'\x0b' | b'\x0c');
        !bytes.is_empty() && bytes[0] != b':' && !space(bytes[0]) && bytes[1..].iter().all(|&b| b != b':' && b != b'\r' && b != b'\n')
    };
    if !legal_name {
        return Err(ClientError::Value("invalid_header_name"));
    }
    let value = latin1_bytes(value).ok_or(ClientError::Value("header_value_not_latin1"))?;
    // rb'\n(?![ \t])|\r(?![ \t\n])'
    for (index, byte) in value.iter().enumerate() {
        let next = value.get(index + 1).copied();
        let illegal = match byte {
            b'\n' => !matches!(next, Some(b' ' | b'\t')),
            b'\r' => !matches!(next, Some(b' ' | b'\t' | b'\n')),
            _ => false,
        };
        if illegal {
            return Err(ClientError::Value("invalid_header_value"));
        }
    }
    let mut line = name.as_bytes().to_vec();
    line.extend_from_slice(b": ");
    line.extend_from_slice(&value);
    Ok(line)
}

/// `HTTPResponse` after `begin()`.
#[derive(Debug)]
pub struct Response {
    pub status: u16,
    pub headers: Message,
    chunked: bool,
    chunk_left: Option<i128>,
    /// `response.length`: bytes left of a fixed-length body.
    pub length: Option<i128>,
    head: bool,
    /// `self.fp is None`
    closed: bool,
}

/// `HTTPResponse._read_status()`
fn read_status(reader: &mut Reader) -> Result<(String, u16), ClientError> {
    let line = latin1(&reader.readline(MAX_LINE + 1)?);
    if line.chars().count() > MAX_LINE {
        return Err(ClientError::Http("line_too_long"));
    }
    if line.is_empty() {
        return Err(ClientError::Http("remote_disconnected"));
    }
    let words = http::split(&line, Some(2));
    let (version, status) = match words.as_slice() {
        [version, status, ..] => (*version, *status),
        _ => ("", ""),
    };
    if !version.starts_with("HTTP/") {
        return Err(ClientError::Http("bad_status_line"));
    }
    match http::int10(status) {
        Some(code) if (100..=999).contains(&code) => Ok((version.to_owned(), code as u16)),
        _ => Err(ClientError::Http("bad_status_line")),
    }
}

/// `connection.getresponse()` for a request with `method`.
pub fn read_response(reader: &mut Reader, method: &str) -> Result<Response, ClientError> {
    let mut status_line = None;
    for _ in 0..MAX_INTERIM {
        let (version, status) = read_status(reader)?;
        if status != 100 {
            status_line = Some((version, status));
            break;
        }
        read_header_lines(reader)?;
    }
    let (version, status) = status_line.ok_or(ClientError::Http("too_many_interim_responses"))?;
    let version = if version == "HTTP/1.0" || version == "HTTP/0.9" {
        10
    } else if version.starts_with("HTTP/1.") {
        11
    } else {
        return Err(ClientError::Http("unknown_protocol"));
    };
    let headers = Message::from_lines(&read_header_lines(reader)?);
    let chunked = headers.get("transfer-encoding").is_some_and(|value| pycompat::text::lower(value) == "chunked");
    let _will_close = check_close(&headers, version);
    let mut length = match headers.get("content-length") {
        Some(value) if !value.is_empty() && !chunked => http::int10(value).filter(|&n| n >= 0),
        _ => None,
    };
    let head = method == "HEAD";
    if status == 204 || status == 304 || (100..200).contains(&status) || head {
        length = Some(0);
    }
    Ok(Response { status, headers, chunked, chunk_left: None, length, head, closed: false })
}

/// `HTTPResponse._check_close()` (no observable effect on a connection used once).
fn check_close(headers: &Message, version: u8) -> bool {
    let connection = headers.get("connection").map(pycompat::text::lower);
    if version == 11 {
        return connection.is_some_and(|c| c.contains("close"));
    }
    if headers.get("keep-alive").is_some_and(|v| !v.is_empty()) {
        return false;
    }
    if connection.is_some_and(|c| c.contains("keep-alive")) {
        return false;
    }
    !headers.get("proxy-connection").map(pycompat::text::lower).is_some_and(|c| c.contains("keep-alive"))
}

impl Response {
    /// `response.getheader(name, default)`: every value joined with `', '`.
    pub fn getheader(&self, name: &str) -> Option<String> {
        let values = self.headers.get_all(name);
        (!values.is_empty()).then(|| values.join(", "))
    }

    /// `response.read(amt)`
    pub fn read(&mut self, reader: &mut Reader, amt: usize) -> Result<Vec<u8>, ClientError> {
        if self.closed {
            return Ok(Vec::new());
        }
        if self.head {
            self.closed = true;
            return Ok(Vec::new());
        }
        if self.chunked {
            return self.read_chunked(reader, amt as i128);
        }
        let mut amt = amt as i128;
        if let Some(length) = self.length {
            if amt > length {
                amt = length;
            }
        }
        let data = reader.read(amt.max(0) as usize)?;
        if data.is_empty() && amt != 0 {
            self.closed = true;
        } else if let Some(length) = self.length.as_mut() {
            *length -= data.len() as i128;
            if *length == 0 {
                self.closed = true;
            }
        }
        Ok(data)
    }

    /// `_safe_read(amt)`: exactly `amt` bytes or `IncompleteRead`. A negative amount comes from a
    /// negative chunk size: `fp.read(-1)` reads to EOF (Python then always fails on the next
    /// chunk's CRLF, so the bytes are dropped as they arrive instead of kept: same outcome and
    /// timing, bounded memory, D9), and `fp.read(n)` below -1 is `BufferedReader`'s `ValueError`.
    fn safe_read(reader: &mut Reader, amt: i128) -> Result<Vec<u8>, ClientError> {
        let first = amt.min(MIN_READ);
        if first == -1 {
            reader.discard_to_eof()?;
            return Ok(Vec::new());
        }
        if first < -1 {
            return Err(ClientError::Value("read length must be non-negative or -1"));
        }
        let data = reader.read(first as usize)?;
        if data.len() as i128 >= amt {
            return Ok(data);
        }
        if (data.len() as i128) < first {
            return Err(ClientError::Http("incomplete_read"));
        }
        let mut data = data;
        let mut cursize = first;
        loop {
            let delta = cursize.min(amt - cursize);
            data.extend(reader.read(delta.max(0) as usize)?);
            if data.len() as i128 >= amt {
                return Ok(data);
            }
            cursize += delta;
            if (data.len() as i128) < cursize {
                return Err(ClientError::Http("incomplete_read"));
            }
        }
    }

    /// `_read_next_chunk_size()`; `None` is its `ValueError`.
    fn next_chunk_size(reader: &mut Reader) -> Result<Option<i128>, ClientError> {
        let line = reader.readline(MAX_LINE + 1)?;
        if line.len() > MAX_LINE {
            return Err(ClientError::Http("line_too_long"));
        }
        let line = match line.iter().position(|&b| b == b';') {
            Some(index) => &line[..index],
            None => &line[..],
        };
        Ok(http::int16(line))
    }

    /// `_read_and_discard_trailer()`
    fn discard_trailer(reader: &mut Reader) -> Result<(), ClientError> {
        let mut read = 0;
        loop {
            let line = reader.readline(MAX_LINE + 1)?;
            if line.len() > MAX_LINE {
                return Err(ClientError::Http("line_too_long"));
            }
            if line.is_empty() || line == b"\r\n" || line == b"\n" {
                return Ok(());
            }
            read += 1;
            if read > MAX_HEADERS {
                return Err(ClientError::Http("too_many_trailers"));
            }
        }
    }

    /// `_get_chunk_left()`
    fn chunk_left(&mut self, reader: &mut Reader) -> Result<Option<i128>, ClientError> {
        let mut left = self.chunk_left;
        if left.is_none_or(|n| n == 0) {
            if left.is_some() {
                Self::safe_read(reader, 2)?;
            }
            let size = Self::next_chunk_size(reader)?.ok_or(ClientError::Http("incomplete_read"))?;
            if size == 0 {
                Self::discard_trailer(reader)?;
                self.closed = true;
                left = None;
            } else {
                left = Some(size);
            }
            self.chunk_left = left;
        }
        Ok(left)
    }

    /// `_read_chunked(amt)`
    fn read_chunked(&mut self, reader: &mut Reader, amt: i128) -> Result<Vec<u8>, ClientError> {
        let mut amt = amt;
        let mut value = Vec::new();
        while let Some(left) = self.chunk_left(reader)? {
            if amt <= left {
                value.extend(Self::safe_read(reader, amt)?);
                self.chunk_left = Some(left - amt);
                break;
            }
            value.extend(Self::safe_read(reader, left)?);
            amt -= left;
            self.chunk_left = Some(0);
        }
        Ok(value)
    }
}

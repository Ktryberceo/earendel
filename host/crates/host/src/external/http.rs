//! A small HTTP/1.1 client and server reader for loopback only: the external servers talk to the
//! host on 127.0.0.1:47321 and serve MCP's streamable HTTP on 127.0.0.1. One request per
//! connection (`Connection: close`), request bodies by `Content-Length`; no TLS, because nothing
//! here leaves the Mac.

use std::io::{BufRead, BufReader, Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::time::Duration;

/// Largest request or response body read (a document or an artifact listing, not a model file).
pub const MAX_BODY: usize = 32 * 1024 * 1024;
/// Largest header block.
const MAX_HEAD: usize = 64 * 1024;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Response {
    pub status: u16,
    pub headers: Vec<(String, String)>,
    pub body: Vec<u8>,
}

impl Response {
    pub fn json(&self) -> Option<serde_json::Value> {
        serde_json::from_slice(&self.body).ok()
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Request {
    pub method: String,
    pub path: String,
    /// Header names in lower case.
    pub headers: Vec<(String, String)>,
    pub body: Vec<u8>,
}

impl Request {
    pub fn header(&self, name: &str) -> Option<&str> {
        self.headers.iter().find(|(k, _)| k == name).map(|(_, v)| v.as_str())
    }
}

/// True for 127.0.0.0/8 and ::1: the only peers the external servers answer.
pub fn is_loopback(addr: &SocketAddr) -> bool {
    addr.ip().is_loopback()
}

/// One request to `addr` (always a loopback address); the whole response is read.
pub fn request(addr: SocketAddr, method: &str, path: &str, headers: &[(&str, String)], body: Option<&[u8]>, timeout: Duration) -> std::io::Result<Response> {
    if !is_loopback(&addr) {
        return Err(std::io::Error::new(std::io::ErrorKind::PermissionDenied, "loopback only"));
    }
    if headers.iter().any(|(_, v)| v.contains(['\r', '\n'])) || path.contains(['\r', '\n', ' ']) {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "line break in a header or path"));
    }
    let mut stream = TcpStream::connect_timeout(&addr, timeout.min(Duration::from_secs(10)))?;
    stream.set_read_timeout(Some(timeout))?;
    stream.set_write_timeout(Some(Duration::from_secs(30)))?;
    let mut head = format!("{method} {path} HTTP/1.1\r\nHost: {addr}\r\nConnection: close\r\n");
    for (name, value) in headers {
        head.push_str(&format!("{name}: {value}\r\n"));
    }
    let body = body.unwrap_or(&[]);
    if !body.is_empty() || method == "POST" {
        head.push_str(&format!("Content-Length: {}\r\n", body.len()));
    }
    head.push_str("\r\n");
    stream.write_all(head.as_bytes())?;
    stream.write_all(body)?;
    stream.flush()?;
    read_response(&mut BufReader::new(stream))
}

fn bad(text: &str) -> std::io::Error {
    std::io::Error::new(std::io::ErrorKind::InvalidData, text.to_string())
}

/// The first line and the header lines up to the blank line, as (lower-case name, value).
fn read_head(reader: &mut dyn BufRead) -> std::io::Result<(String, Vec<(String, String)>)> {
    let mut first = String::new();
    let mut total = reader.read_line(&mut first)?;
    if total == 0 {
        return Err(bad("empty"));
    }
    let mut headers = Vec::new();
    loop {
        let mut line = String::new();
        let n = reader.read_line(&mut line)?;
        total += n;
        if n == 0 || total > MAX_HEAD {
            return Err(bad("header block"));
        }
        let line = line.trim_end_matches(['\r', '\n']);
        if line.is_empty() {
            break;
        }
        if let Some((name, value)) = line.split_once(':') {
            headers.push((name.trim().to_ascii_lowercase(), value.trim().to_string()));
        }
    }
    Ok((first.trim_end_matches(['\r', '\n']).to_string(), headers))
}

fn content_length(headers: &[(String, String)]) -> std::io::Result<Option<usize>> {
    match headers.iter().find(|(k, _)| k == "content-length") {
        None => Ok(None),
        Some((_, v)) => match v.parse::<usize>() {
            Ok(n) if n <= MAX_BODY => Ok(Some(n)),
            _ => Err(bad("content-length")),
        },
    }
}

fn read_chunked(reader: &mut dyn BufRead) -> std::io::Result<Vec<u8>> {
    let mut body = Vec::new();
    loop {
        let mut size = String::new();
        reader.read_line(&mut size)?;
        let size = usize::from_str_radix(size.trim().split(';').next().unwrap_or(""), 16).map_err(|_| bad("chunk size"))?;
        if size == 0 {
            let mut end = String::new();
            reader.read_line(&mut end)?;
            return Ok(body);
        }
        if body.len() + size > MAX_BODY {
            return Err(bad("body too large"));
        }
        let start = body.len();
        body.resize(start + size, 0);
        reader.read_exact(&mut body[start..])?;
        let mut crlf = [0u8; 2];
        reader.read_exact(&mut crlf)?;
    }
}

pub fn read_response(reader: &mut dyn BufRead) -> std::io::Result<Response> {
    let (status_line, headers) = read_head(reader)?;
    let status = status_line.split_whitespace().nth(1).and_then(|s| s.parse::<u16>().ok()).ok_or_else(|| bad("status line"))?;
    let chunked = headers.iter().any(|(k, v)| k == "transfer-encoding" && v.to_ascii_lowercase().contains("chunked"));
    let body = if chunked {
        read_chunked(reader)?
    } else if let Some(n) = content_length(&headers)? {
        let mut body = vec![0u8; n];
        reader.read_exact(&mut body)?;
        body
    } else {
        let mut body = Vec::new();
        reader.take(MAX_BODY as u64 + 1).read_to_end(&mut body)?;
        if body.len() > MAX_BODY {
            return Err(bad("body too large"));
        }
        body
    };
    Ok(Response { status, headers, body })
}

/// The request a client sent (no chunked uploads: MCP clients send a Content-Length).
pub fn read_request(reader: &mut dyn BufRead) -> std::io::Result<Request> {
    let (line, headers) = read_head(reader)?;
    let mut parts = line.split_whitespace();
    let (Some(method), Some(path), Some(version)) = (parts.next(), parts.next(), parts.next()) else { return Err(bad("request line")) };
    if !version.starts_with("HTTP/1.") {
        return Err(bad("version"));
    }
    let body = match content_length(&headers)? {
        Some(n) => {
            let mut body = vec![0u8; n];
            reader.read_exact(&mut body)?;
            body
        }
        None => Vec::new(),
    };
    Ok(Request { method: method.to_string(), path: path.to_string(), headers, body })
}

pub fn reason(status: u16) -> &'static str {
    match status {
        200 => "OK",
        202 => "Accepted",
        204 => "No Content",
        400 => "Bad Request",
        401 => "Unauthorized",
        403 => "Forbidden",
        404 => "Not Found",
        405 => "Method Not Allowed",
        406 => "Not Acceptable",
        413 => "Payload Too Large",
        415 => "Unsupported Media Type",
        _ => "Error",
    }
}

pub fn write_response(writer: &mut dyn Write, status: u16, headers: &[(&str, String)], body: &[u8]) -> std::io::Result<()> {
    let mut head = format!("HTTP/1.1 {status} {}\r\nConnection: close\r\nContent-Length: {}\r\n", reason(status), body.len());
    for (name, value) in headers {
        head.push_str(&format!("{name}: {value}\r\n"));
    }
    head.push_str("\r\n");
    writer.write_all(head.as_bytes())?;
    writer.write_all(body)?;
    writer.flush()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn requests_and_responses_parse_with_lengths_and_chunks() {
        let raw = b"POST /mcp HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{}";
        let req = read_request(&mut &raw[..]).unwrap();
        assert_eq!((req.method.as_str(), req.path.as_str(), req.body.as_slice()), ("POST", "/mcp", &b"{}"[..]));
        assert_eq!(req.header("content-type"), Some("application/json"));
        let raw = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n2\r\nde\r\n0\r\n\r\n";
        let res = read_response(&mut &raw[..]).unwrap();
        assert_eq!((res.status, res.body.as_slice()), (200, &b"abcde"[..]));
        let raw = b"HTTP/1.1 404 Not Found\r\nContent-Length: 2\r\n\r\n{}";
        assert_eq!(read_response(&mut &raw[..]).unwrap().status, 404);
        assert!(read_request(&mut &b"GARBAGE\r\n\r\n"[..]).is_err());
        let huge = format!("POST / HTTP/1.1\r\nContent-Length: {}\r\n\r\n", MAX_BODY + 1);
        assert!(read_request(&mut huge.as_bytes()).is_err());
    }

    #[test]
    fn only_loopback_peers_and_no_header_injection() {
        let outside: SocketAddr = "192.168.1.2:47321".parse().unwrap();
        assert_eq!(request(outside, "GET", "/", &[], None, Duration::from_secs(1)).unwrap_err().kind(), std::io::ErrorKind::PermissionDenied);
        assert!(is_loopback(&"127.0.0.1:1".parse().unwrap()) && is_loopback(&"[::1]:1".parse().unwrap()));
        let local: SocketAddr = "127.0.0.1:9".parse().unwrap();
        let err = request(local, "GET", "/", &[("X", "a\r\nInjected: 1".to_string())], None, Duration::from_secs(1)).unwrap_err();
        assert_eq!(err.kind(), std::io::ErrorKind::InvalidInput);
        let mut out = Vec::new();
        write_response(&mut out, 202, &[], b"").unwrap();
        assert!(String::from_utf8(out).unwrap().starts_with("HTTP/1.1 202 Accepted\r\n"));
    }
}

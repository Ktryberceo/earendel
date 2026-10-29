//! The parts of CPython 3.12's `http.server`, `http.client`, `email` and `urllib.parse` that the
//! preview and the owned API go through, byte for byte: buffered socket reads
//! (`socket.makefile('rb')`), header blocks (`http.client._read_headers` and the `email`
//! feed parser with the `compat32` policy), `str.split`, `str.isdigit` and `int()` on the
//! ISO-8859-1 text Python decodes requests into, `urlsplit` and `unquote` for origin-form
//! targets, the reason phrases of `BaseHTTPRequestHandler.responses` and
//! `email.utils.formatdate(usegmt=True)`.
//!
//! Python decodes request and response heads as ISO-8859-1, so every byte is one character
//! U+0000–U+00FF; this module keeps such text as `String`s of those characters.

use std::io::{self, Read};
use std::sync::Arc;

use socket2::Socket;

/// `http.client._MAXLINE`
pub const MAX_LINE: usize = 65536;
/// `http.client._MAXHEADERS`
pub const MAX_HEADERS: usize = 100;
/// `io.DEFAULT_BUFFER_SIZE`
const BUFFER: usize = 8192;
/// `sys.get_int_max_str_digits()` (CPython's default limit for `int(str)` in base 10).
const MAX_STR_DIGITS: usize = 4300;

/// `BaseHTTPRequestHandler.version_string()` of the interpreter the app ships (D6: 3.12.14).
pub const SERVER_VERSION: &str = "BaseHTTP/0.6 Python/3.12.14";

/// `BaseHTTPRequestHandler.responses[code][0]` (CPython 3.12 `http.HTTPStatus` phrases).
pub fn reason(code: u16) -> &'static str {
    match code {
        100 => "Continue",
        101 => "Switching Protocols",
        102 => "Processing",
        103 => "Early Hints",
        200 => "OK",
        201 => "Created",
        202 => "Accepted",
        203 => "Non-Authoritative Information",
        204 => "No Content",
        205 => "Reset Content",
        206 => "Partial Content",
        207 => "Multi-Status",
        208 => "Already Reported",
        226 => "IM Used",
        300 => "Multiple Choices",
        301 => "Moved Permanently",
        302 => "Found",
        303 => "See Other",
        304 => "Not Modified",
        305 => "Use Proxy",
        307 => "Temporary Redirect",
        308 => "Permanent Redirect",
        400 => "Bad Request",
        401 => "Unauthorized",
        402 => "Payment Required",
        403 => "Forbidden",
        404 => "Not Found",
        405 => "Method Not Allowed",
        406 => "Not Acceptable",
        407 => "Proxy Authentication Required",
        408 => "Request Timeout",
        409 => "Conflict",
        410 => "Gone",
        411 => "Length Required",
        412 => "Precondition Failed",
        413 => "Request Entity Too Large",
        414 => "Request-URI Too Long",
        415 => "Unsupported Media Type",
        416 => "Requested Range Not Satisfiable",
        417 => "Expectation Failed",
        418 => "I'm a Teapot",
        421 => "Misdirected Request",
        422 => "Unprocessable Entity",
        423 => "Locked",
        424 => "Failed Dependency",
        425 => "Too Early",
        426 => "Upgrade Required",
        428 => "Precondition Required",
        429 => "Too Many Requests",
        431 => "Request Header Fields Too Large",
        451 => "Unavailable For Legal Reasons",
        500 => "Internal Server Error",
        501 => "Not Implemented",
        502 => "Bad Gateway",
        503 => "Service Unavailable",
        504 => "Gateway Timeout",
        505 => "HTTP Version Not Supported",
        506 => "Variant Also Negotiates",
        507 => "Insufficient Storage",
        508 => "Loop Detected",
        510 => "Not Extended",
        511 => "Network Authentication Required",
        _ => "",
    }
}

// ---------------------------------------------------------------------------------------------
// ISO-8859-1 text

/// `str(raw, 'iso-8859-1')`
pub fn latin1(raw: &[u8]) -> String {
    raw.iter().map(|&b| char::from(b)).collect()
}

/// `text.encode('latin-1', 'strict')`; `None` is Python's `UnicodeEncodeError`.
pub fn latin1_bytes(text: &str) -> Option<Vec<u8>> {
    text.chars().map(|c| u8::try_from(u32::from(c)).ok()).collect()
}

/// `str.split(None, maxsplit)` (`None` for no limit): Unicode whitespace, as Python's `str`.
pub fn split(text: &str, maxsplit: Option<usize>) -> Vec<&str> {
    let space = pycompat::text::is_space;
    let mut parts = Vec::new();
    let mut rest = text.trim_start_matches(space);
    while !rest.is_empty() {
        if maxsplit.is_some_and(|limit| parts.len() == limit) {
            parts.push(rest);
            break;
        }
        let end = rest.find(space).unwrap_or(rest.len());
        parts.push(&rest[..end]);
        rest = rest[end..].trim_start_matches(space);
    }
    parts
}

/// `str.isdigit()` of a whole string (False when empty).
pub fn isdigit(text: &str) -> bool {
    !text.is_empty() && text.chars().all(pycompat::text::is_digit)
}

/// The value of `int(text)` (base 10), saturating far beyond any bound the callers compare
/// with; `None` is Python's `ValueError` (also for more than 4300 digits).
pub fn int10(text: &str) -> Option<i128> {
    // `_PyUnicode_TransformDecimalAndSpaceToASCII`: whitespace and decimal digits only.
    let text = pycompat::text::strip(text);
    let (negative, digits) = match text.strip_prefix('-') {
        Some(rest) => (true, rest),
        None => (false, text.strip_prefix('+').unwrap_or(text)),
    };
    let value = digits_value(digits, 10, true)?;
    Some(if negative { -value } else { value })
}

/// `int(raw, 16)` on bytes (a chunk size): ASCII whitespace, a sign, an optional `0x`.
pub fn int16(raw: &[u8]) -> Option<i128> {
    let text = std::str::from_utf8(raw).ok()?;
    if !text.is_ascii() {
        return None;
    }
    let text = text.trim_matches(|c: char| matches!(c, ' ' | '\t' | '\n' | '\r' | '\x0b' | '\x0c'));
    let (negative, rest) = match text.strip_prefix('-') {
        Some(rest) => (true, rest),
        None => (false, text.strip_prefix('+').unwrap_or(text)),
    };
    let digits = match rest.get(..2) {
        Some("0x") | Some("0X") => {
            let after = &rest[2..];
            // `0x_1f` is valid: one underscore may follow the prefix.
            after.strip_prefix('_').unwrap_or(after)
        }
        _ => rest,
    };
    let value = digits_value(digits, 16, false)?;
    Some(if negative { -value } else { value })
}

/// Digits with single underscores between them (`1_000`), saturating at `i128::MAX`.
fn digits_value(digits: &str, base: u32, limited: bool) -> Option<i128> {
    if digits.is_empty() || digits.starts_with('_') || digits.ends_with('_') || digits.contains("__") {
        return None;
    }
    let mut count = 0usize;
    let mut value: i128 = 0;
    for c in digits.chars() {
        if c == '_' {
            continue;
        }
        let digit = c.to_digit(base).filter(|_| c.is_ascii())?;
        count += 1;
        value = value.saturating_mul(i128::from(base)).saturating_add(i128::from(digit));
    }
    if limited && count > MAX_STR_DIGITS {
        return None;
    }
    Some(value)
}

// ---------------------------------------------------------------------------------------------
// Buffered socket reads

/// `sock.makefile('rb')`: a buffered reader over a connected socket (timeouts as set on it).
pub struct Reader {
    socket: Arc<Socket>,
    buffer: Vec<u8>,
    start: usize,
}

/// A receive that waited longer than the socket's timeout (Python's `TimeoutError`).
pub fn is_timeout(error: &io::Error) -> bool {
    matches!(error.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut)
}

impl Reader {
    pub fn new(socket: Arc<Socket>) -> Reader {
        Reader { socket, buffer: Vec::new(), start: 0 }
    }

    /// One `recv`: the bytes read, 0 at end of stream.
    fn fill(&mut self) -> io::Result<usize> {
        if self.start > 0 {
            self.buffer.drain(..self.start);
            self.start = 0;
        }
        let mut chunk = [0u8; BUFFER];
        loop {
            match (&*self.socket).read(&mut chunk) {
                Ok(count) => {
                    self.buffer.extend_from_slice(&chunk[..count]);
                    return Ok(count);
                }
                Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
                Err(error) if is_timeout(&error) => return Err(io::Error::new(io::ErrorKind::TimedOut, "timed out")),
                Err(error) => return Err(error),
            }
        }
    }

    fn available(&self) -> &[u8] {
        &self.buffer[self.start..]
    }

    fn take(&mut self, count: usize) -> Vec<u8> {
        let taken = self.buffer[self.start..self.start + count].to_vec();
        self.start += count;
        taken
    }

    /// `readline(limit)`: up to and including `\n`, at most `limit` bytes, shorter at EOF.
    pub fn readline(&mut self, limit: usize) -> io::Result<Vec<u8>> {
        let mut scanned = 0;
        loop {
            let available = self.available();
            let window = &available[scanned..available.len().min(limit)];
            if let Some(position) = window.iter().position(|&b| b == b'\n') {
                return Ok(self.take(scanned + position + 1));
            }
            if available.len() >= limit {
                return Ok(self.take(limit));
            }
            scanned = available.len();
            if self.fill()? == 0 {
                let count = self.available().len();
                return Ok(self.take(count));
            }
        }
    }

    /// `read(count)`: exactly `count` bytes, fewer only at EOF.
    pub fn read(&mut self, count: usize) -> io::Result<Vec<u8>> {
        while self.available().len() < count {
            if self.fill()? == 0 {
                break;
            }
        }
        let count = count.min(self.available().len());
        Ok(self.take(count))
    }

    /// `read()` / `read(-n)` whose bytes the caller drops: read until EOF without keeping them
    /// (D9: host bodies stay bounded; Python keeps them in memory, then fails anyway).
    pub fn discard_to_eof(&mut self) -> io::Result<()> {
        loop {
            self.buffer.clear();
            self.start = 0;
            if self.fill()? == 0 {
                return Ok(());
            }
        }
    }
}

// ---------------------------------------------------------------------------------------------
// Header blocks

/// How `http.client._read_headers` fails.
#[derive(Debug)]
pub enum HeadersError {
    /// `LineTooLong` (an `HTTPException`).
    LineTooLong,
    /// `HTTPException('got more than 100 headers')`.
    TooMany,
    Os(io::Error),
}

/// `http.client._read_headers(fp)`: the raw lines, the final blank line (or EOF) included.
pub fn read_header_lines(reader: &mut Reader) -> Result<Vec<Vec<u8>>, HeadersError> {
    let mut headers = Vec::new();
    loop {
        let line = reader.readline(MAX_LINE + 1).map_err(HeadersError::Os)?;
        if line.len() > MAX_LINE {
            return Err(HeadersError::LineTooLong);
        }
        let last = line == b"\r\n" || line == b"\n" || line.is_empty();
        headers.push(line);
        if headers.len() > MAX_HEADERS {
            return Err(HeadersError::TooMany);
        }
        if last {
            return Ok(headers);
        }
    }
}

/// `http.client.HTTPMessage` as far as the host reads it: the `(name, value)` pairs the `email`
/// feed parser stores (`compat32` policy).
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Message {
    pub headers: Vec<(String, String)>,
}

/// `StringIO(text, newline='').readlines()`: lines ending at `\r\n`, `\r` or `\n`, kept.
fn universal_lines(text: &str) -> Vec<&str> {
    let bytes = text.as_bytes();
    let mut lines = Vec::new();
    let mut start = 0;
    let mut index = 0;
    while index < bytes.len() {
        match bytes[index] {
            b'\n' => {
                lines.push(&text[start..=index]);
                start = index + 1;
            }
            b'\r' => {
                let end = if bytes.get(index + 1) == Some(&b'\n') { index + 2 } else { index + 1 };
                lines.push(&text[start..end]);
                start = end;
                index = end;
                continue;
            }
            _ => {}
        }
        index += 1;
    }
    if start < bytes.len() {
        lines.push(&text[start..]);
    }
    lines
}

/// `headerRE = re.compile(r'^(From |[\041-\071\073-\176]*:|[\t ])')`
fn header_line(line: &str) -> bool {
    if line.starts_with("From ") || line.starts_with(['\t', ' ']) {
        return true;
    }
    let name_end = line.find(|c: char| !matches!(c, '\x21'..='\x39' | '\x3b'..='\x7e')).unwrap_or(line.len());
    line[name_end..].starts_with(':')
}

/// `Compat32.header_source_parse(lines)`
fn source_parse(lines: &[&str]) -> (String, String) {
    let (name, first) = lines[0].split_once(':').unwrap_or((lines[0], ""));
    let mut value = first.to_owned();
    for line in &lines[1..] {
        value.push_str(line);
    }
    let value = value.trim_start_matches([' ', '\t', '\r', '\n']).trim_end_matches(['\r', '\n']);
    (name.to_owned(), value.to_owned())
}

impl Message {
    /// `email.parser.Parser(_class=HTTPMessage).parsestr(text)`, headers only (the body after
    /// the first line that is neither a header nor a continuation is not read by the host).
    pub fn parse(text: &str) -> Message {
        let mut lines = Vec::new();
        for line in universal_lines(text) {
            if !header_line(line) {
                break;
            }
            lines.push(line);
        }
        // FeedParser._parse_headers
        let mut message = Message::default();
        let mut last_value: Vec<&str> = Vec::new();
        let count = lines.len();
        for (number, line) in lines.into_iter().enumerate() {
            if line.starts_with([' ', '\t']) {
                if last_value.is_empty() {
                    // FirstHeaderLineIsContinuationDefect: ignored.
                    continue;
                }
                last_value.push(line);
                continue;
            }
            if !last_value.is_empty() {
                message.headers.push(source_parse(&last_value));
                last_value.clear();
            }
            if line.starts_with("From ") {
                if number == 0 {
                    continue; // the unix-from envelope line
                } else if number == count - 1 {
                    return message; // pushed back as the first body line
                } else {
                    continue; // MisplacedEnvelopeHeaderDefect
                }
            }
            match line.find(':') {
                Some(0) | None => continue, // "Missing header name."
                Some(_) => last_value = vec![line],
            }
        }
        if !last_value.is_empty() {
            message.headers.push(source_parse(&last_value));
        }
        message
    }

    /// `http.client.parse_headers` over lines `read_header_lines` returned.
    pub fn from_lines(lines: &[Vec<u8>]) -> Message {
        Message::parse(&latin1(&lines.concat()))
    }

    /// `message.get(name)`
    pub fn get(&self, name: &str) -> Option<&str> {
        self.headers.iter().find(|(key, _)| key.eq_ignore_ascii_case(name)).map(|(_, value)| value.as_str())
    }

    /// `message.get_all(name, [])`
    pub fn get_all(&self, name: &str) -> Vec<&str> {
        self.headers.iter().filter(|(key, _)| key.eq_ignore_ascii_case(name)).map(|(_, value)| value.as_str()).collect()
    }
}

// ---------------------------------------------------------------------------------------------
// URLs

/// `urlsplit(target)` for a target starting with `/` (no scheme or authority can follow):
/// `(path, query, fragment)`.
pub fn split_target(target: &str) -> (String, String, String) {
    // `_UNSAFE_URL_BYTES_TO_REMOVE`
    let url: String = target.chars().filter(|c| !matches!(c, '\t' | '\r' | '\n')).collect();
    let (url, fragment) = match url.split_once('#') {
        Some((url, fragment)) => (url.to_owned(), fragment.to_owned()),
        None => (url, String::new()),
    };
    match url.split_once('?') {
        Some((path, query)) => (path.to_owned(), query.to_owned(), fragment),
        None => (url, String::new(), fragment),
    }
}

/// `_unquote_impl(chunk)` on an ASCII chunk: `%XX` with two hex digits becomes the byte.
fn unquote_bytes(chunk: &str) -> Vec<u8> {
    let bytes = chunk.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut index = 0;
    while index < bytes.len() {
        if bytes[index] == b'%' && index + 2 < bytes.len() && bytes[index + 1].is_ascii_hexdigit() && bytes[index + 2].is_ascii_hexdigit() {
            let hex = std::str::from_utf8(&bytes[index + 1..index + 3]).unwrap_or("00");
            out.push(u8::from_str_radix(hex, 16).unwrap_or(0));
            index += 3;
        } else {
            out.push(bytes[index]);
            index += 1;
        }
    }
    out
}

/// `unquote(text, encoding='utf-8', errors='strict')`; `None` is the `UnicodeDecodeError`.
/// ASCII runs are unquoted and decoded one at a time; other characters stay as they are.
pub fn unquote_strict(text: &str) -> Option<String> {
    if !text.contains('%') {
        return Some(text.to_owned());
    }
    let mut out = String::with_capacity(text.len());
    let mut rest = text;
    while !rest.is_empty() {
        let ascii = rest.find(|c: char| !c.is_ascii()).unwrap_or(rest.len());
        if ascii > 0 {
            out.push_str(std::str::from_utf8(&unquote_bytes(&rest[..ascii])).ok()?);
            rest = &rest[ascii..];
            continue;
        }
        let other = rest.find(|c: char| c.is_ascii()).unwrap_or(rest.len());
        out.push_str(&rest[..other]);
        rest = &rest[other..];
    }
    Some(out)
}

// ---------------------------------------------------------------------------------------------
// Dates

/// `email.utils.formatdate(seconds, usegmt=True)`: `Sun, 25 Oct 2026 10:00:00 GMT`.
pub fn formatdate(seconds: i64) -> String {
    const DAYS: [&str; 7] = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
    const MONTHS: [&str; 12] = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    let days = seconds.div_euclid(86400);
    let rem = seconds.rem_euclid(86400);
    // 1970-01-01 was a Thursday (index 3).
    let weekday = (days + 3).rem_euclid(7) as usize;
    // Howard Hinnant's civil_from_days.
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = yoe + era * 400 + i64::from(month <= 2);
    format!(
        "{}, {:02} {} {:04} {:02}:{:02}:{:02} GMT",
        DAYS[weekday],
        day,
        MONTHS[(month - 1) as usize],
        year,
        rem / 3600,
        rem % 3600 / 60,
        rem % 60
    )
}

/// `formatdate(time.time(), usegmt=True)`
pub fn now_date() -> String {
    let seconds = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0);
    formatdate(seconds)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn split_like_python() {
        assert_eq!(split("  GET  /  HTTP/1.0 ", None), vec!["GET", "/", "HTTP/1.0"]);
        assert_eq!(split("HTTP/1.1 200 OK fine\r\n", Some(2)), vec!["HTTP/1.1", "200", "OK fine\r\n"]);
        assert_eq!(split("a\u{85}b\u{a0}c\u{1c}d", None), vec!["a", "b", "c", "d"]);
        assert!(split(" \t ", None).is_empty());
    }

    #[test]
    fn integers_like_python() {
        assert_eq!(int10(" +1_000 "), Some(1000));
        assert_eq!(int10("-5"), Some(-5));
        assert_eq!(int10("\u{b2}"), None);
        assert_eq!(int10("1__0"), None);
        assert!(int10(&"1".repeat(4300)).is_some());
        assert_eq!(int10(&"1".repeat(4301)), None);
        assert_eq!(int16(b" 1a \r\n"), Some(26));
        assert_eq!(int16(b"0x_1F"), Some(31));
        assert_eq!(int16(b""), None);
        assert!(isdigit("12\u{b3}") && !isdigit(""));
    }

    #[test]
    fn email_headers_like_compat32() {
        let message = Message::parse("Host: a\r\nX-Long: one\r\n two\r\n\tthree\r\nBad Name: x\r\nAfter: y\r\n");
        assert_eq!(message.headers, vec![("Host".into(), "a".into()), ("X-Long".into(), "one\r\n two\r\n\tthree".into())]);
        let message = Message::parse(" lead: x\r\nA:\r\n  b\r\nC: d\re: f\r\n:bad\r\nFrom x\r\n\r\n");
        assert_eq!(message.get_all("a"), vec!["b"]);
        assert_eq!(message.get("C"), Some("d"));
        assert_eq!(message.get("e"), Some("f"));
    }

    #[test]
    fn unquote_and_dates() {
        assert_eq!(unquote_strict("/a%2fb%zz%4"), Some("/a/b%zz%4".into()));
        assert_eq!(unquote_strict("/%C3%A8"), Some("/\u{e8}".into()));
        assert_eq!(unquote_strict("/%C3\u{e8}%A8"), None);
        assert_eq!(unquote_strict("/%ff"), None);
        assert_eq!(formatdate(0), "Thu, 01 Jan 1970 00:00:00 GMT");
        assert_eq!(formatdate(1_792_922_400), "Sun, 25 Oct 2026 10:00:00 GMT");
    }
}

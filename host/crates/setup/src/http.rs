//! `urllib.request.urlopen` for the setup scripts, with streaming bodies and HTTPS.
//!
//! The scripts read responses incrementally (`for line in response` over Ollama's pull stream,
//! `response.read(256 * 1024)` for installer downloads), follow redirects (the Ollama and Docker
//! DMG URLs redirect to their CDNs) and send `Range`/`If-Range`. This client reproduces what the
//! scripts can observe of urllib + http.client on CPython 3.12:
//!
//! - the request bytes: header names title-cased, in urllib's order (`Accept-Encoding: identity`,
//!   `Content-Length`, `Host`, `User-Agent: Python-urllib/3.12`, the caller's headers,
//!   `Connection: close`);
//! - redirects as `HTTPRedirectHandler` (301/302/303/307/308 for GET/HEAD, 301/302/303 for POST
//!   turned into GET, content headers dropped, at most 10 hops and 4 visits per URL);
//! - body framing as `HTTPResponse.read(amt)`/`readline()`: a short `Content-Length` body ends
//!   silently (no error, like http.client), a truncated chunk raises `IncompleteRead`;
//! - a status outside 2xx is an `HTTPError` carrying the status, reason, headers and body.
//!
//! HTTPS (decision S4-TLS, docs/rust-migration/S4-setup-plan.md): rustls 0.23 with the ring
//! provider, TLS 1.2 and 1.3, hostname verification, and the trust roots CPython's `ssl` default
//! context loads in the app's bundled interpreter: `$SSL_CERT_FILE`, else
//! `/private/etc/ssl/cert.pem` (`ssl.get_default_verify_paths()` of python-build-standalone 3.12.14
//! on macOS). Proxies from the environment are not used (urllib would honour `https_proxy`).

use earendel_host::resident_model::io::PyExc;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::sync::Arc;
use std::time::Duration;

pub type PyResult<T> = Result<T, PyExc>;

/// One `urllib.request.Request` (or a plain URL string when `method`, `data` and `headers` are
/// empty) with the `timeout` given to `urlopen`.
#[derive(Debug, Clone, Default)]
pub struct Request {
    pub url: String,
    pub method: Option<String>,
    pub data: Option<Vec<u8>>,
    /// As the caller passed them; urllib capitalizes the names (`Content-type`), the wire has
    /// them title-cased.
    pub headers: Vec<(String, String)>,
    pub timeout: Option<f64>,
}

impl Request {
    pub fn get(url: impl Into<String>, timeout: f64) -> Request {
        Request { url: url.into(), timeout: Some(timeout), ..Default::default() }
    }

    /// `Request.get_method()`.
    pub fn get_method(&self) -> String {
        match &self.method {
            Some(m) => m.clone(),
            None if self.data.is_some() => "POST".into(),
            None => "GET".into(),
        }
    }

    fn has_header(&self, name: &str) -> bool {
        self.headers.iter().any(|(k, _)| capitalize(k) == capitalize(name))
    }
}

/// `str.capitalize()` for ASCII header names.
fn capitalize(name: &str) -> String {
    let mut out = String::new();
    for (i, c) in name.chars().enumerate() {
        if i == 0 {
            out.extend(c.to_uppercase());
        } else {
            out.extend(c.to_lowercase());
        }
    }
    out
}

/// `str.title()` for header names: upper after every non-letter.
fn title(name: &str) -> String {
    let mut out = String::new();
    let mut prev_letter = false;
    for c in name.chars() {
        if c.is_alphabetic() {
            if prev_letter {
                out.extend(c.to_lowercase());
            } else {
                out.extend(c.to_uppercase());
            }
            prev_letter = true;
        } else {
            out.push(c);
            prev_letter = false;
        }
    }
    out
}

struct Url {
    scheme: String,
    /// `netloc` as written (the Host header).
    netloc: String,
    host: String,
    port: u16,
    selector: String,
}

fn py_repr(s: &str) -> String {
    crate::py::repr_str(s)
}

fn parse_url(url: &str) -> PyResult<Url> {
    let url = url.split('#').next().unwrap_or("");
    let Some((scheme, rest)) = url.split_once(':') else {
        return Err(PyExc::new("ValueError", format!("unknown url type: {}", py_repr(url))));
    };
    if scheme.is_empty() || !scheme.chars().all(|c| c.is_ascii_alphanumeric() || "+-.".contains(c)) {
        return Err(PyExc::new("ValueError", format!("unknown url type: {}", py_repr(url))));
    }
    let scheme = scheme.to_ascii_lowercase();
    let (netloc, selector) = match rest.strip_prefix("//") {
        Some(r) => match r.find(['/', '?']) {
            Some(i) => (&r[..i], &r[i..]),
            None => (r, ""),
        },
        None => ("", rest),
    };
    if scheme != "http" && scheme != "https" {
        return Err(PyExc::url_error(PyExc::new("URLError", format!("unknown url type: {scheme}"))));
    }
    if netloc.is_empty() {
        return Err(PyExc::url_error(PyExc::new("URLError", "no host given")));
    }
    let default_port = if scheme == "https" { 443 } else { 80 };
    // http.client._get_hostport, after urllib dropped any `user:pass@`.
    let hostport = netloc.rsplit_once('@').map(|(_, h)| h).unwrap_or(netloc);
    let (host, port) = {
        let i = hostport.rfind(':');
        let j = hostport.rfind(']');
        match i {
            Some(i) if j.is_none_or(|j| i > j) => {
                let p = &hostport[i + 1..];
                if p.is_empty() {
                    (hostport[..i].to_string(), default_port)
                } else {
                    let port = p.parse::<u16>().map_err(|_| PyExc::new("InvalidURL", format!("nonnumeric port: '{p}'")))?;
                    (hostport[..i].to_string(), port)
                }
            }
            _ => (hostport.to_string(), default_port),
        }
    };
    let host = host.trim_start_matches('[').trim_end_matches(']').to_string();
    let selector = if selector.is_empty() { "/".to_string() } else { selector.to_string() };
    Ok(Url { scheme, netloc: netloc.to_string(), host, port, selector })
}

/// The wire header block urllib + http.client send for `req` to `url`.
fn request_head(req: &Request, method: &str, url: &Url) -> Vec<u8> {
    // unredirected headers first (do_request_), then the request's own, then Connection.
    let mut headers: Vec<(String, String)> = Vec::new();
    let set = |headers: &mut Vec<(String, String)>, k: &str, v: String| {
        if !headers.iter().any(|(h, _)| h == k) {
            headers.push((k.to_string(), v));
        }
    };
    if let Some(data) = &req.data {
        if !req.has_header("Content-type") {
            set(&mut headers, "Content-type", "application/x-www-form-urlencoded".into());
        }
        if !req.has_header("Content-length") && !req.has_header("Transfer-encoding") {
            set(&mut headers, "Content-length", data.len().to_string());
        }
    }
    if !req.has_header("Host") {
        set(&mut headers, "Host", url.netloc.rsplit_once('@').map(|(_, h)| h).unwrap_or(&url.netloc).to_string());
    }
    if !req.has_header("User-agent") {
        set(&mut headers, "User-agent", "Python-urllib/3.12".into());
    }
    let own: Vec<(String, String)> = {
        let mut own: Vec<(String, String)> = Vec::new();
        for (k, v) in &req.headers {
            let k = capitalize(k);
            match own.iter_mut().find(|(h, _)| *h == k) {
                Some(slot) => slot.1 = v.clone(),
                None => own.push((k, v.clone())),
            }
        }
        own
    };
    for (k, v) in own {
        if !headers.iter().any(|(h, _)| *h == k) {
            headers.push((k, v));
        }
    }
    headers.push(("Connection".into(), "close".into()));
    let titled: Vec<(String, String)> = headers.into_iter().map(|(k, v)| (title(&k), v)).collect();
    let mut head = format!("{method} {} HTTP/1.1\r\n", url.selector);
    if !titled.iter().any(|(k, _)| k.eq_ignore_ascii_case("accept-encoding")) {
        head.push_str("Accept-Encoding: identity\r\n");
    }
    // http.client: a body-expecting method without a body still sends `Content-Length: 0`.
    if req.data.is_none()
        && matches!(method.to_ascii_uppercase().as_str(), "POST" | "PUT" | "PATCH")
        && !titled.iter().any(|(k, _)| k.eq_ignore_ascii_case("content-length") || k.eq_ignore_ascii_case("transfer-encoding"))
    {
        head.push_str("Content-Length: 0\r\n");
    }
    for (k, v) in &titled {
        head.push_str(&format!("{k}: {v}\r\n"));
    }
    head.push_str("\r\n");
    head.into_bytes()
}

trait Stream: Read + Write + Send {}
impl<T: Read + Write + Send> Stream for T {}

fn roots() -> PyResult<rustls::RootCertStore> {
    use rustls_pki_types::pem::PemObject;
    use rustls_pki_types::CertificateDer;
    let file = std::env::var("SSL_CERT_FILE").unwrap_or_else(|_| "/private/etc/ssl/cert.pem".into());
    let mut store = rustls::RootCertStore::empty();
    if let Ok(certs) = CertificateDer::pem_file_iter(&file) {
        for cert in certs.flatten() {
            let _ = store.add(cert);
        }
    }
    Ok(store)
}

fn tls_config() -> PyResult<Arc<rustls::ClientConfig>> {
    static CONFIG: std::sync::OnceLock<Arc<rustls::ClientConfig>> = std::sync::OnceLock::new();
    if let Some(c) = CONFIG.get() {
        return Ok(c.clone());
    }
    let provider = Arc::new(rustls::crypto::ring::default_provider());
    let config = rustls::ClientConfig::builder_with_provider(provider)
        .with_protocol_versions(&[&rustls::version::TLS13, &rustls::version::TLS12])
        .map_err(|e| PyExc::url_error(PyExc::new("SSLError", e.to_string())))?
        .with_root_certificates(roots()?)
        .with_no_client_auth();
    Ok(CONFIG.get_or_init(|| Arc::new(config)).clone())
}

fn connect(url: &Url, timeout: Option<Duration>) -> PyResult<Box<dyn Stream>> {
    let addrs: Vec<_> = (url.host.as_str(), url.port)
        .to_socket_addrs()
        .map_err(|_| {
            let mut e = PyExc::new("gaierror", "[Errno 8] nodename nor servname provided, or not known");
            e.errno = Some(8);
            PyExc::url_error(e)
        })?
        .collect();
    let mut last = None;
    let mut stream = None;
    for addr in addrs {
        let attempt = match timeout {
            Some(t) => TcpStream::connect_timeout(&addr, t),
            None => TcpStream::connect(addr),
        };
        match attempt {
            Ok(s) => {
                stream = Some(s);
                break;
            }
            Err(e) => last = Some(e),
        }
    }
    let stream = match stream {
        Some(s) => s,
        None => {
            let e = last.unwrap_or_else(|| std::io::Error::from_raw_os_error(libc::ECONNREFUSED));
            let reason = if e.kind() == std::io::ErrorKind::TimedOut { PyExc::new("TimeoutError", "timed out") } else { PyExc::from_io(&e, None) };
            return Err(PyExc::url_error(reason));
        }
    };
    let _ = stream.set_read_timeout(timeout);
    let _ = stream.set_write_timeout(timeout);
    let _ = stream.set_nodelay(true);
    if url.scheme == "http" {
        return Ok(Box::new(stream));
    }
    let name = rustls_pki_types::ServerName::try_from(url.host.clone())
        .map_err(|e| PyExc::url_error(PyExc::new("SSLError", e.to_string())))?;
    let conn = rustls::ClientConnection::new(tls_config()?, name).map_err(|e| PyExc::url_error(PyExc::new("SSLError", e.to_string())))?;
    let mut tls = rustls::StreamOwned::new(conn, stream);
    // Handshake now, so certificate failures are URLError(SSLCertVerificationError) as in urllib.
    while tls.conn.is_handshaking() {
        if let Err(e) = tls.conn.complete_io(&mut tls.sock) {
            let tls_error = e.get_ref().and_then(|inner| inner.downcast_ref::<rustls::Error>());
            let reason = match tls_error {
                Some(rustls::Error::InvalidCertificate(_) | rustls::Error::NoCertificatesPresented) => {
                    PyExc::new("SSLCertVerificationError", format!("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: {e}"))
                }
                Some(_) => PyExc::new("SSLError", e.to_string()),
                None if matches!(e.kind(), std::io::ErrorKind::TimedOut | std::io::ErrorKind::WouldBlock) => {
                    PyExc::new("TimeoutError", "_ssl.c:989: The handshake operation timed out")
                }
                None => PyExc::from_io(&e, None),
            };
            return Err(PyExc::url_error(reason));
        }
    }
    Ok(Box::new(tls))
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Framing {
    Empty,
    Length(u64),
    Chunked { left: u64, done: bool },
    Close,
}

/// An open response (`http.client.HTTPResponse`).
pub struct Response {
    pub status: u16,
    pub reason: String,
    /// Names as received (lookups ignore case).
    pub headers: Vec<(String, String)>,
    /// The URL of the request that was answered (after redirects).
    pub url: String,
    reader: BufReader<Box<dyn Stream>>,
    framing: Framing,
}

impl std::fmt::Debug for Response {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Response").field("status", &self.status).field("url", &self.url).finish()
    }
}

fn io_err(e: &std::io::Error) -> PyExc {
    if e.kind() == std::io::ErrorKind::TimedOut || e.kind() == std::io::ErrorKind::WouldBlock {
        return PyExc::new("TimeoutError", "timed out");
    }
    PyExc::from_io(e, None)
}

fn incomplete(partial: usize, expected: Option<u64>) -> PyExc {
    match expected {
        Some(n) => PyExc::new("IncompleteRead", format!("IncompleteRead({partial} bytes read, {n} more expected)")),
        None => PyExc::new("IncompleteRead", format!("IncompleteRead({partial} bytes read)")),
    }
}

impl Response {
    /// `response.headers.get(name)` (the first occurrence; `None` when absent).
    pub fn header(&self, name: &str) -> Option<&str> {
        self.headers.iter().find(|(k, _)| k.eq_ignore_ascii_case(name)).map(|(_, v)| v.as_str())
    }

    fn fill(&mut self, buf: &mut Vec<u8>, want: usize) -> PyResult<usize> {
        let mut got = 0;
        let mut step = vec![0u8; want.clamp(1, 64 * 1024)];
        while got < want {
            let n = (want - got).min(step.len());
            match self.reader.read(&mut step[..n]) {
                Ok(0) => break,
                Ok(k) => {
                    buf.extend_from_slice(&step[..k]);
                    got += k;
                }
                Err(e) if e.kind() == std::io::ErrorKind::Interrupted => continue,
                Err(e) => return Err(io_err(&e)),
            }
        }
        Ok(got)
    }

    fn chunk_header(&mut self) -> PyResult<u64> {
        let mut line = Vec::new();
        self.reader.read_until(b'\n', &mut line).map_err(|e| io_err(&e))?;
        let text = String::from_utf8_lossy(&line);
        let size = text.split(';').next().unwrap_or("").trim();
        u64::from_str_radix(size, 16).map_err(|_| incomplete(0, None))
    }

    fn trailers(&mut self) -> PyResult<()> {
        loop {
            let mut line = Vec::new();
            self.reader.read_until(b'\n', &mut line).map_err(|e| io_err(&e))?;
            if line.is_empty() || line == b"\r\n" || line == b"\n" {
                return Ok(());
            }
        }
    }

    /// Up to `want` bytes of the chunked body (`_read_chunked(amt)`).
    fn read_chunked(&mut self, want: Option<usize>, out: &mut Vec<u8>) -> PyResult<()> {
        let start = out.len();
        loop {
            let Framing::Chunked { left, done } = self.framing else { return Ok(()) };
            if done {
                return Ok(());
            }
            let mut left = left;
            if left == 0 {
                left = self.chunk_header()?;
                if left == 0 {
                    self.trailers()?;
                    self.framing = Framing::Chunked { left: 0, done: true };
                    return Ok(());
                }
            }
            let room = match want {
                Some(w) => (w - (out.len() - start)) as u64,
                None => left,
            };
            let take = left.min(room) as usize;
            let got = self.fill(out, take)?;
            if got < take {
                return Err(incomplete(out.len() - start, None));
            }
            left -= got as u64;
            if left == 0 {
                let mut crlf = Vec::new();
                self.reader.read_until(b'\n', &mut crlf).map_err(|e| io_err(&e))?;
            }
            self.framing = Framing::Chunked { left, done: false };
            if want.is_some_and(|w| out.len() - start >= w) {
                return Ok(());
            }
        }
    }

    /// `response.read(amt)`: at most `amt` bytes, `b""` at the end.
    pub fn read(&mut self, amt: usize) -> PyResult<Vec<u8>> {
        let mut out = Vec::new();
        match self.framing {
            Framing::Empty => {}
            Framing::Length(n) => {
                let want = (amt as u64).min(n) as usize;
                let got = self.fill(&mut out, want)?;
                self.framing = if got == 0 && want > 0 { Framing::Empty } else { Framing::Length(n - got as u64) };
            }
            Framing::Chunked { .. } => self.read_chunked(Some(amt), &mut out)?,
            Framing::Close => {
                self.fill(&mut out, amt)?;
            }
        }
        Ok(out)
    }

    /// `response.read()`: the whole remaining body. A short `Content-Length` body raises
    /// `IncompleteRead` here (http.client's `_safe_read`), unlike `read(amt)`.
    pub fn read_all(&mut self) -> PyResult<Vec<u8>> {
        let mut out = Vec::new();
        match self.framing {
            Framing::Empty => {}
            Framing::Length(n) => {
                let got = self.fill(&mut out, n as usize)?;
                self.framing = Framing::Empty;
                if (got as u64) < n {
                    return Err(incomplete(got, Some(n - got as u64)));
                }
            }
            Framing::Chunked { .. } => self.read_chunked(None, &mut out)?,
            Framing::Close => {
                self.reader.read_to_end(&mut out).map_err(|e| io_err(&e))?;
                self.framing = Framing::Empty;
            }
        }
        Ok(out)
    }

    /// `response.readline()`: the next line with its `\n`, `b""` at the end.
    pub fn readline(&mut self) -> PyResult<Vec<u8>> {
        let mut out = Vec::new();
        match self.framing {
            Framing::Empty => {}
            Framing::Length(n) => {
                if n == 0 {
                    return Ok(out);
                }
                let mut limited = (&mut self.reader).take(n);
                limited.read_until(b'\n', &mut out).map_err(|e| io_err(&e))?;
                self.framing = if out.is_empty() { Framing::Empty } else { Framing::Length(n - out.len() as u64) };
            }
            Framing::Chunked { .. } => loop {
                let mut one = Vec::new();
                self.read_chunked(Some(1), &mut one)?;
                if one.is_empty() {
                    break;
                }
                out.push(one[0]);
                if one[0] == b'\n' {
                    break;
                }
            },
            Framing::Close => {
                self.reader.read_until(b'\n', &mut out).map_err(|e| io_err(&e))?;
            }
        }
        Ok(out)
    }

    /// `urllib.error.HTTPError` for this response (its body read into `fp`).
    pub fn into_http_error(mut self) -> PyExc {
        let body = self.read_all().unwrap_or_default();
        let mut e = PyExc::http_error(&self.url, self.status, &self.reason, body);
        e.args = vec![serde_json::json!({"headers": self.headers.iter().map(|(k, v)| [k, v]).collect::<Vec<_>>()})];
        e
    }
}

/// The headers an `HTTPError` carries (stored by [`Response::into_http_error`]).
pub fn error_header<'a>(e: &'a PyExc, name: &str) -> Option<&'a str> {
    let headers = e.args.first()?.get("headers")?.as_array()?;
    headers.iter().find(|h| h[0].as_str().is_some_and(|k| k.eq_ignore_ascii_case(name))).and_then(|h| h[1].as_str())
}

/// Status, reason, headers and HTTP version of a response head.
type Head = (u16, String, Vec<(String, String)>, String);

fn read_head(reader: &mut BufReader<Box<dyn Stream>>) -> PyResult<Head> {
    loop {
        let mut line = Vec::new();
        reader.read_until(b'\n', &mut line).map_err(|e| io_err(&e))?;
        if line.is_empty() {
            return Err(PyExc::new("RemoteDisconnected", "Remote end closed connection without response"));
        }
        let text = String::from_utf8_lossy(&line).trim_end_matches(['\r', '\n']).to_string();
        let mut parts = text.splitn(3, ' ');
        let version = parts.next().unwrap_or("").to_string();
        let code = parts.next().unwrap_or("");
        let reason = parts.next().unwrap_or("").trim().to_string();
        if !version.starts_with("HTTP/") {
            return Err(PyExc::new("BadStatusLine", py_repr(&text)));
        }
        let status: u16 = code.parse().ok().filter(|c| (100..=999).contains(c)).ok_or_else(|| PyExc::new("BadStatusLine", py_repr(&text)))?;
        let mut headers: Vec<(String, String)> = Vec::new();
        loop {
            let mut h = Vec::new();
            reader.read_until(b'\n', &mut h).map_err(|e| io_err(&e))?;
            let h = String::from_utf8_lossy(&h).trim_end_matches(['\r', '\n']).to_string();
            if h.is_empty() {
                break;
            }
            if h.starts_with([' ', '\t']) {
                if let Some(last) = headers.last_mut() {
                    last.1.push(' ');
                    last.1.push_str(h.trim());
                }
                continue;
            }
            if let Some((k, v)) = h.split_once(':') {
                headers.push((k.to_string(), v.trim().to_string()));
            }
        }
        if status == 100 {
            continue;
        }
        return Ok((status, reason, headers, version));
    }
}

/// Send one request (no redirect handling, no status check).
fn send(req: &Request, method: &str) -> PyResult<Response> {
    let url = parse_url(&req.url)?;
    let timeout = req.timeout.filter(|t| *t > 0.0).map(Duration::from_secs_f64);
    let mut stream = match connect(&url, timeout) {
        // The socket was reset before any HTTP request bytes went out. One fresh connection can
        // recover a download without replaying a write, touching the partial file or relaxing TLS.
        Err(e) if url.scheme == "https" && matches!(method, "GET" | "HEAD")
            && e.reason.as_ref().and_then(|reason| reason.errno) == Some(i64::from(libc::ECONNRESET)) => connect(&url, timeout)?,
        result => result?,
    };
    let mut out = request_head(req, method, &url);
    if let Some(data) = &req.data {
        out.extend_from_slice(data);
    }
    if let Err(e) = stream.write_all(&out).and_then(|_| stream.flush()) {
        return Err(PyExc::url_error(io_err(&e)));
    }
    let mut reader = BufReader::with_capacity(64 * 1024, stream);
    let (status, reason, headers, version) = read_head(&mut reader)?;
    let get = |name: &str| headers.iter().find(|(k, _)| k.eq_ignore_ascii_case(name)).map(|(_, v)| v.trim().to_string());
    let framing = if method == "HEAD" || status == 204 || status == 304 || (100..200).contains(&status) {
        Framing::Empty
    } else if get("transfer-encoding").is_some_and(|v| v.eq_ignore_ascii_case("chunked")) {
        Framing::Chunked { left: 0, done: false }
    } else if let Some(n) = get("content-length").and_then(|v| v.parse::<u64>().ok()) {
        Framing::Length(n)
    } else {
        let _ = version;
        Framing::Close
    };
    Ok(Response { status, reason, headers, url: req.url.clone(), reader, framing })
}

/// `urljoin(base, location)` for the locations servers send (absolute, scheme-relative,
/// absolute path, relative path).
fn join(base: &str, location: &str) -> String {
    if location.contains("://") {
        return location.to_string();
    }
    let (scheme, rest) = base.split_once("://").unwrap_or(("http", base));
    if let Some(r) = location.strip_prefix("//") {
        return format!("{scheme}://{r}");
    }
    let netloc_end = rest.find(['/', '?']).unwrap_or(rest.len());
    let netloc = &rest[..netloc_end];
    if location.starts_with('/') {
        return format!("{scheme}://{netloc}{location}");
    }
    let path = rest[netloc_end..].split('?').next().unwrap_or("");
    let dir = match path.rfind('/') {
        Some(i) => &path[..=i],
        None => "/",
    };
    format!("{scheme}://{netloc}{dir}{location}")
}

/// `urllib.request.urlopen(req, timeout=...)`: redirects followed; a final status outside 2xx is
/// an `HTTPError` (with headers and body).
pub fn urlopen(req: &Request) -> PyResult<Response> {
    let mut req = req.clone();
    let mut visited: Vec<(String, u32)> = Vec::new();
    loop {
        let method = req.get_method();
        let response = send(&req, &method)?;
        if (200..300).contains(&response.status) {
            return Ok(response);
        }
        let code = response.status;
        let location = response.header("location").or_else(|| response.header("uri")).map(str::to_string);
        let redirectable = matches!(code, 301 | 302 | 303 | 307 | 308);
        let Some(location) = location.filter(|_| redirectable) else { return Err(response.into_http_error()) };
        let allowed = (matches!(code, 301 | 302 | 303 | 307 | 308) && (method == "GET" || method == "HEAD"))
            || (matches!(code, 301..=303) && method == "POST");
        if !allowed {
            return Err(response.into_http_error());
        }
        let scheme = location.split_once(':').map(|(s, _)| s.to_ascii_lowercase()).filter(|s| !s.contains('/'));
        if let Some(s) = &scheme {
            if !matches!(s.as_str(), "http" | "https" | "ftp") && location.contains("://") {
                let reason = response.reason.clone();
                let mut e = response.into_http_error();
                e.message = format!("HTTP Error {code}: {reason} - Redirection to url '{location}' is not allowed");
                return Err(e);
            }
        }
        let mut target = location.clone();
        if target.contains("://") {
            let after = &target[target.find("://").unwrap() + 3..];
            if !after.contains('/') && !after.contains('?') {
                target.push('/');
            }
        }
        let newurl = join(&req.url, &target).replace(' ', "%20");
        let count = visited.iter().find(|(u, _)| *u == newurl).map(|(_, c)| *c).unwrap_or(0);
        let total: u32 = visited.iter().map(|(_, c)| *c).sum();
        if count >= 4 || total >= 10 {
            let reason = response.reason.clone();
            let mut e = response.into_http_error();
            e.message = format!(
                "HTTP Error {code}: The HTTP server returned a redirect error that would lead to an infinite loop.\nThe last 30x error message was:\n{reason}"
            );
            return Err(e);
        }
        match visited.iter_mut().find(|(u, _)| *u == newurl) {
            Some(slot) => slot.1 += 1,
            None => visited.push((newurl.clone(), 1)),
        }
        drop(response);
        req = Request {
            url: newurl,
            method: Some(if method == "HEAD" { "HEAD".into() } else { "GET".into() }),
            data: None,
            headers: req.headers.iter().filter(|(k, _)| !matches!(k.to_ascii_lowercase().as_str(), "content-length" | "content-type")).cloned().collect(),
            timeout: req.timeout,
        };
    }
}

/// `urlopen(...).read()` with the host crate's request shape, for host modules that need HTTPS
/// (`heavy_model.download_metadata`).
pub fn urlopen_bytes(request: &earendel_host::resident_model::io::HttpRequest) -> PyResult<Vec<u8>> {
    let req = Request {
        url: request.url.clone(),
        method: request.method.clone(),
        data: request.data.clone(),
        headers: request.headers.clone(),
        timeout: request.timeout,
    };
    let mut response = urlopen(&req)?;
    match request.read_limit {
        Some(n) => response.read(n),
        None => response.read_all(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tls_reset_before_a_get_reconnects_once_and_preserves_the_network_error() {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        listener.set_nonblocking(true).unwrap();
        let request = Request::get(format!("https://{}/model.gguf", listener.local_addr().unwrap()), 2.0);
        std::thread::scope(|scope| {
            let client = scope.spawn(|| match urlopen(&request) {
                Ok(_) => panic!("a reset connection cannot return a response"),
                Err(error) => error,
            });
            let mut connections = 0;
            while !client.is_finished() {
                match listener.accept() {
                    Ok((socket, _)) => {
                        socket.set_nonblocking(false).unwrap();
                        socket.set_read_timeout(Some(Duration::from_secs(2))).unwrap();
                        let mut hello = [0];
                        assert_eq!(socket.peek(&mut hello).unwrap(), 1);
                        assert_eq!(hello[0], 22, "the peer received a TLS handshake");
                        // Closing with the ClientHello still unread resets the connection.
                        connections += 1;
                        assert!(connections <= 2, "bounded retry");
                    }
                    Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => std::thread::sleep(Duration::from_millis(2)),
                    Err(e) => panic!("accept: {e}"),
                }
            }
            let error = client.join().unwrap();
            assert_eq!(connections, 2, "{}", error.message);
            assert_eq!(error.reason.as_ref().and_then(|e| e.errno), Some(i64::from(libc::ECONNRESET)));
            assert!(!error.message.contains("CERTIFICATE_VERIFY_FAILED"));
        });
    }

    #[test]
    fn head_matches_urllib_order_and_case() {
        let req = Request {
            url: "http://127.0.0.1:9/api/v1/x".into(),
            method: Some("POST".into()),
            data: Some(b"{}".to_vec()),
            headers: vec![("Content-Type".into(), "application/json".into()), ("Authorization".into(), "Bearer t".into())],
            timeout: None,
        };
        let url = parse_url(&req.url).unwrap();
        let head = String::from_utf8(request_head(&req, "POST", &url)).unwrap();
        assert_eq!(
            head,
            "POST /api/v1/x HTTP/1.1\r\nAccept-Encoding: identity\r\nContent-Length: 2\r\nHost: 127.0.0.1:9\r\nUser-Agent: Python-urllib/3.12\r\nContent-Type: application/json\r\nAuthorization: Bearer t\r\nConnection: close\r\n\r\n"
        );
    }

    #[test]
    fn redirect_targets_join_like_urljoin() {
        assert_eq!(join("https://a.b/c/d", "/e"), "https://a.b/e");
        assert_eq!(join("https://a.b/c/d", "e"), "https://a.b/c/e");
        assert_eq!(join("https://a.b/c", "https://x.y/z"), "https://x.y/z");
    }
}

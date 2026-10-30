//! One HTTP client for search providers and page reading.
//!
//! ureq with rustls (ring) and the macOS trust store (rustls-platform-verifier), gzip, a global
//! deadline per request, and no automatic redirects: the caller follows them so every hop of a
//! page read passes the address policy. Bodies are read up to a byte limit and cut there, never
//! refused, so a huge page still yields its beginning.

use std::io::Read;
use std::net::{IpAddr, ToSocketAddrs};
use std::sync::{Arc, OnceLock};
use std::time::Duration;

/// A browser-like user agent: DuckDuckGo's HTML endpoints refuse unknown agents more often.
pub const USER_AGENT: &str =
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15";

#[derive(Debug, Clone)]
pub struct Request {
    pub method: &'static str,
    pub url: String,
    pub headers: Vec<(String, String)>,
    /// Form fields (sent as application/x-www-form-urlencoded) or a JSON body.
    pub form: Option<Vec<(String, String)>>,
    pub json: Option<serde_json::Value>,
}

impl Request {
    pub fn get(url: impl Into<String>) -> Request {
        Request { method: "GET", url: url.into(), headers: Vec::new(), form: None, json: None }
    }
    pub fn header(mut self, name: &str, value: &str) -> Request {
        self.headers.push((name.into(), value.into()));
        self
    }
}

#[derive(Debug, Clone)]
pub struct Response {
    pub status: u16,
    pub content_type: String,
    pub location: Option<String>,
    pub body: Vec<u8>,
    /// The body was longer than the limit and was cut.
    pub cut: bool,
    /// Every header, names in lower case (MCP's `mcp-session-id`, OAuth's `www-authenticate`).
    pub headers: Vec<(String, String)>,
}

/// Why a request produced no response. `Network` and `Timeout` are what a missing connection
/// looks like; the others are the server's or the content's fault.
#[derive(Debug, Clone, PartialEq)]
pub enum NetError {
    Network(String),
    /// The name did not resolve: no network (with the Wi-Fi off DNS fails first), or no such site.
    NameNotFound(String),
    Timeout,
    Tls(String),
    /// The name resolved only to private or local addresses (page reads).
    Refused(String),
    Other(String),
}

impl NetError {
    pub fn describe(&self) -> String {
        match self {
            NetError::Network(d) => format!("network unreachable ({d})"),
            NetError::NameNotFound(d) => format!("address not found ({d})"),
            NetError::Timeout => "timed out".into(),
            NetError::Tls(d) => format!("secure connection failed ({d})"),
            NetError::Refused(d) => d.clone(),
            NetError::Other(d) => d.clone(),
        }
    }
}

const REFUSED: &str = "only private or local addresses";

/// Resolves like ureq, then keeps only public addresses: the address checked is the address
/// connected to, so a name cannot resolve to a public address for the check and to this Mac for
/// the connection (DNS rebinding).
#[derive(Debug, Default)]
struct PublicOnly(ureq::unversioned::resolver::DefaultResolver);

impl ureq::unversioned::resolver::Resolver for PublicOnly {
    fn resolve(
        &self,
        uri: &ureq::http::Uri,
        config: &ureq::config::Config,
        timeout: ureq::unversioned::transport::NextTimeout,
    ) -> Result<ureq::unversioned::resolver::ResolvedSocketAddrs, ureq::Error> {
        let all = self.0.resolve(uri, config, timeout)?;
        let mut kept = self.empty();
        for addr in all.iter().filter(|a| !is_private(a.ip())) {
            kept.push(*addr);
        }
        if kept.is_empty() {
            let host = uri.host().unwrap_or("");
            return Err(ureq::Error::Io(std::io::Error::other(format!("{host} resolves to {REFUSED}; only public pages are read"))));
        }
        Ok(kept)
    }
}

fn config() -> ureq::config::Config {
    let tls = ureq::tls::TlsConfig::builder()
        .provider(ureq::tls::TlsProvider::Rustls)
        .root_certs(ureq::tls::RootCerts::PlatformVerifier)
        .unversioned_rustls_crypto_provider(Arc::new(rustls::crypto::ring::default_provider()))
        .build();
    ureq::Agent::config_builder()
        .tls_config(tls)
        .max_redirects(0)
        .http_status_as_error(false)
        .user_agent(USER_AGENT)
        .timeout_connect(Some(Duration::from_secs(8)))
        .build()
}

/// `public_only`: page reads from the web (never this Mac or its network); providers, which may
/// be a SearXNG the person runs locally, use the plain agent.
fn agent(public_only: bool) -> &'static ureq::Agent {
    static PLAIN: OnceLock<ureq::Agent> = OnceLock::new();
    static PUBLIC: OnceLock<ureq::Agent> = OnceLock::new();
    if public_only {
        return PUBLIC.get_or_init(|| {
            ureq::Agent::with_parts(config(), ureq::unversioned::transport::DefaultConnector::default(), PublicOnly::default())
        });
    }
    PLAIN.get_or_init(|| config().new_agent())
}

fn classify(error: ureq::Error) -> NetError {
    match error {
        ureq::Error::Timeout(_) => NetError::Timeout,
        ureq::Error::HostNotFound => NetError::NameNotFound("host not found".into()),
        ureq::Error::ConnectionFailed => NetError::Network("connection failed".into()),
        ureq::Error::Io(e) if e.to_string().contains(REFUSED) => NetError::Refused(e.to_string()),
        ureq::Error::Io(e) if is_lookup_failure(&e.to_string()) => NetError::NameNotFound(e.to_string()),
        ureq::Error::Io(e) => {
            use std::io::ErrorKind::*;
            match e.kind() {
                TimedOut | WouldBlock => NetError::Timeout,
                ConnectionRefused | ConnectionReset | ConnectionAborted | NotConnected | AddrNotAvailable | PermissionDenied
                | HostUnreachable | NetworkUnreachable | NetworkDown | BrokenPipe | UnexpectedEof => {
                    NetError::Network(e.to_string())
                }
                _ => NetError::Other(e.to_string()),
            }
        }
        ureq::Error::Rustls(e) => NetError::Tls(e.to_string()),
        ureq::Error::Tls(e) => NetError::Tls(e.to_string()),
        other => NetError::Other(other.to_string()),
    }
}

/// getaddrinfo's failure as std reports it ("failed to lookup address information: nodename nor
/// servname provided, or not known"), measured with DNS denied 2026-10-29.
pub fn is_lookup_failure(text: &str) -> bool {
    let t = text.to_ascii_lowercase();
    t.contains("failed to lookup address") || t.contains("nodename nor servname") || t.contains("name or service not known")
}

/// Whether names resolve at all: a known name is looked up (nothing is sent to it).
pub fn names_resolve(probe: &str) -> bool {
    (probe, 443).to_socket_addrs().map(|mut a| a.next().is_some()).unwrap_or(false)
}

/// A body read fails with an io::Error that may wrap ureq's own error (a deadline passed while
/// the body was arriving: "timeout: global", seen on a slow site 2026-10-29).
fn body_error(e: std::io::Error) -> NetError {
    let inner_timeout = e.get_ref().and_then(|i| i.downcast_ref::<ureq::Error>()).is_some_and(|u| matches!(u, ureq::Error::Timeout(_)));
    if inner_timeout || e.to_string().starts_with("timeout") {
        return NetError::Timeout;
    }
    classify(ureq::Error::Io(e))
}

/// Sends one request with `timeout` as the deadline for the whole exchange, body included.
pub fn send(request: &Request, timeout: Duration, max_body: usize, public_only: bool) -> Result<Response, NetError> {
    let agent = agent(public_only);
    let result = match request.method {
        "POST" => {
            let mut builder = agent.post(&request.url);
            for (k, v) in &request.headers {
                builder = builder.header(k, v);
            }
            let builder = builder.config().timeout_global(Some(timeout)).build();
            if let Some(form) = &request.form {
                builder.send_form(form.iter().map(|(k, v)| (k.as_str(), v.as_str())))
            } else {
                let body = request.json.as_ref().map(|j| j.to_string()).unwrap_or_default();
                builder.content_type("application/json").send(body.as_bytes())
            }
        }
        _ => {
            let mut builder = agent.get(&request.url);
            for (k, v) in &request.headers {
                builder = builder.header(k, v);
            }
            builder.config().timeout_global(Some(timeout)).build().call()
        }
    };
    let mut response = result.map_err(classify)?;
    let status = response.status().as_u16();
    let header = |name: &str| response.headers().get(name).and_then(|v| v.to_str().ok()).map(str::to_string);
    let content_type = header("content-type").unwrap_or_default();
    let location = header("location");
    let headers: Vec<(String, String)> = response
        .headers()
        .iter()
        .filter_map(|(name, value)| Some((name.as_str().to_ascii_lowercase(), value.to_str().ok()?.to_string())))
        .collect();
    let mut body = Vec::new();
    let mut reader = response.body_mut().as_reader().take(max_body as u64 + 1);
    reader.read_to_end(&mut body).map_err(body_error)?;
    let cut = body.len() > max_body;
    body.truncate(max_body);
    Ok(Response { status, content_type, location, body, cut, headers })
}

/// Whether an address belongs to this Mac, its local network or a cloud metadata service:
/// a page read never goes there, so a URL from the web cannot reach Earendel's own services.
pub fn is_private(ip: IpAddr) -> bool {
    match ip {
        IpAddr::V4(v4) => {
            let o = v4.octets();
            v4.is_loopback()
                || v4.is_private()
                || v4.is_link_local()
                || v4.is_unspecified()
                || v4.is_broadcast()
                || v4.is_multicast()
                || v4.is_documentation()
                || o[0] == 0
                || (o[0] == 100 && (o[1] & 0xC0) == 64)
                || (o[0] == 198 && (o[1] == 18 || o[1] == 19))
                || o[0] >= 240
        }
        IpAddr::V6(v6) => {
            let s = v6.segments();
            let embedded = |hi: u16, lo: u16| is_private(IpAddr::V4(std::net::Ipv4Addr::new((hi >> 8) as u8, hi as u8, (lo >> 8) as u8, lo as u8)));
            // IPv4 inside IPv6: mapped and compatible (::ffff:a.b.c.d, ::a.b.c.d, also :: and ::1),
            // NAT64 (64:ff9b::/96) and 6to4 (2002::/16) follow the IPv4 rules.
            if let Some(v4) = v6.to_ipv4() {
                return is_private(IpAddr::V4(v4));
            }
            if s[0] == 0x64 && s[1] == 0xff9b && s[2..6] == [0, 0, 0, 0] {
                return embedded(s[6], s[7]);
            }
            if s[0] == 0x2002 {
                return embedded(s[1], s[2]);
            }
            // Only global unicast (2000::/3) is public, minus documentation (2001:db8::/32).
            (s[0] & 0xe000) != 0x2000 || (s[0] == 0x2001 && s[1] == 0x0db8)
        }
    }
}

/// `Ok(())` when `url` may be read: http or https, a host name, and only public addresses.
/// A name that does not resolve passes: the request then fails as a network error.
pub fn check_public(url: &url::Url, allow_private: bool) -> Result<(), String> {
    if !matches!(url.scheme(), "http" | "https") {
        return Err(format!("only http and https pages can be read, not {}:", url.scheme()));
    }
    if !url.username().is_empty() || url.password().is_some() {
        return Err("addresses with a user name or password are not read".into());
    }
    let Some(host) = url.host_str() else { return Err("the address has no host".into()) };
    if allow_private {
        return Ok(());
    }
    let bare = host.trim_start_matches('[').trim_end_matches(']');
    if bare.eq_ignore_ascii_case("localhost") || bare.ends_with(".localhost") || bare.ends_with(".local") {
        return Err(format!("{host} is on this Mac or its local network; only public pages are read"));
    }
    let port = url.port_or_known_default().unwrap_or(80);
    if let Ok(ip) = bare.parse::<IpAddr>() {
        return if is_private(ip) { Err(format!("{host} is a private or local address; only public pages are read")) } else { Ok(()) };
    }
    if let Ok(addrs) = (bare, port).to_socket_addrs() {
        if addrs.into_iter().any(|a| is_private(a.ip())) {
            return Err(format!("{host} resolves to a private or local address; only public pages are read"));
        }
    }
    Ok(())
}

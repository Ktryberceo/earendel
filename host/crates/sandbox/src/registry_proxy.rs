//! The package registries a job's terminal reaches (founder, 2026-11-29: the MODEL runs offline;
//! TOOLS may download what they need from official sources).
//!
//! A macOS sandbox profile cannot allow a host by name, only an address and port. So the host runs
//! a small HTTPS proxy on 127.0.0.1 ([`Proxy`]): a command in the protected terminal may connect to
//! that one loopback port and nowhere else, and gets `HTTPS_PROXY` (and pip's, npm's and cargo's own
//! settings) pointing at it. The proxy accepts only `CONNECT host:443` to the official registries
//! ([`OFFICIAL`]); everything else (another host, another port, a plain HTTP request, a name that
//! resolves to this Mac or the local network) is answered with a refusal that says what happened and
//! what to do. A program that opens a socket to the internet itself is still stopped by the sandbox.
//!
//! The proxy only splices bytes: TLS runs end to end between the tool and the registry, which keeps
//! checking certificates as it always does. An established tunnel has no time limit (a slow download
//! is never cut); only the request line and headers must arrive within [`HEADER_SECONDS`].
//!
//! Without network the offline mirror stays the source ([`Reach::resolve`] says which, from a short
//! connect probe, [`online`]).

use std::collections::HashMap;
use std::io::{self, Read, Write};
use std::net::{IpAddr, Shutdown, SocketAddr, TcpListener, TcpStream, ToSocketAddrs};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, Instant};

/// The hosts a job's terminal reaches, on port 443 only: PyPI's index and files, npm's registry,
/// crates.io's API, index and downloads, and nodejs.org (npm and node-gyp fetch Node's headers there).
pub const OFFICIAL: &[&str] = &["pypi.org", "files.pythonhosted.org", "registry.npmjs.org", "crates.io", "index.crates.io", "static.crates.io", "nodejs.org"];

/// How long a client may take to send its request line and headers.
pub const HEADER_SECONDS: u64 = 30;
/// The longest request head read (a CONNECT is a few hundred bytes).
const MAX_HEAD: usize = 8192;
/// How long the proxy waits for a registry to accept the connection.
const CONNECT_SECONDS: u64 = 10;

/// The reason phrase of a refused request: pip, npm, cargo and curl print it.
pub const REFUSED: &str = "Forbidden by Earendel: a job's terminal reaches only the official package registries (pypi.org, files.pythonhosted.org, registry.npmjs.org, crates.io, nodejs.org)";

/// What the proxy lets through, and how it finds the address of a name (tests point a name at a
/// local fake registry).
#[derive(Debug, Clone, Default)]
pub struct Rules {
    /// `(host, port)` pairs a CONNECT may name, host in lower case.
    pub allow: Vec<(String, u16)>,
    /// Fixed addresses for some names; any other name is resolved by the system.
    pub resolve: HashMap<String, SocketAddr>,
    /// Whether a name may lead to this Mac or the local network (tests only).
    pub private_targets: bool,
}

impl Rules {
    /// [`OFFICIAL`] on port 443, resolved by the system, public addresses only.
    pub fn official() -> Rules {
        Rules { allow: OFFICIAL.iter().map(|h| ((*h).to_owned(), 443)).collect(), ..Rules::default() }
    }

    fn allows(&self, host: &str, port: u16) -> bool {
        self.allow.iter().any(|(h, p)| h == host && *p == port)
    }
}

/// A running proxy on 127.0.0.1; it serves until the process ends.
#[derive(Debug, Clone)]
pub struct Proxy {
    port: u16,
}

impl Proxy {
    /// Binds 127.0.0.1 on a free port and serves `rules` on a thread of its own.
    pub fn start(rules: Rules) -> io::Result<Proxy> {
        let listener = TcpListener::bind(("127.0.0.1", 0))?;
        let port = listener.local_addr()?.port();
        let rules = Arc::new(rules);
        std::thread::Builder::new().name("earendel-registry-proxy".into()).spawn(move || {
            for stream in listener.incoming() {
                let Ok(stream) = stream else { continue };
                let rules = rules.clone();
                let _ = std::thread::Builder::new().name("earendel-registry-tunnel".into()).spawn(move || serve(stream, &rules));
            }
        })?;
        Ok(Proxy { port })
    }

    pub fn port(&self) -> u16 {
        self.port
    }
}

/// The proxy for the official registries, started at first use; `None` when it could not bind.
pub fn official() -> Option<u16> {
    static SHARED: OnceLock<Option<Proxy>> = OnceLock::new();
    SHARED.get_or_init(|| Proxy::start(Rules::official()).ok()).as_ref().map(Proxy::port)
}

/// Where a workspace's packages come from.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum Reach {
    /// The official registries through [`official`] when the Mac is [`online`], else the mirror.
    #[default]
    Auto,
    /// The offline mirror only.
    Offline,
    /// The registries through the proxy on this loopback port (tests: a proxy with their own rules).
    Through(u16),
}

impl Reach {
    /// The proxy port a command uses, or `None` for the offline mirror.
    pub fn resolve(self) -> Option<u16> {
        match self {
            Reach::Offline => None,
            Reach::Through(port) => Some(port),
            Reach::Auto => online().then(official).flatten(),
        }
    }
}

/// How long a probe's answer is kept: a command does not wait on the network again within it.
const PROBE_KEEP: Duration = Duration::from_secs(30);
/// How long one probe waits for a registry to accept a connection.
const PROBE_SECONDS: u64 = 3;

/// Whether the registries answer: one TCP connection to each of pypi.org, registry.npmjs.org and
/// index.crates.io, at once, within [`PROBE_SECONDS`]; any accepted counts. Kept for [`PROBE_KEEP`].
pub fn online() -> bool {
    static LAST: Mutex<Option<(Instant, bool)>> = Mutex::new(None);
    let mut last = LAST.lock().unwrap_or_else(|e| e.into_inner());
    if let Some((at, answer)) = *last {
        if at.elapsed() < PROBE_KEEP {
            return answer;
        }
    }
    let answer = reachable(&["pypi.org", "registry.npmjs.org", "index.crates.io"], 443, Duration::from_secs(PROBE_SECONDS));
    *last = Some((Instant::now(), answer));
    answer
}

/// Any of `hosts` accepts a TCP connection on `port` within `wait` (all tried at once).
pub fn reachable(hosts: &[&str], port: u16, wait: Duration) -> bool {
    let (tx, rx) = std::sync::mpsc::channel();
    for host in hosts {
        let (tx, host) = (tx.clone(), (*host).to_owned());
        let _ = std::thread::Builder::new().name("earendel-registry-probe".into()).spawn(move || {
            let ok = (host.as_str(), port).to_socket_addrs().ok().into_iter().flatten().any(|addr| TcpStream::connect_timeout(&addr, wait).is_ok());
            let _ = tx.send(ok);
        });
    }
    drop(tx);
    let deadline = Instant::now() + wait + Duration::from_secs(2);
    while let Some(left) = deadline.checked_duration_since(Instant::now()) {
        match rx.recv_timeout(left) {
            Ok(true) => return true,
            Ok(false) => continue,
            Err(_) => return false,
        }
    }
    false
}

/// The proxy's URL for a command's environment.
pub fn url(port: u16) -> String {
    format!("http://127.0.0.1:{port}")
}

/// The SBPL lines a command's profile adds for the proxy: an outgoing connection to its one loopback
/// port, and the certificate service macOS answers TLS checks with (Python's pip asks the system
/// trust store through it; without it every download failed with OSStatus -26276, measured
/// 2026-11-29). No inbound rule: nothing reaches the job through the proxy.
pub fn policy_lines(port: u16) -> Vec<String> {
    vec![
        format!("(allow network-outbound (remote tcp \"localhost:{port}\"))"),
        "(allow mach-lookup (global-name \"com.apple.trustd.agent\") (global-name \"com.apple.trustd\"))".to_owned(),
    ]
}

/// The proxy variables of a command's environment: every client that honours `HTTPS_PROXY` uses it,
/// and nothing on this Mac (the job's own servers on its leased ports) goes through it.
pub fn environment(port: u16) -> Vec<(String, String)> {
    let url = url(port);
    let mut env: Vec<(String, String)> = ["HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"].iter().map(|k| ((*k).to_owned(), url.clone())).collect();
    for key in ["NO_PROXY", "no_proxy"] {
        env.push((key.to_owned(), "localhost,127.0.0.1,::1".to_owned()));
    }
    env
}

// ---------------------------------------------------------------------------------------------
// Serving one connection

/// Writes the whole answer, head and body, with one `write_all`. `write!` on the bare socket sent
/// every piece of the format string as a write of its own (`HTTP/1.1 `, the code, the reason, ...),
/// so a client reading while the proxy was between two pieces got a cut-off answer (seen under
/// load, 2026-11-29).
fn send_reply(out: &mut impl Write, code: u16, reason: &str, body: &str) -> io::Result<()> {
    let reply = format!("HTTP/1.1 {code} {reason}\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len());
    out.write_all(reply.as_bytes())?;
    out.flush()
}

fn respond(stream: &mut TcpStream, code: u16, reason: &str, body: &str) {
    let _ = send_reply(stream, code, reason, body);
    let _ = stream.shutdown(Shutdown::Both);
}

/// The request head (up to the blank line), or `None` when it is too long, too slow or cut.
fn read_head(stream: &mut TcpStream) -> Option<String> {
    stream.set_read_timeout(Some(Duration::from_secs(HEADER_SECONDS))).ok()?;
    let mut head = Vec::new();
    let mut byte = [0u8; 1];
    // One byte at a time, so nothing after the head (the client's TLS hello) is taken from the socket.
    while !head.ends_with(b"\r\n\r\n") && !head.ends_with(b"\n\n") {
        if head.len() >= MAX_HEAD || stream.read(&mut byte).ok()? == 0 {
            return None;
        }
        head.push(byte[0]);
    }
    stream.set_read_timeout(None).ok()?;
    String::from_utf8(head).ok()
}

/// `host:port` of a CONNECT target, host in lower case (`[v6]:port` keeps its brackets off).
fn target(authority: &str) -> Option<(String, u16)> {
    let (host, port) = authority.rsplit_once(':')?;
    let host = host.trim_start_matches('[').trim_end_matches(']').to_ascii_lowercase();
    let port: u16 = port.parse().ok()?;
    (!host.is_empty()).then_some((host, port))
}

/// An address the proxy never connects to for a registry name: this Mac, the local network,
/// link-local, multicast or unspecified (a name pointed there would open the Mac's own services).
pub fn private(ip: IpAddr) -> bool {
    match ip {
        IpAddr::V4(v4) => v4.is_loopback() || v4.is_private() || v4.is_link_local() || v4.is_unspecified() || v4.is_multicast() || v4.is_broadcast(),
        IpAddr::V6(v6) => {
            if let Some(v4) = v6.to_ipv4_mapped() {
                return private(IpAddr::V4(v4));
            }
            let first = v6.segments()[0];
            v6.is_loopback() || v6.is_unspecified() || v6.is_multicast() || (first & 0xfe00) == 0xfc00 || (first & 0xffc0) == 0xfe80
        }
    }
}

fn serve(mut client: TcpStream, rules: &Rules) {
    let Some(head) = read_head(&mut client) else {
        respond(&mut client, 400, "Bad Request", "Earendel's registry proxy did not receive a complete request.\n");
        return;
    };
    let mut words = head.lines().next().unwrap_or("").split_whitespace();
    let (method, authority) = (words.next().unwrap_or(""), words.next().unwrap_or(""));
    if !method.eq_ignore_ascii_case("CONNECT") {
        let body = format!("{REFUSED}.\nOnly HTTPS is relayed (CONNECT to port 443); this was {method} {authority}. Use the https:// address of the registry.\n");
        respond(&mut client, 405, "Method Not Allowed by Earendel: only HTTPS (CONNECT) to the official package registries", &body);
        return;
    }
    let Some((host, port)) = target(authority).filter(|(h, p)| rules.allows(h, *p)) else {
        let body = format!("{REFUSED}.\n{authority} is not one of them, so it stays closed. Use what is on this Mac or a library from those registries, and say so in the delivery; do not retry.\n");
        respond(&mut client, 403, REFUSED, &body);
        return;
    };
    let addresses: Vec<SocketAddr> = match rules.resolve.get(&host) {
        Some(addr) => vec![*addr],
        None => (host.as_str(), port).to_socket_addrs().map(|a| a.collect()).unwrap_or_default(),
    };
    let usable: Vec<SocketAddr> = addresses.iter().copied().filter(|a| rules.private_targets || !private(a.ip())).collect();
    if usable.is_empty() {
        let why = if addresses.is_empty() { "its name did not resolve (is the Mac offline?)" } else { "it resolved to an address on this Mac or the local network, which stays closed" };
        let body = format!("{host} was not reached: {why}. Without network the offline mirror is used.\n");
        respond(&mut client, 502, "Bad Gateway: Earendel could not reach the registry", &body);
        return;
    }
    let upstream = usable.iter().find_map(|addr| TcpStream::connect_timeout(addr, Duration::from_secs(CONNECT_SECONDS)).ok());
    let Some(upstream) = upstream else {
        let body = format!("{host} did not accept the connection within {CONNECT_SECONDS} s. Without network the offline mirror is used.\n");
        respond(&mut client, 502, "Bad Gateway: Earendel could not reach the registry", &body);
        return;
    };
    if client.write_all(b"HTTP/1.1 200 Connection established\r\n\r\n").is_err() {
        return;
    }
    splice(client, upstream);
}

/// Copies both ways until each side has finished, then closes both.
fn splice(client: TcpStream, upstream: TcpStream) {
    let (Ok(client_back), Ok(upstream_back)) = (client.try_clone(), upstream.try_clone()) else { return };
    let up = std::thread::spawn(move || copy_then_close(client, upstream));
    copy_then_close(upstream_back, client_back);
    let _ = up.join();
}

fn copy_then_close(mut from: TcpStream, mut to: TcpStream) {
    let _ = io::copy(&mut from, &mut to);
    let _ = to.shutdown(Shutdown::Write);
    let _ = from.shutdown(Shutdown::Read);
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{BufRead, BufReader};

    /// A server on 127.0.0.1 that answers each connection's first line with `echo: <line>`.
    fn echo() -> SocketAddr {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let addr = listener.local_addr().unwrap();
        std::thread::spawn(move || {
            for stream in listener.incoming().flatten() {
                std::thread::spawn(move || {
                    let mut reader = BufReader::new(stream.try_clone().unwrap());
                    let mut line = String::new();
                    let _ = reader.read_line(&mut line);
                    let mut out = stream;
                    let _ = write!(out, "echo: {line}");
                });
            }
        });
        addr
    }

    fn proxy(rules: Rules) -> u16 {
        Proxy::start(rules).unwrap().port()
    }

    /// Sends `request` to the proxy and returns its status line and the stream after the head.
    fn ask(port: u16, request: &str) -> (String, BufReader<TcpStream>) {
        let mut stream = TcpStream::connect(("127.0.0.1", port)).unwrap();
        stream.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
        stream.write_all(request.as_bytes()).unwrap();
        let mut reader = BufReader::new(stream);
        let mut status = String::new();
        reader.read_line(&mut status).unwrap();
        loop {
            let mut line = String::new();
            if reader.read_line(&mut line).unwrap_or(0) == 0 || line == "\r\n" {
                break;
            }
        }
        (status, reader)
    }

    fn rest(mut stream: BufReader<TcpStream>) -> String {
        let mut text = String::new();
        let _ = stream.read_to_string(&mut text);
        text
    }

    #[test]
    fn an_allowed_registry_is_tunnelled_byte_for_byte() {
        let server = echo();
        let port = proxy(Rules { allow: vec![("fake.test".into(), 443)], resolve: HashMap::from([("fake.test".into(), server)]), private_targets: true });
        let (status, mut stream) = ask(port, "CONNECT FAKE.test:443 HTTP/1.1\r\nHost: fake.test:443\r\n\r\n");
        assert!(status.starts_with("HTTP/1.1 200"), "{status}");
        stream.get_mut().write_all(b"hello through the tunnel\n").unwrap();
        stream.get_ref().shutdown(Shutdown::Write).unwrap();
        assert_eq!(rest(stream), "echo: hello through the tunnel\n");
    }

    #[test]
    fn any_other_host_or_port_is_refused_with_what_to_do() {
        let server = echo();
        let rules = Rules { allow: vec![("fake.test".into(), 443)], resolve: HashMap::from([("fake.test".into(), server), ("other.test".into(), server)]), private_targets: true };
        let port = proxy(rules);
        for request in ["CONNECT other.test:443 HTTP/1.1\r\n\r\n", "CONNECT fake.test:22 HTTP/1.1\r\n\r\n", "CONNECT 1.1.1.1:443 HTTP/1.1\r\n\r\n", "CONNECT fake.test.evil.example:443 HTTP/1.1\r\n\r\n"] {
            let (status, stream) = ask(port, request);
            assert!(status.starts_with("HTTP/1.1 403 Forbidden by Earendel") && status.contains("pypi.org"), "{request}: {status}");
            let body = rest(stream);
            assert!(body.contains("is not one of them") && body.contains("say so in the delivery"), "{body}");
        }
        let (status, stream) = ask(port, "GET http://fake.test:443/simple/ HTTP/1.1\r\nHost: fake.test\r\n\r\n");
        assert!(status.starts_with("HTTP/1.1 405"), "{status}");
        assert!(rest(stream).contains("Only HTTPS is relayed"));
    }

    /// The answer leaves in one write, so a client that reads once while the proxy is busy (Python's
    /// `s.recv(4096)`) never gets only its first pieces.
    #[test]
    fn the_answer_is_written_in_one_piece() {
        struct Writes(Vec<Vec<u8>>);
        impl Write for Writes {
            fn write(&mut self, data: &[u8]) -> io::Result<usize> {
                self.0.push(data.to_vec());
                Ok(data.len())
            }
            fn flush(&mut self) -> io::Result<()> {
                Ok(())
            }
        }
        let mut out = Writes(Vec::new());
        send_reply(&mut out, 403, REFUSED, "body\n").unwrap();
        assert_eq!(out.0.len(), 1, "{:?}", out.0.iter().map(|w| String::from_utf8_lossy(w).into_owned()).collect::<Vec<_>>());
        let text = String::from_utf8(out.0.remove(0)).unwrap();
        assert!(text.starts_with(&format!("HTTP/1.1 403 {REFUSED}\r\n")) && text.contains("Content-Length: 5\r\n") && text.ends_with("\r\n\r\nbody\n"), "{text}");
    }

    #[test]
    fn a_registry_name_pointed_at_this_mac_is_not_followed() {
        let server = echo();
        let port = proxy(Rules { allow: vec![("fake.test".into(), 443)], resolve: HashMap::from([("fake.test".into(), server)]), private_targets: false });
        let (status, stream) = ask(port, "CONNECT fake.test:443 HTTP/1.1\r\n\r\n");
        assert!(status.starts_with("HTTP/1.1 502"), "{status}");
        assert!(rest(stream).contains("address on this Mac or the local network"));
    }

    #[test]
    fn private_addresses_are_named() {
        for ip in ["127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.1.1", "0.0.0.0", "::1", "fd00::1", "fe80::1", "::ffff:127.0.0.1", "224.0.0.1"] {
            assert!(private(ip.parse().unwrap()), "{ip}");
        }
        for ip in ["151.101.0.223", "104.16.0.35", "2a04:4e42::223"] {
            assert!(!private(ip.parse().unwrap()), "{ip}");
        }
    }

    #[test]
    fn the_official_rules_name_the_registries_on_443_only() {
        let rules = Rules::official();
        for host in ["pypi.org", "files.pythonhosted.org", "registry.npmjs.org", "crates.io", "index.crates.io", "static.crates.io", "nodejs.org"] {
            assert!(rules.allows(host, 443), "{host}");
            assert!(!rules.allows(host, 80), "{host}:80");
        }
        assert!(!rules.allows("github.com", 443) && !rules.private_targets);
        assert_eq!(target("[::1]:443"), Some(("::1".into(), 443)));
        assert_eq!(target("PyPI.org:443"), Some(("pypi.org".into(), 443)));
        assert_eq!(target("pypi.org"), None);
    }

    #[test]
    fn a_closed_port_is_not_reachable() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        assert!(reachable(&["127.0.0.1"], port, Duration::from_secs(2)));
        drop(listener);
        assert!(!reachable(&["127.0.0.1"], port, Duration::from_secs(2)));
        assert!(!reachable(&["no-such-host.invalid"], 443, Duration::from_secs(2)));
    }

    #[test]
    fn the_environment_and_policy_name_the_one_port() {
        let env = environment(41234);
        assert!(env.contains(&("HTTPS_PROXY".into(), "http://127.0.0.1:41234".into())));
        assert!(env.contains(&("NO_PROXY".into(), "localhost,127.0.0.1,::1".into())));
        let lines = policy_lines(41234);
        let network: Vec<&String> = lines.iter().filter(|l| l.contains("network")).collect();
        assert_eq!(network, ["(allow network-outbound (remote tcp \"localhost:41234\"))"]);
        assert!(lines.iter().all(|l| !l.contains("network-inbound")));
    }
}

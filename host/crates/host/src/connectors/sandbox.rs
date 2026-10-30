//! A local connector server runs under `sandbox-exec` with a minimal profile: it may run its own
//! program, read the system's libraries, read and write only its own folder, and connect only to
//! a proxy the host runs for it on 127.0.0.1. The sandbox language cannot name a remote host (only
//! `*` or `localhost`), so the proxy is what limits the network to the service's own hosts: it
//! answers `CONNECT host:443` for those hosts and nothing else, and checks that each resolves to a
//! public address. The server finds it through `HTTPS_PROXY`; TLS stays end to end.

use std::io::{BufRead, BufReader, Read, Write};
use std::net::{Shutdown, SocketAddr, TcpListener, TcpStream, ToSocketAddrs};
use std::path::Path;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::Arc;
use std::time::Duration;

pub const SANDBOX_EXEC: &str = "/usr/bin/sandbox-exec";

/// The services a TLS client on macOS asks for (certificate trust), and the system log.
const SERVICES: &[&str] = &[
    "com.apple.trustd",
    "com.apple.trustd.agent",
    "com.apple.SecurityServer",
    "com.apple.ocspd",
    "com.apple.system.opendirectoryd.libinfo",
    "com.apple.logd",
    "com.apple.system.notification_center",
];

/// What the system lets every program read: libraries, the dyld cache, certificates, time zones.
const READS: &[&str] = &["/System", "/usr/lib", "/usr/share", "/private/var/db/dyld", "/private/var/db/timezone", "/private/etc/ssl"];

fn quote(value: &str) -> String {
    earendel_sandbox::policy::quote(value)
}

/// The profile for `program` (real path), its folder `own` (real path) and the proxy's port.
pub fn profile(program: &Path, own: &Path, proxy_port: u16) -> String {
    let program = program.to_string_lossy();
    let own = own.to_string_lossy();
    let reads: Vec<String> = READS.iter().map(|p| format!("(subpath {})", quote(p))).collect();
    let services: Vec<String> = SERVICES.iter().map(|s| format!("(global-name {})", quote(s))).collect();
    [
        "(version 1)".to_string(),
        "(deny default)".to_string(),
        format!("(allow process-exec (literal {}))", quote(&program)),
        "(allow sysctl-read)".to_string(),
        "(allow file-read-metadata)".to_string(),
        format!(
            "(allow file-read* (literal \"/\") (literal {}) (literal \"/dev/null\") (literal \"/dev/random\") (literal \"/dev/urandom\") {})",
            quote(&program),
            reads.join(" ")
        ),
        // Code it may map: its own program and the system's libraries (zsh's modules in the tests).
        format!("(allow file-map-executable (literal {}) (subpath \"/usr/lib\") (subpath \"/System\"))", quote(&program)),
        format!("(allow file-read* file-write* (subpath {}))", quote(&own)),
        "(allow file-write* (literal \"/dev/null\"))".to_string(),
        format!("(allow mach-lookup {})", services.join(" ")),
        format!("(allow network-outbound (remote tcp {}))", quote(&format!("localhost:{proxy_port}"))),
    ]
    .join("\n")
}

// ---------------------------------------------------------------------------------------------
// The proxy

/// Whether an address is this Mac, its network or a metadata service (never a service's host).
fn private(addr: &SocketAddr) -> bool {
    earendel_web::http::is_private(addr.ip())
}

pub struct Proxy {
    port: u16,
    stop: Arc<AtomicBool>,
    /// Bytes tunnelled each way, for the egress journal.
    pub sent: Arc<AtomicU64>,
    pub received: Arc<AtomicU64>,
}

impl Proxy {
    /// Allows `CONNECT host:port` for exactly `allowed`; `public_only` refuses a host that
    /// resolves to a private address (tests tunnel to loopback with it off).
    pub fn start(allowed: Vec<(String, u16)>, public_only: bool) -> std::io::Result<Proxy> {
        let listener = TcpListener::bind("127.0.0.1:0")?;
        listener.set_nonblocking(true)?;
        let port = listener.local_addr()?.port();
        let stop = Arc::new(AtomicBool::new(false));
        let (sent, received) = (Arc::new(AtomicU64::new(0)), Arc::new(AtomicU64::new(0)));
        let (stopped, out, back) = (stop.clone(), sent.clone(), received.clone());
        let allowed = Arc::new(allowed);
        std::thread::spawn(move || {
            while !stopped.load(Ordering::SeqCst) {
                match listener.accept() {
                    Ok((client, _)) => {
                        let (allowed, out, back) = (allowed.clone(), out.clone(), back.clone());
                        std::thread::spawn(move || serve(client, &allowed, public_only, &out, &back));
                    }
                    Err(_) => std::thread::sleep(Duration::from_millis(10)),
                }
            }
        });
        Ok(Proxy { port, stop, sent, received })
    }

    pub fn port(&self) -> u16 {
        self.port
    }
}

impl Drop for Proxy {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
    }
}

fn refuse(mut client: TcpStream, status: &str) {
    let _ = client.write_all(format!("HTTP/1.1 {status}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n").as_bytes());
}

fn serve(client: TcpStream, allowed: &[(String, u16)], public_only: bool, out: &AtomicU64, back: &AtomicU64) {
    let _ = client.set_nonblocking(false);
    let _ = client.set_read_timeout(Some(Duration::from_secs(10)));
    let Ok(reading) = client.try_clone() else { return };
    let mut reader = BufReader::new(reading);
    let mut first = String::new();
    if reader.read_line(&mut first).is_err() {
        return;
    }
    loop {
        let mut line = String::new();
        match reader.read_line(&mut line) {
            Ok(0) | Err(_) => return,
            Ok(_) if line == "\r\n" || line == "\n" => break,
            Ok(_) if line.len() > 8192 => return,
            Ok(_) => {}
        }
    }
    let mut parts = first.split_whitespace();
    let (method, target) = (parts.next().unwrap_or(""), parts.next().unwrap_or(""));
    if method != "CONNECT" {
        return refuse(client, "405 Method Not Allowed");
    }
    let Some((host, port)) = target.rsplit_once(':').and_then(|(h, p)| Some((h.to_ascii_lowercase(), p.parse::<u16>().ok()?))) else {
        return refuse(client, "400 Bad Request");
    };
    if !allowed.iter().any(|(h, p)| *h == host && *p == port) {
        return refuse(client, "403 Forbidden");
    }
    let addresses: Vec<SocketAddr> = (host.as_str(), port).to_socket_addrs().map(|a| a.collect()).unwrap_or_default();
    let Some(address) = addresses.into_iter().find(|a| !public_only || !private(a)) else {
        return refuse(client, "502 Bad Gateway");
    };
    let Ok(upstream) = TcpStream::connect_timeout(&address, Duration::from_secs(10)) else {
        return refuse(client, "502 Bad Gateway");
    };
    let _ = client.set_read_timeout(None);
    if (&client).write_all(b"HTTP/1.1 200 Connection Established\r\n\r\n").is_err() {
        return;
    }
    // Bytes the client sent after its CONNECT head are still in the reader's buffer.
    let early = reader.buffer().to_vec();
    if !early.is_empty() && (&upstream).write_all(&early).is_ok() {
        out.fetch_add(early.len() as u64, Ordering::Relaxed);
    }
    let (Ok(client_back), Ok(upstream_back)) = (client.try_clone(), upstream.try_clone()) else { return };
    let back_count = std::thread::scope(|scope| {
        let returning = scope.spawn(move || pipe(upstream_back, client_back));
        let sent = pipe(client, upstream);
        out.fetch_add(sent, Ordering::Relaxed);
        returning.join().unwrap_or(0)
    });
    back.fetch_add(back_count, Ordering::Relaxed);
}

/// Copies until either side closes; returns the bytes copied.
fn pipe(mut from: TcpStream, mut to: TcpStream) -> u64 {
    let mut buffer = [0u8; 16 * 1024];
    let mut total = 0u64;
    loop {
        match from.read(&mut buffer) {
            Ok(0) | Err(_) => break,
            Ok(n) => {
                if to.write_all(&buffer[..n]).is_err() {
                    break;
                }
                total += n as u64;
            }
        }
    }
    let _ = to.shutdown(Shutdown::Write);
    let _ = from.shutdown(Shutdown::Read);
    total
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_profile_denies_by_default_and_reaches_only_the_proxy() {
        let text = profile(Path::new("/Users/x/Earendel/connectors/bin/github-mcp-server"), Path::new("/Users/x/Earendel/connectors/github"), 51234);
        let lines: Vec<&str> = text.lines().collect();
        assert_eq!(lines[1], "(deny default)");
        let network: Vec<&&str> = lines.iter().filter(|l| l.contains("network")).collect();
        assert_eq!(network, [&"(allow network-outbound (remote tcp \"localhost:51234\"))"]);
        let writes: Vec<&&str> = lines.iter().filter(|l| l.contains("file-write")).collect();
        assert_eq!(writes.len(), 2);
        assert!(writes[0].contains("(subpath \"/Users/x/Earendel/connectors/github\")"));
        assert!(writes[1].contains("/dev/null"));
        assert!(!text.contains("process-fork") && !text.contains("(subpath \"/Users\")"), "{text}");
        assert!(text.contains("(allow process-exec (literal \"/Users/x/Earendel/connectors/bin/github-mcp-server\"))"));
    }

    fn connect(proxy: &Proxy, target: &str) -> (String, TcpStream) {
        let mut stream = TcpStream::connect(("127.0.0.1", proxy.port())).unwrap();
        stream.write_all(format!("CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n").as_bytes()).unwrap();
        let mut reader = BufReader::new(stream.try_clone().unwrap());
        let mut status = String::new();
        reader.read_line(&mut status).unwrap();
        let mut blank = String::new();
        reader.read_line(&mut blank).unwrap();
        (status, stream)
    }

    #[test]
    fn the_proxy_tunnels_only_to_the_services_hosts() {
        let echo = TcpListener::bind("127.0.0.1:0").unwrap();
        let echo_port = echo.local_addr().unwrap().port();
        std::thread::spawn(move || {
            for stream in echo.incoming().flatten() {
                let mut back = stream.try_clone().unwrap();
                let mut reader = BufReader::new(stream);
                let mut line = String::new();
                if reader.read_line(&mut line).is_ok() {
                    let _ = back.write_all(format!("echo {line}").as_bytes());
                }
            }
        });
        let proxy = Proxy::start(vec![("127.0.0.1".into(), echo_port)], false).unwrap();
        let (status, mut tunnel) = connect(&proxy, &format!("127.0.0.1:{echo_port}"));
        assert!(status.starts_with("HTTP/1.1 200"), "{status}");
        tunnel.write_all(b"ciao\n").unwrap();
        let mut answer = String::new();
        BufReader::new(tunnel).read_line(&mut answer).unwrap();
        assert_eq!(answer, "echo ciao\n");
        assert!(connect(&proxy, "example.com:443").0.starts_with("HTTP/1.1 403"), "another host");
        assert!(connect(&proxy, &format!("127.0.0.1:{}", echo_port.wrapping_add(1))).0.starts_with("HTTP/1.1 403"), "another port");
        let public = Proxy::start(vec![("127.0.0.1".into(), echo_port)], true).unwrap();
        assert!(connect(&public, &format!("127.0.0.1:{echo_port}")).0.starts_with("HTTP/1.1 502"), "a private address for a real service");
        let mut plain = TcpStream::connect(("127.0.0.1", proxy.port())).unwrap();
        plain.write_all(b"GET http://example.com/ HTTP/1.1\r\n\r\n").unwrap();
        let mut status = String::new();
        BufReader::new(plain).read_line(&mut status).unwrap();
        assert!(status.starts_with("HTTP/1.1 405"), "only CONNECT: {status}");
    }
}

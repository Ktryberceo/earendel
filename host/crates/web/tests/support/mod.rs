//! A local HTTP/1.1 server that replays recorded responses by path, for the web tests.

use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpListener;
use std::sync::{Arc, Mutex};
use std::time::Duration;

#[derive(Clone)]
pub struct Route {
    pub status: u16,
    pub headers: Vec<(String, String)>,
    pub body: Vec<u8>,
    pub delay_ms: u64,
}

impl Route {
    pub fn new(status: u16, content_type: &str, body: impl Into<Vec<u8>>) -> Route {
        Route { status, headers: vec![("Content-Type".into(), content_type.into())], body: body.into(), delay_ms: 0 }
    }
    pub fn html(body: impl Into<Vec<u8>>) -> Route {
        Route::new(200, "text/html; charset=utf-8", body)
    }
    pub fn json(body: impl Into<Vec<u8>>) -> Route {
        Route::new(200, "application/json", body)
    }
    pub fn redirect(status: u16, location: &str) -> Route {
        Route { status, headers: vec![("Location".into(), location.into())], body: Vec::new(), delay_ms: 0 }
    }
    pub fn delayed(mut self, ms: u64) -> Route {
        self.delay_ms = ms;
        self
    }
}

pub fn fixture(name: &str) -> Vec<u8> {
    std::fs::read(format!("{}/tests/fixtures/{name}", env!("CARGO_MANIFEST_DIR"))).expect("fixture")
}

pub struct Server {
    pub base: String,
    /// "METHOD /path body" of every request, in arrival order.
    pub hits: Arc<Mutex<Vec<String>>>,
    stopped: Arc<std::sync::atomic::AtomicBool>,
}

impl Server {
    /// Closes the port: later connections are refused, as without a network.
    pub fn stop(&self) {
        self.stopped.store(true, std::sync::atomic::Ordering::SeqCst);
        std::thread::sleep(Duration::from_millis(50));
    }
    pub fn hits(&self) -> Vec<String> {
        self.hits.lock().unwrap().clone()
    }
    pub fn count(&self, path: &str) -> usize {
        self.hits().iter().filter(|h| h.split(' ').nth(1).map(|p| p.split('?').next() == Some(path)).unwrap_or(false)).count()
    }
}

pub fn start(routes: Vec<(&str, Route)>) -> Server {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    let routes: Arc<Vec<(String, Route)>> = Arc::new(routes.into_iter().map(|(p, r)| (p.to_string(), r)).collect());
    let hits = Arc::new(Mutex::new(Vec::new()));
    let seen = hits.clone();
    let stopped = Arc::new(std::sync::atomic::AtomicBool::new(false));
    let stop = stopped.clone();
    listener.set_nonblocking(true).unwrap();
    std::thread::spawn(move || {
        loop {
            if stop.load(std::sync::atomic::Ordering::SeqCst) {
                return;
            }
            let mut stream = match listener.accept() {
                Ok((stream, _)) => stream,
                Err(_) => {
                    std::thread::sleep(Duration::from_millis(5));
                    continue;
                }
            };
            let _ = stream.set_nonblocking(false);
            let routes = routes.clone();
            let seen = seen.clone();
            std::thread::spawn(move || {
                let _ = stream.set_read_timeout(Some(Duration::from_secs(5)));
                let mut reader = BufReader::new(stream.try_clone().unwrap());
                let mut line = String::new();
                if reader.read_line(&mut line).is_err() {
                    return;
                }
                let mut parts = line.split_whitespace();
                let method = parts.next().unwrap_or("").to_string();
                let target = parts.next().unwrap_or("").to_string();
                let mut length = 0usize;
                loop {
                    let mut header = String::new();
                    if reader.read_line(&mut header).is_err() || header == "\r\n" || header.is_empty() {
                        break;
                    }
                    if let Some((k, v)) = header.split_once(':') {
                        if k.eq_ignore_ascii_case("content-length") {
                            length = v.trim().parse().unwrap_or(0);
                        }
                    }
                }
                let mut body = vec![0u8; length];
                let _ = reader.read_exact(&mut body);
                seen.lock().unwrap().push(format!("{method} {target} {}", String::from_utf8_lossy(&body)));
                let path = target.split('?').next().unwrap_or("").to_string();
                let route = routes.iter().find(|(p, _)| *p == path).map(|(_, r)| r.clone()).unwrap_or_else(|| Route::new(404, "text/plain", "not found"));
                if route.delay_ms > 0 {
                    std::thread::sleep(Duration::from_millis(route.delay_ms));
                }
                let mut head = format!("HTTP/1.1 {} X\r\nContent-Length: {}\r\nConnection: close\r\n", route.status, route.body.len());
                for (k, v) in &route.headers {
                    head.push_str(&format!("{k}: {v}\r\n"));
                }
                head.push_str("\r\n");
                let _ = stream.write_all(head.as_bytes());
                let _ = stream.write_all(&route.body);
                let _ = stream.flush();
            });
        }
    });
    Server { base, hits, stopped }
}

/// A local address where nothing listens: connecting fails at once, as without a network.
pub fn closed_base() -> String {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let addr = listener.local_addr().unwrap();
    drop(listener);
    format!("http://{addr}")
}

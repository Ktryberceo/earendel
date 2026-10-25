//! Rust tests of developer_agents. The unchanged Python tests (test_developer_agents, 10 tests)
//! run against this code through tests/rust_port/sessions/run_tests.py --agents; these cover the
//! same contracts natively, plus the proxy's parsing edges.

use super::proxy::py_int;
use super::*;
use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};

/// A scratch directory, removed when the guard drops.
struct Scratch(Vec<u8>);

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(OsStr::from_bytes(&self.0));
    }
}

impl std::ops::Deref for Scratch {
    type Target = Vec<u8>;
    fn deref(&self) -> &Vec<u8> {
        &self.0
    }
}

fn scratch(name: &str) -> Scratch {
    let dir = std::env::temp_dir().join(format!("earendel-agents-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    Scratch(dir.canonicalize().unwrap().into_os_string().into_vec())
}

#[test]
fn commands_take_no_shell_and_pin_local_endpoints() {
    let dir = scratch("commands");
    for name in ["codex", "opencode", "goose"] {
        let binary = format!("/opt/agent/bin/{name}");
        let (argv, env) = agent_command(name, binary.as_bytes(), &json!("m:tag"), b"do \"x\"; rm -rf /", &dir, &dir, "11434").unwrap();
        assert_eq!(argv[0], binary.as_bytes());
        assert_eq!(argv.last().unwrap(), b"do \"x\"; rm -rf /");
        assert_eq!(env.iter().find(|(k, _)| k == b"HOME").unwrap().1, *dir);
    }
    let config: Value = serde_json::from_slice(&std::fs::read(OsStr::from_bytes(&[&dir[..], b"/opencode.json"].concat())).unwrap()).unwrap();
    assert_eq!(config["provider"]["ollama"]["options"]["baseURL"], "http://127.0.0.1:11434/v1");
    assert_eq!(config["permission"]["webfetch"], "deny");
    assert_eq!(config["provider"]["ollama"]["options"]["headerTimeout"], 1800000);
    assert_eq!(config["provider"]["ollama"]["models"]["m:tag"]["limit"]["context"], AGENT_CONTEXT_TOKENS);
    let (_, env) = agent_command("goose", b"/g", &json!("m"), b"p", &dir, &dir, "11434").unwrap();
    assert_eq!(env.iter().find(|(k, _)| k == b"GOOSE_CONTEXT_LIMIT").unwrap().1, b"32768");
    let (argv, _) = agent_command("codex", b"/c", &json!("m"), b"p", &dir, &dir, "11434").unwrap();
    assert!(argv.contains(&b"model_context_window=32768".to_vec()));
    assert!(Path::new(OsStr::from_bytes(&[&dir[..], b"/codex"].concat())).is_dir());
    let error = agent_command("aider", b"/bin/sh", &json!("m"), b"p", &dir, &dir, "11434").unwrap_err();
    assert!(error.is("ValueError") && error.message() == "unknown_agent");
}

#[test]
fn profile_confines_network_writes_and_reads() {
    let dir = scratch("profile");
    let profile = sandbox_profile(&dir, &dir, &[], "50123").unwrap();
    assert!(profile.contains("(deny network-outbound)"));
    assert!(profile.contains("(remote ip \"localhost:50123\")"));
    assert!(!profile.contains("unix-socket"));
    let quoted = format!("(subpath \"{}\")", String::from_utf8_lossy(&dir));
    assert!(profile.contains(&format!("(allow file-write* {quoted} {quoted}")));
    assert!(profile.ends_with("(allow file-read-metadata)\n"));
}

#[test]
fn limits_are_the_python_constants() {
    assert_eq!(PROXY_BODY_BYTES, 8 * 1024 * 1024);
    assert_eq!(PROXY_PROMPT_BYTES, 131072);
    assert_eq!(AGENT_CONTEXT_TOKENS, 32768);
    assert_eq!((MAX_PASSES, CHECK_RESERVE_S, OUTPUT_TAIL_BYTES), (3, 300.0, 16384));
}

#[test]
fn python_int_rules() {
    for (text, expected) in [(" 12 ", Some(12)), ("+5", Some(5)), ("-0", Some(0)), ("1_0", Some(10)), ("1__0", None), ("_1", None), ("0x10", None), ("\u{a0}2", Some(2)), ("", None)] {
        assert_eq!(py_int(text), expected, "{text:?}");
    }
    assert!(py_int(&"1".repeat(4300)).is_some());
    assert!(py_int(&"1".repeat(4301)).is_none());
}

#[test]
fn paths_follow_posixpath() {
    assert_eq!(fs::normpath(b"/a/./b/../c//"), b"/a/c");
    assert_eq!(fs::normpath(b"//x/../y"), b"//y");
    assert_eq!(fs::pure(b"a//b/./"), b"a/b");
    assert_eq!(fs::parent(b"/opt/agent/bin/x"), b"/opt/agent/bin");
    assert_eq!(fs::parent(b"x"), b".");
    assert_eq!(fs::units(b"a\xe9"), vec![0x61, 0xdce9]);
    let dir = scratch("loop");
    let looped = [&dir[..], b"/loop"].concat();
    std::os::unix::fs::symlink(OsStr::from_bytes(&looped), OsStr::from_bytes(&looped)).unwrap();
    assert!(fs::resolve(&looped).unwrap_err().is("RuntimeError"));
}

/// One exchange through a running proxy: what the client got and what the fake Ollama received.
fn exchange(proxy: &ModelProxy, upstream: &TcpListener, request: &[u8]) -> (Vec<u8>, Vec<u8>) {
    let mut client = TcpStream::connect(("127.0.0.1", proxy.port())).unwrap();
    client.write_all(request).unwrap();
    upstream.set_nonblocking(false).unwrap();
    let handle = {
        let upstream = upstream.try_clone().unwrap();
        std::thread::spawn(move || {
            upstream.set_nonblocking(true).unwrap();
            let deadline = std::time::Instant::now() + std::time::Duration::from_secs(2);
            loop {
                match upstream.accept() {
                    Ok((mut stream, _)) => {
                        stream.set_nonblocking(false).unwrap();
                        stream.set_read_timeout(Some(std::time::Duration::from_millis(300))).unwrap();
                        let mut got = Vec::new();
                        let mut buffer = [0u8; 65536];
                        while let Ok(n) = stream.read(&mut buffer) {
                            if n == 0 {
                                break;
                            }
                            got.extend_from_slice(&buffer[..n]);
                        }
                        stream.write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok").unwrap();
                        return got;
                    }
                    Err(_) if std::time::Instant::now() < deadline => std::thread::sleep(std::time::Duration::from_millis(10)),
                    Err(_) => return Vec::new(),
                }
            }
        })
    };
    let mut response = Vec::new();
    client.set_read_timeout(Some(std::time::Duration::from_secs(5))).unwrap();
    let _ = client.read_to_end(&mut response);
    (response, handle.join().unwrap())
}

#[test]
fn only_inference_for_the_pinned_model_is_forwarded() {
    let upstream = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = upstream.local_addr().unwrap().port();
    let proxy = ModelProxy::start(json!("pinned"), port, false).unwrap();
    let post = |path: &str, body: &str| format!("POST {path} HTTP/1.1\r\nHost: x\r\nContent-Length: {}\r\n\r\n{body}", body.len()).into_bytes();
    let (response, received) = exchange(&proxy, &upstream, &post("/api/chat", "{\"model\": \"pinned\"}"));
    assert!(response.starts_with(b"HTTP/1.1 200"));
    assert!(received.ends_with(b"{\"model\": \"pinned\", \"think\": false}"));
    assert!(String::from_utf8_lossy(&received).contains(&format!("Host: 127.0.0.1:{port}\r\n")));
    let (_, received) = exchange(&proxy, &upstream, &post("/v1/chat/completions", "{\"model\": \"pinned\", \"reasoning_effort\": \"high\"}"));
    assert!(received.ends_with(b"{\"model\": \"pinned\", \"reasoning_effort\": \"none\"}"));
    let (response, _) = exchange(&proxy, &upstream, &post("/api/chat", "{\"model\": \"other\"}"));
    let body = "{\"error\": \"earendel_proxy_model\"}";
    let expected = format!("HTTP/1.1 403 Refused\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len());
    assert_eq!(response, expected.as_bytes());
    let (response, _) = exchange(&proxy, &upstream, &post("/api/pull", "{\"model\": \"pinned\"}"));
    assert!(response.starts_with(b"HTTP/1.1 403 Refused"));
    let oversized = format!("{{\"model\": \"pinned\", \"x\": \"{}\"}}", "x".repeat(131072));
    let (response, received) = exchange(&proxy, &upstream, &post("/v1/chat/completions", &oversized));
    assert!(response.starts_with(b"HTTP/1.1 413 Refused"));
    assert!(received.is_empty());
    let (response, _) = exchange(&proxy, &upstream, b"POST /api/chat HTTP/1.1\r\nContent-Length: 8388609\r\n\r\n");
    assert!(response.ends_with(b"{\"error\": \"earendel_proxy_body_size\"}"));
    let (response, _) = exchange(&proxy, &upstream, b"POST /api/chat HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n");
    assert!(response.starts_with(b"HTTP/1.1 411 Refused"));
    assert_eq!(proxy.refused(), vec!["model", "route", "context_size", "body_size", "chunked_request"]);
    assert_eq!(proxy.requests(), vec![("/api/chat".to_string(), 1), ("/v1/chat/completions".to_string(), 1)]);
    proxy.close();
}

#[test]
fn close_drops_in_flight_streams_promptly() {
    let upstream = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = upstream.local_addr().unwrap().port();
    let proxy = ModelProxy::start(json!("pinned"), port, false).unwrap();
    let dropped = std::thread::spawn(move || {
        let (mut stream, _) = upstream.accept().unwrap();
        let mut buffer = [0u8; 4096];
        let _ = stream.read(&mut buffer);
        let _ = stream.write_all(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n");
        loop {
            if stream.write_all(b"1\r\nx\r\n").is_err() {
                return true;
            }
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
    });
    let mut client = TcpStream::connect(("127.0.0.1", proxy.port())).unwrap();
    client.write_all(b"POST /api/chat HTTP/1.1\r\nContent-Length: 18\r\n\r\n{\"model\":\"pinned\"}").unwrap();
    let mut first = [0u8; 64];
    let _ = client.read(&mut first).unwrap();
    let started = Instant::now();
    proxy.close();
    assert!(started.elapsed() < Duration::from_secs(6));
    assert!(dropped.join().unwrap());
}

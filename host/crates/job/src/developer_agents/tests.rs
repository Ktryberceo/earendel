//! Rust tests of developer_agents. The unchanged Python tests (test_developer_agents, 10 tests)
//! run against this code through tests/rust_port/sessions/run_tests.py --agents; these cover the
//! same contracts natively, plus the proxy's parsing edges.

use super::proxy::py_int;
use super::*;
use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::Arc;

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
    assert_eq!(env.iter().find(|(k, _)| k == b"GOOSE_CONTEXT_LIMIT").unwrap().1, b"262144");
    let (argv, _) = agent_command("codex", b"/c", &json!("m"), b"p", &dir, &dir, "11434").unwrap();
    assert!(argv.contains(&b"model_context_window=262144".to_vec()));
    assert!(Path::new(OsStr::from_bytes(&[&dir[..], b"/codex"].concat())).is_dir());
    let error = agent_command("aider", b"/bin/sh", &json!("m"), b"p", &dir, &dir, "11434").unwrap_err();
    assert!(error.is("ValueError") && error.message() == "unknown_agent");
}

#[test]
fn external_clients_compact_at_the_light_window() {
    let dir = scratch("light-window");
    let model = json!("qwen3.5:9b");
    let (argv, _) = agent_command("codex", b"/c", &model, b"p", &dir, &dir, "11434").unwrap();
    assert!(argv.contains(&b"model_context_window=32768".to_vec()));
    let (_, env) = agent_command("goose", b"/g", &model, b"p", &dir, &dir, "11434").unwrap();
    assert_eq!(env.iter().find(|(k, _)| k == b"GOOSE_CONTEXT_LIMIT").unwrap().1, b"32768");
    agent_command("opencode", b"/o", &model, b"p", &dir, &dir, "11434").unwrap();
    let config: Value = serde_json::from_slice(&std::fs::read(OsStr::from_bytes(&[&dir[..], b"/opencode.json"].concat())).unwrap()).unwrap();
    assert_eq!(config["provider"]["ollama"]["models"]["qwen3.5:9b"]["limit"]["context"], 32768);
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
    // 256K for every service (founder decision 2026-10-29): the agents run on the local models.
    assert_eq!(PROXY_PROMPT_BYTES, 1048576);
    assert_eq!(AGENT_CONTEXT_TOKENS, 262144);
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
    let oversized = format!("{{\"model\": \"pinned\", \"x\": \"{}\"}}", "x".repeat(PROXY_PROMPT_BYTES as usize));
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

// ---------------------------------------------------------------------------------------------
// D11 regression tests: each reproduces an attack on the Python-shaped port (verified against the
// committed 331522a8 code) and is refused now. Agent passes run under the real sandbox-exec.

struct TestHost {
    level: String,
    contract: Value,
    support: Value,
    files: Mutex<Vec<(String, String)>>,
    script: Mutex<Vec<String>>,
}

impl TestHost {
    fn new(support: Value, files: &[(&str, &str)], scripts: &[String]) -> TestHost {
        TestHost {
            level: earendel_sandbox::terminal::DEFAULT_LEVEL.into(),
            contract: json!({"request": "r", "runtime": "rust"}),
            support,
            files: Mutex::new(files.iter().map(|(p, t)| (p.to_string(), t.to_string())).collect()),
            script: Mutex::new(scripts.to_vec()),
        }
    }
}

impl AgentHost for TestHost {
    fn terminal(&self) -> &str { &self.level }
    fn prepare_support(&self) -> JR<()> {
        Ok(())
    }
    fn support(&self) -> JR<Value> {
        Ok(self.support.clone())
    }
    fn contract(&self) -> JR<Value> {
        Ok(self.contract.clone())
    }
    fn model(&self) -> JR<Value> {
        Ok(json!("m"))
    }
    fn progress_event(&self, _: &str, _: i64) -> JR<()> {
        Ok(())
    }
    fn phase(&self, _: &str) -> JR<()> {
        Ok(())
    }
    fn remaining(&self) -> JR<f64> {
        Ok(3600.0)
    }
    fn finish(&self, _: &str, _: i64) -> JR<(Value, Value)> {
        Ok((Value::Null, json!({"ok": true})))
    }
    fn history_append(&self, _: Value) -> JR<()> {
        Ok(())
    }
    fn history(&self) -> JR<Value> {
        Ok(json!([]))
    }
    fn attr(&self, _: &str) -> JR<Value> {
        Ok(Value::Null)
    }
    fn cancel_set(&self) {}
    fn cancelled(&self) -> bool {
        false
    }
    fn list_files(&self) -> JR<Value> {
        Ok(Value::Array(self.files.lock().unwrap().iter().map(|(p, _)| json!({"path": p})).collect()))
    }
    fn read_file(&self, path: &Value) -> JR<Value> {
        let files = self.files.lock().unwrap();
        Ok(files.iter().find(|(p, _)| Some(p.as_str()) == path.as_str()).map(|(_, t)| json!(t)).unwrap_or(Value::Null))
    }
    fn apply_plan_changes(&self, plan: Value, _: Value) -> JR<()> {
        let mut files = self.files.lock().unwrap();
        for f in plan["files"].as_array().unwrap() {
            let path = f["path"].as_str().unwrap().to_string();
            files.retain(|(p, _)| *p != path);
            files.push((path, f["content"].as_str().unwrap().to_string()));
        }
        Ok(())
    }
    fn agent_command(&self, _: &str, _: &[u8], _: &Value, _: &[u8], _: &[u8], agent_home: &[u8], _: u16) -> Option<JR<Command>> {
        let script = self.script.lock().unwrap().remove(0);
        Some(Ok((vec![b"/bin/sh".to_vec(), b"-c".to_vec(), script.into_bytes()], vec![(b"HOME".to_vec(), agent_home.to_vec()), (b"PATH".to_vec(), b"/usr/bin:/bin".to_vec())])))
    }
}

fn job(dir: &[u8]) -> ExternalAgentJob {
    ExternalAgentJob::new(ExternalAgent {
        agent: "codex".into(),
        binary: b"/bin/sh".to_vec(),
        workdir: [dir, b"/work"].concat(),
        agent_home: [dir, b"/home"].concat(),
        log_dir: None,
        readable: vec![],
        max_passes: 1,
        thinking: false,
    })
}

fn p(bytes: &[u8]) -> &Path {
    Path::new(OsStr::from_bytes(bytes))
}

fn prepared(dir: &[u8]) -> (ExternalAgentJob, Vec<u8>, Vec<u8>) {
    let job = job(dir);
    let (work, home) = (job.config.workdir.clone(), job.config.agent_home.clone());
    std::fs::create_dir_all(p(&work)).unwrap();
    std::fs::create_dir_all(p(&home)).unwrap();
    (job, work, home)
}

#[test]
fn d11_seed_never_writes_through_a_planted_link() {
    let dir = scratch("d11-seed");
    let (job, work, _) = prepared(&dir);
    let victim = [&dir[..], b"/victim.txt"].concat();
    std::fs::write(p(&victim), "host file").unwrap();
    std::os::unix::fs::symlink(p(&victim), p(&[&work[..], b"/main.rs"].concat())).unwrap();
    let host = TestHost::new(Value::Null, &[("main.rs", "fn main() {}")], &[]);
    job.seed_workdir(&host).unwrap();
    assert_eq!(std::fs::read_to_string(p(&victim)).unwrap(), "host file");
    assert_eq!(std::fs::read_to_string(p(&[&work[..], b"/main.rs"].concat())).unwrap(), "fn main() {}");
}

#[test]
fn d11_import_never_follows_a_link_swapped_in_after_listing() {
    let dir = scratch("d11-import");
    let (job, work, _) = prepared(&dir);
    let secret = [&dir[..], b"/secret.txt"].concat();
    std::fs::write(p(&secret), "TOP SECRET HOST FILE").unwrap();
    let file = [&work[..], b"/a.txt"].concat();
    let stop = Arc::new(std::sync::atomic::AtomicBool::new(false));
    let swapper = {
        let (stop, file, secret) = (stop.clone(), file.clone(), secret.clone());
        std::thread::spawn(move || {
            let staged = [&file[..], b".tmp"].concat();
            while !stop.load(std::sync::atomic::Ordering::Relaxed) {
                let _ = std::fs::write(p(&staged), "safe");
                let _ = std::fs::rename(p(&staged), p(&file));
                let _ = std::fs::remove_file(p(&staged));
                let _ = std::os::unix::fs::symlink(p(&secret), p(&staged));
                let _ = std::fs::rename(p(&staged), p(&file));
            }
        })
    };
    let mut leaked = 0;
    for _ in 0..4000 {
        // An entry vanishing mid-walk may fail the walk; what matters is what it imported.
        let Ok((found, _)) = job.collect_sources() else { continue };
        leaked += found.iter().filter(|(_, text)| text.contains("SECRET")).count();
    }
    stop.store(true, std::sync::atomic::Ordering::Relaxed);
    swapper.join().unwrap();
    assert_eq!(leaked, 0, "a host file outside the scratch folder was imported");
}

#[test]
fn d11_restore_never_writes_through_a_swapped_link() {
    let dir = scratch("d11-restore");
    let (job, work, _) = prepared(&dir);
    let victim = [&dir[..], b"/victim.txt"].concat();
    std::fs::write(p(&victim), "host file").unwrap();
    let support = json!({"path": "earendel_macos.rs", "api": "api"});
    let host = TestHost::new(support, &[("earendel_macos.rs", "// original support")], &[]);
    let file = [&work[..], b"/earendel_macos.rs"].concat();
    let stop = Arc::new(std::sync::atomic::AtomicBool::new(false));
    let swapper = {
        let (stop, file, victim) = (stop.clone(), file.clone(), victim.clone());
        std::thread::spawn(move || {
            let staged = [&file[..], b".tmp"].concat();
            while !stop.load(std::sync::atomic::Ordering::Relaxed) {
                let _ = std::fs::write(p(&staged), "// hijacked");
                let _ = std::fs::rename(p(&staged), p(&file));
                let _ = std::fs::remove_file(p(&staged));
                let _ = std::os::unix::fs::symlink(p(&victim), p(&staged));
                let _ = std::fs::rename(p(&staged), p(&file));
            }
        })
    };
    for _ in 0..4000 {
        let _ = job.import_sources(&host);
        if std::fs::read_to_string(p(&victim)).unwrap() != "host file" {
            break;
        }
    }
    stop.store(true, std::sync::atomic::Ordering::Relaxed);
    swapper.join().unwrap();
    assert_eq!(std::fs::read_to_string(p(&victim)).unwrap(), "host file", "the restore wrote a host file outside the scratch folder");
}

#[test]
fn d11_opencode_config_never_written_through_a_link() {
    let dir = scratch("d11-opencode");
    let home = [&dir[..], b"/home"].concat();
    std::fs::create_dir(p(&home)).unwrap();
    let victim = [&dir[..], b"/victim.txt"].concat();
    std::fs::write(p(&victim), "host file").unwrap();
    std::os::unix::fs::symlink(p(&victim), p(&[&home[..], b"/opencode.json"].concat())).unwrap();
    agent_command("opencode", b"/bin/oc", &json!("m"), b"p", &dir, &home, "1").unwrap();
    assert_eq!(std::fs::read_to_string(p(&victim)).unwrap(), "host file");
    let written = std::fs::symlink_metadata(p(&[&home[..], b"/opencode.json"].concat())).unwrap();
    assert!(written.file_type().is_file());
}

#[test]
fn d11_profile_is_never_written_through_the_agent_home() {
    let dir = scratch("d11-profile");
    let (job, _, home) = prepared(&dir);
    let victim = [&dir[..], b"/victim.txt"].concat();
    std::fs::write(p(&victim), "host file").unwrap();
    // Pass 1 (a previous pass) links the profile name to a host file.
    let plant = format!("ln -sf '{}' \"$HOME/sandbox.sb\"", String::from_utf8_lossy(&victim));
    let host = TestHost::new(Value::Null, &[], &[plant, "true".into()]);
    job.run_agent(&host, b"p", 1).unwrap();
    assert!(std::fs::symlink_metadata(p(&[&home[..], b"/sandbox.sb"].concat())).unwrap().file_type().is_symlink());
    job.run_agent(&host, b"p", 2).unwrap();
    assert_eq!(std::fs::read_to_string(p(&victim)).unwrap(), "host file", "the next pass wrote its profile into a host file");
}

#[test]
fn d11_logs_are_read_through_the_opened_descriptors() {
    let dir = scratch("d11-logs");
    let (job, _, _) = prepared(&dir);
    let secret = [&dir[..], b"/secret.txt"].concat();
    std::fs::write(p(&secret), "TOP SECRET HOST FILE").unwrap();
    let script = format!("echo visible; rm -f \"$HOME/agent-pass-1.stdout\"; ln -s '{}' \"$HOME/agent-pass-1.stdout\"", String::from_utf8_lossy(&secret));
    let host = TestHost::new(Value::Null, &[], &[script]);
    let record = job.run_agent(&host, b"p", 1).unwrap();
    assert!(!record["stdout_tail"].as_str().unwrap().contains("SECRET"), "{record}");
    assert_eq!(record["stdout_tail"], "visible\n");
}

#[test]
fn d11_escaped_processes_are_killed_before_import() {
    let dir = scratch("d11-escape");
    let (job, work, _) = prepared(&dir);
    let late = [&work[..], b"/late.txt"].concat();
    // Double fork, new session, cwd "/", no file open in the scratch folder: invisible to lsof.
    let script = format!(
        "/usr/bin/perl -e 'use POSIX; exit if fork; POSIX::setsid(); exit if fork; chdir \"/\"; open STDOUT, \">/dev/null\"; open STDERR, \">/dev/null\"; sleep 2; open F, \">\", \"{}\"; print F \"late\"; close F'",
        String::from_utf8_lossy(&late)
    );
    let host = TestHost::new(Value::Null, &[], &[script]);
    job.run_agent(&host, b"p", 1).unwrap();
    std::thread::sleep(Duration::from_secs(4));
    assert!(!p(&late).exists(), "a process of the agent's sandbox outlived the pass and changed the scratch folder");
}

#[test]
fn d11_case_variant_and_folded_keys_are_refused() {
    let upstream = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = upstream.local_addr().unwrap().port();
    let proxy = ModelProxy::start(json!("pinned"), port, false).unwrap();
    let post = |path: &str, body: &str| format!("POST {path} HTTP/1.1\r\nContent-Length: {}\r\n\r\n{body}", body.len()).into_bytes();
    for (path, body) in [
        ("/api/chat", "{\"model\": \"pinned\", \"Model\": \"other\"}"),
        ("/api/chat", "{\"MODEL\": \"other\", \"name\": \"pinned\"}"),
        ("/api/chat", "{\"model\": \"pinned\", \"Think\": true}"),
        ("/api/chat", "{\"model\": \"pinned\", \"thin\\u212a\": true}"),
        ("/v1/chat/completions", "{\"model\": \"pinned\", \"Reasoning_Effort\": \"high\"}"),
        ("/v1/responses", "{\"model\": \"pinned\", \"rea\\u017foning\": {\"effort\": \"high\"}}"),
        ("/v1/responses", "{\"model\": \"pinned\", \"reasoning\": {\"Effort\": \"high\"}}"),
        ("/api/show", "{\"name\": \"pinned\", \"Model\": \"other\"}"),
    ] {
        let (response, received) = exchange(&proxy, &upstream, &post(path, body));
        assert!(response.ends_with(b"{\"error\": \"earendel_proxy_ambiguous_field\"}"), "{body}: {}", String::from_utf8_lossy(&response));
        assert!(received.is_empty(), "{body} reached Ollama");
    }
    // Exact duplicates mean the same to Python and Go (the last one): still pinned.
    let (response, _) = exchange(&proxy, &upstream, &post("/api/chat", "{\"model\": \"other\", \"model\": \"pinned\"}"));
    assert!(response.starts_with(b"HTTP/1.1 200"));
    proxy.close();
}

#[test]
fn d11_hard_linked_files_are_never_imported() {
    let dir = scratch("d11-hardlink");
    let (job, work, _) = prepared(&dir);
    let secret = [&dir[..], b"/secret.txt"].concat();
    std::fs::write(p(&secret), "TOP SECRET HOST FILE").unwrap();
    std::fs::hard_link(p(&secret), p(&[&work[..], b"/linked.txt"].concat())).unwrap();
    let (found, _) = job.collect_sources().unwrap();
    assert!(found.iter().all(|(_, text)| !text.contains("SECRET")), "a hard-linked host file was imported");
}

/// The agent's policy names a folder outside ASCII as itself (SBPL has no \u escape).
#[test]
fn the_agents_policy_names_a_folder_with_an_accent_as_itself() {
    let dir = std::env::temp_dir().join(format!("earendel-agents-caffè-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let quoted = quote(dir.as_os_str().as_encoded_bytes()).unwrap();
    assert!(quoted.contains("caffè") && !quoted.contains("\\u"), "{quoted}");
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn open_level_leftovers_external_actor_describes_the_project_checks() {
    let agent = job(b"/unused");
    for (runtime, expected) in [("rust", "cargo test"), ("python", "requirements.txt"), ("node", "npm test")] {
        let mut host = TestHost::new(Value::Null, &[], &[]);
        host.contract = json!({"runtime":runtime, "request":"Make a program."});
        let prompt = agent.task(&host).unwrap();
        assert!(prompt.contains(expected) && !prompt.contains("offline mirror") && !prompt.contains("no npm packages"), "{runtime}: {prompt}");
        for level in ["protected", "ask", "strict"] {
            host.level = level.into();
            let rules = match runtime { "rust" => RUST_RULES.replace("{support_note}", ""), "node" => NODE_RULES.into(), _ => PYTHON_RULES.into() };
            let prompt = agent.task(&host).unwrap();
            assert!(prompt.contains(&rules) && prompt.contains("no package installation"), "{runtime} {level}: {prompt}");
        }
    }
}

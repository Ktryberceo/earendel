//! The engine's address is one setting (earendel-address): `earendel-engine serve` binds the first
//! free port from `EARENDEL_ENGINE_PORT` (default 11434) upward, records the port it bound in the
//! support folder and gives it to the processes it starts. A Mac where Ollama already listens on
//! 11434 starts Earendel on the next port instead of failing.
//!
//! The real binary runs with a stand-in router; the first port is a test port held by this
//! test, never 11434, and the support folder is a scratch one: nothing live is touched.

mod common;

use common::scratch;
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

/// A router that records the engine's port it was given in its environment, then serves.
const ROUTER: &str = r#"
import http.server, os, sys, pathlib
d = pathlib.Path(os.environ["FAKE_DIR"])
port = int(sys.argv[sys.argv.index("--port") + 1])
(d / "router-env-port").write_text(os.environ.get("EARENDEL_ENGINE_PORT", ""))
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        body = b'{"data":[]}' if self.path.startswith("/models") else b'{"status":"ok"}'
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
"#;

fn python() -> String {
    for c in [std::env::var("EARENDEL_PYTHON").unwrap_or_default(), "/opt/homebrew/bin/python3".into(), "/usr/local/bin/python3".into(), "/usr/bin/python3".into()] {
        if !c.is_empty() && Command::new(&c).arg("-c").arg("pass").output().map(|o| o.status.success()).unwrap_or(false) {
            return c;
        }
    }
    panic!("python3 needed for the stand-in llama-server");
}

/// The tests that pick ports run one at a time, so a run found free stays free.
static PORTS: std::sync::Mutex<()> = std::sync::Mutex::new(());

/// Pick two unused test ports below the macOS ephemeral range. Outgoing connections made while
/// the stand-in starts cannot acquire the second one as their source port. Use the same wildcard
/// socket check as the server: a successful loopback bind alone does not establish availability.
fn free_pair() -> u16 {
    loop {
        let seed = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();
        let p = 16_384 + seed % 16_384;
        if earendel_address::bind_from(p, 1).is_ok() && earendel_address::bind_from(p + 1, 1).is_ok() {
            return p;
        }
    }
}

struct Engine {
    dir: PathBuf,
    child: Child,
}

impl Drop for Engine {
    fn drop(&mut self) {
        unsafe { libc::kill(self.child.id() as i32, libc::SIGTERM) };
        let t = Instant::now();
        while !matches!(self.child.try_wait(), Ok(Some(_))) && t.elapsed() < Duration::from_secs(20) {
            std::thread::sleep(Duration::from_millis(100));
        }
        let _ = self.child.kill();
        let _ = self.child.wait();
        let _ = std::fs::remove_dir_all(&self.dir);
    }
}

fn start(name: &str, first: u16, support: Option<&Path>) -> Engine {
    let dir = scratch(name);
    let support = support.map(Path::to_path_buf).unwrap_or_else(|| dir.join("support"));
    std::fs::create_dir_all(&support).unwrap();
    std::fs::write(support.join("model-engine.json"), r#"{"allow_pull": false}"#).unwrap();
    let router = dir.join("llama-server");
    std::fs::write(&router, format!("#!{}\n{ROUTER}", python())).unwrap();
    Command::new("/bin/chmod").arg("755").arg(&router).status().unwrap();
    // The router's port: an ephemeral one, never one the engine may take for its API.
    let router_port = loop {
        let p = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();
        if p != first && p != first + 1 {
            break p;
        }
    };
    let child = Command::new(env!("CARGO_BIN_EXE_earendel-engine"))
        .arg("serve")
        .env("EARENDEL_SUPPORT_DIR", &support)
        .env("EARENDEL_LLAMA_SERVER", &router)
        .env("EARENDEL_ENGINE_PORT", first.to_string())
        .env("EARENDEL_ENGINE_ROUTER_PORT", router_port.to_string())
        .env("EARENDEL_ENGINE_VERIFY", "0")
        .env("EARENDEL_VOICE_DIR", dir.join("no-voice"))
        .env("FAKE_DIR", &dir)
        .env_remove("EARENDEL_ENGINE_FOLLOW")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(std::fs::File::create(dir.join("engine.log")).unwrap())
        .spawn()
        .unwrap();
    Engine { dir, child }
}

fn log(e: &Engine) -> String {
    std::fs::read_to_string(e.dir.join("engine.log")).unwrap_or_default()
}

/// The port recorded in `support`, once written.
fn recorded(e: &Engine, support: &Path) -> u16 {
    let t = Instant::now();
    loop {
        if let Some(p) = earendel_address::recorded_in(support) {
            return p;
        }
        assert!(t.elapsed() < Duration::from_secs(30), "no port recorded in {}\n{}", support.display(), log(e));
        std::thread::sleep(Duration::from_millis(100));
    }
}

fn answers_as_engine(port: u16) -> bool {
    earendel_engine::http::call(port, "GET", "/api/version", None, Some(Duration::from_secs(3)))
        .and_then(|r| r.read_all())
        .map(|b| String::from_utf8_lossy(&b).contains("\"engine\""))
        .unwrap_or(false)
}

fn router_env_port(e: &Engine) -> String {
    let t = Instant::now();
    loop {
        if let Ok(s) = std::fs::read_to_string(e.dir.join("router-env-port")) {
            return s;
        }
        assert!(t.elapsed() < Duration::from_secs(30), "the router never started\n{}", log(e));
        std::thread::sleep(Duration::from_millis(100));
    }
}

#[test]
fn with_the_first_port_taken_the_engine_binds_the_next_records_it_and_gives_it_to_its_processes() {
    let _one = PORTS.lock().unwrap_or_else(|e| e.into_inner());
    let first = free_pair();
    // Another program (Ollama) on the first port.
    let ollama = TcpListener::bind(("127.0.0.1", first)).unwrap();
    let support = scratch("port-taken-support");
    let e = start("port-taken", first, Some(&support));
    let bound = recorded(&e, &support);
    assert_eq!(bound, first + 1, "{}", log(&e));
    assert!(answers_as_engine(bound), "{}", log(&e));
    assert_eq!(router_env_port(&e), bound.to_string());
    // The caller's helper, given the same support folder, finds it.
    assert_eq!(earendel_address::resolve(None, &support), bound);
    assert!(log(&e).contains(&format!("serving Ollama's API on 127.0.0.1:{bound}")), "{}", log(&e));
    drop(ollama);
    drop(e);
    let _ = std::fs::remove_dir_all(&support);
}

#[test]
fn with_the_first_port_free_the_engine_binds_it_and_records_it() {
    let _one = PORTS.lock().unwrap_or_else(|e| e.into_inner());
    let first = free_pair();
    let support = scratch("port-free-support");
    let e = start("port-free", first, Some(&support));
    assert_eq!(recorded(&e, &support), first, "{}", log(&e));
    assert!(answers_as_engine(first), "{}", log(&e));
    drop(e);
    let _ = std::fs::remove_dir_all(&support);
}

#[test]
fn a_second_engine_on_the_same_mac_does_not_start_beside_the_first() {
    let _one = PORTS.lock().unwrap_or_else(|e| e.into_inner());
    let first = free_pair();
    let support = scratch("port-twice-support");
    let a = start("port-twice-a", first, Some(&support));
    assert_eq!(recorded(&a, &support), first, "{}", log(&a));
    let mut b = start("port-twice-b", first, Some(&support));
    let t = Instant::now();
    let code = loop {
        if let Ok(Some(s)) = b.child.try_wait() {
            break s.code();
        }
        assert!(t.elapsed() < Duration::from_secs(30), "the second engine kept running\n{}", log(&b));
        std::thread::sleep(Duration::from_millis(100));
    };
    assert_eq!(code, Some(2), "{}", log(&b));
    assert!(log(&b).contains(&format!("earendel-engine already serves on 127.0.0.1:{first}")), "{}", log(&b));
    assert_eq!(earendel_address::recorded_in(&support), Some(first));
    drop(a);
    let _ = std::fs::remove_dir_all(&support);
}

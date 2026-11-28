//! Quit really quits (release notes 0.3.1): once the app is gone (Quit, a crash, Force Quit) or the
//! engine is told to stop, `earendel-engine serve`, its `llama-server` router and the router's model
//! servers are all gone within about 10 seconds.
//!
//! The real `earendel-engine` binary runs with a stand-in router that ignores SIGTERM and starts a
//! model server that ignores it too (the worst case: a router busy loading or answering). The app it
//! follows is a copy of `/bin/sleep` with a name of its own, so the Mac's own Earendel never counts.
//! Free ports, a scratch support folder, downloads off: no model, no network.

mod common;

use common::scratch;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

const ROUTER: &str = r#"
import http.server, os, signal, subprocess, sys, pathlib
signal.signal(signal.SIGTERM, signal.SIG_IGN)
d = pathlib.Path(os.environ["FAKE_DIR"])
port = int(sys.argv[sys.argv.index("--port") + 1])
model = subprocess.Popen([sys.executable, "-c", "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(600)"])
(d / "router.pid").write_text(str(os.getpid()))
(d / "model.pid").write_text(str(model.pid))
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        body = b'{"data":[]}' if self.path.startswith("/models") else b'{"status":"ok"}'
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
"#;

/// Quit must leave nothing behind within this (the release notes say «about 10 seconds»).
const LIMIT: Duration = Duration::from_secs(10);

fn python() -> String {
    for c in [std::env::var("EARENDEL_PYTHON").unwrap_or_default(), "/opt/homebrew/bin/python3".into(), "/usr/local/bin/python3".into(), "/usr/bin/python3".into()] {
        if !c.is_empty() && Command::new(&c).arg("-c").arg("pass").output().map(|o| o.status.success()).unwrap_or(false) {
            return c;
        }
    }
    panic!("python3 needed for the stand-in llama-server");
}

fn free_port() -> u16 {
    std::net::TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port()
}

fn alive(pid: i32) -> bool {
    // A zombie still answers kill(0): only a process that is not ours counts, so reap ours first.
    unsafe { libc::kill(pid, 0) == 0 }
}

fn pid_in(path: &Path, within: Duration) -> i32 {
    let t = Instant::now();
    loop {
        if let Some(pid) = std::fs::read_to_string(path).ok().and_then(|s| s.trim().parse().ok()) {
            return pid;
        }
        assert!(t.elapsed() < within, "{} not written", path.display());
        std::thread::sleep(Duration::from_millis(100));
    }
}

struct Run {
    dir: PathBuf,
    engine: Child,
    router: i32,
    model: i32,
}

impl Drop for Run {
    fn drop(&mut self) {
        // Only what this test started, by pid.
        for pid in [self.model, self.router] {
            if pid > 1 {
                unsafe { libc::kill(pid, libc::SIGKILL) };
            }
        }
        let _ = self.engine.kill();
        let _ = self.engine.wait();
        let _ = std::fs::remove_dir_all(&self.dir);
    }
}

/// The engine serving with the stand-in router, following `app` when given.
fn start(name: &str, app: Option<&str>) -> Run {
    let dir = scratch(name);
    let support = dir.join("support");
    std::fs::create_dir_all(&support).unwrap();
    std::fs::write(support.join("model-engine.json"), r#"{"allow_pull": false}"#).unwrap();
    let router = dir.join("llama-server");
    std::fs::write(&router, format!("#!{}\n{ROUTER}", python())).unwrap();
    Command::new("/bin/chmod").arg("755").arg(&router).status().unwrap();
    let port = free_port();
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_earendel-engine"));
    cmd.arg("serve")
        .env("EARENDEL_SUPPORT_DIR", &support)
        .env("EARENDEL_LLAMA_SERVER", &router)
        .env("EARENDEL_ENGINE_PORT", port.to_string())
        .env("EARENDEL_ENGINE_ROUTER_PORT", free_port().to_string())
        .env("EARENDEL_ENGINE_VERIFY", "0")
        .env("EARENDEL_VOICE_DIR", dir.join("no-voice"))
        .env("FAKE_DIR", &dir)
        .env_remove("EARENDEL_ENGINE_FOLLOW")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(std::fs::File::create(dir.join("engine.log")).unwrap());
    if let Some(app) = app {
        cmd.env("EARENDEL_ENGINE_FOLLOW", app);
    }
    let engine = cmd.spawn().unwrap();
    let mut run = Run { dir: dir.clone(), engine, router: 0, model: 0 };
    run.router = pid_in(&dir.join("router.pid"), Duration::from_secs(30));
    run.model = pid_in(&dir.join("model.pid"), Duration::from_secs(30));
    // Serving: the API answers.
    let t = Instant::now();
    while std::net::TcpStream::connect(("127.0.0.1", port)).is_err() {
        assert!(t.elapsed() < Duration::from_secs(30), "the engine never served");
        std::thread::sleep(Duration::from_millis(100));
    }
    run
}

/// How long until the engine, the router and the model server are all gone (None: not within `LIMIT`
/// plus a margin to tell how far over it was).
fn all_gone(run: &mut Run) -> Option<Duration> {
    let t = Instant::now();
    while t.elapsed() < LIMIT + Duration::from_secs(30) {
        let engine_gone = matches!(run.engine.try_wait(), Ok(Some(_)));
        if engine_gone && !alive(run.router) && !alive(run.model) {
            // Gone: their pids may be reused, so the test's cleanup must not signal them.
            (run.router, run.model) = (0, 0);
            return Some(t.elapsed());
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    None
}

fn log(run: &Run) -> String {
    std::fs::read_to_string(run.dir.join("engine.log")).unwrap_or_default()
}

#[test]
fn the_app_gone_stops_the_engine_the_router_and_its_model_servers_within_ten_seconds() {
    // The app: a process named like nothing else on this Mac.
    let name = format!("earq{}", std::process::id() % 100_000_000);
    let dir = scratch("quit-app");
    let app_path = dir.join(&name);
    std::fs::copy("/bin/sleep", &app_path).unwrap();
    let mut app = Command::new(&app_path).arg("600").spawn().unwrap();
    let mut run = start("quit-follow", Some(&name));
    // Force Quit (or a crash): no goodbye from the app.
    app.kill().unwrap();
    app.wait().unwrap();
    let took = all_gone(&mut run);
    let _ = std::fs::remove_dir_all(&dir);
    eprintln!("after the app went, all gone in {took:?}");
    assert!(took.is_some_and(|d| d <= LIMIT), "after the app went: {took:?}\n{}", log(&run));
}

#[test]
fn sigterm_stops_the_engine_the_router_and_its_model_servers_within_ten_seconds() {
    let mut run = start("quit-term", None);
    unsafe { libc::kill(run.engine.id() as i32, libc::SIGTERM) };
    let took = all_gone(&mut run);
    eprintln!("after SIGTERM, all gone in {took:?}");
    assert!(took.is_some_and(|d| d <= LIMIT), "after SIGTERM: {took:?}\n{}", log(&run));
}

/// An engine killed outright (SIGKILL under memory pressure, a panic that aborts) cannot stop its
/// router: the router must notice by itself, its model servers with it (coordinator, 2026-11-29).
#[test]
fn a_killed_engine_leaves_no_router_or_model_server_within_ten_seconds() {
    let mut run = start("quit-kill", None);
    unsafe { libc::kill(run.engine.id() as i32, libc::SIGKILL) };
    let took = all_gone(&mut run);
    eprintln!("after SIGKILL of the engine, all gone in {took:?}");
    assert!(took.is_some_and(|d| d <= LIMIT), "after SIGKILL: {took:?}\n{}", log(&run));
}

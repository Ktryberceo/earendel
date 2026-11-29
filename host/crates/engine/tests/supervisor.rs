//! The supervisor of `llama-server`: start, readiness by `/health`, restart after a crash,
//! clean shutdown (TERM, then KILL), and an orphan from a killed engine is not left running.
//! The child is a small Python stand-in for llama-server (tests never load a model).

mod common;

use common::scratch;
use earendel_engine::supervisor::{record_pid, ProcessSpec, State, Supervisor};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

const FAKE: &str = r#"
import http.server, json, os, signal, sys, time, pathlib
d = pathlib.Path(os.environ["FAKE_DIR"])
port = int(sys.argv[sys.argv.index("--port") + 1])
n = len(list(d.glob("argv-*.json")))
(d / f"argv-{n}.json").write_text(json.dumps(sys.argv[1:]))
mode = os.environ.get("FAKE_MODE", "")
if mode == "ignore_term":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
if mode == "grandchild":
    # llama-server's router starts one llama-server per model: a child of its own that outlives it
    # unless someone stops it too.
    import subprocess
    g = subprocess.Popen(["/bin/sleep", "300"])
    (d / f"grandchild-{n}.pid").write_text(str(g.pid))
if mode == "crash_once" and n == 0:
    time.sleep(0.6)
    sys.exit(3)
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        code = 503 if mode == "unhealthy" else 200
        body = b'{"status":"ok"}'
        self.send_response(code); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
server = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
if mode == "crash_after_ready":
    # Healthy for 0.6 s, then a crash: every run.
    import threading
    threading.Thread(target=server.serve_forever, daemon=True).start()
    time.sleep(0.6)
    os._exit(3)
server.serve_forever()
"#;

fn python() -> String {
    for c in [std::env::var("EARENDEL_PYTHON").unwrap_or_default(), "/opt/homebrew/bin/python3".into(), "/usr/local/bin/python3".into(), "python3".into()] {
        if !c.is_empty() && std::process::Command::new(&c).arg("-c").arg("pass").output().map(|o| o.status.success()).unwrap_or(false) {
            return c;
        }
    }
    panic!("python3 needed for the fake llama-server");
}

fn free_port() -> u16 {
    std::net::TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port()
}

fn fake(dir: &Path) -> PathBuf {
    let script = dir.join("fake_llama_server.py");
    std::fs::write(&script, FAKE).unwrap();
    script
}

fn spec(dir: &Path, mode: &str) -> ProcessSpec {
    let script = fake(dir);
    let mut s = ProcessSpec::new(PathBuf::from(python()), free_port(), dir.join("llama-server.log"), dir.join("llama-server.pid"));
    s.args = vec!["-I".into(), script.display().to_string(), "--port".into(), s.port.to_string(), "--models-preset".into(), "x.ini".into()];
    s.env = vec![("FAKE_DIR".into(), dir.display().to_string()), ("FAKE_MODE".into(), mode.into())];
    s.ready_timeout = Duration::from_secs(20);
    s.health_interval = Duration::from_millis(200);
    s.backoff = vec![Duration::from_millis(100)];
    s.stop_timeout = Duration::from_secs(2);
    s
}

fn alive(pid: u32) -> bool {
    unsafe { libc::kill(pid as i32, 0) == 0 }
}

fn wait_until(limit: Duration, mut f: impl FnMut() -> bool) -> bool {
    let t = Instant::now();
    while t.elapsed() < limit {
        if f() {
            return true;
        }
        std::thread::sleep(Duration::from_millis(50));
    }
    false
}

#[test]
fn starts_becomes_ready_and_stops_cleanly() {
    let dir = scratch("sup-ready");
    let s = spec(&dir, "");
    let pidfile = s.pidfile.clone();
    let sup = Supervisor::start(s);
    assert!(sup.wait_ready(Duration::from_secs(20)), "{:?}", sup.status());
    let st = sup.status();
    assert_eq!(st.state, State::Ready);
    let pid = st.pid.unwrap();
    assert!(alive(pid));
    assert_eq!(std::fs::read_to_string(&pidfile).unwrap().lines().next(), Some(pid.to_string().as_str()));
    let argv: Vec<String> = serde_json::from_str(&std::fs::read_to_string(dir.join("argv-0.json")).unwrap()).unwrap();
    assert!(argv.contains(&"--models-preset".to_string()));
    sup.stop();
    assert!(wait_until(Duration::from_secs(5), || !alive(pid)), "child still running after stop");
    assert!(!pidfile.exists());
}

#[test]
fn restarts_after_a_crash() {
    let dir = scratch("sup-crash");
    let sup = Supervisor::start(spec(&dir, "crash_once"));
    assert!(wait_until(Duration::from_secs(20), || sup.status().restarts >= 1 && sup.status().state == State::Ready), "{:?}", sup.status());
    let st = sup.status();
    assert!(st.last_exit.as_deref().unwrap_or("").contains('3'), "{:?}", st.last_exit);
    sup.stop();
}

/// Audit 2026-11-29 (#12): the wait before a restart grew with every crash of the engine's life and
/// never went back, so a router that crashed once a day waited the longest wait each time. A child
/// that ran healthy for `stable_after` starts the waits from the first again.
#[test]
fn the_wait_before_a_restart_starts_over_after_a_healthy_period() {
    let starts = |dir: &Path| std::fs::read_dir(dir).unwrap().flatten().filter(|f| f.file_name().to_string_lossy().starts_with("argv-")).count();
    let run = |name: &str, stable_after: Duration| {
        let dir = scratch(name);
        let mut s = spec(&dir, "crash_after_ready");
        s.backoff = vec![Duration::from_millis(100), Duration::from_secs(4)];
        s.stable_after = stable_after;
        let sup = Supervisor::start(s);
        std::thread::sleep(Duration::from_millis(3500));
        sup.stop();
        starts(&dir)
    };
    // Healthy 0.6 s each time, longer than the 0.3 s asked: always the first wait (about 0.8 s a run).
    let reset = run("sup-backoff-reset", Duration::from_millis(300));
    assert!(reset >= 3, "the waits start over after a healthy run: {reset} starts in 3.5 s");
    // Never healthy for long enough: the second crash waits 4 s.
    let grown = run("sup-backoff-grows", Duration::from_secs(60));
    assert_eq!(grown, 2, "without a healthy period the waits grow as before");
}

#[test]
fn a_child_ignoring_term_is_killed() {
    let dir = scratch("sup-term");
    let sup = Supervisor::start(spec(&dir, "ignore_term"));
    assert!(sup.wait_ready(Duration::from_secs(20)));
    let pid = sup.status().pid.unwrap();
    let t = Instant::now();
    sup.stop();
    assert!(wait_until(Duration::from_secs(5), || !alive(pid)));
    assert!(t.elapsed() < Duration::from_secs(5));
}

/// 2026-11-26 (seen twice): after the app quit, `earendel-engine serve` stopped its router and a
/// model's `llama-server` stayed alive with its memory. The router's own children go with it.
#[test]
fn the_router_s_own_children_stop_with_it() {
    let dir = scratch("sup-grandchild");
    let sup = Supervisor::start(spec(&dir, "grandchild"));
    assert!(sup.wait_ready(Duration::from_secs(20)), "{:?}", sup.status());
    assert!(wait_until(Duration::from_secs(5), || dir.join("grandchild-0.pid").exists()));
    let model: u32 = std::fs::read_to_string(dir.join("grandchild-0.pid")).unwrap().trim().parse().unwrap();
    assert!(alive(model));
    sup.stop();
    let gone = wait_until(Duration::from_secs(5), || !alive(model));
    if !gone {
        unsafe { libc::kill(model as i32, libc::SIGKILL) };
    }
    assert!(gone, "a model's llama-server outlived the engine's stop");
}

/// A previous engine was killed (no clean stop): its router's model servers are stopped with it at
/// the next start, not left holding memory.
#[test]
fn an_orphan_router_s_children_are_stopped_with_it() {
    let dir = scratch("sup-orphan-group");
    let s = spec(&dir, "");
    let odir = dir.join("orphan");
    std::fs::create_dir_all(&odir).unwrap();
    // Started the way the supervisor starts its router: in a process group of its own.
    let mut orphan = {
        use std::os::unix::process::CommandExt;
        std::process::Command::new(&s.program)
            .args(["-I", &dir.join("fake_llama_server.py").display().to_string(), "--port", &free_port().to_string()])
            .env("FAKE_DIR", &odir)
            .env("FAKE_MODE", "grandchild")
            .process_group(0)
            .spawn()
            .unwrap()
    };
    assert!(wait_until(Duration::from_secs(5), || odir.join("grandchild-0.pid").exists()));
    let model: u32 = std::fs::read_to_string(odir.join("grandchild-0.pid")).unwrap().trim().parse().unwrap();
    record_pid(&s.pidfile, orphan.id()).unwrap();
    let sup = Supervisor::start(s);
    assert!(sup.wait_ready(Duration::from_secs(20)));
    assert!(wait_until(Duration::from_secs(5), || orphan.try_wait().unwrap().is_some()), "orphan still running");
    let gone = wait_until(Duration::from_secs(5), || !alive(model));
    if !gone {
        unsafe { libc::kill(model as i32, libc::SIGKILL) };
    }
    sup.stop();
    assert!(gone, "the orphan's model server was left running");
}

#[test]
fn an_unhealthy_child_is_replaced() {
    let dir = scratch("sup-unhealthy");
    let mut s = spec(&dir, "unhealthy");
    s.ready_timeout = Duration::from_secs(2);
    let sup = Supervisor::start(s);
    assert!(wait_until(Duration::from_secs(20), || sup.status().restarts >= 1), "{:?}", sup.status());
    assert_ne!(sup.status().state, State::Ready);
    sup.stop();
}

#[test]
fn an_orphan_from_a_previous_engine_is_stopped_first() {
    let dir = scratch("sup-orphan");
    let s = spec(&dir, "");
    // A previous engine was killed and left its llama-server running, recorded in the pidfile.
    let mut orphan = std::process::Command::new(&s.program)
        .args(["-I", &dir.join("fake_llama_server.py").display().to_string(), "--port", &free_port().to_string()])
        .env("FAKE_DIR", dir.join("orphan"))
        .spawn()
        .unwrap();
    std::fs::create_dir_all(dir.join("orphan")).unwrap();
    std::thread::sleep(Duration::from_millis(300));
    record_pid(&s.pidfile, orphan.id()).unwrap();
    let sup = Supervisor::start(s);
    assert!(sup.wait_ready(Duration::from_secs(20)));
    assert!(wait_until(Duration::from_secs(5), || orphan.try_wait().unwrap().is_some()), "orphan still running");
    sup.stop();
}

#[test]
fn an_unrelated_process_in_a_stale_pidfile_is_left_alone() {
    let dir = scratch("sup-stale");
    let s = spec(&dir, "");
    let mut other = std::process::Command::new("/bin/sleep").arg("30").spawn().unwrap();
    // The pid was reused: the recorded start time is another process's.
    std::fs::write(&s.pidfile, format!("{}\nThu Jan  1 00:00:00 2026\n", other.id())).unwrap();
    let sup = Supervisor::start(s);
    assert!(sup.wait_ready(Duration::from_secs(20)));
    assert!(other.try_wait().unwrap().is_none(), "the supervisor killed a process that was not its own");
    sup.stop();
    other.kill().unwrap();
    other.wait().unwrap();
}

#[test]
fn a_start_keeps_the_previous_runs_log_and_a_crash_restart_does_not_rotate() {
    let dir = scratch("sup-keep");
    let s = spec(&dir, "crash_once");
    let log = s.log.clone();
    std::fs::write(&log, "previous run: image tokens 1024\n").unwrap();
    let sup = Supervisor::start(s);
    assert!(wait_until(Duration::from_secs(20), || sup.status().restarts >= 1 && sup.status().state == State::Ready), "{:?}", sup.status());
    sup.stop();
    let previous = dir.join("llama-server.log.1");
    assert_eq!(std::fs::read_to_string(&previous).unwrap(), "previous run: image tokens 1024\n");
    // The crash and its restart stay in this run's log, next to each other.
    assert!(std::fs::read_to_string(&log).unwrap().contains("restarting"));
    assert!(!dir.join("llama-server.log.2").exists());
}

#[test]
fn a_link_in_place_of_the_log_is_never_written_through() {
    let dir = scratch("sup-link");
    let outside = dir.join("outside.txt");
    std::fs::write(&outside, "not the engine's").unwrap();
    let s = spec(&dir, "");
    std::os::unix::fs::symlink(&outside, &s.log).unwrap();
    let log = s.log.clone();
    let sup = Supervisor::start(s);
    assert!(sup.wait_ready(Duration::from_secs(20)), "{:?}", sup.status());
    sup.stop();
    assert_eq!(std::fs::read_to_string(&outside).unwrap(), "not the engine's");
    assert!(std::fs::symlink_metadata(&log).unwrap().file_type().is_file(), "a fresh log replaced the link");
}

/// 2026-11-26: the engine logged «stopping» after the app quit and stayed, with llama-server, while
/// it joined the API's threads (one inside a model load). The models stop first, and the stop
/// returns within its limit whatever the API's threads do.
#[test]
fn the_engine_s_stop_ends_the_models_first_and_never_waits_past_its_limit() {
    use std::sync::{Arc, Mutex};
    let order = Arc::new(Mutex::new(Vec::new()));
    let (o1, o2) = (order.clone(), order.clone());
    let t = Instant::now();
    let done = earendel_engine::supervisor::shut_down(
        move || o1.lock().unwrap().push("models"),
        move || {
            o2.lock().unwrap().push("api");
            std::thread::sleep(Duration::from_secs(30));
        },
        Duration::from_secs(1),
    );
    assert!(!done, "a stuck API thread is reported");
    assert!(t.elapsed() < Duration::from_secs(3), "{:?}", t.elapsed());
    assert_eq!(order.lock().unwrap().first().copied(), Some("models"));
    assert!(earendel_engine::supervisor::shut_down(|| {}, || {}, Duration::from_secs(5)));
}

#[test]
fn a_models_stop_that_hangs_is_bounded_too() {
    // 2026-11-28: the stop waited on the models without a limit, then on the API's threads.
    let t = Instant::now();
    let done = earendel_engine::supervisor::shut_down(|| std::thread::sleep(Duration::from_secs(30)), || {}, Duration::from_secs(1));
    assert!(!done);
    assert!(t.elapsed() < Duration::from_secs(3), "{:?}", t.elapsed());
}

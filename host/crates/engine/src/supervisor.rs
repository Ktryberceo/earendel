//! Keeps one `llama-server` (the router) running: start, readiness by `GET /health`, restart
//! with backoff after a crash or a failed health check, and a clean shutdown (TERM, then KILL
//! after `stop_timeout`). The child's pid is kept in a pidfile; a child left behind by an
//! engine that was killed is stopped before a new one starts, but only when its pid and start
//! time both match the pidfile, so an unrelated process that reused the pid is never touched.

use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

#[derive(Debug, Clone)]
pub struct ProcessSpec {
    pub program: PathBuf,
    pub args: Vec<String>,
    pub env: Vec<(String, String)>,
    /// The port the child serves `/health` on; also passed as `--port` by the caller.
    pub port: u16,
    pub log: PathBuf,
    pub pidfile: PathBuf,
    pub ready_timeout: Duration,
    pub health_interval: Duration,
    /// Consecutive failed health checks that count as a hung child.
    pub health_failures: u32,
    /// Waits between restarts; the last one repeats.
    pub backoff: Vec<Duration>,
    /// A child that ran healthy this long before it stopped restarts after the first wait again: a
    /// crash days later is not waited for as the tenth crash in a row (audit 2026-11-29, #12).
    pub stable_after: Duration,
    pub stop_timeout: Duration,
}

impl ProcessSpec {
    pub fn new(program: PathBuf, port: u16, log: PathBuf, pidfile: PathBuf) -> ProcessSpec {
        ProcessSpec {
            program,
            args: vec![],
            env: vec![],
            port,
            log,
            pidfile,
            ready_timeout: Duration::from_secs(60),
            health_interval: Duration::from_secs(5),
            health_failures: 3,
            backoff: [1, 2, 5, 10, 30].iter().map(|s| Duration::from_secs(*s)).collect(),
            stable_after: Duration::from_secs(300),
            stop_timeout: Duration::from_secs(15),
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum State {
    Starting,
    Ready,
    Restarting,
    Stopped,
}

#[derive(Debug, Clone)]
pub struct Status {
    pub state: State,
    pub pid: Option<u32>,
    pub restarts: u32,
    pub last_exit: Option<String>,
}

struct Shared {
    status: Mutex<Status>,
    changed: Condvar,
    stop: AtomicBool,
}

pub struct Supervisor {
    shared: Arc<Shared>,
    thread: Option<JoinHandle<()>>,
}

fn healthy(port: u16) -> bool {
    match crate::http::call(port, "GET", "/health", None, Some(Duration::from_secs(3))) {
        Ok(r) => r.status == 200,
        Err(_) => false,
    }
}

fn alive(pid: i32) -> bool {
    unsafe { libc::kill(pid, 0) == 0 }
}

/// The process's start time as `ps` prints it: with the pid it identifies one process, even
/// after the pid is reused.
fn start_time(pid: i32) -> Option<String> {
    let out = Command::new("/bin/ps").args(["-p", &pid.to_string(), "-o", "lstart="]).output().ok()?;
    let s = String::from_utf8_lossy(&out.stdout).trim().to_string();
    (!s.is_empty()).then_some(s)
}

/// Writes the pidfile: the pid and its start time.
pub fn record_pid(pidfile: &std::path::Path, pid: u32) -> std::io::Result<()> {
    if let Some(dir) = pidfile.parent() {
        std::fs::create_dir_all(dir)?;
    }
    let started = start_time(pid as i32).unwrap_or_default();
    std::fs::write(pidfile, format!("{pid}\n{started}\n"))
}

/// Stops a child recorded by a previous engine, if it is still that process (same pid and
/// start time).
fn stop_orphan(spec: &ProcessSpec) {
    let Ok(text) = std::fs::read_to_string(&spec.pidfile) else { return };
    let _ = std::fs::remove_file(&spec.pidfile);
    let mut lines = text.lines();
    let Some(pid) = lines.next().and_then(|s| s.trim().parse::<i32>().ok()) else { return };
    let recorded = lines.next().unwrap_or("").trim().to_string();
    if pid <= 1 || recorded.is_empty() || !alive(pid) || start_time(pid).as_deref() != Some(recorded.as_str()) {
        return;
    }
    // Its model servers go with it when it leads its own group (routers started since 2026-11-26);
    // an older router is signalled alone.
    let group = unsafe { libc::getpgid(pid) } == pid;
    signal(pid, group, libc::SIGTERM);
    let t = Instant::now();
    while alive(pid) && t.elapsed() < spec.stop_timeout {
        std::thread::sleep(Duration::from_millis(50));
    }
    signal(pid, group, libc::SIGKILL);
}

/// `sig` to `pid`, or to its whole process group when `group` (the router leads one: the
/// `llama-server` it starts per model are in it).
fn signal(pid: i32, group: bool, sig: i32) {
    unsafe { libc::kill(if group { -pid } else { pid }, sig) };
}

fn spawn(spec: &ProcessSpec) -> std::io::Result<Child> {
    if let Some(dir) = spec.log.parent() {
        std::fs::create_dir_all(dir)?;
    }
    let log = earendel_host::log_rotation::open_append(&spec.log)?;
    let mut cmd = Command::new(&spec.program);
    cmd.args(&spec.args).stdin(Stdio::null()).stdout(log.try_clone()?).stderr(log);
    // A group of its own: the router's per-model `llama-server` children are stopped with it
    // (2026-11-26: a model's llama-server outlived the engine after the app quit).
    std::os::unix::process::CommandExt::process_group(&mut cmd, 0);
    for (k, v) in &spec.env {
        cmd.env(k, v);
    }
    let child = cmd.spawn()?;
    record_pid(&spec.pidfile, child.id())?;
    Ok(child)
}

fn terminate(child: &mut Child, timeout: Duration) {
    // TERM to the router's whole group (its model servers too), KILL to what is left after `timeout`.
    let pid = child.id() as i32;
    signal(pid, true, libc::SIGTERM);
    let t = Instant::now();
    let mut gone = false;
    while t.elapsed() < timeout {
        if !gone {
            gone = matches!(child.try_wait(), Ok(Some(_)));
        }
        if gone && unsafe { libc::kill(-pid, 0) } != 0 {
            return;
        }
        std::thread::sleep(Duration::from_millis(50));
    }
    signal(pid, true, libc::SIGKILL);
    if !gone {
        let _ = child.kill();
        let _ = child.wait();
    }
}

impl Shared {
    fn set(&self, f: impl FnOnce(&mut Status)) {
        let mut s = self.status.lock().unwrap();
        f(&mut s);
        self.changed.notify_all();
    }

    fn stopping(&self) -> bool {
        self.stop.load(Ordering::SeqCst)
    }

    /// Sleeps up to `d`, waking early on stop.
    fn pause(&self, d: Duration) {
        let t = Instant::now();
        while !self.stopping() && t.elapsed() < d {
            std::thread::sleep(Duration::from_millis(20).min(d));
        }
    }
}

fn run(spec: ProcessSpec, shared: Arc<Shared>) {
    stop_orphan(&spec);
    // Starts so far (0: the first one), and the index of the next wait in `backoff`.
    let mut attempt = 0usize;
    let mut step = 0usize;
    while !shared.stopping() {
        shared.set(|s| s.state = if attempt == 0 { State::Starting } else { State::Restarting });
        let mut child = match spawn(&spec) {
            Ok(c) => c,
            Err(e) => {
                shared.set(|s| s.last_exit = Some(format!("could not start {}: {e}", spec.program.display())));
                shared.pause(spec.backoff[step.min(spec.backoff.len() - 1)]);
                attempt += 1;
                step += 1;
                shared.set(|s| s.restarts += 1);
                continue;
            }
        };
        shared.set(|s| s.pid = Some(child.id()));
        // Ready, or the reason it is not.
        let started = Instant::now();
        let mut exit: Option<String> = None;
        let mut ready = false;
        while !shared.stopping() && started.elapsed() < spec.ready_timeout {
            if let Ok(Some(st)) = child.try_wait() {
                exit = Some(format!("exited during start: {st}"));
                break;
            }
            if healthy(spec.port) {
                ready = true;
                break;
            }
            shared.pause(Duration::from_millis(100));
        }
        let mut ready_since = None;
        if ready {
            ready_since = Some(Instant::now());
            shared.set(|s| s.state = State::Ready);
            let mut failures = 0;
            let mut last_check = Instant::now();
            while !shared.stopping() {
                if let Ok(Some(st)) = child.try_wait() {
                    exit = Some(format!("exited: {st}"));
                    break;
                }
                if last_check.elapsed() >= spec.health_interval {
                    last_check = Instant::now();
                    failures = if healthy(spec.port) { 0 } else { failures + 1 };
                    if failures >= spec.health_failures {
                        exit = Some(format!("no answer to /health {failures} times"));
                        break;
                    }
                }
                shared.pause(Duration::from_millis(100));
            }
        } else if exit.is_none() && !shared.stopping() {
            exit = Some(format!("not ready after {:?}", spec.ready_timeout));
        }
        if shared.stopping() {
            terminate(&mut child, spec.stop_timeout);
            break;
        }
        // Crashed, hung or never ready: make sure it is gone, then start again.
        terminate(&mut child, spec.stop_timeout);
        let _ = std::fs::remove_file(&spec.pidfile);
        let reason = exit.unwrap_or_else(|| "stopped".into());
        let _ = earendel_host::log_rotation::open_append(&spec.log).and_then(|mut f| {
            use std::io::Write;
            writeln!(f, "[earendel-engine] llama-server {reason}; restarting")
        });
        shared.set(|s| {
            s.state = State::Restarting;
            s.pid = None;
            s.last_exit = Some(reason);
            s.restarts += 1;
        });
        if ready_since.is_some_and(|t| t.elapsed() >= spec.stable_after) {
            step = 0;
        }
        shared.pause(spec.backoff[step.min(spec.backoff.len() - 1)]);
        attempt += 1;
        step += 1;
    }
    let _ = std::fs::remove_file(&spec.pidfile);
    shared.set(|s| {
        s.state = State::Stopped;
        s.pid = None;
    });
}

impl Supervisor {
    pub fn start(spec: ProcessSpec) -> Supervisor {
        // Once per engine start, not per crash restart: a crash stays next to what led to it.
        earendel_host::log_rotation::rotate(&spec.log, earendel_host::log_rotation::KEEP, earendel_host::log_rotation::BUDGET);
        let shared = Arc::new(Shared {
            status: Mutex::new(Status { state: State::Starting, pid: None, restarts: 0, last_exit: None }),
            changed: Condvar::new(),
            stop: AtomicBool::new(false),
        });
        let s = shared.clone();
        let thread = std::thread::Builder::new().name("llama-server supervisor".into()).spawn(move || run(spec, s)).expect("supervisor thread");
        Supervisor { shared, thread: Some(thread) }
    }

    pub fn status(&self) -> Status {
        self.shared.status.lock().unwrap().clone()
    }

    pub fn wait_ready(&self, timeout: Duration) -> bool {
        let deadline = Instant::now() + timeout;
        let mut s = self.shared.status.lock().unwrap();
        loop {
            if s.state == State::Ready {
                return true;
            }
            let now = Instant::now();
            if now >= deadline || s.state == State::Stopped {
                return false;
            }
            s = self.shared.changed.wait_timeout(s, deadline - now).unwrap().0;
        }
    }

    /// TERM, then KILL after the spec's `stop_timeout`; returns when the child is gone.
    pub fn stop(mut self) {
        self.shutdown();
    }

    fn shutdown(&mut self) {
        self.shared.stop.store(true, Ordering::SeqCst);
        if let Some(t) = self.thread.take() {
            let _ = t.join();
        }
    }
}

impl Drop for Supervisor {
    fn drop(&mut self) {
        self.shutdown();
    }
}

/// The engine's stop, bounded: `models` first (llama-server and its model servers: nothing they run
/// is wanted once the app is gone, and a request waiting on them ends when they go), then `api`
/// (the facade's threads, which may be inside a model load or a download). True when both ended
/// within `limit`; false when either still runs, and the caller exits anyway (2026-11-26: after the
/// app quit, the engine logged «stopping» and stayed, with its llama-server, behind a joined thread).
/// `models` is bounded too (2026-11-28: a stop that waited on it and then on `api` kept the engine and
/// its models 25-35 s after Quit, so a person checking found them still running).
pub fn shut_down(models: impl FnOnce() + Send + 'static, api: impl FnOnce() + Send + 'static, limit: Duration) -> bool {
    let t = Instant::now();
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        models();
        let _ = tx.send(());
    });
    if rx.recv_timeout(limit).is_err() {
        return false;
    }
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        api();
        let _ = tx.send(());
    });
    rx.recv_timeout(limit.saturating_sub(t.elapsed())).is_ok()
}

//! A job's background command, for real in the workspace sandbox: a `command_runner` twin runs a
//! shell line on its own thread while the workspace stays usable, its output arrives in parts,
//! one shell command may run beside it and reach its leased ports, other runs are refused until
//! it ends, and its cancel event stops it.

use earendel_sandbox::exec::{Event, Live};
use earendel_sandbox::runs::Input;
use earendel_sandbox::workspace::{HostConfig, Workspace};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

struct Temp(PathBuf);

impl Drop for Temp {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn project() -> (Temp, Workspace) {
    // Not the clock alone: tests starting in the same microsecond shared one folder (recipe_runs.rs).
    static NEXT: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
    let next = NEXT.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
    let id = format!("{:x}-{}-{next}", std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos(), std::process::id());
    let root = std::env::temp_dir().join(format!("earendel-background-{id}"));
    std::fs::create_dir_all(&root).unwrap();
    std::fs::write(root.join("main.py"), "print('ok')\n").unwrap();
    let root = root.canonicalize().unwrap();
    let python = ["/opt/homebrew/bin/python3", "/usr/bin/python3"].iter().find(|p| Path::new(p).exists()).expect("python3").to_string();
    let workspace = Workspace::new(&root, &HostConfig { python, support_dir: None }).expect("workspace");
    (Temp(root), workspace)
}

fn wait_for(live: &Arc<Mutex<Live>>, text: &str, limit: Duration) -> bool {
    let started = Instant::now();
    while started.elapsed() < limit {
        if live.lock().unwrap().since(0).0.contains(text) {
            return true;
        }
        std::thread::sleep(Duration::from_millis(50));
    }
    false
}

#[test]
fn a_background_run_streams_output_blocks_a_second_run_and_stops_on_cancel() {
    let (_temp, mut workspace) = project();
    let live = Arc::new(Mutex::new(Live::default()));
    let cancel = Event::new();
    let mut runner = workspace.command_runner(live.clone());
    let stop = cancel.clone();
    let thread = std::thread::spawn(move || runner.run_shell(Some("echo started; sleep 30; echo never"), Some(&stop), 60.0, &Input::None).unwrap());

    assert!(wait_for(&live, "started", Duration::from_secs(20)), "no output while running: {:?}", live.lock().unwrap().since(0));
    let (first, next, missed) = live.lock().unwrap().since(0);
    assert_eq!((first.as_str(), missed), ("started\n", 0));
    assert_eq!(live.lock().unwrap().since(next).0, "", "only what is new");

    // The workspace stays usable for files and one shell command beside it, and refuses a check
    // while this one lasts.
    assert_eq!(workspace.read_file("main.py").unwrap(), "print('ok')\n");
    let beside = workspace.run_shell(Some("echo second"), None, 10.0, &Input::None).unwrap();
    assert!(beside.ok && beside.stdout == "second\n", "{beside:?}");
    let check = workspace.run("python_check", "main.py", None, 10.0).unwrap();
    assert_eq!(check.reason.as_deref(), Some("workspace_busy"), "{check:?}");
    assert!(wait_for(&live, "started", Duration::from_secs(1)), "the background run survived the command beside it");

    let asked = Instant::now();
    cancel.set();
    let report = thread.join().unwrap();
    assert!(report.cancelled && !report.ok, "{report:?}");
    assert!(asked.elapsed() < Duration::from_secs(10), "stopped in {:?}", asked.elapsed());
    assert!(!live.lock().unwrap().since(0).0.contains("never"));

    let after = workspace.run_shell(Some("echo again"), None, 10.0, &Input::None).unwrap();
    assert!(after.ok && after.stdout == "again\n", "{after:?}");
}

#[test]
fn live_output_keeps_a_tail_and_counts_what_it_dropped() {
    let mut live = Live::default();
    live.push(b"abc");
    assert_eq!(live.since(1), ("bc".to_string(), 3, 0));
    live.push(&vec![b'x'; Live::KEEP]);
    let (text, next, missed) = live.since(0);
    assert_eq!((text.len(), next, missed), (Live::KEEP, Live::KEEP + 3, 3));
    assert_eq!(live.since(next + 10), (String::new(), next, 0));
}

#[test]
fn a_server_in_the_background_is_reachable_from_a_command_beside_it() {
    let (_temp, mut workspace) = project();
    std::fs::write(
        workspace.root().join("serve.py"),
        "import http.server, os\nport = int(os.environ['EARENDEL_TEST_PORTS'].split(',')[0])\n\
         class H(http.server.BaseHTTPRequestHandler):\n    def do_GET(self):\n        self.send_response(200); self.end_headers(); self.wfile.write(b'pong')\n\
         server = http.server.HTTPServer(('127.0.0.1', port), H)\nprint('listening', port, flush=True)\nserver.serve_forever()\n",
    )
    .unwrap();
    let live = Arc::new(Mutex::new(Live::default()));
    let cancel = Event::new();
    let mut runner = workspace.command_runner(live.clone());
    let stop = cancel.clone();
    let thread = std::thread::spawn(move || runner.run_shell(Some("python3 serve.py"), Some(&stop), 60.0, &Input::None).unwrap());
    assert!(wait_for(&live, "listening", Duration::from_secs(20)), "server did not start: {:?}", live.lock().unwrap().since(0));
    let ports = workspace.state().background_ports().expect("the background run's ports");
    assert_eq!(ports.len(), 3, "{ports:?}");

    // A command beside it reaches the server on its leased port, twice: its own end must not
    // sweep the server.
    let fetch = format!("python3 -c \"import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:{}/').read().decode())\"", ports[0]);
    for _ in 0..2 {
        let beside = workspace.run_shell(Some(&fetch), None, 20.0, &Input::None).unwrap();
        assert!(beside.ok && beside.stdout == "pong\n", "{beside:?}");
    }
    // Only one command beside it, and no check: those still wait for it.
    assert_eq!(workspace.run("python_check", "serve.py", None, 10.0).unwrap().reason.as_deref(), Some("workspace_busy"));
    let mut second = workspace.command_runner(Arc::new(Mutex::new(Live::default())));
    assert_eq!(second.run_shell(Some("echo two"), None, 10.0, &Input::None).unwrap().reason.as_deref(), Some("workspace_busy"));

    cancel.set();
    let report = thread.join().unwrap();
    assert!(report.cancelled, "{report:?}");
    assert_eq!(workspace.state().background_ports(), None);
    let after = workspace.run_shell(Some(&fetch), None, 20.0, &Input::None).unwrap();
    assert!(!after.ok, "the port is no longer reachable once the server's run ended: {after:?}");
    assert!(workspace.run_shell(Some("echo again"), None, 10.0, &Input::None).unwrap().ok);
}

#[test]
fn the_command_beside_stops_before_the_background_run_gives_its_ports_back() {
    let (_temp, mut workspace) = project();
    let live = Arc::new(Mutex::new(Live::default()));
    let cancel = Event::new();
    let mut runner = workspace.command_runner(live.clone());
    let stop = cancel.clone();
    let background = std::thread::spawn(move || runner.run_shell(Some("echo up; sleep 30"), Some(&stop), 60.0, &Input::None).unwrap());
    assert!(wait_for(&live, "up", Duration::from_secs(20)));
    let ender = cancel.clone();
    let later = std::thread::spawn(move || {
        std::thread::sleep(Duration::from_secs(1));
        ender.set();
    });
    // Its grant to the background run's ports must not outlive their lease.
    let asked = Instant::now();
    let beside = workspace.run_shell(Some("sleep 20; echo late"), None, 30.0, &Input::None).unwrap();
    // Its own caller did not cancel it: a failure with the reason, not a cancel.
    assert!(!beside.ok && !beside.stdout.contains("late") && beside.reason.as_deref() == Some("background_ended"), "{beside:?}");
    assert!(asked.elapsed() < Duration::from_secs(12), "stopped in {:?}", asked.elapsed());
    later.join().unwrap();
    assert!(background.join().unwrap().cancelled);
    assert!(workspace.run_shell(Some("echo free"), None, 10.0, &Input::None).unwrap().ok);
}

/// Live 2026-11-03 (somma-web): the background shell line ended while `sleep 3` ran beside it, the
/// stop it gives that command came back as `cancelled` and the job ended as if Stop was pressed.
/// That stop is the command's failure, with its reason; only the caller's own cancel is a cancel.
#[test]
fn a_command_stopped_because_the_background_run_ended_is_not_a_cancel() {
    let (_temp, mut workspace) = project();
    let live = Arc::new(Mutex::new(Live::default()));
    let mut runner = workspace.command_runner(live.clone());
    let job_cancel = Event::new();
    let background_cancel = job_cancel.clone();
    let background = std::thread::spawn(move || runner.run_shell(Some("echo up; sleep 2"), Some(&background_cancel), 60.0, &Input::None).unwrap());
    assert!(wait_for(&live, "up", Duration::from_secs(20)));
    let beside = workspace.run_shell(Some("sleep 20; echo late"), Some(&job_cancel), 30.0, &Input::None).unwrap();
    assert!(!beside.cancelled && !beside.ok && !beside.stdout.contains("late"), "{beside:?}");
    assert_eq!(beside.reason.as_deref(), Some("background_ended"), "{beside:?}");
    assert!(!job_cancel.is_set());
    let ended = background.join().unwrap();
    assert!(ended.ok && !ended.cancelled, "{ended:?}");
}

#[test]
fn the_jobs_own_cancel_still_cancels_the_command_beside() {
    let (_temp, mut workspace) = project();
    let live = Arc::new(Mutex::new(Live::default()));
    let mut runner = workspace.command_runner(live.clone());
    let job_cancel = Event::new();
    let background_cancel = job_cancel.clone();
    let background = std::thread::spawn(move || runner.run_shell(Some("echo up; sleep 30"), Some(&background_cancel), 60.0, &Input::None).unwrap());
    assert!(wait_for(&live, "up", Duration::from_secs(20)));
    let stop = job_cancel.clone();
    let later = std::thread::spawn(move || {
        std::thread::sleep(Duration::from_secs(1));
        stop.set();
    });
    let beside = workspace.run_shell(Some("sleep 20; echo late"), Some(&job_cancel), 30.0, &Input::None).unwrap();
    assert!(beside.cancelled, "{beside:?}");
    later.join().unwrap();
    assert!(background.join().unwrap().cancelled);
}

/// Audit 2026-11-29: while a background command ran (a server, a watcher, a long build), every
/// write_file, delete_file and rollback was refused with workspace_busy, so the model had to stop
/// its server to change a file. Writes now go through while it runs, the program sees the new file
/// as any program would, and its end does not count the host's own writes as its changes: at the
/// strict level that read as `sources_changed`. A check still waits its turn.
#[test]
fn files_change_while_a_background_command_runs_and_it_sees_them() {
    for level in [earendel_sandbox::terminal::Terminal::Strict, earendel_sandbox::terminal::Terminal::Protected] {
        let (_temp, mut workspace) = project();
        workspace.set_terminal(level);
        workspace.write_file("notes.txt", "old\n").unwrap();
        let live = Arc::new(Mutex::new(Live::default()));
        let mut runner = workspace.command_runner(live.clone());
        let thread = std::thread::spawn(move || {
            runner.run_shell(Some("echo started; while [ ! -f ready.txt ]; do sleep 0.1; done; cat main.py; cat ready.txt"), None, 60.0, &Input::None).unwrap()
        });
        assert!(wait_for(&live, "started", Duration::from_secs(20)), "{level:?}");
        workspace.write_file("main.py", "print('changed')\n").unwrap();
        workspace.write_file("notes.txt", "new\n").unwrap();
        workspace.rollback_file("notes.txt").unwrap();
        workspace.delete_file("notes.txt").unwrap();
        workspace.rollback_file("notes.txt").unwrap();
        assert_eq!(workspace.read_file("notes.txt").unwrap(), "old\n", "{level:?}");
        let check = workspace.run("python_check", "main.py", None, 10.0).unwrap();
        assert_eq!(check.reason.as_deref(), Some("workspace_busy"), "a check waits its turn: {check:?}");
        workspace.write_file("ready.txt", "go\n").unwrap();
        let report = thread.join().unwrap();
        assert!(report.ok, "{level:?}: the host's writes are not the command's: {report:?}");
        assert_eq!(report.reason, None, "{level:?}: {report:?}");
        assert_eq!(report.stdout, "started\nprint('changed')\ngo\n", "{level:?}: {report:?}");
        // Afterwards the workspace is free again, and its history still undoes the writes.
        workspace.rollback_file("main.py").unwrap();
        assert_eq!(workspace.read_file("main.py").unwrap(), "print('ok')\n", "{level:?}");
    }
}

/// Audit 2026-11-29 (review): signals and process facts are allowed within a run's own sandbox in
/// the protected terminal. The command beside a background command is another run, so it cannot
/// stop the background one's processes.
#[test]
fn the_command_beside_cannot_signal_the_background_commands_processes() {
    let (_temp, mut workspace) = project();
    workspace.set_terminal(earendel_sandbox::terminal::Terminal::Protected);
    let live = Arc::new(Mutex::new(Live::default()));
    let cancel = Event::new();
    let mut runner = workspace.command_runner(live.clone());
    let stop = cancel.clone();
    let thread = std::thread::spawn(move || runner.run_shell(Some("sleep 30 & echo $! > build/bg.pid; echo started; wait"), Some(&stop), 60.0, &Input::None).unwrap());
    assert!(wait_for(&live, "started", Duration::from_secs(60)), "{:?}", live.lock().unwrap().since(0));
    let beside = workspace.run_shell(Some("kill $(cat build/bg.pid) 2>&1 | grep -c 'not permitted'; kill -0 $(cat build/bg.pid) 2>&1 | grep -c 'not permitted'"), None, 20.0, &Input::None).unwrap();
    assert_eq!(beside.stdout, "1\n1\n", "{beside:?}");
    assert!(wait_for(&live, "started", Duration::from_secs(1)));
    assert!(thread.is_finished() == false, "the background command still runs");
    cancel.set();
    let report = thread.join().unwrap();
    assert!(report.cancelled, "it ran until it was stopped: {report:?}");
}

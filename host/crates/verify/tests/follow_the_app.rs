//! Live 2026-11-30 (dist-alpha-f711d93c): after the app was quit, its `earendel-host resident hold`
//! stayed alive for hours beside a newer build, because it followed any process named «Earendel».
//! The real program, started from a bundle beside a short-lived app, ends once that app is killed,
//! whatever other app named Earendel runs on the Mac.

use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

/// A bundle `<dir>/Test.app` whose app is a copy of /bin/sleep named Earendel and whose Resources
/// hold the real `earendel-host`.
fn bundle(dir: &Path) -> (PathBuf, PathBuf) {
    let contents = dir.join("Test.app/Contents");
    std::fs::create_dir_all(contents.join("MacOS")).unwrap();
    std::fs::create_dir_all(contents.join("Resources")).unwrap();
    let app = contents.join("MacOS/Earendel");
    std::fs::copy("/bin/sleep", &app).unwrap();
    let host = contents.join("Resources/earendel-host");
    let built = env!("CARGO_BIN_EXE_earendel-host");
    if std::fs::hard_link(built, &host).is_err() {
        std::fs::copy(built, &host).unwrap();
    }
    (app, host)
}

fn alive(child: &mut Child) -> bool {
    matches!(child.try_wait(), Ok(None))
}

#[test]
fn the_resident_monitor_ends_when_its_own_app_is_killed() {
    let dir = PathBuf::from(env!("CARGO_TARGET_TMPDIR")).join(format!("follow-the-app-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    let (app, host) = bundle(&dir);
    let home = dir.join("home");
    std::fs::create_dir_all(&home).unwrap();
    // Another app named Earendel, from another bundle, runs all along (the newer build of the live case).
    let other_dir = dir.join("other");
    let (other_app, _) = bundle(&other_dir);
    let mut other = Command::new(&other_app).arg("600").spawn().unwrap();
    let mut parent = Command::new(&app).arg("600").spawn().unwrap();
    let mut monitor = Command::new(&host)
        .args(["resident", "hold"])
        .env("HOME", &home)
        // No engine answers here: the monitor's exit softens nothing.
        .env("OLLAMA_URL", "http://127.0.0.1:9")
        .stdin(Stdio::null())
        .spawn()
        .unwrap();
    std::thread::sleep(Duration::from_secs(12));
    let held = alive(&mut monitor);
    parent.kill().unwrap();
    let _ = parent.wait();
    let deadline = Instant::now() + Duration::from_secs(30);
    while alive(&mut monitor) && Instant::now() < deadline {
        std::thread::sleep(Duration::from_millis(250));
    }
    let ended = !alive(&mut monitor);
    if !ended {
        let _ = monitor.kill();
    }
    let _ = monitor.wait();
    let _ = other.kill();
    let _ = other.wait();
    let _ = std::fs::remove_dir_all(&dir);
    assert!(held, "the monitor runs while its app runs");
    assert!(ended, "the monitor ends once its own app is gone, though another app named Earendel runs");
}

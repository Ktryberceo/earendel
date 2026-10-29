//! Test isolation, one test per guard of this crate (STATE "Open problems"): under
//! `EARENDEL_TEST_ISOLATION=1` every place that resolves the founder's real
//! `~/Library/Application Support/Earendel` refuses it before touching anything, and the same
//! place accepts a scratch path. Nothing here reads or writes the real folder: every refusal
//! happens before the first file operation (a guard that failed would at most create a folder
//! that already exists).
//!
//! The guards that only run inside the developer runtime's environment
//! (`developer_runtime::projects_base`, `task_loop::runtime_env`'s Desktop copy) use the same
//! `io::test_isolation() && io::in_real_support/in_real_desktop` checks proven here and in
//! `pycompat::isolation`.

use earendel_data::pyjson::Val;
use earendel_host::resident_model::io;
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, MutexGuard};

/// The tests change process environment (`HOME`, `EARENDEL_*`): one at a time.
static ENV: Mutex<()> = Mutex::new(());

fn isolated() -> MutexGuard<'static, ()> {
    let guard = ENV.lock().unwrap_or_else(|p| p.into_inner());
    std::env::set_var("EARENDEL_TEST_ISOLATION", "1");
    std::env::remove_var("EARENDEL_BRIDGE_ALLOW_HOME");
    guard
}

fn account_home() -> PathBuf {
    pycompat::isolation::account_home().expect("account home")
}

fn real() -> PathBuf {
    account_home().join("Library/Application Support/Earendel")
}

fn scratch(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("earendel-isolation-{name}-{}", io::uuid4_hex()));
    std::fs::create_dir_all(&dir).unwrap();
    dir.canonicalize().unwrap()
}

/// `f()` panicked (a resolver that cannot fail stops the test instead of touching the folder).
fn panics<T>(f: impl FnOnce() -> T) -> bool {
    std::panic::catch_unwind(std::panic::AssertUnwindSafe(f)).is_err()
}

/// Run `f` with `name` set to `value`, then restore it.
fn with_env<T>(name: &str, value: &Path, f: impl FnOnce() -> T) -> T {
    let saved = std::env::var_os(name);
    std::env::set_var(name, value);
    let out = std::panic::catch_unwind(std::panic::AssertUnwindSafe(f));
    match saved {
        Some(v) => std::env::set_var(name, v),
        None => std::env::remove_var(name),
    }
    out.unwrap_or_else(|e| std::panic::resume_unwind(e))
}

#[test]
fn rea_adapter_tool_root() {
    let _env = isolated();
    let job = json!("job-1");
    let home = scratch("rea");
    assert!(panics(|| earendel_host::rea_adapter::ReaAdapter::new(&job, None, Some(account_home().to_string_lossy().into_owned()))));
    assert!(panics(|| earendel_host::rea_adapter::ReaAdapter::new(&job, Some(real().join("Tools/rea").to_string_lossy().into_owned()), None)));
    assert!(earendel_host::rea_adapter::ReaAdapter::new(&job, None, Some(home.to_string_lossy().into_owned())).is_ok());
}

#[test]
fn runtime_diagnostics_store() {
    use earendel_host::runtime_diagnostics::{Store, AGE, MAX_BYTES};
    let _env = isolated();
    let max = || Val::Int((MAX_BYTES as i64).into());
    let refused = Store::new(Some(real().join("RuntimeDiagnostics")), max(), AGE).locked();
    assert!(refused.as_ref().is_err_and(|e| e.is("PermissionError")), "the real store was not refused");
    let dir = scratch("diagnostics").join("RuntimeDiagnostics");
    assert!(Store::new(Some(dir.clone()), max(), AGE).locked().is_ok());
    assert!(dir.join("store.lock").is_file());
}

#[test]
fn chat_command_sandboxes_root() {
    let _env = isolated();
    assert!(panics(|| with_env("EARENDEL_CHAT_SANDBOX_DIR", &real().join("ChatSandboxes"), earendel_host::chat_commands::sandboxes_root)));
    let dir = scratch("sandboxes");
    let root = with_env("EARENDEL_CHAT_SANDBOX_DIR", &dir, earendel_host::chat_commands::sandboxes_root);
    assert_eq!(Path::new(&root), dir.as_path());
}

#[test]
fn task_loop_projects_dir() {
    let _env = isolated();
    assert!(panics(|| with_env("EARENDEL_PROJECTS_DIR", &real().join("Projects"), earendel_host::task_loop::services::projects_dir)));
    let dir = scratch("projects");
    assert_eq!(with_env("EARENDEL_PROJECTS_DIR", &dir, earendel_host::task_loop::services::projects_dir), dir);
}

#[test]
fn project_sessions_base_and_access_key() {
    use earendel_host::developer_sessions::ProjectSessions;
    let _env = isolated();
    let config = || earendel_sandbox::HostConfig { python: "/usr/bin/python3".into(), support_dir: None };
    let dir = scratch("sessions");
    let runner = PathBuf::from("earendel-migrate");
    assert!(panics(|| ProjectSessions::new(&real().join("Projects"), &dir.join("access"), config(), runner.clone())));
    assert!(panics(|| ProjectSessions::new(&dir.join("projects"), &real().join("native-project-access"), config(), runner.clone())));
    let _ = ProjectSessions::new(&dir.join("projects"), &dir.join("access"), config(), runner);
}

#[test]
fn resident_model_support_dir() {
    use earendel_host::resident_model::{Config, Native, Resident};
    let _env = isolated();
    let over = io::Overrides::none();
    let cfg = || Config::from_env().unwrap();
    let refused = with_env("HOME", &account_home(), || Resident { cfg: cfg(), sys: &Native, over: &over }.support_dir().map(|_| ()));
    assert!(refused.is_err_and(|e| e.is("PermissionError")));
    let home = scratch("resident");
    let made = with_env("HOME", &home, || Resident { cfg: cfg(), sys: &Native, over: &over }.support_dir()).unwrap();
    assert_eq!(made, home.join("Library/Application Support/Earendel"));
    assert!(made.is_dir());
}

#[test]
fn developer_projects_import_destination() {
    let _env = isolated();
    let source = scratch("import-source");
    std::fs::write(source.join("main.py"), "print(1)\n").unwrap();
    let call = |destination: &Path| {
        let p = json!({"selected_root": {"path": source.to_string_lossy()}, "destination": {"path": destination.to_string_lossy()}});
        earendel_host::developer_projects::bridge("import_project", &p, &json!({}))
    };
    let refused = call(&real().join("Projects/imported"));
    assert!(refused.as_ref().is_err_and(|m| m.contains("Operation not permitted")), "{refused:?}");
    let destination = scratch("import-destination").join("imported");
    let accepted = call(&destination).expect("a scratch destination passes the guard");
    assert!(accepted.get("result").is_some() || accepted.get("raise").is_some(), "{accepted}");
}

struct DoneRunner;

impl earendel_host::mcp::Runner for DoneRunner {
    fn run(&self, _request: &str, _language: &str, _project: &Path, _model: &str, _progress: earendel_host::mcp::Progress) -> earendel_host::mcp::JobOutcome {
        Ok(json!({"ok": true}))
    }
}

#[test]
fn mcp_build_root() {
    use earendel_host::mcp::{Builds, Server};
    let _env = isolated();
    let start = json!({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "start_build", "arguments": {"request": "uno", "language": "python", "name": "Somma"}}});
    let real_root = real().join("Projects/mcp");
    let server = Server::new(Builds::new(Arc::new(DoneRunner), Some(&real_root.to_string_lossy()), Some("m")));
    let reply = server.handle(&start).unwrap_or(Value::Null);
    assert!(reply.to_string().contains("PermissionError"), "{reply}");
    let root = scratch("mcp");
    let server = Server::new(Builds::new(Arc::new(DoneRunner), Some(&root.to_string_lossy()), Some("m")));
    let reply = server.handle(&start).unwrap_or(Value::Null);
    assert_eq!(reply["result"]["isError"], json!(false), "{reply}");
    server.builds.join();
}

/// The io-level checks every guard above uses: the real folders (also through a case change,
/// `..` or the real Desktop) are refused, a scratch HOME's folders are not.
#[test]
fn io_checks() {
    let _env = isolated();
    assert!(io::test_isolation());
    for path in [real(), real().join("Projects/../Verification"), PathBuf::from(real().to_string_lossy().to_uppercase())] {
        assert!(io::in_real_support(&path) && io::guard_path(&path).is_err(), "{}", path.display());
    }
    assert!(io::in_real_desktop(&account_home().join("Desktop/app.zip")));
    let home = scratch("io-home");
    assert!(!io::in_real_support(&home.join("Library/Application Support/Earendel")));
    assert!(!io::in_real_desktop(&home.join("Desktop")));
    assert!(io::guard_path(&home.join("Library/Application Support/Earendel")).is_ok());
}

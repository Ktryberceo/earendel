//! The Rust workspace with the Rust store and the real `earendel-migrate` runner in the real
//! macOS sandbox. Ports of the `tests/test_developer_data_workspace.py` tests that instrument
//! `Workspace._execute` or patch `developer_data._publish` (they cannot run through the parity
//! proxy unchanged), plus the adapter's own contract.
//!
//! The runner is copied into the workspace's `build/` for most of these tests (`process-exec` is
//! allowed there anyway); `s4_runner_beside_the_host_runs_the_real_stage` puts it outside the
//! workspace, where only the stage profile's exact runner allowance lets it run (S4 note in
//! `workspace_store.rs`).

use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use earendel_sandbox::exec::{Event, Request, Sandbox};
use earendel_sandbox::fsops::Root;
use earendel_sandbox::policy::{self, Host};
use earendel_sandbox::staging::{self as ws, DataStore as _, StageOutcome};
use earendel_sandbox::workspace::Error;
use earendel_sandbox::{HostConfig, Workspace, WorkspaceError};
use serde_json::{json, Value};

use super::*;

const MIGRATION_SQL: &str = "CREATE TABLE contacts_new(id INTEGER PRIMARY KEY,name TEXT NOT NULL,
email TEXT NOT NULL,canonical_email TEXT NOT NULL);
INSERT INTO contacts_new SELECT id,name,email,lower(trim(email)) FROM contacts;
DROP TABLE contacts;
ALTER TABLE contacts_new RENAME TO contacts;
CREATE UNIQUE INDEX contacts_canonical_email ON contacts(canonical_email);
";
const SLOW_SQL: &str = "UPDATE contacts SET name='changed';
WITH RECURSIVE count(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM count WHERE x<100000000)
SELECT sum(x) FROM count;";
const ROWS: [(i64, &str, &str); 3] = [(1, " Ada ", "ADA@example.invalid"), (3, "Zoë", " zoe@example.invalid "), (9, "Zero", "zero@example.invalid")];

fn sandbox_available() -> bool {
    Path::new("/usr/bin/sandbox-exec").exists()
}

fn python() -> String {
    ["/opt/homebrew/bin/python3", "/usr/bin/python3"].iter().find(|p| Path::new(p).exists()).expect("python3").to_string()
}

/// Unit tests share private fault-injection hooks, so Cargo's integration-only
/// CARGO_BIN_EXE variable is unavailable. Use the nearest Cargo profile that
/// owns this test executable, including when a failed test is retried directly.
fn built_runner() -> PathBuf {
    let exe = std::env::current_exe().expect("test binary");
    let profile = exe.ancestors().skip(1).find(|dir| dir.join(".cargo-lock").is_file())
        .unwrap_or_else(|| panic!("no Cargo profile owns {}", exe.display()));
    let runner = profile.join(RUNNER_NAME);
    assert!(runner.is_file(), "{} missing: run cargo test -p earendel-data to build the package binaries", runner.display());
    runner
}

/// `private.mkdir(mode=0o700)`
fn private_dir(path: &Path) {
    use std::os::unix::fs::DirBuilderExt;
    std::fs::DirBuilder::new().recursive(true).mode(0o700).create(path).unwrap();
}

fn sha(path: &Path) -> String {
    crate::hash(&std::fs::read(path).unwrap())
}

struct Fixture {
    _forks: std::sync::RwLockWriteGuard<'static, ()>, // see `tests::FORKS`
    base: PathBuf,
    ws: Option<Workspace>,
    store: Arc<Mutex<Option<WorkspaceStore>>>,
    original: PathBuf,
    original_sha: String,
    info: Value,
    runner: PathBuf,
}

impl Fixture {
    fn new() -> Fixture {
        Fixture::build(false)
    }

    /// `beside_host`: the runner in `<base>/Earendel.app/Contents/Resources`, as the app ships it.
    fn build(beside_host: bool) -> Fixture {
        let forks = crate::tests::FORKS.write().unwrap_or_else(|e| e.into_inner());
        let base = std::env::temp_dir().join(format!("earendel-data-sandbox-{}", crate::fsx::uuid4_hex()));
        std::fs::create_dir_all(&base).unwrap();
        let base = base.canonicalize().unwrap();
        let mut workspace = Workspace::new(&base.join("project"), &HostConfig { python: python(), support_dir: None }).expect("workspace");
        let runner = if beside_host { base.join("Earendel.app/Contents/Resources") } else { workspace.root().join("build") }.join(RUNNER_NAME);
        std::fs::create_dir_all(runner.parent().unwrap()).unwrap();
        std::fs::copy(built_runner(), &runner).unwrap();
        let store: Arc<Mutex<Option<WorkspaceStore>>> = Arc::default();
        let (slot, path) = (store.clone(), runner.clone());
        workspace.set_data_store_factory(Box::new(move |root| {
            let created = WorkspaceStore::with_runner(root, path.clone())?;
            *slot.lock().unwrap() = Some(created.clone());
            Ok(Box::new(created) as Box<dyn ws::DataStore>)
        }));
        let original = base.join("closed-selected.sqlite");
        {
            let db = rusqlite::Connection::open(&original).unwrap();
            db.execute_batch("PRAGMA user_version=1; CREATE TABLE contacts(id INTEGER PRIMARY KEY,name TEXT NOT NULL,email TEXT NOT NULL)").unwrap();
            for (id, name, email) in ROWS {
                db.execute("INSERT INTO contacts VALUES(?,?,?)", rusqlite::params![id, name, email]).unwrap();
            }
        }
        let original_sha = sha(&original);
        let info = workspace.import_copied_data(&original, true, None).expect("import");
        workspace.write_file("migration.sql", MIGRATION_SQL).unwrap();
        Fixture { _forks: forks, base, ws: Some(workspace), store, original, original_sha, info, runner }
    }

    fn ws(&mut self) -> &mut Workspace {
        self.ws.as_mut().unwrap()
    }

    fn data_id(&self) -> String {
        self.info["data_id"].as_str().unwrap().to_owned()
    }

    fn current(&self) -> Value {
        let store = self.store.lock().unwrap().clone().unwrap();
        to_json(&store.store().inspect(&self.data_id()).unwrap())
    }

    fn active_path(&self) -> PathBuf {
        let store = self.store.lock().unwrap().clone().unwrap();
        let area = store.store().root().join(self.data_id());
        let receipt: Value = serde_json::from_slice(&std::fs::read(area.join("receipt.json")).unwrap()).unwrap();
        area.join(receipt["current"]["file"].as_str().unwrap())
    }

    fn stage(&mut self, cancel: Option<&Event>) -> StageOutcome {
        let data_id = self.data_id();
        let outcome = self.ws().stage_migration(&data_id, Some(1), "migration.sql", cancel, 30.0).expect("stage");
        assert!(!self.ws().running());
        outcome
    }
}

impl Drop for Fixture {
    fn drop(&mut self) {
        if !std::thread::panicking() {
            assert_eq!(sha(&self.original), self.original_sha);
        }
        drop(self.ws.take());
        let _ = std::fs::remove_dir_all(&self.base);
    }
}

fn staged(outcome: StageOutcome) -> Box<ws::Stage> {
    match outcome {
        StageOutcome::Staged(stage) => stage,
        StageOutcome::Failed(report) => panic!("stage failed: {report:?}"),
    }
}

fn failed(outcome: StageOutcome) -> Box<earendel_sandbox::runs::Report> {
    match outcome {
        StageOutcome::Failed(report) => report,
        StageOutcome::Staged(stage) => panic!("stage succeeded: {stage:?}"),
    }
}

fn assert_real_v2(path: &Path) {
    let db = rusqlite::Connection::open_with_flags(path, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY).unwrap();
    let version: i64 = db.query_row("PRAGMA user_version", [], |r| r.get(0)).unwrap();
    assert_eq!(version, 2);
    let check: String = db.query_row("PRAGMA integrity_check", [], |r| r.get(0)).unwrap();
    assert_eq!(check, "ok");
    let mut statement = db.prepare("SELECT id,name,email,canonical_email FROM contacts ORDER BY id").unwrap();
    let rows: Vec<(i64, String, String, String)> = statement.query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?))).unwrap().map(Result::unwrap).collect();
    let expected: Vec<(i64, String, String, String)> = ROWS
        .iter()
        .map(|(id, name, email)| (*id, name.to_string(), email.to_string(), email.trim().to_lowercase()))
        .collect();
    assert_eq!(rows, expected);
}

/// The process whose command line contains `needle` (the runner path is unique per test).
fn find_process(needle: &str) -> Option<i32> {
    let listing = std::process::Command::new("/bin/ps").args(["-axo", "pid=,command="]).output().ok()?;
    String::from_utf8_lossy(&listing.stdout)
        .lines()
        .filter(|line| line.contains(needle) && !line.contains("/bin/ps"))
        .find_map(|line| line.split_whitespace().next()?.parse().ok())
}

fn gone(pid: i32) -> bool {
    let process = rustix::process::Pid::from_raw(pid).unwrap();
    let single = rustix::process::test_kill_process(process);
    let group = rustix::process::test_kill_process_group(process);
    single == Err(rustix::io::Errno::SRCH) && group == Err(rustix::io::Errno::SRCH)
}

// ---------------------------------------------------------------------------------------------
// Values and capabilities

#[test]
fn values_cross_without_loss() {
    let text = r#"{"z":1,"a":[true,null,"é",123456789012345678901234567890,-5,1.5,1e300],"m":{"b":0,"a":{}}}"#;
    let value: Value = serde_json::from_str(text).unwrap();
    let val = from_json(&value);
    let Some(Val::List(items)) = val.get("a") else { panic!("a list") };
    assert!(matches!(&items[3], Val::Int(i) if i.to_string() == "123456789012345678901234567890"));
    assert!(matches!(&items[5], Val::Float(f) if *f == 1.5));
    assert_eq!(to_json(&val).to_string(), value.to_string());
    for float in [f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
        let back = from_json(&to_json(&Val::Float(float)));
        assert!(matches!(back, Val::Float(f) if f.to_bits() == float.to_bits() || (f.is_nan() && float.is_nan())));
    }
    assert_eq!(to_json(&Val::Float(2.0)), json!(2.0));
}

#[test]
fn argv_runs_the_binary_and_unknown_or_forged_capabilities_are_invalid_stage() {
    if !sandbox_available() {
        return;
    }
    let mut fixture = Fixture::new();
    let data_id = fixture.data_id();
    let private = fixture.ws().root().join(".earendel-tmp").join("argv-stage");
    private_dir(&private);
    let runner = fixture.runner.clone();
    let mut store = fixture.store.lock().unwrap().clone().unwrap();
    let migration = store.prepare_migration(&data_id, MIGRATION_SQL, &private, 1, None).unwrap();
    assert_eq!(
        store.migration_argv(&migration, "/ignored/python3"),
        vec![
            runner.to_string_lossy().into_owned(),
            migration.database.to_string_lossy().into_owned(),
            migration.sql.to_string_lossy().into_owned(),
            migration.input_sha256.clone(),
            migration.sql_sha256.clone(),
            "1".to_owned()
        ]
    );
    assert_eq!(store.view(&migration.token), Some(migration.clone()));
    let execution = json!({"ok": true, "exit_code": 0, "cancelled": false, "timed_out": false, "stdout": "{}", "stderr": ""});
    let unknown = ws::Migration { token: "0".repeat(32), ..migration.clone() };
    let forged = ws::Migration { base_version: 0, ..migration.clone() };
    for bad in [&unknown, &forged] {
        let invalid = Err(ws::DataError("invalid_stage".into()));
        assert_eq!(store.verify_stage(bad, &execution, None), invalid);
        assert_eq!(store.promote(bad, &execution, None), invalid);
        assert_eq!(store.recover_promotion(bad), invalid);
        assert_eq!(store.discard(bad), Err(ws::DataError("invalid_stage".into())));
        assert!(store.migration_argv(bad, "python").is_empty());
    }
    // The genuine capability is untouched by the refusals; a closed reason crosses unchanged.
    assert_eq!(store.verify_stage(&migration, &execution, None), Err(ws::DataError("invalid_runner_report".into())));
    assert_eq!(store.discard(&migration), Ok(()));
    assert_eq!(store.discard(&migration), Err(ws::DataError("invalid_stage".into())));
}

#[test]
fn a_set_event_is_the_cancelled_flag() {
    if !sandbox_available() {
        return;
    }
    let mut fixture = Fixture::new();
    let data_id = fixture.data_id();
    let mut store = fixture.store.lock().unwrap().clone().unwrap();
    let event = Event::new();
    event.set();
    let private = fixture.ws().root().join(".earendel-tmp").join("cancel-stage");
    private_dir(&private);
    assert_eq!(store.prepare_migration(&data_id, MIGRATION_SQL, &private, 1, Some(&event)), Err(ws::DataError("cancelled".into())));
    let original = fixture.original.clone();
    assert_eq!(store.import_selected(&original, true, Some(&event)), Err(ws::DataError("cancelled".into())));
    assert!(store.prepare_migration(&data_id, MIGRATION_SQL, &private, 1, Some(&Event::new())).is_ok());
}

// ---------------------------------------------------------------------------------------------
// The real sandboxed runner

/// test_developer_data_workspace::test_real_sandbox_v1_to_v2_retains_rows_original_previous_and_host_rollback
#[test]
fn real_sandbox_v1_to_v2_retains_rows_original_previous_and_host_rollback() {
    if !sandbox_available() {
        return;
    }
    let mut fixture = Fixture::new();
    let original_copy = fixture.active_path();
    let stage = staged(fixture.stage(None));
    assert_eq!(stage.execution.exit_code, Some(0));
    assert!(!stage.execution.cancelled && !stage.execution.timed_out);
    assert_real_v2(&stage.migration.database);
    assert_eq!(fixture.current(), fixture.info);
    assert_eq!(stage.proof["runner_sha256"], json!(crate::RUNNER_SHA256));
    let receipt = fixture.ws().promote_migration(&stage.migration.token, &stage.nonce, None).unwrap();
    assert_real_v2(&fixture.active_path());
    assert_eq!(receipt["current"]["user_version"], json!(2));
    assert_eq!(receipt["previous"], fixture.info["current"]);
    assert_eq!(sha(&original_copy), fixture.original_sha);
    let data_id = fixture.data_id();
    let restored = fixture.ws().rollback_copied_data(&data_id, None).unwrap();
    assert_eq!(restored["current"], fixture.info["current"]);
    assert_eq!(restored["previous"], receipt["current"]);
    assert_eq!(sha(&fixture.active_path()), fixture.original_sha);
}

/// S4: the app's runner lives beside `earendel-host`, outside every subpath the stage profile
/// allows; the store names it and the profile allows exactly that file, so the real stage runs
/// (before: execvp EPERM). sandbox/tests/migrate_exec.rs proves nothing else beside it runs.
#[test]
fn s4_runner_beside_the_host_runs_the_real_stage() {
    if !sandbox_available() {
        return;
    }
    let mut fixture = Fixture::build(true);
    let root = fixture.ws().root().to_path_buf();
    assert!(!fixture.runner.starts_with(&root));
    let stage = staged(fixture.stage(None));
    assert_eq!(stage.execution.exit_code, Some(0), "{:?}", stage.execution);
    assert_real_v2(&stage.migration.database);
    assert_eq!(stage.proof["runner_sha256"], json!(crate::RUNNER_SHA256));
}

/// test_developer_data_workspace::test_real_sql_failure_rolls_back_physical_candidate_and_first_retry_succeeds
#[test]
fn real_sql_failure_reports_the_safe_diagnosis_then_retry_succeeds() {
    if !sandbox_available() {
        return;
    }
    let mut fixture = Fixture::new();
    fixture.ws().write_file("migration.sql", &format!("{MIGRATION_SQL}INSERT INTO missing_table VALUES(1);")).unwrap();
    let report = failed(fixture.stage(None));
    assert_eq!(report.exit_code, Some(1));
    let stdout: Value = serde_json::from_str(&report.stdout).unwrap();
    assert_eq!(stdout, json!({"ok": false, "reason": "migration_failed", "sqlite_error": {"category": "sqlite_error", "code": 1, "name": "SQLITE_ERROR"}}));
    assert_eq!(fixture.current(), fixture.info);
    fixture.ws().write_file("migration.sql", MIGRATION_SQL).unwrap();
    let retry = staged(fixture.stage(None));
    let receipt = fixture.ws().promote_migration(&retry.migration.token, &retry.nonce, None).unwrap();
    assert_eq!(receipt["current"]["user_version"], json!(2));
}

/// test_developer_data_workspace::test_actual_migration_policy_denies_frozen_sql_write_and_canonical_read
#[test]
fn actual_migration_policy_denies_frozen_sql_write_and_canonical_read() {
    if !sandbox_available() {
        return;
    }
    let mut fixture = Fixture::new();
    let data_id = fixture.data_id();
    let private = fixture.ws().root().join(".earendel-tmp").join(format!("policy-canary-{}", crate::fsx::uuid4_hex()));
    private_dir(&private);
    let mut store = fixture.store.lock().unwrap().clone().unwrap();
    let migration = store.prepare_migration(&data_id, MIGRATION_SQL, &private, 1, None).unwrap();
    let frozen = sha(&migration.sql);
    let code = "import errno,json,sys\nresult={}\nfor label,path,mode in [('frozen_sql_write',sys.argv[1],'wb'),('canonical_read',sys.argv[2],'rb')]:\n try:\n  with open(path,mode) as stream:\n   stream.write(b'changed') if mode=='wb' else stream.read()\n except OSError as error: result[label]=error.errno in (errno.EPERM,errno.EACCES)\n else: result[label]=False\nprint(json.dumps(result,sort_keys=True))\nsys.exit(0 if all(result.values()) else 1)\n";
    let workspace = fixture.ws.as_ref().unwrap();
    let host = Host { root: workspace.root().to_string_lossy().into_owned(), tools: workspace.tools.clone(), lease_ports: vec![] };
    let policy_text = policy::migration_policy(&host, &migration.directory.to_string_lossy(), &migration.sql.to_string_lossy()).unwrap();
    let sandbox = Sandbox { root: Root::create(workspace.root()).unwrap(), host, sdk: workspace.sdk.clone(), arm64: cfg!(target_arch = "aarch64") };
    let argv = vec![workspace.tools.python.clone(), "-I".into(), "-B".into(), "-c".into(), code.into(),
                    migration.sql.to_string_lossy().into_owned(), fixture.active_path().to_string_lossy().into_owned()];
    let result = sandbox.execute(Request::new(argv, policy_text, &migration.directory, 10.0)).unwrap();
    assert!(result.ok, "{result:?}");
    assert_eq!(serde_json::from_str::<Value>(&result.stdout).unwrap(), json!({"canonical_read": true, "frozen_sql_write": true}));
    assert_eq!(sha(&migration.sql), frozen);
    assert_eq!(fixture.current(), fixture.info);
    store.discard(&migration).unwrap();
}

/// Starts `stage_migration` on a thread; returns the runner's pid once it runs.
fn stage_in_background(fixture: &mut Fixture, cancel: Event) -> (std::thread::JoinHandle<(Workspace, StageOutcome)>, Option<i32>) {
    let mut workspace = fixture.ws.take().unwrap();
    let data_id = fixture.data_id();
    let thread = std::thread::spawn(move || {
        let outcome = workspace.stage_migration(&data_id, Some(1), "migration.sql", Some(&cancel), 30.0).expect("stage");
        (workspace, outcome)
    });
    let needle = fixture.runner.to_string_lossy().into_owned();
    let started = Instant::now();
    let mut pid = None;
    while pid.is_none() && started.elapsed() < Duration::from_secs(5) && !thread.is_finished() {
        pid = find_process(&needle);
        std::thread::sleep(Duration::from_millis(5));
    }
    (thread, pid)
}

/// test_developer_data_workspace::test_stop_during_real_runner_reaps_owned_process_group_and_first_retry_succeeds
#[test]
fn stop_during_real_runner_reaps_owned_process_group_and_first_retry_succeeds() {
    if !sandbox_available() {
        return;
    }
    let mut fixture = Fixture::new();
    fixture.ws().write_file("migration.sql", SLOW_SQL).unwrap();
    let event = Event::new();
    let state = fixture.ws().state();
    let (thread, pid) = stage_in_background(&mut fixture, event.clone());
    let pid = pid.expect("the runner started");
    assert!(state.running());
    std::thread::sleep(Duration::from_millis(50));
    event.set();
    let (workspace, outcome) = thread.join().unwrap();
    fixture.ws = Some(workspace);
    let stopped = failed(outcome);
    assert!(stopped.cancelled, "{stopped:?}");
    assert!(!stopped.ok);
    assert!(gone(pid), "runner {pid} or its group survived");
    assert!(!state.running());
    assert_eq!(fixture.current(), fixture.info);
    fixture.ws().write_file("migration.sql", MIGRATION_SQL).unwrap();
    let retry = staged(fixture.stage(Some(&Event::new())));
    let receipt = fixture.ws().promote_migration(&retry.migration.token, &retry.nonce, None).unwrap();
    assert_eq!(receipt["current"]["user_version"], json!(2));
}

/// test_developer_data_workspace::test_host_import_closed_precondition_and_busy_wrappers_during_real_sql_runner
///
/// Rust differs in form: the job owns its `Workspace` (`&mut`), so no second call can enter
/// while `stage_migration` runs. What remains observable is `_running` during the real runner
/// and the busy wrappers' refusal whenever `_running` is set.
#[test]
fn host_import_closed_precondition_and_busy_wrappers_during_real_sql_runner() {
    if !sandbox_available() {
        return;
    }
    let mut fixture = Fixture::new();
    let root = fixture.store.lock().unwrap().clone().unwrap().store().root();
    let receipts = || {
        let mut found: Vec<PathBuf> = std::fs::read_dir(&root).unwrap().map(|e| e.unwrap().path().join("receipt.json")).filter(|p| p.exists()).collect();
        found.sort();
        found
    };
    let before = receipts();
    let original = fixture.original.clone();
    match fixture.ws().import_copied_data(&original, false, None) {
        Err(Error::Data(code)) => assert_eq!(code, "closed_source_required"),
        other => panic!("{other:?}"),
    }
    assert_eq!(receipts(), before);
    fixture.ws().write_file("migration.sql", SLOW_SQL).unwrap();
    let cancel = Event::new();
    let state = fixture.ws().state();
    let (thread, pid) = stage_in_background(&mut fixture, cancel.clone());
    assert!(pid.is_some(), "the runner started");
    assert!(state.running());
    cancel.set();
    let (workspace, outcome) = thread.join().unwrap();
    fixture.ws = Some(workspace);
    let stopped = failed(outcome);
    assert!(stopped.cancelled && !stopped.ok, "{stopped:?}");
    assert_eq!(fixture.current(), fixture.info);
    let data_id = fixture.data_id();
    state.set_running(true);
    assert!(matches!(fixture.ws().import_copied_data(&original, true, None), Err(Error::Workspace(WorkspaceError::WorkspaceBusy))));
    assert!(matches!(fixture.ws().rollback_copied_data(&data_id, None), Err(Error::Workspace(WorkspaceError::WorkspaceBusy))));
    state.set_running(false);
    assert_eq!(receipts(), before);
    assert!(!state.running());
}

/// test_developer_data_workspace::test_host_recovers_after_receipt_replace_without_reexecuting_or_advancing_twice
#[test]
fn host_recovers_after_receipt_replace_without_reexecuting_or_advancing_twice() {
    if !sandbox_available() {
        return;
    }
    let mut fixture = Fixture::new();
    let stage = staged(fixture.stage(None));
    let (token, nonce) = (stage.migration.token.clone(), stage.nonce.clone());
    {
        let _reset = crate::hooks::install(|h| h.publish = Some(Box::new(|| Some(crate::DataError("receipt_publication_failed")))));
        match fixture.ws().promote_migration(&token, &nonce, None) {
            Err(Error::Data(code)) => assert_eq!(code, "receipt_publication_failed"),
            other => panic!("{other:?}"),
        }
    }
    let observed = fixture.current();
    assert_eq!(observed["current"]["user_version"], json!(2));
    assert_eq!(observed["previous"], fixture.info["current"]);
    let recovered = fixture.ws().recover_migration_promotion(&token, &nonce).unwrap();
    assert_eq!(recovered, observed);
    assert_eq!(fixture.ws().promote_migration(&token, &nonce, None).unwrap(), recovered);
    assert_eq!(fixture.current()["generation"], json!(2));
}

/// test_developer_migration_jobs::test_failed_recovery_records_observed_pointer_without_claiming_durability,
/// the workspace and store part: `_publish` fails after the pointer replace (same hook as
/// above) and recovery is not reached (the Python test makes it fail too). The observed pointer
/// is what the job records as `publication_pending` (generation + 1, the stage's candidate
/// sha256: the job's own half is `job_tests::test_failed_recovery_records_observed_pointer_without_claiming_durability`);
/// `close_migration` discards the stage, and the host rollback restores the import's current.
#[test]
fn migration_jobs_failed_recovery_records_observed_pointer_without_claiming_durability() {
    if !sandbox_available() {
        return;
    }
    let mut fixture = Fixture::new();
    let stage = staged(fixture.stage(None));
    let (token, nonce) = (stage.migration.token.clone(), stage.nonce.clone());
    {
        let _reset = crate::hooks::install(|h| h.publish = Some(Box::new(|| Some(crate::DataError("receipt_publication_failed")))));
        match fixture.ws().promote_migration(&token, &nonce, None) {
            Err(Error::Data(code)) => assert_eq!(code, "receipt_publication_failed"),
            other => panic!("{other:?}"),
        }
    }
    let observed = fixture.current();
    assert_eq!(observed["current"]["user_version"], json!(2));
    assert_eq!(observed["generation"], json!(fixture.info["generation"].as_i64().unwrap() + 1));
    assert_eq!(observed["current"]["sha256"], stage.proof["candidate"]["sha256"]);
    assert_real_v2(&fixture.active_path());
    fixture.ws().discard_migration(&token, &nonce).unwrap();
    let data_id = fixture.data_id();
    let restored = fixture.ws().rollback_copied_data(&data_id, None).unwrap();
    assert_eq!(restored["current"], fixture.info["current"]);
    assert_eq!(fixture.current()["current"], fixture.info["current"]);
    assert!(!fixture.ws().running());
}

/// test_developer_data_workspace::test_cancel_before_final_promotion_keeps_current_and_first_retry_commits
#[test]
fn cancel_before_final_promotion_keeps_current_and_first_retry_commits() {
    if !sandbox_available() {
        return;
    }
    let mut fixture = Fixture::new();
    let stage = staged(fixture.stage(None));
    let event = Event::new();
    event.set();
    match fixture.ws().promote_migration(&stage.migration.token, &stage.nonce, Some(&event)) {
        Err(Error::Data(code)) => assert_eq!(code, "cancelled"),
        other => panic!("{other:?}"),
    }
    assert_eq!(fixture.current(), fixture.info);
    let receipt = fixture.ws().promote_migration(&stage.migration.token, &stage.nonce, Some(&Event::new())).unwrap();
    assert_eq!(receipt["current"]["user_version"], json!(2));
}

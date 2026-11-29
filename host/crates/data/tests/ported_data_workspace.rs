//! Ports of the `tests/test_developer_data_workspace.py` checks that had no Rust test of the Rust
//! code: the Rust `Workspace` with the Rust store and the real `earendel-migrate` runner in the
//! real macOS sandbox, through the public API only.
//!
//! The fixture is the Python `asyncSetUp`: a workspace in a fresh temporary directory, a closed
//! SQLite database at user_version 1 with the three synthetic rows, imported as copied data, and
//! `migration.sql` written as a source. The runner lives outside the workspace, beside where the
//! app keeps `earendel-host` (`<base>/Earendel.app/Contents/Resources`), so the workspace holds
//! only `migration.sql`, as in the Python tests. The Python `asyncTearDown` checks (original
//! bytes untouched, clean admission) run when the fixture is dropped and after every stage.

use std::collections::BTreeSet;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Instant;

use earendel_data::workspace_store::{to_json, RUNNER_NAME};
use earendel_data::{hash, WorkspaceStore};
use earendel_sandbox::exec::Event;
use earendel_sandbox::runs::Report;
use earendel_sandbox::staging::{self as ws, StageOutcome};
use earendel_sandbox::workspace::Error;
use earendel_sandbox::{HostConfig, Workspace, WorkspaceError};
use serde_json::{json, Value};

const RUNNER: &str = env!("CARGO_BIN_EXE_earendel-migrate");

const MIGRATION_SQL: &str = "CREATE TABLE contacts_new(id INTEGER PRIMARY KEY,name TEXT NOT NULL,
email TEXT NOT NULL,canonical_email TEXT NOT NULL);
INSERT INTO contacts_new SELECT id,name,email,lower(trim(email)) FROM contacts;
DROP TABLE contacts;
ALTER TABLE contacts_new RENAME TO contacts;
CREATE UNIQUE INDEX contacts_canonical_email ON contacts(canonical_email);
";
const ROWS: [(i64, &str, &str); 3] = [
    (1, " Ada ", "ADA@example.invalid"),
    (3, "Zoë", " zoe@example.invalid "),
    (9, "Zero", "zero@example.invalid"),
];
/// `developer_data.MAX_SECONDS`, the default `timeout` of `Workspace.stage_migration`.
const STAGE_SECONDS: f64 = 30.0;

/// One test at a time: the sandbox forks, and a child forked by another test thread holds a copy
/// of every open file description (lock files included) until it execs (`runner_binary.rs`).
static SERIAL: Mutex<()> = Mutex::new(());

/// `@unittest.skipUnless(platform.system() == 'Darwin' and Path('/usr/bin/sandbox-exec').exists())`
fn sandbox_available() -> bool {
    cfg!(target_os = "macos") && Path::new("/usr/bin/sandbox-exec").exists()
}

fn python() -> String {
    ["/opt/homebrew/bin/python3", "/usr/bin/python3"]
        .iter()
        .find(|p| Path::new(p).exists())
        .expect("python3")
        .to_string()
}

fn sha(path: &Path) -> String {
    hash(&std::fs::read(path).unwrap())
}

/// `set(directory.rglob('candidate.sqlite'))`: symbolic links are not followed, a missing
/// directory is empty.
fn candidates(directory: &Path) -> BTreeSet<PathBuf> {
    let mut found = BTreeSet::new();
    let mut pending = vec![directory.to_path_buf()];
    while let Some(current) = pending.pop() {
        let Ok(entries) = std::fs::read_dir(&current) else { continue };
        for entry in entries {
            let entry = entry.unwrap();
            let path = entry.path();
            if entry.file_name() == "candidate.sqlite" {
                found.insert(path.clone());
            }
            if path.symlink_metadata().unwrap().is_dir() {
                pending.push(path);
            }
        }
    }
    found
}

struct Fixture {
    base: PathBuf,
    ws: Option<Workspace>,
    store: Arc<Mutex<Option<WorkspaceStore>>>,
    original: PathBuf,
    original_sha: String,
    info: Value,
    _serial: std::sync::MutexGuard<'static, ()>, // last: released after the cleanup
}

impl Fixture {
    fn new() -> Fixture {
        let serial = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
        let base = std::env::temp_dir().join(format!("earendel-data-sandbox-{}", earendel_data::fsx::uuid4_hex()));
        std::fs::create_dir_all(&base).unwrap();
        let base = base.canonicalize().unwrap();
        let mut workspace = Workspace::new(&base.join("project"), &HostConfig { python: python(), support_dir: None }).expect("workspace");
        let runner = base.join("Earendel.app/Contents/Resources").join(RUNNER_NAME);
        std::fs::create_dir_all(runner.parent().unwrap()).unwrap();
        std::fs::copy(RUNNER, &runner).unwrap();
        let store: Arc<Mutex<Option<WorkspaceStore>>> = Arc::default();
        let slot = store.clone();
        workspace.set_data_store_factory(Box::new(move |root| {
            let created = WorkspaceStore::with_runner(root, runner.clone())?;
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
        Fixture { base, ws: Some(workspace), store, original, original_sha, info, _serial: serial }
    }

    fn ws(&mut self) -> &mut Workspace {
        self.ws.as_mut().unwrap()
    }

    fn root(&self) -> PathBuf {
        self.ws.as_ref().unwrap().root().to_path_buf()
    }

    fn data_id(&self) -> String {
        self.info["data_id"].as_str().unwrap().to_owned()
    }

    fn data_store(&self) -> WorkspaceStore {
        self.store.lock().unwrap().clone().expect("the workspace created its store")
    }

    /// `self.ws.data_store().inspect(self.info['data_id'])`
    fn current(&self) -> Value {
        to_json(&self.data_store().store().inspect(&self.data_id()).unwrap())
    }

    fn active_path(&self) -> PathBuf {
        let area = self.data_store().store().root().join(self.data_id());
        let receipt: Value = serde_json::from_slice(&std::fs::read(area.join("receipt.json")).unwrap()).unwrap();
        area.join(receipt["current"]["file"].as_str().unwrap())
    }

    /// `assertCleanAdmission`
    fn assert_clean_admission(&self) {
        let workspace = self.ws.as_ref().unwrap();
        let state = workspace.state();
        assert!(!workspace.running());
        assert!(!state.running());
        assert_eq!(state.api_sessions(), Vec::<String>::new());
        assert_eq!(state.lease_cancel(), None);
        let policies: Vec<PathBuf> = std::fs::read_dir(workspace.root().join(".earendel"))
            .unwrap()
            .map(|entry| entry.unwrap().path())
            .filter(|path| path.file_name().unwrap().to_string_lossy().starts_with("policy-"))
            .collect();
        assert_eq!(policies, Vec::<PathBuf>::new());
    }

    /// `await self.ws.stage_migration(self.info['data_id'], 1, **kwargs)` + `assertCleanAdmission`
    fn stage_with(&mut self, cancel: Option<&Event>, timeout: f64) -> StageOutcome {
        let data_id = self.data_id();
        let outcome = self.ws().stage_migration(&data_id, Some(1), "migration.sql", cancel, timeout).expect("stage");
        self.assert_clean_admission();
        outcome
    }

    fn stage(&mut self) -> StageOutcome {
        self.stage_with(None, STAGE_SECONDS)
    }

    fn promote(&mut self, stage: &ws::Stage) -> Result<Value, Error> {
        self.ws().promote_migration(&stage.migration.token, &stage.nonce, None)
    }
}

impl Drop for Fixture {
    fn drop(&mut self) {
        if !std::thread::panicking() {
            assert_eq!(sha(&self.original), self.original_sha);
            self.assert_clean_admission();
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

fn failed(outcome: StageOutcome) -> Box<Report> {
    match outcome {
        StageOutcome::Failed(report) => report,
        StageOutcome::Staged(stage) => panic!("stage succeeded: {stage:?}"),
    }
}

/// `assertRealV2(path)`
fn assert_real_v2(path: &Path) {
    use rusqlite::OpenFlags;
    let uri = format!("file://{}?mode=ro&immutable=1", path.to_str().unwrap());
    let db = rusqlite::Connection::open_with_flags(uri, OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_URI).unwrap();
    let version: Vec<i64> = db.prepare("PRAGMA user_version").unwrap().query_map([], |r| r.get(0)).unwrap().map(Result::unwrap).collect();
    assert_eq!(version, [2]);
    let check: Vec<String> = db.prepare("PRAGMA integrity_check").unwrap().query_map([], |r| r.get(0)).unwrap().map(Result::unwrap).collect();
    assert_eq!(check, ["ok"]);
    let rows: Vec<(i64, String, String)> = db
        .prepare("SELECT id,name,email FROM contacts ORDER BY id")
        .unwrap()
        .query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))
        .unwrap()
        .map(Result::unwrap)
        .collect();
    let expected: Vec<(i64, String, String)> = ROWS.iter().map(|(id, name, email)| (*id, name.to_string(), email.to_string())).collect();
    assert_eq!(rows, expected);
    let canonical: Vec<String> = db.prepare("SELECT canonical_email FROM contacts ORDER BY id").unwrap().query_map([], |r| r.get(0)).unwrap().map(Result::unwrap).collect();
    assert_eq!(canonical, ["ada@example.invalid", "zoe@example.invalid", "zero@example.invalid"]);
    // (cid, name, type, notnull, dflt_value, pk)
    let columns: Vec<(String, i64)> = db.prepare("PRAGMA table_info(contacts)").unwrap().query_map([], |r| Ok((r.get(1)?, r.get(3)?))).unwrap().map(Result::unwrap).collect();
    let names: Vec<&str> = columns.iter().map(|(name, _)| name.as_str()).collect();
    assert_eq!(names, ["id", "name", "email", "canonical_email"]);
    assert_eq!(columns[3].1, 1);
    // (seq, name, unique, origin, partial)
    let indexes: Vec<(String, i64)> = db.prepare("PRAGMA index_list(contacts)").unwrap().query_map([], |r| Ok((r.get(1)?, r.get(2)?))).unwrap().map(Result::unwrap).collect();
    assert!(indexes.iter().any(|(name, unique)| name == "contacts_canonical_email" && *unique == 1), "{indexes:?}");
}

/// `[(name, archive.read(name)) for name in archive.namelist()]`, read by CPython's `zipfile`
/// (the members are deflated: the payload has to be really unpacked).
fn archive_members(directory: &Path, payload: &[u8]) -> Vec<(String, Vec<u8>)> {
    let file = directory.join(format!("export-{}.zip", earendel_data::fsx::uuid4_hex()));
    std::fs::write(&file, payload).unwrap();
    let code = "import json,sys,zipfile\nwith zipfile.ZipFile(sys.argv[1]) as archive:\n print(json.dumps([[name,archive.read(name).hex()] for name in archive.namelist()]))";
    let output = std::process::Command::new(python()).args(["-I", "-B", "-c", code]).arg(&file).output().unwrap();
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let listed: Vec<(String, String)> = serde_json::from_slice(&output.stdout).unwrap();
    listed
        .into_iter()
        .map(|(name, hex)| {
            let bytes = (0..hex.len()).step_by(2).map(|at| u8::from_str_radix(&hex[at..at + 2], 16).unwrap()).collect();
            (name, bytes)
        })
        .collect()
}

fn contains(haystack: &[u8], needle: &[u8]) -> bool {
    haystack.windows(needle.len()).any(|window| window == needle)
}

/// test_developer_data_workspace::test_real_sql_failure_rolls_back_physical_candidate_and_first_retry_succeeds
#[test]
fn test_real_sql_failure_rolls_back_physical_candidate_and_first_retry_succeeds() {
    if !sandbox_available() {
        return;
    }
    let mut fixture = Fixture::new();
    fixture.ws().write_file("migration.sql", &format!("{MIGRATION_SQL}INSERT INTO missing_table VALUES(1);")).unwrap();
    let temporary = fixture.root().join(".earendel-tmp");
    let before = candidates(&temporary);
    let result = failed(fixture.stage());
    assert!(!result.ok, "{result:?}");
    assert_eq!(result.exit_code, Some(1));
    let report: Value = serde_json::from_str(&result.stdout).unwrap();
    assert_eq!(report, json!({"ok": false, "reason": "migration_failed", "sqlite_error": {"category": "sqlite_error", "code": 1, "name": "SQLITE_ERROR"}}));
    let new: Vec<PathBuf> = candidates(&temporary).difference(&before).cloned().collect();
    assert_eq!(new.len(), 1, "{new:?}");
    assert_eq!(sha(&new[0]), fixture.original_sha);
    assert_eq!(fixture.current(), fixture.info);
    fixture.ws().write_file("migration.sql", MIGRATION_SQL).unwrap();
    let retry = staged(fixture.stage());
    assert_eq!(fixture.promote(&retry).unwrap()["current"]["user_version"], json!(2));
}

/// test_developer_data_workspace::test_pre_cancel_creates_no_stage_and_first_retry_promotes
///
/// `event.clear()`: the Rust `Event` cannot be cleared, so the retry gets a new, unset event.
#[test]
fn test_pre_cancel_creates_no_stage_and_first_retry_promotes() {
    if !sandbox_available() {
        return;
    }
    let mut fixture = Fixture::new();
    let event = Event::new();
    event.set();
    let temporary = fixture.root().join(".earendel-tmp");
    let before = candidates(&temporary);
    let cancelled = failed(fixture.stage_with(Some(&event), STAGE_SECONDS));
    assert!(!cancelled.ok);
    assert!(cancelled.cancelled, "{cancelled:?}");
    assert_eq!(candidates(&temporary), before);
    assert_eq!(fixture.current(), fixture.info);
    let event = Event::new();
    let retry = staged(fixture.stage_with(Some(&event), STAGE_SECONDS));
    assert_eq!(fixture.promote(&retry).unwrap()["current"]["user_version"], json!(2));
}

/// test_developer_data_workspace::test_source_sql_change_after_check_refuses_promotion_and_first_restaged_retry_succeeds
#[test]
fn test_source_sql_change_after_check_refuses_promotion_and_first_restaged_retry_succeeds() {
    if !sandbox_available() {
        return;
    }
    let mut fixture = Fixture::new();
    let result = staged(fixture.stage());
    fixture.ws().write_file("migration.sql", &format!("{MIGRATION_SQL}SELECT 1;")).unwrap();
    assert_eq!(fixture.promote(&result), Err(Error::Workspace(WorkspaceError::SourcesChanged)));
    assert_eq!(WorkspaceError::SourcesChanged.code(), "sources_changed");
    assert_eq!(fixture.current(), fixture.info);
    fixture.ws().discard_migration(&result.migration.token, &result.nonce).unwrap();
    let retry = staged(fixture.stage());
    assert_eq!(fixture.promote(&retry).unwrap()["current"]["user_version"], json!(2));
}

/// test_developer_data_workspace::test_generated_python_cannot_read_canonical_database_or_receipt
///
/// The Rust `python_test` profile runs pytest instead of unittest when the interpreter has it;
/// the count of tests run is then pytest's "1 passed" on stdout instead of unittest's
/// "Ran 1 test" on stderr.
#[test]
fn test_generated_python_cannot_read_canonical_database_or_receipt() {
    if !sandbox_available() {
        return;
    }
    let mut fixture = Fixture::new();
    let stage = staged(fixture.stage());
    fixture.ws().discard_migration(&stage.migration.token, &stage.nonce).unwrap();
    assert!(stage.migration.database.exists());
    let active = fixture.active_path();
    let paths: Vec<String> = [active.clone(), active.parent().unwrap().join("receipt.json"), stage.migration.database.clone(), stage.migration.sql.clone()]
        .iter()
        .map(|path| path.to_str().unwrap().to_owned())
        .collect();
    for path in &paths {
        // The host itself reads all four: only the sandbox stands between the test and them.
        assert!(std::fs::read(path).is_ok(), "{path}");
    }
    // A JSON list of plain strings is the same Python literal as `repr(paths)`.
    let listed = serde_json::to_string(&paths).unwrap();
    let body = format!(
        "import errno,unittest\nclass CanonicalDataDenied(unittest.TestCase):\n def test_host_records_denied(self):\n  for path in {listed}:\n   with self.subTest(path=path):\n    with self.assertRaises(OSError) as caught:\n     with open(path,\"rb\") as stream: stream.read()\n    self.assertIn(caught.exception.errno,(errno.EPERM,errno.EACCES))\n"
    );
    fixture.ws().write_file("tests/test_canonical.py", &body).unwrap();
    let checked = fixture.ws().run("python_test", "", None, 120.0).unwrap();
    assert!(checked.ok, "{checked:?}");
    assert!(checked.stderr.contains("Ran 1 test") || checked.stdout.contains("1 passed"), "{checked:?}");
    assert_eq!(fixture.current(), fixture.info);
    fixture.assert_clean_admission();
}

/// test_developer_data_workspace::test_data_binary_and_receipts_never_appear_in_actual_source_exports
#[test]
fn test_data_binary_and_receipts_never_appear_in_actual_source_exports() {
    if !sandbox_available() {
        return;
    }
    let mut fixture = Fixture::new();
    let result = staged(fixture.stage());
    fixture.promote(&result).unwrap();
    let listed: Vec<String> = fixture.ws().list_files().unwrap().into_iter().map(|row| row.path).collect();
    assert_eq!(listed, ["migration.sql"]);
    let exports = [fixture.ws().export_zip().unwrap(), fixture.ws().export_source_zip("migration_failed").unwrap().payload];
    for exported in &exports {
        let members = archive_members(&fixture.base, exported);
        assert!(!members.is_empty(), "the archive reader returned no member");
        assert!(!members.iter().any(|(name, _)| name.ends_with(".sqlite") || name.contains(".earendel")), "{:?}", members.iter().map(|(name, _)| name).collect::<Vec<_>>());
        assert!(!members.iter().any(|(_, content)| contains(content, fixture.original_sha.as_bytes())));
    }
    assert!(fixture.active_path().exists());
}

/// test_developer_data_workspace::test_host_stage_wrapper_identity_and_frozen_execution_are_authoritative
///
/// Python's stage identity is the object identity of the returned dict (`dict(result)` is a
/// copy); in Rust it is the stage's nonce. A copy is the right token with another nonce; an
/// unknown token with the right nonce is refused the same way. The reporting fields of the
/// returned `Stage` are a copy the promotion never receives: they are changed as in Python, and
/// the promotion still commits from the execution the host kept.
#[test]
fn test_host_stage_wrapper_identity_and_frozen_execution_are_authoritative() {
    if !sandbox_available() {
        return;
    }
    let mut fixture = Fixture::new();
    let mut result = staged(fixture.stage());
    let (token, nonce) = (result.migration.token.clone(), result.nonce.clone());
    let other = earendel_sandbox::exec::uuid4_hex();
    assert_ne!(other, nonce);
    assert_ne!(other, token);
    assert_eq!(fixture.ws().promote_migration(&token, &other, None), Err(Error::Workspace(WorkspaceError::InvalidMigrationStage)));
    assert_eq!(fixture.current(), fixture.info);
    assert_eq!(fixture.ws().promote_migration(&other, &nonce, None), Err(Error::Workspace(WorkspaceError::InvalidMigrationStage)));
    assert_eq!(fixture.current(), fixture.info);
    assert_eq!(WorkspaceError::InvalidMigrationStage.code(), "invalid_migration_stage");
    // A returned reporting value is not the host-owned execution proof.
    result.execution.ok = false;
    result.execution.stdout = "{\"forged\":true}".into();
    result.proof = json!({"forged": "untrusted reporting value"});
    let committed = fixture.promote(&result).unwrap();
    assert_eq!(committed["current"]["user_version"], json!(2));
    assert_real_v2(&fixture.active_path());
}

/// test_developer_data_workspace::test_copied_wrapper_cannot_discard_owned_stage_or_strand_its_lock
///
/// As above, a copied wrapper is the right token with another nonce (and an unknown token).
#[test]
fn test_copied_wrapper_cannot_discard_owned_stage_or_strand_its_lock() {
    if !sandbox_available() {
        return;
    }
    let mut fixture = Fixture::new();
    let result = staged(fixture.stage());
    let (token, nonce) = (result.migration.token.clone(), result.nonce.clone());
    let other = earendel_sandbox::exec::uuid4_hex();
    assert_ne!(other, nonce);
    assert_ne!(other, token);
    assert_eq!(fixture.ws().discard_migration(&token, &other), Err(Error::Workspace(WorkspaceError::InvalidMigrationStage)));
    assert_eq!(fixture.ws().discard_migration(&other, &nonce), Err(Error::Workspace(WorkspaceError::InvalidMigrationStage)));
    assert_eq!(fixture.current(), fixture.info);
    assert_eq!(fixture.promote(&result).unwrap()["current"]["user_version"], json!(2));
    assert_eq!(fixture.ws().discard_migration(&token, &nonce), Ok(()));
}

/// test_developer_data_workspace::test_total_stage_deadline_fails_closed_and_first_retry_succeeds
#[test]
fn test_total_stage_deadline_fails_closed_and_first_retry_succeeds() {
    if !sandbox_available() {
        return;
    }
    let mut fixture = Fixture::new();
    let started = Instant::now();
    let outcome = fixture.stage_with(None, 0.001);
    assert!(started.elapsed().as_secs_f64() < 2.0, "{:?}", started.elapsed());
    let timed_out = failed(outcome);
    assert!(!timed_out.ok, "{timed_out:?}");
    assert!(timed_out.timed_out, "{timed_out:?}");
    assert_eq!(fixture.current(), fixture.info);
    let retry = staged(fixture.stage());
    assert_eq!(fixture.promote(&retry).unwrap()["current"]["user_version"], json!(2));
}

//! The `earendel-migrate` binary run the way `Workspace.stage_migration` runs the Python
//! runner: a separate process with `Migration::argv`, writes confined to the stage directory by
//! `sandbox-exec`, its exit code and stdout fed back as the execution proof. Rust equivalents
//! of the developer_data parts of `tests/test_developer_data_workspace.py`.

use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use earendel_data::pyjson::{self, py_eq, Val};
use earendel_data::{hash, DataStore, Migration};
use rusqlite::Connection;

const RUNNER: &str = env!("CARGO_BIN_EXE_earendel-migrate");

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

/// One test at a time: `Command` forks, and a child forked by another test thread holds a
/// copy of every open file description (lock files included) until it execs, so a lock
/// released and re-taken at that moment reports `data_busy` (seen in several of 15 parallel runs,
/// none of 15 serial runs).
/// The product host spawns from a multi-threaded process too: S4 must spawn with
/// `posix_spawn` + `POSIX_SPAWN_CLOEXEC_DEFAULT` (atomic), not fork/exec.
static SERIAL: std::sync::Mutex<()> = std::sync::Mutex::new(());

struct Fx {
    _serial: std::sync::MutexGuard<'static, ()>,
    base: PathBuf,
    store: DataStore,
    private: PathBuf,
    info: Val,
}

impl Drop for Fx {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.base);
    }
}

fn mkdir700(path: &Path) {
    std::fs::create_dir(path).unwrap();
    std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o700)).unwrap();
}

fn fixture(tag: &str) -> Fx {
    let serial = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    let base = std::env::temp_dir()
        .canonicalize()
        .unwrap()
        .join(format!("earendel-migrate-{tag}-{}-{:?}", std::process::id(), std::thread::current().id()).replace(['(', ')'], ""));
    let _ = std::fs::remove_dir_all(&base);
    mkdir700(&base);
    let project = base.join("project");
    mkdir700(&project);
    let private = base.join("private");
    mkdir700(&private);
    let original = base.join("selected.sqlite");
    let c = Connection::open(&original).unwrap();
    c.execute_batch(
        "PRAGMA user_version=1;
         CREATE TABLE contacts(id INTEGER PRIMARY KEY,name TEXT NOT NULL,email TEXT NOT NULL);
         INSERT INTO contacts VALUES(1,' Ada ','ADA@example.invalid'),(3,'Zoë',' zoe@example.invalid ');",
    )
    .unwrap();
    drop(c);
    let store = DataStore::new(&project).unwrap();
    let info = store.import_selected(&original, true, None).unwrap();
    Fx { _serial: serial, base, store, private, info }
}

fn data_id(fx: &Fx) -> String {
    fx.info.get("data_id").unwrap().as_str().unwrap().to_string()
}

fn stage(fx: &Fx, sql: &str) -> Migration {
    fx.store.prepare_migration(&data_id(fx), Some(sql), &fx.private, 1, None).unwrap()
}

/// The sandboxed command: default allow, every write denied except the stage directory,
/// and never the frozen SQL file (the shape of `Workspace._migration_policy`).
fn command(m: &Migration) -> Command {
    let argv = m.argv(Path::new(RUNNER));
    let quote = |p: &Path| format!("\"{}\"", p.display());
    let policy = format!(
        "(version 1)(allow default)(deny file-write*)(allow file-write* (subpath {}) (literal \"/dev/null\"))(deny file-write* (literal {}))",
        quote(&m.directory()),
        quote(&m.sql())
    );
    let mut command = Command::new("/usr/bin/sandbox-exec");
    command.arg("-p").arg(policy).args(&argv).current_dir(m.directory());
    command.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
    command
}

fn execute(m: &Migration) -> Val {
    let out = command(m).output().unwrap();
    let code = out.status.code();
    Val::dict(vec![
        ("ok", Val::Bool(code == Some(0))),
        ("exit_code", code.map(|c| Val::int(c as i64)).unwrap_or(Val::Null)),
        ("cancelled", Val::Bool(false)),
        ("timed_out", Val::Bool(false)),
        ("stdout", Val::str(String::from_utf8(out.stdout).unwrap())),
        ("stderr", Val::str(String::from_utf8_lossy(&out.stderr))),
    ])
}

fn digest(path: &Path) -> String {
    hash(&std::fs::read(path).unwrap())
}

fn int(v: &Val, path: &[&str]) -> i64 {
    let mut v = v;
    for k in path {
        v = v.get(k).unwrap();
    }
    pyjson::small(v.as_exact_int().unwrap()).unwrap()
}

#[test]
fn workspace_test_real_sandbox_v1_to_v2_retains_rows_original_previous_and_host_rollback() {
    let fx = fixture("v2");
    let id = data_id(&fx);
    let original_copy = fx.info.get("current").unwrap().get("sha256").unwrap().as_str().unwrap().to_string();
    let m = stage(&fx, MIGRATION_SQL);
    let exec = execute(&m);
    assert!(matches!(exec.get("ok"), Some(Val::Bool(true))), "{}", pyjson::dumps(&exec, true));
    let stdout = exec.get("stdout").unwrap().as_str().unwrap();
    assert!(stdout.ends_with("}\n") && !stdout.contains(' '));
    let c = Connection::open(m.database()).unwrap();
    let canonical: Vec<String> =
        c.prepare("SELECT canonical_email FROM contacts ORDER BY id").unwrap().query_map([], |r| r.get(0)).unwrap().map(|r| r.unwrap()).collect();
    assert_eq!(canonical, ["ada@example.invalid", "zoe@example.invalid"]);
    drop(c);
    assert!(py_eq(&fx.store.inspect(&id).unwrap(), &fx.info));
    let receipt = fx.store.promote(&m, &exec, None).unwrap();
    assert_eq!(int(&receipt, &["current", "user_version"]), 2);
    assert!(py_eq(receipt.get("previous").unwrap(), fx.info.get("current").unwrap()));
    let restored = fx.store.rollback(&id, None).unwrap();
    assert!(py_eq(restored.get("current").unwrap(), fx.info.get("current").unwrap()));
    assert_eq!(restored.get("current").unwrap().get("sha256").unwrap().as_str().unwrap(), original_copy);
}

#[test]
fn workspace_test_real_sql_failure_rolls_back_physical_candidate_and_first_retry_succeeds() {
    let fx = fixture("fail");
    let m = stage(&fx, &format!("{MIGRATION_SQL}INSERT INTO missing_table VALUES(1);"));
    let before = digest(&m.database());
    let exec = execute(&m);
    assert_eq!(int(&exec, &["exit_code"]), 1);
    assert_eq!(
        exec.get("stdout").unwrap().as_str().unwrap(),
        "{\"ok\":false,\"reason\":\"migration_failed\",\"sqlite_error\":{\"category\":\"sqlite_error\",\"code\":1,\"name\":\"SQLITE_ERROR\"}}\n"
    );
    assert_eq!(digest(&m.database()), before);
    fx.store.discard(&m).unwrap();
    let retry = stage(&fx, MIGRATION_SQL);
    let exec = execute(&retry);
    assert_eq!(int(&fx.store.promote(&retry, &exec, None).unwrap(), &["current", "user_version"]), 2);
}

#[test]
fn workspace_test_real_sandbox_returns_safe_syntax_diagnosis_then_accepts_comment_tail_retry() {
    let fx = fixture("syntax");
    let m = stage(&fx, "ALTER TABLE contacts ADD COLUMN canonical_email TEXT NOT NULL DEFAULT lower(trim(email));");
    let exec = execute(&m);
    let stdout = exec.get("stdout").unwrap().as_str().unwrap().to_string();
    assert_eq!(
        stdout,
        "{\"ok\":false,\"reason\":\"migration_failed\",\"sqlite_error\":{\"category\":\"syntax_error\",\"code\":1,\"name\":\"SQLITE_ERROR\"}}\n"
    );
    assert!(!stdout.contains(fx.base.to_str().unwrap()) && !stdout.contains("canonical_email"));
    fx.store.discard(&m).unwrap();
    let retry = stage(&fx, &format!("{MIGRATION_SQL}\n-- End of migration\n/* Complete */\n"));
    let exec = execute(&retry);
    assert_eq!(int(&fx.store.promote(&retry, &exec, None).unwrap(), &["current", "user_version"]), 2);
}

#[test]
fn workspace_test_stop_during_real_runner_reaps_owned_process_group_and_first_retry_succeeds() {
    let fx = fixture("stop");
    let id = data_id(&fx);
    let m = stage(&fx, SLOW_SQL);
    let mut child = command(&m).spawn().unwrap();
    // The first UPDATE creates the SQLite rollback journal before the long-running SELECT.
    let mut journal = m.database().into_os_string();
    journal.push("-journal");
    let limit = Duration::from_secs(120);
    let started = Instant::now();
    while !Path::new(&journal).is_file() {
        assert!(child.try_wait().unwrap().is_none(), "runner exited before its transaction");
        if started.elapsed() >= limit {
            let _ = child.kill();
            let _ = child.wait();
            panic!("runner did not start its transaction within {limit:?}");
        }
        std::thread::sleep(Duration::from_millis(20));
    }
    assert!(child.try_wait().unwrap().is_none(), "the runner is still executing SQL");
    child.kill().unwrap();
    let status = child.wait().unwrap();
    assert!(!status.success());
    assert!(py_eq(&fx.store.inspect(&id).unwrap(), &fx.info));
    // The killed stage cannot be promoted, and its admission is released by discard.
    let killed = Val::dict(vec![("ok", Val::Bool(false)), ("exit_code", Val::Null), ("cancelled", Val::Bool(true)), ("timed_out", Val::Bool(false)), ("stdout", Val::str(""))]);
    assert_eq!(fx.store.promote(&m, &killed, None).unwrap_err().0, "migration_execution_failed");
    fx.store.discard(&m).unwrap();
    let retry = stage(&fx, MIGRATION_SQL);
    let exec = execute(&retry);
    assert_eq!(int(&fx.store.promote(&retry, &exec, None).unwrap(), &["current", "user_version"]), 2);
}

#[test]
fn runner_argv_errors_are_python_index_and_value_errors() {
    // Argument errors are Python's uncaught IndexError/ValueError: stderr only, exit 1.
    let _serial = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    for args in [vec![], vec!["a", "b", "c", "d"], vec!["a", "b", "c", "d", "one"]] {
        let out = Command::new(RUNNER).args(&args).output().unwrap();
        assert_eq!(out.status.code(), Some(1));
        assert!(out.stdout.is_empty());
    }
}

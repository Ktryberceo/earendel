//! Rust equivalents of `tests/test_developer_data.py` (same names, same assertions) and of the
//! developer_data parts of `test_developer_data_sessions.py`, `test_developer_migration_jobs.py`
//! and `test_developer_migration_runtime.py`. Real files, real SQLite, no mocks except the
//! per-thread fault hooks that stand in for `mock.patch.object`.

use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, RwLock, RwLockReadGuard};

use rusqlite::Connection;

use crate::hooks;
use crate::pyjson::{self, py_eq, Val};
use crate::pypath::PyPath;
use crate::{hash, run_stage_for_test, sqlite_diagnostic, DataError, DataStore, Migration, MAX_DB_BYTES, MAX_SQL_BYTES};

pub(crate) const SQL: &str = "CREATE TABLE contacts_new(id INTEGER PRIMARY KEY,name TEXT NOT NULL,
email TEXT NOT NULL,canonical_email TEXT NOT NULL);
INSERT INTO contacts_new SELECT id,name,email,lower(trim(email)) FROM contacts;
DROP TABLE contacts;
ALTER TABLE contacts_new RENAME TO contacts;
CREATE UNIQUE INDEX contacts_canonical_email ON contacts(canonical_email);
";

type Row = (i64, String, String);

fn rows() -> Vec<Row> {
    vec![
        (1, " Ada ".into(), "ADA@example.invalid".into()),
        (3, "Zoë".into(), " zoe@example.invalid ".into()),
        (9, "Zero".into(), "zero@example.invalid".into()),
    ]
}

fn digest(path: &Path) -> String {
    hash(&std::fs::read(path).unwrap())
}

fn at<'a>(v: &'a Val, path: &[&str]) -> &'a Val {
    let mut v = v;
    for key in path {
        v = match key.parse::<usize>() {
            Ok(i) => match v {
                Val::List(items) => &items[i],
                _ => panic!("not a list"),
            },
            Err(_) => v.get(key).unwrap_or_else(|| panic!("missing {key}")),
        };
    }
    v
}

fn int(v: &Val) -> i64 {
    pyjson::small(v.as_exact_int().expect("int")).unwrap()
}

fn s(v: &Val) -> String {
    v.as_str().expect("str").to_string()
}

/// A fresh private directory under the system temp dir, resolved (like `Path.resolve()` on
/// macOS `/var` → `/private/var`), removed on drop.
pub(crate) struct Scratch(pub PathBuf);

impl Scratch {
    pub fn new() -> Scratch {
        let base = std::env::temp_dir().canonicalize().unwrap().join(format!("earendel-host-data-{}", crate::fsx::uuid4_hex()));
        std::fs::create_dir(&base).unwrap();
        std::fs::set_permissions(&base, std::fs::Permissions::from_mode(0o700)).unwrap();
        Scratch(base)
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

pub(crate) fn mkdir700(path: &Path) {
    std::fs::create_dir(path).unwrap();
    std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o700)).unwrap();
}

fn create_contacts(path: &Path, version: i64, data: &[Row]) {
    let c = Connection::open(path).unwrap();
    c.execute_batch(&format!("PRAGMA user_version={version}")).unwrap();
    c.execute_batch("CREATE TABLE contacts(id INTEGER PRIMARY KEY,name TEXT NOT NULL,email TEXT NOT NULL)").unwrap();
    for (id, name, email) in data {
        c.execute("INSERT INTO contacts VALUES(?,?,?)", rusqlite::params![id, name, email]).unwrap();
    }
    drop(c); // Positive fixture really closed, not sidecar inference.
}

/// Tests that take data locks share this; tests that fork (the sandbox's rlimit child in
/// `workspace_store_tests`) hold it alone. A child forked by another test thread keeps a copy of
/// every open file description until it execs, so a lock released and re-taken in that window
/// reports `data_busy` (seen under the parallel workspace run; same cause as
/// `tests/runner_binary.rs`).
pub(crate) static FORKS: RwLock<()> = RwLock::new(());

struct Fx {
    scratch: Scratch,
    project: PathBuf,
    private: PathBuf,
    original: PathBuf,
    original_hash: String,
    store: DataStore,
    stages: Vec<Arc<Migration>>,
    _forks: RwLockReadGuard<'static, ()>, // last: held until the stages are discarded
}

impl Fx {
    fn new() -> Fx {
        let forks = FORKS.read().unwrap_or_else(|e| e.into_inner());
        let scratch = Scratch::new();
        let base = scratch.0.clone();
        let project = base.join("project");
        mkdir700(&project);
        let private = base.join("private");
        mkdir700(&private);
        let original = base.join("selected.sqlite");
        create_contacts(&original, 1, &rows());
        let original_hash = digest(&original);
        let store = DataStore::new(&project).unwrap();
        Fx { scratch, project, private, original, original_hash, store, stages: Vec::new(), _forks: forks }
    }

    fn base(&self) -> &Path {
        &self.scratch.0
    }

    fn imported(&self) -> Val {
        self.store.import_selected(&self.original, true, None).unwrap()
    }

    fn stage_with(&mut self, info: &Val, sql: &str, cancel: Option<&AtomicBool>) -> Result<Arc<Migration>, DataError> {
        let m = Arc::new(self.store.prepare_migration(&s(at(info, &["data_id"])), Some(sql), &self.private, int(at(info, &["current", "user_version"])), cancel)?);
        self.stages.push(m.clone());
        Ok(m)
    }

    fn stage(&mut self, info: &Val, sql: &str) -> Arc<Migration> {
        self.stage_with(info, sql, None).unwrap()
    }

    fn active_file(&self, info: &Val) -> PathBuf {
        let area = self.store.root().join(s(at(info, &["data_id"])));
        let receipt = pyjson::loads_bytes(&std::fs::read(area.join("receipt.json")).unwrap()).unwrap();
        area.join(s(at(&receipt, &["current", "file"])))
    }
}

impl Drop for Fx {
    fn drop(&mut self) {
        for m in &self.stages {
            let _ = self.store.discard(m);
        }
        if !std::thread::panicking() {
            assert_eq!(digest(&self.original), self.original_hash);
        }
    }
}

fn execution(report: &Val) -> Val {
    let ok = matches!(report.get("ok"), Some(Val::Bool(true)));
    Val::dict(vec![
        ("ok", Val::Bool(ok)),
        ("exit_code", Val::int(if ok { 0 } else { 1 })),
        ("cancelled", Val::Bool(false)),
        ("timed_out", Val::Bool(false)),
        ("stdout", Val::str(pyjson::dumps(report, false))),
        ("stderr", Val::str("")),
    ])
}

fn result(m: &Migration) -> Val {
    execution(&run_stage_for_test(m, None, 30.0))
}

fn ok(v: &Val) -> bool {
    matches!(v.get("ok"), Some(Val::Bool(true)))
}

fn reason<T: std::fmt::Debug>(expected: &str, r: Result<T, DataError>) {
    match r {
        Err(e) => assert_eq!(e.0, expected),
        Ok(v) => panic!("expected {expected}, got {v:?}"),
    }
}

fn query_rows(path: &Path, sql: &str) -> Vec<Vec<rusqlite::types::Value>> {
    let c = Connection::open(path).unwrap();
    let mut st = c.prepare(sql).unwrap();
    let n = st.column_count();
    st.query_map([], |r| (0..n).map(|i| r.get::<_, rusqlite::types::Value>(i)).collect::<Result<Vec<_>, _>>())
        .unwrap()
        .map(|r| r.unwrap())
        .collect()
}

fn user_version(path: &Path) -> i64 {
    Connection::open(path).unwrap().query_row("PRAGMA user_version", [], |r| r.get(0)).unwrap()
}

fn contact_rows(path: &Path) -> Vec<Row> {
    let c = Connection::open(path).unwrap();
    let mut st = c.prepare("SELECT id,name,email FROM contacts ORDER BY id").unwrap();
    st.query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?))).unwrap().map(|r| r.unwrap()).collect()
}

fn ev(set: bool) -> Arc<AtomicBool> {
    Arc::new(AtomicBool::new(set))
}

#[test]
fn test_closed_native_authorization_is_precondition_and_metadata_has_no_rows_or_paths() {
    let fx = Fx::new();
    reason("closed_source_required", fx.store.import_selected(&fx.original, false, None));
    let info = fx.imported();
    assert_eq!(int(at(&info, &["current", "user_version"])), 1);
    assert_eq!(int(at(&info, &["current", "tables", "0", "row_count"])), 3);
    let serialized = pyjson::dumps(&info, false);
    assert!(!serialized.contains(fx.original.to_str().unwrap()));
    assert!(!serialized.contains("ADA@example"));
    assert_eq!(s(at(&info, &["current", "sha256"])), fx.original_hash);
    let active = fx.active_file(&info);
    assert_eq!(std::fs::metadata(&active).unwrap().permissions().mode() & 0o777, 0o600);
    assert!(active.starts_with(fx.project.join(".earendel").join("data")));
}

#[test]
fn test_deliberate_failure_rolls_back_real_stage_first_retry_commits_and_host_rollback_restores() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let old_path = fx.active_file(&info);
    let old_hash = digest(&old_path);
    let failed = fx.stage(&info, &format!("{SQL}INSERT INTO missing_table VALUES(1);"));
    let failure = result(&failed);
    assert!(!ok(&failure));
    assert_eq!(digest(&failed.database()), old_hash);
    assert_eq!(user_version(&failed.database()), 1);
    assert_eq!(contact_rows(&failed.database()), rows());
    assert_eq!(query_rows(&failed.database(), "PRAGMA table_info(contacts)").len(), 3);
    reason("migration_execution_failed", fx.store.promote(&failed, &failure, None));
    fx.store.discard(&failed).unwrap();
    let retry = fx.stage(&info, SQL);
    let exec = result(&retry);
    assert!(ok(&exec));
    let proof = fx.store.verify_stage(&retry, &exec, None).unwrap();
    assert_eq!(int(at(&proof, &["base_version"])), 1);
    assert!(py_eq(&fx.store.inspect(&s(at(&info, &["data_id"]))).unwrap(), &info)); // verification doesn't promote
    let committed = fx.store.promote(&retry, &exec, None).unwrap();
    assert_eq!(int(at(&committed, &["current", "user_version"])), 2);
    assert!(py_eq(at(&committed, &["previous"]), at(&info, &["current"])));
    assert_eq!(digest(&old_path), old_hash);
    let active = fx.active_file(&committed);
    assert_eq!(contact_rows(&active), rows());
    let canonical: Vec<String> = query_rows(&active, "SELECT canonical_email FROM contacts ORDER BY id")
        .into_iter()
        .map(|r| match &r[0] {
            rusqlite::types::Value::Text(t) => t.clone(),
            _ => panic!(),
        })
        .collect();
    assert_eq!(canonical, ["ada@example.invalid", "zoe@example.invalid", "zero@example.invalid"]);
    assert_eq!(user_version(&active), 2);
    let info_rows = query_rows(&active, "PRAGMA table_info(contacts)");
    assert_eq!(info_rows.len(), 4);
    assert_eq!(info_rows[3][3], rusqlite::types::Value::Integer(1));
    // Old read projection is compatible; old writers are a declared v2 boundary.
    let c = Connection::open(&active).unwrap();
    assert!(c.execute("INSERT INTO contacts(id,name,email) VALUES(10,'Old','old@example.invalid')", []).is_err());
    assert!(c.execute("INSERT INTO contacts VALUES(11,'Duplicate','d@example.invalid','ada@example.invalid')", []).is_err());
    drop(c);
    let restored = fx.store.rollback(&s(at(&info, &["data_id"])), None).unwrap();
    assert!(py_eq(at(&restored, &["current"]), at(&info, &["current"])));
    assert!(py_eq(at(&restored, &["previous"]), at(&committed, &["current"])));
    assert!(retry.database().exists());
}

#[test]
fn test_check_replay_does_not_promote_and_final_promotion_is_idempotent() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let id = s(at(&info, &["data_id"]));
    let m = fx.stage(&info, SQL);
    let exec = result(&m);
    assert!(py_eq(&fx.store.verify_stage(&m, &exec, None).unwrap(), &fx.store.verify_stage(&m, &exec, None).unwrap()));
    assert_eq!(int(at(&fx.store.inspect(&id).unwrap(), &["generation"])), 1);
    let committed = fx.store.promote(&m, &exec, None).unwrap();
    assert!(py_eq(&fx.store.promote(&m, &exec, None).unwrap(), &committed));
    assert_eq!(int(at(&fx.store.inspect(&id).unwrap(), &["generation"])), 2);
    // A second runner execution on an already migrated stage fails binding.
    assert!(!ok(&result(&m)));
}

#[test]
fn test_model_sql_cannot_control_host_transaction_files_or_extension_and_triggers_are_explicitly_unsupported() {
    let mut fx = Fx::new();
    for sql in [
        "ATTACH DATABASE 'elsewhere.sqlite' AS other;",
        "DETACH DATABASE main;",
        "PRAGMA user_version=88;",
        "BEGIN;",
        "COMMIT;",
        "ROLLBACK;",
        "SAVEPOINT evil;",
        "RELEASE evil;",
        "SELECT load_extension('evil');",
        "CREATE TEMP TABLE evil(value TEXT);",
        "CREATE TRIGGER evil AFTER INSERT ON contacts BEGIN DELETE FROM contacts; END;",
        "CREATE VIRTUAL TABLE evil USING fts5(content);",
        "VACUUM INTO 'export.sqlite';",
    ] {
        let info = fx.imported();
        let m = fx.stage(&info, &format!("UPDATE contacts SET name='changed';\n{sql}"));
        let r = result(&m);
        assert!(!ok(&r), "{sql}");
        assert_eq!(digest(&m.database()), fx.original_hash, "{sql}");
        fx.store.discard(&m).unwrap();
    }
    assert!(!fx.project.join("elsewhere.sqlite").exists());
    assert!(!fx.project.join("export.sqlite").exists());
}

fn private_diagnostic_fixture(fx: &mut Fx) -> (Val, &'static str) {
    let marker = "PRIVATE_ROW_QZX_984";
    let c = Connection::open(&fx.original).unwrap();
    c.execute("UPDATE contacts SET name=?,email=? WHERE id=1", rusqlite::params![marker, format!("{marker}@example.invalid")]).unwrap();
    drop(c);
    fx.original_hash = digest(&fx.original);
    (fx.imported(), marker)
}

fn assert_diagnostic_failure(fx: &mut Fx, info: &Val, marker: &str, sql: &str, category: &str, code: i64, name: &str) -> Val {
    let m = fx.stage(info, sql);
    let old_hash = digest(&m.database());
    let report = run_stage_for_test(&m, None, 30.0);
    let expected = Val::dict(vec![
        ("ok", Val::Bool(false)),
        ("reason", Val::str("migration_failed")),
        ("sqlite_error", Val::dict(vec![("category", Val::str(category)), ("code", Val::int(code)), ("name", Val::str(name))])),
    ]);
    assert!(py_eq(&report, &expected), "{sql}: {}", pyjson::dumps(&report, true));
    let serialized = pyjson::dumps(&report, false);
    for private in [marker, fx.original.to_str().unwrap(), m.database().to_str().unwrap(), m.sql().to_str().unwrap(), sql] {
        assert!(!serialized.contains(private));
    }
    assert_eq!(digest(&m.database()), old_hash);
    assert!(py_eq(&fx.store.inspect(&s(at(info, &["data_id"]))).unwrap(), info));
    fx.store.discard(&m).unwrap();
    report
}

#[test]
fn test_actual_illegal_default_expression_has_safe_syntax_diagnostic_and_rollback() {
    let mut fx = Fx::new();
    let (info, marker) = private_diagnostic_fixture(&mut fx);
    assert_diagnostic_failure(&mut fx, &info, marker,
        "ALTER TABLE contacts ADD COLUMN canonical_email TEXT NOT NULL DEFAULT lower(trim(email));",
        "syntax_error", 1, "SQLITE_ERROR");
}

#[test]
fn test_actual_required_column_without_default_has_distinct_safe_diagnostic() {
    let mut fx = Fx::new();
    let (info, marker) = private_diagnostic_fixture(&mut fx);
    assert_diagnostic_failure(&mut fx, &info, marker, "ALTER TABLE contacts ADD COLUMN canonical_email TEXT NOT NULL;",
        "required_column_without_default", 1, "SQLITE_ERROR");
}

#[test]
fn test_actual_unique_and_not_null_constraints_expose_only_engine_constants() {
    let mut fx = Fx::new();
    let (info, marker) = private_diagnostic_fixture(&mut fx);
    assert_diagnostic_failure(&mut fx, &info, marker,
        "CREATE UNIQUE INDEX contacts_email_unique ON contacts(email);UPDATE contacts SET email=(SELECT email FROM contacts WHERE id=1) WHERE id=3;",
        "constraint_unique", 2067, "SQLITE_CONSTRAINT_UNIQUE");
    assert_diagnostic_failure(&mut fx, &info, marker, "UPDATE contacts SET name=NULL WHERE id=1;",
        "constraint_not_null", 1299, "SQLITE_CONSTRAINT_NOTNULL");
}

#[test]
fn test_actual_forbidden_operations_and_unknown_errors_do_not_echo_sql_tokens_or_paths() {
    let mut fx = Fx::new();
    let (info, marker) = private_diagnostic_fixture(&mut fx);
    let token = "PRIVATE_ERROR_IDENTIFIER_QZX_713";
    let private = fx.base().join(token);
    let cases = [
        (format!("ATTACH DATABASE '{}' AS private_db;", private.display()), "forbidden_operation", 23, "SQLITE_AUTH"),
        ("PRAGMA user_version=88;".to_string(), "forbidden_operation", 23, "SQLITE_AUTH"),
        (format!("SELECT load_extension('{}');", private.display()), "forbidden_operation", 1, "SQLITE_ERROR"),
        (format!("SELECT {token} FROM contacts;"), "sqlite_error", 1, "SQLITE_ERROR"),
    ];
    for (sql, category, code, name) in cases {
        let report = assert_diagnostic_failure(&mut fx, &info, marker, &sql, category, code, name);
        assert!(!pyjson::dumps(&report, false).contains(token));
    }
    assert!(!private.exists());
}

#[test]
fn test_arbitrary_error_text_and_forged_engine_attributes_are_not_serialized() {
    let fx = Fx::new();
    let marker = "PRIVATE_ERROR_TEXT_QZX_619";
    let message = format!("{} {marker}", fx.original.display());
    let none = |category: &str, code: Val| Val::dict(vec![("category", Val::str(category)), ("code", code), ("name", Val::Null)]);
    assert!(py_eq(&sqlite_diagnostic(&Val::Null, &Val::Null, &message), &none("sqlite_error", Val::Null)));
    let report = sqlite_diagnostic(&Val::int(1), &Val::str(marker), &message);
    assert!(py_eq(&report, &none("sqlite_error", Val::int(1))));
    let dumped = pyjson::dumps(&report, false);
    assert!(!dumped.contains(marker));
    assert!(!dumped.contains(fx.original.to_str().unwrap()));
    for invalid in [Val::Bool(true), Val::int(-1), Val::int(65536), Val::str(marker)] {
        assert!(py_eq(&sqlite_diagnostic(&invalid, &Val::str("SQLITE_ERROR"), &message), &none("sqlite_error", Val::Null)));
    }
}

#[test]
fn test_single_statement_parser_handles_string_semicolons_and_rejects_partial_or_over_limit() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let m = fx.stage(&info, "UPDATE contacts SET name='a;b' WHERE id=1; -- comment ;\nSELECT 1;");
    assert!(ok(&result(&m)));
    fx.store.discard(&m).unwrap();
    for (sql, why) in [("SELECT 1".to_string(), "incomplete_sql"), ("SELECT 1;".repeat(65), "statement_limit")] {
        let st = fx.stage(&info, &sql);
        let report = run_stage_for_test(&st, None, 30.0);
        assert!(py_eq(&report, &Val::dict(vec![("ok", Val::Bool(false)), ("reason", Val::str(why))])));
        fx.store.discard(&st).unwrap();
    }
}

#[test]
fn test_trailing_sql_comments_preserve_complete_migration_and_reject_unfinished_statements() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let id = s(at(&info, &["data_id"]));
    for tail in ["-- migration complete; no extra command", " /* trailing ; block */ \n-- final line;\n", "-- first line\n/* second block */ -- last line"] {
        let m = fx.stage(&info, &format!("{SQL}{tail}"));
        let exec = result(&m);
        assert!(ok(&exec), "{tail}");
        fx.store.verify_stage(&m, &exec, None).unwrap();
        assert_eq!(contact_rows(&m.database()), rows());
        assert_eq!(user_version(&m.database()), 2);
        assert!(py_eq(&fx.store.inspect(&id).unwrap(), &info));
        fx.store.discard(&m).unwrap();
    }
    for tail in ["-- comment\nSELECT 1", "/* block */ SELECT 1", "/* unfinished"] {
        let m = fx.stage(&info, &format!("{SQL}{tail}"));
        assert!(py_eq(&run_stage_for_test(&m, None, 30.0), &Val::dict(vec![("ok", Val::Bool(false)), ("reason", Val::str("incomplete_sql"))])));
        assert_eq!(digest(&m.database()), fx.original_hash);
        fx.store.discard(&m).unwrap();
    }
}

#[test]
fn test_sql_and_db_size_limits() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let id = s(at(&info, &["data_id"]));
    reason("invalid_migration", fx.store.prepare_migration(&id, Some(&" ".repeat(MAX_SQL_BYTES as usize + 1)), &fx.private, 1, None));
    let huge = fx.base().join("huge.sqlite");
    std::fs::File::create(&huge).unwrap().set_len(MAX_DB_BYTES + 1).unwrap();
    reason("file_limit", fx.store.import_selected(&huge, true, None));
    let m = fx.stage(&info, "CREATE TABLE large(value BLOB); INSERT INTO large VALUES(zeroblob(8388608));");
    assert!(!ok(&result(&m)));
    assert!(py_eq(&fx.store.inspect(&id).unwrap(), &info));
    assert!(std::fs::metadata(m.database()).unwrap().len() <= MAX_DB_BYTES);
}

#[test]
fn test_cancelled_stage_and_promotion_leave_current_and_allow_first_retry() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let id = s(at(&info, &["data_id"]));
    let event = ev(true);
    reason("cancelled", fx.stage_with(&info, SQL, Some(&event)));
    let m = fx.stage(&info, SQL);
    assert!(py_eq(&run_stage_for_test(&m, Some(&event), 30.0), &Val::dict(vec![("ok", Val::Bool(false)), ("reason", Val::str("cancelled"))])));
    event.store(false, Ordering::SeqCst);
    let exec = result(&m);
    event.store(true, Ordering::SeqCst);
    reason("cancelled", fx.store.promote(&m, &exec, Some(&event)));
    assert!(py_eq(&fx.store.inspect(&id).unwrap(), &info));
    fx.store.discard(&m).unwrap();
    event.store(false, Ordering::SeqCst);
    let retry = fx.stage(&info, SQL);
    assert_eq!(int(at(&fx.store.promote(&retry, &result(&retry), None).unwrap(), &["current", "user_version"])), 2);
}

const SLOW_SQL: &str = "UPDATE contacts SET name='changed';
WITH RECURSIVE count(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM count WHERE x<100000000)
SELECT sum(x) FROM count;";

#[test]
fn test_runner_deadline_interrupts_sql_rolls_back_and_first_retry_succeeds() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let m = fx.stage(&info, SLOW_SQL);
    let report = run_stage_for_test(&m, None, 0.01);
    assert!(py_eq(&report, &Val::dict(vec![("ok", Val::Bool(false)), ("reason", Val::str("timeout"))])));
    assert_eq!(digest(&m.database()), fx.original_hash);
    fx.store.discard(&m).unwrap();
    let retry = fx.stage(&info, SQL);
    assert_eq!(int(at(&fx.store.promote(&retry, &result(&retry), None).unwrap(), &["current", "user_version"])), 2);
}

#[test]
fn test_import_rejects_leaf_and_parent_symlinks_hardlinks_and_all_sidecars() {
    let fx = Fx::new();
    let linked = fx.base().join("linked.sqlite");
    std::os::unix::fs::symlink(&fx.original, &linked).unwrap();
    reason("unsafe_file", fx.store.import_selected(&linked, true, None));
    let alias = fx.base().join("alias");
    std::os::unix::fs::symlink(fx.base(), &alias).unwrap();
    reason("unsafe_path", fx.store.import_selected(alias.join("selected.sqlite"), true, None));
    let hard = fx.base().join("hard.sqlite");
    std::fs::hard_link(&fx.original, &hard).unwrap();
    reason("unsafe_file", fx.store.import_selected(&fx.original, true, None));
    std::fs::remove_file(&hard).unwrap();
    for suffix in ["-wal", "-shm", "-journal"] {
        let sidecar = PathBuf::from(format!("{}{suffix}", fx.original.display()));
        std::fs::write(&sidecar, b"").unwrap();
        reason("sqlite_sidecar", fx.store.import_selected(&fx.original, true, None));
        std::fs::remove_file(&sidecar).unwrap();
    }
}

#[test]
fn test_foreign_owner_invalid_db_and_existing_trigger_are_rejected() {
    use std::os::unix::fs::MetadataExt;
    let fx = Fx::new();
    let uid = std::fs::metadata(&fx.original).unwrap().uid();
    {
        let _hooks = hooks::install(|h| h.uid = Some(uid + 1));
        reason("unsafe_file", fx.store.import_selected(&fx.original, true, None));
    }
    let invalid = fx.base().join("invalid.sqlite");
    std::fs::write(&invalid, b"not sqlite").unwrap();
    reason("invalid_sqlite", fx.store.import_selected(&invalid, true, None));
    let trigger = fx.base().join("trigger.sqlite");
    std::fs::write(&trigger, std::fs::read(&fx.original).unwrap()).unwrap();
    Connection::open(&trigger).unwrap().execute_batch("CREATE TRIGGER copy AFTER INSERT ON contacts BEGIN SELECT 1; END").unwrap();
    reason("unsupported_schema", fx.store.import_selected(&trigger, true, None));
}

fn receipts(store: &DataStore) -> Vec<PathBuf> {
    std::fs::read_dir(store.root())
        .unwrap()
        .map(|e| e.unwrap().path().join("receipt.json"))
        .filter(|p| p.exists())
        .collect()
}

#[test]
fn test_unstable_source_identity_is_rejected_before_publication() {
    let fx = Fx::new();
    let original = PyPath::from(fx.original.as_path());
    let mut calls = 0;
    {
        let _hooks = hooks::install(|h| {
            h.read_file = Some(Box::new(move |path, identity| {
                if *path == original {
                    calls += 1;
                    if calls == 2 {
                        identity.0[7] += 1;
                    }
                }
            }))
        });
        reason("file_changed", fx.store.import_selected(&fx.original, true, None));
    }
    assert!(receipts(&fx.store).is_empty());
}

#[test]
fn test_stage_sql_bytes_identity_report_and_host_version_binding() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let id = s(at(&info, &["data_id"]));
    reason("version_changed", fx.store.prepare_migration(&id, Some(SQL), &fx.private, 2, None));
    let m = fx.stage(&info, SQL);
    let exec = result(&m);
    let mut forged = exec.clone();
    forged.set("stdout", Val::str("{}"));
    reason("invalid_runner_report", fx.store.verify_stage(&m, &forged, None));
    std::fs::write(m.sql(), format!("{SQL}SELECT 42;")).unwrap();
    reason("binding_changed", fx.store.verify_stage(&m, &exec, None));
    assert!(py_eq(&fx.store.inspect(&id).unwrap(), &info));
}

#[test]
fn test_stage_database_replacement_same_bytes_and_hardlink_are_rejected() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let m = fx.stage(&info, SQL);
    let exec = result(&m);
    let replacement = m.directory().join("replacement.sqlite");
    std::fs::write(&replacement, std::fs::read(m.database()).unwrap()).unwrap();
    std::fs::set_permissions(&replacement, std::fs::Permissions::from_mode(0o600)).unwrap();
    std::fs::rename(&replacement, m.database()).unwrap();
    reason("binding_changed", fx.store.verify_stage(&m, &exec, None));
    std::fs::hard_link(m.database(), m.directory().join("hard.sqlite")).unwrap();
    reason("unsafe_file", fx.store.verify_stage(&m, &exec, None));
}

#[test]
fn test_exclusive_data_admission_across_store_instances_and_release_for_retry() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let id = s(at(&info, &["data_id"]));
    let m = fx.stage(&info, SQL);
    let other = DataStore::new(&fx.project).unwrap();
    reason("data_busy", other.prepare_migration(&id, Some(SQL), &fx.private, 1, None));
    reason("data_busy", other.rollback(&id, None));
    fx.store.discard(&m).unwrap();
    let retry = fx.stage(&info, SQL);
    assert!(ok(&result(&retry)));
}

fn versions(store: &DataStore, id: &str) -> usize {
    std::fs::read_dir(store.root().join(id))
        .unwrap()
        .filter(|e| {
            let name = e.as_ref().unwrap().file_name().to_string_lossy().into_owned();
            name.starts_with("version-") && name.ends_with(".sqlite")
        })
        .count()
}

#[test]
fn test_publication_failure_preserves_current_previous_and_physical_stage_then_retry() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let id = s(at(&info, &["data_id"]));
    let m = fx.stage(&info, SQL);
    let exec = result(&m);
    {
        let _hooks = hooks::install(|h| h.replace = Some(Box::new(|| true)));
        reason("receipt_publication_failed", fx.store.promote(&m, &exec, None));
    }
    assert!(py_eq(&fx.store.inspect(&id).unwrap(), &info));
    assert!(m.database().exists());
    assert!(m.sql().exists());
    assert!(versions(&fx.store, &id) >= 2);
    let committed = fx.store.promote(&m, &exec, None).unwrap();
    assert_eq!(int(at(&committed, &["current", "user_version"])), 2);
    assert!(py_eq(at(&committed, &["previous"]), at(&info, &["current"])));
}

#[test]
fn test_runner_argv_and_report_are_closed_and_do_not_import_or_echo_project_data() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let m = fx.stage(&info, SQL);
    let argv = m.argv(Path::new("/owned/earendel-migrate"));
    let expected: Vec<std::ffi::OsString> = vec![
        "/owned/earendel-migrate".into(),
        m.database().into(),
        m.sql().into(),
        m.input_sha256().into(),
        m.sql_sha256().into(),
        "1".into(),
    ];
    assert_eq!(argv, expected);
    let runner = include_str!("runner.rs");
    assert!(!runner.contains("execute_batch") && !runner.contains("sqlite3_exec("));
    assert!(!runner.contains("process::Command") && !runner.contains("posix_spawn"));
    let report = run_stage_for_test(&m, None, 30.0);
    assert!(report.key_set_is(&["ok", "input_sha256", "sql_sha256", "output_sha256", "user_version"]));
    assert!(!pyjson::dumps(&report, false).contains("example.invalid"));
}

#[test]
fn test_stop_during_sql_execution_rolls_back_real_stage_and_next_request_succeeds() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let m = fx.stage(&info, SLOW_SQL);
    let event = ev(false);
    let timer = {
        let event = event.clone();
        std::thread::spawn(move || {
            std::thread::sleep(std::time::Duration::from_millis(20));
            event.store(true, Ordering::SeqCst);
        })
    };
    let report = run_stage_for_test(&m, Some(&event), 30.0);
    timer.join().unwrap();
    assert!(py_eq(&report, &Val::dict(vec![("ok", Val::Bool(false)), ("reason", Val::str("cancelled"))])));
    assert_eq!(digest(&m.database()), fx.original_hash);
    let info = fx.store.inspect(m.data_id()).unwrap();
    fx.store.discard(&m).unwrap();
    let retry = fx.stage(&info, SQL);
    assert_eq!(int(at(&fx.store.promote(&retry, &result(&retry), None).unwrap(), &["current", "user_version"])), 2);
}

/// `_publish` that raises receipt_publication_failed after the real (successful) replace.
fn publish_error_after_replace() -> hooks::Reset {
    hooks::install(|h| h.publish = Some(Box::new(|| Some(DataError("receipt_publication_failed")))))
}

#[test]
fn test_publication_error_after_replace_is_observable_and_recovered_without_second_migration() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let id = s(at(&info, &["data_id"]));
    let m = fx.stage(&info, SQL);
    let exec = result(&m);
    {
        let _hooks = publish_error_after_replace();
        reason("receipt_publication_failed", fx.store.promote(&m, &exec, None));
    }
    let observed = fx.store.inspect(&id).unwrap();
    assert_eq!(int(at(&observed, &["current", "user_version"])), 2);
    assert!(py_eq(at(&observed, &["previous"]), at(&info, &["current"])));
    assert!(m.database().exists());
    let recovered = fx.store.recover_promotion(&m).unwrap();
    assert!(py_eq(&recovered, &observed));
    assert!(py_eq(&fx.store.promote(&m, &exec, None).unwrap(), &recovered));
    assert_eq!(int(at(&fx.store.inspect(&id).unwrap(), &["generation"])), 2);
}

#[test]
fn test_cancel_before_receipt_publication_preserves_copies_and_retry() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let id = s(at(&info, &["data_id"]));
    let m = fx.stage(&info, SQL);
    let exec = result(&m);
    let event = ev(false);
    {
        let setter = event.clone();
        let _hooks = hooks::install(move |h| {
            h.inspect = Some(Box::new(move |path, metadata| {
                if path.name_str().starts_with("version-") && py_eq(at(metadata, &["user_version"]), &Val::int(2)) {
                    setter.store(true, Ordering::SeqCst);
                }
            }))
        });
        reason("cancelled", fx.store.promote(&m, &exec, Some(&event)));
    }
    assert!(py_eq(&fx.store.inspect(&id).unwrap(), &info));
    assert!(m.database().exists());
    event.store(false, Ordering::SeqCst);
    assert_eq!(int(at(&fx.store.promote(&m, &exec, None).unwrap(), &["current", "user_version"])), 2);
}

#[test]
fn test_safe_workspace_private_stage_is_supported_and_source_directory_is_denied() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let id = s(at(&info, &["data_id"]));
    let source_area = fx.project.join("src");
    mkdir700(&source_area);
    reason("unsafe_stage", fx.store.prepare_migration(&id, Some(SQL), &source_area, 1, None));
    let internal = fx.project.join(".earendel-tmp");
    mkdir700(&internal);
    let st = Arc::new(fx.store.prepare_migration(&id, Some(SQL), &internal, 1, None).unwrap());
    fx.stages.push(st.clone());
    assert!(ok(&result(&st)));
}

#[test]
fn test_invalid_unicode_and_stage_sidecar_are_closed_errors() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let id = s(at(&info, &["data_id"]));
    // '\ud800;' cannot be encoded as UTF-8: the host boundary passes None (D4).
    reason("invalid_migration", fx.store.prepare_migration(&id, None, &fx.private, 1, None));
    let m = fx.stage(&info, SQL);
    let exec = result(&m);
    std::fs::write(format!("{}-journal", m.database().display()), b"pending").unwrap();
    reason("sqlite_sidecar", fx.store.verify_stage(&m, &exec, None));
}

#[test]
fn test_discarded_capability_and_copied_capability_are_rejected() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let m = fx.stage(&info, SQL);
    let exec = result(&m);
    let clone = m.forged_copy();
    reason("invalid_stage", fx.store.verify_stage(&clone, &exec, None));
    fx.store.discard(&m).unwrap();
    reason("invalid_stage", fx.store.verify_stage(&m, &exec, None));
}

#[test]
fn test_runner_failure_cannot_be_promoted_even_with_physical_valid_candidate() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let m = fx.stage(&info, SQL);
    let exec = result(&m);
    for key in ["cancelled", "timed_out"] {
        let mut failed = exec.clone();
        failed.set(key, Val::Bool(true));
        reason("migration_execution_failed", fx.store.verify_stage(&m, &failed, None));
    }
    let mut wrong = exec.clone();
    let mut report = pyjson::loads_str(at(&exec, &["stdout"]).as_str().unwrap()).unwrap();
    report.set("output_sha256", Val::str("0".repeat(64)));
    wrong.set("stdout", Val::str(pyjson::dumps(&report, false)));
    reason("binding_changed", fx.store.verify_stage(&m, &wrong, None));
}

#[test]
fn test_rollback_publication_failure_keeps_current_then_successfully_restores_old_version() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let id = s(at(&info, &["data_id"]));
    let m = fx.stage(&info, SQL);
    let committed = fx.store.promote(&m, &result(&m), None).unwrap();
    {
        let _hooks = hooks::install(|h| h.replace = Some(Box::new(|| true)));
        reason("receipt_publication_failed", fx.store.rollback(&id, None));
    }
    assert!(py_eq(&fx.store.inspect(&id).unwrap(), &committed));
    let restored = fx.store.rollback(&id, None).unwrap();
    assert!(py_eq(at(&restored, &["current"]), at(&info, &["current"])));
}

#[test]
fn test_stop_during_receipt_write_prevents_pointer_replace_then_retry_succeeds() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let id = s(at(&info, &["data_id"]));
    let m = fx.stage(&info, SQL);
    let exec = result(&m);
    let event = ev(false);
    let stopped = ev(false);
    {
        let (setter, flag) = (event.clone(), stopped.clone());
        let _hooks = hooks::install(move |h| {
            h.fsync = Some(Box::new(move |fd| {
                // _publish's temporary receipt contains JSON. Real physical DB
                // writes earlier in promotion remain unaffected by this stop.
                let info = rustix::fs::fstat(fd).unwrap();
                let regular = rustix::fs::FileType::from_raw_mode(info.st_mode as _) == rustix::fs::FileType::RegularFile;
                if regular && 0 < info.st_size && info.st_size < 4096 {
                    flag.store(true, Ordering::SeqCst);
                    setter.store(true, Ordering::SeqCst);
                }
            }))
        });
        reason("cancelled", fx.store.promote(&m, &exec, Some(&event)));
    }
    assert!(stopped.load(Ordering::SeqCst));
    assert!(py_eq(&fx.store.inspect(&id).unwrap(), &info));
    event.store(false, Ordering::SeqCst);
    assert_eq!(int(at(&fx.store.promote(&m, &exec, None).unwrap(), &["current", "user_version"])), 2);
}

#[test]
fn test_actual_source_write_during_read_is_rejected() {
    let fx = Fx::new();
    let volatile = fx.base().join("volatile.sqlite");
    std::fs::write(&volatile, std::fs::read(&fx.original).unwrap()).unwrap();
    let changed = ev(false);
    {
        let (flag, target) = (changed.clone(), volatile.clone());
        let _hooks = hooks::install(move |h| {
            h.read = Some(Box::new(move |chunk| {
                if !flag.load(Ordering::SeqCst) && chunk.starts_with(b"SQLite format 3\x00") {
                    flag.store(true, Ordering::SeqCst);
                    use std::io::Write;
                    std::fs::OpenOptions::new().append(true).open(&target).unwrap().write_all(b"changed").unwrap();
                }
            }))
        });
        reason("file_changed", fx.store.import_selected(&volatile, true, None));
    }
    assert!(changed.load(Ordering::SeqCst));
    assert!(receipts(&fx.store).is_empty());
}

#[test]
fn test_receipt_arbitrary_fields_and_source_stage_locations_rejected() {
    let fx = Fx::new();
    let info = fx.imported();
    let id = s(at(&info, &["data_id"]));
    reason("unsafe_stage", fx.store.prepare_migration(&id, Some(SQL), fx.store.root(), 1, None));
    let receipt_path = fx.store.root().join(&id).join("receipt.json");
    let mut receipt = pyjson::loads_bytes(&std::fs::read(&receipt_path).unwrap()).unwrap();
    receipt.set("secret", Val::str("unexpected"));
    std::fs::write(&receipt_path, pyjson::dumps(&receipt, false)).unwrap();
    reason("invalid_receipt", fx.store.inspect(&id));
}

// ------------------------------------------------- developer_data parts of other test modules

/// test_developer_data_sessions.py::test_real_closed_import_private_reference_and_copy_isolation
/// (the copy, its permissions, its metadata and a restarted store; the selected-data
/// reference file belongs to developer_sessions).
#[test]
fn sessions_test_real_closed_import_private_reference_and_copy_isolation() {
    let fx = Fx::new();
    let info = fx.imported();
    assert_eq!(s(at(&info, &["original_sha256"])), fx.original_hash);
    assert_eq!(s(at(&info, &["current", "sha256"])), fx.original_hash);
    assert_eq!(int(at(&info, &["generation"])), 1);
    let active = fx.active_file(&info);
    assert_eq!(std::fs::read(&active).unwrap(), std::fs::read(&fx.original).unwrap());
    assert_ne!(active, fx.original);
    let restarted = DataStore::new(&fx.project).unwrap();
    assert!(py_eq(&restarted.inspect(&s(at(&info, &["data_id"]))).unwrap(), &info));
    // The copy is isolated: changing the original never changes it.
    Connection::open(&fx.original).unwrap().execute_batch("UPDATE contacts SET name='x'").unwrap();
    assert_eq!(digest(&active), s(at(&info, &["current", "sha256"])));
    std::fs::write(&fx.original, std::fs::read(&active).unwrap()).unwrap();
}

/// test_developer_data_sessions.py::test_replacement_retains_every_prior_copy_and_re_resolves_version
#[test]
fn sessions_test_replacement_retains_every_prior_copy_and_re_resolves_version() {
    let fx = Fx::new();
    let first = fx.imported();
    let old_file = fx.active_file(&first);
    let second_original = fx.base().join("second.sqlite");
    create_contacts(&second_original, 7, &rows()[..1]);
    let second_hash = digest(&second_original);
    let second = fx.store.import_selected(&second_original, true, None).unwrap();
    assert_ne!(s(at(&first, &["data_id"])), s(at(&second, &["data_id"])));
    assert_eq!(int(at(&second, &["current", "user_version"])), 7);
    assert_eq!(std::fs::read(&old_file).unwrap(), std::fs::read(&fx.original).unwrap());
    assert_eq!(int(at(&fx.store.inspect(&s(at(&first, &["data_id"]))).unwrap(), &["generation"])), 1);
    assert_eq!(digest(&second_original), second_hash);
}

/// test_developer_data_sessions.py::test_actual_stage_promotion_then_native_route_rollback_preserves_versions
#[test]
fn sessions_test_actual_stage_promotion_then_native_route_rollback_preserves_versions() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let id = s(at(&info, &["data_id"]));
    let old_file = fx.active_file(&info);
    let m = fx.stage(&info, SQL);
    let promoted = fx.store.promote(&m, &result(&m), None).unwrap();
    assert_eq!(int(at(&promoted, &["generation"])), 2);
    let promoted_file = fx.active_file(&promoted);
    let restored = fx.store.rollback(&id, None).unwrap();
    assert_eq!(int(at(&restored, &["generation"])), 3);
    assert!(py_eq(at(&restored, &["current"]), at(&info, &["current"])));
    assert_eq!(digest(&old_file), fx.original_hash);
    assert_eq!(digest(&promoted_file), s(at(&promoted, &["current", "sha256"])));
    assert_eq!(user_version(&old_file), 1);
    assert_eq!(query_rows(&old_file, "PRAGMA table_info(contacts)").len(), 3);
}

/// test_developer_data_sessions.py::test_selected_reference_permission_symlink_and_receipt_tamper_are_errors
/// (the receipt-tamper part: a corrupted current version makes the receipt invalid).
#[test]
fn sessions_test_selected_reference_permission_symlink_and_receipt_tamper_are_errors() {
    let fx = Fx::new();
    let info = fx.imported();
    let receipt = fx.store.root().join(s(at(&info, &["data_id"]))).join("receipt.json");
    std::fs::set_permissions(&receipt, std::fs::Permissions::from_mode(0o644)).unwrap();
    reason("unsafe_permissions", fx.store.inspect(&s(at(&info, &["data_id"]))));
    std::fs::set_permissions(&receipt, std::fs::Permissions::from_mode(0o600)).unwrap();
    std::fs::write(fx.active_file(&info), b"not a database").unwrap();
    reason("invalid_receipt", fx.store.inspect(&s(at(&info, &["data_id"]))));
}

/// test_developer_data_sessions.py::test_failed_import_and_reference_publication_preserve_selection_first_retry
#[test]
fn sessions_test_failed_import_and_reference_publication_preserve_selection_first_retry() {
    let fx = Fx::new();
    let first = fx.imported();
    let broken = fx.base().join("broken.sqlite");
    std::fs::write(&broken, b"not a database").unwrap();
    reason("invalid_sqlite", fx.store.import_selected(&broken, true, None));
    let areas: Vec<PathBuf> = std::fs::read_dir(fx.store.root()).unwrap().map(|e| e.unwrap().path()).collect();
    let retry = fx.imported();
    assert_ne!(s(at(&retry, &["data_id"])), s(at(&first, &["data_id"])));
    assert!(areas.iter().all(|p| p.exists()));
}

/// test_developer_migration_jobs.py::test_publication_error_after_pointer_replace_recovers_without_second_sql_execution
/// and test_developer_migration_runtime.py::test_observed_commit_with_pending_receipt_publication_is_preserved_and_declared
/// (developer_data part: recover never re-runs SQL, the stage keeps its admission until then).
#[test]
fn jobs_test_publication_error_after_pointer_replace_recovers_without_second_sql_execution() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let id = s(at(&info, &["data_id"]));
    let m = fx.stage(&info, SQL);
    let exec = result(&m);
    let candidate = digest(&m.database());
    {
        let _hooks = publish_error_after_replace();
        reason("receipt_publication_failed", fx.store.promote(&m, &exec, None));
    }
    reason("data_busy", DataStore::new(&fx.project).unwrap().rollback(&id, None));
    let recovered = fx.store.recover_promotion(&m).unwrap();
    assert_eq!(digest(&m.database()), candidate);
    assert_eq!(int(at(&recovered, &["generation"])), 2);
    reason("invalid_stage", fx.store.recover_promotion(&m));
    // Recover before any publication: promotion_not_published, then promote works.
    let info2 = fx.store.inspect(&id).unwrap();
    let m2 = fx.stage(&info2, "SELECT 1;");
    reason("promotion_not_published", fx.store.recover_promotion(&m2));
}

/// test_developer_data_workspace.py::test_cancel_before_final_promotion_keeps_current_and_first_retry_commits
#[test]
fn workspace_test_cancel_before_final_promotion_keeps_current_and_first_retry_commits() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let id = s(at(&info, &["data_id"]));
    let m = fx.stage(&info, SQL);
    let exec = result(&m);
    let event = ev(true);
    reason("cancelled", fx.store.promote(&m, &exec, Some(&event)));
    assert!(py_eq(&fx.store.inspect(&id).unwrap(), &info));
    event.store(false, Ordering::SeqCst);
    assert_eq!(int(at(&fx.store.promote(&m, &exec, Some(&event)).unwrap(), &["current", "user_version"])), 2);
}

/// test_developer_data_workspace.py::test_repeated_stage_checks_leave_version_one_then_single_final_promotion_replays
#[test]
fn workspace_test_repeated_stage_checks_leave_version_one_then_single_final_promotion_replays() {
    let mut fx = Fx::new();
    let info = fx.imported();
    let id = s(at(&info, &["data_id"]));
    let first = fx.stage(&info, SQL);
    let first_proof = fx.store.verify_stage(&first, &result(&first), None).unwrap();
    fx.store.discard(&first).unwrap();
    assert!(first.database().exists()); // failure/check evidence intentionally retained
    let second = fx.stage(&info, SQL);
    let exec = result(&second);
    assert_ne!(first.database(), second.database());
    assert!(py_eq(&first_proof, &fx.store.verify_stage(&second, &exec, None).unwrap()));
    assert_eq!(int(at(&fx.store.inspect(&id).unwrap(), &["current", "user_version"])), 1);
    let promoted = fx.store.promote(&second, &exec, None).unwrap();
    assert!(py_eq(&fx.store.promote(&second, &exec, None).unwrap(), &promoted));
    assert_eq!(int(at(&fx.store.inspect(&id).unwrap(), &["generation"])), 2);
}

/// The build matches CPython's SQLite: version and every behaviour-relevant compile option.
#[test]
fn compile_options_match_the_app_python() {
    assert_eq!(crate::db::sqlite_version(), "3.53.1");
    let (missing, extra) = crate::sqlite_build::mismatch();
    assert!(
        missing.is_empty() && extra.is_empty(),
        "build libsqlite3-sys with LIBSQLITE3_FLAGS=\"{}\"; missing {missing:?}, extra {extra:?}",
        crate::sqlite_build::LIBSQLITE3_FLAGS
    );
}

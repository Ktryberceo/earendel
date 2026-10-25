//! `Migration` and `DataStore`: import, receipts, locks, prepare/verify/promote/recover/
//! discard/rollback.

use std::collections::HashMap;
use std::ffi::OsString;
use std::path::{Path, PathBuf};
use std::sync::atomic::AtomicBool;
use std::sync::{Arc, Mutex, MutexGuard};

use num_bigint::BigInt;
use pycompat::pyre;
use rustix::fs::{Mode, OFlags};

use crate::fsx::{self, cancel, Identity, Lock};
use crate::inspect::inspect_database;
use crate::pyjson::{self, py_eq, LoadError, Val};
use crate::pypath::PyPath;
use crate::{hash, DataError, MAX_DB_BYTES, MAX_SQL_BYTES, RUNNER_SHA256};

fn is_id(text: &str) -> bool {
    pyre!(r"data-[0-9a-f]{32}\Z").is_fullmatch(text)
}

fn is_version_file(text: &str) -> bool {
    pyre!(r"version-[0-9a-f]{32}\.sqlite\Z").is_fullmatch(text)
}

fn is_hex64(value: &Val) -> bool {
    value.as_str().is_some_and(|s| pyre!("[0-9a-f]{64}").is_fullmatch(s))
}

#[derive(Debug)]
struct Fields {
    token: String,
    directory: PyPath,
    database: PyPath,
    sql: PyPath,
    data_id: String,
    base_version: i64,
    input_sha256: String,
    sql_sha256: String,
}

/// Host capability. Never construct one from a model/request payload. Identity matters: a
/// store accepts only the exact capability it handed out (`stage['capability'] is migration`).
#[derive(Debug)]
pub struct Migration(Arc<Fields>);

impl Migration {
    pub fn token(&self) -> &str {
        &self.0.token
    }
    pub fn directory(&self) -> PathBuf {
        self.0.directory.to_path_buf()
    }
    pub fn database(&self) -> PathBuf {
        self.0.database.to_path_buf()
    }
    pub fn sql(&self) -> PathBuf {
        self.0.sql.to_path_buf()
    }
    pub fn data_id(&self) -> &str {
        &self.0.data_id
    }
    pub fn base_version(&self) -> i64 {
        self.0.base_version
    }
    pub fn input_sha256(&self) -> &str {
        &self.0.input_sha256
    }
    pub fn sql_sha256(&self) -> &str {
        &self.0.sql_sha256
    }

    /// The sandboxed command: `earendel-migrate DATABASE SQL INPUT_SHA256 SQL_SHA256 VERSION`
    /// (the argv of `python -I -B -c RUNNER_SOURCE ...` without the interpreter part).
    pub fn argv(&self, runner: &Path) -> Vec<OsString> {
        vec![
            runner.as_os_str().to_owned(),
            self.0.database.to_os_string(),
            self.0.sql.to_os_string(),
            self.0.input_sha256.clone().into(),
            self.0.sql_sha256.clone().into(),
            self.0.base_version.to_string().into(),
        ]
    }

    /// `copy.copy(migration)`: equal fields, a different object (tests only).
    #[cfg(test)]
    pub(crate) fn forged_copy(&self) -> Migration {
        let f = &self.0;
        Migration(Arc::new(Fields {
            token: f.token.clone(),
            directory: f.directory.clone(),
            database: f.database.clone(),
            sql: f.sql.clone(),
            data_id: f.data_id.clone(),
            base_version: f.base_version,
            input_sha256: f.input_sha256.clone(),
            sql_sha256: f.sql_sha256.clone(),
        }))
    }
}

/// `run_stage_for_test`: the real on-disk runner in-process; not a sandbox qualification.
pub fn run_stage_for_test(migration: &Migration, cancel_event: Option<&AtomicBool>, seconds: f64) -> Val {
    crate::runner::run(
        migration.0.database.to_os_string().as_os_str(),
        migration.0.sql.to_os_string().as_os_str(),
        &migration.0.input_sha256,
        &migration.0.sql_sha256,
        &BigInt::from(migration.0.base_version),
        cancel_event,
        seconds,
    )
}

/// What a successful prepare produced before admission is recorded.
type Staged = (Arc<Fields>, String, Val, [i128; 5], Identity);

struct Stage {
    capability: Arc<Fields>,
    /// Held for admission; dropping the stage closes it (`os.close(stage['lock'])`).
    #[allow(dead_code)]
    lock: Lock,
    receipt_sha256: String,
    receipt: Val,
    database_identity: [i128; 5],
    sql_identity: Identity,
    pending_receipt: Option<Val>,
}

#[derive(Default)]
struct State {
    stages: HashMap<String, Stage>,
    finished: HashMap<String, (Arc<Fields>, Val)>,
}

pub struct DataStore {
    workspace_root: PyPath,
    root: PyPath,
    guard: Mutex<State>,
}

fn reference_meta(reference: &Val) -> Val {
    reference.get("metadata").cloned().unwrap_or(Val::Null)
}

impl DataStore {
    /// Workspace selection/ownership and stopped API are root's responsibility.
    pub fn new(workspace_root: impl AsRef<Path>) -> Result<DataStore, DataError> {
        let root = PyPath::from(workspace_root.as_ref());
        let (parent, name) = fsx::parent(&root)?;
        let fd = rustix::fs::openat(&parent, name.as_slice(), OFlags::RDONLY | OFlags::DIRECTORY | OFlags::NOFOLLOW | OFlags::CLOEXEC, Mode::empty())
            .map_err(|_| DataError("unsafe_directory"))?;
        let info = rustix::fs::fstat(&fd).map_err(|_| DataError("unsafe_directory"))?;
        if info.st_uid != fsx::getuid() {
            return Err(DataError("unsafe_directory"));
        }
        drop((fd, parent));
        let internal = fsx::directory(&root.join(".earendel"), true)?;
        let data = fsx::directory(&internal.join("data"), true)?;
        Ok(DataStore { workspace_root: root, root: data, guard: Mutex::new(State::default()) })
    }

    pub fn root(&self) -> PathBuf {
        self.root.to_path_buf()
    }

    fn state(&self) -> MutexGuard<'_, State> {
        self.guard.lock().unwrap_or_else(|e| e.into_inner())
    }

    fn area(&self, data_id: &str) -> Result<PyPath, DataError> {
        if !is_id(data_id) {
            return Err(DataError("invalid_data_id"));
        }
        fsx::directory(&self.root.join(data_id), false)
    }

    fn receipt(&self, area: &PyPath) -> Result<(Val, String, Identity), DataError> {
        let (raw, identity) = fsx::read(&area.join("receipt.json"), 128 * 1024, true, false, None)?;
        let receipt = match pyjson::loads_bytes(&raw) {
            Ok(v) => v,
            Err(LoadError::Recursion) => return Err(DataError("RecursionError")),
            Err(LoadError::Value) => return Err(DataError("invalid_receipt")),
        };
        let area_name = area.name_str();
        let valid = || -> bool {
            const KEYS: [&str; 7] = ["format", "data_id", "generation", "original_sha256", "current", "previous", "migration"];
            if !receipt.key_set_is(&KEYS)
                || !py_eq(receipt.get("format").unwrap(), &Val::int(1))
                || receipt.get("data_id").and_then(Val::as_str) != Some(area_name.as_str())
                || !receipt.get("generation").and_then(Val::as_exact_int).is_some_and(|g| *g >= BigInt::from(1))
                || !is_hex64(receipt.get("original_sha256").unwrap())
            {
                return false;
            }
            for key in ["current", "previous"] {
                let reference = receipt.get(key).unwrap();
                if reference.is_none() {
                    continue;
                }
                if !reference.key_set_is(&["file", "metadata"])
                    || !reference.get("file").and_then(Val::as_str).is_some_and(is_version_file)
                {
                    return false;
                }
                let file = reference.get("file").and_then(Val::as_str).unwrap();
                // DataError is a ValueError and TypeError is caught too: the receipt is invalid.
                let Ok((metadata, _)) = inspect_database(&area.join(file)) else {
                    return false;
                };
                if !py_eq(&metadata, &reference_meta(reference)) {
                    return false;
                }
            }
            if receipt.get("current").unwrap().is_none() {
                return false;
            }
            let migration = receipt.get("migration").unwrap();
            if !migration.is_none() {
                const MKEYS: [&str; 5] = ["data_id", "base_version", "input_sha256", "sql_sha256", "runner_sha256"];
                if !migration.key_set_is(&MKEYS)
                    || migration.get("data_id").and_then(Val::as_str) != Some(area_name.as_str())
                    || !migration
                        .get("base_version")
                        .and_then(Val::as_exact_int)
                        .is_some_and(|v| *v >= BigInt::from(0) && *v < BigInt::from(2147483647))
                    || ["input_sha256", "sql_sha256", "runner_sha256"].iter().any(|k| !is_hex64(migration.get(k).unwrap()))
                {
                    return false;
                }
            }
            true
        };
        if !valid() {
            return Err(DataError("invalid_receipt"));
        }
        Ok((receipt, hash(&raw), identity))
    }

    fn inspect_locked(&self, data_id: &str) -> Result<Val, DataError> {
        let (receipt, _, _) = self.receipt(&self.area(data_id)?)?;
        let previous = receipt.get("previous").unwrap();
        Ok(Val::dict(vec![
            ("data_id", Val::str(data_id)),
            ("generation", receipt.get("generation").unwrap().clone()),
            ("original_sha256", receipt.get("original_sha256").unwrap().clone()),
            ("current", reference_meta(receipt.get("current").unwrap())),
            ("previous", if previous.truthy() { reference_meta(previous) } else { Val::Null }),
            ("migration", receipt.get("migration").unwrap().clone()),
        ]))
    }

    pub fn inspect(&self, data_id: &str) -> Result<Val, DataError> {
        let _state = self.state();
        self.inspect_locked(data_id)
    }

    /// Caller must have explicit native authorization AND closed-file proof.
    pub fn import_selected(&self, source: impl AsRef<Path>, closed_confirmed: bool, cancel_event: Option<&AtomicBool>) -> Result<Val, DataError> {
        if !closed_confirmed {
            return Err(DataError("closed_source_required"));
        }
        let source = PyPath::from(source.as_ref());
        let _state = self.state();
        cancel(cancel_event)?;
        let (raw, source_identity) = fsx::read(&source, MAX_DB_BYTES, false, true, cancel_event)?;
        let data_id = format!("data-{}", fsx::uuid4_hex());
        let area = fsx::directory(&self.root.join(&data_id), true)?;
        let version_name = format!("version-{}.sqlite", fsx::uuid4_hex());
        let version_path = area.join(&version_name);
        fsx::write_new(&version_path, &raw)?;
        let (metadata, _) = inspect_database(&version_path)?;
        let (again, identity) = fsx::read(&source, MAX_DB_BYTES, false, true, cancel_event)?;
        if again != raw || identity != source_identity {
            return Err(DataError("file_changed"));
        }
        cancel(cancel_event)?;
        let receipt = Val::dict(vec![
            ("format", Val::int(1)),
            ("data_id", Val::str(&data_id)),
            ("generation", Val::int(1)),
            ("original_sha256", Val::str(hash(&raw))),
            ("current", Val::dict(vec![("file", Val::str(version_name)), ("metadata", metadata)])),
            ("previous", Val::Null),
            ("migration", Val::Null),
        ]);
        fsx::publish(&area.join("receipt.json"), &receipt, cancel_event)?;
        self.inspect_locked(&data_id)
    }

    /// Prepare only. Root freezes SQL from source and owns expected_version. `sql` is `None`
    /// for a value Python could not encode as UTF-8 (a lone surrogate) or that is not a str.
    pub fn prepare_migration(
        &self,
        data_id: &str,
        sql: Option<&str>,
        private_dir: impl AsRef<Path>,
        expected_version: i64,
        cancel_event: Option<&AtomicBool>,
    ) -> Result<Migration, DataError> {
        let mut state = self.state();
        cancel(cancel_event)?;
        let sql_raw = sql.unwrap_or("").as_bytes();
        if sql_raw.is_empty() || sql_raw.len() as u64 > MAX_SQL_BYTES {
            return Err(DataError("invalid_migration"));
        }
        let area = self.area(data_id)?;
        let lock = fsx::lock(&area)?;
        let private_dir = PyPath::from(private_dir.as_ref());
        let staged = || -> Result<Staged, DataError> {
            let (receipt, receipt_hash, _) = self.receipt(&area)?;
            let current_version = receipt.get("current").and_then(|c| c.get("metadata")).and_then(|m| m.get("user_version")).unwrap();
            if !py_eq(current_version, &Val::int(expected_version)) {
                return Err(DataError("version_changed"));
            }
            let private = fsx::directory(&private_dir, false)?;
            // No data stage can be placed inside source or the persistent store.
            let tmp = self.workspace_root.join(".earendel-tmp");
            if (private == self.workspace_root || private.has_parent(&self.workspace_root))
                && !(private.has_parent(&tmp) || private == tmp)
            {
                return Err(DataError("unsafe_stage"));
            }
            let directory = fsx::directory(&private.join(format!("data-stage-{}", fsx::uuid4_hex())), true)?;
            let database = directory.join("candidate.sqlite");
            let sql_path = directory.join("migration.sql");
            let current_file = receipt.get("current").and_then(|c| c.get("file")).and_then(Val::as_str).unwrap();
            let (raw, _) = fsx::read(&area.join(current_file), MAX_DB_BYTES, true, true, cancel_event)?;
            fsx::write_new(&database, &raw)?;
            fsx::write_new(&sql_path, sql_raw)?;
            let (_, db_identity) = fsx::read(&database, MAX_DB_BYTES, true, true, None)?;
            let (_, sql_identity) = fsx::read(&sql_path, MAX_SQL_BYTES, true, false, None)?;
            cancel(cancel_event)?;
            let fields = Arc::new(Fields {
                token: fsx::uuid4_hex(),
                directory,
                database,
                sql: sql_path,
                data_id: data_id.to_string(),
                base_version: expected_version,
                input_sha256: hash(&raw),
                sql_sha256: hash(sql_raw),
            });
            Ok((fields, receipt_hash, receipt, db_identity.object(), sql_identity))
        };
        // On any error the lock is dropped (closed) before the error propagates.
        let (fields, receipt_sha256, receipt, database_identity, sql_identity) = staged()?;
        state.stages.insert(
            fields.token.clone(),
            Stage {
                capability: fields.clone(),
                lock,
                receipt_sha256,
                receipt,
                database_identity,
                sql_identity,
                pending_receipt: None,
            },
        );
        Ok(Migration(fields))
    }

    fn stage<'s>(state: &'s mut State, migration: &Migration) -> Result<&'s mut Stage, DataError> {
        match state.stages.get_mut(&migration.0.token) {
            Some(stage) if Arc::ptr_eq(&stage.capability, &migration.0) => Ok(stage),
            _ => Err(DataError("invalid_stage")),
        }
    }

    /// Read-only final-stage proof. Requires already reaped sandbox result.
    pub fn verify_stage(&self, migration: &Migration, execution: &Val, cancel_event: Option<&AtomicBool>) -> Result<Val, DataError> {
        let mut state = self.state();
        self.verify_locked(&mut state, migration, execution, cancel_event)
    }

    fn verify_locked(&self, state: &mut State, migration: &Migration, execution: &Val, cancel_event: Option<&AtomicBool>) -> Result<Val, DataError> {
        let stage = Self::stage(state, migration)?;
        cancel(cancel_event)?;
        let get = |key: &str| execution.get(key).cloned().unwrap_or(Val::Null);
        if !matches!(execution, Val::Dict(_))
            || !matches!(get("ok"), Val::Bool(true))
            || !py_eq(&get("exit_code"), &Val::int(0))
            || get("cancelled").truthy()
            || get("timed_out").truthy()
        {
            return Err(DataError("migration_execution_failed"));
        }
        let f = &migration.0;
        let report = (|| -> Option<Val> {
            let stdout = execution.get("stdout")?.as_str()?;
            let report = match pyjson::loads_str(stdout) {
                Ok(report) => report,
                Err(LoadError::Recursion) => return Some(Val::str("RecursionError")),
                Err(LoadError::Value) => return None,
            };
            const KEYS: [&str; 5] = ["ok", "input_sha256", "sql_sha256", "output_sha256", "user_version"];
            let ok = report.key_set_is(&KEYS)
                && matches!(report.get("ok"), Some(Val::Bool(true)))
                && py_eq(report.get("input_sha256")?, &Val::str(&f.input_sha256))
                && py_eq(report.get("sql_sha256")?, &Val::str(&f.sql_sha256))
                && report.get("user_version")?.as_exact_int().is_some_and(|v| *v == BigInt::from(f.base_version) + 1);
            ok.then_some(report)
        })();
        let report = report.ok_or(DataError("invalid_runner_report"))?;
        if report.as_str() == Some("RecursionError") {
            return Err(DataError("RecursionError"));
        }
        let (sql, sql_identity) = fsx::read(&f.sql, MAX_SQL_BYTES, true, false, None)?;
        let (metadata, identity) = inspect_database(&f.database)?;
        let (_, receipt_hash, _) = self.receipt(&self.area(&f.data_id)?)?;
        if sql_identity != stage.sql_identity
            || hash(&sql) != f.sql_sha256
            || identity.object() != stage.database_identity
            || receipt_hash != stage.receipt_sha256
            || !py_eq(metadata.get("sha256").unwrap(), report.get("output_sha256").unwrap())
            || !py_eq(metadata.get("user_version").unwrap(), &Val::Int(BigInt::from(f.base_version) + 1))
        {
            return Err(DataError("binding_changed"));
        }
        cancel(cancel_event)?;
        Ok(Val::dict(vec![
            ("data_id", Val::str(&f.data_id)),
            ("base_version", Val::int(f.base_version)),
            ("input_sha256", Val::str(&f.input_sha256)),
            ("sql_sha256", Val::str(&f.sql_sha256)),
            ("runner_sha256", Val::str(RUNNER_SHA256)),
            ("candidate", metadata),
        ]))
    }

    /// One explicit final promotion; same capability replay is idempotent.
    pub fn promote(&self, migration: &Migration, execution: &Val, cancel_event: Option<&AtomicBool>) -> Result<Val, DataError> {
        let mut state = self.state();
        if let Some((capability, result)) = state.finished.get(&migration.0.token) {
            if !Arc::ptr_eq(capability, &migration.0) {
                return Err(DataError("invalid_stage"));
            }
            return Ok(result.clone());
        }
        let proof = self.verify_locked(&mut state, migration, execution, cancel_event)?;
        Self::stage(&mut state, migration)?;
        let f = &migration.0;
        let area = self.area(&f.data_id)?;
        let candidate = proof.get("candidate").unwrap().clone();
        let (raw, _) = fsx::read(&f.database, MAX_DB_BYTES, true, true, cancel_event)?;
        if !py_eq(&Val::str(hash(&raw)), candidate.get("sha256").unwrap()) {
            return Err(DataError("binding_changed"));
        }
        let new_name = format!("version-{}.sqlite", fsx::uuid4_hex());
        let new_path = area.join(&new_name);
        fsx::write_new(&new_path, &raw)?;
        let (metadata, _) = inspect_database(&new_path)?;
        if !py_eq(&metadata, &candidate) {
            return Err(DataError("binding_changed"));
        }
        cancel(cancel_event)?;
        let stage = Self::stage(&mut state, migration)?;
        let mut updated = stage.receipt.clone();
        let generation = stage.receipt.get("generation").and_then(Val::as_exact_int).unwrap() + 1;
        updated.set("generation", Val::Int(generation));
        updated.set("current", Val::dict(vec![("file", Val::str(new_name)), ("metadata", metadata)]));
        updated.set("previous", stage.receipt.get("current").unwrap().clone());
        let mut binding = proof.clone();
        if let Val::Dict(pairs) = &mut binding {
            pairs.retain(|(k, _)| k != "candidate");
        }
        updated.set("migration", binding);
        // Atomic pointer publication is the commit boundary. A late Stop
        // does not retroactively turn a durable commit into a failed action.
        stage.pending_receipt = Some(updated.clone());
        fsx::publish(&area.join("receipt.json"), &updated, cancel_event)?;
        let result = self.inspect_locked(&f.data_id)?;
        state.finished.insert(f.token.clone(), (f.clone(), result.clone()));
        Self::discard_locked(&mut state, migration)?;
        Ok(result)
    }

    /// Resolve a publication error AFTER pointer replace; never redo SQL.
    ///
    /// Call inspect first to report the actual state. If the pointer remained
    /// old, this fails with promotion_not_published; promote can retry instead.
    pub fn recover_promotion(&self, migration: &Migration) -> Result<Val, DataError> {
        let mut state = self.state();
        let stage = Self::stage(&mut state, migration)?;
        let Some(expected) = stage.pending_receipt.clone() else {
            return Err(DataError("promotion_not_published"));
        };
        let original = stage.receipt.clone();
        let f = &migration.0;
        let area = self.area(&f.data_id)?;
        let (receipt, _, _) = self.receipt(&area)?;
        if py_eq(&receipt, &original) {
            return Err(DataError("promotion_not_published"));
        }
        if !py_eq(&receipt, &expected) {
            return Err(DataError("binding_changed"));
        }
        fsx::fsync_parent(&area.join("receipt.json"))?;
        let result = self.inspect_locked(&f.data_id)?;
        state.finished.insert(f.token.clone(), (f.clone(), result.clone()));
        Self::discard_locked(&mut state, migration)?;
        Ok(result)
    }

    fn discard_locked(state: &mut State, migration: &Migration) -> Result<(), DataError> {
        Self::stage(state, migration)?;
        state.stages.remove(&migration.0.token); // dropping the Stage closes its lock
        Ok(())
    }

    /// Release admission; retain stage bytes for failure evidence/recovery.
    pub fn discard(&self, migration: &Migration) -> Result<(), DataError> {
        let mut state = self.state();
        Self::discard_locked(&mut state, migration)
    }

    /// Host-authorized return to previous pointer; both versions survive.
    pub fn rollback(&self, data_id: &str, cancel_event: Option<&AtomicBool>) -> Result<Val, DataError> {
        let _state = self.state();
        let area = self.area(data_id)?;
        let _lock = fsx::lock(&area)?;
        let (receipt, _, _) = self.receipt(&area)?;
        if receipt.get("previous").unwrap().is_none() {
            return Err(DataError("previous_unavailable"));
        }
        cancel(cancel_event)?;
        let mut updated = receipt.clone();
        let generation = receipt.get("generation").and_then(Val::as_exact_int).unwrap() + 1;
        updated.set("generation", Val::Int(generation));
        updated.set("current", receipt.get("previous").unwrap().clone());
        updated.set("previous", receipt.get("current").unwrap().clone());
        updated.set("migration", Val::Null);
        fsx::publish(&area.join("receipt.json"), &updated, cancel_event)?;
        self.inspect_locked(data_id)
    }
}

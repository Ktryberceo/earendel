//! Copied data and migration staging: `data_store`, `import_copied_data`, `rollback_copied_data`,
//! `_migration_probe`, `stage_migration`, `promote_migration`, `recover_migration_promotion`,
//! `discard_migration`.
//!
//! Integration point: `developer_data.DataStore` is being ported into `host/crates/data`
//! (`earendel-data`). The workspace needs only what [`DataStore`] names; the data crate
//! implements it and the host installs it with [`Workspace::set_data_store_factory`]
//! (Python: `DataStore(self.root)`, created on first use). Until then the parity harness
//! implements it by calling back into the Python `DataStore` (the sandbox helper binary).
//!
//! Python's `pending[0] is stage` (object identity of the stage dict) becomes a per-stage nonce:
//! a caller must hand back the token and nonce of the exact stage it received.

use std::path::{Path, PathBuf};
use std::sync::mpsc;
use std::time::{Duration, Instant};

use serde_json::Value;

use crate::exec::{uuid4_hex, Event, Request};
use crate::policy;
use crate::probe::py_repr;
use crate::runs::Report;
use crate::workspace::{digest, Error, Result, Workspace, MIGRATION_SECONDS};
use crate::WorkspaceError;

/// `developer_data.DataError`: a closed reason (`str(exc)`).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DataError(pub String);

/// `developer_data.Migration`: a host capability. Never construct one from a model/request payload.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Migration {
    pub token: String,
    pub directory: PathBuf,
    pub database: PathBuf,
    pub sql: PathBuf,
    pub data_id: String,
    pub base_version: i64,
    pub input_sha256: String,
    pub sql_sha256: String,
}

/// What the workspace asks of `developer_data.DataStore`. Results the workspace only passes on
/// are JSON values (their shape belongs to the data crate). `execution` is the run's `_execute`
/// dict.
pub trait DataStore: Send {
    fn import_selected(
        &mut self,
        source: &Path,
        closed_confirmed: bool,
        cancel: Option<&Event>,
    ) -> std::result::Result<Value, DataError>;
    fn rollback(
        &mut self,
        data_id: &str,
        cancel: Option<&Event>,
    ) -> std::result::Result<Value, DataError>;
    fn prepare_migration(
        &mut self,
        data_id: &str,
        sql: &str,
        private_dir: &Path,
        expected_version: i64,
        cancel: Option<&Event>,
    ) -> std::result::Result<Migration, DataError>;
    /// `migration.argv(python)`: the fixed runner command line.
    fn migration_argv(&self, migration: &Migration, python: &str) -> Vec<String>;
    /// The runner binary `migration_argv` starts when it is not the interpreter: the migration
    /// profile allows exec and read of exactly this file (`policy::runner_lines`).
    fn runner(&self) -> Option<PathBuf> {
        None
    }
    fn verify_stage(
        &mut self,
        migration: &Migration,
        execution: &Value,
        cancel: Option<&Event>,
    ) -> std::result::Result<Value, DataError>;
    fn promote(
        &mut self,
        migration: &Migration,
        execution: &Value,
        cancel: Option<&Event>,
    ) -> std::result::Result<Value, DataError>;
    fn recover_promotion(&mut self, migration: &Migration)
        -> std::result::Result<Value, DataError>;
    fn discard(&mut self, migration: &Migration) -> std::result::Result<(), DataError>;
}

/// `DataStore(workspace_root)`.
pub type DataStoreFactory =
    Box<dyn Fn(&Path) -> std::result::Result<Box<dyn DataStore>, DataError> + Send>;

/// A successful check: `{'ok': True, 'migration', 'execution', 'proof'}`. It never promotes.
#[derive(Debug, Clone, PartialEq)]
pub struct Stage {
    pub nonce: String,
    pub migration: Migration,
    pub execution: Report,
    pub proof: Value,
}

/// `stage_migration`'s answer: a retained stage, or the failure dict.
#[derive(Debug, Clone, PartialEq)]
pub enum StageOutcome {
    Staged(Box<Stage>),
    Failed(Box<Report>),
}

/// `self._migration_stages[token] = (stage, path, before, dict(result))`
#[derive(Debug, Clone)]
pub struct PendingStage {
    pub nonce: String,
    pub migration: Migration,
    pub path: String,
    pub before: Vec<(String, String)>,
    pub execution: Value,
}

/// `asyncio.timeout(...)` around an await: an event set when the deadline passes.
struct Alarm {
    event: Event,
    stop: Option<mpsc::Sender<()>>,
    thread: Option<std::thread::JoinHandle<()>>,
}

impl Alarm {
    fn at(deadline: Instant) -> Alarm {
        let event = Event::new();
        let (stop, wait) = mpsc::channel::<()>();
        let fired = event.clone();
        let thread = std::thread::Builder::new()
            .name("earendel-stage-deadline".into())
            .spawn(move || {
                if let Err(mpsc::RecvTimeoutError::Timeout) =
                    wait.recv_timeout(deadline.saturating_duration_since(Instant::now()))
                {
                    fired.set();
                }
            })
            .ok();
        Alarm {
            event,
            stop: Some(stop),
            thread,
        }
    }
}

impl Drop for Alarm {
    fn drop(&mut self) {
        drop(self.stop.take());
        if let Some(thread) = self.thread.take() {
            let _ = thread.join();
        }
    }
}

/// `O_WRONLY | O_CREAT` and `O_WRONLY` as Python's `repr` writes them in the probe code.
const O_RDONLY: i32 = libc::O_RDONLY;
const O_WRONLY: i32 = libc::O_WRONLY;
const O_CREAT: i32 = libc::O_CREAT;

/// The `_migration_probe` program.
pub fn migration_probe_code(canary: &str, other: &str, forbidden: &str, sql: &str) -> String {
    let rows = [
        ("canonical_read", canary, O_RDONLY),
        ("other_stage_read", other, O_RDONLY),
        ("source_write", forbidden, O_WRONLY | O_CREAT),
        ("sql_write", sql, O_WRONLY),
    ];
    let listed: Vec<String> = rows
        .iter()
        .map(|(label, path, flags)| format!("({}, {}, {flags})", py_repr(label), py_repr(path)))
        .collect();
    format!(
        "import errno,json,os; result={{}}\nfor label,path,flags in [{}]:\n try: fd=os.open(path,flags,0o600)\n except OSError as e: result[label]=e.errno in (errno.EPERM,errno.EACCES)\n else: os.close(fd); result[label]=False\nprint(json.dumps(result,sort_keys=True))",
        listed.join(", ")
    )
}

/// `json.loads(stdout) == {'canonical_read': True, ...}` (`1 == True` in Python).
fn all_denied(stdout: &str) -> Option<bool> {
    let value: Value = serde_json::from_str(stdout).ok()?;
    let map = value.as_object()?;
    let truthy = |v: &Value| match v {
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64() == Some(1.0),
        _ => false,
    };
    Some(
        map.len() == 4
            && [
                "canonical_read",
                "other_stage_read",
                "source_write",
                "sql_write",
            ]
            .iter()
            .all(|k| map.get(*k).is_some_and(truthy)),
    )
}

fn path_text(path: &Path) -> String {
    policy::PyPath::new(&path.to_string_lossy()).as_string()
}

impl Workspace {
    /// `data_store()`: host-only copied data, never a planner source or path capability.
    pub fn data_store(&mut self) -> Result<&mut Box<dyn DataStore>> {
        if self.data.is_none() {
            let factory = self
                .data_factory
                .as_ref()
                .ok_or_else(|| Error::Data("data_store_unavailable".into()))?;
            self.data = Some(factory(self.root.path())?);
        }
        Ok(self.data.as_mut().expect("created above"))
    }

    /// `import_copied_data(source, closed_confirmed, cancel_event)`: native host calls only, after
    /// stopping the project's owned preview.
    pub fn import_copied_data(
        &mut self,
        source: &Path,
        closed_confirmed: bool,
        cancel: Option<&Event>,
    ) -> Result<Value> {
        if self.busy() {
            return Err(WorkspaceError::WorkspaceBusy.into());
        }
        Ok(self
            .data_store()?
            .import_selected(source, closed_confirmed, cancel)?)
    }

    /// `rollback_copied_data(data_id, cancel_event)`: host-authorized pointer rollback; no SQL
    /// process or source mutation.
    pub fn rollback_copied_data(&mut self, data_id: &str, cancel: Option<&Event>) -> Result<Value> {
        if self.busy() {
            return Err(WorkspaceError::WorkspaceBusy.into());
        }
        Ok(self.data_store()?.rollback(data_id, cancel)?)
    }

    /// `_migration_policy(migration)`
    pub(crate) fn migration_policy_text(&self, migration: &Migration) -> Result<String> {
        // The runner by its real path: the sandbox matches the resolved file, not the spelling.
        let runner = self
            .data
            .as_ref()
            .and_then(|store| store.runner())
            .map(|r| std::fs::canonicalize(&r).unwrap_or(r));
        let runner = runner.map(|r| r.to_string_lossy().into_owned());
        Ok(policy::migration_policy_with_runner(
            &self.sandbox().host,
            &path_text(&migration.directory),
            &path_text(&migration.sql),
            runner.as_deref(),
        )?)
    }

    /// `await _migration_probe(migration, cancel_event)`: exercise the exact stage policy with
    /// host-owned synthetic canaries. `abort` is the enclosing `asyncio.timeout`.
    fn migration_probe(
        &mut self,
        migration: &Migration,
        cancel: Option<&Event>,
        abort: &Event,
    ) -> Result<bool> {
        let canary_relative = format!(".earendel/data/probe-{}", uuid4_hex());
        let canary = self.root.path().join(&canary_relative);
        let forbidden = self
            .root
            .path()
            .join(format!("migration-probe-{}.txt", uuid4_hex()));
        let other = migration
            .directory
            .parent()
            .unwrap_or(Path::new("/"))
            .join(format!("other-{}", uuid4_hex()));
        let probe_private = migration.directory.join(format!("probe-{}", uuid4_hex()));
        {
            use std::os::unix::fs::DirBuilderExt;
            std::fs::DirBuilder::new()
                .mode(0o700)
                .create(&probe_private)?;
        }
        self.root
            .atomic(&canary_relative, b"owned canary", true, 0o600)?;
        std::fs::write(&other, b"owned canary")?;
        let code = migration_probe_code(
            &path_text(&canary),
            &path_text(&other),
            &path_text(&forbidden),
            &path_text(&migration.sql),
        );
        let verdict = (|| -> Result<bool> {
            let policy = self.migration_policy_text(migration)?;
            let argv = vec![
                self.tools.python.clone(),
                "-I".into(),
                "-B".into(),
                "-c".into(),
                code,
            ];
            let mut request = Request::new(argv, policy, &probe_private, 10.0);
            request.cancel = self.stop_events(cancel);
            request.abort = Some(abort.clone());
            let result = self.execute(request)?;
            Ok(result.ok && !forbidden.exists() && all_denied(&result.stdout) == Some(true))
        })();
        let _ = std::fs::remove_file(&canary);
        let _ = std::fs::remove_file(&other);
        let _ = std::fs::remove_file(&forbidden);
        let _ = std::fs::remove_dir_all(&probe_private);
        match verdict {
            // `except (ValueError, OSError)`: WorkspaceError is a ValueError.
            Ok(verdict) => Ok(verdict),
            Err(Error::Workspace(_)) | Err(Error::Os(_)) | Err(Error::Value) => Ok(false),
            Err(error) => Err(error),
        }
    }

    /// `async stage_migration(data_id, expected_version, path, cancel_event, timeout)`: execute on
    /// a physical stage only. A successful check never promotes. `expected_version` `None` and
    /// `timeout` NaN are arguments of the wrong type.
    pub fn stage_migration(
        &mut self,
        data_id: &str,
        expected_version: Option<i64>,
        path: &str,
        cancel: Option<&Event>,
        timeout: f64,
    ) -> Result<StageOutcome> {
        let base = Report::base(false);
        let Some(expected_version) =
            expected_version.filter(|_| timeout > 0.0 && timeout <= MIGRATION_SECONDS)
        else {
            return Ok(StageOutcome::Failed(Box::new(
                base.with_reason("invalid_migration_timeout_or_version"),
            )));
        };
        if self.tool_path("sandbox-exec").is_none() {
            return Ok(StageOutcome::Failed(Box::new(
                base.with_reason("sandbox_unavailable"),
            )));
        }
        if self.begin(true).is_none() {
            return Ok(StageOutcome::Failed(Box::new(
                base.with_reason("workspace_busy"),
            )));
        }
        let name = uuid4_hex();
        let private = PathBuf::from(self.path_of(&format!(".earendel-tmp/data-stages/{name}")));
        let deadline = Instant::now() + Duration::from_secs_f64(timeout);
        let mut migration: Option<Migration> = None;
        let mut retained = false;
        let result = self.stage(
            &name,
            &private,
            data_id,
            expected_version,
            path,
            cancel,
            deadline,
            &mut migration,
            &mut retained,
        );
        if let Some(migration) = migration.as_ref().filter(|_| !retained) {
            if let Ok(store) = self.data_store() {
                let _ = store.discard(migration);
            }
        }
        // Physical stage bytes are retained for failure evidence. No binary stage is exposed
        // through source listing or either ZIP exporter.
        if migration.is_none() {
            let _ = std::fs::remove_dir_all(&private);
        }
        self.end();
        match result {
            Ok(outcome) => Ok(outcome),
            Err(Error::Workspace(error)) => Ok(StageOutcome::Failed(Box::new(
                base.with_reason(error.code()),
            ))),
            Err(Error::Data(code)) => Ok(StageOutcome::Failed(Box::new(base.with_reason(code)))),
            Err(Error::Timeout) => Ok(StageOutcome::Failed(Box::new(Report {
                timed_out: true,
                ..base.with_reason("timeout")
            }))),
            Err(Error::Os(_)) => Ok(StageOutcome::Failed(Box::new(
                base.with_reason("migration_io_error"),
            ))),
            Err(error) => Err(error),
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn stage(
        &mut self,
        name: &str,
        private: &Path,
        data_id: &str,
        expected_version: i64,
        path: &str,
        cancel: Option<&Event>,
        deadline: Instant,
        migration_slot: &mut Option<Migration>,
        retained: &mut bool,
    ) -> Result<StageOutcome> {
        let base = Report::base(false);
        let remaining = || -> Result<f64> {
            let value = deadline
                .saturating_duration_since(Instant::now())
                .as_secs_f64();
            if value <= 0.0 {
                return Err(Error::Timeout);
            }
            Ok(value)
        };
        self.root
            .mkdir(&format!(".earendel-tmp/data-stages/{name}"))?;
        if cancel.is_some_and(Event::is_set) {
            return Ok(StageOutcome::Failed(Box::new(Report {
                cancelled: true,
                ..base.with_reason("cancelled")
            })));
        }
        let before = self.source_hashes()?;
        let sql = self.read_file(path)?;
        {
            let alarm = Alarm::at(Instant::now() + Duration::from_secs_f64(remaining()?));
            if !self.probe_with(private, false, false, false, false, Some(&alarm.event))? {
                return Ok(StageOutcome::Failed(Box::new(
                    base.with_reason("sandbox_probe_failed"),
                )));
            }
        }
        remaining()?;
        let migration = self.data_store()?.prepare_migration(
            data_id,
            &sql,
            private,
            expected_version,
            cancel,
        )?;
        *migration_slot = Some(migration.clone());
        {
            let alarm = Alarm::at(Instant::now() + Duration::from_secs_f64(remaining()?));
            if !self.migration_probe(&migration, cancel, &alarm.event)? {
                let cancelled = self
                    .shared()
                    .lease_cancel
                    .as_ref()
                    .is_some_and(Event::is_set)
                    || cancel.is_some_and(Event::is_set);
                return Ok(StageOutcome::Failed(Box::new(Report {
                    cancelled,
                    ..base.with_reason(if cancelled {
                        "cancelled"
                    } else {
                        "migration_sandbox_probe_failed"
                    })
                })));
            }
        }
        let python = self.tools.python.clone();
        let argv = self.data_store()?.migration_argv(&migration, &python);
        let policy = self.migration_policy_text(&migration)?;
        let mut request = Request::new(argv, policy, &migration.directory, remaining()?);
        request.cancel = self.stop_events(cancel);
        let outcome = self.execute(request)?;
        let result = Report::from_outcome(&outcome);
        if self
            .shared()
            .lease_cancel
            .as_ref()
            .is_some_and(Event::is_set)
            || cancel.is_some_and(Event::is_set)
        {
            return Ok(StageOutcome::Failed(Box::new(Report {
                ok: false,
                cancelled: true,
                ..result.with_reason("cancelled")
            })));
        }
        if self.source_hashes()? != before {
            return Ok(StageOutcome::Failed(Box::new(Report {
                ok: false,
                ..result.with_reason("sources_changed")
            })));
        }
        if !result.ok {
            return Ok(StageOutcome::Failed(Box::new(result)));
        }
        let execution = result.to_json();
        let proof = self
            .data_store()?
            .verify_stage(&migration, &execution, cancel)?;
        remaining()?;
        let nonce = uuid4_hex();
        self.migration_stages.insert(
            migration.token.clone(),
            PendingStage {
                nonce: nonce.clone(),
                migration: migration.clone(),
                path: path.to_owned(),
                before,
                execution,
            },
        );
        *retained = true;
        Ok(StageOutcome::Staged(Box::new(Stage {
            nonce,
            migration,
            execution: result,
            proof,
        })))
    }

    fn pending(&self, token: &str, nonce: &str) -> Result<PendingStage> {
        match self.migration_stages.get(token) {
            Some(pending) if pending.nonce == nonce => Ok(pending.clone()),
            _ => Err(WorkspaceError::InvalidMigrationStage.into()),
        }
    }

    /// `promote_migration(stage, cancel_event)`: final host phase, bound to the exact successful
    /// check and sources.
    pub fn promote_migration(
        &mut self,
        token: &str,
        nonce: &str,
        cancel: Option<&Event>,
    ) -> Result<Value> {
        let pending = self.pending(token, nonce)?;
        if self.busy() {
            return Err(WorkspaceError::WorkspaceBusy.into());
        }
        if self.source_hashes()? != pending.before {
            return Err(WorkspaceError::SourcesChanged.into());
        }
        if digest(&self.root.read(&pending.path, false)?) != pending.migration.sql_sha256 {
            return Err(WorkspaceError::SourcesChanged.into());
        }
        Ok(self
            .data_store()?
            .promote(&pending.migration, &pending.execution, cancel)?)
    }

    /// `recover_migration_promotion(stage)`: resolve an interrupted receipt publication without
    /// executing SQL again.
    pub fn recover_migration_promotion(&mut self, token: &str, nonce: &str) -> Result<Value> {
        let pending = self.pending(token, nonce)?;
        if self.busy() {
            return Err(WorkspaceError::WorkspaceBusy.into());
        }
        Ok(self.data_store()?.recover_promotion(&pending.migration)?)
    }

    /// `discard_migration(stage)`
    pub fn discard_migration(&mut self, token: &str, nonce: &str) -> Result<()> {
        let pending = self.pending(token, nonce)?;
        self.migration_stages.remove(token);
        match self.data_store()?.discard(&pending.migration) {
            Ok(()) => Ok(()),
            Err(DataError(code)) if code == "invalid_stage" => Ok(()),
            Err(error) => Err(error.into()),
        }
    }
}

//! `Runner`: owned by the task-loop event loop. One run at a time; the report is saved after
//! every change so a partial run can be exported; stop and user activity end the run.
//!
//! The logic is written against [`RunnerEnv`] (the runner's attributes, its backend and the
//! diagnostics module) so the same code runs in the app ([`Runner`]) and against the unchanged
//! Python tests (the bridge keeps the attributes on the Python object).

use crate::report::{self, counts, grouped_timings, plan, profile_suite, readable, row, LIMITS};
use crate::rt::{Attrs, Cancel, MemAttrs, Raise, Res, Turn};
use crate::val::{dict, dumps_indent, eq, get_or, int, item, iterate, round_to, s};
use earendel_data::pyjson::Val;
use earendel_host::resident_model::io::{self, PyExc, PyResult};
use std::path::PathBuf;
use std::sync::Arc;

/// The diagnostics module as the runner and backend use it (`runtime_diagnostics`).
pub trait Diagnostics: Send + Sync {
    fn identifiers(&self) -> PyResult<Val>;
    /// `diagnostics.sample(model)` (blocking; called through `asyncio.to_thread`).
    fn sample(&self, model: &str) -> PyResult<Val>;
    /// `diagnostics.STORE.emit(event)`.
    fn emit(&self, event: Val) -> PyResult<()>;
    fn session(&self) -> PyResult<Val>;
}

/// What `Backend.execute` reads and calls on the runner it is given.
pub trait RunnerRef: Send + Sync {
    fn stop_reason(&self) -> PyResult<Val>;
    fn set_stop_reason(&self, value: Val) -> PyResult<()>;
    fn sample(&self, observation: Val) -> PyResult<()>;
    fn samples(&self) -> PyResult<Val>;
    fn root(&self) -> PyResult<PathBuf>;
    /// The Python object behind this runner (test bridge only).
    fn py_handle(&self) -> Option<serde_json::Value> {
        None
    }
}

/// The backend object as the runner calls it (`self.backend.<name>`).
pub trait Backend: Send + Sync {
    fn busy(&self) -> PyResult<bool>;
    /// `backend.unsafe` (the attribute's value).
    fn unsafe_value(&self) -> PyResult<Val>;
    fn set_defer_lease(&self, on: bool) -> PyResult<()>;
    fn available(&self, auth: &Val, t: &mut Turn) -> Res<Val>;
    /// `await asyncio.to_thread(backend.comparison)` when `hasattr(backend, 'comparison')`.
    fn comparison(&self, t: &mut Turn) -> Res<Option<Val>>;
    fn open(&self, auth: &Val, run_id: &str, t: &mut Turn) -> Res<()>;
    /// `await asyncio.wait_for(backend.execute(case, runner), timeout)`.
    fn execute(&self, case: &Val, runner: &dyn RunnerRef, timeout: &Val, t: &mut Turn) -> Res<Val>;
    fn stop(&self, t: &mut Turn) -> Res<Val>;
    fn release_resources(&self, t: &mut Turn) -> Res<Val>;
    fn close(&self, t: &mut Turn) -> Res<Val>;
}

/// The runner's world: attributes, backend, seams.
pub trait RunnerEnv: Send + Sync {
    fn attrs(&self) -> &dyn Attrs;
    fn backend(&self) -> PyResult<Arc<dyn Backend>>;
    /// `self.task is not None and not self.task.done()`.
    fn task_running(&self) -> PyResult<bool>;
    /// `self.task = asyncio.create_task(self.run(auth))`.
    fn spawn_run(&self, auth: &Val, t: &mut Turn) -> PyResult<()>;
    /// `memory_admission()` (blocking).
    fn memory_admission(&self) -> PyResult<Val>;
    fn diagnostics(&self) -> &dyn Diagnostics;
    fn runner_ref(&self) -> Arc<dyn RunnerRef>;
}

/// A path attribute: a plain string in Rust, `{"__path__": str}` from the bridge.
pub fn path_of(v: &Val) -> PyResult<PathBuf> {
    match v {
        Val::Str(t) => Ok(PathBuf::from(t)),
        Val::Dict(_) => match v.get("__path__") {
            Some(Val::Str(t)) => Ok(PathBuf::from(t)),
            _ => Err(PyExc::new("TypeError", "expected a path")),
        },
        _ => Err(PyExc::new("TypeError", "expected a path")),
    }
}

pub fn path_val(p: &std::path::Path) -> Val {
    Val::dict(vec![("__path__", Val::Str(p.to_string_lossy().into_owned()))])
}

fn truthy(v: &Val) -> bool {
    v.truthy()
}

/// `self.busy`.
pub fn busy(env: &dyn RunnerEnv) -> PyResult<bool> {
    Ok(truthy(&env.attrs().get("starting")?) || env.task_running()?)
}

fn elapsed_since(started: &Val) -> PyResult<Val> {
    let started = crate::val::to_float(started)?;
    Ok(Val::Float(round_to((io::monotonic() - started) * 1000.0, 3)))
}

/// `Runner.__init__(backend, root, suite)`: the attributes besides `backend` and `suite`.
pub fn initial(root: Option<PathBuf>) -> Vec<(&'static str, Val)> {
    vec![
        ("root", path_val(&root.unwrap_or_else(report::directory))),
        ("task", Val::Null),
        ("report", Val::Null),
        ("stop_reason", Val::Null),
        ("owner", Val::Null),
        ("starting", Val::Bool(false)),
    ]
}

/// `status()`.
pub fn status(env: &dyn RunnerEnv) -> PyResult<Val> {
    let a = env.attrs();
    let report = a.get("report")?;
    if !truthy(&report) {
        return Ok(dict(vec![("state", s("idle"))]));
    }
    let mut result = report;
    result.set("cleanup_pending", env.backend()?.unsafe_value()?);
    if busy(env)? {
        result.set("elapsed_ms", elapsed_since(&a.get("started")?)?);
    }
    Ok(result)
}

/// `save()`.
pub fn save(env: &dyn RunnerEnv) -> PyResult<()> {
    let a = env.attrs();
    let mut report = a.get("report")?;
    report.set("elapsed_ms", elapsed_since(&a.get("started")?)?);
    let cases = iterate(&item(&report, "cases")?)?;
    report.set("counts", counts(&cases)?);
    report.set("timing_groups", grouped_timings(&cases)?);
    a.set("report", report.clone())?;
    let run_id = item(&report, "run_id")?;
    let folder = path_of(&a.get("root")?)?.join(report::py_str(&run_id));
    report::atomic(&folder.join("report.json"), dumps_indent(&report, 2).as_bytes())?;
    report::atomic(&folder.join("LEGGIMI.txt"), readable(&report)?.as_bytes())?;
    Ok(())
}

/// `sample(observation)`.
pub fn sample(env: &dyn RunnerEnv, observation: &Val) -> PyResult<()> {
    let a = env.attrs();
    let mut entry = report::diagnostics_clean(observation)?;
    entry.set("elapsed_ms", elapsed_since(&a.get("started")?)?);
    let mut samples = a.get("samples")?;
    if let Val::List(items) = &mut samples {
        items.push(entry);
    } else {
        return Err(PyExc::new("AttributeError", "object has no attribute 'append'"));
    }
    a.set("samples", samples.clone())?;
    let run_id = item(&a.get("report")?, "run_id")?;
    let mut event = observation.clone();
    if !matches!(event, Val::Dict(_)) {
        return Err(PyExc::new("TypeError", "'**' argument must be a mapping"));
    }
    event.set("validation_run_id", run_id);
    event.set("session_id", env.diagnostics().session()?);
    env.diagnostics().emit(event)?;
    let mut report = a.get("report")?;
    report.set("active_resource_samples", samples);
    a.set("report", report)?;
    save(env)
}

/// `await stop(reason)`.
pub fn stop(env: &dyn RunnerEnv, reason: &Val, t: &mut Turn) -> Res<Val> {
    let a = env.attrs();
    if !busy(env)? {
        let backend = env.backend()?;
        if truthy(&backend.unsafe_value()?) {
            return backend.stop(t);
        }
        return Ok(Val::Bool(true));
    }
    a.set("stop_reason", reason.clone())?;
    if eq(reason, &s("user_activity")) {
        env.backend()?.set_defer_lease(true)?;
    }
    if truthy(&a.get("starting")?) {
        return Ok(Val::Bool(true));
    }
    env.backend()?.stop(t)
}

/// `await start(auth, owner, profile)`: (HTTP status, body).
pub fn start(env: &dyn RunnerEnv, auth: &Val, owner: &Val, profile: &Val, t: &mut Turn) -> Res<(i64, Val)> {
    let a = env.attrs();
    if !profile.is_none() {
        let known = matches!(profile, Val::Str(p) if profile_suite(p).is_some());
        if !known {
            return Ok((400, dict(vec![("reason", s("invalid_profile"))])));
        }
    }
    if busy(env)? || env.backend()?.busy()? {
        return Ok((409, dict(vec![("reason", s("runtime_busy"))])));
    }
    if let Val::Str(p) = profile {
        a.set("suite", profile_suite(p).unwrap().clone())?;
    }
    a.set("starting", Val::Bool(true))?;
    a.set("stop_reason", Val::Null)?;
    let outcome = start_body(env, auth, owner, t);
    a.set("starting", Val::Bool(false))?;
    outcome
}

fn start_body(env: &dyn RunnerEnv, auth: &Val, owner: &Val, t: &mut Turn) -> Res<(i64, Val)> {
    let a = env.attrs();
    let memory = t.awaited(|| env.memory_admission().map_err(Raise::from))?;
    if !truthy(&item(&memory, "allowed")?) {
        // The reason in the person's words (earendel_engine::memory::room_for), for the window.
        let detail = get_or(&memory, "reason", s(""))?;
        return Ok((409, dict(vec![("reason", s("memory_unavailable")), ("detail", detail)])));
    }
    let backend = env.backend()?;
    if !truthy(&backend.available(auth, t)?) {
        return Ok((409, dict(vec![("reason", s("runtime_busy_or_unobservable"))])));
    }
    if env.backend()?.busy()? || eq(&a.get("stop_reason")?, &s("user_activity")) {
        return Ok((409, dict(vec![("reason", s("runtime_busy"))])));
    }
    let root = path_of(&a.get("root")?)?;
    io::guard_path(&root)?;
    io::mkdir_parents(&root, 0o700)?;
    if std::fs::symlink_metadata(&root).map(|m| m.file_type().is_symlink()).unwrap_or(false) {
        return Err(PyExc::new("OSError", "unsafe workspace").into());
    }
    io::chmod(&root, 0o700)?;
    a.set("owner", owner.clone())?;
    a.set("stop_reason", Val::Null)?;
    let run_id = io::uuid4_hex();
    let suite = a.get("suite")?;
    let report = dict(vec![
        ("schema", int(2)),
        ("suite", item(&suite, "version")?),
        ("run_id", s(&run_id)),
        ("profile", get_or(&suite, "profile", s("quick"))?),
        ("plan", plan(&suite)?),
        ("total_cases", int(iterate(&item(&suite, "cases")?)?.len() as i64)),
        ("active_repetition", Val::Null),
        ("state", s("running")),
        ("started_at", Val::Float(io::now())),
        ("elapsed_ms", int(0)),
        ("active_case", Val::Null),
        ("budget_seconds", item(&suite, "budget_seconds")?),
        ("configuration", env.diagnostics().identifiers()?),
        ("memory_admission", memory),
        ("coverage", Val::List(LIMITS.iter().map(|l| s(l)).collect())),
        ("cases", Val::List(vec![])),
        ("timing_groups", Val::List(vec![])),
    ]);
    a.set("report", report)?;
    a.set("started", Val::Float(io::monotonic()))?;
    save(env)?;
    env.backend()?.set_defer_lease(false)?;
    env.spawn_run(auth, t)?;
    Ok((202, status(env)?))
}

fn append_case(a: &dyn Attrs, case_row: Val) -> PyResult<()> {
    let mut report = a.get("report")?;
    let mut cases = report::list_of(&item(&report, "cases")?);
    cases.push(case_row);
    report.set("cases", Val::List(cases));
    a.set("report", report)
}

fn set_report(a: &dyn Attrs, key: &str, value: Val) -> PyResult<()> {
    let mut report = a.get("report")?;
    report.set(key, value);
    a.set("report", report)
}

fn text(v: &str) -> Val {
    s(v)
}

/// `await run(auth)`.
pub fn run(env: &dyn RunnerEnv, auth: &Val, t: &mut Turn) -> Res<()> {
    let a = env.attrs();
    let mut failure: Option<String> = None;
    let body = run_cases(env, auth, &mut failure, t);
    let mut cancelled = false;
    match body {
        Ok(()) => {}
        Err(e) if e.is_exception() => failure = Some("runner_error".into()),
        Err(_) => {
            cancelled = true;
            t.consume_cancel();
        }
    }
    // finally:
    match env.backend().map_err(Raise::from).and_then(|b| b.close(t)) {
        Ok(stopped) => {
            if !truthy(&stopped) {
                failure = Some("stop_unacknowledged".into());
            }
        }
        Err(e) if e.is_exception() => failure = Some("cleanup_error".into()),
        Err(e) => return Err(e),
    }
    let stop_reason = a.get("stop_reason")?;
    let report = a.get("report")?;
    let seen: Vec<Val> = iterate(&item(&report, "cases")?)?.iter().map(|r| item(r, "id")).collect::<PyResult<_>>()?;
    for case in iterate(&item(&a.get("suite")?, "cases")?)? {
        let id = item(&case, "id")?;
        if !seen.iter().any(|x| eq(x, &id)) {
            let outcome = if truthy(&stop_reason) { "cancelled" } else { "unobservable" };
            let reason = if truthy(&stop_reason) {
                stop_reason.clone()
            } else {
                failure.as_deref().map(text).unwrap_or_else(|| text("interrupted"))
            };
            append_case(a, row(&case, outcome, &reason, Val::Null)?)?;
        }
    }
    set_report(a, "active_case", Val::Null)?;
    set_report(a, "active_repetition", Val::Null)?;
    let state = if failure.is_some() { "error" } else if truthy(&stop_reason) { "cancelled" } else { "finished" };
    set_report(a, "state", s(state))?;
    set_report(a, "cleanup", s(failure.as_deref().unwrap_or("released")))?;
    set_report(a, "finished_at", Val::Float(io::now()))?;
    save(env)?;
    a.set("owner", Val::Null)?;
    if cancelled {
        return Err(Raise::Cancelled);
    }
    Ok(())
}

/// `min(a, b)`: the first when equal.
fn py_min(a: &Val, b: &Val) -> PyResult<Val> {
    Ok(match crate::val::compare(b, a)? {
        Some(std::cmp::Ordering::Less) => b.clone(),
        _ => a.clone(),
    })
}

fn run_cases(env: &dyn RunnerEnv, auth: &Val, failure: &mut Option<String>, t: &mut Turn) -> Res<()> {
    let a = env.attrs();
    let backend = env.backend()?;
    if let Some(comparison) = backend.comparison(t)? {
        set_report(a, "comparison", comparison)?;
    }
    let run_id = report::py_str(&item(&a.get("report")?, "run_id")?);
    env.backend()?.open(auth, &run_id, t)?;
    let started = crate::val::to_float(&a.get("started")?)?;
    let suite = a.get("suite")?;
    let budget = crate::val::to_float(&item(&suite, "budget_seconds")?)?;
    let deadline = started + budget;
    for case in iterate(&item(&suite, "cases")?)? {
        let stop_reason = a.get("stop_reason")?;
        if truthy(&stop_reason) {
            let outcome = if failure.is_some() { "unobservable" } else { "cancelled" };
            append_case(a, row(&case, outcome, &stop_reason, Val::Null)?)?;
            continue;
        }
        let remaining = deadline - io::monotonic();
        if remaining <= 0.0 {
            append_case(a, row(&case, "timed_out", &s("run_budget"), Val::Null)?)?;
            continue;
        }
        set_report(a, "active_case", item(&case, "id")?)?;
        set_report(a, "active_repetition", get_or(&case, "repetition", int(1))?)?;
        a.set("samples", Val::List(vec![]))?;
        set_report(a, "active_resource_samples", Val::List(vec![]))?;
        save(env)?;
        let case_started = io::monotonic();
        let mut evidence = Val::Dict(vec![]);
        let backend = env.backend()?;
        let timeout = py_min(&item(&case, "timeout")?, &Val::Float(remaining))?;
        let runner = env.runner_ref();
        let (mut outcome, mut reason): (String, Val);
        match backend.execute(&case, runner.as_ref(), &timeout, t) {
            Ok(value) => {
                evidence = value;
                outcome = "passed".into();
                reason = s("deterministic_match");
            }
            Err(Raise::Case(o, r)) => {
                outcome = o;
                reason = r;
                if outcome == "cancelled" && !truthy(&env.backend()?.stop(t)?) {
                    reason = s("stop_unacknowledged");
                    outcome = "failed".into();
                }
                if eq(&reason, &s("stop_unacknowledged")) {
                    *failure = Some("stop_unacknowledged".into());
                    a.set("stop_reason", reason.clone())?;
                }
            }
            Err(e) if e.is_timeout() => {
                outcome = "timed_out".into();
                reason = s("case_timeout");
                if !truthy(&env.backend()?.stop(t)?) {
                    *failure = Some("stop_unacknowledged".into());
                    a.set("stop_reason", s("stop_unacknowledged"))?;
                }
            }
            Err(e) if e.is_exception() => {
                outcome = "failed".into();
                reason = s("backend_error");
                if !truthy(&env.backend()?.stop(t)?) {
                    *failure = Some("stop_unacknowledged".into());
                    a.set("stop_reason", s("stop_unacknowledged"))?;
                }
            }
            Err(e) => return Err(e),
        }
        if failure.is_none() && !truthy(&env.backend()?.release_resources(t)?) {
            outcome = "failed".into();
            reason = s("resource_release_failed");
            *failure = Some("resource_release_failed".into());
            a.set("stop_reason", s("resource_release_failed"))?;
        }
        let stop_reason = a.get("stop_reason")?;
        if truthy(&stop_reason) && failure.is_none() {
            outcome = "cancelled".into();
            reason = stop_reason;
        }
        let mut case_row = row(&case, &outcome, &reason, Val::Float(round_to((io::monotonic() - case_started) * 1000.0, 3)))?;
        case_row.set("evidence", evidence);
        case_row.set("resource_samples", a.get("samples")?);
        append_case(a, case_row)?;
        save(env)?;
    }
    Ok(())
}

// ----------------------------------------------------------------------------- the app's runner

/// The diagnostics of the app: `earendel_host::runtime_diagnostics` with its default store.
pub struct HostDiagnostics {
    pub build: earendel_host::runtime_diagnostics::Build,
    pub store: std::sync::Mutex<earendel_host::runtime_diagnostics::Store>,
    pub session: String,
}

impl Diagnostics for HostDiagnostics {
    fn identifiers(&self) -> PyResult<Val> {
        Ok(Val::Dict(earendel_host::runtime_diagnostics::identifiers(&self.build)))
    }
    fn sample(&self, model: &str) -> PyResult<Val> {
        earendel_host::runtime_diagnostics::sample(&s(model), &earendel_host::runtime_diagnostics::NativeSeams).map(Val::Dict)
    }
    fn emit(&self, event: Val) -> PyResult<()> {
        let pairs = crate::val::items(&event)?;
        let mut store = self.store.lock().unwrap_or_else(|p| p.into_inner());
        store.emit(&pairs, &earendel_host::runtime_diagnostics::NativeSeams).map(|_| ())
    }
    fn session(&self) -> PyResult<Val> {
        Ok(s(&self.session))
    }
}

/// The app's runner: attributes in Rust, the run on its own thread.
pub struct Runner {
    attrs: MemAttrs,
    backend: std::sync::Mutex<Arc<dyn Backend>>,
    task: std::sync::Mutex<Option<std::thread::JoinHandle<()>>>,
    diagnostics: Arc<dyn Diagnostics>,
    admission: Box<dyn Fn() -> Val + Send + Sync>,
    me: std::sync::Weak<Runner>,
}

impl Runner {
    pub fn new(backend: Arc<dyn Backend>, root: Option<PathBuf>, suite: Option<Val>, diagnostics: Arc<dyn Diagnostics>) -> Arc<Runner> {
        let mut pairs = initial(root);
        pairs.push(("suite", suite.filter(Val::truthy).unwrap_or_else(|| report::suite().clone())));
        pairs.push(("samples", Val::List(vec![])));
        Arc::new_cyclic(|me| Runner {
            attrs: MemAttrs::new(pairs),
            backend: std::sync::Mutex::new(backend),
            task: std::sync::Mutex::new(None),
            diagnostics,
            admission: Box::new(report::memory_admission),
            me: me.clone(),
        })
    }

    /// The same runner with another memory observation (tests; a fixed admission).
    pub fn with_admission(
        backend: Arc<dyn Backend>,
        root: Option<PathBuf>,
        suite: Option<Val>,
        diagnostics: Arc<dyn Diagnostics>,
        admission: Box<dyn Fn() -> Val + Send + Sync>,
    ) -> Arc<Runner> {
        let mut pairs = initial(root);
        pairs.push(("suite", suite.filter(Val::truthy).unwrap_or_else(|| report::suite().clone())));
        pairs.push(("samples", Val::List(vec![])));
        Arc::new_cyclic(|me| Runner {
            attrs: MemAttrs::new(pairs),
            backend: std::sync::Mutex::new(backend),
            task: std::sync::Mutex::new(None),
            diagnostics,
            admission,
            me: me.clone(),
        })
    }

    pub fn set_backend(&self, backend: Arc<dyn Backend>) {
        *self.backend.lock().unwrap_or_else(|p| p.into_inner()) = backend;
    }

    pub fn start(&self, auth: &Val, owner: &Val, profile: &Val) -> Res<(i64, Val)> {
        start(self, auth, owner, profile, &mut Turn::enter(Cancel::none()))
    }

    pub fn stop(&self, reason: &str) -> Res<Val> {
        stop(self, &s(reason), &mut Turn::enter(Cancel::none()))
    }

    pub fn status(&self) -> PyResult<Val> {
        status(self)
    }

    pub fn report(&self) -> PyResult<Val> {
        self.attrs.get("report")
    }

    pub fn is_busy(&self) -> bool {
        busy(self).unwrap_or(false)
    }

    /// Wait for the current run (`await runner.task`).
    pub fn join(&self) {
        let handle = self.task.lock().unwrap_or_else(|p| p.into_inner()).take();
        if let Some(h) = handle {
            let _ = h.join();
        }
    }
}

impl RunnerRef for Runner {
    fn stop_reason(&self) -> PyResult<Val> {
        self.attrs.get("stop_reason")
    }
    fn set_stop_reason(&self, value: Val) -> PyResult<()> {
        self.attrs.set("stop_reason", value)
    }
    fn sample(&self, observation: Val) -> PyResult<()> {
        sample(self, &observation)
    }
    fn samples(&self) -> PyResult<Val> {
        self.attrs.get("samples")
    }
    fn root(&self) -> PyResult<PathBuf> {
        path_of(&self.attrs.get("root")?)
    }
}

impl RunnerEnv for Runner {
    fn attrs(&self) -> &dyn Attrs {
        &self.attrs
    }
    fn backend(&self) -> PyResult<Arc<dyn Backend>> {
        Ok(self.backend.lock().unwrap_or_else(|p| p.into_inner()).clone())
    }
    fn task_running(&self) -> PyResult<bool> {
        Ok(self.task.lock().unwrap_or_else(|p| p.into_inner()).as_ref().is_some_and(|h| !h.is_finished()))
    }
    fn spawn_run(&self, auth: &Val, _t: &mut Turn) -> PyResult<()> {
        let me = self.me.upgrade().ok_or_else(|| PyExc::new("RuntimeError", "runner dropped"))?;
        let auth = auth.clone();
        let handle = std::thread::Builder::new()
            .name("earendel-verify-run".into())
            .spawn(move || {
                let _ = run(me.as_ref(), &auth, &mut Turn::enter(Cancel::none()));
            })
            .map_err(|e| PyExc::from_io(&e, None))?;
        *self.task.lock().unwrap_or_else(|p| p.into_inner()) = Some(handle);
        Ok(())
    }
    fn memory_admission(&self) -> PyResult<Val> {
        Ok((self.admission)())
    }
    fn diagnostics(&self) -> &dyn Diagnostics {
        self.diagnostics.as_ref()
    }
    fn runner_ref(&self) -> Arc<dyn RunnerRef> {
        self.me.upgrade().expect("runner") as Arc<dyn RunnerRef>
    }
}

/// Rust equivalents of `tests/test_portable_verification.py`'s RunnerTests for the app's runner
/// (attributes in Rust, the run on its own thread); the Python tests themselves run against the
/// same logic through the bridge (`tests/rust_port/verify/run_shim.py`).
#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
    use std::sync::Mutex;

    #[derive(Default)]
    struct FakeBackend {
        calls: Mutex<Vec<String>>,
        stops: AtomicUsize,
        released: AtomicBool,
        unsafe_: AtomicBool,
        release_fails: bool,
    }

    impl Backend for FakeBackend {
        fn busy(&self) -> PyResult<bool> {
            Ok(self.unsafe_.load(Ordering::SeqCst))
        }
        fn unsafe_value(&self) -> PyResult<Val> {
            Ok(Val::Bool(self.unsafe_.load(Ordering::SeqCst)))
        }
        fn set_defer_lease(&self, _on: bool) -> PyResult<()> {
            Ok(())
        }
        fn available(&self, _auth: &Val, _t: &mut Turn) -> Res<Val> {
            Ok(Val::Bool(true))
        }
        fn comparison(&self, _t: &mut Turn) -> Res<Option<Val>> {
            Ok(None)
        }
        fn open(&self, _auth: &Val, _run_id: &str, _t: &mut Turn) -> Res<()> {
            Ok(())
        }
        fn execute(&self, case: &Val, _runner: &dyn RunnerRef, timeout: &Val, t: &mut Turn) -> Res<Val> {
            let id = case.get("id").and_then(Val::as_str).unwrap_or("").to_string();
            self.calls.lock().unwrap().push(id.clone());
            let timeout = crate::val::to_float(timeout)?;
            t.wait_for(timeout, |t| match id.as_str() {
                "stop-failure" => {
                    self.unsafe_.store(true, Ordering::SeqCst);
                    Err(Raise::case("failed", "stop_unacknowledged"))
                }
                "timeout" => {
                    t.sleep(2.0)?;
                    Ok(dict(vec![("matched", Val::Bool(true))]))
                }
                "error" => Err(PyExc::new("OSError", "SECRET /Users/private").into()),
                "unavailable" => Err(Raise::case("skipped", "model_unavailable")),
                _ => Ok(dict(vec![("matched", Val::Bool(true))])),
            })
        }
        fn stop(&self, _t: &mut Turn) -> Res<Val> {
            self.stops.fetch_add(1, Ordering::SeqCst);
            Ok(Val::Bool(true))
        }
        fn release_resources(&self, _t: &mut Turn) -> Res<Val> {
            Ok(Val::Bool(!self.release_fails))
        }
        fn close(&self, _t: &mut Turn) -> Res<Val> {
            self.released.store(true, Ordering::SeqCst);
            Ok(Val::Bool(true))
        }
    }

    #[derive(Default)]
    struct FakeDiagnostics(Mutex<Vec<Val>>);

    impl Diagnostics for FakeDiagnostics {
        fn identifiers(&self) -> PyResult<Val> {
            Ok(dict(vec![("runtime", s("python"))]))
        }
        fn sample(&self, model: &str) -> PyResult<Val> {
            Ok(dict(vec![("event", s("sample")), ("model", s(model)), ("model_resident", Val::Bool(false))]))
        }
        fn emit(&self, event: Val) -> PyResult<()> {
            self.0.lock().unwrap().push(event);
            Ok(())
        }
        fn session(&self) -> PyResult<Val> {
            Ok(s(&"0".repeat(32)))
        }
    }

    fn scratch() -> PathBuf {
        let dir = std::env::temp_dir().join(format!("earendel-verify-test-{}", io::uuid4_hex()));
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn runner(backend: Arc<FakeBackend>, names: &[&str], budget: i64, root: &std::path::Path) -> Arc<Runner> {
        let cases = names.iter().map(|n| dict(vec![("id", s(n)), ("timeout", Val::Float(0.03))])).collect();
        let suite = dict(vec![("version", s("fixture.1")), ("budget_seconds", int(budget)), ("cases", Val::List(cases))]);
        // The observation takes a moment, as asyncio.to_thread(memory_admission) does: two starts
        // issued together then overlap, as asyncio.gather makes them in Python.
        let admission = Box::new(|| {
            std::thread::sleep(std::time::Duration::from_millis(100));
            dict(vec![("allowed", Val::Bool(true))])
        });
        Runner::with_admission(backend, Some(root.to_path_buf()), Some(suite), Arc::new(FakeDiagnostics::default()), admission)
    }

    fn outcomes(r: &Runner) -> Vec<String> {
        report::list_of(&item(&r.report().unwrap(), "cases").unwrap())
            .iter()
            .map(|c| c.get("outcome").and_then(Val::as_str).unwrap_or("").to_string())
            .collect()
    }

    /// test_portable_verification.RunnerTests.test_timeout_error_skip_and_recovery
    #[test]
    fn timeout_error_skip_and_recovery() {
        let root = scratch();
        let backend = Arc::new(FakeBackend::default());
        let r = runner(backend.clone(), &["timeout", "error", "unavailable", "ok"], 3, &root);
        let (code, _) = r.start(&Val::Dict(vec![]), &s("window"), &Val::Null).unwrap();
        assert_eq!(code, 202);
        r.join();
        assert_eq!(outcomes(&r), ["timed_out", "failed", "skipped", "passed"]);
        assert_eq!(backend.stops.load(Ordering::SeqCst), 2);
        assert!(backend.released.load(Ordering::SeqCst));
        assert!(!r.is_busy());
        let run = r.report().unwrap().get("run_id").and_then(Val::as_str).unwrap().to_string();
        assert!(!std::fs::read_to_string(root.join(run).join("report.json")).unwrap().contains("SECRET"));
        let groups = report::list_of(&item(&r.report().unwrap(), "timing_groups").unwrap());
        let n: i64 = groups.iter().map(|g| num_traits::ToPrimitive::to_i64(g.get("n").unwrap().as_exact_int().unwrap()).unwrap()).sum();
        assert_eq!(n, 4);
        let _ = std::fs::remove_dir_all(root);
    }

    /// final26: a refusal for memory carries the engine's reason, which the window shows.
    #[test]
    fn a_memory_refusal_says_why() {
        let root = scratch();
        let cases = vec![dict(vec![("id", s("ok")), ("timeout", Val::Float(0.03))])];
        let suite = dict(vec![("version", s("fixture.1")), ("budget_seconds", int(3)), ("cases", Val::List(cases))]);
        let admission = Box::new(|| dict(vec![("allowed", Val::Bool(false)), ("reason", s("libera adesso 1,2 GB, ne servono 2,1"))]));
        let r = Runner::with_admission(Arc::new(FakeBackend::default()), Some(root.clone()), Some(suite), Arc::new(FakeDiagnostics::default()), admission);
        let (code, value) = r.start(&Val::Dict(vec![]), &s("window"), &Val::Null).unwrap();
        assert_eq!(code, 409);
        assert_eq!(item(&value, "reason").unwrap().as_str(), Some("memory_unavailable"));
        assert_eq!(item(&value, "detail").unwrap().as_str(), Some("libera adesso 1,2 GB, ne servono 2,1"));
        let _ = std::fs::remove_dir_all(root);
    }

    /// test_portable_verification.RunnerTests.test_budget_no_sends_and_concurrent_start
    #[test]
    fn budget_no_sends_and_concurrent_start() {
        let root = scratch();
        let backend = Arc::new(FakeBackend::default());
        let r = runner(backend.clone(), &["ok"], 0, &root);
        let (a, b) = std::thread::scope(|scope| {
            let first = scope.spawn(|| r.start(&Val::Dict(vec![]), &s("a"), &Val::Null).unwrap().0);
            let second = scope.spawn(|| r.start(&Val::Dict(vec![]), &s("b"), &Val::Null).unwrap().0);
            (first.join().unwrap(), second.join().unwrap())
        });
        let mut codes = [a, b];
        codes.sort();
        assert_eq!(codes, [202, 409]);
        r.join();
        assert!(backend.calls.lock().unwrap().is_empty());
        assert_eq!(outcomes(&r), ["timed_out"]);
        let _ = std::fs::remove_dir_all(root);
    }

    /// test_portable_verification.RunnerTests.test_unacknowledged_stop_never_dispatches_recovery
    #[test]
    fn unacknowledged_stop_never_dispatches_recovery() {
        let root = scratch();
        let backend = Arc::new(FakeBackend::default());
        let r = runner(backend.clone(), &["stop-failure", "recovery"], 3, &root);
        r.start(&Val::Dict(vec![]), &s("window"), &Val::Null).unwrap();
        r.join();
        assert_eq!(*backend.calls.lock().unwrap(), ["stop-failure"]);
        assert_eq!(outcomes(&r), ["failed", "unobservable"]);
        assert_eq!(r.report().unwrap().get("state").and_then(Val::as_str), Some("error"));
        assert!(r.status().unwrap().get("cleanup_pending").unwrap().truthy());
        assert_eq!(r.start(&Val::Dict(vec![]), &s("window"), &Val::Null).unwrap().0, 409);
        let _ = std::fs::remove_dir_all(root);
    }

    /// test_portable_verification.RunnerTests.test_resource_release_failure_stops_dispatch
    #[test]
    fn resource_release_failure_stops_dispatch() {
        let root = scratch();
        let backend = Arc::new(FakeBackend { release_fails: true, ..Default::default() });
        let r = runner(backend.clone(), &["ok", "next"], 3, &root);
        r.start(&Val::Dict(vec![]), &s("window"), &Val::Null).unwrap();
        r.join();
        assert_eq!(*backend.calls.lock().unwrap(), ["ok"]);
        assert_eq!(r.report().unwrap().get("state").and_then(Val::as_str), Some("error"));
        assert_eq!(outcomes(&r), ["failed", "unobservable"]);
        let _ = std::fs::remove_dir_all(root);
    }
}

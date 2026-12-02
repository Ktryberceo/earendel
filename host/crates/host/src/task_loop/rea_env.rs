//! The native REA lane of the runtime env: `rea_job.run_owned` with the host's own collaborators.
//!
//! Python admits an analysis with `controller._project(user, slug)` (the imported project's
//! Workspace and receipt) and runs `rea_job.run_owned(loop, body, turn, workspace, record,
//! identity, presence_penalty=…, thinking=…, explanation_mode=…)` as the turn's task. Here:
//! - [`ReaWorkspace`]: the sessions controller's Workspace of the imported project;
//! - [`run_owned`]: the Rust `run_owned` (crate job) with [`Owned`] as its [`OwnedHost`]
//!   (developer_runtime through [`Rt`], the chat loop and the turn as env references);
//! - [`NativeRea`]: the Rust `ReaJob` the turn holds as `developer_job` (Stop reads `cancel`,
//!   the cleanup retry awaits `close()` and reads `cleanup_ok`), with [`Ctx`] as its
//!   [`Collab`]: the workspace, the Rust `ReaAdapter` (crate host), the structured generator
//!   (`developer_jobs.generate_structured` over the Rust transport), the notifier, the cancel
//!   Event and the clock.
//!
//! Awaiting follows asyncio, as in the rest of the env: a `cancel()` of the turn's task reaches
//! the collaborator call in progress once (the model stream is interrupted; the adapter polls
//! it between process checks and cleans up; any other call ends with CancelledError), and
//! `asyncio.timeout(job.remaining())` around the job interrupts its await in progress once at
//! the deadline, which the scope then raises as TimeoutError.
//!
//! The model address is the one Python uses, `127.0.0.1:11434` (`model_identity` and
//! `generate_structured` do not read `OLLAMA_URL`); `EARENDEL_TEST_DIAGNOSTICS_OLLAMA` redirects
//! it in differential runs, and test isolation without it refuses every connection.

use super::{attribute_error, current, lock, reference, NativeEnv, Obj};
use crate::developer_runtime::{py, Env, Exc, Mode, Rt, RtErr, R};
use crate::rea_adapter::{AErr, AdapterHost, ReaAdapter, AR};
use earendel_core::ollama_stream::{HookRaise, NoSink};
use earendel_core::rea_contract::{self as contract, Limits};
use earendel_job::jobs_host::JobError;
use earendel_job::ollama::{PlanCall, PlanHooks, Raised as PlanRaised};
use earendel_job::rea_job::{self as rj, Collab, GenCall, JobErr, OwnedHost, OwnedJob, Raised, ReaJob, ValidatorArg, JR};
use earendel_sandbox::exec::Event;
use earendel_sandbox::Workspace;
use serde_json::{json, Map, Value};
use std::cell::RefCell;
use std::sync::{Arc, Mutex};

/// `controller._project(user, slug)[0]`: the imported project's Workspace.
pub struct ReaWorkspace(pub Mutex<Workspace>);

/// What `run_owned`'s `notify` closure binds: the loop, the turn, the record and the identity.
#[derive(Clone)]
struct Notify {
    lp: Value,
    turn: Value,
    record: Value,
    identity: Value,
}

/// `asyncio.timeout(job.remaining())` around `job.run()`: its deadline (loop time) and whether
/// it already fired (it interrupts once).
#[derive(Default)]
struct Window {
    deadline_at: Option<f64>,
    expired: bool,
}

/// The job's collaborators that outlive one call (`self.workspace`, `self.adapter`,
/// `self.cancel`, `self.notify`).
pub struct Shared {
    pub cancel: Event,
    workspace: Arc<ReaWorkspace>,
    adapter: Mutex<Option<Arc<ReaAdapter>>>,
    notify: Option<Notify>,
    window: Mutex<Window>,
}

/// A Rust `ReaJob` as the turn's `developer_job`.
pub struct NativeRea {
    pub job: ReaJob,
    pub shared: Arc<Shared>,
}

// ---------------------------------------------------------------------------------------------
// errors

/// The class names of a Python built-in exception, most derived first.
fn kinds_of(kind: &str) -> Vec<String> {
    JobError::raise(kind, "").kinds()
}

/// A runtime exception as the job sees a collaborator's exception.
fn job_err(e: RtErr) -> JobErr {
    match e {
        RtErr::Cancelled => JobErr::Cancelled,
        RtErr::Expired(_) => JobErr::Timeout(String::new()),
        RtErr::Exc(x) => rj::py_raised(Raised { kinds: x.kinds, message: x.message, attrs: Map::new(), handle: Value::Null }),
    }
}

/// A job exception as the runtime raises it.
fn rt_err(e: JobErr) -> RtErr {
    let (kinds, message) = match e {
        JobErr::Cancelled => return RtErr::Cancelled,
        JobErr::Value(m) => (kinds_of("ValueError"), m),
        JobErr::Timeout(m) => (kinds_of("TimeoutError"), m),
        JobErr::Builtin(kind, m) => (kinds_of(&kind), m),
        JobErr::Py(r) => (r.kinds, r.message),
    };
    RtErr::Exc(Exc { kinds, message, id: None })
}

/// A workspace error as `developer_workspace` raises it.
fn ws_err(e: earendel_sandbox::workspace::Error) -> JobErr {
    let error = earendel_job::job_runner::ws_error(e);
    if error.is_cancelled() {
        return JobErr::Cancelled;
    }
    rj::py_raised(Raised { kinds: error.kinds(), message: error.message().to_string(), attrs: Map::new(), handle: Value::Null })
}

/// `ReaError(reason, detail)` (a ValueError), CancelledError, or the adapter's other exception.
fn adapter_err(e: AErr) -> JobErr {
    match e {
        AErr::Rea(reason, detail) => {
            let mut attrs = Map::new();
            attrs.insert("detail".into(), detail);
            let mut kinds = vec!["ReaError".to_string()];
            kinds.extend(kinds_of("ValueError"));
            rj::py_raised(Raised { kinds, message: reason, attrs, handle: Value::Null })
        }
        AErr::Cancelled => JobErr::Cancelled,
        AErr::Other(e) => e,
    }
}

fn job_adapter_err(e: JobErr) -> AErr {
    AErr::Other(e)
}

fn no_attribute<T>(kind: &str, name: &str) -> JR<T> {
    Err(JobErr::Builtin("AttributeError".into(), format!("'{kind}' object has no attribute '{name}'")))
}

// ---------------------------------------------------------------------------------------------
// the model address

/// The engine's address (earendel-address), or its test redirection; refused (port 1) under test
/// isolation.
fn model_address() -> String {
    if let Ok(base) = std::env::var("EARENDEL_TEST_DIAGNOSTICS_OLLAMA") {
        let rest = base.trim_end_matches('/').rsplit("//").next().unwrap_or("").to_string();
        if !rest.is_empty() {
            return rest;
        }
    }
    let port = earendel_address::port();
    if crate::resident_model::io::refuse_live_ollama(port) {
        return "127.0.0.1:1".into();
    }
    format!("127.0.0.1:{port}")
}

fn model_port() -> u16 {
    model_address().rsplit(':').next().and_then(|p| p.parse().ok()).unwrap_or(1)
}

// ---------------------------------------------------------------------------------------------
// the job's collaborators

/// The job's collaborators for one call: the env (for the notifier) and the job, when it exists
/// (the generator runs its validators).
pub struct Ctx<'a> {
    env: &'a NativeEnv,
    shared: &'a Shared,
    job: Option<&'a ReaJob>,
}

impl Ctx<'_> {
    fn adapter(&self) -> Option<Arc<ReaAdapter>> {
        lock(&self.shared.adapter).clone()
    }

    /// The await in progress ends: a cancellation of the task that arrived meanwhile, or the
    /// deadline of the job's timeout scope, is delivered here (once).
    fn delivered(&self) -> bool {
        current().is_some_and(|t| t.take_pending()) || self.expire()
    }

    /// The job's timeout scope fires (once) when its deadline has passed.
    fn expire(&self) -> bool {
        let mut window = lock(&self.shared.window);
        match window.deadline_at {
            Some(deadline) if !window.expired && super::super::monotonic() >= deadline => {
                window.expired = true;
                true
            }
            _ => false,
        }
    }

    /// The seconds left in the job's timeout scope (`None` outside it or once it fired).
    fn window_left(&self) -> Option<f64> {
        let window = lock(&self.shared.window);
        match window.deadline_at {
            Some(deadline) if !window.expired => Some(deadline - super::super::monotonic()),
            _ => None,
        }
    }

    /// `adapter.<attribute>` as Python reads it (paths as str, bytes tagged).
    fn adapter_attribute(a: &ReaAdapter, name: &str) -> Option<Value> {
        let path = |p: &Option<std::path::PathBuf>| p.as_ref().map(|p| json!(p.to_string_lossy())).unwrap_or(Value::Null);
        if name == "_active" {
            return Some(match a.active() {
                Some(child) => json!({"pid": child.pid, "returncode": child.returncode()}),
                None => Value::Null,
            });
        }
        let st = a.state();
        Some(match name {
            "job_id" => json!(st.job_id),
            "tool_root" => json!(st.tool_root.to_string_lossy()),
            "tool_manifest" => st.tool_manifest.clone(),
            "source_rows" => st.source_rows.clone(),
            "source_fingerprint" => st.source_fingerprint.clone(),
            "records" => json!(st.records),
            "raw_records" => Value::Object(st.raw_records.iter().map(|(k, v)| (k.clone(), contract::bytes_value(v))).collect()),
            "confinement_proof" => st.confinement_proof.clone(),
            "cleanup_proof" => st.cleanup_proof.clone(),
            "scratch" => path(&st.scratch),
            "staging" => path(&st.staging),
            "node" => path(&st.node),
            "cli" => path(&st.cli),
            "workspace" | "cancel_event" | "notify" => return None,
            _ => return None,
        })
    }
}

/// The adapter's collaborators: the job's workspace and cancel Event, and the awaiting task.
struct AdapterCtx<'a>(&'a Ctx<'a>);

impl AdapterHost for AdapterCtx<'_> {
    fn sources(&self) -> AR<Value> {
        let ws = lock(&self.0.shared.workspace.0);
        let rows = ws.sources().map_err(|e| job_adapter_err(ws_err(e)))?;
        Ok(Value::Array(rows.iter().map(|r| earendel_job::job_runner::tags_to_py(r.to_json())).collect()))
    }
    fn read_file(&self, path: &str) -> AR<Value> {
        let ws = lock(&self.0.shared.workspace.0);
        ws.read_file(path).map(Value::String).map_err(|e| job_adapter_err(ws_err(e)))
    }
    fn cancel_is_set(&self) -> AR<bool> {
        Ok(self.0.shared.cancel.is_set())
    }
    fn interrupted(&self) -> bool {
        self.0.delivered()
    }
}

/// `generate_plan`'s structured check: the job's validator, keeping its exception.
struct Validate<'a> {
    job: &'a ReaJob,
    token: u64,
    error: Option<(JobErr, Value)>,
}

impl PlanHooks for Validate<'_> {
    fn schema(&mut self, _profile: &str) -> Result<Value, PlanRaised> {
        // Structured calls bring their own schema.
        Ok(Value::Null)
    }
    fn finish(&mut self, value: Value, _migration_allowed: Option<bool>) -> Result<Value, HookRaise> {
        match self.job.validate(self.token, &value) {
            Ok(validated) => Ok(validated),
            Err(error) => {
                let value_error = error.is("ValueError");
                let timeout = !value_error && error.is("TimeoutError");
                self.error = Some((error, value));
                Err(HookRaise { object: Value::Null, value_error, timeout, incomplete: false })
            }
        }
    }
}

/// `str(exception)` of a transport exception (`args` as Python formats them).
fn exception_text(raised: &Value) -> String {
    let args = raised["args"].as_array().cloned().unwrap_or_default();
    match args.as_slice() {
        [] => String::new(),
        [one] => py::str_of(one),
        [errno, text] if errno.is_i64() && raised["kind"].as_str().is_some_and(|k| k.ends_with("Error")) => {
            format!("[Errno {}] {}", errno, py::str_of(text))
        }
        many => format!("({})", many.iter().map(|a| pycompat::json::Dumps::new().dumps(a)).collect::<Vec<_>>().join(", ")),
    }
}

impl Collab for Ctx<'_> {
    fn monotonic(&self) -> JR<f64> {
        Ok(super::super::monotonic())
    }
    fn time_ns(&self) -> JR<String> {
        let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default();
        Ok(now.as_nanos().to_string())
    }
    fn cancel_is_set(&self) -> JR<bool> {
        Ok(self.shared.cancel.is_set())
    }
    fn has_notify(&self) -> bool {
        self.shared.notify.is_some()
    }
    /// `notify(text)` of run_owned: the private running receipt, then the chat event.
    fn notify(&self, text: &str) -> JR<()> {
        let Some(n) = self.shared.notify.clone() else { return Ok(()) };
        let rt = Rt::new(self.env);
        let body = || -> R<()> {
            let receipt = rt.job_receipt(&n.turn, &n.identity, "running", vec![("capability", json!(rj::CAPABILITY))])?;
            rt.private_write(&n.record, &receipt)?;
            rt.event(&n.lp, &n.turn, &json!(text))
        };
        let outcome = match self.window_left() {
            None => body(),
            Some(left) if left <= 0.0 => {
                self.expire();
                return Err(JobErr::Cancelled);
            }
            Some(left) => match rt.with_timeout(left, body) {
                Err(e) if e.is("TimeoutError") && matches!(&e, RtErr::Exc(x) if x.message.is_empty()) && self.expire() => {
                    return Err(JobErr::Cancelled)
                }
                other => other,
            },
        };
        outcome.map_err(job_err)
    }
    fn list_files(&self) -> JR<Value> {
        let ws = lock(&self.shared.workspace.0);
        let rows = ws.list_files().map_err(ws_err)?;
        Ok(Value::Array(rows.iter().map(|r| earendel_job::job_runner::tags_to_py(r.to_json())).collect()))
    }
    fn read_file_bytes(&self, path: &str) -> JR<Vec<u8>> {
        let ws = lock(&self.shared.workspace.0);
        ws.read_file(path).map(String::into_bytes).map_err(ws_err)
    }
    /// `await generate_structured(model, messages, schema, validator, timeout=…, **kwargs)`.
    fn generate(&self, call: GenCall) -> JR<Value> {
        let Some(job) = self.job else { return no_attribute("NoneType", "generate") };
        let ValidatorArg::Token(token) = call.validator else {
            return Err(JobErr::Builtin("TypeError".into(), "a foreign validator has no native generator".into()));
        };
        let plan = PlanCall {
            assistant_message_id: None,
            model: call.model.as_str().map(str::to_string).unwrap_or_else(|| py::str_of(&call.model)),
            messages: call.messages.clone(),
            timeout: py::number(&call.timeout).ok(),
            port: model_port(),
            model_default_thinking: json!(false),
            response_profile: json!("structured"),
            response_schema: call.schema.clone(),
            validator: "callable".into(),
            structured_presence_penalty: call.kwargs.get("presence_penalty").cloned().unwrap_or(Value::Null),
            structured_thinking: call.kwargs.get("thinking").cloned().unwrap_or(Value::Null),
            max_plan_bytes: earendel_job::developer_jobs::MAX_PLAN_BYTES,
        };
        let mut hooks = Validate { job, token, error: None };
        let task = current();
        let deadline = self.window_left();
        let cancel = async {
            let by_task = async {
                match &task {
                    Some(t) => {
                        t.wait_pending().await;
                        t.take_pending();
                    }
                    None => std::future::pending::<()>().await,
                }
            };
            let by_deadline = async {
                match deadline {
                    Some(left) => {
                        tokio::time::sleep(std::time::Duration::from_secs_f64(left.max(0.0))).await;
                        self.expire();
                    }
                    None => std::future::pending::<()>().await,
                }
            };
            tokio::select! {
                biased;
                _ = by_task => (),
                _ = by_deadline => (),
            }
        };
        let outcome = earendel_job::bridge::block_on(earendel_job::ollama::generate_plan(&plan, &mut hooks, &mut NoSink, cancel));
        match outcome {
            Ok((validated, metrics)) => Ok(json!([validated, Value::Object(metrics)])),
            Err(PlanRaised(raised)) => {
                if raised["kind"] == "object" {
                    let (error, value) = hooks.error.take().unwrap_or((JobErr::Value("model_output_invalid".into()), Value::Null));
                    if !error.is("ValueError") {
                        return Err(error);
                    }
                    let (kinds, message, mut attrs) = match error {
                        JobErr::Py(r) => (r.kinds, r.message, r.attrs),
                        JobErr::Value(m) => (kinds_of("ValueError"), m, Map::new()),
                        JobErr::Builtin(k, m) => (kinds_of(&k), m, Map::new()),
                        other => return Err(other),
                    };
                    attrs.insert("response_value".into(), value);
                    if let Some(m) = raised.get("metrics") {
                        attrs.insert("metrics".into(), m.clone());
                    }
                    return Err(rj::py_raised(Raised { kinds, message, attrs, handle: Value::Null }));
                }
                let kind = raised["kind"].as_str().unwrap_or("Exception");
                if kind == "CancelledError" {
                    return Err(JobErr::Cancelled);
                }
                let mut attrs = raised.get("attrs").and_then(Value::as_object).cloned().unwrap_or_default();
                if let Some(m) = raised.get("metrics") {
                    attrs.insert("metrics".into(), m.clone());
                }
                Err(rj::py_raised(Raised { kinds: kinds_of(kind), message: exception_text(&raised), attrs, handle: Value::Null }))
            }
        }
    }
    fn model_identity(&self, model: &Value) -> JR<Value> {
        rj::model_identity_at(&model_address(), model)
    }
    fn semantic_review_projection(&self, application: &Value, citations: &Value) -> JR<Value> {
        Ok(contract::semantic_review_projection(application, citations, &Limits::default())?)
    }
    fn aggregate_user_content(&self, formatted: &str) -> JR<Value> {
        Ok(json!(rj::aggregate_explanation_user_content(&json!(formatted))?))
    }
    fn context_bytes(&self) -> JR<usize> {
        Ok(earendel_job::developer_jobs::CONTEXT_BYTES)
    }
    fn generation_limit(&self) -> JR<Value> {
        Ok(json!(earendel_job::developer_jobs::GENERATION_LIMIT_S))
    }
    fn remaining_override(&self) -> Option<JR<Value>> {
        None
    }
    /// `self.adapter = ReaAdapter(self.workspace, self.job_id, cancel_event=self.cancel)`.
    fn make_adapter(&self, job_id: &str) -> JR<()> {
        let tools = std::env::var("EARENDEL_REA_TOOLS_DIR").ok();
        let home = crate::resident_model::io::home().to_string_lossy().into_owned();
        let adapter = ReaAdapter::new(&json!(job_id), tools, Some(home)).map_err(adapter_err)?;
        *lock(&self.shared.adapter) = Some(Arc::new(adapter));
        Ok(())
    }
    fn has_adapter(&self) -> bool {
        self.adapter().is_some()
    }
    /// `await self.adapter.<method>(*args)`.
    fn adapter_await(&self, method: &str, args: Vec<Value>) -> JR<Value> {
        let Some(a) = self.adapter() else { return no_attribute("NoneType", method) };
        let arg = |i: usize| args.get(i).cloned().unwrap_or(Value::Null);
        let h = AdapterCtx(self);
        let outcome = match method {
            "prepare" => a.prepare(&h),
            "analyze" => a.analyze(&h),
            "view" => a.view(&h, &arg(0)),
            "trace" => a.trace(&h, &arg(0), &arg(1)),
            "close" => a.close().map(|()| Value::Null),
            other => return no_attribute("ReaAdapter", other),
        };
        if self.delivered() {
            return Err(JobErr::Cancelled);
        }
        outcome.map_err(adapter_err)
    }
    fn adapter_read_record(&self, name: &str) -> JR<Option<Vec<u8>>> {
        let Some(a) = self.adapter() else { return no_attribute("NoneType", "read_record") };
        a.read_record(name).map(Some).map_err(adapter_err)
    }
    fn adapter_attr(&self, name: &str, default: Option<Value>) -> JR<Value> {
        let found = self.adapter().and_then(|a| Self::adapter_attribute(&a, name));
        match (found, default) {
            (Some(v), _) => Ok(v),
            (None, Some(d)) => Ok(d),
            (None, None) => no_attribute(if self.adapter().is_some() { "ReaAdapter" } else { "NoneType" }, name),
        }
    }
}

// ---------------------------------------------------------------------------------------------
// the job object in the env

/// `getattr(job, name)` for the turn's REA job (`None` when the job has no such attribute).
pub fn job_attr(env: &NativeEnv, rea: &Arc<NativeRea>, id: u64, name: &str) -> Option<Value> {
    match name {
        "cancel" => {
            let event = rea.shared.cancel.clone();
            Some(env.keyed(Arc::as_ptr(rea) as usize ^ 2, || Obj::CancelEvent(event)))
        }
        "close" | "run" | "remaining" | "explanation_metadata" => Some(env.put(Obj::Bound(id, super::static_name(name)))),
        "workspace" => None,
        other => rea.job.attribute(other),
    }
}

/// `job.<method>(...)` for the turn's REA job (Stop's cleanup retry awaits `close()`).
pub fn call_job(env: &NativeEnv, rea: &Arc<NativeRea>, method: &str) -> R<Value> {
    let ctx = Ctx { env, shared: &rea.shared, job: Some(&rea.job) };
    match method {
        "close" => rea.job.close(&ctx).map(|()| Value::Null).map_err(rt_err),
        "remaining" => rea.job.remaining(&ctx).map_err(rt_err),
        "explanation_metadata" => Ok(rea.job.explanation_metadata()),
        "run" => rea.job.run(&ctx).map_err(rt_err),
        other => Err(attribute_error("ReaJob", other)),
    }
}

pub fn set_job_attr(rea: &Arc<NativeRea>, name: &str, value: Value) -> R<()> {
    rea.job.set_attribute(name, value).map_err(|_| attribute_error("ReaJob", name))
}

// ---------------------------------------------------------------------------------------------
// run_owned

/// developer_runtime, the chat loop and the turn of one `run_owned` call.
struct Owned<'a> {
    env: &'a NativeEnv,
    rt: Rt<'a>,
    lp: Value,
    body: Value,
    turn: Value,
    workspace: Option<Arc<ReaWorkspace>>,
    record: String,
    identity: Value,
    job_ref: RefCell<Value>,
}

impl Owned<'_> {
    /// An await inside `asyncio.timeout(job.remaining())` (the scope ends at `deadline_at`).
    fn scoped<T>(&self, deadline_at: f64, body: impl FnOnce() -> R<T>) -> JR<T> {
        let left = deadline_at - super::super::monotonic();
        if left <= 0.0 {
            return Err(JobErr::Timeout(String::new()));
        }
        self.rt.with_timeout(left, body).map_err(job_err)
    }
}

/// The result as Python's `upload` receives it: the REA bytes tags (`{"__bytes__": …}`) as
/// bytes values.
fn decode_bytes(value: &Value) -> Value {
    if let Some(raw) = contract::bytes_of(value) {
        return py::bytes_value(&raw);
    }
    match value {
        Value::Object(map) => Value::Object(map.iter().map(|(k, v)| (k.clone(), decode_bytes(v))).collect()),
        Value::Array(items) => Value::Array(items.iter().map(decode_bytes).collect()),
        other => other.clone(),
    }
}

struct Job<'a> {
    owned: &'a Owned<'a>,
    rea: Arc<NativeRea>,
}

impl Job<'_> {
    fn ctx(&self) -> Ctx<'_> {
        Ctx { env: self.owned.env, shared: &self.rea.shared, job: Some(&self.rea.job) }
    }
}

impl OwnedJob for Job<'_> {
    /// `async with asyncio.timeout(...): result = await job.run()`.
    fn run(&self, deadline_at: f64) -> JR<Value> {
        *lock(&self.rea.shared.window) = Window { deadline_at: Some(deadline_at), expired: false };
        let outcome = self.rea.job.run(&self.ctx());
        let expired = {
            let mut window = lock(&self.rea.shared.window);
            let expired = window.expired;
            *window = Window::default();
            expired
        };
        match outcome {
            Err(JobErr::Cancelled) if expired => Err(JobErr::Timeout(String::new())),
            other => other,
        }
    }
    fn close(&self) -> JR<()> {
        self.rea.job.close(&self.ctx())
    }
    fn cancel_set(&self) -> JR<()> {
        self.rea.shared.cancel.set();
        Ok(())
    }
    fn remaining(&self) -> JR<Value> {
        self.rea.job.remaining(&self.ctx())
    }
    fn get(&self, name: &str) -> JR<Value> {
        match self.rea.job.attribute(name) {
            Some(v) => Ok(v),
            None => no_attribute("ReaJob", name),
        }
    }
    fn set_deadline(&self, deadline: &Value) -> JR<()> {
        self.rea.job.set_attribute("deadline", deadline.clone()).map_err(|m| JobErr::Builtin("TypeError".into(), m))
    }
    fn adapter_attr(&self, name: &str, default: Value) -> JR<Value> {
        self.ctx().adapter_attr(name, Some(default))
    }
    fn explanation_metadata(&self) -> JR<Value> {
        Ok(self.rea.job.explanation_metadata())
    }
}

impl OwnedHost for Owned<'_> {
    fn turn_get(&self, key: &str) -> JR<Value> {
        self.rt.get(&self.turn, key).map_err(job_err)
    }
    fn turn_has(&self, key: &str) -> JR<bool> {
        let found = self.env.call(&self.turn, Some("__contains__"), vec![json!(key)], Map::new(), Mode::Sync, None).map_err(job_err)?;
        Ok(py::truthy(&found))
    }
    fn turn_item(&self, key: &str) -> JR<Value> {
        self.rt.item(&self.turn, key).map_err(job_err)
    }
    fn turn_set(&self, key: &str, value: Value) -> JR<()> {
        self.rt.set(&self.turn, key, value).map_err(job_err)
    }
    fn turn_set_job(&self) -> JR<()> {
        let job = self.job_ref.borrow().clone();
        self.rt.set(&self.turn, "developer_job", job).map_err(job_err)
    }
    fn turn_set_loop(&self) -> JR<()> {
        self.rt.set(&self.turn, "rea_loop", self.lp.clone()).map_err(job_err)
    }
    fn turn_update(&self, pairs: Map<String, Value>) -> JR<()> {
        self.env.update(&self.turn, pairs).map_err(job_err)
    }
    fn record_path(&self) -> String {
        self.record.clone()
    }
    /// `record.with_name(record.stem + '-evidence.json')`.
    fn evidence_path(&self) -> String {
        let path = std::path::Path::new(&self.record);
        let stem = path.file_stem().map(|s| s.to_string_lossy().to_string()).unwrap_or_default();
        path.with_file_name(format!("{stem}-evidence.json")).to_string_lossy().to_string()
    }
    fn private_write(&self, path: &str, value: Value) -> JR<()> {
        self.rt.private_write(&py::path_value(path), &value).map_err(job_err)
    }
    fn job_receipt(&self, state: &str, extra: Map<String, Value>) -> JR<Value> {
        let pairs: Vec<(&str, Value)> = extra.iter().map(|(k, v)| (k.as_str(), v.clone())).collect();
        self.rt.job_receipt(&self.turn, &self.identity, state, pairs).map_err(job_err)
    }
    fn record_failure(&self, path: &str, value: Value) -> JR<()> {
        self.rt.record_failure(&py::path_value(path), &value).map(|_| ()).map_err(job_err)
    }
    fn event(&self, text: &str) -> JR<()> {
        self.rt.event(&self.lp, &self.turn, &json!(text)).map_err(job_err)
    }
    fn upload(&self, result: &Value, deadline_at: f64) -> JR<Value> {
        let result = decode_bytes(result);
        self.scoped(deadline_at, || self.rt.upload(&self.lp, &self.turn, &result))
    }
    fn terminal_message(&self, text: &Value) -> JR<()> {
        self.rt.terminal_message(&self.lp, &self.turn, text).map(|_| ()).map_err(job_err)
    }
    fn finish_lifecycle(&self, clean: bool) -> JR<()> {
        self.rt.finish_lifecycle(&self.lp, &self.turn, clean).map_err(job_err)
    }
    /// `await loop.declare_message(turn['chat_id'], turn['message_id'], turn['auth'], text,
    /// files=[card], guard=turn, file_event=True)`.
    fn declare_message(&self, text: &str, card: &Value, deadline_at: f64) -> JR<Value> {
        self.scoped(deadline_at, || {
            let args = vec![self.rt.item(&self.turn, "chat_id")?, self.rt.item(&self.turn, "message_id")?, self.rt.item(&self.turn, "auth")?, json!(text)];
            let mut kwargs = Map::new();
            kwargs.insert("files".into(), json!([card]));
            kwargs.insert("guard".into(), self.turn.clone());
            kwargs.insert("file_event".into(), json!(true));
            self.rt.awaited(&self.lp, Some("declare_message"), args, kwargs)
        })
    }
    /// `status, _, _ = await loop.exchange('DELETE', '/api/v1/files/' + quote(file_id, safe=''),
    /// turn['auth'], None, timeout=3)`.
    fn delete_file(&self, file_id: &Value) -> JR<Value> {
        let attempt = || -> R<Value> {
            let path = format!("/api/v1/files/{}", py::quote(file_id)?);
            let auth = self.rt.item(&self.turn, "auth")?;
            let (status, _) = self.rt.exchange(&self.lp, "DELETE", &path, &auth, None, Some(3.0))?;
            Ok(status)
        };
        attempt().map_err(job_err)
    }
    fn cancelled_text(&self) -> JR<Value> {
        self.rt.attr(&self.lp, "CANCELLED").map_err(job_err)
    }
    fn identity(&self) -> Value {
        self.identity.clone()
    }
    fn loop_time(&self) -> JR<f64> {
        Ok(super::super::monotonic())
    }
    /// `ReaJob(workspace, turn['developer_contract'], body['model'],
    /// import_receipt=turn.get('rea_import_receipt'), notify=notify, **options)`.
    fn make_job(&self, presence_penalty: &Value, thinking: &Value, explanation_mode: &Value) -> JR<Box<dyn OwnedJob + '_>> {
        let contract_value = self.rt.item(&self.turn, "developer_contract").map_err(job_err)?;
        let model = self.rt.item(&self.body, "model").map_err(job_err)?;
        let import_receipt = self.rt.get(&self.turn, "rea_import_receipt").map_err(job_err)?;
        let Some(workspace) = self.workspace.clone() else {
            return no_attribute("NoneType", "list_files");
        };
        let notify = Notify { lp: self.lp.clone(), turn: self.turn.clone(), record: py::path_value(&self.record), identity: self.identity.clone() };
        let shared = Arc::new(Shared { cancel: Event::new(), workspace, adapter: Mutex::new(None), notify: Some(notify), window: Mutex::new(Window::default()) });
        let ctx = Ctx { env: self.env, shared: &shared, job: None };
        let options = rj::Options {
            presence_penalty: presence_penalty.clone(),
            thinking: thinking.clone(),
            explanation_mode: explanation_mode.clone(),
            default_generator: true,
        };
        let job = ReaJob::new(&ctx, &contract_value, &model, &import_receipt, options)?;
        let rea = Arc::new(NativeRea { job, shared });
        *self.job_ref.borrow_mut() = self.env.put(Obj::Rea(rea.clone()));
        Ok(Box::new(Job { owned: self, rea }))
    }
}

/// `await rea_job.run_owned(loop, body, turn, workspace, record, identity, *,
/// presence_penalty=None, thinking=None, explanation_mode='named-review-wrapper-v1')`.
pub fn run_owned(env: &NativeEnv, args: &[Value], kwargs: &Map<String, Value>) -> R<Value> {
    let arg = |i: usize| args.get(i).cloned().unwrap_or(Value::Null);
    let workspace = match env.obj(&arg(3)).as_deref() {
        Some(Obj::ReaWorkspace(ws)) => Some(ws.clone()),
        _ => None,
    };
    let record = py::path_of(&arg(4), "with_name").unwrap_or_else(|_| py::str_of(&arg(4)));
    let owned = Owned {
        env,
        rt: Rt::new(env),
        lp: arg(0),
        body: arg(1),
        turn: arg(2),
        workspace,
        record,
        identity: arg(5),
        job_ref: RefCell::new(Value::Null),
    };
    let presence_penalty = kwargs.get("presence_penalty").cloned().unwrap_or(Value::Null);
    let thinking = kwargs.get("thinking").cloned().unwrap_or(Value::Null);
    let mode = kwargs.get("explanation_mode").cloned().unwrap_or_else(|| json!(rj::NAMED_EXPLANATION_MODE));
    rj::run_owned(&owned, &presence_penalty, &thinking, &mode).map(|()| Value::Null).map_err(rt_err)
}

/// `controller._project(user, slug)`: `(workspace, imported)` (the env keeps the workspace).
pub fn project(env: &NativeEnv, user: &Value, slug: &Value) -> R<Value> {
    let (workspace, imported) = env.0.sessions.project(user, slug).map_err(super::rt_sess)?;
    let handle = env.put(Obj::ReaWorkspace(Arc::new(ReaWorkspace(Mutex::new(workspace)))));
    Ok(py::tuple(vec![handle, imported]))
}

/// The reference of `rea_job.run_owned`.
pub fn runner() -> Value {
    reference("function", super::REA_RUNNER)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rea_errors_keep_their_python_classes() {
        // `except (OSError, ValueError, TimeoutError)` in run_owned catches a ReaError (ValueError)
        // with its reason as str(error) and its detail.
        let e = adapter_err(AErr::Rea("rea_prerequisite_missing".into(), json!({"path": "x"})));
        assert!(e.is("ReaError") && e.is("ValueError") && e.os_value_timeout());
        assert_eq!(e.message(), "rea_prerequisite_missing");
        assert!(adapter_err(AErr::Cancelled).cancelled());
        // Round trip through the runtime: the class list survives, CancelledError stays a BaseException.
        assert_eq!(rt_err(e.clone()), RtErr::Exc(Exc { kinds: vec!["ReaError".into(), "ValueError".into(), "Exception".into(), "BaseException".into()],
                                                      message: "rea_prerequisite_missing".into(), id: None }));
        assert_eq!(rt_err(JobErr::Cancelled), RtErr::Cancelled);
        assert!(job_err(RtErr::timeout("")).is("TimeoutError") && job_err(RtErr::timeout("")).message().is_empty());
        assert!(rt_err(JobErr::Timeout(String::new())).is("OSError"));
        assert!(job_err(RtErr::Cancelled).cancelled());
    }

    #[test]
    fn upload_receives_bytes_values() {
        let result = json!({"name": "a.zip", "payload": contract::bytes_value(b"PK\x03\x04"), "nested": [contract::bytes_value(b"x")], "sha256": "s"});
        let decoded = decode_bytes(&result);
        assert_eq!(py::bytes_like(&decoded["payload"]).unwrap(), b"PK\x03\x04");
        assert_eq!(py::bytes_like(&decoded["nested"][0]).unwrap(), b"x");
        assert_eq!(decoded["sha256"], json!("s"));
    }

    #[test]
    fn transport_errors_read_as_python_formats_them() {
        assert_eq!(exception_text(&json!({"kind": "ValueError", "args": ["local_model_invalid"]})), "local_model_invalid");
        assert_eq!(exception_text(&json!({"kind": "OSError", "args": [61, "Connection refused"]})), "[Errno 61] Connection refused");
        assert_eq!(exception_text(&json!({"kind": "TimeoutError", "args": []})), "");
    }

    #[test]
    fn the_model_address_is_fixed_and_refused_under_isolation() {
        // cfg(test) is test isolation: without the differential's redirection nothing reaches the engine.
        if std::env::var_os("EARENDEL_TEST_DIAGNOSTICS_OLLAMA").is_none() {
            assert_eq!(model_address(), "127.0.0.1:1");
            assert_eq!(model_port(), 1);
        }
    }
}

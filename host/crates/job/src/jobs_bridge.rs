//! Test tooling: the developer job as a bridge object (`earendel_core::objects`), with the
//! Python objects of the unchanged tests behind the host traits of `jobs_host`.
//!
//! Every call from the Python proxy (tests/rust_port/jobs/proxy.py) carries the job's Python
//! collaborators as handles in `__objects__` (handles live only for one bridge call), the module
//! constants the Python code reads at call time in `__state__`, and the bound arguments, encoded
//! with tests/rust_port/jobs/adapter.py. Rust reaches each Python object through the adapter
//! (`adapter.call(target, method, args, kwargs, opts)`), which decodes arguments, awaits
//! coroutines on the test's loop (racing the caller's cancellation, inside `asyncio.timeout` and
//! with `_STREAM_PROGRESS`/`LIVE` set as the job sets them), and answers `{'ok': value}` or
//! `{'error': {...}}` with the exception's classes, message, id and the attributes the job reads.

use crate::developer_acceptance as acc;
use crate::developer_job::{ClassAttrs, Host, Job, Kind, Transport};
use crate::developer_jobs::JobsConfig;
use crate::developer_review_v2::{self as v2, ChatCall, Fut, Generated, PyFail};
use crate::developer_tools::ToolsConfig;
use crate::jobs_host::{Callable, Cancel, JobError, Scope, Workspace, JR};
use crate::jobs_py::{self as py, get, s};
use earendel_core::developer_context::{pyobj, WorkspaceLimits};
use earendel_core::objects::BridgeObject;
use earendel_core::rpc::PyObject;
use serde_json::{json, Map, Value};
use std::cell::RefCell;
use std::collections::{BTreeSet, HashMap};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex, OnceLock};

// ---------------------------------------------------------------------------------------------
// Exceptions across the bridge

const STASH_BIT: u64 = 1 << 52;
static NEXT_STASH: AtomicU64 = AtomicU64::new(1);

fn stash_table() -> &'static Mutex<HashMap<u64, JobError>> {
    static T: OnceLock<Mutex<HashMap<u64, JobError>>> = OnceLock::new();
    T.get_or_init(Default::default)
}

/// A [`JobError`] as the [`PyFail`] other ports take; its attributes wait under an id.
pub fn stash(error: JobError) -> PyFail {
    if error.attrs.is_empty() {
        if let PyFail::Raise { .. } = error.fail {
            return error.fail;
        }
    }
    let id = STASH_BIT | NEXT_STASH.fetch_add(1, Ordering::Relaxed);
    let kinds = error.kinds();
    let message = error.message().to_string();
    stash_table().lock().unwrap().insert(id, error);
    PyFail::Callback { kinds, message, id: Some(id) }
}

/// A [`PyFail`] back as the job's error, attributes included.
pub fn attach_attrs(fail: PyFail) -> JobError {
    if let PyFail::Callback { id: Some(id), .. } = &fail {
        if id & STASH_BIT != 0 {
            if let Some(error) = stash_table().lock().unwrap().get(id).cloned() {
                return error;
            }
        } else if let Some(attrs) = CURRENT.with(|c| c.borrow().as_ref().map(|cur| cur.adapter.clone())).and_then(|adapter| {
            adapter.call("error_attrs", vec![json!(id)], Map::new()).ok()
        }) {
            return JobError { fail, attrs: Box::new(attrs.as_object().cloned().unwrap_or_default()) };
        }
    }
    JobError { fail, attrs: Box::default() }
}

/// The reply that raises `error` in the Python caller.
fn raise_reply(error: JobError) -> Value {
    let error = match &error.fail {
        PyFail::Callback { id: Some(id), .. } if id & STASH_BIT != 0 => stash_table().lock().unwrap().remove(id).unwrap_or(error),
        _ => error,
    };
    let python_id = match &error.fail {
        PyFail::Callback { id: Some(id), .. } if id & STASH_BIT == 0 => json!(id),
        _ => Value::Null,
    };
    let mut out = Map::new();
    out.insert(pyobj::RAISE.into(), s(&error.type_name()));
    out.insert("msg".into(), s(error.message()));
    out.insert("kinds".into(), json!(error.kinds()));
    out.insert("id".into(), python_id);
    out.insert("attrs".into(), Value::Object((*error.attrs).clone()));
    Value::Object(out)
}

fn from_error_data(e: &Value) -> JobError {
    let kinds: Vec<String> = py::list(&e["kinds"]).iter().map(py::str_of).collect();
    let id = e["id"].as_u64();
    JobError {
        fail: PyFail::Callback { kinds, message: py::str_of(&e["message"]), id },
        attrs: Box::new(e["attrs"].as_object().cloned().unwrap_or_default()),
    }
}

// ---------------------------------------------------------------------------------------------
// The adapter and the Python collaborators

#[derive(Clone)]
struct Current {
    adapter: PyObject,
    objects: Map<String, Value>,
}

thread_local! {
    static CURRENT: RefCell<Option<Current>> = const { RefCell::new(None) };
}

#[derive(Clone)]
pub struct Adapter(pub PyObject);

impl Adapter {
    fn reply(&self, value: Value) -> JR<Value> {
        if let Some(e) = value.get("error") {
            return Err(from_error_data(e));
        }
        Ok(value.get("ok").cloned().unwrap_or(Value::Null))
    }

    /// `target.method(*args, **kwargs)` (or `target(...)`), awaited when `opts.await`.
    pub fn call(&self, target: &Value, method: Option<&str>, args: Vec<Value>, kwargs: Map<String, Value>, opts: Value) -> JR<Value> {
        let reply = self.0.call(
            "call",
            vec![target.clone(), method.map(s).unwrap_or(Value::Null), Value::Array(args), Value::Object(kwargs), opts],
            Map::new(),
        )?;
        self.reply(reply)
    }

    fn op(&self, name: &str, args: Vec<Value>) -> JR<Value> {
        let reply = self.0.call(name, args, Map::new())?;
        self.reply(reply)
    }
}

fn opts(awaited: bool, scope: &Scope) -> Value {
    json!({"await": awaited, "deadline": scope.deadline.map(py::float), "stream": scope.stream, "live": scope.live})
}

/// A Python callable passed by handle.
pub struct PyCallable {
    adapter: Adapter,
    target: Value,
}

impl Callable for PyCallable {
    fn identity(&self) -> u64 {
        if self.target.is_string() {
            // A late reference: the object the job holds now.
            return self.adapter.op("identity", vec![self.target.clone()]).ok().and_then(|v| v.as_u64()).unwrap_or(0);
        }
        self.target.get("__handle__").and_then(Value::as_u64).unwrap_or(0)
    }
    fn call<'a>(&'a self, args: Vec<Value>, kwargs: Map<String, Value>, scope: Scope) -> Fut<'a, JR<Value>> {
        Box::pin(async move { self.adapter.call(&self.target, None, args, kwargs, opts(true, &scope)) })
    }
    fn call_sync(&self, args: Vec<Value>, kwargs: Map<String, Value>) -> JR<Value> {
        self.adapter.call(&self.target, None, args, kwargs, opts(false, &Scope::default()))
    }
}

/// The job's `asyncio.Event`.
pub struct PyCancel {
    adapter: Adapter,
    event: Value,
}

impl Cancel for PyCancel {
    fn is_set(&self) -> bool {
        self.adapter.call(&self.event, Some("is_set"), vec![], Map::new(), json!({"await": false})).map(|v| py::truthy(&v)).unwrap_or(false)
    }
    fn set(&self) {
        let _ = self.adapter.op("cancel_set", vec![self.event.clone()]);
    }
    fn as_value(&self) -> Value {
        self.event.clone()
    }
}

/// A Python workspace (or a test fake) passed by handle.
pub struct PyWorkspace {
    adapter: Adapter,
    target: Value,
    class: Value,
}

impl PyWorkspace {
    fn m(&self, name: &str, args: Vec<Value>, kwargs: Map<String, Value>) -> JR<Value> {
        self.adapter.call(&self.target, Some(name), args, kwargs, json!({"await": false}))
    }
    fn am(&self, name: &str, args: Vec<Value>, kwargs: Map<String, Value>) -> JR<Value> {
        self.adapter.call(&self.target, Some(name), args, kwargs, json!({"await": true}))
    }
}

fn kw(pairs: Vec<(&str, Value)>) -> Map<String, Value> {
    pairs.into_iter().map(|(k, v)| (k.to_string(), v)).collect()
}

impl Workspace for PyWorkspace {
    fn has(&self, name: &str) -> bool {
        let mode = match name {
            "check_identity" => "callable",
            "observe_app" | "commands" | "check_web" => "hasattr",
            _ => "not_none",
        };
        self.adapter.op("has", vec![self.target.clone(), s(name), s(mode)]).map(|v| py::truthy(&v)).unwrap_or(false)
    }
    fn root(&self) -> JR<Option<String>> {
        let value = self.adapter.op("root", vec![self.target.clone()])?;
        Ok(value.as_str().map(String::from))
    }
    fn list_files(&self) -> JR<Value> {
        self.m("list_files", vec![], Map::new())
    }
    fn read_file(&self, path: &Value) -> JR<Value> {
        self.m("read_file", vec![path.clone()], Map::new())
    }
    fn write_file(&self, path: &Value, text: &Value) -> JR<()> {
        self.m("write_file", vec![path.clone(), text.clone()], Map::new()).map(|_| ())
    }
    fn rollback_file(&self, path: &Value) -> JR<()> {
        self.m("rollback_file", vec![path.clone()], Map::new()).map(|_| ())
    }
    fn delete_file(&self, path: &Value) -> JR<Value> {
        self.m("delete_file", vec![path.clone()], Map::new())
    }
    fn read_output(&self, path: &Value, limit: usize) -> JR<Value> {
        self.m("read_output", vec![path.clone(), json!(limit)], Map::new())
    }
    fn read_output_bytes(&self, path: &str, limit: usize) -> JR<Option<Vec<u8>>> {
        if !self.has("read_output_bytes") {
            return Ok(None);
        }
        match self.m("read_output_bytes", vec![s(path), json!(limit)], Map::new()) {
            Ok(value) => Ok(py::bytes_of(&value)),
            Err(error) if error.is("ValueError") || error.is("OSError") || error.is("WorkspaceError") => Ok(None),
            Err(error) => Err(error),
        }
    }
    fn parts(&self, path: &Value) -> JR<()> {
        self.m("_parts", vec![path.clone()], Map::new()).map(|_| ())
    }
    fn lock(&self) -> JR<()> {
        self.adapter.op("lock", vec![self.target.clone()]).map(|_| ())
    }
    fn unlock(&self) -> JR<()> {
        self.adapter.op("unlock", vec![self.target.clone()]).map(|_| ())
    }
    fn running(&self) -> JR<bool> {
        Ok(py::truthy(&self.adapter.op("attr", vec![self.target.clone(), s("_running")])?))
    }
    fn prerequisites(&self) -> JR<Value> {
        self.m("prerequisites", vec![], Map::new())
    }
    fn commands(&self) -> JR<Value> {
        self.m("commands", vec![], Map::new())
    }
    fn check_identity(&self, profile: &Value, path: &Value) -> JR<Value> {
        self.m("check_identity", vec![profile.clone(), path.clone()], Map::new())
    }
    fn run<'a>(&'a self, profile: Value, path: Value, cancel: Value, timeout: Value) -> Fut<'a, JR<Value>> {
        Box::pin(async move { self.am("run", vec![profile, path], kw(vec![("cancel_event", cancel), ("timeout", timeout)])) })
    }
    fn run_command<'a>(&'a self, argv: Value, cancel: Option<Value>, timeout: Value, stdin: Option<Value>) -> Fut<'a, JR<Value>> {
        Box::pin(async move {
            let mut kwargs = Map::new();
            if let Some(cancel) = cancel {
                kwargs.insert("cancel_event".into(), cancel);
            }
            kwargs.insert("timeout".into(), timeout);
            if let Some(stdin) = stdin {
                kwargs.insert("stdin".into(), stdin);
            }
            self.am("run_command", vec![argv], kwargs)
        })
    }
    fn run_shell<'a>(&'a self, line: Value, cancel: Value, timeout: Value, stdin: Value) -> Fut<'a, JR<Value>> {
        Box::pin(async move { self.am("run_shell", vec![line], kw(vec![("cancel_event", cancel), ("timeout", timeout), ("stdin", stdin)])) })
    }
    fn observe_app<'a>(&'a self, seconds: Value, keys: Value, cancel: Value, screen: Value, screen_after: Value) -> Fut<'a, JR<Value>> {
        Box::pin(async move {
            self.am("observe_app", vec![seconds, keys], kw(vec![("cancel_event", cancel), ("screen", screen), ("screen_after", screen_after)]))
        })
    }
    fn remove_output(&self, path: &str) -> JR<()> {
        self.m("remove_output", vec![s(path)], Map::new()).map(|_| ())
    }
    fn write_output(&self, path: &str, data: &Value) -> JR<()> {
        self.m("write_output", vec![s(path), data.clone()], Map::new()).map(|_| ())
    }
    fn remove_stray_outputs(&self) -> JR<Value> {
        self.m("remove_stray_outputs", vec![], Map::new())
    }
    fn install_package(&self, name: &Value, ecosystem: &Value) -> JR<Value> {
        self.m("install_package", vec![name.clone(), ecosystem.clone()], Map::new())
    }
    fn package_app(&self) -> JR<()> {
        self.m("package_app", vec![], Map::new()).map(|_| ())
    }
    fn export_zip(&self) -> JR<Value> {
        self.m("export_zip", vec![], Map::new())
    }
    fn read_memory(&self) -> JR<Value> {
        self.m("read_memory", vec![], Map::new())
    }
    fn write_memory(&self, text: &str) -> JR<()> {
        self.m("write_memory", vec![s(text)], Map::new()).map(|_| ())
    }
    fn data_inspect(&self, data_id: &Value) -> JR<Value> {
        self.adapter.op("data_inspect", vec![self.target.clone(), data_id.clone()])
    }
    fn discard_migration(&self, stage: &Value) -> JR<()> {
        self.m("discard_migration", vec![stage_object(stage)], Map::new()).map(|_| ())
    }
    fn promote_migration(&self, stage: &Value, cancel: Value) -> JR<Value> {
        self.m("promote_migration", vec![stage_object(stage)], kw(vec![("cancel_event", cancel)]))
    }
    fn recover_migration_promotion(&self, stage: &Value) -> JR<Value> {
        self.m("recover_migration_promotion", vec![stage_object(stage)], Map::new())
    }
    fn stage_migration<'a>(&'a self, data_id: Value, version: Value, path: Value, cancel: Value, timeout: Value) -> Fut<'a, JR<Value>> {
        Box::pin(async move {
            // The stage is a host capability: Rust reads its view, the workspace gets the object back.
            let kept = self.adapter.call(
                &self.target,
                Some("stage_migration"),
                vec![data_id, version, path],
                kw(vec![("cancel_event", cancel), ("timeout", timeout)]),
                json!({"await": true, "keep": true}),
            )?;
            let mut view = kept["value"].clone();
            if let Some(m) = view.as_object_mut().filter(|_| pyobj::kind(&kept["value"]).is_none()) {
                m.insert(STAGE_REF.into(), kept["ref"].clone());
            }
            Ok(view)
        })
    }
    fn open_fresh<'a>(&'a self, root: &'a std::path::Path) -> Fut<'a, JR<Box<dyn Workspace + 'a>>> {
        Box::pin(async move {
            let made = self.adapter.call(&self.class, None, vec![s(&root.to_string_lossy())], Map::new(), json!({"await": false}))?;
            Ok(Box::new(PyWorkspace { adapter: self.adapter.clone(), target: made, class: self.class.clone() }) as Box<dyn Workspace + 'a>)
        })
    }
}

const STAGE_REF: &str = "\u{0}stage";

/// The stage object a workspace handed out, for the workspace again.
fn stage_object(stage: &Value) -> Value {
    stage.get(STAGE_REF).cloned().unwrap_or_else(|| stage.clone())
}

/// The acceptance module's view of the job's workspace.
pub struct AccWorkspace<'w>(pub &'w dyn Workspace);

fn acc_run<'a>(w: &'a dyn Workspace, argv: Vec<Value>, options: acc::RunOptions) -> Fut<'a, Result<Value, PyFail>> {
    Box::pin(async move {
        let stdin = options.stdin.map(|b| py::bytes_value(&b));
        w.run_command(Value::Array(argv), options.cancel_event, options.timeout, stdin).await.map_err(JobError::into_fail)
    })
}

impl acc::Workspace for AccWorkspace<'_> {
    fn write_file<'a>(&'a self, path: &'a str, text: Value) -> Fut<'a, Result<Value, PyFail>> {
        Box::pin(async move { self.0.write_file(&s(path), &text).map(|_| Value::Null).map_err(JobError::into_fail) })
    }
    fn run_command<'a>(&'a self, argv: Vec<Value>, options: acc::RunOptions) -> Fut<'a, Result<Value, PyFail>> {
        acc_run(self.0, argv, options)
    }
    fn has_root(&self) -> Result<bool, PyFail> {
        Ok(self.0.root().map_err(JobError::into_fail)?.is_some_and(|root| !root.is_empty()))
    }
    fn has(&self, name: &str) -> Result<bool, PyFail> {
        Ok(self.0.has(name))
    }
    fn write_output(&self, path: &str, payload: &[u8]) -> Result<(), PyFail> {
        self.0.write_output(path, &py::bytes_value(payload)).map_err(JobError::into_fail)
    }
    fn remove_output(&self, path: &str) -> Result<(), PyFail> {
        self.0.remove_output(path).map_err(JobError::into_fail)
    }
}

struct AccOwned<'w>(Box<dyn Workspace + 'w>);

impl acc::Workspace for AccOwned<'_> {
    fn write_file<'a>(&'a self, path: &'a str, text: Value) -> Fut<'a, Result<Value, PyFail>> {
        Box::pin(async move { self.0.write_file(&s(path), &text).map(|_| Value::Null).map_err(JobError::into_fail) })
    }
    fn run_command<'a>(&'a self, argv: Vec<Value>, options: acc::RunOptions) -> Fut<'a, Result<Value, PyFail>> {
        acc_run(self.0.as_ref(), argv, options)
    }
}

/// `Workspace(root)` for the acceptance oracle.
pub struct AccFactory<'w>(pub &'w dyn Workspace);

impl acc::WorkspaceFactory for AccFactory<'_> {
    fn open<'a>(&'a self, root: &'a std::path::Path) -> Fut<'a, Result<Box<dyn acc::Workspace + 'a>, PyFail>> {
        Box::pin(async move {
            let fresh = self.0.open_fresh(root).await.map_err(JobError::into_fail)?;
            Ok(Box::new(AccOwned(fresh)) as Box<dyn acc::Workspace + 'a>)
        })
    }
}

/// The Python schema object and validator for a named schema (review v2 and acceptance), so an
/// injected generator receives the objects it would receive from Python.
pub fn v2_schema_args(name: &str, schema: &Value) -> JR<(Value, Value)> {
    let current = CURRENT.with(|c| c.borrow().clone());
    let Some(current) = current else {
        return Ok((schema.clone(), Value::Null));
    };
    let schemas = current.objects.get("schemas").cloned().unwrap_or(Value::Null);
    let python_schema = get(&schemas, name).clone();
    if python_schema.is_null() {
        return Ok((schema.clone(), Value::Null));
    }
    let validator_for = current.objects.get("validator_for").cloned().unwrap_or(Value::Null);
    let adapter = Adapter(current.adapter.clone());
    let validator = adapter.call(&validator_for, None, vec![python_schema.clone()], Map::new(), json!({"await": false}))?;
    Ok((python_schema, validator))
}

/// The transport behind `ollama_generate` / `make_brief` defaults: the Python `chat_turn` the
/// bridge passes, or the Rust one.
pub struct NativeChat<'h> {
    pub h: &'h Host<'h>,
    pub scope: Scope,
    pub python: Option<&'h dyn Callable>,
}

impl v2::Chat for NativeChat<'_> {
    fn chat<'a>(&'a self, model: &'a Value, messages: Value, tools: Value, call: ChatCall) -> Fut<'a, Generated> {
        Box::pin(async move {
            let mut args = vec![model.clone(), messages.clone(), tools.clone()];
            let mut kwargs = Map::new();
            if call.timeout_keyword {
                kwargs.insert("timeout".into(), call.timeout.clone());
            } else {
                args.push(call.timeout.clone());
            }
            if let Some(port) = &call.port {
                kwargs.insert("port".into(), port.clone());
            }
            kwargs.insert("format_schema".into(), call.format_schema.clone());
            if let Some(think) = &call.think {
                kwargs.insert("think".into(), think.clone());
            }
            kwargs.insert("num_predict".into(), call.num_predict.clone());
            if let Some(budget) = call.think_budget {
                kwargs.insert("think_budget".into(), pycompat::json::float(budget));
            }
            let result = match self.python {
                Some(f) => f.call(args, kwargs, self.scope.clone()).await,
                None => native_chat(model, messages, tools, &call).await,
            };
            let value = result.map_err(JobError::into_fail)?;
            py::unpack2(value).map_err(JobError::into_fail)
        })
    }
}

async fn native_chat(model: &Value, messages: Value, tools: Value, call: &ChatCall) -> JR<Value> {
    use crate::ollama;
    let port = call.port.as_ref().and_then(Value::as_u64).unwrap_or(11434) as u16;
    let turn = ollama::ChatTurn {
        model: py::str_of(model),
        messages,
        tools,
        timeout: py::num(&call.timeout),
        port,
        format_schema: (!call.format_schema.is_null()).then(|| call.format_schema.clone()),
        think: call.think.clone().unwrap_or(json!(false)),
        num_predict: call.num_predict.clone(),
        num_ctx: Value::Null,
        model_sampling: false,
        think_budget: call.think_budget,
        actor_num_ctx: json!(crate::developer_tools::actor_num_ctx()),
        keep_alive: s(ollama::KEEP_ALIVE),
        stream_limit: crate::developer_tools::STREAM_LIMIT_BYTES,
        max_plan_bytes: crate::developer_jobs::MAX_PLAN_BYTES,
    };
    let mut sink = earendel_core::ollama_stream::NoSink;
    match ollama::chat_turn(&turn, &mut sink, std::future::pending::<()>()).await {
        Ok((reply, metrics)) => Ok(py::tuple(vec![reply, Value::Object(metrics)])),
        Err(ollama::Raised(raised)) => Err(raised_error(&raised)),
    }
}

fn raised_error(raised: &Value) -> JobError {
    let kind = py::str_of(&raised["kind"]);
    let message = py::list(&raised["args"]).first().map(py::str_of).unwrap_or_default();
    let mut error = JobError::raise(&kind, message);
    if let Some(m) = raised.get("metrics") {
        error = error.with("metrics", m.clone());
    }
    error
}

/// The plan checks `generate_plan` runs on the parsed reply (`plan_schema_for_messages`,
/// `validate_plan`, `validate_review`), keeping the job's own exception.
struct PlanChecks<'a> {
    cfg: &'a JobsConfig,
    messages: Value,
    error: Option<JobError>,
}

impl crate::ollama::PlanHooks for PlanChecks<'_> {
    fn schema(&mut self, profile: &str) -> Result<Value, crate::ollama::Raised> {
        if profile == "review" {
            earendel_core::developer_review::review_schema(crate::developer_jobs::plan_schema())
                .map_err(|e| crate::ollama::Raised(json!({"kind": e.kind, "args": [e.msg]})))
        } else {
            Ok(crate::developer_jobs::plan_schema_for_messages(&self.messages, self.cfg))
        }
    }

    fn finish(&mut self, value: Value, migration_allowed: Option<bool>) -> Result<Value, earendel_core::ollama_stream::HookRaise> {
        let checked = crate::developer_jobs::validate_plan(&value, migration_allowed.unwrap_or(false), self.cfg.max_plan_bytes)
            .and_then(|plan| match migration_allowed {
                // generate_review: the strict plan, then the review-only boundary.
                None => earendel_core::developer_review::validate_review(&plan).map(|_| plan).map_err(JobError::from),
                Some(_) => Ok(plan),
            });
        checked.map_err(|error| {
            let value_error = error.is("ValueError");
            self.error = Some(error);
            earendel_core::ollama_stream::HookRaise { object: Value::Null, value_error, timeout: false, incomplete: false }
        })
    }
}

/// `generate_plan` / `generate_review` over the Rust transport (the production defaults of
/// DeveloperJob's generator and reviewer).
pub struct NativePlan {
    pub review: bool,
    pub cfg: JobsConfig,
    pub port: u16,
}

impl Callable for NativePlan {
    fn identity(&self) -> u64 {
        self as *const NativePlan as u64
    }
    fn call<'a>(&'a self, args: Vec<Value>, kwargs: Map<String, Value>, _scope: Scope) -> Fut<'a, JR<Value>> {
        Box::pin(async move {
            let model = args.first().cloned().unwrap_or(Value::Null);
            let messages = args.get(1).cloned().unwrap_or(Value::Null);
            let call = crate::ollama::PlanCall {
                model: py::str_of(&model),
                messages: messages.clone(),
                timeout: kwargs.get("timeout").and_then(py::num),
                port: self.port,
                model_default_thinking: json!(false),
                response_profile: s(if self.review { "review" } else { "implement" }),
                response_schema: Value::Null,
                validator: "none".into(),
                structured_presence_penalty: Value::Null,
                structured_thinking: Value::Null,
                max_plan_bytes: self.cfg.max_plan_bytes,
            };
            let mut checks = PlanChecks { cfg: &self.cfg, messages, error: None };
            let mut sink = earendel_core::ollama_stream::NoSink;
            match crate::ollama::generate_plan(&call, &mut checks, &mut sink, std::future::pending::<()>()).await {
                Ok((plan, metrics)) => Ok(py::tuple(vec![plan, Value::Object(metrics)])),
                Err(crate::ollama::Raised(raised)) if raised["kind"] == "object" => {
                    let mut error = checks.error.take().unwrap_or_else(|| JobError::value("local_model_invalid"));
                    if let Some(m) = raised.get("metrics") {
                        error = error.with("metrics", m.clone());
                    }
                    Err(error)
                }
                Err(crate::ollama::Raised(raised)) => Err(raised_error(&raised)),
            }
        })
    }
    fn call_sync(&self, _args: Vec<Value>, _kwargs: Map<String, Value>) -> JR<Value> {
        Err(JobError::raise("TypeError", "generate_plan is a coroutine function"))
    }
}

/// The Rust model transport (production defaults; the bridge passes Python ones).
pub struct NativeTransport;

impl Transport for NativeTransport {
    fn thinking_supported<'a>(&'a self, model: &'a Value) -> Fut<'a, JR<bool>> {
        Box::pin(async move {
            static CACHE: OnceLock<Mutex<Map<String, Value>>> = OnceLock::new();
            let cache = CACHE.get_or_init(Default::default);
            let known = cache.lock().unwrap().clone();
            let model = py::str_of(model);
            match crate::ollama::thinking_supported(&model, 11434, &known).await {
                Ok(t) => {
                    if t.cache {
                        cache.lock().unwrap().insert(model, json!(t.value));
                    }
                    Ok(t.value)
                }
                Err(_) => Ok(true),
            }
        })
    }

    fn engine_answers<'a>(&'a self, limit: f64) -> Fut<'a, JR<bool>> {
        Box::pin(async move {
            use tokio::io::{AsyncBufReadExt, AsyncWriteExt};
            let deadline = crate::jobs_host::monotonic() + limit;
            while crate::jobs_host::monotonic() < deadline {
                let attempt = async {
                    let stream = tokio::net::TcpStream::connect(("127.0.0.1", 11434)).await.ok()?;
                    let mut stream = tokio::io::BufReader::new(stream);
                    stream.get_mut().write_all(b"GET /api/version HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n").await.ok()?;
                    let mut line = Vec::new();
                    stream.read_until(b'\n', &mut line).await.ok()?;
                    Some(line.windows(5).any(|w| w == b" 200 "))
                };
                if let Ok(Some(true)) = tokio::time::timeout(std::time::Duration::from_secs(4), attempt).await {
                    return Ok(true);
                }
                tokio::time::sleep(std::time::Duration::from_secs(2)).await;
            }
            Ok(false)
        })
    }
}

// ---------------------------------------------------------------------------------------------
// Preferences file (developer_memory.read_preferences / write_preferences)

/// {} when missing, a link, too large or damaged.
pub fn read_preferences(path: &str) -> Value {
    use std::io::Read;
    use std::os::unix::fs::OpenOptionsExt;
    let max = earendel_core::developer_memory::MAX_PREFERENCES_BYTES;
    let Ok(file) = std::fs::OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK).open(path) else {
        return json!({});
    };
    let Ok(meta) = file.metadata() else { return json!({}) };
    if !meta.file_type().is_file() || meta.len() as usize > max {
        return json!({});
    }
    let mut data = Vec::new();
    if file.take(max as u64 + 1).read_to_end(&mut data).is_err() {
        return json!({});
    }
    let Ok(value) = pyobj::loads_bytes(&data, &pyobj::Loads::default()) else { return json!({}) };
    let Some(map) = py::plain_dict(&value) else { return json!({}) };
    let mut out = Map::new();
    for key in ["language", "numbers", "dates"] {
        if let Some(v) = map.get(key).filter(|v| v.as_str().is_some_and(|t| !pycompat::text::strip(t).is_empty())) {
            if let Ok(line) = earendel_core::developer_memory::one_line(v, 60) {
                out.insert(key.into(), s(&line));
            }
        }
    }
    Value::Object(out)
}

/// Atomic private write; an existing link at the path is refused (OSError), never followed.
pub fn write_preferences(path: &str, value: &Value) -> JR<()> {
    use std::io::Write;
    use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
    let payload = py::dumps(value, &pycompat::json::Dumps::new().ascii(false).sorted(true))?;
    if payload.len() > earendel_core::developer_memory::MAX_PREFERENCES_BYTES {
        return Err(JobError::value("preferences_too_large"));
    }
    match std::fs::symlink_metadata(path) {
        Ok(info) if !info.file_type().is_file() || info.nlink() != 1 => return Err(JobError::raise("OSError", "unsafe_preferences_path")),
        Ok(_) => {}
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
        Err(e) => return Err(JobError::raise("OSError", e.to_string())),
    }
    let temporary = format!("{path}.{}.tmp", std::process::id());
    let outcome = (|| -> std::io::Result<()> {
        let mut file = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .custom_flags(libc::O_NOFOLLOW)
            .mode(0o600)
            .open(&temporary)?;
        file.write_all(payload.as_bytes())?;
        drop(file);
        std::fs::rename(&temporary, path)
    })();
    let _ = std::fs::remove_file(&temporary);
    outcome.map_err(|e| JobError::raise("OSError", e.to_string()))
}

// ---------------------------------------------------------------------------------------------
// The bridge object

/// The Python collaborators of one call.
struct Parts {
    adapter: Adapter,
    workspace: PyWorkspace,
    cancel: PyCancel,
    callables: HashMap<String, PyCallable>,
    overrides: HashMap<String, PyCallable>,
    transport: NativeTransport,
}

const CALLABLES: [&str; 16] = [
    "generator",
    "reviewer",
    "chat",
    "notify",
    "briefer",
    "progress_observer",
    "live_sink",
    "acceptance_generate",
    "contract_generate",
    "judge_generate",
    "vision",
    "review_v2_generate",
    "engine_probe",
    "thinking_supported",
    "chat_turn_module",
    "chat_turn_default",
];

impl Parts {
    fn from(p: &Value) -> Option<Parts> {
        let objects = p["__objects__"].as_object()?;
        let adapter = Adapter(PyObject::from_value(objects.get("adapter")?)?);
        let present = |v: Option<&Value>| v.filter(|v| !v.is_null()).cloned();
        let mut callables = HashMap::new();
        for name in CALLABLES {
            if let Some(target) = present(objects.get(name)) {
                callables.insert(name.to_string(), PyCallable { adapter: adapter.clone(), target });
            }
        }
        let mut overrides = HashMap::new();
        if let Some(m) = objects.get("overrides").and_then(Value::as_object) {
            for (name, target) in m {
                overrides.insert(name.clone(), PyCallable { adapter: adapter.clone(), target: target.clone() });
            }
        }
        Some(Parts {
            workspace: PyWorkspace {
                adapter: adapter.clone(),
                target: objects.get("workspace").cloned().unwrap_or(Value::Null),
                class: objects.get("workspace_class").cloned().unwrap_or(Value::Null),
            },
            cancel: PyCancel { adapter: adapter.clone(), event: objects.get("cancel").cloned().unwrap_or(Value::Null) },
            adapter,
            callables,
            overrides,
            transport: NativeTransport,
        })
    }

    fn host(&self) -> Host<'_> {
        let c = |name: &str| self.callables.get(name).map(|c| c as &dyn Callable);
        Host {
            workspace: &self.workspace,
            cancel: &self.cancel,
            generator: c("generator"),
            reviewer: c("reviewer"),
            chat: c("chat"),
            notify: c("notify"),
            briefer: c("briefer"),
            progress_observer: c("progress_observer"),
            live_sink: c("live_sink"),
            acceptance_generate: c("acceptance_generate"),
            contract_generate: c("contract_generate"),
            judge_generate: c("judge_generate"),
            vision: c("vision"),
            review_v2_generate: c("review_v2_generate"),
            overrides: self.overrides.iter().map(|(k, v)| (k.clone(), v as &dyn Callable)).collect(),
            engine_probe: c("engine_probe"),
            thinking_supported: c("thinking_supported"),
            chat_turn_module: c("chat_turn_module"),
            chat_turn_default: c("chat_turn_default"),
            transport: &self.transport,
            web: None,
            today: None,
            connectors: None,
        }
    }
}

fn usize_of(v: &Value, default: usize) -> usize {
    v.as_u64().map(|n| n as usize).unwrap_or(default)
}

fn int_of(v: &Value, default: i64) -> i64 {
    v.as_i64().unwrap_or(default)
}

fn num_of(v: &Value, default: f64) -> f64 {
    py::num(v).unwrap_or(default)
}

/// The module constants as Python reads them at call time.
fn configs(state: &Value) -> (JobsConfig, ToolsConfig) {
    let mut jobs = JobsConfig::default();
    let j = &state["jobs"];
    jobs.max_rounds = int_of(&j["MAX_ROUNDS"], jobs.max_rounds);
    jobs.max_plan_bytes = usize_of(&j["MAX_PLAN_BYTES"], jobs.max_plan_bytes);
    jobs.context_bytes = usize_of(&j["CONTEXT_BYTES"], jobs.context_bytes);
    jobs.generation_limit_s = num_of(&j["GENERATION_LIMIT_S"], jobs.generation_limit_s);
    jobs.developer_limit_s = num_of(&state["intent"]["DEVELOPER_LIMIT_S"], jobs.developer_limit_s);
    jobs.reconsideration_bytes = usize_of(&state["review"]["RECONSIDERATION_BYTES"], jobs.reconsideration_bytes);
    if let Ok(ws) = WorkspaceLimits::from_value(&state["workspace"]) {
        jobs.ws = ws;
    }
    if let Some(dir) = state["scripts_dir"].as_str() {
        jobs.scripts_dir = dir.into();
    }
    let mut tools = ToolsConfig::default();
    let t = &state["tools"];
    tools.max_calls_per_turn = usize_of(&t["MAX_CALLS_PER_TURN"], tools.max_calls_per_turn);
    tools.actor_think = t["ACTOR_THINK"].as_bool().unwrap_or(tools.actor_think);
    tools.actor_output_tokens = int_of(&t["ACTOR_OUTPUT_TOKENS"], tools.actor_output_tokens);
    tools.actor_num_ctx = int_of(&t["ACTOR_NUM_CTX"], tools.actor_num_ctx);
    if let Some(table) = t["MODEL_NUM_CTX"].as_object() {
        tools.model_num_ctx = table.iter().filter_map(|(m, n)| n.as_i64().map(|n| (m.clone(), n))).collect();
    }
    tools.review_blocks_per_job = int_of(&t["REVIEW_BLOCKS_PER_JOB"], tools.review_blocks_per_job);
    tools.acceptance_blocks_per_job = int_of(&t["ACCEPTANCE_BLOCKS_PER_JOB"], tools.acceptance_blocks_per_job);
    tools.actor_think_budget_bytes = int_of(&t["ACTOR_THINK_BUDGET_BYTES"], tools.actor_think_budget_bytes);
    tools.actor_turn_limit_s = int_of(&t["ACTOR_TURN_LIMIT_S"], tools.actor_turn_limit_s);
    tools.actor_turn_floor_s = int_of(&t["ACTOR_TURN_FLOOR_S"], tools.actor_turn_floor_s);
    tools.tool_context_bytes = usize_of(&t["TOOL_CONTEXT_BYTES"], tools.tool_context_bytes);
    tools.elide_target = num_of(&t["ELIDE_TARGET"], tools.elide_target);
    tools.keep_recent_exchanges = usize_of(&t["KEEP_RECENT_EXCHANGES"], tools.keep_recent_exchanges);
    tools.read_limit_bytes = usize_of(&t["READ_LIMIT_BYTES"], tools.read_limit_bytes);
    tools.output_excerpt_bytes = usize_of(&t["OUTPUT_EXCERPT_BYTES"], tools.output_excerpt_bytes);
    tools.no_tool_streak_limit = int_of(&t["NO_TOOL_STREAK_LIMIT"], tools.no_tool_streak_limit);
    tools.previous_output_chars = usize_of(&t["PREVIOUS_OUTPUT_CHARS"], tools.previous_output_chars);
    tools.change_lines = usize_of(&t["CHANGE_LINES"], tools.change_lines);
    tools.change_words = usize_of(&t["CHANGE_WORDS"], tools.change_words);
    tools.max_plan_bytes = usize_of(&t["MAX_PLAN_BYTES"], tools.max_plan_bytes);
    (jobs, tools)
}

fn class_attrs(c: &Value) -> ClassAttrs {
    let mut a = ClassAttrs::default();
    let b = |key: &str, default: bool| c.get(key).map(py::truthy).unwrap_or(default);
    a.brief_first = b("brief_first", a.brief_first);
    a.shell = b("shell", a.shell);
    a.acceptance_first = b("acceptance_first", a.acceptance_first);
    a.contract_first = b("contract_first", a.contract_first);
    a.delegate = b("delegate", a.delegate);
    if let Some(v) = c["INPUT_DIR"].as_str() {
        a.input_dir = v.into();
    }
    if let Some(v) = c["CHECK_DIR"].as_str() {
        a.check_dir = v.into();
    }
    a.max_input_files = usize_of(&c["MAX_INPUT_FILES"], a.max_input_files);
    a.max_input_bytes = usize_of(&c["MAX_INPUT_BYTES"], a.max_input_bytes);
    a.input_preview_lines = usize_of(&c["INPUT_PREVIEW_LINES"], a.input_preview_lines);
    a.input_preview_chars = usize_of(&c["INPUT_PREVIEW_CHARS"], a.input_preview_chars);
    a.refusals_per_source = int_of(&c["REFUSALS_PER_SOURCE"], a.refusals_per_source);
    if c.get("review_v2_thinking").is_some() {
        a.review_v2_thinking = c["review_v2_thinking"].clone();
    }
    if c.get("review_v2_model").is_some() {
        a.review_v2_model = c["review_v2_model"].clone();
    }
    a
}

pub struct JobObject {
    pub job: Job,
}

fn new_job(p: &Value) -> Result<Arc<dyn BridgeObject>, String> {
    let class = &p["__class__"];
    let kind = Kind { tool_loop: py::truthy(&class["tool_loop"]), review_v2: py::truthy(&class["review_v2"]) };
    let (cfg, tools) = configs(&p["__state__"]);
    let args = &p["args"];
    let job = Job::new(kind, class_attrs(class), cfg, args["contract"].clone(), args["model"].clone(), args["prepared_support"].clone());
    job.st().tl.cfg = tools;
    Ok(Arc::new(JobObject { job }))
}

pub fn register() {
    earendel_core::objects::register("developer_jobs.Job", new_job);
}

fn set_value<'a>(items: impl Iterator<Item = &'a String>) -> Value {
    json!({pyobj::PY: "set", "items": items.collect::<Vec<_>>()})
}

/// A Python set (or list) of strings set on the job (`_review_reconsidered`, ...).
fn string_set(value: &Value) -> BTreeSet<String> {
    let items = match value {
        Value::Object(_) if matches!(pyobj::kind(value), Some("set" | "frozenset")) => value["items"].as_array(),
        other => other.as_array(),
    };
    items.map(|items| items.iter().filter_map(|item| item.as_str().map(str::to_owned)).collect()).unwrap_or_default()
}

/// `job._review_attempt = {...}` from Python. Identity cannot cross the bridge, so the proxy
/// sends `report_is_current` (the value is the job's own `review_report` dict) and
/// `reviewer_is_current` (`value['reviewer'] is job.reviewer`). The attempt keeps the current
/// report's generation only when the flag is set and the report is still equal to it, and the
/// current reviewer's identity only when that flag is set; otherwise neither ever matches.
fn review_attempt_from(value: &Value, current_report: &Value, report_gen: u64, reviewer: Option<u64>) -> Option<crate::developer_job::ReviewAttempt> {
    if !value.is_object() {
        return None;
    }
    let report = get(value, "report").clone();
    let report_current = py::truthy(get(value, "report_is_current")) && &report == current_report;
    let checks = py::items(get(value, "checks"))
        .map(|rows| rows.iter().map(|row| Value::Array(py::items(row).cloned().unwrap_or_default())).collect())
        .unwrap_or_default();
    Some(crate::developer_job::ReviewAttempt {
        identity: py::str_of(get(value, "identity")),
        checks,
        report_gen: if report_current { report_gen } else { u64::MAX },
        report,
        reviewer: if py::truthy(get(value, "reviewer_is_current")) { reviewer } else { Some(u64::MAX) },
        actor_summary_sha256: get(value, "actor_summary_sha256").as_str().unwrap_or_default().to_owned(),
    })
}

fn arg<'a>(p: &'a Value, name: &str) -> &'a Value {
    &p["args"][name]
}

fn reply(outcome: JR<Value>) -> Value {
    match outcome {
        Ok(v) => v,
        Err(e) => raise_reply(e),
    }
}

fn opt_f64(v: &Value) -> Option<f64> {
    if v.is_null() {
        None
    } else {
        py::num(v)
    }
}

/// A generator passed as an argument (`job.generation(fake, [])`).
struct ArgGenerator<'a>(&'a PyCallable);

impl crate::developer_job::Generator for ArgGenerator<'_> {
    fn generate<'a>(&'a self, model: Value, messages: Value, timeout: Value, scope: Scope) -> Fut<'a, JR<Value>> {
        Box::pin(async move {
            let mut kwargs = Map::new();
            kwargs.insert("timeout".into(), timeout);
            self.0.call(vec![model, messages], kwargs, scope).await
        })
    }
}

impl JobObject {
    fn getattr(&self, name: &str) -> JR<Value> {
        let st = self.job.st();
        let t = &st.tl;
        Ok(match name {
            "history" => Value::Array(st.history.clone()),
            "feedback" => Value::Array(st.feedback.clone()),
            "review_report" => st.review_report.clone(),
            "review_status" => s(&st.review_status),
            "contract" => st.contract.clone(),
            "model" => st.model.clone(),
            "deadline" => py::float(st.deadline),
            "started" => py::float(st.started),
            "support" => st.support.clone(),
            "prepared_support" => st.prepared_support.clone(),
            "migration_binding" => st.migration_binding.clone(),
            "migration_result" => st.migration_result.clone(),
            "source_readonly" => json!(st.source_readonly),
            "generation_limit_s" => st.generation_limit_s.clone().unwrap_or(Value::Null),
            "messages" => {
                let mut out = t.opening.clone();
                for exchange in &t.exchanges {
                    out.extend(exchange.iter().map(|(full, _)| full.clone()));
                }
                Value::Array(out)
            }
            "max_turns" => json!(t.max_turns),
            "finish_attempts" => json!(t.finish_attempts),
            "tool_counts" => Value::Object(t.tool_counts.clone()),
            "plan" => t.plan.clone(),
            "brief" => t.brief.clone(),
            "inputs" => Value::Array(t.inputs.clone()),
            "preferences_path" => t.preferences_path.clone(),
            "preferences" => t.preferences.clone(),
            "memory_text" => t.memory_text.clone(),
            "review_concerns" => t.review_concerns.clone(),
            "_host_context_prerequisites" => st.host_context_prerequisites.clone().unwrap_or(Value::Null),
            "_review_reconsidered" => set_value(st.review_reconsidered.iter()),
            "_review_reconsideration_completed" => set_value(st.review_reconsideration_completed.iter()),
            "_completed_check_batches" => {
                Value::Object(st.completed_check_batches.iter().map(|(k, v)| (k.clone(), set_value(v.iter()))).collect())
            }
            "_review_attempt" => match &st.review_attempt {
                None => Value::Null,
                Some(a) => py::dict(vec![
                    ("identity", s(&a.identity)),
                    ("checks", Value::Array(a.checks.iter().map(|r| py::tuple(py::list(r).to_vec())).collect())),
                    ("report", a.report.clone()),
                    ("reviewer", a.reviewer.map(|r| json!(r)).unwrap_or(Value::Null)),
                    ("actor_summary_sha256", s(&a.actor_summary_sha256)),
                ]),
            },
            "_migration_ready" => json!(st.migration_ready),
            "_previous_output" => t.previous_output.clone(),
            "_observed_state" => t.observed_state.clone().map(Value::String).unwrap_or(Value::Null),
            "_input_run" => t.input_run.clone().unwrap_or(Value::Null),
            "_acceptance_spec" => t.acceptance_spec.clone(),
            "_data_helper" => t.data_helper.clone(),
            "_act_now" => json!(t.act_now),
            other => return Err(JobError::raise("AttributeError", format!("'Job' (Rust) has no ported attribute '{other}'"))),
        })
    }

    fn setattr(&self, name: &str, value: Value, parts: Option<&Parts>) -> JR<Value> {
        // The reviewer's identity may ask Python (a late reference): before taking the state.
        let reviewer = if name == "_review_attempt" { parts.and_then(|p| p.host().reviewer.map(|r| r.identity())) } else { None };
        let mut st = self.job.st();
        match name {
            "_review_attempt" => st.review_attempt = review_attempt_from(&value, &st.review_report.clone(), st.report_gen, reviewer),
            "_review_reconsidered" => st.review_reconsidered = string_set(&value),
            "_review_reconsideration_completed" => st.review_reconsideration_completed = string_set(&value),
            "history" => st.history = py::list(&value).to_vec(),
            "feedback" => st.feedback = py::list(&value).to_vec(),
            "review_report" => {
                st.review_report = value;
                st.report_gen += 1;
            }
            // The same object changed in place (its identity, and `is` comparisons, stay).
            "review_report!inplace" => st.review_report = value,
            "contract!inplace" => st.contract = value,
            "migration_binding!inplace" => st.migration_binding = value,
            "support!inplace" => st.support = value,
            "review_status" => st.review_status = py::str_of(&value),
            "contract" => st.contract = value,
            "model" => st.model = value,
            "deadline" => st.deadline = py::num(&value).unwrap_or(f64::NAN),
            "generation_limit_s" => st.generation_limit_s = Some(value),
            "brief" => st.tl.brief = value,
            "inputs" => st.tl.inputs = py::list(&value).to_vec(),
            "preferences_path" => st.tl.preferences_path = value,
            "preferences" => st.tl.preferences = value,
            "memory_text" => st.tl.memory_text = value,
            "max_turns" => st.tl.max_turns = value.as_i64().unwrap_or(st.tl.max_turns),
            "_previous_output" => st.tl.previous_output = value,
            "migration_binding" => st.migration_binding = value,
            "support" => st.support = value,
            "prepared_support" => st.prepared_support = value,
            "source_readonly" => st.source_readonly = py::truthy(&value),
            "started" => st.started = py::num(&value).unwrap_or(f64::NAN),
            "messages" => {
                st.tl.opening = py::list(&value).to_vec();
                st.tl.exchanges.clear();
            }
            "plan" => st.tl.plan = value,
            "finish_attempts" => st.tl.finish_attempts = value.as_i64().unwrap_or(0),
            other => return Err(JobError::raise("AttributeError", format!("'Job' (Rust) cannot set attribute '{other}'"))),
        }
        Ok(Value::Null)
    }

    async fn dispatch(&self, method: &str, p: &Value, parts: Option<&Parts>) -> JR<Value> {
        let job = &self.job;
        match method {
            "__getattr__" => return self.getattr(py::str_of(&p["name"]).as_str()),
            "__setattr__" => return self.setattr(py::str_of(&p["name"]).as_str(), p["value"].clone(), parts),
            "progress_snapshot" => return Ok(job.progress_snapshot(opt_f64(arg(p, "now")))),
            "script_only" => return Ok(json!(job.script_only())),
            "copied_inputs" => return Ok(Value::Array(job.copied_inputs())),
            "input_previews" => {
                return Ok(Value::Array(job.input_previews().into_iter().map(|(a, b)| py::tuple(vec![s(&a), s(&b)])).collect()))
            }
            "person_files_block" => return Ok(s(&job.person_files_block())),
            "output_change" => return Ok(job.output_change(arg(p, "printed")).unwrap_or(Value::Null)),
            "render" => return Ok(Value::Array(job.render())),
            "view" => return job.view(),
            "summary_fields" => return Ok(py::dict(job.summary_fields())),
            "elided_call" => return crate::developer_tools::elided_call(arg(p, "call")),
            "host_note" => {
                job.host_note(&py::str_of(arg(p, "text")));
                return Ok(Value::Null);
            }
            "command_argv" => return job.command_argv(&py::str_of(arg(p, "command"))).map(Value::Array),
            "tool_arguments" => return job.tool_arguments(&py::str_of(arg(p, "name")), arg(p, "arguments")),
            "reconsideration" => return Ok(job.reconsideration(arg(p, "actor_summary"))),
            "review_identity" => return job.review_identity(arg(p, "messages")).map(|x| s(&x)),
            "add_exchange" => {
                let pairs = py::items(arg(p, "pairs")).cloned().unwrap_or_default();
                let pairs = pairs
                    .into_iter()
                    .map(|pair| {
                        let items = py::items(&pair).cloned().unwrap_or_default();
                        let full = items.first().cloned().unwrap_or(Value::Null);
                        let elided = items.get(1).cloned().unwrap_or(Value::Null);
                        let same = elided == full;
                        (full, if same { None } else { Some(elided) })
                    })
                    .collect();
                job.add_exchange(pairs);
                return Ok(Value::Null);
            }
            "load_preferences" => return job.load_preferences().map(|_| Value::Null),
            _ => {}
        }
        if let Some(function) = method.strip_prefix("fn.") {
            if let Some(result) = module_function(function, p) {
                return result;
            }
        }
        let parts = parts.ok_or_else(|| JobError::raise("RuntimeError", format!("{method}: no Python objects")))?;
        let h = parts.host();
        let h = &h;
        Ok(match method {
            "__init__" => {
                let contract = job.contract();
                if job.kind.tool_loop
                    && (get(&contract, "needs_migration") == &json!(true) || get(&contract, "source_readonly") == &json!(true))
                {
                    return Err(JobError::value("tool_loop_unsupported_contract"));
                }
                job.init(h, arg(p, "migration_binding").clone()).await?;
                if job.kind.tool_loop {
                    job.init_tool_loop(int_of(arg(p, "max_turns"), crate::developer_tools::MAX_TURNS));
                }
                Value::Null
            }
            "run" => {
                let mut result = if job.kind.tool_loop { job.run_tool_loop(h).await? } else { job.run_plan(h).await? };
                // Python's result holds `self.history` itself: rows the job appended after building
                // the result (the finish call's tool row) are in it.
                if py::has(&result, "history") {
                    result["history"] = Value::Array(job.history());
                }
                result
            }
            "generation" => {
                let objects = p["__objects__"]["arg_generator"].clone();
                let callable = PyCallable { adapter: parts.adapter.clone(), target: objects };
                job.generation(h, &ArgGenerator(&callable), arg(p, "messages").clone()).await?
            }
            "review" => json!(job.review(h, arg(p, "step").clone(), arg(p, "actor_summary").clone(), arg(p, "reconsideration").clone()).await?),
            "check" => job.check(h, arg(p, "check"), num_of(arg(p, "remaining"), 0.0)).await?,
            "commit_migration" => job.commit_migration(h).await?,
            "close_migration" => job.close_migration(h).map(|_| Value::Null)?,
            "validate_migration_binding" => job.validate_migration_binding(h).map(|_| Value::Null)?,
            "prepare_support" => job.prepare_support(h, py::truthy(arg(p, "imported_only"))).map(|_| Value::Null)?,
            "progress_event" => {
                let phase = arg(p, "phase").as_str().map(String::from);
                let counts: Vec<(String, Value)> = arg(p, "counts").as_object().map(|m| m.iter().map(|(k, v)| (k.clone(), v.clone())).collect()).unwrap_or_default();
                let force = arg(p, "force").as_bool().unwrap_or(true);
                job.progress_event(h, phase.as_deref(), force, counts.iter().map(|(k, v)| (k.as_str(), v.clone())).collect());
                Value::Null
            }
            "stream_progress" => {
                job.stream_progress(h, arg(p, "value"));
                Value::Null
            }
            "phase" => job.phase(h, &py::str_of(arg(p, "value"))).await.map(|_| Value::Null)?,
            "remaining" => py::float(job.remaining(h)?),
            "source_snapshot" => Value::Object(job.source_snapshot(h)?),
            "review_messages" => job.review_messages(h)?,
            "current_review" => job.current_review(h)?,
            "check_identity" => Value::Array(job.check_identity(h)?.into_iter().map(|r| py::tuple(py::list(&r).to_vec())).collect()),
            "review_no_progress" => json!(job.review_no_progress(h)?),
            "review_repair_required" => json!(job.review_repair_required(h)?),
            "context" => job.context(h)?,
            "mandatory_checks" => Value::Array(job.mandatory_checks(h)?),
            "verification_binding" => job.verification_binding(h)?.map(|x| s(&x)).unwrap_or(Value::Null),
            "canonical_check" => s(&job.canonical_check(h, arg(p, "check"))?),
            "wait_for_engine" => json!(job.wait_for_engine(h, arg(p, "limit").clone()).await?),
            "add_inputs" => job.add_inputs(h, arg(p, "files")).map(|_| Value::Null)?,
            "reuse_inputs" => job.reuse_inputs(h).map(|_| Value::Null)?,
            "capture_previous_output" => job.capture_previous_output(h).await.map(|_| Value::Null)?,
            "run_after_edit" => job.run_after_edit(h).await?.unwrap_or(Value::Null),
            "note_input_run" => {
                let argv = py::list(arg(p, "argv")).to_vec();
                job.note_input_run(h, &argv, arg(p, "stdin")).map(|_| Value::Null)?
            }
            "real_input_gate" => job.real_input_gate(h)?.unwrap_or(Value::Null),
            "real_input_check" => job.real_input_check(h, int_of(arg(p, "turn"), 0)).await?.unwrap_or(Value::Null),
            "opening" => job.opening(h)?,
            "check_feedback" => job.check_feedback(h, arg(p, "check"), arg(p, "result"))?,
            "stray_note" => job.stray_note(h)?.map(|x| s(&x)).unwrap_or(Value::Null),
            "run_one_check" => job.run_one_check(h, arg(p, "check"), int_of(arg(p, "turn"), 0), &py::str_of(arg(p, "origin"))).await?,
            "write" => job.write(h, arg(p, "plan"))?.unwrap_or(Value::Null),
            "live" => {
                job.live(h, &py::str_of(arg(p, "kind")), &py::str_of(arg(p, "text")));
                Value::Null
            }
            "source_state" => s(&job.source_state(h)?),
            "guarded_call" => {
                let (result, final_) = job.guarded_call(h, &py::str_of(arg(p, "name")), arg(p, "arguments"), int_of(arg(p, "turn"), 0)).await?;
                py::tuple(vec![result, final_.unwrap_or(Value::Null)])
            }
            "call_tool" => {
                let (result, final_) = job.call_tool(h, &py::str_of(arg(p, "name")), arg(p, "arguments"), int_of(arg(p, "turn"), 0)).await?;
                py::tuple(vec![result.unwrap_or(Value::Null), final_.unwrap_or(Value::Null)])
            }
            "observe_app" => job.observe_app(h, arg(p, "seconds"), arg(p, "keys"), arg(p, "screen"), arg(p, "screen_after"), int_of(arg(p, "turn"), 0)).await?,
            "delete_file" => job.delete_file(h, arg(p, "path"), int_of(arg(p, "turn"), 0))?,
            "rebuild_if_stale" => {
                let (note, failure) = job.rebuild_if_stale(h, int_of(arg(p, "turn"), 0)).await?;
                py::tuple(vec![note.map(|n| s(&n)).unwrap_or(Value::Null), failure.unwrap_or(Value::Null)])
            }
            "_build_text" => job.build_text(h, arg(p, "path"))?.map(|t| s(&t)).unwrap_or(Value::Null),
            "run_argv" => {
                let argv = py::list(arg(p, "argv")).to_vec();
                job.run_argv(h, &argv, arg(p, "timeout").clone(), arg(p, "stdin").clone()).await?
            }
            "run_command" => {
                let rebuild = !py::has(&p["args"], "rebuild") || py::truthy(arg(p, "rebuild"));
                job.run_command_with(h, &py::str_of(arg(p, "command")), int_of(arg(p, "turn"), 0), arg(p, "stdin"), rebuild).await?
            }
            "try_input_variants" => {
                job.try_input_variants(h, &py::str_of(arg(p, "command")), arg(p, "path"), &py::str_of(arg(p, "how")), int_of(arg(p, "turn"), 0)).await?
            }
            "acceptance" => Value::Array(job.acceptance(h, int_of(arg(p, "turn"), 0)).await?),
            "finish" => {
                let (result, final_) = job.finish(h, arg(p, "summary"), int_of(arg(p, "turn"), 0)).await?;
                py::tuple(vec![result.unwrap_or(Value::Null), final_.unwrap_or(Value::Null)])
            }
            "deliver" => {
                let (result, final_) = job.deliver(h, int_of(arg(p, "turn"), 0)).await?;
                py::tuple(vec![result.unwrap_or(Value::Null), final_.unwrap_or(Value::Null)])
            }
            "finish_at_limit" => job.finish_at_limit(h, int_of(arg(p, "turn"), 0)).await?.unwrap_or(Value::Null),
            "make_brief" => job.make_brief(h).await?.unwrap_or(Value::Null),
            "load_memory" => job.load_memory(h).map(|_| Value::Null)?,
            "save_memory" => job.save_memory(h, int_of(arg(p, "turn"), 0)).map(|_| Value::Null)?,
            "seed_data_helper" => job.seed_data_helper(h).map(|_| Value::Null)?,
            "fn.apply_plan_changes" => {
                let cfg = job.cfg();
                let apply = crate::developer_jobs::Apply {
                    support: arg(p, "support"),
                    require_source_change: py::truthy(arg(p, "require_source_change")),
                    migration_allowed: arg(p, "migration_allowed") == &json!(true),
                    source_readonly: py::truthy(arg(p, "source_readonly")),
                };
                crate::developer_jobs::apply_plan_changes(h.workspace, arg(p, "plan"), &apply, &cfg).map(|_| Value::Null)?
            }
            other => return Err(JobError::raise("AttributeError", format!("'Job' (Rust) has no method '{other}'"))),
        })
    }
}

/// Module functions of developer_jobs / developer_tools that need no Python objects.
fn module_function(function: &str, p: &Value) -> Option<JR<Value>> {
    use crate::developer_jobs as dj;
    use crate::developer_tools as dt;
    let a = |name: &str| arg(p, name);
    let cfg = JobsConfig::default();
    Some(match function {
        "validate_plan" => {
            let max = usize_of(&p["__state__"]["jobs"]["MAX_PLAN_BYTES"], dj::MAX_PLAN_BYTES);
            dj::validate_plan(a("value"), a("migration_allowed") == &json!(true), max).map(|_| a("value").clone())
        }
        "rust_error_summary" => {
            let max = a("max_bytes");
            if !pyobj::is_int(max) {
                return Some(Err(JobError::value("invalid_diagnostic_limit")));
            }
            let root = a("workspace_root").as_str().map(String::from);
            dj::rust_error_summary(py::list(a("feedback")), root.as_deref(), py::int(max).unwrap_or(0))
        }
        "plan_schema_for_messages" => {
            let (cfg, _) = configs(&p["__state__"]);
            let (schema, same) = dj::plan_schema_identity(a("messages"), &cfg);
            Ok(json!({"schema": schema, "identity": same}))
        }
        "compact_actor_prerequisites" => Ok(dj::compact_actor_prerequisites(a("prerequisites"))),
        "non_rust_context_prerequisites" => Ok(dj::non_rust_context_prerequisites(a("prerequisites"))),
        "compact_migration_feedback" => {
            let hashes = a("source_hashes").as_object().cloned().unwrap_or_default();
            let (view, ok) = dj::compact_migration_feedback(a("item"), a("bounded"), a("binding"), &hashes);
            Ok(py::tuple(vec![view, json!(ok)]))
        }
        "actor_instruction" => Ok(s(dj::actor_instruction(a("runtime")))),
        "test_evidence" => Ok(match dj::test_evidence(&py::str_of(a("profile")), &py::str_or_empty(a("output"))) {
            Some((ran, failed)) => py::tuple(vec![json!(ran), json!(failed)]),
            None => Value::Null,
        }),
        "guard_test_result" => Ok(dj::guard_test_result(a("profile"), a("result"))),
        "turn_limit_for" => {
            let tps = a("tokens_per_second");
            let (_, tools) = configs(&p["__state__"]);
            let context_bytes = usize_of(a("context_bytes"), 0);
            Ok(json!(dt::turn_limit_for(if py::truthy(tps) { py::num(tps) } else { None }, context_bytes, &tools)))
        }
        "_excerpt" => Ok(s(&dt::excerpt(&py::str_of(a("text")), usize_of(a("cap"), 0)))),
        "_failure_focus" => Ok(s(&dt::failure_focus(&py::str_of(a("text"))))),
        "_host_problem" => Ok(json!(dt::host_problem(a("reason")))),
        "_frame_timeline" => dt::frame_timeline(py::list(a("frames")), usize_of(a("samples"), 8)).map(Value::Array),
        "_code" => Ok(s(&dt::code(a("value"), usize_of(a("limit"), 80)))),
        "_step_text" => Ok(s(&dt::step_text(&py::str_of(a("name")), a("arguments"), a("result")))),
        "_step_row" => Ok(dt::step_row(&py::str_of(a("name")), a("arguments"), a("result"), py::num(a("seconds")).unwrap_or(0.0))),
        "_duration" => Ok(s(&dt::duration(py::num(a("seconds")).unwrap_or(0.0)))),
        "_example" => Ok(dt::example(&py::str_of(a("name")), a("arguments"), a("result")).unwrap_or(Value::Null)),
        "example_from" => Ok(dt::example_from(a("history")).unwrap_or(Value::Null)),
        "_closest_fragment" => Ok(s(&dt::closest_fragment(&py::str_of(a("text")), &py::str_of(a("old")), usize_of(a("context"), 1)))),
        "_size" => dt::size(a("messages")).map(|n| json!(n)),
        "_shown" => Ok(s(&dt::shown(py::list(a("argv"))))),
        "constants" => Ok(py::dict(vec![
            ("SOURCE_VERIFICATION_ACTION", s(dj::SOURCE_VERIFICATION_ACTION)),
            ("MACOS_API_EXAMPLE", s(dj::MACOS_API_EXAMPLE)),
            ("INSTRUCTION", s(dj::INSTRUCTION)),
            ("NON_RUST_INSTRUCTION", s(dj::NON_RUST_INSTRUCTION)),
            ("COMPACT_NON_RUST_INSTRUCTION", s(dj::COMPACT_NON_RUST_INSTRUCTION)),
            ("NODE_PREVIEW_SPEC", s(dj::NODE_PREVIEW_SPEC)),
            ("SQLITE_MIGRATION_SPEC", s(dj::SQLITE_MIGRATION_SPEC)),
            ("COMPACT_NODE_PREVIEW_SPEC", s(dj::COMPACT_NODE_PREVIEW_SPEC)),
            ("COMPACT_SQLITE_MIGRATION_SPEC", s(dj::COMPACT_SQLITE_MIGRATION_SPEC)),
            ("TEST_EVIDENCE_NOTE", s(dj::TEST_EVIDENCE_NOTE)),
            ("PLAN_SCHEMA", dj::plan_schema().clone()),
            ("SUPPORT_API", s(dj::SUPPORT_API)),
            ("TOOL_INSTRUCTION", s(dt::TOOL_INSTRUCTION)),
            ("NO_SHELL_INSTRUCTION", s(dt::NO_SHELL_INSTRUCTION)),
            ("ACCEPTANCE_NOTE", s(dt::ACCEPTANCE_NOTE)),
            ("REAL_INPUT_REQUIRED_NOTE", s(dt::REAL_INPUT_REQUIRED_NOTE)),
            ("OUTPUT_CHANGED_NOTE", s(dt::OUTPUT_CHANGED_NOTE)),
            ("REAL_INPUT_NOTE", s(dt::REAL_INPUT_NOTE)),
            ("VARIANTS_NOTE", s(dt::VARIANTS_NOTE)),
            ("RUST_BUILD_NOTE", s(dt::RUST_BUILD_NOTE)),
            ("PREVIOUS_NOTE", s(dt::PREVIOUS_NOTE)),
            ("SUMMARY_MAX_CHARS", json!(dt::SUMMARY_MAX_CHARS)),
            ("ACTOR_NUM_CTX", json!(dt::actor_num_ctx())),
            ("MODEL_NUM_CTX", Value::Object(dt::model_num_ctx().into_iter().map(|(m, n)| (m, json!(n))).collect())),
            ("TOOLS", dt::tools().clone()),
            ("NO_SHELL_TOOLS", dt::no_shell_tools().clone()),
            ("TOOL_ARGUMENTS", Value::Object(dt::TOOL_ARGUMENTS.iter().map(|(n, r, o)| (n.to_string(), json!([r, o]))).collect())),
            ("TOOL_PROFILES", json!(dt::TOOL_PROFILES)),
            ("ACTOR_TURN_LIMIT_S", json!(dt::ACTOR_TURN_LIMIT_S)),
            ("TOOL_CONTEXT_BYTES", json!(dt::tool_context_bytes())),
            ("COMMAND_TOOLS", json!(dt::COMMAND_TOOLS)),
            ("CONTEXT_BYTES", json!(cfg.context_bytes)),
            ("SUBAGENT", crate::developer_subagent::constants()),
        ])),
        _ => return None,
    })
}

impl BridgeObject for JobObject {
    fn call(&self, method: &str, params: &Value) -> Result<Value, String> {
        let parts = Parts::from(params);
        if let Some(parts) = &parts {
            let objects = params["__objects__"].as_object().cloned().unwrap_or_default();
            CURRENT.with(|c| *c.borrow_mut() = Some(Current { adapter: parts.adapter.0.clone(), objects }));
        }
        if params.get("__class__").is_some_and(|v| !v.is_null()) {
            *self.job.attrs.lock().unwrap() = class_attrs(&params["__class__"]);
        }
        if params.get("__state__").is_some_and(|v| !v.is_null()) {
            let (cfg, tools) = configs(&params["__state__"]);
            *self.job.cfg.lock().unwrap() = cfg;
            self.job.st().tl.cfg = tools;
        }
        let outcome = crate::bridge::block_on(self.dispatch(method, params, parts.as_ref()));
        CURRENT.with(|c| *c.borrow_mut() = None);
        Ok(reply(outcome))
    }
}

#[cfg(test)]
mod attribute_tests {
    use super::*;

    /// tests/test_developer_large_context.py::LargeActualContextTests::test_large_passed_python_context_retains_completed_reconsideration_repair
    /// sets `job._review_attempt` to a dict holding the job's own report and reviewer: the
    /// attempt then matches (`previous['report'] is report`, `previous['reviewer'] is self.reviewer`).
    #[test]
    fn review_attempt_set_from_python_matches_only_the_current_report_and_reviewer() {
        let report = json!({"finish": false, "summary": "concern"});
        let value = json!({"identity": "abc", "checks": [py::tuple(vec![s("id"), json!(true), json!(0), json!(false), json!(false)])],
                           "report": report, "report_is_current": true, "reviewer_is_current": true});
        let attempt = review_attempt_from(&value, &report, 7, Some(42)).unwrap();
        assert_eq!(attempt.identity, "abc");
        assert_eq!(attempt.checks, vec![json!(["id", true, 0, false, false])]);
        assert_eq!((attempt.report_gen, attempt.reviewer), (7, Some(42)));
        assert_eq!(attempt.actor_summary_sha256, "");
        // A copy of the report, or a different reviewer, never matches.
        let mut other = value.clone();
        other["report_is_current"] = json!(false);
        assert_ne!(review_attempt_from(&other, &report, 7, Some(42)).unwrap().report_gen, 7);
        assert_ne!(review_attempt_from(&value, &json!({"finish": true}), 7, Some(42)).unwrap().report_gen, 7);
        other = value.clone();
        other["reviewer_is_current"] = json!(false);
        assert_ne!(review_attempt_from(&other, &report, 7, Some(42)).unwrap().reviewer, Some(42));
        assert_ne!(review_attempt_from(&other, &report, 7, None).unwrap().reviewer, None);
        assert!(review_attempt_from(&Value::Null, &report, 7, Some(42)).is_none());
    }

    /// tests/test_developer_memory.py (same name): a preferences path that is a link is neither
    /// read nor written through (the target stays as it was), and a damaged file reads as {}.
    #[test]
    fn test_a_link_or_a_damaged_file_is_never_used() {
        let directory = std::env::temp_dir().join(format!("earendel-preferences-{}-{}", std::process::id(), line!()));
        std::fs::create_dir_all(&directory).unwrap();
        let path = directory.join("preferences.json");
        let path_text = path.to_str().unwrap();
        // control: a plain file with the same content is read, so {} below means "refused"
        std::fs::write(&path, r#"{"language": "English"}"#).unwrap();
        assert_eq!(read_preferences(path_text), json!({"language": "English"}));
        std::fs::remove_file(&path).unwrap();

        let outside = directory.join("outside.json");
        std::fs::write(&outside, r#"{"language": "English"}"#).unwrap();
        std::os::unix::fs::symlink(&outside, &path).unwrap();
        assert_eq!(read_preferences(path_text), json!({}));
        let refused = write_preferences(path_text, &json!({"language": "Italian"}));
        assert!(refused.as_ref().is_err_and(|e| e.is("OSError")), "{:?}", refused.map_err(|e| e.kinds()));
        assert_eq!(std::fs::read_to_string(&outside).unwrap(), r#"{"language": "English"}"#);
        assert!(std::fs::symlink_metadata(&path).unwrap().file_type().is_symlink());
        std::fs::remove_file(&path).unwrap();
        std::fs::write(&path, "not json").unwrap();
        assert_eq!(read_preferences(path_text), json!({}));
        std::fs::remove_dir_all(&directory).unwrap();
    }

    /// tests/test_developer_review_v2.py (same name): `with_review_v2(ToolLoopJob, model=...,
    /// thinking=False)` reaches the Rust job as class attributes (tests/rust_port/jobs/proxy.py
    /// sends `review_v2_model`, `review_v2_thinking`): both explicit values are kept, not the
    /// defaults; without options the model is None (the job's own model reviews).
    #[test]
    fn test_review_model_and_thinking_are_explicit_options() {
        let explicit = class_attrs(&json!({"tool_loop": true, "review_v2": true,
                                           "review_v2_model": "heavy-model", "review_v2_thinking": false}));
        assert_eq!((explicit.review_v2_model, explicit.review_v2_thinking), (json!("heavy-model"), json!(false)));
        let defaults = class_attrs(&json!({"tool_loop": true, "review_v2": true, "review_v2_model": null, "review_v2_thinking": true}));
        assert_eq!((defaults.review_v2_model, defaults.review_v2_thinking), (Value::Null, json!(true)));
        let unset = class_attrs(&json!({"tool_loop": true, "review_v2": true}));
        assert_eq!((unset.review_v2_model, unset.review_v2_thinking), (Value::Null, json!(true)));
    }

    #[test]
    fn string_sets_arrive_as_python_sets_or_lists() {
        let expected: BTreeSet<String> = ["a".to_owned(), "b".to_owned()].into();
        assert_eq!(string_set(&json!({pyobj::PY: "set", "items": ["b", "a"]})), expected);
        assert_eq!(string_set(&json!(["a", "b", "a"])), expected);
        assert!(string_set(&Value::Null).is_empty());
    }
}

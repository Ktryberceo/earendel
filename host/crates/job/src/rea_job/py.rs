//! The bridge side of `rea_job`: its collaborators as Python handles (test tooling).
//!
//! Every call carries `__objects__`: the glue `Host` (tests/rust_port/rea/glue.py), the job's
//! Python collaborators (workspace, generator, adapter factory and adapter, notifier, cancel
//! Event, an instance override of `remaining`) and `Env`, which answers the module globals the
//! Python job reads at call time: a global a test patched comes back as the patched object,
//! an unpatched one as `None` (the Rust code then runs its own port).

use super::*;
use earendel_core::objects::{self, BridgeObject};
use std::sync::Arc;

fn pyerr(e: earendel_core::rpc::PyErr) -> JobErr {
    py_raised(Raised { kinds: vec![e.kind, "Exception".into()], message: e.message, attrs: Map::new(), handle: Value::Null })
}

/// The glue `Host` of one bridge call.
#[derive(Clone)]
pub struct Host(PyObject);

impl Host {
    pub fn from(objects: &Value) -> Option<Host> {
        PyObject::from_value(objects.get("host")?).map(Host)
    }

    /// `target.method(*args, **kwargs)` (awaited when `opts.await`); exceptions as data.
    pub fn call(&self, target: &Value, method: Option<&str>, args: Vec<Value>, kwargs: Map<String, Value>, opts: Value) -> JR<Value> {
        let reply = self
            .0
            .call("call", vec![target.clone(), method.map(s).unwrap_or(Value::Null), Value::Array(args), Value::Object(kwargs), opts], Map::new())
            .map_err(pyerr)?;
        if let Some(e) = reply.get("error") {
            let kinds = e["kinds"].as_array().map(|k| k.iter().filter_map(|v| v.as_str().map(str::to_string)).collect()).unwrap_or_default();
            return Err(py_raised(Raised {
                kinds,
                message: e["message"].as_str().unwrap_or("").to_string(),
                attrs: e["attrs"].as_object().cloned().unwrap_or_default(),
                handle: e.get("ref").cloned().unwrap_or(Value::Null),
            }));
        }
        Ok(reply.get("ok").cloned().unwrap_or(Value::Null))
    }

    pub fn awaited(&self, target: &Value, method: Option<&str>, args: Vec<Value>, kwargs: Map<String, Value>) -> JR<Value> {
        self.call(target, method, args, kwargs, json!({"await": true}))
    }

    pub fn sync(&self, target: &Value, method: Option<&str>, args: Vec<Value>) -> JR<Value> {
        self.call(target, method, args, Map::new(), json!({}))
    }

    /// `getattr(obj, 'a.b', default)` (dotted path); `missing` = no default.
    pub fn attr(&self, target: &Value, name: &str, default: Option<Value>) -> JR<Value> {
        let reply = self
            .0
            .call("attr", vec![target.clone(), s(name), json!(default.is_some()), default.unwrap_or(Value::Null)], Map::new())
            .map_err(pyerr)?;
        if let Some(e) = reply.get("error") {
            return Err(py_raised(Raised {
                kinds: e["kinds"].as_array().map(|k| k.iter().filter_map(|v| v.as_str().map(str::to_string)).collect()).unwrap_or_default(),
                message: e["message"].as_str().unwrap_or("").to_string(),
                attrs: Map::new(),
                handle: e.get("ref").cloned().unwrap_or(Value::Null),
            }));
        }
        Ok(reply.get("ok").cloned().unwrap_or(Value::Null))
    }

    pub fn plain(&self, name: &str, args: Vec<Value>) -> JR<Value> {
        self.0.call(name, args, Map::new()).map_err(pyerr)
    }
}

/// `Env`: module globals at call time.
struct Env(PyObject);

impl Env {
    fn override_of(&self, name: &str) -> JR<Option<Value>> {
        let v = self.0.call("override", vec![s(name)], Map::new()).map_err(pyerr)?;
        Ok(if v.is_null() { None } else { Some(v) })
    }
    fn value(&self, name: &str) -> JR<Value> {
        self.0.call("value", vec![s(name)], Map::new()).map_err(pyerr)
    }
}

pub struct PyCollab {
    host: Host,
    env: Env,
    objects: Value,
    adapter: Mutex<Value>,
    limits: Limits,
}

impl PyCollab {
    pub fn from(p: &Value) -> Result<PyCollab, String> {
        let objects = p.get("__objects__").cloned().ok_or("__objects__")?;
        let host = Host::from(&objects).ok_or("host")?;
        let env = Env(PyObject::from_value(&objects["env"]).ok_or("env")?);
        let limits = env.value("contract_limits").ok().map(|v| Limits {
            max_record_bytes: v["MAX_RECORD_BYTES"].as_u64().unwrap_or(contract::MAX_RECORD_BYTES as u64) as usize,
            max_records_bytes: v["MAX_RECORDS_BYTES"].as_u64().unwrap_or(contract::MAX_RECORDS_BYTES as u64) as usize,
            max_zip_bytes: v["MAX_ZIP_BYTES"].as_u64().unwrap_or(contract::MAX_ZIP_BYTES as u64) as usize,
        });
        Ok(PyCollab { adapter: Mutex::new(objects["adapter"].clone()), host, env, objects, limits: limits.unwrap_or_default() })
    }

    fn o(&self, name: &str) -> &Value {
        &self.objects[name]
    }
}

impl Collab for PyCollab {
    fn monotonic(&self) -> JR<f64> {
        let v = self.env.value("monotonic")?;
        v.as_f64().ok_or_else(|| JobErr::Builtin("TypeError".into(), "monotonic".into()))
    }
    fn time_ns(&self) -> JR<String> {
        Ok(pyv::py_str(&self.env.value("time_ns")?))
    }
    fn cancel_is_set(&self) -> JR<bool> {
        Ok(pyv::truthy(&self.host.sync(self.o("cancel"), Some("is_set"), vec![])?))
    }
    fn has_notify(&self) -> bool {
        // `if self.notify:` (a Python callable is truthy).
        !self.o("notify").is_null() && self.o("notify") != &Value::Bool(false)
    }
    fn notify(&self, text: &str) -> JR<()> {
        self.host.awaited(self.o("notify"), None, vec![s(text)], Map::new()).map(|_| ())
    }
    fn list_files(&self) -> JR<Value> {
        self.host.sync(self.o("workspace"), Some("list_files"), vec![])
    }
    fn read_file_bytes(&self, path: &str) -> JR<Vec<u8>> {
        let v = self.host.sync(self.o("workspace"), Some("read_file"), vec![s(path)])?;
        match v.as_str() {
            Some(text) => Ok(text.as_bytes().to_vec()),
            None => Err(JobErr::Builtin("AttributeError".into(), String::new())),
        }
    }
    fn generate(&self, call: GenCall) -> JR<Value> {
        let validator = match call.validator {
            ValidatorArg::Token(token) => json!({"__rea_validator__": token}),
            ValidatorArg::Foreign(handle) => handle,
        };
        let mut kwargs = call.kwargs;
        kwargs.insert("timeout".into(), call.timeout);
        let mut ordered = Map::new();
        ordered.insert("timeout".into(), kwargs.shift_remove("timeout").unwrap());
        ordered.extend(kwargs);
        self.host.awaited(self.o("generator"), None, vec![call.model, call.messages, call.schema, validator], ordered)
    }
    fn model_identity(&self, model: &Value) -> JR<Value> {
        match self.env.override_of("model_identity")? {
            Some(f) => self.host.sync(&f, None, vec![model.clone()]),
            None => super::model_identity(model),
        }
    }
    fn semantic_review_projection(&self, application: &Value, citations: &Value) -> JR<Value> {
        match self.env.override_of("semantic_review_projection")? {
            Some(f) => self.host.sync(&f, None, vec![application.clone(), citations.clone()]),
            None => Ok(contract::semantic_review_projection(application, citations, &self.limits)?),
        }
    }
    fn aggregate_user_content(&self, formatted: &str) -> JR<Value> {
        match self.env.override_of("aggregate_explanation_user_content")? {
            Some(f) => self.host.sync(&f, None, vec![s(formatted)]),
            None => Ok(s(&aggregate_explanation_user_content(&s(formatted))?)),
        }
    }
    fn context_bytes(&self) -> JR<usize> {
        self.env.value("CONTEXT_BYTES")?.as_u64().map(|v| v as usize).ok_or_else(|| JobErr::Builtin("TypeError".into(), String::new()))
    }
    fn generation_limit(&self) -> JR<Value> {
        self.env.value("GENERATION_LIMIT_S")
    }
    fn remaining_override(&self) -> Option<JR<Value>> {
        let f = self.o("remaining");
        if f.is_null() {
            None
        } else {
            Some(self.host.sync(f, None, vec![]))
        }
    }
    fn make_adapter(&self, job_id: &str) -> JR<()> {
        self.create_adapter(job_id)
    }
    fn has_adapter(&self) -> bool {
        !self.adapter.lock().unwrap().is_null()
    }
    fn adapter_await(&self, method: &str, args: Vec<Value>) -> JR<Value> {
        let adapter = self.adapter.lock().unwrap().clone();
        if adapter.is_null() {
            return Err(JobErr::Builtin("AttributeError".into(), String::new()));
        }
        self.host.awaited(&adapter, Some(method), args, Map::new())
    }
    fn adapter_read_record(&self, name: &str) -> JR<Option<Vec<u8>>> {
        let adapter = self.adapter.lock().unwrap().clone();
        let v = self.host.sync(&adapter, Some("read_record"), vec![s(name)])?;
        Ok(contract::bytes_of(&v))
    }
    fn adapter_attr(&self, name: &str, default: Option<Value>) -> JR<Value> {
        let adapter = self.adapter.lock().unwrap().clone();
        self.host.attr(&adapter, name, default)
    }
    fn contract_limits(&self) -> Limits {
        self.limits
    }
    fn skill_instructions(&self) -> JR<(Value, String)> {
        match self.env.override_of("skill_instructions")? {
            Some(f) => {
                let v = self.host.sync(&f, None, vec![])?;
                match v.as_array() {
                    Some(pair) if pair.len() == 2 => Ok((pair[0].clone(), pyv::py_str(&pair[1]))),
                    Some(pair) => Err(JobErr::Value(format!("not enough values to unpack (expected 2, got {})", pair.len()))),
                    None => type_error(),
                }
            }
            None => {
                let (text, digest) = skill_instructions();
                Ok((s(&text), digest))
            }
        }
    }
}

impl PyCollab {
    fn create_adapter(&self, job_id: &str) -> JR<()> {
        let mut kwargs = Map::new();
        kwargs.insert("cancel_event".into(), self.o("cancel").clone());
        let adapter = self.host.call(self.o("adapter_factory"), None, vec![self.o("workspace").clone(), s(job_id)], kwargs, json!({}))?;
        self.host.plain("keep", vec![s("adapter"), adapter.clone()])?;
        *self.adapter.lock().unwrap() = adapter;
        Ok(())
    }
}

fn wrap(r: JR<Value>) -> Value {
    match r {
        Ok(v) => json!({"result": v}),
        Err(e) => e.to_value(),
    }
}

/// The `rea_job.ReaJob` bridge object. Construction errors are kept and reported by the
/// proxy's first call (`__init_result__`), so they reach Python as the ValueError they are.
struct JobObject {
    job: Result<ReaJob, JobErr>,
}

fn arg<'a>(p: &'a Value, name: &str) -> &'a Value {
    p.get(name).unwrap_or(&Value::Null)
}

impl BridgeObject for JobObject {
    fn call(&self, method: &str, p: &Value) -> Result<Value, String> {
        if method == "__init_result__" {
            return Ok(match &self.job {
                Ok(job) => json!({"result": {
                    "request_controls": job.attribute("request_controls"), "generation_options": job.attribute("generation_options"),
                    "explanation_mode": job.attribute("explanation_mode"), "thinking": job.attribute("thinking"),
                    "model": job.attribute("model"), "contract": job.attribute("contract"),
                    "model_question_projection": job.attribute("model_question_projection"), "job_id": job.attribute("job_id"),
                    "started": job.attribute("started")}}),
                Err(e) => e.to_value(),
            });
        }
        let job = self.job.as_ref().map_err(|e| format!("{e:?}"))?;
        match method {
            "__getattr__" => {
                let name = p["name"].as_str().ok_or("name")?;
                job.attribute(name).ok_or_else(|| format!("ReaJob (Rust) has no attribute {name}"))
            }
            "__setattr__" => job.set_attribute(p["name"].as_str().ok_or("name")?, p["value"].clone()).map(|()| Value::Null),
            "_validate" => Ok(wrap(job.validate(p["token"].as_u64().ok_or("token")?, &p["value"]))),
            "explanation_metadata" => Ok(json!({"result": job.explanation_metadata()})),
            _ => {
                let collab = PyCollab::from(p)?;
                let c = &collab;
                Ok(match method {
                    "run" => wrap(job.run(c)),
                    "close" => wrap(job.close(c).map(|()| Value::Null)),
                    "remaining" => wrap(job.remaining(c)),
                    "phase" => wrap(job.phase(c, arg(p, "state").as_str().unwrap_or(""), arg(p, "text").as_str().unwrap_or("")).map(|()| Value::Null)),
                    "_unchanged" => wrap(job.unchanged(c).map(|()| Value::Null)),
                    "generate" => {
                        let validator = ValidatorArg::Foreign(arg(p, "validator").clone());
                        wrap(job.generate(c, arg(p, "instruction"), arg(p, "data"), arg(p, "schema"), validator,
                            arg(p, "formatted_user_text"), arg(p, "phase_name"), arg(p, "review_name")))
                    }
                    other => return Err(format!("ReaJob.{other} is not ported")),
                })
            }
        }
    }
}

fn construct(p: &Value) -> Result<Arc<dyn BridgeObject>, String> {
    let collab = PyCollab::from(p)?;
    let options = Options {
        presence_penalty: arg(p, "presence_penalty").clone(),
        thinking: arg(p, "thinking").clone(),
        explanation_mode: arg(p, "explanation_mode").clone(),
        default_generator: arg(p, "__default_generator__").as_bool().unwrap_or(false),
    };
    let job = ReaJob::new(&collab, arg(p, "contract"), arg(p, "model"), arg(p, "import_receipt"), options);
    Ok(Arc::new(JobObject { job }))
}

pub fn register() {
    objects::register("rea_job.ReaJob", construct);
}

// ---- run_owned through Python --------------------------------------------------------------------

struct PyOwned {
    host: Host,
    runtime: Value,
    record: String,
    identity: Value,
}

impl PyOwned {
    fn rt(&self, method: &str, args: Vec<Value>) -> JR<Value> {
        self.host.sync(&self.runtime, Some(method), args)
    }
    fn rt_await(&self, method: &str, args: Vec<Value>, deadline_at: Option<f64>) -> JR<Value> {
        let opts = match deadline_at {
            Some(d) => json!({"await": true, "deadline_at": d}),
            None => json!({"await": true}),
        };
        self.host.call(&self.runtime, Some(method), args, Map::new(), opts)
    }
}

struct PyJob<'a> {
    owned: &'a PyOwned,
    job: Value,
}

impl OwnedJob for PyJob<'_> {
    fn run(&self, deadline_at: f64) -> JR<Value> {
        self.owned.host.call(&self.job, Some("run"), vec![], Map::new(), json!({"await": true, "deadline_at": deadline_at}))
    }
    fn close(&self) -> JR<()> {
        self.owned.host.awaited(&self.job, Some("close"), vec![], Map::new()).map(|_| ())
    }
    fn cancel_set(&self) -> JR<()> {
        self.owned.host.sync(&self.job, Some("cancel.set"), vec![]).map(|_| ())
    }
    fn remaining(&self) -> JR<Value> {
        self.owned.host.sync(&self.job, Some("remaining"), vec![])
    }
    fn get(&self, name: &str) -> JR<Value> {
        self.owned.host.attr(&self.job, name, None)
    }
    fn set_deadline(&self, deadline: &Value) -> JR<()> {
        self.owned.host.plain("setattr", vec![self.job.clone(), s("deadline"), deadline.clone()]).map(|_| ())
    }
    fn adapter_attr(&self, name: &str, default: Value) -> JR<Value> {
        self.owned.host.attr(&self.job, &format!("adapter.{name}"), Some(default))
    }
    fn explanation_metadata(&self) -> JR<Value> {
        self.owned.host.sync(&self.job, Some("explanation_metadata"), vec![])
    }
}

impl OwnedHost for PyOwned {
    fn turn_get(&self, key: &str) -> JR<Value> {
        self.rt("turn_get", vec![s(key)])
    }
    fn turn_has(&self, key: &str) -> JR<bool> {
        Ok(pyv::truthy(&self.rt("turn_has", vec![s(key)])?))
    }
    fn turn_item(&self, key: &str) -> JR<Value> {
        self.rt("turn_item", vec![s(key)])
    }
    fn turn_set(&self, key: &str, value: Value) -> JR<()> {
        self.rt("turn_set", vec![s(key), value]).map(|_| ())
    }
    fn turn_set_job(&self) -> JR<()> {
        self.rt("turn_set_job", vec![]).map(|_| ())
    }
    fn turn_set_loop(&self) -> JR<()> {
        self.rt("turn_set_loop", vec![]).map(|_| ())
    }
    fn turn_update(&self, pairs: Map<String, Value>) -> JR<()> {
        self.rt("turn_update", vec![Value::Object(pairs)]).map(|_| ())
    }
    fn record_path(&self) -> String {
        self.record.clone()
    }
    fn evidence_path(&self) -> String {
        let path = std::path::Path::new(&self.record);
        let stem = path.file_stem().map(|s| s.to_string_lossy().to_string()).unwrap_or_default();
        path.with_file_name(format!("{stem}-evidence.json")).to_string_lossy().to_string()
    }
    fn private_write(&self, path: &str, value: Value) -> JR<()> {
        self.rt("private_write", vec![s(path), value]).map(|_| ())
    }
    fn job_receipt(&self, state: &str, extra: Map<String, Value>) -> JR<Value> {
        self.rt("job_receipt", vec![s(state), Value::Object(extra)])
    }
    fn record_failure(&self, path: &str, value: Value) -> JR<()> {
        self.rt("record_failure", vec![s(path), value]).map(|_| ())
    }
    fn event(&self, text: &str) -> JR<()> {
        self.rt_await("event", vec![s(text)], None).map(|_| ())
    }
    fn upload(&self, result: &Value, deadline_at: f64) -> JR<Value> {
        self.rt_await("upload", vec![result.clone()], Some(deadline_at))
    }
    fn terminal_message(&self, text: &Value) -> JR<()> {
        self.rt_await("terminal_message", vec![text.clone()], None).map(|_| ())
    }
    fn finish_lifecycle(&self, clean: bool) -> JR<()> {
        self.rt_await("finish_lifecycle", vec![json!(clean)], None).map(|_| ())
    }
    fn declare_message(&self, text: &str, card: &Value, deadline_at: f64) -> JR<Value> {
        self.rt_await("declare_message", vec![s(text), card.clone()], Some(deadline_at))
    }
    fn delete_file(&self, file_id: &Value) -> JR<Value> {
        self.rt_await("delete_file", vec![file_id.clone()], None)
    }
    fn cancelled_text(&self) -> JR<Value> {
        self.rt("cancelled", vec![])
    }
    fn identity(&self) -> Value {
        self.identity.clone()
    }
    fn loop_time(&self) -> JR<f64> {
        self.host.plain("loop_time", vec![])?.as_f64().ok_or_else(|| JobErr::Builtin("TypeError".into(), String::new()))
    }
    fn make_job(&self, _presence_penalty: &Value, _thinking: &Value, _explanation_mode: &Value) -> JR<Box<dyn OwnedJob + '_>> {
        let job = self.rt("make_job", vec![])?;
        Ok(Box::new(PyJob { owned: self, job }))
    }
}

fn owned_from(p: &Value) -> Result<PyOwned, String> {
    let objects = p.get("__objects__").ok_or("__objects__")?;
    Ok(PyOwned {
        host: Host::from(objects).ok_or("host")?,
        runtime: objects["runtime"].clone(),
        record: p["record"].as_str().ok_or("record")?.to_string(),
        identity: p["identity"].clone(),
    })
}

/// `notify(text)` of run_owned: private receipt, then the chat event.
fn owned_notify(h: &dyn OwnedHost, text: &str) -> JR<()> {
    let receipt = h.job_receipt("running", receipt_extra(vec![]))?;
    h.private_write(&h.record_path(), receipt)?;
    h.event(text)
}

fn pair(r: JR<(Value, Value)>) -> Value {
    wrap(r.map(|(a, b)| json!([a, b])))
}

pub fn bridge(function: &str, p: &Value, _state: &Value) -> Result<Value, String> {
    let a = |name: &str| arg(p, name);
    Ok(match function {
        "explanation_review_instructions" => wrap(explanation_review_instructions(a("review_name")).map(Value::String)),
        "explanation_review_user_content" => wrap(explanation_review_user_content(a("review_name"), a("formatted_context")).map(Value::String)),
        "aggregate_explanation_schema" => wrap(aggregate_explanation_schema(a("citations"), a("review_sources"))),
        "aggregate_explanation_instructions" => json!({"result": aggregate_explanation_instructions()}),
        "aggregate_explanation_user_content" => wrap(aggregate_explanation_user_content(a("formatted_context")).map(Value::String)),
        "error_text" => wrap(error_text(a("reason")).map(Value::String)),
        "_json" => json!({"result": canonical(a("value"))}),
        "skill_instructions" => {
            let (text, digest) = skill_instructions();
            json!({"result": [text, digest]})
        }
        "model_identity" => wrap(model_identity(a("model"))),
        "explanation_source_selection" => wrap(explanation_source_selection(a("trace"), a("citations"), a("application"))),
        "explanation_review_sources" => pair(explanation_review_sources(a("application"), a("citations"))),
        "explanation_caller_sources" => pair(explanation_caller_sources(a("application"), a("citations"))),
        "explanation_disk_sources" => pair(explanation_disk_sources(a("application"), a("trace"), a("citations"))),
        "explanation_context" => wrap(explanation_context(a("trace"), a("citations"), a("selection"), a("review_binding"), a("caller_binding"))),
        "explanation_user_content" => wrap(explanation_user_content(a("data"), a("include_question").as_bool().unwrap_or(true)).map(Value::String)),
        "run_owned" => {
            let owned = owned_from(p)?;
            wrap(run_owned(&owned, a("presence_penalty"), a("thinking"), a("explanation_mode")).map(|()| Value::Null))
        }
        "owned_notify" => {
            let owned = owned_from(p)?;
            wrap(owned_notify(&owned, a("text").as_str().unwrap_or("")).map(|()| Value::Null))
        }
        _ => return Err(format!("unknown function rea_job.{function}")),
    })
}

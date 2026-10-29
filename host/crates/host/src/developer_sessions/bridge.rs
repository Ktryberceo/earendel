//! Test tooling: `ProjectSessions` as a bridge object and `handle_control` as a bridge function,
//! with the Python collaborators of the unchanged tests behind the traits of this module.
//!
//! Python side: tests/rust_port/sessions/proxy.py and tests/rust_port/specs/developer_sessions.py.
//! Every call carries an adapter (tests/rust_port/jobs/adapter.py) as a handle; Python objects
//! travel as codec references the proxy's codec keeps alive across calls, so the controller can
//! hold the preview and API objects (or the tests' Mocks) between calls, as `_previews` does.

use super::control::{handle_control, ControlLoop, Controller, Outcome};
use super::{paths, ProjectSessions, Res, ResourceId, Resources, SessError};
use earendel_core::developer_context::pyobj;
use earendel_core::objects::BridgeObject;
use earendel_core::rpc::PyObject;
use earendel_job::developer_review_v2::PyFail;
use earendel_job::jobs_bridge::Adapter;
use earendel_job::jobs_host::JobError;
use earendel_sandbox::HostConfig;
use serde_json::{json, Map, Value};
use std::path::{Path, PathBuf};
use std::sync::Arc;

fn from_job(error: JobError) -> SessError {
    let python = match &error.fail {
        PyFail::Callback { id, .. } => *id,
        PyFail::Raise { .. } => None,
    };
    SessError { kinds: error.kinds(), message: error.message().to_string(), python }
}

/// The reply that raises `error` in the Python caller (tests/rust_port/jobs/adapter.py
/// `raise_from`; the sessions proxy rebuilds the module's own exception classes).
pub fn raise_reply(error: &SessError) -> Value {
    let mut out = Map::new();
    out.insert(pyobj::RAISE.into(), Value::String(error.kind().to_string()));
    out.insert("msg".into(), Value::String(error.message.clone()));
    out.insert("kinds".into(), json!(error.kinds));
    out.insert("id".into(), error.python.map(Value::from).unwrap_or(Value::Null));
    out.insert("attrs".into(), json!({}));
    Value::Object(out)
}

fn reply(outcome: Res<Value>) -> Value {
    match outcome {
        Ok(v) => v,
        Err(e) => raise_reply(&e),
    }
}

/// A Python object behind the adapter.
#[derive(Clone)]
struct Py {
    adapter: Adapter,
}

impl Py {
    fn from(objects: &Value) -> Option<Py> {
        Some(Py { adapter: Adapter(PyObject::from_value(objects.get("adapter")?)?) })
    }
    fn call(&self, target: &Value, method: Option<&str>, args: Vec<Value>, kwargs: Map<String, Value>, awaited: bool) -> Res<Value> {
        self.adapter.call(target, method, args, kwargs, json!({"await": awaited})).map_err(from_job)
    }
    fn method(&self, target: &Value, method: &str, args: Vec<Value>) -> Res<Value> {
        self.call(target, Some(method), args, Map::new(), false)
    }
    fn attr(&self, target: &Value, name: &str) -> Res<Value> {
        self.method(target, "__getattribute__", vec![Value::String(name.into())])
    }
}

// ---------------------------------------------------------------------------------------------
// Resources: the Python FrontendPreview / OwnedAPI until their Rust ports land

struct PyResources<'a> {
    py: &'a Py,
    classes: &'a Value,
}

impl Resources for PyResources<'_> {
    fn open(&self, root: &Path) -> Res<ResourceId> {
        self.py.call(&self.classes["workspace"], None, vec![Value::String(root.to_string_lossy().into_owned())], Map::new(), false)
    }
    fn new_api(&self, workspace: &ResourceId) -> Res<ResourceId> {
        self.py.call(&self.classes["api"], None, vec![workspace.clone()], Map::new(), false)
    }
    fn start_api(&self, api: &ResourceId) -> Res<ResourceId> {
        self.py.method(api, "start", vec![])
    }
    fn new_preview(&self, workspace: &ResourceId, lease: Option<&ResourceId>) -> Res<ResourceId> {
        let mut kwargs = Map::new();
        kwargs.insert("api".into(), lease.cloned().unwrap_or(Value::Null));
        self.py.call(&self.classes["preview"], None, vec![workspace.clone()], kwargs, false)
    }
    fn start_preview(&self, preview: &ResourceId) -> Res<Map<String, Value>> {
        let value = self.py.method(preview, "start", vec![])?;
        match value {
            Value::Object(m) if pyobj::kind(&Value::Object(m.clone())).is_none() => Ok(m),
            other => Err(SessError::new("TypeError", format!("'{}' object is not a mapping", pyobj::type_name(&other)))),
        }
    }
    fn stop(&self, resource: &ResourceId) -> Res<()> {
        self.py.method(resource, "stop", vec![]).map(|_| ())
    }
}

// ---------------------------------------------------------------------------------------------
// The controller object

struct SessionsObject {
    sessions: ProjectSessions,
}

fn arg<'a>(p: &'a Value, name: &str) -> &'a Value {
    &p["args"][name]
}

fn text(v: &Value) -> Res<String> {
    v.as_str().map(String::from).ok_or_else(|| SessError::new("TypeError", "expected str"))
}

/// A path argument as `str(path)` (the proxy sends `os.fspath`).
fn path_arg(v: &Value) -> Res<PathBuf> {
    Ok(PathBuf::from(text(v)?))
}

fn guard(path: &Path) -> Result<(), String> {
    crate::resident_model::io::guard_path(path).map_err(|e| e.message.clone())
}

fn new_sessions(p: &Value) -> Result<Arc<dyn BridgeObject>, String> {
    crate::resident_model::io::set_bridge_mode();
    let a = &p["args"];
    let base = PathBuf::from(a["base"].as_str().ok_or("base")?);
    let key_path = PathBuf::from(a["key_path"].as_str().ok_or("key_path")?);
    let base = paths::absolute(&base);
    let key_path = paths::absolute(&key_path);
    guard(&base)?;
    guard(&key_path)?;
    let host = HostConfig {
        python: p["host"]["python"].as_str().unwrap_or("/usr/bin/python3").to_string(),
        support_dir: p["host"]["support_dir"].as_str().map(PathBuf::from),
    };
    let runner = earendel_data::workspace_store::default_runner().unwrap_or_else(|_| PathBuf::from(earendel_data::workspace_store::RUNNER_NAME));
    Ok(Arc::new(SessionsObject { sessions: ProjectSessions::new(&base, &key_path, host, runner) }))
}

impl SessionsObject {
    fn previews(&self) -> Value {
        let state = self.sessions.lock();
        Value::Array(
            state
                .previews
                .iter()
                .map(|((user, window), owned)| {
                    json!([user, window, owned.root, owned.preview.clone().unwrap_or(Value::Null), owned.api.clone().unwrap_or(Value::Null)])
                })
                .collect(),
        )
    }

    fn dispatch(&self, method: &str, p: &Value) -> Res<Value> {
        let s = &self.sessions;
        let py = Py::from(&p["__objects__"]);
        let classes = p["__objects__"]["classes"].clone();
        let no_python = || SessError::new("RuntimeError", format!("{method}: no Python objects"));
        let resources = py.as_ref().map(|py| PyResources { py, classes: &classes });
        let res = || -> Res<&dyn Resources> { resources.as_ref().map(|r| r as &dyn Resources).ok_or_else(no_python) };
        let a = |name: &str| arg(p, name);
        Ok(match method {
            "__getattr__" => match p["name"].as_str().unwrap_or("") {
                "base" => Value::String(s.base.to_string_lossy().into_owned()),
                "key_path" => Value::String(s.key_path.to_string_lossy().into_owned()),
                "_key" => match s.key() {
                    Some(k) => json!({pyobj::PY: "bytes", "hex": k.iter().map(|b| format!("{b:02x}")).collect::<String>()}),
                    None => Value::Null,
                },
                "_previews" => self.previews(),
                other => return Err(SessError::new("AttributeError", format!("'ProjectSessions' (Rust) has no ported attribute '{other}'"))),
            },
            "__previews_set" => {
                let key = (text(a("user"))?, text(a("window"))?);
                let root = paths::normalize(&paths::absolute(&path_arg(a("root"))?).to_string_lossy());
                let some = |v: &Value| if v.is_null() { None } else { Some(v.clone()) };
                s.lock().set(key, super::Owned { root, preview: some(a("preview")), api: some(a("api")) });
                Value::Null
            }
            "__previews_del" => {
                let key = (text(a("user"))?, text(a("window"))?);
                let mut state = s.lock();
                if let Some(at) = state.previews.iter().position(|(k, _)| *k == key) {
                    state.previews.remove(at);
                }
                Value::Null
            }
            "prepare" => s.prepare().map(|_| Value::Null)?,
            "authorize" => s.authorize(a("user"), a("window"), a("native_key")).map(|_| Value::Null)?,
            "_owner" => Value::String(s.owner(a("user"))?.to_string_lossy().into_owned()),
            "_project" => {
                let (workspace, value) = s.project(a("user"), a("project_id"))?;
                json!({"root": workspace.root().to_string_lossy(), "value": value})
            }
            "_selected_data_binding" => {
                let workspace = earendel_sandbox::Workspace::new(&path_arg(a("root"))?, &s.host)?;
                super::selected_data_binding(&workspace)?.unwrap_or(Value::Null)
            }
            "list_projects" => s.list_projects(a("user"))?,
            "migration_binding" => s.migration_binding(a("user"), a("project_id"))?.unwrap_or(Value::Null),
            "import_selected_data" => s.import_selected_data(res()?, a("user"), a("window"), a("project_id"), a("path"), a("closed_confirmed"))?,
            "inspect_selected_data" => s.inspect_selected_data(a("user"), a("project_id"))?,
            "rollback_selected_data" => s.rollback_selected_data(res()?, a("user"), a("window"), a("project_id"))?,
            "import_selected" => s.import_selected(a("user"), a("window"), a("path"))?,
            "start_preview" => s.start_preview(res()?, a("user"), a("window"), a("project_id"))?,
            "_stop_resources" => {
                let some = |v: &Value| if v.is_null() { None } else { Some(v.clone()) };
                super::stop_resources(res()?, some(a("preview")).as_ref(), some(a("api")).as_ref()).map(|_| Value::Null)?
            }
            "stop_window" => {
                let user = a("user");
                s.stop_window(res()?, a("window"), if user.is_null() { None } else { Some(user) })?
            }
            "stop_project" => s.stop_project(res()?, &text(a("root"))?).map(|_| Value::Null)?,
            "stop_all" => s.stop_all(res()?).map(|_| Value::Null)?,
            other => return Err(SessError::new("AttributeError", format!("'ProjectSessions' (Rust) has no method '{other}'"))),
        })
    }
}

impl BridgeObject for SessionsObject {
    fn call(&self, method: &str, params: &Value) -> Result<Value, String> {
        Ok(reply(self.dispatch(method, params)))
    }
}

pub fn register() {
    earendel_core::objects::register("developer_sessions.ProjectSessions", new_sessions);
}

// ---------------------------------------------------------------------------------------------
// handle_control

struct PyLoop<'a> {
    py: &'a Py,
    objects: &'a Value,
    headers: &'a Value,
}

impl PyLoop<'_> {
    fn object(&self, name: &str) -> &Value {
        &self.objects[name]
    }
    fn admission(&self) -> Res<Value> {
        let runtime = self.py.attr(self.object("loop"), "developer_runtime")?;
        self.py.attr(&runtime, "ADMISSION")
    }
}

impl ControlLoop for PyLoop<'_> {
    fn auth_from(&self, headers: &Value) -> Res<Value> {
        self.py.method(self.object("loop"), "auth_from", vec![headers.clone()])
    }
    fn exchange(&self, auth: &Value) -> Res<(Value, Value)> {
        let mut kwargs = Map::new();
        kwargs.insert("timeout".into(), json!(3));
        let value = self.py.call(
            self.object("loop"),
            Some("exchange"),
            vec![json!("GET"), json!("/api/v1/auths/"), auth.clone(), Value::Null],
            kwargs,
            true,
        )?;
        let items = match pyobj::kind(&value) {
            Some("tuple") => value["items"].as_array().cloned().unwrap_or_default(),
            _ => value.as_array().cloned().unwrap_or_default(),
        };
        if items.len() != 3 {
            return Err(SessError::new("ValueError", format!("not enough values to unpack (expected 3, got {})", items.len())));
        }
        Ok((items[0].clone(), items[2].clone()))
    }
    fn window_header(&self) -> Res<Value> {
        self.py.attr(self.object("loop"), "WINDOW_HEADER")
    }
    fn read_body(&self) -> Res<Value> {
        self.py.call(
            self.object("loop"),
            Some("read_body"),
            vec![self.object("reader").clone(), self.headers.clone(), self.object("rest").clone()],
            Map::new(),
            true,
        )
    }
    fn admission_locked(&self) -> Res<Value> {
        let admission = self.admission()?;
        self.py.method(&admission, "locked", vec![])
    }
    fn active_turns(&self) -> Res<Vec<Value>> {
        let active = self.py.attr(self.object("loop"), "ACTIVE")?;
        let values = self.py.method(&active, "values", vec![])?;
        let listed = self.py.call(self.object("list"), None, vec![values], Map::new(), false)?;
        Ok(listed.as_array().cloned().unwrap_or_default())
    }
    fn turn_busy(&self, turn: &Value) -> Res<Value> {
        self.py.method(self.object("loop"), "turn_busy", vec![turn.clone()])
    }
    fn turn_get(&self, turn: &Value, key: &str) -> Res<Value> {
        self.py.method(turn, "get", vec![Value::String(key.into())])
    }
    fn acquire(&self) -> Res<()> {
        let admission = self.admission()?;
        self.py.call(&admission, Some("acquire"), vec![], Map::new(), true).map(|_| ())
    }
    fn release(&self) -> Res<()> {
        let admission = self.admission()?;
        // asyncio.Lock.release belongs on the loop thread: the helper does it there.
        self.py.call(self.object("aio"), Some("release"), vec![admission], Map::new(), true).map(|_| ())
    }
    fn reply(&self, code: i64, body: &str) -> Res<()> {
        let data = self.py.method(self.object("loop"), "reply", vec![json!(code), Value::String(body.into())])?;
        self.py.method(self.object("writer"), "write", vec![data])?;
        self.py.call(self.object("writer"), Some("drain"), vec![], Map::new(), true).map(|_| ())
    }
    fn cancelled(&self) -> bool {
        let event = self.object("cancel");
        if event.is_null() {
            return false;
        }
        self.py.method(event, "is_set", vec![]).map(|v| earendel_core::py::truthy(&v)).unwrap_or(false)
    }
    fn sessions(&self) -> Res<Box<dyn Controller + '_>> {
        let controller = self.py.call(self.object("sessions"), None, vec![], Map::new(), false)?;
        Ok(Box::new(PyController { py: self.py, target: controller }))
    }
}

/// `sessions()` as the test patched it: the proxy (or a Mock), called through the adapter so
/// `patch.object(controller, ...)` replacements are the ones the routes reach.
struct PyController<'a> {
    py: &'a Py,
    target: Value,
}

impl PyController<'_> {
    fn m(&self, name: &str, args: Vec<&Value>) -> Res<Value> {
        self.py.method(&self.target, name, args.into_iter().cloned().collect())
    }
}

impl Controller for PyController<'_> {
    fn authorize(&self, user: &Value, window: &Value, native_key: &Value) -> Res<()> {
        self.m("authorize", vec![user, window, native_key]).map(|_| ())
    }
    fn list_projects(&self, user: &Value) -> Res<Value> {
        self.m("list_projects", vec![user])
    }
    fn import_selected(&self, user: &Value, window: &Value, path: &Value) -> Res<Value> {
        self.m("import_selected", vec![user, window, path])
    }
    fn start_preview(&self, user: &Value, window: &Value, project_id: &Value) -> Res<Value> {
        self.m("start_preview", vec![user, window, project_id])
    }
    fn stop_window(&self, window: &Value, user: &Value) -> Res<Value> {
        self.m("stop_window", vec![window, user])
    }
    fn inspect_selected_data(&self, user: &Value, project_id: &Value) -> Res<Value> {
        self.m("inspect_selected_data", vec![user, project_id])
    }
    fn import_selected_data(&self, user: &Value, window: &Value, project_id: &Value, path: &Value, closed: &Value) -> Res<Value> {
        self.m("import_selected_data", vec![user, window, project_id, path, closed])
    }
    fn rollback_selected_data(&self, user: &Value, window: &Value, project_id: &Value) -> Res<Value> {
        self.m("rollback_selected_data", vec![user, window, project_id])
    }
    /// The frozen Python host keeps no journal: nothing to review or restore.
    fn review_last_job(&self, _user: &Value, _project_id: &Value) -> Res<Value> {
        Err(SessError::session("invalid_project_request"))
    }
    fn restore_last_job(&self, _user: &Value, _window: &Value, _project_id: &Value, _job_id: &Value) -> Res<Value> {
        Err(SessError::session("invalid_project_request"))
    }
}

/// Module functions (`developer_sessions.<function>`).
pub fn bridge(function: &str, p: &Value, _state: &Value) -> Result<Value, String> {
    crate::resident_model::io::set_bridge_mode();
    match function {
        "handle_control" => {
            let objects = &p["__objects__"];
            let py = Py::from(objects).ok_or("handle_control: no adapter")?;
            let cl = PyLoop { py: &py, objects, headers: &p["headers"] };
            let method = p["method"].as_str().unwrap_or("");
            let route = p["route"].as_str().unwrap_or("");
            Ok(match handle_control(&cl, method, route, &p["headers"]) {
                Ok(Outcome::Replied) => Value::Null,
                Ok(Outcome::Cancelled) => raise_reply(&SessError::new("CancelledError", "")),
                Err(e) => raise_reply(&e),
            })
        }
        // Differential probes of the pure pieces.
        "_normalize" => Ok(Value::String(paths::normalize(p["text"].as_str().ok_or("text")?))),
        "_safe_directory" => Ok(reply(super::safe_directory(&PathBuf::from(p["path"].as_str().ok_or("path")?)).map(|path| Value::String(path.to_string_lossy().into_owned())))),
        _ => Err(format!("developer_sessions.{function} is not ported")),
    }
}

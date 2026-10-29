//! Test isolation for the two guards inside the developer runtime (STATE "Open problems"), each
//! reached through its public entry: under `EARENDEL_TEST_ISOLATION=1`
//! - `developer_runtime::Rt::projects_base` (via `pending_clarification`) refuses the real
//!   `Projects` folder, from `EARENDEL_PROJECTS_DIR` or from the home default, and accepts scratch;
//! - the native Env's `Workspace.copy_app_to` (task_loop::runtime_env) refuses the real Desktop and
//!   accepts a scratch folder.
//!
//! Every refusal happens before any file operation.

use earendel_core::developer_intent as di;
use earendel_host::developer_runtime::{Env, Global, JobChoice, Mode, Rt, RtErr, R};
use earendel_host::resident_model::io;
use serde_json::{json, Map, Value};
use std::path::PathBuf;

fn isolate() {
    std::env::set_var("EARENDEL_TEST_ISOLATION", "1");
    std::env::remove_var("EARENDEL_BRIDGE_ALLOW_HOME");
}

fn account_home() -> PathBuf {
    pycompat::isolation::account_home().expect("account home")
}

fn scratch(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("earendel-isolation-{name}-{}", io::uuid4_hex()));
    std::fs::create_dir_all(&dir).unwrap();
    dir.canonicalize().unwrap()
}

fn refused<T: std::fmt::Debug>(r: &R<T>) -> bool {
    r.as_ref().is_err_and(|e| e.is("PermissionError") && format!("{e:?}").contains("test isolation"))
}

/// The host as `pending_clarification` reaches it: an authenticated account `user-1`, the given
/// `EARENDEL_PROJECTS_DIR` and home.
struct AccountEnv {
    projects: Option<String>,
    home: String,
}

impl Env for AccountEnv {
    fn call(&self, _: &Value, method: Option<&str>, _: Vec<Value>, _: Map<String, Value>, _: Mode, _: Option<f64>) -> R<Value> {
        match method {
            Some("auth_from") => Ok(json!({"authorization": "Bearer test-token"})),
            _ => Ok(Value::Null),
        }
    }
    fn call_keep(&self, _: &Value, _: Option<&str>, _: Option<f64>) -> R<(Value, Value)> {
        unimplemented!()
    }
    fn call_refs(&self, _: &Value, _: &str, _: Vec<Value>) -> R<Value> {
        unimplemented!()
    }
    fn get(&self, _: &Value, _: &Value, _: bool) -> R<Value> {
        Ok(Value::Null)
    }
    fn item(&self, _: &Value, key: &str, _: bool) -> R<Value> {
        Err(RtErr::key(key))
    }
    fn set_item(&self, _: &Value, _: &str, _: Value) -> R<()> {
        Ok(())
    }
    fn update(&self, _: &Value, _: Map<String, Value>) -> R<()> {
        Ok(())
    }
    fn pop(&self, _: &Value, _: &str) -> R<Value> {
        Ok(Value::Null)
    }
    fn values(&self, _: &Value) -> R<Vec<Value>> {
        Ok(vec![])
    }
    fn attr(&self, _: &Value, _: &str, default: Option<Value>, _: bool) -> R<Value> {
        Ok(default.unwrap_or(Value::Null))
    }
    fn set_attr(&self, _: &Value, _: &str, _: Value) -> R<()> {
        Ok(())
    }
    fn has_attr(&self, _: &Value, _: &str) -> R<bool> {
        Ok(false)
    }
    fn callable(&self, _: &Value) -> R<bool> {
        Ok(false)
    }
    fn str(&self, v: &Value) -> R<String> {
        Ok(v.as_str().map(str::to_string).unwrap_or_else(|| v.to_string()))
    }
    fn same(&self, a: &Value, b: &Value) -> bool {
        a == b
    }
    fn global(&self, _: &str) -> Global {
        Global { value: Value::Null, native: true }
    }
    fn current_task(&self) -> Value {
        Value::Null
    }
    fn create_task(&self, _: &Value, _: Vec<Value>, _: Map<String, Value>) -> R<Value> {
        unimplemented!()
    }
    fn closure(&self, _: &str, _: Map<String, Value>, _: bool) -> R<Value> {
        unimplemented!()
    }
    fn new_dict(&self) -> R<Value> {
        unimplemented!()
    }
    fn on_done_finish_owned(&self, _: &Value, _: Vec<Value>) -> R<()> {
        unimplemented!()
    }
    fn wait_task(&self, _: &Value, _: f64) -> R<()> {
        unimplemented!()
    }
    fn sleep(&self, _: &Value) -> R<()> {
        Ok(())
    }
    fn acquire(&self, _: &Value) -> R<()> {
        Ok(())
    }
    fn release(&self, _: &Value) -> R<()> {
        Ok(())
    }
    fn environ(&self, key: &str) -> R<Option<String>> {
        Ok(if key == "EARENDEL_PROJECTS_DIR" { self.projects.clone() } else { None })
    }
    fn home(&self) -> R<String> {
        Ok(self.home.clone())
    }
    fn routes(&self) -> R<di::Routes> {
        Ok(di::Routes::new())
    }
    fn engine(&self) -> R<Value> {
        Ok(json!("tools"))
    }
    fn heavy_model(&self) -> R<Value> {
        unimplemented!()
    }
    fn heavy_inventory(&self) -> R<Value> {
        unimplemented!()
    }
    fn job_class(&self, choice: &JobChoice) -> R<Value> {
        Ok(choice.to_value())
    }
    fn workspace(&self, _: &str) -> R<Value> {
        unimplemented!()
    }
    fn sessions_stop_project(&self, _: &str) -> R<()> {
        unimplemented!()
    }
    fn sessions_migration_binding(&self, _: &Value, _: &Value) -> R<Value> {
        unimplemented!()
    }
    fn sessions_project(&self, _: &Value, _: &Value) -> R<Value> {
        unimplemented!()
    }
    fn rea_runner(&self) -> R<Value> {
        unimplemented!()
    }
    fn rea_aggregate_mode(&self) -> R<Value> {
        unimplemented!()
    }
    fn exchange(&self, _: &Value, _: &str, path: &str, _: &Value, _: Option<Vec<u8>>, _: Option<f64>, _: Option<f64>) -> R<(Value, Value)> {
        assert_eq!(path, "/api/v1/auths/");
        Ok((json!(200), json!("{\"id\": \"user-1\"}")))
    }
}

/// A continuation of a clarification: the request that makes `pending_clarification` read the
/// account's job records under the projects folder.
fn continuation(env: &AccountEnv) -> R<Value> {
    let body = json!({"chat_id": "chat-1", "user_message": {"id": "u2", "parentId": "assistant-1", "content": "sì"}});
    Rt::new(env).pending_clarification(&Value::Null, &body, &json!({"authorization": "Bearer test-token"}))
}

#[test]
fn developer_runtime_projects_base() {
    isolate();
    let real_projects = account_home().join("Library/Application Support/Earendel/Projects");
    let from_env = AccountEnv { projects: Some(real_projects.to_string_lossy().into_owned()), home: scratch("rt-home").to_string_lossy().into_owned() };
    assert!(refused(&continuation(&from_env)), "{:?}", continuation(&from_env));
    let from_home = AccountEnv { projects: None, home: account_home().to_string_lossy().into_owned() };
    assert!(refused(&continuation(&from_home)), "{:?}", continuation(&from_home));
    let home = scratch("rt-scratch");
    let scratch_env = AccountEnv { projects: None, home: home.to_string_lossy().into_owned() };
    assert_eq!(continuation(&scratch_env).map_err(|e| format!("{e:?}")), Ok(Value::Null), "no receipt in scratch: not pending");
    let projects = AccountEnv { projects: Some(home.join("projects").to_string_lossy().into_owned()), home: home.to_string_lossy().into_owned() };
    assert_eq!(continuation(&projects).map_err(|e| format!("{e:?}")), Ok(Value::Null));
}

#[test]
fn native_env_copy_app_to_desktop() {
    use earendel_host::developer_sessions::{native::NativeResources, ProjectSessions};
    use earendel_host::task_loop::{runtime_env::NativeEnv, testing};
    isolate();
    let base = scratch("rt-desktop");
    let (host, _calls) = testing::host_with(&base, testing::quiet_services(), Box::new(|_| testing::ok(200, b"{}")));
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
    let python = ["/opt/homebrew/bin/python3", "/usr/bin/python3"].into_iter().find(|p| std::path::Path::new(p).exists()).unwrap();
    let config = || earendel_sandbox::HostConfig { python: python.into(), support_dir: None };
    let runner = base.join("earendel-migrate");
    let sessions: &'static ProjectSessions = Box::leak(Box::new(ProjectSessions::new(&base.join("projects"), &base.join("access"), config(), runner.clone())));
    let resources: &'static NativeResources = Box::leak(Box::new(NativeResources::new(config(), runner)));
    let env = NativeEnv::new(host, runtime.handle().clone(), sessions, resources, config(), None);
    std::fs::create_dir_all(base.join("project")).unwrap();
    let ws = env.workspace(&base.join("project").to_string_lossy()).map_err(|e| format!("{e:?}")).unwrap();
    let copy = |desktop: &PathBuf| env.call(&ws, Some("copy_app_to"), vec![json!(desktop.to_string_lossy()), json!("Gioco")], Map::new(), Mode::Sync, None);
    let real = copy(&account_home().join("Desktop"));
    assert!(refused(&real), "{real:?}");
    let desktop = base.join("Desktop");
    std::fs::create_dir_all(&desktop).unwrap();
    let scratch_copy = copy(&desktop);
    // No app was packaged, so the copy itself fails, past the guard.
    assert!(!refused(&scratch_copy), "{scratch_copy:?}");
}

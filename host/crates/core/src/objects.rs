//! Rust objects that live across bridge calls (test tooling): a Python proxy class creates one
//! with `obj.new`, calls its methods with `obj.call` and drops it with `obj.drop`. Methods take
//! `&self` and may run concurrently (one thread awaits `run()` while another reads progress),
//! so implementations keep their state behind their own locks and never hold one across a
//! callback into Python.

use serde_json::{json, Value};
use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex, OnceLock};

pub trait BridgeObject: Send + Sync {
    /// `method` with the Python-bound `params`; `"__getattr__"` with `{"name": …}` reads an attribute.
    fn call(&self, method: &str, params: &Value) -> Result<Value, String>;
}

pub type Constructor = fn(&Value) -> Result<Arc<dyn BridgeObject>, String>;

fn classes() -> &'static Mutex<HashMap<String, Constructor>> {
    static CLASSES: OnceLock<Mutex<HashMap<String, Constructor>>> = OnceLock::new();
    CLASSES.get_or_init(Default::default)
}

fn objects() -> &'static Mutex<HashMap<u64, Arc<dyn BridgeObject>>> {
    static OBJECTS: OnceLock<Mutex<HashMap<u64, Arc<dyn BridgeObject>>>> = OnceLock::new();
    OBJECTS.get_or_init(Default::default)
}

static NEXT: AtomicU64 = AtomicU64::new(1);

/// Make `class` constructible from Python (`"module.Class"`).
pub fn register(class: &str, constructor: Constructor) {
    classes().lock().unwrap().insert(class.to_string(), constructor);
}

pub fn bridge(function: &str, p: &Value) -> Result<Value, String> {
    match function {
        "new" => {
            let class = p["class"].as_str().ok_or("class")?;
            let constructor = *classes().lock().unwrap().get(class).ok_or_else(|| format!("unknown class {class}"))?;
            let object = constructor(&p["params"])?;
            let id = NEXT.fetch_add(1, Ordering::Relaxed);
            objects().lock().unwrap().insert(id, object);
            Ok(json!({"__rust_object__": id}))
        }
        "call" => {
            let id = p["id"].as_u64().ok_or("id")?;
            // Clone the Arc and release the table lock before calling: calls may be long.
            let object = objects().lock().unwrap().get(&id).cloned().ok_or("no such object")?;
            object.call(p["method"].as_str().ok_or("method")?, &p["params"])
        }
        "drop" => {
            let id = p["id"].as_u64().ok_or("id")?;
            // Release the table lock before the object is dropped: its `Drop` may drop objects
            // it owns through this table (developer_agents' AgentObject drops its inner job).
            let removed = objects().lock().unwrap().remove(&id);
            drop(removed);
            Ok(Value::Null)
        }
        _ => Err(format!("obj.{function} is unknown")),
    }
}

/// A test class: a counter whose `wait` blocks until `release`, to prove concurrent calls.
struct Probe {
    count: Mutex<i64>,
    gate: Mutex<bool>,
    signal: std::sync::Condvar,
}

impl BridgeObject for Probe {
    fn call(&self, method: &str, params: &Value) -> Result<Value, String> {
        match method {
            "add" => {
                let mut c = self.count.lock().unwrap();
                *c += params["n"].as_i64().unwrap_or(1);
                Ok(json!(*c))
            }
            "__getattr__" if params["name"] == "count" => Ok(json!(*self.count.lock().unwrap())),
            "wait" => {
                let mut open = self.gate.lock().unwrap();
                while !*open {
                    open = self.signal.wait(open).unwrap();
                }
                Ok(json!("released"))
            }
            "release" => {
                *self.gate.lock().unwrap() = true;
                self.signal.notify_all();
                Ok(Value::Null)
            }
            _ => Err(format!("Probe.{method} is unknown")),
        }
    }
}

pub fn register_builtin() {
    register("objects.Probe", |p| {
        Ok(Arc::new(Probe { count: Mutex::new(p["start"].as_i64().unwrap_or(0)), gate: Mutex::new(false), signal: Default::default() }))
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    /// An object owning another bridge object, as `developer_agents`' `AgentObject` owns its
    /// inherited job: dropping it drops the inner one through the table.
    struct Owner {
        inner: u64,
    }

    impl BridgeObject for Owner {
        fn call(&self, _method: &str, _params: &Value) -> Result<Value, String> {
            Ok(Value::Null)
        }
    }

    impl Drop for Owner {
        fn drop(&mut self) {
            let _ = bridge("drop", &json!({"id": self.inner}));
        }
    }

    /// Regression (combined run under 3.12, 2026-10-25): `drop` released the object while the
    /// table lock was held, so an object whose `Drop` drops another one locked the table again
    /// and every later bridge object call hung (test_developer_agents).
    #[test]
    fn dropping_an_object_that_drops_another_does_not_deadlock() {
        register_builtin();
        register("objects.test.Owner", |p| Ok(Arc::new(Owner { inner: p["inner"].as_u64().unwrap_or(0) })));
        let inner = bridge("new", &json!({"class": "objects.Probe", "params": {}})).unwrap()["__rust_object__"].as_u64().unwrap();
        let outer = bridge("new", &json!({"class": "objects.test.Owner", "params": {"inner": inner}})).unwrap()["__rust_object__"].clone();
        let (done, finished) = std::sync::mpsc::channel();
        std::thread::spawn(move || {
            let _ = bridge("drop", &json!({"id": outer}));
            let _ = done.send(());
        });
        assert!(finished.recv_timeout(std::time::Duration::from_secs(10)).is_ok(), "obj.drop deadlocked");
        assert!(bridge("call", &json!({"id": inner, "method": "add", "params": {}})).is_err(), "inner object not dropped");
    }
}

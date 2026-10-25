//! A task module for tests and `check`: services that do nothing outside the process and an
//! exchange answered by a closure (Python tests replace `loop.exchange`).

use super::http::Exchanged;
use super::services::*;
use super::state::{BoxFuture, Diagnostics, Exchanger, Host, LocalFuture, TraceRef, TurnRef};
use super::view::Headers;
use super::Res;
use serde_json::{json, Value};
use std::sync::{Arc, Mutex};

/// One recorded upstream call.
#[derive(Debug, Clone, PartialEq)]
pub struct Call {
    pub method: String,
    pub path: String,
    pub headers: Headers,
    pub body: Option<Vec<u8>>,
    pub timeout: f64,
}

type Answer = dyn Fn(&Call) -> Res<Exchanged> + Send + Sync;

/// `loop.exchange` replaced: every call is recorded and answered by `answer`.
pub struct Scripted {
    pub calls: Arc<Mutex<Vec<Call>>>,
    pub answer: Box<Answer>,
    /// Seconds before the answer (a slow upstream), per call.
    pub delay: Box<dyn Fn(&Call) -> f64 + Send + Sync>,
}

impl Exchanger for Scripted {
    fn exchange<'a>(&'a self, method: &'a str, path: &'a str, headers: &'a Headers, body: Option<&'a [u8]>, timeout: f64) -> BoxFuture<'a, Res<Exchanged>> {
        let call = Call { method: method.into(), path: path.into(), headers: headers.clone(), body: body.map(<[u8]>::to_vec), timeout };
        self.calls.lock().unwrap_or_else(|e| e.into_inner()).push(call.clone());
        let result = (self.answer)(&call);
        let delay = (self.delay)(&call);
        Box::pin(async move {
            if delay > 0.0 {
                tokio::time::sleep(std::time::Duration::from_secs_f64(delay)).await;
            }
            result
        })
    }
}

pub fn ok(status: i128, body: &[u8]) -> Res<Exchanged> {
    Ok(Exchanged { status, headers: Headers::new(), payload: body.to_vec() })
}

pub struct Quiet;

impl Sessions for Quiet {
    fn prepare(&self) -> Res<()> {
        Ok(())
    }
    fn stop_window(&self, _window: &str) -> Res<()> {
        Ok(())
    }
    fn stop_all(&self) -> Res<()> {
        Ok(())
    }
    fn handle_control<'a>(&'a self, _host: &'a Arc<Host>, io: ControlIo) -> LocalFuture<'a, Res<()>> {
        Box::pin(async move { io.writer.write(&super::http::reply_json(404, "{}")).await })
    }
}

impl HeavyStatus for Quiet {
    fn installed(&self) -> Res<Value> {
        Ok(json!(true))
    }
    fn status(&self, _details: bool) -> Res<Value> {
        Ok(json!({"installed": true}))
    }
}

impl RouteModel for Quiet {
    fn route_request(&self, _host: &Host, _body: &mut Value, _project_mode: bool, _history: Option<&Value>) -> Res<Option<Value>> {
        Ok(None)
    }
}

impl Sampler for Quiet {
    fn sample(&self, model: &str) -> Value {
        json!({"event": "sample", "model": model, "service_available": false, "model_downloaded": null, "model_resident": null})
    }
}

impl Resident for Quiet {
    fn note(&self, _model: &str) -> Res<()> {
        Ok(())
    }
}

impl Commands for Quiet {
    fn dispatch<'a>(&'a self, _host: &'a Arc<Host>, _writer: &'a Writer, _body: &'a Value, _headers: &'a Headers, _trace: &'a TraceRef, _route: &'a Value)
        -> LocalFuture<'a, Res<bool>> {
        Box::pin(async { Ok(true) })
    }
    fn stop<'a>(&'a self, _host: &'a Arc<Host>, _turn: &'a TurnRef) -> LocalFuture<'a, Res<bool>> {
        Box::pin(async { Ok(true) })
    }
}

/// Services that never leave the process.
pub fn quiet_services() -> Services {
    Services {
        runtime: Box::new(NoRuntime),
        verification: Box::new(IdleVerification),
        pins: Box::new(NoPins),
        commands: Box::new(Quiet),
        sessions: Box::new(Quiet),
        heavy: Box::new(Quiet),
        route_model: Box::new(Quiet),
        sampler: Box::new(Quiet),
        resident: Box::new(Quiet),
    }
}

/// A host whose diagnostics go to `directory` and whose upstream is `answer`.
pub fn host_with(directory: &std::path::Path, services: Services, answer: Box<Answer>) -> (Arc<Host>, Arc<Mutex<Vec<Call>>>) {
    host_slow(directory, services, answer, Box::new(|_| 0.0))
}

/// The same with a per-call delay.
pub fn host_slow(directory: &std::path::Path, services: Services, answer: Box<Answer>, delay: Box<dyn Fn(&Call) -> f64 + Send + Sync>)
    -> (Arc<Host>, Arc<Mutex<Vec<Call>>>) {
    let diagnostics = Arc::new(Diagnostics {
        store: Mutex::new(crate::runtime_diagnostics::Store::new(
            Some(directory.to_path_buf()),
            earendel_data::pyjson::Val::Int((crate::runtime_diagnostics::MAX_BYTES as i64).into()),
            crate::runtime_diagnostics::AGE,
        )),
        session: "test-session".into(),
        build: crate::runtime_diagnostics::Build { here: directory.to_path_buf(), python_version: String::new(), context_tokens: earendel_data::pyjson::Val::Int(32768.into()) },
        seams: Box::new(crate::runtime_diagnostics::NativeSeams),
    });
    let calls = Arc::new(Mutex::new(Vec::new()));
    let exchanger = Scripted { calls: calls.clone(), answer, delay };
    let host = Host::new(diagnostics, services, Box::new(exchanger), "test-revision".into(), directory.to_path_buf());
    (host, calls)
}

/// A fresh private folder under the system temporary directory.
pub fn scratch(name: &str) -> std::path::PathBuf {
    let dir = std::env::temp_dir().join(format!("earendel-task-loop-{name}-{}", crate::resident_model::io::uuid4_hex()));
    let _ = std::fs::create_dir_all(&dir);
    dir
}

/// Run `f` on a current-thread runtime with a `LocalSet`, as the module runs.
pub fn run<F: std::future::Future>(host: &Arc<Host>, f: F) -> F::Output {
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().expect("runtime");
    *super::state::lock(&host.runtime) = Some(runtime.handle().clone());
    let local = tokio::task::LocalSet::new();
    local.block_on(&runtime, f)
}

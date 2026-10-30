//! `Backend(task_loop)` on the native task loop. The first three are the Python tests that use
//! `v.Backend(loop)` (tests/test_extended_verification.py, tests/test_portable_verification.py),
//! with the same mocks (`AsyncMock` → [`LoopBackend::fix`], `memory_admission` and
//! `diagnostics.sample` patched → a fixed admission and [`Quiet`]); the rest prove the wiring:
//! awaited calls reach the loop, a deadline drops them, and the service starts a real run.

use super::*;
use earendel_host::task_loop::testing::{self, Call};
use std::sync::atomic::{AtomicUsize, Ordering};

/// Never the live Ollama, chat or task module: `comparison()` and `sample()` read 11434.
fn isolate() {
    std::env::set_var("EARENDEL_TEST_ISOLATION", "1");
}

fn v(value: Value) -> Val {
    io::value_to_val(&value)
}

fn allowed() -> Box<dyn Fn() -> Val + Send + Sync> {
    Box::new(|| v(json!({"allowed": true})))
}

/// `patch.object(d, 'sample', return_value={'model_resident': False})`, `patch.object(d.STORE, 'emit')`.
struct Quiet;

impl Diagnostics for Quiet {
    fn identifiers(&self) -> PyResult<Val> {
        Ok(Val::Dict(vec![]))
    }
    fn sample(&self, _model: &str) -> PyResult<Val> {
        Ok(v(json!({"model_resident": false})))
    }
    fn emit(&self, _event: Val) -> PyResult<()> {
        Ok(())
    }
    fn session(&self) -> PyResult<Val> {
        Ok(s("test-session"))
    }
}

/// tests/test_portable_verification.py's FakeBackend, for the cases used here (`ok` passes).
struct Fake;

impl Backend for Fake {
    fn busy(&self) -> PyResult<bool> {
        Ok(false)
    }
    fn unsafe_value(&self) -> PyResult<Val> {
        Ok(Val::Bool(false))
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
    fn execute(&self, _case: &Val, _runner: &dyn RunnerRef, _timeout: &Val, _t: &mut Turn) -> Res<Val> {
        Ok(v(json!({"matched": true})))
    }
    fn stop(&self, _t: &mut Turn) -> Res<Val> {
        Ok(Val::Bool(true))
    }
    fn release_resources(&self, _t: &mut Turn) -> Res<Val> {
        Ok(Val::Bool(true))
    }
    fn close(&self, _t: &mut Turn) -> Res<Val> {
        Ok(Val::Bool(true))
    }
}

type Answer = Box<dyn Fn(&Call) -> earendel_host::task_loop::Res<earendel_host::task_loop::http::Exchanged> + Send + Sync>;

fn host(name: &str, answer: Answer) -> (Arc<Host>, Arc<Mutex<Vec<Call>>>, PathBuf) {
    isolate();
    let dir = testing::scratch(name);
    let (host, calls) = testing::host_with(&dir, testing::quiet_services(), answer);
    (host, calls, dir)
}

/// `b = v.Backend(loop); b.available = AsyncMock(return_value=True); b.open = AsyncMock(); ...`
fn mocked_backend(host: &Arc<Host>) -> (Arc<LoopPort>, Arc<LoopBackend>) {
    let port = Arc::new(LoopPort::default());
    port.attach(host);
    let b = Arc::new(LoopBackend::with_admission(port.clone(), Arc::new(Quiet), allowed()));
    b.fix("available", Val::Bool(true));
    b.fix("open", Val::Null);
    b.fix("stop", Val::Bool(true));
    b.fix("close", Val::Bool(true));
    b.fix("release_resources", Val::Bool(true));
    (port, b)
}

fn report_of(r: &Runner) -> Value {
    io::val_to_value(&r.report().unwrap())
}

fn outcomes(r: &Runner) -> Vec<Value> {
    report_of(r)["cases"].as_array().cloned().unwrap_or_default().iter().map(|c| c["outcome"].clone()).collect()
}

async fn start(r: &Arc<Runner>, owner: &str) -> (i64, Val) {
    let (r, owner) = (r.clone(), s(owner));
    off_loop(move || r.start(&Val::Dict(vec![]), &owner, &Val::Null)).await.unwrap().map_err(|_| ()).unwrap()
}

/// `await asyncio.wait_for(r.task, seconds)` (the loop keeps running meanwhile).
async fn wait_task(r: &Arc<Runner>, seconds: f64) -> bool {
    let until = io::monotonic() + seconds;
    while r.task_running().unwrap() {
        if io::monotonic() >= until {
            return false;
        }
        tokio::time::sleep(Duration::from_millis(5)).await;
    }
    true
}

/// test_extended_verification.ExtendedTests.test_stop_and_user_activity_during_idle_and_recovery
#[test]
fn test_stop_and_user_activity_during_idle_and_recovery() {
    for reason in ["stop", "user_activity"] {
        let (host, _calls, dir) = host("verify-idle-stop", Box::new(|_| testing::ok(200, b"{}")));
        let (port, b) = mocked_backend(&host);
        let suite = v(json!({"version": "fixture", "budget_seconds": 3, "cases": [
            {"id": "idle", "idle": true, "idle_seconds": 2, "sample_interval_seconds": 1, "timeout": 3},
            {"id": "never", "timeout": 1}]}));
        let r = Runner::with_admission(b, Some(dir.join("verification")), Some(suite), Arc::new(Quiet), allowed());
        testing::run(&host, async {
            port.ensure_pump();
            assert_eq!(start(&r, "w").await.0, 202);
            while report_of(&r)["active_resource_samples"].as_array().is_none_or(|a| a.is_empty()) {
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
            let (r2, why) = (r.clone(), reason.to_string());
            off_loop(move || r2.stop(&why).map(|_| ())).await.unwrap().map_err(|_| ()).unwrap();
            assert!(wait_task(&r, 1.0).await, "{reason}: the run did not end within 1 s");
            assert_eq!(outcomes(&r), vec![json!("cancelled"), json!("cancelled")], "{reason}");
            assert_eq!(report_of(&r)["cleanup"], json!("released"), "{reason}");
            r.set_backend(Arc::new(Fake));
            r.attrs().set("suite", v(json!({"version": "fixture", "budget_seconds": 3, "cases": [{"id": "ok", "timeout": 1}]}))).unwrap();
            start(&r, "w").await;
            assert!(wait_task(&r, 5.0).await);
            assert_eq!(outcomes(&r), vec![json!("passed")], "{reason}");
        });
    }
}

/// test_extended_verification.ExtendedTests.test_idle_timeout_retains_samples_and_recovers
#[test]
fn test_idle_timeout_retains_samples_and_recovers() {
    let (host, _calls, dir) = host("verify-idle-timeout", Box::new(|_| testing::ok(200, b"{}")));
    let (port, b) = mocked_backend(&host);
    let suite = v(json!({"version": "fixture", "budget_seconds": 3, "cases": [{"id": "idle", "idle": true, "idle_seconds": 2, "timeout": 0.1}]}));
    let r = Runner::with_admission(b, Some(dir.join("verification")), Some(suite), Arc::new(Quiet), allowed());
    testing::run(&host, async {
        port.ensure_pump();
        start(&r, "w").await;
        assert!(wait_task(&r, 5.0).await);
        let report = report_of(&r);
        assert_eq!(report["cases"][0]["outcome"], json!("timed_out"));
        assert_eq!(report["cases"][0]["resource_samples"].as_array().map(Vec::len), Some(1));
        assert!(!r.is_busy());
    });
}

/// test_portable_verification.RunnerTests.test_unsafe_backend_never_adjusts_model_lease
#[test]
fn test_unsafe_backend_never_adjusts_model_lease() {
    let (host, calls, _dir) = host("verify-unsafe", Box::new(|_| testing::ok(200, b"{\"tasks\": []}")));
    let port = Arc::new(LoopPort::default());
    port.attach(&host);
    let b = LoopBackend::new(port, Arc::new(Quiet));
    b.attributes().set("unsafe", Val::Bool(true)).unwrap();
    b.attributes().set("touched", backend::set_val(vec![s("qwen3.5:9b")])).unwrap();
    let released = b.release_resources(&mut Turn::enter(Cancel::none())).map_err(|_| ()).unwrap();
    assert!(matches!(released, Val::Bool(false)));
    assert!(calls.lock().unwrap().is_empty(), "an unsafe backend asked the chat service for nothing");
}

/// `available(auth)`: `GET /api/tasks` through the loop's exchange (timeout 3), true only for a
/// 200 with no tasks; the backend's busy state is the loop's ACTIVE turns.
#[test]
fn available_and_busy_read_the_native_loop() {
    let answers = Arc::new(AtomicUsize::new(0));
    let a2 = answers.clone();
    let (host, calls, _dir) = host(
        "verify-available",
        Box::new(move |_| match a2.fetch_add(1, Ordering::SeqCst) {
            0 => testing::ok(200, b"{\"tasks\": []}"),
            1 => testing::ok(200, b"{\"tasks\": [\"t\"]}"),
            _ => testing::ok(500, b"{}"),
        }),
    );
    let port = Arc::new(LoopPort::default());
    port.attach(&host);
    let b = Arc::new(LoopBackend::new(port.clone(), Arc::new(Quiet)));
    testing::run(&host, async {
        port.ensure_pump();
        let auth = v(json!({"authorization": "Bearer token"}));
        for expected in [true, false, false] {
            let (b2, a) = (b.clone(), auth.clone());
            let got = off_loop(move || b2.available(&a, &mut Turn::enter(Cancel::none())).map_err(|_| ())).await.unwrap().unwrap();
            assert!(matches!(got, Val::Bool(b) if b == expected));
        }
        assert!(!b.busy().unwrap());
        let turn = st::Turn::new(json!({"message_id": "m", "window_id": "w", "pending_forward": true}), true);
        host.active_set("m", turn);
        assert!(b.busy().unwrap());
        assert_eq!(b.chat.owned(&s("w")).unwrap().len(), 1);
        assert!(b.chat.active_busy(&s("m")).unwrap());
    });
    let calls = calls.lock().unwrap();
    assert_eq!(calls.len(), 3);
    assert!(calls.iter().all(|c| c.method == "GET" && c.path == "/api/tasks" && c.timeout == 3.0));
    assert_eq!(calls[0].headers.get("authorization"), Some(&json!("Bearer token")));
}

/// A `wait_for` deadline drops the awaited exchange (`TimeoutError`), and the emulated loop is
/// free while the real one works.
#[test]
fn a_deadline_cancels_the_awaited_loop_call() {
    isolate();
    let (host, _calls) = testing::host_slow(&testing::scratch("verify-deadline-slow"), testing::quiet_services(), Box::new(|_| testing::ok(200, b"{}")), Box::new(|_| 5.0));
    let port = Arc::new(LoopPort::default());
    port.attach(&host);
    let chat = Arc::new(LoopChat::new(port.clone()));
    testing::run(&host, async {
        port.ensure_pump();
        let c2 = chat.clone();
        let started = io::monotonic();
        let out = off_loop(move || {
            let mut t = Turn::enter(Cancel::none());
            t.wait_for(0.2, |t| c2.exchange("GET", "/api/tasks", &Val::Dict(vec![]), None, None, t).map(|_| ()))
        })
        .await
        .unwrap();
        assert!(matches!(out, Err(Raise::Timeout)), "{out:?}");
        assert!(io::monotonic() - started < 2.0);
    });
}

/// The service end to end on the loop: the routes' checks, a start that admits, a run that
/// fails at `open()` (the chat service is the live port, refused under test isolation) and
/// cleans up, and status/owner as the Verification window reads them.
#[test]
fn the_service_starts_a_run_on_the_native_loop() {
    isolate();
    let dir = testing::scratch("verify-service");
    let suite = v(json!({"version": "fixture", "budget_seconds": 3, "cases": [{"id": "short", "timeout": 1}]}));
    let service = LoopVerification::with(Some(dir.join("verification")), Some(suite), allowed());
    let runner = service.runner.clone();
    let mut services = testing::quiet_services();
    services.verification = Box::new(service);
    let (host, calls) = testing::host_with(&dir, services, Box::new(|_| testing::ok(200, b"{\"tasks\": []}")));
    host.services.verification.attach(&host);
    testing::run(&host, async {
        let service = &host.services.verification;
        assert_eq!(service.status(), json!({"state": "idle"}));
        assert!(!service.busy() && !service.unsafe_backend());
        let auth: Headers = json!({"authorization": "Bearer token"}).as_object().cloned().unwrap();
        let (code, body) = service.start(&host, &auth, "00000000-0000-0000-0000-000000000001", &json!("other")).await;
        assert_eq!((code, body), (400, json!({"reason": "invalid_profile"})));
        let (code, body) = service.start(&host, &auth, "00000000-0000-0000-0000-000000000001", &Value::Null).await;
        assert_eq!(code, 202, "{body}");
        assert_eq!(body["state"], json!("running"));
        assert!(service.wait_task(10.0).await);
        let status = service.status();
        assert_eq!(status["state"], json!("error"), "{status}");
        assert_eq!(status["cleanup"], json!("runner_error"));
        assert_eq!(status["cases"][0]["outcome"], json!("unobservable"));
        assert_eq!(status["cleanup_pending"], json!(false));
        assert_eq!(service.owner(), Value::Null);
        assert!(service.stop("stop").await, "an idle runner stops at once");
    });
    let run_id = io::val_to_value(&runner.report().unwrap())["run_id"].as_str().unwrap().to_string();
    assert!(dir.join("verification").join(&run_id).join("report.json").is_file());
    let calls = calls.lock().unwrap();
    assert!(calls.iter().all(|c| c.path == "/api/tasks"), "{calls:?}");
}

/// A backend whose cleanup is pending and whose `stop()` raises (an exception Python's
/// `Backend.stop` does not catch).
struct Raising;

impl Backend for Raising {
    fn busy(&self) -> PyResult<bool> {
        Ok(false)
    }
    fn unsafe_value(&self) -> PyResult<Val> {
        Ok(Val::Bool(true))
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
    fn execute(&self, _case: &Val, _runner: &dyn RunnerRef, _timeout: &Val, _t: &mut Turn) -> Res<Val> {
        Ok(Val::Dict(vec![]))
    }
    fn stop(&self, _t: &mut Turn) -> Res<Val> {
        Err(PyExc::new("RuntimeError", "backend").into())
    }
    fn release_resources(&self, _t: &mut Turn) -> Res<Val> {
        Ok(Val::Bool(true))
    }
    fn close(&self, _t: &mut Turn) -> Res<Val> {
        Ok(Val::Bool(true))
    }
}

/// One raw request through the task module's connection handler: the raw answer.
fn exchange_raw(host: &Arc<Host>, request: Vec<u8>) -> Vec<u8> {
    testing::run(host, async {
        let listener = tokio::net::TcpListener::bind(("127.0.0.1", 0)).await.unwrap();
        let port = listener.local_addr().unwrap().port();
        let h = host.clone();
        tokio::task::spawn_local(async move {
            let (stream, _) = listener.accept().await.unwrap();
            tl::handle::connection(h, stream).await;
        });
        let mut client = tokio::net::TcpStream::connect(("127.0.0.1", port)).await.unwrap();
        use tokio::io::{AsyncReadExt, AsyncWriteExt};
        client.write_all(&request).await.unwrap();
        let mut out = Vec::new();
        client.read_to_end(&mut out).await.unwrap();
        out
    })
}

/// Python: an exception from `runner.stop()` / `runner.backend.stop()` leaves the handler, whose
/// connection answers 502 "Il modulo non ha raggiunto la chat." — on the stop route and before a
/// completion is dispatched. A refusal (503 stopped false, 409) would claim a clean answer.
#[test]
fn a_raising_stop_answers_502_as_python() {
    isolate();
    let dir = testing::scratch("verify-raising-stop");
    let service = LoopVerification::with(Some(dir.join("verification")), None, allowed());
    service.runner.set_backend(Arc::new(Raising));
    let mut services = testing::quiet_services();
    services.verification = Box::new(service);
    // Open WebUI names the logged-in user; the verification routes act for that account.
    let (host, _calls) = testing::host_with(&dir, services, Box::new(|c| if c.path == "/api/v1/auths/" { testing::ok(200, br#"{"id": "user-1"}"#) } else { testing::ok(200, b"{}") }));
    host.services.verification.attach(&host);
    let detail = "{\"detail\": \"Il modulo non ha raggiunto la chat.\"}";
    let stop = b"POST /earendel/verification/stop HTTP/1.1\r\nAuthorization: Bearer fixture\r\nX-Earendel-Window: 0f0e0d0c-0b0a-4908-8706-050403020100\r\nContent-Length: 0\r\n\r\n".to_vec();
    let answer = String::from_utf8_lossy(&exchange_raw(&host, stop)).into_owned();
    assert!(answer.starts_with("HTTP/1.1 502") && answer.ends_with(detail), "{answer}");
    let body = br#"{"model": "qwen3.5:9b", "messages": [{"role": "user", "content": "ciao"}], "stream": true}"#;
    let mut completion = format!("POST /api/chat/completions HTTP/1.1\r\nAuthorization: Bearer fixture\r\nContent-Type: application/json\r\nContent-Length: {}\r\n\r\n", body.len()).into_bytes();
    completion.extend_from_slice(body);
    let answer = String::from_utf8_lossy(&exchange_raw(&host, completion)).into_owned();
    assert!(answer.starts_with("HTTP/1.1 502") && answer.ends_with(detail), "{answer}");
}

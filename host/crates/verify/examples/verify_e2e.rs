//! Test tooling for `tests/rust_port/verify/e2e_diff.py`: one verification run of the Rust
//! runner and backend on the Rust task loop, as `earendel-host` builds them (TCP exchange with
//! `EARENDEL_CHAT_UPSTREAM`, the host's diagnostics and seams), with a given suite and an
//! admitting memory observation (the Python side patches `memory_admission` the same way).
//!
//!     verify_e2e <root> <suite.json>   →   {"code": .., "start": .., "report": ..} on stdout
//!
//! Refuses to run without `EARENDEL_TEST_ISOLATION=1` (the live Ollama, chat and task module
//! are then never contacted).

use earendel_host::resident_model::io;
use earendel_host::task_loop::app::{self, Extras};
use earendel_host::task_loop::state::{lock, Host, TcpExchanger};
use earendel_verify::native::LoopVerification;
use serde_json::json;
use std::path::PathBuf;

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 3 || std::env::var("EARENDEL_TEST_ISOLATION").as_deref() != Ok("1") {
        eprintln!("usage: EARENDEL_TEST_ISOLATION=1 verify_e2e <root> <suite.json>");
        std::process::exit(2);
    }
    let root = PathBuf::from(&args[1]);
    let suite = io::value_to_val(&serde_json::from_slice(&std::fs::read(&args[2]).expect("suite")).expect("suite json"));
    let scripts = app::scripts_dir();
    let service = LoopVerification::with(Some(root), Some(suite), Box::new(|| io::value_to_val(&json!({"allowed": true}))));
    let runner = service.runner.clone();
    let mut extras = Extras::native(&scripts);
    extras.verification = Box::new(service);
    let revision = earendel_host::task_loop::module_revision(&scripts).expect("sources");
    let host = Host::new(app::diagnostics(&scripts), app::services(&scripts, extras), Box::new(TcpExchanger), revision, scripts);
    host.services.verification.attach(&host);
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().expect("runtime");
    *lock(&host.runtime) = Some(runtime.handle().clone());
    let local = tokio::task::LocalSet::new();
    let (code, start) = local.block_on(&runtime, async {
        let auth = json!({"authorization": "Bearer test-token"}).as_object().cloned().unwrap();
        let service = &host.services.verification;
        let (code, start) = service.start(&host, &auth, "0f0e0d0c-0b0a-4908-8706-050403020100", &serde_json::Value::Null).await;
        if code == 202 && !service.wait_task(600.0).await {
            eprintln!("the run did not end");
        }
        (code, start)
    });
    let report = runner.report().map(|r| io::val_to_value(&r)).unwrap_or_default();
    println!("{}", json!({"code": code, "start": start, "report": report}));
}

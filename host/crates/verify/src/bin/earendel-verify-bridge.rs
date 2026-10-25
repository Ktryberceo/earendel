//! `earendel-verify-bridge`: `earendel-core-bridge` (host/crates/bridge/src/main.rs, copied) plus
//! `earendel_verify::bridge` for `portable_verification.*`. JSON lines on stdin and stdout. Test
//! tooling only, until the lead adds earendel-verify to the shared bridge: the shipped host
//! never starts it.
//!
//! Request `{"id": n, "fn": name, "params": {...}, "state": {...}}`; reply `{"id": n, "ok": value}`
//! or `{"id": n, "error": text}`. Each request with an id runs on its own thread, so a test can
//! read a running job's progress while another thread waits for `run()`. While a request runs,
//! Rust may ask Python to run a method of a handle-passed object: it writes
//! `{"id": n, "callback": {...}}` and waits for `{"id": n, "result": v}` or
//! `{"id": n, "raise": [type, message]}` (`earendel_core::rpc`). A request without an id is
//! answered in line, without an id, as before.

use serde_json::{json, Value};
use std::cell::Cell;
use std::collections::HashMap;
use std::io::{self, BufRead, Write};
use std::sync::mpsc::{channel, Sender};
use std::sync::{Arc, Mutex};

thread_local! {
    /// The id of the request this thread serves (callbacks are tagged with it).
    static CURRENT: Cell<Option<u64>> = const { Cell::new(None) };
}

type Waiters = Arc<Mutex<HashMap<u64, Sender<Value>>>>;

fn write_line(value: &Value) {
    let mut out = io::stdout().lock();
    let _ = writeln!(out, "{}", pycompat::json::dumps_utf8(value));
    let _ = out.flush();
}

/// This crate first (`portable_verification.*`), then the job modules, the host, earendel-core.
fn dispatch(name: &str, params: &Value, state: &Value) -> Result<Value, String> {
    if let Some((module, function)) = name.split_once('.') {
        if module == "portable_verification" {
            if let Some(result) = earendel_verify::bridge::call(function, params, state) {
                return result;
            }
        }
        if let Some(result) = earendel_job::bridge::call(module, function, params, state) {
            return result;
        }
        if let Some(result) = earendel_host::bridge::call(module, function, params, state) {
            return result;
        }
    }
    earendel_core::bridge::call(name, params, state)
}

fn answer(request: &Value) -> Value {
    let name = request["fn"].as_str().unwrap_or("").to_string();
    let params = request["params"].clone();
    let state = request["state"].clone();
    match std::panic::catch_unwind(|| dispatch(&name, &params, &state)) {
        Ok(Ok(value)) => json!({"ok": value}),
        Ok(Err(error)) => json!({"error": error}),
        Err(panic) => {
            let text = panic
                .downcast_ref::<String>()
                .cloned()
                .or_else(|| panic.downcast_ref::<&str>().map(|s| s.to_string()))
                .unwrap_or_default();
            json!({"error": format!("panic: {text}")})
        }
    }
}

fn with_id(mut reply: Value, id: Option<u64>) -> Value {
    if let (Some(id), Some(map)) = (id, reply.as_object_mut()) {
        map.insert("id".into(), json!(id));
    }
    reply
}

fn main() {
    std::panic::set_hook(Box::new(|_| {}));
    earendel_job::bridge::register();
    earendel_host::bridge::register();
    let waiters: Waiters = Arc::new(Mutex::new(HashMap::new()));
    // Replies to callbacks of requests without an id (the old in-line protocol) arrive here.
    let (inline_tx, inline_rx) = channel::<Value>();
    let inline_rx = Arc::new(Mutex::new(inline_rx));
    {
        let waiters = waiters.clone();
        let inline_rx = inline_rx.clone();
        earendel_core::rpc::set_transport(Box::new(move |request| {
            let id = CURRENT.with(Cell::get);
            // Register the reply channel before writing: a fast answer must find its waiter
            // (writing first lost replies and hung the request, 2026-10-25).
            let reply = match id {
                Some(id) => {
                    let (tx, rx) = channel();
                    waiters.lock().unwrap().insert(id, tx);
                    write_line(&with_id(request, Some(id)));
                    rx.recv().ok()
                }
                None => {
                    let inline = inline_rx.lock().unwrap();
                    write_line(&request);
                    inline.recv().ok()
                }
            };
            reply.unwrap_or_else(|| json!({"raise": ["EOFError", "the Python side closed during a callback"]}))
        }));
    }
    let stdin = io::stdin();
    let mut threads = Vec::new();
    for line in stdin.lock().lines() {
        let Ok(line) = line else { break };
        let message: Value = match serde_json::from_str(&line) {
            Ok(m) => m,
            Err(e) => {
                write_line(&json!({"error": format!("bad request: {e}")}));
                continue;
            }
        };
        let id = message.get("id").and_then(Value::as_u64);
        let is_callback_reply = message.get("result").is_some() || message.get("raise").is_some();
        if is_callback_reply {
            match id {
                Some(id) => {
                    if let Some(tx) = waiters.lock().unwrap().remove(&id) {
                        let _ = tx.send(message);
                    }
                }
                None => {
                    let _ = inline_tx.send(message);
                }
            }
            continue;
        }
        threads.push(
            std::thread::Builder::new()
                .stack_size(64 * 1024 * 1024)
                .spawn(move || {
                    CURRENT.with(|c| c.set(id));
                    write_line(&with_id(answer(&message), id));
                })
                .expect("request thread"),
        );
        threads.retain(|t| !t.is_finished());
    }
    for t in threads {
        let _ = t.join();
    }
}

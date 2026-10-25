//! `earendel-core-bridge`: one JSON request per line on stdin, one JSON reply per line on stdout.
//! Request `{"fn": name, "params": {...}, "state": {...}}`; reply `{"ok": value}` or `{"error": text}`.
//! While a call runs, Rust may ask Python to run a method of a handle-passed object: it writes
//! `{"callback": {...}}` and reads one line `{"result": v}` or `{"raise": [type, message]}`
//! (`earendel_core::rpc`). Test tooling only: the shipped host never starts it.

use std::io::{self, BufRead, Write};
use std::sync::Mutex;

static STDIN: Mutex<Option<io::BufReader<io::Stdin>>> = Mutex::new(None);

fn read_line() -> Option<String> {
    let mut guard = STDIN.lock().unwrap();
    let reader = guard.get_or_insert_with(|| io::BufReader::new(io::stdin()));
    let mut line = String::new();
    match reader.read_line(&mut line) {
        Ok(0) | Err(_) => None,
        Ok(_) => Some(line.trim_end_matches(['\n', '\r']).to_string()),
    }
}

fn write_line(value: &serde_json::Value) {
    let mut out = io::stdout().lock();
    let _ = writeln!(out, "{}", pycompat::json::dumps_utf8(value));
    let _ = out.flush();
}

/// Job modules first (earendel-job), then earendel-core.
fn dispatch(name: &str, params: &serde_json::Value, state: &serde_json::Value) -> Result<serde_json::Value, String> {
    if let Some((module, function)) = name.split_once('.') {
        if let Some(result) = earendel_job::bridge::call(module, function, params, state) {
            return result;
        }
    }
    earendel_core::bridge::call(name, params, state)
}

fn main() {
    std::panic::set_hook(Box::new(|_| {}));
    earendel_core::rpc::set_transport(Box::new(|request| {
        write_line(&request);
        match read_line().and_then(|line| serde_json::from_str(&line).ok()) {
            Some(reply) => reply,
            None => serde_json::json!({"raise": ["EOFError", "the Python side closed during a callback"]}),
        }
    }));
    while let Some(line) = read_line() {
        let reply = match serde_json::from_str::<serde_json::Value>(&line) {
            Ok(request) => {
                let name = request["fn"].as_str().unwrap_or("").to_string();
                let params = request["params"].clone();
                let state = request["state"].clone();
                match std::panic::catch_unwind(|| dispatch(&name, &params, &state)) {
                    Ok(Ok(value)) => serde_json::json!({"ok": value}),
                    Ok(Err(error)) => serde_json::json!({"error": error}),
                    Err(panic) => {
                        let text = panic
                            .downcast_ref::<String>()
                            .cloned()
                            .or_else(|| panic.downcast_ref::<&str>().map(|s| s.to_string()))
                            .unwrap_or_default();
                        serde_json::json!({"error": format!("panic: {text}")})
                    }
                }
            }
            Err(e) => serde_json::json!({"error": format!("bad request: {e}")}),
        };
        write_line(&reply);
    }
}

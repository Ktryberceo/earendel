//! `earendel-core-bridge`: one JSON request per line on stdin, one JSON reply per line on stdout.
//! Request `{"fn": name, "args": [...]}`; reply `{"ok": value}` or `{"error": text}`.
//! Test tooling only: the shipped host never starts it.

use std::io::{self, BufRead, Write};

fn main() {
    let stdin = io::stdin();
    let mut stdout = io::BufWriter::new(io::stdout().lock());
    for line in stdin.lock().lines() {
        let line = match line {
            Ok(l) => l,
            Err(_) => break,
        };
        let reply = match serde_json::from_str::<serde_json::Value>(&line) {
            Ok(request) => {
                let name = request["fn"].as_str().unwrap_or("");
                let args = request["args"].as_array().cloned().unwrap_or_default();
                match std::panic::catch_unwind(|| earendel_core::bridge::call(name, &args)) {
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
        let _ = writeln!(stdout, "{reply}");
        let _ = stdout.flush();
    }
}

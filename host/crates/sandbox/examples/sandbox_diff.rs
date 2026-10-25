//! Differential driver (test tooling only): JSON lines on stdin, one JSON answer per line.
//! Used by `tests/rust_port/sandbox/differential.py` to compare with the Python implementation.
//!
//! Requests: `{"op": "parts", "relative", "internal"}`, `{"op": "policy", "host", "private",
//! "options"}`, `{"op": "shell_policy", "host", "private", "programs", "test_ports"}`,
//! `{"op": "migration_policy", "host", "directory", "sql"}`, `{"op": "bytes", "root", "relative",
//! "internal", "limit"}`, `{"op": "atomic", "root", "relative", "payload_hex", "internal"}`,
//! `{"op": "local_addresses"}`. Answers: `{"ok": ...}` or `{"error": "<WorkspaceError code>"}`.
use std::io::{BufRead, Write};

use earendel_sandbox::fsops::{FsError, Root};
use earendel_sandbox::policy::{self, Host, Options, Tools, Writes};
use earendel_sandbox::ports::{local_addresses, LocalAddress};
use earendel_sandbox::{paths, WorkspaceError};
use serde_json::{json, Value};

fn text(value: &Value) -> String {
    value.as_str().unwrap_or_default().to_owned()
}

fn optional(value: &Value) -> Option<String> {
    value.as_str().map(str::to_owned)
}

fn host(value: &Value) -> Host {
    let tools = &value["tools"];
    Host {
        root: text(&value["root"]),
        tools: Tools {
            python: text(&tools["python"]),
            rustc: optional(&tools["rustc"]),
            cargo: optional(&tools["cargo"]),
            node: optional(&tools["node"]),
            sandbox_exec: optional(&tools["sandbox-exec"]),
            clang: optional(&tools["clang"]),
            ffmpeg: optional(&tools["ffmpeg"]),
            ffprobe: optional(&tools["ffprobe"]),
        },
        lease_ports: value["lease_ports"].as_array().map(|ports| ports.iter().filter_map(|p| p.as_u64()).map(|p| p as u16).collect()).unwrap_or_default(),
    }
}

fn ports(value: &Value) -> Vec<i64> {
    value.as_array().map(|ports| ports.iter().filter_map(Value::as_i64).collect()).unwrap_or_default()
}

fn options(value: &Value) -> Options {
    let flag = |name: &str| value[name].as_bool().unwrap_or(false);
    Options {
        loopback: flag("loopback"),
        gui: flag("gui"),
        compiler: flag("compiler"),
        children: flag("children"),
        writes: match value["writes"].as_str().unwrap_or("workspace") {
            "workspace" => Writes::Workspace,
            "private" => Writes::Private,
            _ => Writes::Build,
        },
        screen_capture: flag("screen_capture"),
        test_ports: ports(&value["test_ports"]),
    }
}

fn answer<T: Into<Value>>(result: Result<T, WorkspaceError>) -> Value {
    match result {
        Ok(value) => json!({"ok": value.into()}),
        Err(error) => json!({"error": error.code()}),
    }
}

fn fs_answer<T: Into<Value>>(result: Result<T, FsError>) -> Value {
    match result {
        Ok(value) => json!({"ok": value.into()}),
        Err(FsError::Workspace(error)) => json!({"error": error.code()}),
        Err(FsError::Os(errno)) => json!({"os_error": errno.raw_os_error()}),
        Err(FsError::UnsafeRoot) => json!({"error": "unsafe_root"}),
    }
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

fn unhex(text: &str) -> Vec<u8> {
    (0..text.len() / 2).map(|i| u8::from_str_radix(&text[2 * i..2 * i + 2], 16).unwrap_or(0)).collect()
}

fn handle(request: &Value) -> Value {
    match request["op"].as_str().unwrap_or_default() {
        "parts" => answer(
            paths::parts(request["relative"].as_str().unwrap_or_default(), request["internal"].as_bool().unwrap_or(false))
                .map(|pieces| Value::from(pieces.into_iter().map(Value::from).collect::<Vec<_>>())),
        ),
        "policy" => answer(policy::policy(&host(&request["host"]), &text(&request["private"]), &options(&request["options"]))),
        "shell_policy" => {
            let programs: Vec<String> = request["programs"].as_array().map(|p| p.iter().map(text).collect()).unwrap_or_default();
            answer(policy::shell_policy(&host(&request["host"]), &text(&request["private"]), &programs, &ports(&request["test_ports"])))
        }
        "migration_policy" => {
            answer(policy::migration_policy(&host(&request["host"]), &text(&request["directory"]), &text(&request["sql"])))
        }
        "bytes" => {
            let root = Root::from_resolved(text(&request["root"]).into());
            fs_answer(
                root.bytes(&text(&request["relative"]), request["internal"].as_bool().unwrap_or(false), request["limit"].as_u64().unwrap_or(131072) as usize)
                    .map(|payload| hex(&payload)),
            )
        }
        "atomic" => {
            let root = Root::from_resolved(text(&request["root"]).into());
            fs_answer(
                root.atomic(&text(&request["relative"]), &unhex(&text(&request["payload_hex"])), request["internal"].as_bool().unwrap_or(false), 0o600)
                    .map(|()| Value::Null),
            )
        }
        "local_addresses" => match local_addresses() {
            Ok(found) => json!({"ok": found.iter().map(|address| match address {
                LocalAddress::V4(ip) => json!([libc_af_inet(), ip.to_string(), 0]),
                LocalAddress::V6(ip, scope) => json!([libc_af_inet6(), ip.to_string(), scope]),
            }).collect::<Vec<_>>()}),
            Err(error) => json!({"os_error": error.raw_os_error()}),
        },
        other => json!({"error": format!("unknown op {other}")}),
    }
}

fn libc_af_inet() -> i32 {
    2
}

fn libc_af_inet6() -> i32 {
    30
}

fn main() {
    let stdin = std::io::stdin();
    let mut stdout = std::io::stdout().lock();
    for line in stdin.lock().lines() {
        let line = line.expect("stdin");
        let request: Value = serde_json::from_str(&line).expect("one JSON request per line");
        writeln!(stdout, "{}", handle(&request)).expect("stdout");
        stdout.flush().expect("stdout");
    }
}

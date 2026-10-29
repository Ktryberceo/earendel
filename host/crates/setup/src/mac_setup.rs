//! The logic of `scripts/mac-setup.sh`'s inline `python3` programs, as subcommands
//! (`docs/rust-migration/S4-setup-plan.md` lists each heredoc and its replacement line;
//! `mac-setup.sh` itself is unchanged here).

use crate::py;
use crate::pyjson;
use crate::spawn::{self, Stdio};
use earendel_data::pyjson::{py_eq, Val};
use earendel_host::resident_model::io::PyExc;
use sha2::Digest;
use std::ffi::OsString;
use std::io::Read;
use std::path::{Path, PathBuf};

/// The files whose bytes make the task module's revision (`ensure_task_loop`, `:112`), in order.
pub const REVISION_FILES: [&str; 39] = [
    "heavy_model.py",
    "task_loop.py",
    "literal_input.py",
    "reasoning.py",
    "calculator.py",
    "resident_model.py",
    "file_contract.py",
    "frontend_prototype.py",
    "rea_intent.py",
    "rea_contract.py",
    "rea_adapter.py",
    "rea_job.py",
    "developer_intent.py",
    "developer_brief.py",
    "chat_agent.py",
    "chat_commands.py",
    "developer_data.py",
    "developer_workspace.py",
    "developer_jobs.py",
    "developer_context.py",
    "developer_python_diagnostics.py",
    "developer_review.py",
    "developer_review_v2.py",
    "developer_tools.py",
    "developer_settings.py",
    "developer_runtime.py",
    "developer_projects.py",
    "developer_preview.py",
    "developer_sessions.py",
    "developer_api.py",
    "developer-support/earendel_macos.rs",
    "write_file_tool.py",
    "context_budget.py",
    "pin-chat-models.py",
    "runtime_diagnostics.py",
    "chat_context.py",
    "portable_verification.py",
    "verification-fixtures/quick-v1.json",
    "verification-fixtures/extended-v1.json",
];

type PyResult<T> = Result<T, PyExc>;

fn stdin_bytes() -> PyResult<Vec<u8>> {
    let mut data = Vec::new();
    std::io::stdin().read_to_end(&mut data).map_err(|e| PyExc::from_io(&e, None))?;
    Ok(data)
}

/// `sys.stdin.read()` (UTF-8, strict, universal newlines).
fn stdin_text() -> PyResult<String> {
    let data = stdin_bytes()?;
    let text = std::str::from_utf8(&data).map_err(|e| pyjson::unicode_error("utf-8", &data, e.valid_up_to(), e.error_len(), 0))?;
    Ok(earendel_host::resident_model::io::universal_newlines(text))
}

/// `stack_ready` (`:93-98`): exit 0 when the task module's status JSON on stdin is a dict whose
/// `upstream` is exactly `true`.
pub fn stack_ready(text: &str) -> i32 {
    match pyjson::loads_str(text) {
        Ok(data @ Val::Dict(_)) => i32::from(!matches!(data.get("upstream"), Some(Val::Bool(true)))),
        Ok(_) => 1,
        Err(e) if e.kind() == "JSONDecodeError" => 1,
        Err(e) => py::exit_with(&e),
    }
}

/// `ensure_task_loop` revision (`:112`): sha256 of the listed files beside `script`.
pub fn revision(script: &Path) -> PyResult<String> {
    let parent = script.parent().map(Path::to_path_buf).unwrap_or_default();
    let mut digest = sha2::Sha256::new();
    let mut all = Vec::new();
    for name in REVISION_FILES {
        let path = parent.join(name);
        all.push(std::fs::read(&path).map_err(|e| PyExc::from_io(&e, Some(&path)))?);
    }
    for bytes in all {
        digest.update(&bytes);
    }
    Ok(digest.finalize().iter().map(|b| format!("{b:02x}")).collect())
}

/// `:114-117`: exit 0 when the live status JSON on stdin has `revision == expected`.
pub fn revision_matches(text: &str, expected: &str) -> i32 {
    match pyjson::loads_str(text) {
        Ok(value @ Val::Dict(_)) => i32::from(!value.get("revision").is_some_and(|r| py_eq(r, &Val::Str(expected.into())))),
        Ok(other) => py::exit_with(&PyExc::new("AttributeError", format!("'{}' object has no attribute 'get'", earendel_host::resident_model::io::val_type(&other)))),
        Err(e) if e.is("ValueError") || e.kind() == "JSONDecodeError" || e.kind() == "UnicodeDecodeError" => 1,
        Err(e) => py::exit_with(&e),
    }
}

/// `sys.executable` of the heredoc: the `python3` the shell would run (`PATH`).
fn interpreter() -> PyResult<PathBuf> {
    spawn::which("python3").ok_or_else(|| PyExc::os(i64::from(libc::ENOENT), Some(Path::new("python3"))))
}

fn open_append(path: &Path) -> PyResult<std::fs::File> {
    std::fs::OpenOptions::new().create(true).append(true).open(path).map_err(|e| PyExc::from_io(&e, Some(path)))
}

/// PYLAUNCH (`:131-139`): start `python3 <script>` detached, output appended to
/// `<support>/task-loop.log`, `EARENDEL_CHAT_UPSTREAM` set; write `<support>/task-loop.pid`.
pub fn launch_task_loop(script: &Path, support: &Path, python: &Path) -> PyResult<i32> {
    let mut env: Vec<(OsString, OsString)> = std::env::vars_os().filter(|(k, _)| k != "EARENDEL_CHAT_UPSTREAM").collect();
    env.push(("EARENDEL_CHAT_UPSTREAM".into(), "http://127.0.0.1:47322".into()));
    let log = open_append(&support.join("task-loop.log"))?;
    let fd = std::os::fd::AsRawFd::as_raw_fd(&log);
    let pid = spawn::spawn(&[python.into(), script.into()], Some(&env), [Stdio::Null, Stdio::Fd(fd), Stdio::Fd(fd)], true)?;
    drop(log);
    let pidfile = support.join("task-loop.pid");
    std::fs::write(&pidfile, format!("{pid}\n")).map_err(|e| PyExc::from_io(&e, Some(&pidfile)))?;
    Ok(pid)
}

/// PYRESIDENT (`:168-173`): start `python3 <script> hold` detached, output appended to `log`.
pub fn spawn_resident(script: &Path, log: &Path, python: &Path) -> PyResult<i32> {
    let out = open_append(log)?;
    let fd = std::os::fd::AsRawFd::as_raw_fd(&out);
    spawn::spawn(&[python.into(), script.into(), "hold".into()], None, [Stdio::Null, Stdio::Fd(fd), Stdio::Fd(fd)], true)
}

/// PYMONITOR (`:355-362`), the selection: pids of Python resident monitors in `ps -axo
/// pid=,command=` output.
pub fn monitors(ps: &str) -> PyResult<Vec<i32>> {
    let mut pids = Vec::new();
    for line in splitlines(ps) {
        let stripped = pycompat::text::strip(line);
        let (pid, command) = match stripped.split_once(' ') {
            Some((p, c)) => (p, c),
            None => (stripped, ""),
        };
        if pycompat::text::rstrip(command).ends_with("/resident_model.py hold") && pycompat::text::lower(command).contains("python") {
            let n = earendel_host::resident_model::io::py_int(pid)
                .and_then(|v| i32::try_from(v).ok())
                .ok_or_else(|| PyExc::new("ValueError", format!("invalid literal for int() with base 10: {}", py::repr_str(pid))))?;
            pids.push(n);
        }
    }
    Ok(pids)
}

/// `str.splitlines()`
fn splitlines(text: &str) -> Vec<&str> {
    let mut out = Vec::new();
    let mut start = 0;
    let chars: Vec<(usize, char)> = text.char_indices().collect();
    let mut i = 0;
    while i < chars.len() {
        let (at, c) = chars[i];
        if matches!(c, '\n' | '\r' | '\u{b}' | '\u{c}' | '\u{1c}' | '\u{1d}' | '\u{1e}' | '\u{85}' | '\u{2028}' | '\u{2029}') {
            out.push(&text[start..at]);
            let mut next = at + c.len_utf8();
            if c == '\r' && chars.get(i + 1).map(|p| p.1) == Some('\n') {
                next += 1;
                i += 1;
            }
            start = next;
        }
        i += 1;
    }
    if start < text.len() {
        out.push(&text[start..]);
    }
    out
}

/// PYMONITOR: retire the old timer before warming (older releases could reload a model while the
/// user was chatting). Match only Python resident monitors.
pub fn retire_monitors() -> PyResult<()> {
    let out = earendel_host::resident_model::io::native_check_output(&["ps", "-axo", "pid=,command="], None)?;
    let text = String::from_utf8(out).map_err(|e| PyExc::new("UnicodeDecodeError", e.to_string()))?;
    for pid in monitors(&earendel_host::resident_model::io::universal_newlines(&text))? {
        // SAFETY: plain kill(2); ESRCH is ProcessLookupError, ignored as the heredoc does.
        if unsafe { libc::kill(pid, libc::SIGTERM) } != 0 {
            let e = std::io::Error::last_os_error();
            if e.raw_os_error() != Some(libc::ESRCH) {
                return Err(PyExc::from_io(&e, None));
            }
        }
    }
    Ok(())
}

/// `earendel-setup mac-setup <step> …`
pub fn cli(args: &[String]) -> i32 {
    let arg = |i: usize| args.get(i).cloned().ok_or_else(|| PyExc::new("IndexError", "list index out of range"));
    let outcome = (|| -> PyResult<i32> {
        match arg(0)?.as_str() {
            "stack-ready" => {
                let text = match stdin_text() {
                    Ok(t) => t,
                    Err(e) => return Ok(py::exit_with(&e)),
                };
                Ok(stack_ready(&text))
            }
            "revision" => {
                println!("{}", revision(Path::new(&arg(1)?))?);
                Ok(0)
            }
            "revision-matches" => {
                let text = stdin_text();
                let expected = arg(1)?;
                match text {
                    Ok(t) => Ok(revision_matches(&t, &expected)),
                    Err(_) => Ok(1),
                }
            }
            "launch-task-loop" => {
                launch_task_loop(Path::new(&arg(1)?), Path::new(&arg(2)?), &interpreter()?)?;
                Ok(0)
            }
            "spawn-resident" => {
                spawn_resident(Path::new(&arg(1)?), Path::new(&arg(2)?), &interpreter()?)?;
                Ok(0)
            }
            "retire-monitors" => {
                retire_monitors()?;
                Ok(0)
            }
            "python-ok" => {
                // `:60`: the toolchain Python for Arc's programs is present and at least 3.10.
                let python = interpreter()?;
                let ok = std::process::Command::new(python)
                    .args(["-B", "-c", "import asyncio, ssl; import sys; assert sys.version_info >= (3, 10)"])
                    .stdout(std::process::Stdio::null())
                    .stderr(std::process::Stdio::null())
                    .status()
                    .map(|s| s.success())
                    .unwrap_or(false);
                Ok(i32::from(!ok))
            }
            other => Err(PyExc::new("ValueError", format!("unknown mac-setup step: {other}"))),
        }
    })();
    match outcome {
        Ok(code) => code,
        Err(e) => py::exit_with(&e),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stack_ready_needs_upstream_true_exactly() {
        assert_eq!(stack_ready("{\"upstream\": true}"), 0);
        assert_eq!(stack_ready("{\"upstream\": 1}"), 1);
        assert_eq!(stack_ready("[]"), 1);
        assert_eq!(stack_ready("nope"), 1);
    }

    #[test]
    fn only_python_resident_monitors_are_selected() {
        let ps = "  101 /usr/bin/python3 /x/resident_model.py hold\n  102 /bin/sh -c resident_model.py hold\n  103 /opt/Python /a/resident_model.py hold  \n  104 vim /a/resident_model.py\n";
        assert_eq!(monitors(ps).unwrap(), vec![101, 103]);
    }
}

//! Port of `scripts/developer_agents.py`: opt-in external coding agents (Codex, OpenCode,
//! Goose) as developer-job actors.
//!
//! Prototype; not the default path. The external agent works in its own scratch
//! directory under an outer sandbox-exec profile: network only to the local Ollama
//! port, writes only to that directory and a private agent home, and no reads of
//! the user's home except toolchains. Only text sources are imported into the
//! Earendel workspace through the guarded writer; the inherited mandatory checks,
//! static review, packaging and export certify the result.
//!
//! Layout: [`sandbox_profile`] and [`agent_command`] (byte-identical policy, argv and
//! environment), [`proxy::ModelProxy`] (the filtering loopback proxy to Ollama), and
//! [`ExternalAgent`], the job, whose inherited steps (`prepare_support`, `phase`, `finish`, the
//! workspace, ...) come from an [`AgentHost`]: in the bridge, the Rust tool-loop job object
//! behind the Python proxy (`bridge.rs`). Every process starts through `earendel_sandbox`'s
//! spawn ([`earendel_sandbox::ffi::spawn`], [`earendel_sandbox::host::run`]).
//!
//! Paths are bytes, as Python's `os.fsencode` sees them; a Python `str` with surrogate escapes
//! maps to and from them ([`fs`]).

use crate::jobs_host::{JobError, JR};
use crate::jobs_py as py;
use earendel_core::developer_context::pyobj;
use pycompat::json::Dumps;
use serde_json::{json, Map, Value};
use std::ffi::{CString, OsStr, OsString};
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{Duration, Instant};

pub mod bridge;
pub mod fs;
pub mod proxy;
#[cfg(test)]
mod tests;

pub use proxy::ModelProxy;

pub const MAX_PASSES: i64 = 3;
pub const CHECK_RESERVE_S: f64 = 300.0;
pub const IMPORT_SKIP_DIRS: &[&str] =
    &[".git", ".codex", ".opencode", ".goose", ".config", "build", "target", "__pycache__", "node_modules", ".earendel", ".earendel-tmp"];
pub const OUTPUT_TAIL_BYTES: usize = 16384;

pub const AGENT_TASK: &str = "<request>
{request}
</request>

<host_contract>
You are working in an offline project directory on the user's Mac. There is no
network and no package installation; use only what is installed.
{runtime_rules}
When you finish, the host copies the text source files from this directory,
rebuilds and retests them itself with exactly the commands above, and an
independent reviewer compares the source with the request. Build outputs and
hidden directories are not copied.
</host_contract>
{support}
<quality>
- Implement the whole request. Every capability, algorithm or technique the
  request names must be implemented for real and must drive the program's actual
  output. A placeholder, a simpler computation under the requested name, or code
  whose result is ignored does not meet the request.
- Write a general solution, not one shaped around the tests. Tests verify the
  behavior you implemented by asserting observable state or output of the real
  application code; they do not define it.
- Do not delete or weaken a failing test to make it pass. If a test is wrong, fix
  it and say why.
- Keep the solution as simple as the request allows.
</quality>

<finishing>
Work in small steps: write the code, run the build and test commands, read the
real errors, fix them, and repeat until everything passes. Then stop and give a
short summary of how the code meets each part of the request.
</finishing>";

/// `RUST_RULES` with its `{{`/`}}` escapes already applied; `{support_note}` is the one field.
pub const RUST_RULES: &str = "Runtime: Rust, compiled directly by rustc (no Cargo.toml, no external crates,
no build.rs). The whole application is main.rs{support_note}. Unit tests go in
main.rs under #[cfg(test)] mod tests { use super::*; ... }.
Build: mkdir -p build && rustc --edition=2021 main.rs -o build/app
Tests: mkdir -p build && rustc --edition=2021 --test main.rs -o build/tests && ./build/tests
Both must succeed with at least one test. For a graphical app, drawing happens only
in render inside the native window; tests call the real logic (tick, key, pure
functions), never render, and must not start the screen sampler. Do not run
build/app: it opens a window.";

pub const PYTHON_RULES: &str = "Runtime: Python 3, standard library only. Tests are unittest files in tests/.
Check: python3 -I -B -c \"import compileall,sys; sys.exit(not compileall.compile_dir('.', quiet=1))\"
Tests: python3 -B -m unittest discover -s tests -v   (run from the project directory)
Both must succeed with at least one test.";

pub const NODE_RULES: &str = "Runtime: Node.js, plain JavaScript, no npm packages. Tests use node:test in
*.test.js or *.test.mjs files.
Check: node --check <each .js/.mjs file>
Tests: node --test --test-isolation=none <the test files>
Both must succeed with at least one test.";

/// Model traffic only: inference and the read-only metadata agents need to start.
/// Pull, push, create, copy, delete and blob uploads are refused.
pub const PROXY_ROUTES: &[(&str, &str)] = &[
    ("GET", "/api/version"),
    ("GET", "/api/tags"),
    ("GET", "/api/ps"),
    ("GET", "/v1/models"),
    ("POST", "/api/show"),
    ("POST", "/api/chat"),
    ("POST", "/v1/chat/completions"),
    ("POST", "/v1/responses"),
];
pub const PROXY_BODY_BYTES: i128 = 8 * 1024 * 1024;
/// The agents' context must fit the server's OLLAMA_CONTEXT_LENGTH. Goose sent
/// 83k-token prompts to a 32k server and the MLX runner panicked (developer-review-v2.md).
/// Each agent is told the limit so it compacts first; the proxy refuses inference bodies
/// beyond about 4 bytes per token, a coarse bound that still stops such prompts.
pub const AGENT_CONTEXT_TOKENS: i64 = 32768;
pub const PROXY_PROMPT_BYTES: i128 = AGENT_CONTEXT_TOKENS as i128 * 4;

// ---------------------------------------------------------------------------------------------
// Policy, argv and environment

/// `json.dumps(str(Path(path).resolve()))`
fn quote(path: &[u8]) -> JR<String> {
    let resolved = fs::resolve(path)?;
    py::dumps(&fs::value(&resolved), &Dumps::new())
}

fn join(base: &[u8], tail: &str) -> Vec<u8> {
    fs::pure(&[base, b"/", tail.as_bytes()].concat())
}

/// SBPL for the agent process and every command it runs. Later rules win.
///
/// Network: only the filtering model proxy. No unix sockets (e.g. a Docker
/// socket), no LaunchServices/AppleEvents/pasteboard, so nothing can be handed
/// to an unsandboxed process. Writes: the scratch directory and agent home only.
/// Reads: no file contents or listings under the user's home, /Volumes or other
/// temp directories except the scratch directory, agent home, toolchains and the
/// agent binary; stat metadata stays readable for path resolution.
pub fn sandbox_profile(workdir: &[u8], agent_home: &[u8], readable: &[Vec<u8>], model_port: &str) -> JR<String> {
    let home = fs::home();
    let mut reads: Vec<Vec<u8>> = vec![workdir.to_vec(), agent_home.to_vec(), join(&home, ".cargo/bin"), join(&home, ".rustup/toolchains")];
    reads.extend(readable.iter().cloned());
    let allowed_reads = reads.iter().map(|p| Ok(format!("(subpath {})", quote(p)?))).collect::<JR<Vec<String>>>()?.join(" ");
    let (w, a, h) = (quote(workdir)?, quote(agent_home)?, quote(&home)?);
    let (settings, rustup, cargo) = (quote(&join(&home, ".rustup/settings.toml"))?, quote(&join(&home, ".rustup"))?, quote(&join(&home, ".cargo"))?);
    Ok(format!(
        "(version 1)
(allow default)
(deny network-outbound)
(allow network-outbound (remote ip \"localhost:{model_port}\"))
(deny appleevent-send)
(deny mach-lookup (global-name \"com.apple.coreservices.launchservicesd\")
       (global-name-prefix \"com.apple.lsd.\") (global-name \"com.apple.pasteboard.1\"))
(deny process-exec (literal \"/usr/bin/open\") (literal \"/usr/bin/osascript\")
       (literal \"/usr/bin/pbcopy\") (literal \"/usr/bin/pbpaste\"))
(deny file-write*)
(allow file-write* (subpath {w}) (subpath {a})
       (literal \"/dev/null\") (literal \"/dev/tty\") (literal \"/dev/dtracehelper\") (regex #\"^/dev/fd/\"))
(deny file-read* (subpath {h}) (subpath \"/Volumes\") (subpath \"/private/var/folders\"))
(allow file-read* {allowed_reads} (literal {settings})
       (literal {rustup}) (literal {cargo}))
(allow file-read-metadata)
"
    ))
}

/// argv and environment of one agent pass (bytes, as the child receives them).
pub type Command = (Vec<Vec<u8>>, Vec<(Vec<u8>, Vec<u8>)>);

fn b(text: &str) -> Vec<u8> {
    text.as_bytes().to_vec()
}

/// `path.mkdir(parents=True, exist_ok=True)` (default mode).
pub fn mkdirs(path: &[u8]) -> JR<()> {
    std::fs::create_dir_all(OsStr::from_bytes(path)).map_err(|e| fs::os_error(&e, Some(path)))?;
    if !Path::new(OsStr::from_bytes(path)).is_dir() {
        return Err(fs::os_error(&std::io::Error::from_raw_os_error(libc::EEXIST), Some(path)));
    }
    Ok(())
}

/// argv and environment for one headless agent pass; no shell interpolation.
///
/// `model_port` is `str(model_port)` as Python formats it into the URLs.
pub fn agent_command(name: &str, binary: &[u8], model: &Value, prompt: &[u8], workdir: &[u8], agent_home: &[u8], model_port: &str) -> JR<Command> {
    let agent_home = fs::pure(agent_home);
    let home = fs::home();
    let path_var = [fs::parent(&fs::pure(binary)), join(&home, ".cargo/bin"), b("/usr/local/bin"), b("/opt/homebrew/bin"), b("/usr/bin"), b("/bin"), b("/usr/sbin"), b("/sbin")].join(&b':');
    let mut env: Vec<(Vec<u8>, Vec<u8>)> = vec![
        (b("HOME"), agent_home.clone()),
        (b("TMPDIR"), [join(&agent_home, "tmp"), b("/")].concat()),
        (b("LANG"), b("en_US.UTF-8")),
        (b("PATH"), path_var),
        (b("NO_COLOR"), b("1")),
        (b("RUSTUP_HOME"), join(&home, ".rustup")),
        (b("CARGO_HOME"), join(&home, ".cargo")),
    ];
    let model_bytes = fs::bytes(model)?;
    let set = |env: &mut Vec<(Vec<u8>, Vec<u8>)>, key: &str, value: Vec<u8>| match env.iter().position(|(k, _)| k == key.as_bytes()) {
        Some(at) => env[at].1 = value,
        None => env.push((b(key), value)),
    };
    let argv = match name {
        "codex" => {
            mkdirs(&join(&agent_home, "codex"))?; // Codex refuses a missing CODEX_HOME
            set(&mut env, "CODEX_HOME", join(&agent_home, "codex"));
            set(&mut env, "CODEX_OSS_PORT", b(model_port));
            set(&mut env, "CODEX_OSS_BASE_URL", b(&format!("http://127.0.0.1:{model_port}/v1")));
            vec![
                binary.to_vec(),
                b("exec"),
                b("--oss"),
                b("--local-provider"),
                b("ollama"),
                b("-m"),
                model_bytes,
                b("-c"),
                b(&format!("model_context_window={AGENT_CONTEXT_TOKENS}")),
                b("--dangerously-bypass-approvals-and-sandbox"),
                b("--skip-git-repo-check"),
                b("--json"),
                b("-C"),
                workdir.to_vec(),
                prompt.to_vec(),
            ]
        }
        "opencode" => {
            let config = join(&agent_home, "opencode.json");
            let mut models = Map::new();
            // One Ollama slot serves requests in turn; a whole-file write on
            // Medium takes 8-11 min, beyond OpenCode's 5 min default.
            let entry = json!({"name": model, "limit": {"context": AGENT_CONTEXT_TOKENS, "output": 8192}});
            let models_value = match model.as_str() {
                Some(key) => {
                    models.insert(key.to_string(), entry);
                    Value::Object(models)
                }
                None => json!({pyobj::PY: "dict", "items": [[model, entry]]}),
            };
            let document = json!({
                "$schema": "https://opencode.ai/config.json", "autoupdate": false, "share": "disabled",
                "permission": {"edit": "allow", "bash": "allow", "webfetch": "deny"},
                "provider": {"ollama": {"npm": "@ai-sdk/openai-compatible", "name": "Ollama",
                    "options": {"baseURL": format!("http://127.0.0.1:{model_port}/v1"), "timeout": false,
                                "headerTimeout": 1800000, "chunkTimeout": 1800000},
                    "models": models_value}}});
            let text = py::dumps(&document, &Dumps::new())?;
            std::fs::write(OsStr::from_bytes(&config), text.as_bytes()).map_err(|e| fs::os_error(&e, Some(&config)))?;
            set(&mut env, "OPENCODE_CONFIG", config);
            set(&mut env, "OPENCODE_DISABLE_AUTOUPDATE", b("1"));
            set(&mut env, "OPENCODE_DISABLE_MODELS_FETCH", b("1"));
            set(&mut env, "OPENCODE_DISABLE_LSP_DOWNLOAD", b("1"));
            vec![
                binary.to_vec(),
                b("run"),
                b("--model"),
                [b("ollama/"), model_bytes].concat(),
                b("--format"),
                b("json"),
                b("--auto"),
                b("--dir"),
                workdir.to_vec(),
                prompt.to_vec(),
            ]
        }
        "goose" => {
            set(&mut env, "GOOSE_PROVIDER", b("ollama"));
            set(&mut env, "GOOSE_MODEL", model_bytes.clone());
            set(&mut env, "OLLAMA_HOST", b(&format!("http://127.0.0.1:{model_port}")));
            set(&mut env, "GOOSE_MODE", b("auto"));
            set(&mut env, "GOOSE_DISABLE_KEYRING", b("1"));
            set(&mut env, "GOOSE_TELEMETRY_ENABLED", b("false"));
            set(&mut env, "GOOSE_CONTEXT_LIMIT", b(&AGENT_CONTEXT_TOKENS.to_string()));
            vec![
                binary.to_vec(),
                b("run"),
                b("--no-session"),
                b("--with-builtin"),
                b("developer"),
                b("--provider"),
                b("ollama"),
                b("--model"),
                model_bytes,
                b("--output-format"),
                b("json"),
                b("-t"),
                prompt.to_vec(),
            ]
        }
        _ => return Err(JobError::value("unknown_agent")),
    };
    Ok((argv, env))
}

/// PIDs that still hold the scratch directory open (cwd or files), excluding this process.
pub fn remaining_processes(workdir: &[u8]) -> Vec<i32> {
    let argv = ["/usr/sbin/lsof".to_string(), "-t".into(), "+D".into(), String::from_utf8_lossy(workdir).into_owned()];
    let argv: Vec<&str> = argv.iter().map(String::as_str).collect();
    let Ok(output) = earendel_sandbox::host::run(&argv, None, Duration::from_secs(60)) else { return Vec::new() };
    let own = std::process::id() as i64;
    let text = String::from_utf8_lossy(&output.stdout).into_owned();
    pycompat::text::split_ws(&text)
        .into_iter()
        .filter(|pid| !pid.is_empty() && pid.bytes().all(|c| c.is_ascii_digit()))
        .filter_map(|pid| pid.parse::<i64>().ok())
        .filter(|pid| *pid != own)
        .map(|pid| pid as i32)
        .collect()
}

// ---------------------------------------------------------------------------------------------
// The job

/// What `ExternalAgentJob` inherits from `ToolLoopJob` and receives as collaborators.
pub trait AgentHost {
    fn prepare_support(&self) -> JR<()>;
    /// `self.support` (`None` or `{'path', 'api', ...}`).
    fn support(&self) -> JR<Value>;
    fn contract(&self) -> JR<Value>;
    fn model(&self) -> JR<Value>;
    /// `self.progress_event(phase, round=round)`
    fn progress_event(&self, phase: &str, round: i64) -> JR<()>;
    /// `await self.phase(text)`
    fn phase(&self, text: &str) -> JR<()>;
    fn remaining(&self) -> JR<f64>;
    /// `await self.finish(summary, turn)` → `(result, final)`.
    fn finish(&self, summary: &str, turn: i64) -> JR<(Value, Value)>;
    /// `self.history.append(row)`
    fn history_append(&self, row: Value) -> JR<()>;
    fn history(&self) -> JR<Value>;
    /// `self.review_status`, `self.review_report`, `self.finish_attempts`.
    fn attr(&self, name: &str) -> JR<Value>;
    /// `self.cancel.set()`
    fn cancel_set(&self);
    /// The caller was cancelled (Python's `CancelledError` at the next await).
    fn cancelled(&self) -> bool;
    fn list_files(&self) -> JR<Value>;
    fn read_file(&self, path: &Value) -> JR<Value>;
    /// `apply_plan_changes(self.workspace, plan, self.support)`
    fn apply_plan_changes(&self, plan: Value, support: Value) -> JR<()>;
    /// A replacement of the module's `agent_command` (the tests' fake agents), else `None`.
    #[allow(clippy::too_many_arguments)]
    fn agent_command(&self, name: &str, binary: &[u8], model: &Value, prompt: &[u8], workdir: &[u8], agent_home: &[u8], port: u16) -> Option<JR<Command>>;
}

/// `ExternalAgentJob`'s own state.
#[derive(Debug, Clone)]
pub struct ExternalAgent {
    pub agent: String,
    /// `str(Path(binary).resolve())`
    pub binary: Vec<u8>,
    /// Absolute: the agent subprocess runs with the scratch directory as its cwd.
    pub workdir: Vec<u8>,
    pub agent_home: Vec<u8>,
    pub log_dir: Option<Vec<u8>>,
    pub readable: Vec<Vec<u8>>,
    pub max_passes: i64,
    pub thinking: bool,
}

pub struct ExternalAgentJob {
    pub config: ExternalAgent,
    pub passes: Mutex<Vec<Value>>,
}

fn s(text: &str) -> Value {
    Value::String(text.into())
}

/// `round(x, 1)`
fn round1(x: f64) -> f64 {
    format!("{x:.1}").parse().unwrap_or(x)
}

/// `str(value)` of a contract field formatted into the task.
fn str_of(value: &Value) -> String {
    pyobj::lossy(&pyobj::str_units(value))
}

fn private_file(path: &[u8]) -> JR<std::fs::File> {
    use std::os::unix::fs::OpenOptionsExt;
    std::fs::OpenOptions::new()
        .write(true)
        .create(true)
        .truncate(true)
        .mode(0o600)
        .custom_flags(libc::O_NOFOLLOW)
        .open(OsStr::from_bytes(path))
        .map_err(|e| fs::os_error(&e, Some(path)))
}

fn c(bytes: &[u8]) -> JR<CString> {
    CString::new(bytes.to_vec()).map_err(|_| JobError::value("embedded null byte"))
}

/// `os.killpg` / `os.kill` with Python's error rule: a vanished process is ignored.
fn kill(pid: i32, group: bool, ignore_permission: bool) -> JR<()> {
    // SAFETY: kill/killpg with a pid and a signal number.
    let code = unsafe { if group { libc::killpg(pid, libc::SIGKILL) } else { libc::kill(pid, libc::SIGKILL) } };
    if code != 0 {
        let error = std::io::Error::last_os_error();
        match error.raw_os_error() {
            Some(libc::ESRCH) => {}
            Some(libc::EPERM) if ignore_permission => {}
            _ => return Err(fs::os_error(&error, None)),
        }
    }
    Ok(())
}

/// `process.wait()` until `deadline`: the return code, or `None` when still running.
fn wait(pid: i32, deadline: Instant, cancelled: &dyn Fn() -> bool) -> (Option<i32>, bool) {
    loop {
        let mut status = 0;
        // SAFETY: waitpid on our own child with WNOHANG.
        let done = unsafe { libc::waitpid(pid, &mut status, libc::WNOHANG) };
        if done == pid {
            let code = if libc::WIFEXITED(status) { libc::WEXITSTATUS(status) } else { -libc::WTERMSIG(status) };
            return (Some(code), false);
        }
        if done < 0 && std::io::Error::last_os_error().raw_os_error() != Some(libc::EINTR) {
            return (None, false);
        }
        if cancelled() {
            return (None, true);
        }
        if Instant::now() >= deadline {
            return (None, false);
        }
        std::thread::sleep(Duration::from_millis(20));
    }
}

impl ExternalAgentJob {
    pub fn new(config: ExternalAgent) -> ExternalAgentJob {
        ExternalAgentJob { config, passes: Mutex::new(Vec::new()) }
    }

    pub fn passes(&self) -> Vec<Value> {
        self.passes.lock().unwrap_or_else(|e| e.into_inner()).clone()
    }

    pub fn task(&self, h: &dyn AgentHost) -> JR<String> {
        let support_value = h.support()?;
        let (mut support, mut note) = (String::new(), String::new());
        if py::truthy(&support_value) {
            let path = str_of(py::get(&support_value, "path"));
            let api = str_of(py::get(&support_value, "api"));
            note = format!(" plus the prepared read-only module {path} (mod earendel_macos;)");
            support = format!(
                "\n<host_support path=\"{path}\" read_only=\"true\">\nDo not modify this file; the host restores it.\n{api}\n</host_support>\n\
                 <api_example id=\"{}\">\nAPI documentation only: adapt it to the request and write the application's own tests.\n{}\n</api_example>\n",
                crate::developer_jobs::MACOS_API_EXAMPLE_ID,
                crate::developer_jobs::MACOS_API_EXAMPLE
            );
        }
        let contract = h.contract()?;
        let runtime = py::get(&contract, "runtime");
        if !py::has(&contract, "runtime") {
            return Err(JobError::raise("KeyError", "'runtime'"));
        }
        let rules = match runtime.as_str() {
            Some("rust") => RUST_RULES.replace("{support_note}", &note),
            Some("python") => PYTHON_RULES.to_string(),
            Some("node") => NODE_RULES.to_string(),
            _ => return Err(JobError::raise("KeyError", pyobj::repr(runtime))),
        };
        if !py::has(&contract, "request") {
            return Err(JobError::raise("KeyError", "'request'"));
        }
        let request = str_of(py::get(&contract, "request"));
        // str.format substitutes each field once, never re-scanning substituted text.
        let mut out = String::new();
        let mut rest = AGENT_TASK;
        while let Some(at) = rest.find('{') {
            out.push_str(&rest[..at]);
            let end = rest[at..].find('}').map(|e| at + e).unwrap_or(rest.len() - 1);
            match &rest[at + 1..end] {
                "request" => out.push_str(&request),
                "runtime_rules" => out.push_str(&rules),
                "support" => out.push_str(&support),
                other => out.push_str(&format!("{{{other}}}")),
            }
            rest = &rest[end + 1..];
        }
        out.push_str(rest);
        Ok(out)
    }

    pub fn seed_workdir(&self, h: &dyn AgentHost) -> JR<()> {
        mkdirs(&self.config.workdir)?;
        mkdirs(&join(&self.config.agent_home, "tmp"))?;
        let rows = h.list_files()?;
        for row in py::list(&rows) {
            let path = py::get(row, "path");
            let relative = fs::bytes(path)?;
            let target = if relative.starts_with(b"/") { fs::pure(&relative) } else { fs::pure(&[&self.config.workdir[..], b"/", &relative].concat()) };
            mkdirs(&fs::parent(&target))?;
            let text = h.read_file(path)?;
            let data = py::encode(&text)?;
            std::fs::write(OsStr::from_bytes(&target), data).map_err(|e| fs::os_error(&e, Some(&target)))?;
        }
        Ok(())
    }

    /// Text files the agent produced, excluding build outputs, hidden state and host support:
    /// `(found, skipped)`, the relative paths as bytes.
    #[allow(clippy::type_complexity)]
    pub fn collect_sources(&self) -> JR<(Vec<(Vec<u8>, String)>, Vec<Vec<u8>>)> {
        let mut found = Vec::new();
        let mut skipped = Vec::new();
        let top = self.config.workdir.clone();
        let mut stack = vec![top.clone()];
        while let Some(directory) = stack.pop() {
            let Ok(entries) = std::fs::read_dir(OsStr::from_bytes(&directory)) else { continue };
            let mut dirs = Vec::new();
            let mut names = Vec::new();
            for entry in entries.flatten() {
                let name = entry.file_name().into_vec();
                // os.walk: scandir's is_dir() follows links.
                let is_dir = std::fs::metadata(entry.path()).map(|m| m.is_dir()).unwrap_or(false);
                if is_dir {
                    dirs.push(name);
                } else {
                    names.push(name);
                }
            }
            let path_of = |name: &[u8]| [&directory[..], b"/", name].concat();
            let is_symlink = |p: &[u8]| std::fs::symlink_metadata(OsStr::from_bytes(p)).map(|m| m.file_type().is_symlink()).unwrap_or(false);
            let mut kept: Vec<Vec<u8>> = dirs
                .into_iter()
                .filter(|d| !IMPORT_SKIP_DIRS.iter().any(|s| s.as_bytes() == d.as_slice()) && !d.starts_with(b".") && !is_symlink(&path_of(d)))
                .collect();
            kept.sort_by_key(|d| fs::units(d));
            names.sort_by_key(|n| fs::units(n));
            for name in names {
                let path = path_of(&name);
                let relative = path[top.len() + 1..].to_vec();
                let is_file = std::fs::metadata(OsStr::from_bytes(&path)).map(|m| m.is_file()).unwrap_or(false);
                if name.starts_with(b".") || is_symlink(&path) || !is_file {
                    skipped.push(relative);
                    continue;
                }
                let payload = std::fs::read(OsStr::from_bytes(&path)).map_err(|e| fs::os_error(&e, Some(&path)))?;
                let Ok(text) = String::from_utf8(payload.clone()) else {
                    skipped.push(relative);
                    continue;
                };
                if text.contains('\0') || payload.len() > 128 * 1024 {
                    skipped.push(relative);
                    continue;
                }
                found.push((relative, text));
            }
            // Top-down: the subdirectories are walked next, in sorted order.
            for d in kept.into_iter().rev() {
                stack.push(path_of(&d));
            }
        }
        Ok((found, skipped))
    }

    pub fn import_sources(&self, h: &dyn AgentHost) -> JR<Value> {
        let (mut found, skipped) = self.collect_sources()?;
        let mut support_changed = false;
        let support = h.support()?;
        if py::truthy(&support) {
            let support_path = py::get(&support, "path").clone();
            let original = h.read_file(&support_path)?;
            let key = fs::bytes(&support_path).ok();
            let popped = key.and_then(|k| found.iter().position(|(p, _)| *p == k)).map(|at| found.remove(at));
            support_changed = match &popped {
                Some((_, text)) => Value::String(text.clone()) != original,
                None => false,
            };
            if support_changed {
                // restore for the next pass; never import it
                let target = [&self.config.workdir[..], b"/", &fs::bytes(&support_path)?].concat();
                std::fs::write(OsStr::from_bytes(&target), py::encode(&original)?).map_err(|e| fs::os_error(&e, Some(&target)))?;
            }
        }
        let current: Vec<Value> = py::list(&h.list_files()?).iter().map(|row| py::get(row, "path").clone()).collect();
        let mut files = Vec::new();
        for (path, text) in found {
            let key = fs::value(&path);
            if !current.contains(&key) || h.read_file(&key)? != Value::String(text.clone()) {
                files.push(json!({"path": key, "content": text}));
            }
        }
        if !files.is_empty() {
            h.apply_plan_changes(json!({"files": files.clone(), "checks": [], "finish": false, "summary": ""}), support)?;
        }
        let skipped_values: Vec<Value> = skipped.iter().map(|p| fs::value(p)).collect();
        Ok(json!({
            "imported": files.iter().map(|f| f["path"].clone()).collect::<Vec<_>>(),
            "skipped": skipped_values.iter().take(50).cloned().collect::<Vec<_>>(),
            "skipped_count": skipped_values.len(),
            "support_modified_by_agent": support_changed,
        }))
    }

    pub fn run_agent(&self, h: &dyn AgentHost, prompt: &[u8], index: i64) -> JR<Value> {
        let timeout = h.remaining()? - CHECK_RESERVE_S;
        if timeout <= 60.0 {
            return Err(JobError::timeout("developer_deadline"));
        }
        let model = h.model()?;
        let proxy = ModelProxy::start(model.clone(), proxy::OLLAMA_PORT, self.config.thinking).map_err(|e| fs::os_error(&e, None))?;
        let outcome = self.run_agent_proxied(h, prompt, index, timeout, &model, &proxy);
        // finally: await proxy.close()
        proxy.close();
        let (process_code, timed_out, started, out_path, err_path) = outcome?;
        // A child that left the process group (setsid) is still sandboxed, but must
        // not keep changing the scratch directory while the host imports from it.
        let survivors = remaining_processes(&self.config.workdir);
        for pid in &survivors {
            kill(*pid, false, true)?;
        }
        let elapsed = started.elapsed().as_secs_f64();
        let stdout = std::fs::read(OsStr::from_bytes(&out_path)).map_err(|e| fs::os_error(&e, Some(&out_path)))?;
        let stderr = std::fs::read(OsStr::from_bytes(&err_path)).map_err(|e| fs::os_error(&e, Some(&err_path)))?;
        let tail = |data: &[u8], n: usize| String::from_utf8_lossy(&data[data.len().saturating_sub(n)..]).into_owned();
        let refused = proxy.refused();
        Ok(py::dict(vec![
            ("pass", json!(index)),
            ("exit_code", process_code.map(Value::from).unwrap_or(Value::Null)),
            ("timed_out", json!(timed_out)),
            ("elapsed_s", py::float(round1(elapsed))),
            ("killed_survivors", json!(survivors.len())),
            ("proxy_refused", Value::Array(refused.iter().take(20).map(|r| s(r)).collect())),
            ("proxy_requests", Value::Object(proxy.requests().into_iter().map(|(k, v)| (k, json!(v))).collect())),
            ("thinking", json!(self.config.thinking)),
            ("stdout_bytes", json!(stdout.len())),
            ("stderr_bytes", json!(stderr.len())),
            ("stdout_tail", s(&tail(&stdout, OUTPUT_TAIL_BYTES))),
            ("stderr_tail", s(&tail(&stderr, 4096))),
        ]))
    }

    #[allow(clippy::type_complexity)]
    fn run_agent_proxied(&self, h: &dyn AgentHost, prompt: &[u8], index: i64, timeout: f64, model: &Value, proxy: &ModelProxy) -> JR<(Option<i32>, bool, Instant, Vec<u8>, Vec<u8>)> {
        let port = proxy.port();
        let cfg = &self.config;
        let (argv, env) = match h.agent_command(&cfg.agent, &cfg.binary, model, prompt, &cfg.workdir, &cfg.agent_home, port) {
            Some(command) => command?,
            None => agent_command(&cfg.agent, &cfg.binary, model, prompt, &cfg.workdir, &cfg.agent_home, &port.to_string())?,
        };
        let profile = join(&cfg.agent_home, "sandbox.sb");
        let mut readable = vec![fs::parent(&fs::pure(&cfg.binary))];
        readable.extend(cfg.readable.iter().cloned());
        let policy = sandbox_profile(&cfg.workdir, &cfg.agent_home, &readable, &port.to_string())?;
        std::fs::write(OsStr::from_bytes(&profile), policy.as_bytes()).map_err(|e| fs::os_error(&e, Some(&profile)))?;
        let started = Instant::now();
        // Output goes straight to files: a killed agent's output survives, and no
        // surviving grandchild can block the host on a pipe.
        let logs = cfg.log_dir.clone().filter(|l| !l.is_empty()).unwrap_or_else(|| cfg.agent_home.clone());
        let out_path = join(&logs, &format!("agent-pass-{index}.stdout"));
        let err_path = join(&logs, &format!("agent-pass-{index}.stderr"));
        let pid = {
            let out_file = private_file(&out_path)?;
            let err_file = private_file(&err_path)?;
            let mut args: Vec<CString> = vec![c(b"/usr/bin/sandbox-exec")?, c(b"-f")?, c(&profile)?];
            for item in &argv {
                args.push(c(item)?);
            }
            let envp = env.iter().map(|(k, v)| c(&[&k[..], b"=", &v[..]].concat())).collect::<JR<Vec<CString>>>()?;
            let cwd = c(&cfg.workdir)?;
            use std::os::fd::AsFd;
            earendel_sandbox::ffi::spawn(&earendel_sandbox::ffi::Spawn {
                path: c"/usr/bin/sandbox-exec",
                argv: &args,
                envp: &envp,
                cwd: Some(&cwd),
                stdin: earendel_sandbox::ffi::Stdin::DevNull,
                stdout: out_file.as_fd(),
                stderr: err_file.as_fd(),
                inherit: &[],
                new_session: true,
                limits: None,
            })
            .map_err(|e| fs::os_error(&e, None))?
        };
        let deadline = started + Duration::from_secs_f64(timeout.max(0.0));
        let (mut code, cancelled) = wait(pid, deadline, &|| h.cancelled());
        let mut timed_out = false;
        if code.is_none() {
            timed_out = !cancelled;
            kill(pid, true, false)?;
            for survivor in remaining_processes(&cfg.workdir) {
                // children that left the group
                kill(survivor, false, true)?;
            }
            code = wait(pid, Instant::now() + Duration::from_secs(15), &|| false).0;
            if cancelled {
                return Err(JobError::cancelled());
            }
        }
        Ok((code, timed_out, started, out_path, err_path))
    }

    pub fn summary_fields(&self, h: &dyn AgentHost) -> JR<Vec<(&'static str, Value)>> {
        let passes = self.passes();
        let seconds: f64 = passes.iter().filter_map(|p| py::num(&p["elapsed_s"])).sum();
        Ok(vec![
            ("actor", s(&format!("agent:{}", self.config.agent))),
            ("passes", json!(passes.len())),
            ("finish_attempts", h.attr("finish_attempts")?),
            ("agent_seconds", py::float(round1(seconds))),
        ])
    }

    fn with_summary(&self, h: &dyn AgentHost, base: Value) -> JR<Value> {
        let mut out = match base {
            Value::Object(m) if pyobj::kind(&Value::Object(m.clone())).is_none() => m,
            other => return Err(JobError::raise("TypeError", format!("'{}' object is not a mapping", pyobj::type_name(&other)))),
        };
        for (k, v) in self.summary_fields(h)? {
            out.insert(k.into(), v);
        }
        Ok(Value::Object(out))
    }

    fn failure_result(&self, h: &dyn AgentHost, reason: &str) -> JR<Value> {
        let base = py::dict(vec![
            ("ok", json!(false)),
            ("reason", s(reason)),
            ("history", h.history()?),
            ("review_status", h.attr("review_status")?),
            ("model_review", h.attr("review_report")?),
        ]);
        self.with_summary(h, base)
    }

    pub fn run(&self, h: &dyn AgentHost) -> JR<Value> {
        match self.run_inner(h) {
            Err(error) if error.is_cancelled() => {
                h.cancel_set();
                Err(error)
            }
            Err(error) if error.is("TimeoutError") || error.is("OSError") || error.is("ValueError") => {
                let reason = if error.message().is_empty() { "developer_deadline".to_string() } else { error.message().to_string() };
                h.history_append(py::dict(vec![("phase", s("failure")), ("ok", json!(false)), ("reason", s(&reason))]))?;
                self.failure_result(h, &reason)
            }
            other => other,
        }
    }

    fn run_inner(&self, h: &dyn AgentHost) -> JR<Value> {
        h.prepare_support()?;
        self.seed_workdir(h)?;
        let mut prompt = self.task(h)?;
        let mut index = 1;
        while index <= self.config.max_passes {
            h.progress_event("generation", index)?;
            h.phase("Progetto: l'agente scrive e verifica il codice.")?;
            let mut record = self.run_agent(h, prompt.as_bytes(), index)?;
            record["import"] = self.import_sources(h)?;
            self.passes.lock().unwrap_or_else(|e| e.into_inner()).push(record.clone());
            let mut row = py::dict(vec![("step", json!(index)), ("phase", s("agent"))]);
            for (k, v) in record.as_object().into_iter().flatten() {
                if k != "stdout_tail" && k != "stderr_tail" {
                    row[k] = v.clone();
                }
            }
            h.history_append(row)?;
            let (result, final_) = h.finish("External agent pass completed.", index)?;
            if !final_.is_null() {
                return self.with_summary(h, final_);
            }
            prompt = format!(
                "The host verified your project and it did not pass. Host result:\n{}\n\nFix the source in this directory so that it passes, keeping the original request:\n\n{}",
                py::dumps(&result, &Dumps::new().ascii(false).indent(1))?,
                self.task(h)?
            );
            index += 1;
        }
        self.failure_result(h, "agent_pass_limit")
    }
}

/// The working path of the job: `Path(p).absolute()` as bytes.
pub fn absolute(path: &[u8]) -> Vec<u8> {
    let normal = fs::pure(path);
    if normal.starts_with(b"/") {
        return normal;
    }
    let cwd = std::env::current_dir().map(|p| p.into_os_string().into_vec()).unwrap_or_else(|_| b"/".to_vec());
    if normal == b"." {
        return fs::pure(&cwd);
    }
    fs::pure(&[&cwd[..], b"/", &normal].concat())
}

/// `str(Path(binary).resolve())`
pub fn resolved(path: &[u8]) -> JR<Vec<u8>> {
    fs::resolve(path)
}

#[allow(dead_code)]
fn os(path: &[u8]) -> PathBuf {
    PathBuf::from(OsString::from_vec(path.to_vec()))
}

//! Private, pinned, offline REA CLI adapter for the static feature lane
//! (port of `scripts/rea_adapter.py`).
//!
//! No shell, target execution, target dependency install, provider or implicit fetch.
//! Only Workspace-verified UTF-8 copies enter the sandbox. Evidence is never clipped.
//!
//! Processes start through `earendel_sandbox::ffi::spawn` (POSIX_SPAWN_CLOEXEC_DEFAULT: no host
//! descriptor reaches the tool), under `/usr/bin/sandbox-exec` with the policy below. Ownership
//! of every process is established from the Darwin kernel (`proc_pidinfo`, `proc_pidpath`,
//! `proc_listchildpids`): uid, parent, start time and executable, never a command line.
//! The Python adapter awaits on asyncio; here each call blocks its thread and polls the same
//! conditions at the same intervals (20 ms run loop, 25 ms interrupt window, 100 ms per signal).

use earendel_core::rea_contract::{self as contract, pyjson, pyv};
use earendel_job::rea_job::JobErr;
use pycompat::json::Dumps;
use pycompat::text;
use serde_json::{json, Map, Value};
use std::ffi::{CString, OsStr};
use std::io::{Read, Write};
use std::os::fd::{AsFd, OwnedFd};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, PermissionsExt};
use std::path::{Component, Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

pub const MAX_EVIDENCE_BYTES: usize = 8 * 1024 * 1024;
pub const MAX_TOTAL_BYTES: usize = 24 * 1024 * 1024;
pub const NODE_VERSION: &str = "24.19.0";
pub const REA_VERSION: &str = "6.5.0";
pub const REA_SHA256: &str = "531717a06e92ca651aab52691190f916fac044272c01f875e22c5e293218e699";
const JS: [&str; 6] = [".js", ".cjs", ".mjs", ".ts", ".tsx", ".jsx"];
const SANDBOX_EXEC: &str = "/usr/bin/sandbox-exec";

/// `ReaError(reason, detail)`, `asyncio.CancelledError`, or another exception.
#[derive(Debug, Clone, PartialEq)]
pub enum AErr {
    Rea(String, Value),
    Cancelled,
    Other(JobErr),
}

pub type AR<T> = Result<T, AErr>;

fn rea<T>(reason: &str) -> AR<T> {
    Err(AErr::Rea(reason.into(), Value::Null))
}

fn builtin(kind: &str, message: impl Into<String>) -> AErr {
    AErr::Other(JobErr::Builtin(kind.into(), message.into()))
}

fn os_error(e: std::io::Error) -> AErr {
    builtin("OSError", e.to_string())
}

impl AErr {
    pub fn to_value(&self) -> Value {
        match self {
            AErr::Rea(reason, detail) => json!({"rea_error": [reason, detail]}),
            AErr::Cancelled => json!({"raise": ["CancelledError", ""]}),
            AErr::Other(e) => e.to_value(),
        }
    }
}

/// The adapter's Python-side collaborators: the workspace, the cancel Event and the awaiting
/// task's cancellation.
pub trait AdapterHost {
    /// `self.workspace._sources()`.
    fn sources(&self) -> AR<Value>;
    /// `self.workspace.read_file(path)`.
    fn read_file(&self, path: &str) -> AR<Value>;
    /// `self.cancel_event is not None and self.cancel_event.is_set()`.
    fn cancel_is_set(&self) -> AR<bool>;
    /// The task awaiting this call was cancelled (`asyncio.CancelledError` at its await).
    fn interrupted(&self) -> bool;
}

pub fn sha(data: &[u8]) -> String {
    text::sha256_hex(data)
}

/// `json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode()`.
pub fn canonical(value: &Value) -> Vec<u8> {
    Dumps::new().ascii(true).sorted(true).compact().dumps(value).into_bytes()
}

/// `str(path)` as an SBPL string ([`earendel_sandbox::policy::quote`]: a name outside ASCII is
/// written as itself, which SBPL reads).
pub fn quote(path: &str) -> String {
    earendel_sandbox::policy::quote(path)
}

fn path_str(p: &Path) -> String {
    p.to_string_lossy().to_string()
}

fn cstring(p: &Path) -> AR<CString> {
    CString::new(p.as_os_str().as_bytes()).map_err(|_| builtin("ValueError", "embedded null byte"))
}

/// `_read(path, limit)`: no-follow, a regular file with one link, at most `limit` bytes.
pub fn read_limited(path: &Path, limit: usize) -> AR<Vec<u8>> {
    let file = match std::fs::OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW).open(path) {
        Ok(f) => f,
        Err(_) => return rea("rea_prerequisite_missing"),
    };
    let info = file.metadata().map_err(|_| AErr::Rea("rea_prerequisite_missing".into(), Value::Null))?;
    if !info.file_type().is_file() || info.nlink() != 1 {
        return rea("rea_integrity_mismatch");
    }
    let mut value = Vec::new();
    if file.take(limit as u64 + 1).read_to_end(&mut value).is_err() {
        return rea("rea_prerequisite_missing");
    }
    if value.len() > limit {
        return rea("analysis_resource_limit");
    }
    Ok(value)
}

/// `_write(path, payload)`: O_EXCL, no-follow, 0600, fsynced.
pub fn write_new(path: &Path, payload: &[u8]) -> AR<()> {
    let mut file = std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .custom_flags(libc::O_NOFOLLOW)
        .mode(0o600)
        .open(path)
        .map_err(os_error)?;
    file.write_all(payload).map_err(os_error)?;
    file.flush().map_err(os_error)?;
    file.sync_all().map_err(os_error)
}

/// `uuid.uuid4().hex`: 122 random bits with the version-4 and RFC 4122 variant bits set.
fn uuid4_hex() -> String {
    let mut raw = [0u8; 16];
    // SAFETY: arc4random_buf fills exactly `raw.len()` bytes of a valid buffer.
    unsafe { libc::arc4random_buf(raw.as_mut_ptr().cast(), raw.len()) };
    raw[6] = (raw[6] & 0x0f) | 0x40;
    raw[8] = (raw[8] & 0x3f) | 0x80;
    raw.iter().map(|b| format!("{b:02x}")).collect()
}

/// `tempfile.mkdtemp(prefix=prefix)` in `$TMPDIR` (or the system default).
fn mkdtemp(prefix: &str) -> AR<PathBuf> {
    let base = std::env::temp_dir();
    let template = base.join(format!("{prefix}XXXXXXXX"));
    let mut raw = template.as_os_str().as_bytes().to_vec();
    raw.push(0);
    // SAFETY: `raw` is a NUL-terminated template that mkdtemp rewrites in place.
    let made = unsafe { libc::mkdtemp(raw.as_mut_ptr().cast()) };
    if made.is_null() {
        return Err(os_error(std::io::Error::last_os_error()));
    }
    raw.pop();
    Ok(PathBuf::from(OsStr::from_bytes(&raw)))
}

// ---- Darwin process identity ---------------------------------------------------------------------

/// `_identity(pid)`: start time and executable from the kernel, or None.
pub fn identity(pid: i32) -> Option<Value> {
    // SAFETY: proc_bsdinfo is plain old data; the kernel fills it and reports the size written.
    let mut info: libc::proc_bsdinfo = unsafe { std::mem::zeroed() };
    let size = std::mem::size_of::<libc::proc_bsdinfo>() as libc::c_int;
    let got = unsafe { libc::proc_pidinfo(pid, libc::PROC_PIDTBSDINFO, 0, (&mut info as *mut libc::proc_bsdinfo).cast(), size) };
    if got != size {
        return None;
    }
    let mut path = vec![0u8; 4096];
    // SAFETY: the buffer and its length describe `path`.
    let n = unsafe { libc::proc_pidpath(pid, path.as_mut_ptr().cast(), path.len() as u32) };
    if n <= 0 {
        return None;
    }
    let end = path.iter().position(|&b| b == 0).unwrap_or(path.len());
    let executable = String::from_utf8(path[..end].to_vec()).ok()?;
    Some(json!({"pid": pid, "ppid": info.pbi_ppid, "pgid": info.pbi_pgid, "uid": info.pbi_uid,
                "run_token": [info.pbi_start_tvsec, info.pbi_start_tvusec],
                "executable": executable, "status": info.pbi_status}))
}

/// Read only this parent's immediate children using the Darwin kernel API.
///
/// libproc.h declares (pid_t, void *, int). Apple libproc returns a PID count,
/// while the buffer argument is bytes. No shell/global process table is used.
pub fn child_pids(parent: i32) -> AR<Vec<i32>> {
    let mut capacity = 32usize;
    while capacity <= 4096 {
        let mut buffer = vec![0 as libc::c_int; capacity];
        // SAFETY: errno is thread-local; the buffer and its byte size describe `buffer`.
        let count = unsafe {
            *libc::__error() = 0;
            libc::proc_listchildpids(parent, buffer.as_mut_ptr().cast(), (capacity * std::mem::size_of::<libc::c_int>()) as libc::c_int)
        };
        let error = std::io::Error::last_os_error().raw_os_error().unwrap_or(0);
        if count <= 0 {
            if error == 0 || error == libc::ESRCH {
                return Ok(vec![]);
            }
            return Err(AErr::Rea("cleanup_unconfirmed".into(), json!({"stage": "process_discovery", "errno": error})));
        }
        if (count as usize) < capacity {
            return Ok(buffer[..count as usize].iter().copied().filter(|&p| p > 0).collect());
        }
        capacity *= 2;
    }
    Err(AErr::Rea("cleanup_unconfirmed".into(), json!({"stage": "process_discovery", "reason": "child_process_limit"})))
}

fn getuid() -> u32 {
    // SAFETY: getuid has no preconditions.
    unsafe { libc::getuid() }
}

/// `_same(row)`: the same process (start time, uid, executable), alive and not a zombie.
pub fn same(row: &Value) -> bool {
    let Some(pid) = row["pid"].as_i64() else { return false };
    match identity(pid as i32) {
        Some(current) => {
            current["run_token"] == row["run_token"]
                && current["uid"] == row["uid"]
                && current["executable"] == row["executable"]
                && current["status"] != 5
        }
        None => false,
    }
}

fn kill(pid: i32, signal: i32) {
    // SAFETY: kill has no memory preconditions; ESRCH (ProcessLookupError) is ignored as in Python.
    unsafe { libc::kill(pid, signal) };
}

/// One child of `sandbox-exec`: its pid and, once reaped, `returncode` (negative signal).
pub struct Child {
    pub pid: i32,
    code: Mutex<Option<i32>>,
}

impl Child {
    /// `process.returncode`, reaping the child when it exited.
    pub fn returncode(&self) -> Option<i32> {
        let mut code = self.code.lock().unwrap();
        if code.is_none() {
            let mut status = 0;
            // SAFETY: waitpid with WNOHANG on our own child; status is a valid out-pointer.
            let got = unsafe { libc::waitpid(self.pid, &mut status, libc::WNOHANG) };
            if got == self.pid {
                *code = Some(if libc::WIFSIGNALED(status) { -libc::WTERMSIG(status) } else { libc::WEXITSTATUS(status) });
            } else if got < 0 && std::io::Error::last_os_error().raw_os_error() == Some(libc::ECHILD) {
                *code = Some(0);
            }
        }
        *code
    }
}

// ---- the adapter -----------------------------------------------------------------------------------

#[derive(Debug, Clone)]
pub struct State {
    pub job_id: String,
    pub tool_root: PathBuf,
    pub tool_manifest: Value,
    pub source_rows: Value,
    pub source_fingerprint: Value,
    pub records: Vec<Value>,
    pub raw_records: Vec<(String, Vec<u8>)>,
    pub confinement_proof: Value,
    pub cleanup_proof: Value,
    pub scratch: Option<PathBuf>,
    pub staging: Option<PathBuf>,
    pub owned: Vec<(i32, Value)>,
    pub closed: bool,
    pub prepared: bool,
    pub total: usize,
    pub inputs_total: usize,
    pub evidence: Map<String, Value>,
    pub deadline: Instant,
    pub allowed: Vec<String>,
    pub owner: Option<Vec<u8>>,
    pub node: Option<PathBuf>,
    pub cli: Option<PathBuf>,
}

pub struct ReaAdapter {
    st: Mutex<State>,
    active: Mutex<Option<Arc<Child>>>,
}

fn job_id_ok(v: &Value) -> AR<String> {
    match v.as_str() {
        Some(t) if (1..=100).contains(&t.chars().count()) && t.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-') => Ok(t.into()),
        Some(_) => rea("invalid_job_id"),
        None => Err(builtin("TypeError", "expected string or bytes-like object")),
    }
}

/// `PurePosixPath(value).parts` and `str(PurePosixPath(value))`.
fn posix_parts(value: &str) -> (bool, Vec<&str>) {
    let absolute = value.starts_with('/');
    let parts = value.split('/').filter(|p| !p.is_empty() && *p != ".").collect();
    (absolute, parts)
}

fn posix_str(value: &str) -> String {
    let (absolute, parts) = posix_parts(value);
    let joined = parts.join("/");
    if absolute {
        // PurePosixPath keeps exactly two leading slashes, collapses three or more to one.
        let lead = if value.starts_with("//") && !value.starts_with("///") { "//" } else { "/" };
        format!("{lead}{joined}")
    } else if joined.is_empty() {
        ".".into()
    } else {
        joined
    }
}

fn absolute(p: PathBuf) -> PathBuf {
    if p.is_absolute() {
        p
    } else {
        std::env::current_dir().map(|c| c.join(&p)).unwrap_or(p)
    }
}

/// `Path.resolve()` (non-strict): canonicalize the longest existing prefix.
fn resolve(p: &Path) -> PathBuf {
    if let Ok(r) = std::fs::canonicalize(p) {
        return r;
    }
    match (p.parent(), p.file_name()) {
        (Some(parent), Some(name)) if parent != p => resolve(parent).join(name),
        _ => p.to_path_buf(),
    }
}

impl ReaAdapter {
    pub fn new(job_id: &Value, tools_dir: Option<String>, home: Option<String>) -> AR<ReaAdapter> {
        let job_id = job_id_ok(job_id)?;
        let default_tools = PathBuf::from(home.unwrap_or_default())
            .join("Library/Application Support/Earendel/Tools/rea")
            .join(format!("6.5.0-{}", &REA_SHA256[..16]));
        let tool_root = absolute(tools_dir.map(PathBuf::from).unwrap_or(default_tools));
        crate::resident_model::io::guard_support(&tool_root);
        Ok(ReaAdapter {
            active: Mutex::new(None),
            st: Mutex::new(State {
                job_id,
                tool_root,
                tool_manifest: json!({}),
                source_rows: json!([]),
                source_fingerprint: Value::Null,
                records: vec![],
                raw_records: vec![],
                confinement_proof: json!({}),
                cleanup_proof: json!({"confirmed": false, "processes": []}),
                scratch: None,
                staging: None,
                owned: vec![],
                closed: false,
                prepared: false,
                total: 0,
                inputs_total: 0,
                evidence: Map::new(),
                deadline: Instant::now() + Duration::from_secs(900),
                allowed: vec![],
                owner: None,
                node: None,
                cli: None,
            }),
        })
    }

    pub fn state(&self) -> std::sync::MutexGuard<'_, State> {
        self.st.lock().unwrap()
    }

    pub fn active(&self) -> Option<Arc<Child>> {
        self.active.lock().unwrap().clone()
    }

    fn cancel(&self, h: &dyn AdapterHost) -> AR<()> {
        if h.cancel_is_set()? {
            return rea("cancelled");
        }
        if Instant::now() >= self.state().deadline {
            return rea("deadline");
        }
        Ok(())
    }

    /// `_sources()`: path, bytes and sha256 of the workspace's verified sources.
    pub fn sources(&self, h: &dyn AdapterHost) -> AR<Value> {
        let rows = match h.sources() {
            Err(e) if matches!(&e, AErr::Rea(..)) || matches!(&e, AErr::Other(j) if j.is("ValueError")) => return rea("project_changed"),
            other => other?,
        };
        let mut out = Vec::new();
        for row in pyv::iter(&rows).map_err(|e| AErr::Other(e.into()))? {
            let mut m = Map::new();
            for key in ["path", "bytes", "sha256"] {
                m.insert(key.into(), pyv::item(&row, key).map_err(|e| AErr::Other(e.into()))?.clone());
            }
            out.push(Value::Object(m));
        }
        Ok(Value::Array(out))
    }

    pub fn check_sources(&self, h: &dyn AdapterHost) -> AR<()> {
        let rows = self.state().source_rows.clone();
        if !pyv::eq(&self.sources(h)?, &rows) {
            return rea("project_changed");
        }
        let staging = self.state().staging.clone();
        if let Some(staging) = staging {
            for row in rows.as_array().cloned().unwrap_or_default() {
                let path = row["path"].as_str().ok_or_else(|| builtin("TypeError", ""))?;
                let payload = read_limited(&staging.join(path), 128 * 1024)?;
                if !pyv::eq(&json!(payload.len()), &row["bytes"]) || row["sha256"] != sha(&payload).as_str() {
                    return rea("project_changed");
                }
            }
        }
        Ok(())
    }

    /// `_check_tool_manifest()`: the pinned, verified tool tree, or a specific refusal.
    pub fn check_tool_manifest(&self) -> AR<()> {
        let tool_root = self.state().tool_root.clone();
        match self.check_manifest_inner(&tool_root) {
            Ok(manifest) => {
                self.state().tool_manifest = manifest;
                Ok(())
            }
            Err(Check::Rea(e)) => Err(e),
            Err(Check::Missing) => rea("rea_prerequisite_missing"),
            Err(Check::Other(e)) => Err(e),
        }
    }

    fn check_manifest_inner(&self, tool_root: &Path) -> Result<Value, Check> {
        let is_symlink = std::fs::symlink_metadata(tool_root).map(|m| m.file_type().is_symlink()).unwrap_or(false);
        if is_symlink || !tool_root.is_dir() {
            return Err(Check::Rea(AErr::Rea("rea_prerequisite_missing".into(), Value::Null)));
        }
        let manifest_bytes = read_limited(&tool_root.join("manifest.json"), MAX_TOTAL_BYTES).map_err(Check::Rea)?;
        if pyjson::loads(&manifest_bytes).is_err() {
            return Err(Check::Missing);
        }
        let text = pyjson::decode_str(&manifest_bytes).ok_or(Check::Missing)?;
        let manifest: Value = serde_json::from_str(&text).map_err(|_| Check::Missing)?;
        let mismatch = || Check::Rea(AErr::Rea("rea_integrity_mismatch".into(), Value::Null));
        let attr = || Check::Other(builtin("AttributeError", ""));
        let get = |v: &Value, k: &str| -> Result<Value, Check> {
            match v {
                Value::Object(o) => Ok(o.get(k).cloned().unwrap_or(Value::Null)),
                _ => Err(attr()),
            }
        };
        let item = |v: &Value, k: &str| -> Result<Value, Check> {
            match v {
                Value::Object(o) => o.get(k).cloned().ok_or(Check::Missing),
                _ => Err(Check::Missing),
            }
        };
        if get(&manifest, "node_version")? != NODE_VERSION || get(&manifest, "rea_version")? != REA_VERSION {
            return Err(mismatch());
        }
        let downloads = match &manifest { Value::Object(o) => o.get("downloads").cloned().unwrap_or(json!({})), _ => return Err(attr()) };
        let rea_download = match &downloads { Value::Object(o) => o.get("rea").cloned().unwrap_or(json!({})), _ => return Err(attr()) };
        if !pyv::truthy(&get(&manifest, "prepared")?) || get(&rea_download, "sha256")? != REA_SHA256 {
            return Err(mismatch());
        }
        let rows = item(&manifest, "files")?;
        if !pyv::eq(&json!(sha(&canonical(&rows))), &item(&manifest, "tree_sha256")?) {
            return Err(mismatch());
        }
        let rows_list = pyv::iter(&rows).map_err(|_| Check::Missing)?;
        let root_resolved = resolve(tool_root);
        let mut inventory: Vec<String> = Vec::new();
        for row in &rows_list {
            let p = item(row, "path")?;
            let Some(p_str) = p.as_str() else { return Err(Check::Missing) };
            let (abs, parts) = posix_parts(p_str);
            if abs || parts.contains(&"..") {
                return Err(mismatch());
            }
            let relative = posix_str(p_str);
            let path = tool_root.join(&relative);
            let resolved = std::fs::canonicalize(&path).map_err(|e| {
                if e.raw_os_error() == Some(libc::ELOOP) {
                    Check::Other(builtin("RuntimeError", "Symlink loop"))
                } else {
                    Check::Missing
                }
            })?;
            if resolved.strip_prefix(&root_resolved).is_err() {
                return Err(Check::Missing);
            }
            if row.as_object().is_some_and(|o| o.contains_key("link")) {
                let link_ok = std::fs::symlink_metadata(&path).map(|m| m.file_type().is_symlink()).unwrap_or(false)
                    && std::fs::read_link(&path).map(|l| Value::String(path_str(&l)) == row["link"]).map_err(|_| Check::Missing)?;
                if !link_ok {
                    return Err(mismatch());
                }
            } else {
                let data = read_limited(&path, 256 * 1024 * 1024).map_err(Check::Rea)?;
                let mode = std::fs::metadata(&path).map_err(|_| Check::Missing)?.permissions().mode() & 0o7777;
                if !pyv::eq(&json!(data.len()), &item(row, "bytes")?)
                    || !pyv::eq(&json!(sha(&data)), &item(row, "sha256")?)
                    || !pyv::eq(&json!(mode), &item(row, "mode")?)
                {
                    return Err(mismatch());
                }
            }
            inventory.push(p_str.to_string());
        }
        inventory.push("manifest.json".into());
        let mut actual: Vec<String> = Vec::new();
        walk(tool_root, tool_root, &mut actual);
        inventory.sort();
        inventory.dedup();
        actual.sort();
        actual.dedup();
        if actual != inventory {
            return Err(mismatch());
        }
        if item(&manifest, "node_executable")? != "node/bin/node" || item(&manifest, "cli")? != "rea/scripts/rea.mjs" {
            return Err(mismatch());
        }
        let file_sha = |row: &Value| -> Result<bool, Check> {
            let p = item(row, "path")?;
            let Some(p) = p.as_str() else { return Err(Check::Missing) };
            let data = std::fs::read(p).map_err(|_| Check::Missing)?;
            Ok(pyv::eq(&json!(sha(&data)), &item(row, "sha256")?))
        };
        for row in pyv::iter(&item(&manifest, "executables")?).map_err(|_| Check::Missing)? {
            if !file_sha(&row)? {
                return Err(mismatch());
            }
        }
        let libraries = match &manifest { Value::Object(o) => o.get("compiler_libraries").cloned().unwrap_or(json!([])), _ => json!([]) };
        for row in pyv::iter(&libraries).map_err(|_| Check::Missing)? {
            if !file_sha(&row)? {
                return Err(mismatch());
            }
        }
        let compiler = item(&manifest, "compiler")?;
        if !file_sha(&compiler)? {
            return Err(mismatch());
        }
        let sdk = item(&compiler, "sdk")?;
        let Some(sdk) = sdk.as_str() else { return Err(Check::Missing) };
        let settings = std::fs::read(Path::new(sdk).join("SDKSettings.json")).map_err(|_| Check::Missing)?;
        if !pyv::eq(&json!(sha(&settings)), &item(&compiler, "sdk_settings_sha256")?) {
            return Err(mismatch());
        }
        if !pyv::eq(&json!(sha(earendel_job::rea_job::SKILL.as_bytes())), &item(&manifest, "skill_sha256")?) {
            return Err(mismatch());
        }
        let mut out = manifest.as_object().cloned().unwrap_or_default();
        out.insert("manifest_sha256".into(), json!(sha(&manifest_bytes)));
        Ok(Value::Object(out))
    }

    /// `await prepare()`: verified tools, staged read-only copies, a proven sandbox.
    pub fn prepare(&self, h: &dyn AdapterHost) -> AR<Value> {
        if self.state().prepared {
            return Ok(self.state().tool_manifest.clone());
        }
        self.cancel(h)?;
        if !Path::new(SANDBOX_EXEC).is_file() {
            return rea("analysis_confinement_unavailable");
        }
        self.check_tool_manifest()?;
        self.cancel(h)?;
        let rows = self.sources(h)?;
        {
            let mut st = self.state();
            st.source_rows = rows.clone();
            st.source_fingerprint = json!(sha(&canonical(&rows)));
        }
        let list = rows.as_array().cloned().unwrap_or_default();
        let bytes = |r: &Value| r["bytes"].as_f64().unwrap_or(0.0);
        if list.len() > 128 || list.iter().map(bytes).sum::<f64>() > (1024 * 1024) as f64 || list.iter().any(|r| bytes(r) > (128 * 1024) as f64) {
            return rea("analysis_resource_limit");
        }
        if list.is_empty() || !list.iter().any(|r| r["path"].as_str().is_some_and(|p| JS.iter().any(|e| p.ends_with(e)))) {
            return rea("unsupported_target");
        }
        let job_id = self.state().job_id.clone();
        let scratch = resolve(&mkdtemp(&format!("earendel-rea-{job_id}-"))?);
        std::fs::set_permissions(&scratch, std::fs::Permissions::from_mode(0o700)).map_err(os_error)?;
        self.state().scratch = Some(scratch.clone());
        write_new(&scratch.join(".owner.json"), &canonical(&json!({"job_id": job_id, "nonce": uuid4_hex()})))?;
        let owner = read_limited(&scratch.join(".owner.json"), MAX_TOTAL_BYTES)?;
        self.state().owner = Some(owner);
        for name in ["staged", "home", "tmp", "records", "inputs", "module-cache"] {
            std::fs::DirBuilder::new().mode(0o700).create(scratch.join(name)).map_err(os_error)?;
        }
        let staging = scratch.join("staged");
        self.state().staging = Some(staging.clone());
        let mut aliases: Vec<String> = Vec::new();
        for row in &list {
            self.cancel(h)?;
            let path = row["path"].as_str().ok_or_else(|| builtin("TypeError", ""))?;
            let relative = posix_str(path);
            let (abs, parts) = posix_parts(path);
            let alias = text::casefold(&text::nfc(&relative));
            if abs || parts.contains(&"..") || aliases.contains(&alias) || relative != text::nfc(&relative) {
                return rea("unsupported_target");
            }
            aliases.push(alias);
            let content = h.read_file(path)?;
            let Some(content) = content.as_str() else { return Err(builtin("AttributeError", "")) };
            let payload = content.as_bytes();
            if !pyv::eq(&json!(payload.len()), &row["bytes"]) || row["sha256"] != sha(payload).as_str() {
                return rea("project_changed");
            }
            let destination = staging.join(path);
            if let Some(parent) = destination.parent() {
                std::fs::DirBuilder::new().mode(0o700).recursive(true).create(parent).map_err(os_error)?;
            }
            write_new(&destination, payload)?;
            std::fs::set_permissions(&destination, std::fs::Permissions::from_mode(0o400)).map_err(os_error)?;
        }
        self.validate_static_paths()?;
        self.check_sources(h)?;
        let mut directories = Vec::new();
        collect_dirs(&staging, &mut directories);
        for directory in directories.iter().rev() {
            std::fs::set_permissions(directory, std::fs::Permissions::from_mode(0o500)).map_err(os_error)?;
        }
        let tool_root = self.state().tool_root.clone();
        let node = tool_root.join("node/bin/node");
        let cli = tool_root.join("rea/scripts/rea.mjs");
        let mut allowed = vec![path_str(&resolve(&node)), path_str(&tool_root.join("helpers/ps"))];
        for row in self.state().tool_manifest["executables"].as_array().cloned().unwrap_or_default() {
            if let Some(p) = row["path"].as_str() {
                allowed.push(p.to_string());
            }
        }
        allowed.sort();
        allowed.dedup();
        {
            let mut st = self.state();
            st.node = Some(node);
            st.cli = Some(cli);
            st.allowed = allowed;
        }
        self.probe_confinement(h)?;
        self.state().prepared = true;
        Ok(self.state().tool_manifest.clone())
    }

    /// Static checking only: package lifecycle scripts are deliberately data.
    pub fn validate_static_paths(&self) -> AR<()> {
        let (rows, staging) = {
            let st = self.state();
            (st.source_rows.as_array().cloned().unwrap_or_default(), st.staging.clone())
        };
        let staging = staging.ok_or_else(|| builtin("TypeError", "staging is None"))?;
        let paths: Vec<&str> = rows.iter().filter_map(|r| r["path"].as_str()).collect();
        if paths.contains(&"package.json") {
            let unsupported = || AErr::Rea("unsupported_target".into(), Value::Null);
            let raw = read_limited(&staging.join("package.json"), 128 * 1024).map_err(|_| unsupported())?;
            let data = pyjson::loads(&raw).map_err(|_| unsupported())?;
            let pyjson::PyVal::Dict(items, _) = data else { return Err(unsupported()) };
            match items.iter().rev().find(|(k, _)| k == "main").map(|(_, v)| v) {
                None | Some(pyjson::PyVal::None) => {}
                Some(pyjson::PyVal::Str(main)) => {
                    let normalized = main.replace('\\', "/");
                    let (_, parts) = posix_parts(&normalized);
                    if main.is_empty()
                        || main.starts_with('/')
                        || main.starts_with('\\')
                        || parts.contains(&"..")
                        || pycompat::pyre!(r"\w+:").is_match(main)
                    {
                        return Err(unsupported());
                    }
                }
                Some(_) => return Err(unsupported()),
            }
        }
        // Catch literal relative import/require escapes before asking REA to read.
        let pattern = pycompat::pyre!(r#"(?:\bfrom\s*|\brequire\s*\(\s*|\bimport\s*\(\s*|\bimport\s*)['"]([^'"]+)['"]"#);
        for path in paths {
            if !JS.iter().any(|e| path.ends_with(e)) {
                continue;
            }
            let raw = read_limited(&staging.join(path), 128 * 1024)?;
            let source = String::from_utf8(raw).map_err(|_| builtin("UnicodeDecodeError", ""))?;
            for found in pattern.findall(&source) {
                let value = found.one();
                if value.starts_with('/') || value.starts_with('\\') || value.starts_with("file:") {
                    return rea("unsupported_target");
                }
                if value.starts_with('.') {
                    let (_, parent) = posix_parts(path);
                    let mut parts: Vec<String> = parent[..parent.len().saturating_sub(1)].iter().map(|s| s.to_string()).collect();
                    for item in value.replace('\\', "/").split('/') {
                        if item == ".." {
                            if parts.pop().is_none() {
                                return rea("unsupported_target");
                            }
                        } else if !item.is_empty() && item != "." {
                            parts.push(item.into());
                        }
                    }
                }
            }
        }
        Ok(())
    }

    /// `_environment()`.
    pub fn environment(&self) -> AR<Vec<(String, String)>> {
        let st = self.state();
        let compiler = &st.tool_manifest["compiler"];
        let scratch = st.scratch.clone().ok_or_else(|| builtin("TypeError", "scratch is None"))?;
        let s = |k: &str| compiler[k].as_str().map(str::to_string).ok_or_else(|| builtin("TypeError", "expected str"));
        let cache = path_str(&scratch.join("module-cache"));
        Ok(vec![
            ("PATH".into(), format!("{}:/usr/bin:/bin", path_str(&st.tool_root.join("helpers")))),
            ("HOME".into(), path_str(&scratch.join("home"))),
            ("TMPDIR".into(), format!("{}/", path_str(&scratch.join("tmp")))),
            ("LANG".into(), "en_US.UTF-8".into()),
            ("LC_ALL".into(), "en_US.UTF-8".into()),
            ("SDKROOT".into(), s("sdk")?),
            ("REA_DARWIN_SWIFTC_PATH".into(), s("path")?),
            ("REA_DARWIN_MODULE_CACHE_PATH".into(), cache.clone()),
            ("CLANG_MODULE_CACHE_PATH".into(), cache),
            ("REA_SWIFTC_COMPILE_TIMEOUT_MS".into(), "30000".into()),
            ("OPENSSL_CONF".into(), "/dev/null".into()),
        ])
    }

    /// `_policy()`: read-only system libraries/SDK; exact executable allowlist. No HOME,
    /// original workspace, shared services, networking, GUI or shell access.
    pub fn policy(&self) -> AR<String> {
        let st = self.state();
        let compiler = &st.tool_manifest["compiler"];
        let scratch = st.scratch.clone().ok_or_else(|| builtin("TypeError", "scratch is None"))?;
        let staging = st.staging.clone().ok_or_else(|| builtin("TypeError", "staging is None"))?;
        let sdk = compiler["sdk"].as_str().ok_or_else(|| builtin("TypeError", ""))?;
        let compiler_path = compiler["path"].as_str().ok_or_else(|| builtin("TypeError", ""))?;
        let toolchain = Path::new(compiler_path).parent().and_then(Path::parent).map(path_str).unwrap_or_else(|| "/".into());
        let reads = [
            "/System/Library".to_string(),
            "/usr/lib".into(),
            "/usr/share".into(),
            "/private/var/db/dyld".into(),
            "/Library/Developer/CommandLineTools".into(),
            "/Applications/Xcode.app/Contents/SharedFrameworks/llbuild.framework".into(),
            sdk.to_string(),
            toolchain,
            path_str(&st.tool_root),
            path_str(&scratch),
        ];
        let mut executable = st.allowed.clone();
        executable.push(compiler_path.to_string());
        executable.sort();
        executable.dedup();
        let tmp = path_str(&scratch.join("tmp"));
        let lines = [
            "(version 1)".to_string(),
            "(deny default)".into(),
            "(allow process-fork)".into(),
            "(allow process-info*)".into(),
            "(allow signal (target self) (target children) (target same-sandbox))".into(),
            "(allow sysctl-read)".into(),
            "(allow file-read-metadata)".into(),
            format!(
                "(allow file-read* {} (literal \"/bin/ps\") (literal \"/\") (literal \"/dev/null\") (literal \"/dev/random\") (literal \"/dev/urandom\"))",
                reads.iter().map(|p| format!("(subpath {})", quote(p))).collect::<Vec<_>>().join(" ")
            ),
            format!("(allow file-write* (subpath {}) (literal \"/dev/null\"))", quote(&path_str(&scratch))),
            format!("(deny file-write* (subpath {}))", quote(&path_str(&staging))),
            format!(
                "(allow process-exec {} (regex {}))",
                executable.iter().map(|p| format!("(literal {})", quote(p))).collect::<Vec<_>>().join(" "),
                quote(&format!("^{}/rea-process-token-[^/]+/reader$", pycompat::re::escape(&tmp)))
            ),
        ];
        Ok(lines.join("\n"))
    }

    fn probe_confinement(&self, h: &dyn AdapterHost) -> AR<()> {
        // Host-authored inline probe, never code supplied by target/model.
        let outside = resolve(&mkdtemp("earendel-rea-canary-").map_err(|e| match e {
            AErr::Other(_) => AErr::Rea("analysis_confinement_unavailable".into(), Value::Null),
            other => other,
        })?);
        let canary = outside.join("canary");
        let marker = outside.join("written");
        let outcome = (|| -> AR<()> {
            write_new(&canary, b"private-canary")?;
            let script = "const fs=require('node:fs'),net=require('node:net'),cp=require('node:child_process');let r={};try{fs.readFileSync(process.argv[1]);r.read=false}catch(e){r.read=['EPERM','EACCES'].includes(e.code)}try{fs.writeFileSync(process.argv[2],'bad');r.write=false}catch(e){r.write=['EPERM','EACCES'].includes(e.code)}r.exec=['EPERM','EACCES'].includes(cp.spawnSync('/bin/sh',['-c','exit 0']).error?.code);let s=net.connect({host:'127.0.0.1',port:9});s.on('connect',()=>{r.network=false;s.destroy();console.log(JSON.stringify(r))});s.on('error',e=>{r.network=['EPERM','EACCES'].includes(e.code);console.log(JSON.stringify(r))});";
            let node = path_str(self.state().node.as_ref().unwrap());
            let result = self.run_raw(h, vec![node, "-e".into(), script.into(), path_str(&canary), path_str(&marker)], "probe", 10.0)?;
            let proof = pyjson::loads(&result).map_err(|_| AErr::Rea("analysis_confinement_unavailable".into(), Value::Null))?;
            let expected = json!({"read": true, "write": true, "exec": true, "network": true});
            if !proof.eq_value(&expected) || std::fs::read(&canary).map_err(os_error)? != b"private-canary" || marker.exists() {
                return rea("analysis_confinement_unavailable");
            }
            let policy = self.policy()?;
            self.state().confinement_proof = json!({"confirmed": true, "checks": expected,
                "policy_sha256": sha(policy.as_bytes()), "network_allowed": false, "target_executed": false});
            Ok(())
        })();
        if outside.file_name().is_some_and(|n| n.to_string_lossy().starts_with("earendel-rea-canary-")) && canary.is_file() {
            let _ = std::fs::remove_dir_all(&outside);
        }
        match outcome {
            Ok(()) => Ok(()),
            Err(AErr::Rea(r, d)) => Err(AErr::Rea(r, d)),
            Err(AErr::Other(e)) if e.is("OSError") || e.is("ValueError") => rea("analysis_confinement_unavailable"),
            Err(e) => Err(e),
        }
    }

    /// Kernel queries are scoped to already verified job identities. Spawning
    /// global ps made snapshots stale before brief detached workers could be
    /// identified; UID/run-token/executable checks remain unchanged.
    fn inventory(&self) -> AR<()> {
        let (owned, allowed, scratch) = {
            let st = self.state();
            (st.owned.clone(), st.allowed.clone(), st.scratch.clone())
        };
        let mut own: Vec<i32> = owned.iter().filter(|(_, row)| same(row)).map(|(pid, _)| *pid).collect();
        let mut frontier = own.clone();
        frontier.sort();
        let reader_prefix = scratch.map(|s| format!("{}/rea-process-token-", path_str(&s.join("tmp")))).unwrap_or_default();
        for _ in 0..8 {
            let mut discovered = Vec::new();
            for parent in &frontier {
                let row = self.state().owned.iter().find(|(p, _)| p == parent).map(|(_, r)| r.clone());
                if !row.as_ref().is_some_and(same) {
                    continue;
                }
                for pid in child_pids(*parent)? {
                    if own.contains(&pid) {
                        continue;
                    }
                    let Some(identity) = identity(pid) else { continue };
                    if identity["uid"] != getuid() || identity["ppid"] != *parent {
                        continue;
                    }
                    let executable = identity["executable"].as_str().unwrap_or("");
                    let reader = !reader_prefix.is_empty() && executable.starts_with(&reader_prefix) && executable.ends_with("/reader");
                    if allowed.iter().any(|a| a == executable) || reader {
                        let mut st = self.state();
                        if let Some(slot) = st.owned.iter_mut().find(|(p, _)| *p == pid) {
                            slot.1 = identity;
                        } else {
                            st.owned.push((pid, identity));
                        }
                        own.push(pid);
                        discovered.push(pid);
                    }
                }
            }
            if discovered.is_empty() {
                break;
            }
            frontier = discovered;
        }
        Ok(())
    }

    fn own(&self, pid: i32, row: Value) {
        let mut st = self.state();
        if let Some(slot) = st.owned.iter_mut().find(|(p, _)| *p == pid) {
            slot.1 = row;
        } else {
            st.owned.push((pid, row));
        }
    }

    fn owned_row(&self, pid: i32) -> Option<Value> {
        self.state().owned.iter().find(|(p, _)| *p == pid).map(|(_, r)| r.clone())
    }

    fn cleanup(&self, process: Option<&Child>, interrupted: bool) -> AR<()> {
        if process.is_some() {
            self.inventory()?;
        }
        // Cooperative CLI shutdown must get its upstream worker cleanup window.
        if let Some(process) = process.filter(|p| interrupted && p.returncode().is_none()) {
            let previous = self.owned_row(process.pid);
            let current = identity(process.pid);
            let allowed = self.state().allowed.clone();
            match (&current, &previous) {
                (Some(c), Some(p))
                    if c["run_token"] == p["run_token"]
                        && c["uid"] == getuid()
                        && c["executable"].as_str().is_some_and(|e| allowed.iter().any(|a| a == e) || e == SANDBOX_EXEC) =>
                {
                    self.own(process.pid, c.clone());
                    kill(process.pid, libc::SIGINT);
                }
                _ if process.returncode().is_none() && current.is_some() => return rea("cleanup_unconfirmed"),
                _ => {}
            }
            let stop_at = Instant::now() + Duration::from_secs(1);
            while process.returncode().is_none() && Instant::now() < stop_at {
                self.inventory()?;
                std::thread::sleep(Duration::from_millis(25));
            }
        }
        for signal in [libc::SIGTERM, libc::SIGKILL] {
            let rows: Vec<Value> = self.state().owned.iter().map(|(_, r)| r.clone()).collect();
            for row in rows {
                if same(&row) {
                    kill(row["pid"].as_i64().unwrap_or(0) as i32, signal);
                }
            }
            if let Some(process) = process.filter(|p| p.returncode().is_none()) {
                if self.owned_row(process.pid).is_some_and(|r| same(&r)) {
                    kill(process.pid, signal);
                }
            }
            std::thread::sleep(Duration::from_millis(100));
        }
        if let Some(process) = process {
            let until = Instant::now() + Duration::from_secs(2);
            while process.returncode().is_none() {
                if Instant::now() >= until {
                    return rea("cleanup_unconfirmed");
                }
                std::thread::sleep(Duration::from_millis(5));
            }
        }
        let rows: Vec<Value> = self.state().owned.iter().map(|(_, r)| r.clone()).collect();
        let remaining: Vec<Value> = rows.iter().filter(|r| same(r)).cloned().collect();
        self.state().cleanup_proof = json!({"confirmed": remaining.is_empty(), "processes": rows,
            "remaining": remaining.iter().map(|r| r["pid"].clone()).collect::<Vec<_>>()});
        if !remaining.is_empty() {
            return rea("cleanup_unconfirmed");
        }
        Ok(())
    }

    /// `await _run_raw(argv, label, timeout)`: one sandboxed command, its complete stdout.
    pub fn run_raw(&self, h: &dyn AdapterHost, argv: Vec<String>, label: &str, timeout: f64) -> AR<Vec<u8>> {
        self.cancel(h)?;
        self.check_sources(h)?;
        let scratch = self.state().scratch.clone().ok_or_else(|| builtin("TypeError", "scratch is None"))?;
        let policy = scratch.join(format!("policy-{}.sb", uuid4_hex()));
        write_new(&policy, self.policy()?.as_bytes())?;
        let partial = scratch.join("records").join(format!("{label}-{}.partial", uuid4_hex()));
        let output = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .custom_flags(libc::O_NOFOLLOW)
            .mode(0o600)
            .open(&partial)
            .map_err(os_error)?;
        let output = Arc::new(Mutex::new(Some(output)));
        let started = Instant::now();
        let seen = Arc::new(AtomicUsize::new(0));
        let overflow = Arc::new(AtomicBool::new(false));
        let stderr = Arc::new(Mutex::new(Vec::<u8>::new()));
        self.cancel(h)?;
        let environment = self.environment()?;
        let mut full = vec![SANDBOX_EXEC.to_string(), "-f".into(), path_str(&policy)];
        full.extend(argv.iter().cloned());
        let (out_r, out_w) = cloexec_pipe()?;
        let (err_r, err_w) = cloexec_pipe()?;
        let args: Vec<CString> = full.iter().map(|a| CString::new(a.as_str())).collect::<Result<_, _>>().map_err(|_| builtin("ValueError", "embedded null byte"))?;
        let envp: Vec<CString> =
            environment.iter().map(|(k, v)| CString::new(format!("{k}={v}"))).collect::<Result<_, _>>().map_err(|_| builtin("ValueError", "embedded null byte"))?;
        let cwd = cstring(&scratch)?;
        // SAFETY: descriptor 0 of this process, borrowed only for the spawn (stdin=None inherits it).
        let stdin_fd = unsafe { std::os::fd::BorrowedFd::borrow_raw(0) };
        let stdin = if rustix::io::fcntl_getfd(stdin_fd).is_ok() { earendel_sandbox::ffi::Stdin::Fd(stdin_fd) } else { earendel_sandbox::ffi::Stdin::DevNull };
        let spec = earendel_sandbox::ffi::Spawn {
            path: c"/usr/bin/sandbox-exec",
            argv: &args,
            envp: &envp,
            cwd: Some(&cwd),
            stdin,
            stdout: out_w.as_fd(),
            stderr: err_w.as_fd(),
            inherit: &[],
            new_session: true,
            limits: None,
        };
        let pid = earendel_sandbox::ffi::spawn(&spec).map_err(os_error)?;
        drop(out_w);
        drop(err_w);
        let process = Arc::new(Child { pid, code: Mutex::new(None) });
        *self.active.lock().unwrap() = Some(process.clone());
        if let Some(row) = identity(pid) {
            // sandbox-exec execs Node; refresh once after that transition.
            self.own(pid, row);
        }
        let drain_out = {
            let (seen, overflow, output) = (seen.clone(), overflow.clone(), output.clone());
            std::thread::spawn(move || {
                let mut reader = std::fs::File::from(out_r);
                let mut chunk = vec![0u8; 65536];
                loop {
                    match reader.read(&mut chunk) {
                        Ok(0) | Err(_) => break,
                        Ok(n) => {
                            let total = seen.fetch_add(n, Ordering::SeqCst) + n;
                            if total <= MAX_EVIDENCE_BYTES {
                                if let Some(f) = output.lock().unwrap().as_mut() {
                                    let _ = f.write_all(&chunk[..n]);
                                }
                            } else {
                                overflow.store(true, Ordering::SeqCst);
                            }
                        }
                    }
                }
            })
        };
        let drain_err = {
            let stderr = stderr.clone();
            std::thread::spawn(move || {
                let mut reader = std::fs::File::from(err_r);
                let mut chunk = vec![0u8; 4096];
                loop {
                    match reader.read(&mut chunk) {
                        Ok(0) | Err(_) => break,
                        Ok(n) => {
                            let mut e = stderr.lock().unwrap();
                            let room = 32768usize.saturating_sub(e.len());
                            e.extend_from_slice(&chunk[..n.min(room)]);
                        }
                    }
                }
            })
        };
        let result = self.supervise(h, &process, &argv, label, timeout, started, &partial, &output, &seen, &overflow, &stderr, drain_out, drain_err);
        // finally
        if process.returncode().is_none() {
            let _ = self.cleanup(Some(&process), true);
        }
        *self.active.lock().unwrap() = None;
        result
    }

    #[allow(clippy::too_many_arguments)]
    fn supervise(
        &self,
        h: &dyn AdapterHost,
        process: &Arc<Child>,
        argv: &[String],
        label: &str,
        timeout: f64,
        started: Instant,
        partial: &Path,
        output: &Arc<Mutex<Option<std::fs::File>>>,
        seen: &Arc<AtomicUsize>,
        overflow: &Arc<AtomicBool>,
        stderr: &Arc<Mutex<Vec<u8>>>,
        drain_out: std::thread::JoinHandle<()>,
        drain_err: std::thread::JoinHandle<()>,
    ) -> AR<Vec<u8>> {
        let deadline = self.state().deadline;
        let command_deadline = deadline.min(started + Duration::from_secs_f64(timeout.max(0.0)));
        let mut reason: Option<&str> = None;
        while process.returncode().is_none() {
            if let Some(row) = identity(process.pid) {
                if row["executable"].as_str().is_some_and(|e| self.state().allowed.iter().any(|a| a == e)) {
                    self.own(process.pid, row);
                }
            }
            self.inventory()?;
            if overflow.load(Ordering::SeqCst) {
                reason = Some("analysis_resource_limit");
                break;
            }
            if h.cancel_is_set()? {
                reason = Some("cancelled");
                break;
            }
            if h.interrupted() {
                // asyncio.CancelledError at the await: shielded cleanup, then the error.
                self.cleanup(Some(process), true)?;
                return Err(AErr::Cancelled);
            }
            if Instant::now() >= command_deadline {
                reason = Some("deadline");
                break;
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        self.cleanup(Some(process), reason.is_some())?;
        let until = Instant::now() + Duration::from_secs(2);
        for drain in [drain_out, drain_err] {
            while !drain.is_finished() {
                if Instant::now() >= until {
                    return Err(builtin("TimeoutError", ""));
                }
                std::thread::sleep(Duration::from_millis(5));
            }
            let _ = drain.join();
        }
        if overflow.load(Ordering::SeqCst) {
            reason = Some("analysis_resource_limit");
        }
        let code = process.returncode();
        let stderr_bytes = stderr.lock().unwrap().clone();
        if code.is_some_and(|c| c != 0) && reason.is_none() {
            reason = Some(if code == Some(71) && stderr_bytes.starts_with(b"sandbox-exec: sandbox_apply:") {
                "analysis_confinement_unavailable"
            } else {
                "analysis_failed"
            });
        }
        let duration = (started.elapsed().as_secs_f64() * 1000.0).round_ties_even() / 1000.0;
        let seen = seen.load(Ordering::SeqCst);
        if let Some(reason) = reason {
            if let Some(f) = output.lock().unwrap().as_mut() {
                let _ = f.flush();
            }
            let failed = std::fs::read(partial).map_err(os_error)?;
            self.state().records.push(json!({"command": label, "argv": argv, "exit_code": code,
                "duration_seconds": duration, "bytes": seen, "sha256": sha(&failed), "path": path_str(partial),
                "complete": false, "reason": reason, "stderr_sha256": sha(&stderr_bytes), "stdout_limit": MAX_EVIDENCE_BYTES,
                "timeout_seconds": timeout_value(timeout)}));
            return Err(AErr::Rea(reason.into(), json!({"exit": code, "stderr": String::from_utf8_lossy(&stderr_bytes),
                                                       "output_path": path_str(partial)})));
        }
        if let Some(f) = output.lock().unwrap().take() {
            let _ = f.sync_all();
        }
        let payload = read_limited(partial, MAX_EVIDENCE_BYTES)?;
        {
            let mut st = self.state();
            st.total += payload.len();
            if st.total + st.inputs_total > MAX_TOTAL_BYTES {
                return rea("analysis_resource_limit");
            }
        }
        self.cancel(h)?;
        self.check_sources(h)?;
        self.state().records.push(json!({"command": label, "argv": argv, "exit_code": code,
            "duration_seconds": duration, "bytes": payload.len(), "sha256": sha(&payload),
            "path": path_str(partial), "stderr_sha256": sha(&stderr_bytes),
            "stdout_limit": MAX_EVIDENCE_BYTES, "timeout_seconds": timeout_value(timeout)}));
        Ok(payload)
    }

    fn call(&self, h: &dyn AdapterHost, command: &str, args: Vec<String>, label: &str, parent: Option<&Value>) -> AR<Value> {
        self.prepare(h)?;
        self.cancel(h)?;
        let (node, cli, staging, scratch) = {
            let st = self.state();
            (path_str(st.node.as_ref().unwrap()), path_str(st.cli.as_ref().unwrap()), path_str(st.staging.as_ref().unwrap()), st.scratch.clone().unwrap())
        };
        let mut argv = vec![node, "--max-old-space-size=512".into(), cli, command.into()];
        argv.extend(args);
        argv.push("--json".into());
        let raw = self.run_raw(h, argv, label, 120.0)?;
        let invalid = || AErr::Rea("invalid_evidence".into(), Value::Null);
        // json.loads; values JSON cannot carry (NaN, lone surrogates) are refused here.
        pyjson::loads(&raw).map_err(|_| invalid())?;
        let evidence: Value = pyjson::decode_str(&raw).and_then(|t| serde_json::from_str(&t).ok()).ok_or_else(invalid)?;
        let Some(e) = evidence.as_object() else { return Err(invalid()) };
        if !e.get("evidence_id").is_some_and(Value::is_string)
            || !e.get("normalized_result").is_some_and(Value::is_object)
            || pyv::truthy(e.get("error").unwrap_or(&Value::Null))
            || !pyv::truthy(e.get("operation").unwrap_or(&Value::Null))
            || !e.contains_key("subject")
            || !e.contains_key("provider")
        {
            return Err(invalid());
        }
        if let Some(parent) = parent {
            let parameters = e.get("parameters").cloned().unwrap_or(Value::Null);
            let parameters = if pyv::truthy(&parameters) { parameters } else { json!({}) };
            if label == "view" {
                let Some(p) = parameters.as_object() else { return Err(builtin("AttributeError", "")) };
                if !pyv::eq(p.get("parent_evidence_id").unwrap_or(&Value::Null), &parent["evidence_id"]) {
                    return Err(invalid());
                }
            }
        } else {
            let serialized = Dumps::new().dumps(e.get("subject").unwrap_or(&Value::Null)) + &Dumps::new().dumps(e.get("parameters").unwrap_or(&Value::Null));
            if !serialized.contains(&staging) {
                return Err(invalid());
            }
        }
        let complete = scratch.join("records").join(format!("{label}.json"));
        let mut st = self.state();
        let current = st.records.last_mut().unwrap();
        std::fs::rename(current["path"].as_str().unwrap(), &complete).map_err(os_error)?;
        current["path"] = json!(path_str(&complete));
        current["evidence_id"] = e["evidence_id"].clone();
        current["complete"] = json!(true);
        st.evidence.insert(label.into(), evidence.clone());
        if let Some(slot) = st.raw_records.iter_mut().find(|(k, _)| k == label) {
            slot.1 = raw;
        } else {
            st.raw_records.push((label.into(), raw));
        }
        Ok(evidence)
    }

    pub fn analyze(&self, h: &dyn AdapterHost) -> AR<Value> {
        self.prepare(h)?;
        let (staging, deadline) = {
            let st = self.state();
            (path_str(st.staging.as_ref().unwrap()), st.deadline)
        };
        let left = deadline.saturating_duration_since(Instant::now()).as_secs_f64();
        let ms = 120000i64.min(1i64.max((left * 1000.0) as i64));
        self.call(h, "analyze-javascript-application", vec![staging, "--max-heap-mb".into(), "512".into(), "--analysis-timeout-ms".into(), ms.to_string()], "application", None)
    }

    fn application(&self, application: &Value) -> AR<()> {
        let stored = self.state().evidence.get("application").cloned().unwrap_or(Value::Null);
        if canonical(application) != canonical(&stored) {
            return rea("invalid_evidence");
        }
        Ok(())
    }

    fn input(&self, path: &Path, value: &Value) -> AR<()> {
        let payload = canonical(value);
        {
            let mut st = self.state();
            st.inputs_total += payload.len();
            if st.inputs_total + st.total > MAX_TOTAL_BYTES {
                return rea("analysis_resource_limit");
            }
        }
        write_new(path, &payload)
    }

    fn inputs_dir(&self) -> AR<PathBuf> {
        self.state().scratch.clone().map(|s| s.join("inputs")).ok_or_else(|| builtin("TypeError", "unsupported operand type(s) for /: 'NoneType' and 'str'"))
    }

    pub fn view(&self, h: &dyn AdapterHost, application: &Value) -> AR<Value> {
        self.application(application)?;
        let path = self.inputs_dir()?.join(format!("view-{}.json", uuid4_hex()));
        self.input(&path, &json!({"source": {"kind": "inline", "evidence": application}, "view": {"kind": "summary"}}))?;
        self.call(h, "inspect-analysis-view", vec![path_str(&path)], "view", Some(application))
    }

    pub fn trace(&self, h: &dyn AdapterHost, application: &Value, seed: &Value) -> AR<Value> {
        self.application(application)?;
        let kinds = ["node-id", "route", "string", "channel", "module", "native-export", "api"];
        let ok = pyv::key_set_is(seed, &["kind", "value", "match", "case_sensitive"])
            && seed["kind"].as_str().is_some_and(|k| kinds.contains(&k))
            && seed["value"].as_str().is_some_and(|v| v.chars().count() <= 512)
            && seed["match"].as_str().is_some_and(|m| m == "exact" || m == "contains")
            && seed["case_sensitive"].is_boolean();
        if !ok {
            return rea("feature_not_found");
        }
        let path = self.inputs_dir()?.join(format!("trace-{}.json", uuid4_hex()));
        self.input(&path, &json!({"application": application, "seed": seed, "direction": "both"}))?;
        self.call(h, "trace-application-feature", vec![path_str(&path)], "trace", Some(application))
    }

    pub fn read_record(&self, label: &str) -> AR<Vec<u8>> {
        let st = self.state();
        let raw = st.raw_records.iter().find(|(k, _)| k == label).map(|(_, v)| v.clone());
        let row = st.records.iter().rev().find(|r| r["command"] == label);
        match (raw, row) {
            (Some(raw), Some(row)) if row["sha256"] == sha(&raw).as_str() => Ok(raw),
            _ => rea("invalid_evidence"),
        }
    }

    pub fn close(&self) -> AR<()> {
        if self.state().closed {
            return Ok(());
        }
        let active = self.active();
        if let Some(process) = active {
            self.cleanup(Some(&process), true)?;
        } else if !self.state().owned.is_empty() {
            self.cleanup(None, false)?;
        } else {
            self.state().cleanup_proof = json!({"confirmed": true, "processes": [], "remaining": []});
        }
        let (scratch, owner, confirmed) = {
            let st = self.state();
            (st.scratch.clone(), st.owner.clone(), st.cleanup_proof["confirmed"] == true)
        };
        if let Some(scratch) = scratch.filter(|s| s.exists()) {
            if Some(read_limited(&scratch.join(".owner.json"), MAX_TOTAL_BYTES)?) != owner || !confirmed {
                return rea("cleanup_unconfirmed");
            }
            // staged dirs were read-only. Unique marker + process check precede removal.
            let mut directories = Vec::new();
            collect_dirs(&scratch, &mut directories);
            for directory in &directories {
                std::fs::set_permissions(directory, std::fs::Permissions::from_mode(0o700)).map_err(os_error)?;
            }
            std::fs::remove_dir_all(&scratch).map_err(os_error)?;
        }
        self.state().closed = true;
        Ok(())
    }
}

/// A pipe whose ends are close-on-exec (Darwin has no pipe2; spawn also closes undeclared fds).
fn cloexec_pipe() -> AR<(OwnedFd, OwnedFd)> {
    let (r, w) = rustix::pipe::pipe().map_err(|e| os_error(e.into()))?;
    for fd in [&r, &w] {
        rustix::io::fcntl_setfd(fd, rustix::io::FdFlags::CLOEXEC).map_err(|e| os_error(e.into()))?;
    }
    Ok((r, w))
}

fn timeout_value(timeout: f64) -> Value {
    if timeout.fract() == 0.0 {
        json!(timeout as i64)
    } else {
        json!(timeout)
    }
}

enum Check {
    Rea(AErr),
    Missing,
    Other(AErr),
}

/// `tool_root.rglob('*')` (3.12: directory symlinks not followed), keeping files and symlinks.
fn walk(root: &Path, dir: &Path, out: &mut Vec<String>) {
    let Ok(entries) = std::fs::read_dir(dir) else { return };
    for entry in entries.flatten() {
        let path = entry.path();
        let Ok(kind) = entry.file_type() else { continue };
        if path.is_file() || kind.is_symlink() {
            if let Ok(relative) = path.strip_prefix(root) {
                out.push(relative.components().map(|c| c.as_os_str().to_string_lossy().to_string()).collect::<Vec<_>>().join("/"));
            }
        }
        if kind.is_dir() {
            walk(root, &path, out);
        }
    }
}

/// Every directory under `top` (top first), not following symlinks.
fn collect_dirs(top: &Path, out: &mut Vec<PathBuf>) {
    out.push(top.to_path_buf());
    let Ok(entries) = std::fs::read_dir(top) else { return };
    for entry in entries.flatten() {
        if entry.file_type().is_ok_and(|k| k.is_dir()) {
            collect_dirs(&entry.path(), out);
        }
    }
}

#[allow(dead_code)]
fn components_ok(p: &Path) -> bool {
    p.components().all(|c| matches!(c, Component::Normal(_)))
}

// ---- bridge ----------------------------------------------------------------------------------------

pub mod py;

pub fn bridge(function: &str, p: &Value, state: &Value) -> Result<Value, String> {
    py::bridge(function, p, state)
}

pub fn register() {
    py::register();
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A folder outside ASCII is named as itself in the reader's policy (SBPL has no \u escape).
    #[test]
    fn the_readers_policy_names_a_folder_with_an_accent_as_itself() {
        assert_eq!(quote("/Users/josè/Progetti/caffè"), "\"/Users/josè/Progetti/caffè\"");
        assert_eq!(quote("^/tmp/a\\.b$"), "\"^/tmp/a\\\\.b$\"");
    }

    #[test]
    fn own_process_identity_has_run_token() {
        // SAFETY: getpid has no preconditions.
        let pid = unsafe { libc::getpid() };
        let row = identity(pid).unwrap();
        assert_eq!(row["pid"], pid);
        assert_eq!(row["uid"], getuid());
        assert!(row["run_token"][0].as_u64().unwrap() > 0);
        assert!(same(&row));
    }

    #[test]
    fn posix_paths_follow_purepath() {
        assert_eq!(posix_str("a//b/./c/"), "a/b/c");
        assert_eq!(posix_str("./x"), "x");
        assert_eq!(posix_parts("a/../b").1, vec!["a", "..", "b"]);
    }

    #[test]
    fn job_ids_are_bounded() {
        assert!(ReaAdapter::new(&json!("adapter-test"), None, Some("/tmp".into())).is_ok());
        assert!(matches!(ReaAdapter::new(&json!("bad id"), None, None), Err(AErr::Rea(r, _)) if r == "invalid_job_id"));
    }
}

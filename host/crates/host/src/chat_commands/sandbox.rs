//! `ChatSandbox`: the per-chat folder. Inputs in `build/in`, outputs in `build/out`, commands
//! run in `build/` through the chat's [`CommandWorkspace`].

use super::{safe_name, ChatError};
use earendel_sandbox::sweep::py_realpath;
use rustix::fs::{AtFlags, FileType, Mode, OFlags};
use serde_json::{json, Value};
use std::io::Read;
use std::os::fd::OwnedFd;
use std::os::unix::ffi::OsStrExt;
use std::path::{Path, PathBuf};

/// `[(safe name, bytes)]` of the files read from out/.
pub type Outputs = Vec<(String, Vec<u8>)>;

/// The workspace a chat sandbox drives: `developer_workspace.Workspace` (Python, in the bridge)
/// or `earendel_sandbox::Workspace` (the host).
pub trait CommandWorkspace {
    /// What `cancel_event` is for this workspace.
    type Cancel;
    /// `workspace.root`: the resolved root.
    fn root(&self) -> Result<PathBuf, ChatError>;
    /// `await workspace.run_command(argv, cancel_event=…, timeout=…, cwd=…, file_limit=…)`.
    fn run_command(&self, argv: &[String], cancel: Option<&Self::Cancel>, timeout: f64, cwd: &str, file_limit: u64) -> Result<Value, ChatError>;
}

/// The host's workspace (S2). Its `run_command` needs `&mut`, so it sits behind a lock.
impl CommandWorkspace for std::sync::Mutex<earendel_sandbox::Workspace> {
    type Cancel = earendel_sandbox::exec::Event;

    fn root(&self) -> Result<PathBuf, ChatError> {
        Ok(self.lock().unwrap_or_else(|e| e.into_inner()).root().to_path_buf())
    }

    fn run_command(&self, argv: &[String], cancel: Option<&Self::Cancel>, timeout: f64, cwd: &str, file_limit: u64) -> Result<Value, ChatError> {
        use earendel_sandbox::runs::{Argv, Input};
        let mut workspace = self.lock().unwrap_or_else(|e| e.into_inner());
        workspace
            .run_command(&Argv::Strings(argv.to_vec()), cancel, timeout, cwd, Some(file_limit as i128), &Input::None)
            .map(|report| report.to_json())
            .map_err(|error| match error {
                earendel_sandbox::workspace::Error::Os(errno) => ChatError::Os(format!("[Errno {errno}]")),
                other => ChatError::Value(other.to_string()),
            })
    }
}

/// `read_outputs` limits (module constants; tests patch `MAX_TOTAL_OUTPUT_BYTES`).
#[derive(Debug, Clone, Copy)]
pub struct Limits {
    pub max_outputs: usize,
    pub max_file: u64,
    pub max_total: u64,
}

impl Default for Limits {
    fn default() -> Self {
        Limits { max_outputs: super::MAX_OUTPUTS, max_file: super::MAX_OUTPUT_FILE_BYTES, max_total: super::MAX_TOTAL_OUTPUT_BYTES }
    }
}

fn os(error: impl std::fmt::Display) -> ChatError {
    ChatError::Os(error.to_string())
}

fn unsafe_sandbox() -> ChatError {
    ChatError::Value("unsafe_chat_sandbox".into())
}

fn path_text(path: &Path) -> String {
    path.to_string_lossy().to_string()
}

/// `Path.is_symlink()` (errors other than "not there" propagate).
fn is_symlink(path: &Path) -> Result<bool, ChatError> {
    match std::fs::symlink_metadata(path) {
        Ok(info) => Ok(info.file_type().is_symlink()),
        Err(e) if matches!(e.raw_os_error(), Some(libc::ENOENT) | Some(libc::ENOTDIR) | Some(libc::EBADF) | Some(libc::ELOOP)) => Ok(false),
        Err(e) => Err(os(e)),
    }
}

/// A real directory at exactly this path (no symlink anywhere in it), or an error.
fn real_dir(path: &Path) -> Result<(), ChatError> {
    let info = std::fs::symlink_metadata(path).map_err(os)?;
    if !info.is_dir() || py_realpath(&path_text(path)) != path_text(path) {
        return Err(unsafe_sandbox());
    }
    Ok(())
}

/// D10 (security review L2, stricter than Python): a descriptor on the directory at exactly
/// `path`, opened component by component from `/` without following any link (so it succeeds
/// only where [`real_dir`] does). Later operations go through it with `*at` calls, so a command
/// still running that renames `build/` or swaps it for a symlink after the check cannot redirect
/// them (Python checks `realpath` and then opens `inputs / name` by path).
fn dir_fd(path: &Path) -> Result<OwnedFd, ChatError> {
    let flags = OFlags::RDONLY | OFlags::DIRECTORY | OFlags::NOFOLLOW | OFlags::CLOEXEC;
    if !path.is_absolute() {
        return Err(unsafe_sandbox());
    }
    let mut current = rustix::fs::open("/", flags, Mode::empty()).map_err(|e| os(std::io::Error::from(e)))?;
    for component in path.components() {
        match component {
            std::path::Component::RootDir => {}
            std::path::Component::Normal(name) => {
                current = rustix::fs::openat(&current, name, flags, Mode::empty()).map_err(|_| unsafe_sandbox())?;
            }
            _ => return Err(unsafe_sandbox()),
        }
    }
    Ok(current)
}

/// `Path.mkdir(mode, parents=True, exist_ok=True)`: parents with the default mode.
fn mkdir_parents(path: &Path, mode: u32) -> Result<(), ChatError> {
    use std::os::unix::fs::DirBuilderExt;
    match std::fs::DirBuilder::new().mode(mode).create(path) {
        Ok(()) => Ok(()),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            if let Some(parent) = path.parent().filter(|p| !p.as_os_str().is_empty()) {
                mkdir_parents(parent, 0o777)?;
            }
            match std::fs::DirBuilder::new().mode(mode).create(path) {
                Err(e) if !(e.kind() == std::io::ErrorKind::AlreadyExists && path.is_dir()) => Err(os(e)),
                _ => Ok(()),
            }
        }
        Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists && path.is_dir() => Ok(()),
        Err(e) => Err(os(e)),
    }
}

/// Per-chat folder: inputs in build/in, outputs in build/out, commands run in build/.
pub struct ChatSandbox<W> {
    pub workspace: W,
    pub inputs: PathBuf,
    pub outputs: PathBuf,
}

impl<W: CommandWorkspace> ChatSandbox<W> {
    /// `ChatSandbox(root)`; `open_workspace(root)` is `Workspace(root)`.
    pub fn open(root: &str, open_workspace: impl FnOnce(&str) -> Result<W, ChatError>) -> Result<Self, ChatError> {
        let root_text = crate::chat_agent::support::py_path(root);
        let root = PathBuf::from(&root_text);
        let parent = match root.parent() {
            Some(p) if !p.as_os_str().is_empty() => p.to_path_buf(),
            Some(_) => PathBuf::from("."),
            None => root.clone(),
        };
        if is_symlink(&root)? || is_symlink(&parent)? {
            return Err(unsafe_sandbox());
        }
        mkdir_parents(&root, 0o700)?;
        let workspace = open_workspace(&root_text)?;
        let base = workspace.root()?;
        let sandbox = ChatSandbox { inputs: base.join("build").join("in"), outputs: base.join("build").join("out"), workspace };
        sandbox.reset()?;
        Ok(sandbox)
    }

    /// The sandbox of a workspace that already exists (the bridge keeps the Python object).
    pub fn from_parts(workspace: W, inputs: PathBuf, outputs: PathBuf) -> Self {
        ChatSandbox { workspace, inputs, outputs }
    }

    /// Fresh in/ and out/ before every run. A previous command may have replaced them with a
    /// symlink or a file (it can write in build/); remove that, never follow it.
    pub fn reset(&self) -> Result<(), ChatError> {
        let build = self.inputs.parent().map(Path::to_path_buf).unwrap_or_default();
        real_dir(&build)?;
        // D10 (L2): removed and recreated through a no-follow descriptor on the folder's parent.
        let errno = |e: rustix::io::Errno| os(std::io::Error::from(e));
        for folder in [&self.inputs, &self.outputs] {
            let parent = dir_fd(folder.parent().unwrap_or(Path::new("/")))?;
            let name = folder.file_name().ok_or_else(unsafe_sandbox)?;
            if let Ok(info) = rustix::fs::statat(&parent, name, AtFlags::SYMLINK_NOFOLLOW) {
                if FileType::from_raw_mode(info.st_mode as _) == FileType::Directory {
                    earendel_sandbox::files::remove_tree_at(std::os::fd::AsFd::as_fd(&parent), name).map_err(errno)?;
                } else {
                    rustix::fs::unlinkat(&parent, name, AtFlags::empty()).map_err(errno)?;
                }
            }
            rustix::fs::mkdirat(&parent, name, Mode::from_raw_mode(0o700)).map_err(errno)?;
            real_dir(folder)?;
        }
        Ok(())
    }

    pub fn add_input(&self, sandbox_name: &str, data: &[u8]) -> Result<String, ChatError> {
        if safe_name(&Value::String(sandbox_name.into()), &[]) != sandbox_name {
            return Err(ChatError::Value("unsafe_input_name".into()));
        }
        real_dir(&self.inputs)?;
        // D10 (L2): created through a no-follow descriptor on in/, never by path.
        let inputs = dir_fd(&self.inputs)?;
        let flags = OFlags::WRONLY | OFlags::CREATE | OFlags::EXCL | OFlags::NOFOLLOW | OFlags::CLOEXEC;
        let handle = rustix::fs::openat(&inputs, sandbox_name, flags, Mode::from_raw_mode(0o600)).map_err(|e| os(std::io::Error::from(e)))?;
        let mut out = std::fs::File::from(handle);
        std::io::Write::write_all(&mut out, data).map_err(os)?;
        Ok(format!("in/{sandbox_name}"))
    }

    /// [(safe name, bytes)] of the regular files the command left in out/.
    ///
    /// Model-run code could leave symlinks or hard links to files outside the chat folder; the
    /// host is not sandboxed, so every file is opened without following links, through a handle
    /// on out/ itself, and must be a regular file with one link and within the size limit.
    pub fn read_outputs(&self, limits: Limits) -> Result<Vec<(String, Vec<u8>)>, ChatError> {
        read_outputs(&self.outputs, limits)
    }

    /// `await sandbox.run(command, cancel_event, timeout)`.
    pub fn run(&self, command: &str, cancel: Option<&W::Cancel>, timeout: f64, limits: Limits) -> Result<(Value, Outputs), ChatError> {
        let Ok(argv) = pycompat::shlex::split(command, false) else {
            return Ok((json!({"ok": false, "reason": "invalid_command", "exit_code": null, "stdout": "", "stderr": ""}), Vec::new()));
        };
        let result = self.workspace.run_command(&argv, cancel, timeout, "build", limits.max_file)?;
        let outputs = if earendel_core::py::truthy(earendel_core::py::get(&result, "ok")) { self.read_outputs(limits)? } else { Vec::new() };
        Ok((result, outputs))
    }
}

/// A directory entry's name as Python's `os.listdir` gives it (UTF-8 with surrogateescape):
/// code points for sorting, and a text with one U+FFFD per undecodable byte for `safe_name`
/// (which replaces it like the surrogate it stands for).
fn entry_name(raw: &[u8]) -> (Vec<u32>, String) {
    let mut units = Vec::new();
    let mut text = String::new();
    let mut rest = raw;
    while !rest.is_empty() {
        match std::str::from_utf8(rest) {
            Ok(valid) => {
                units.extend(valid.chars().map(|c| c as u32));
                text.push_str(valid);
                break;
            }
            Err(e) => {
                let (valid, bad) = rest.split_at(e.valid_up_to());
                let valid = std::str::from_utf8(valid).unwrap_or("");
                units.extend(valid.chars().map(|c| c as u32));
                text.push_str(valid);
                let skip = e.error_len().unwrap_or(bad.len());
                for &b in &bad[..skip] {
                    units.push(0xdc00 + b as u32);
                    text.push('\u{fffd}');
                }
                rest = &bad[skip..];
            }
        }
    }
    (units, text)
}

/// `ChatSandbox.read_outputs` on the folder `outputs`.
pub fn read_outputs(outputs: &Path, limits: Limits) -> Result<Vec<(String, Vec<u8>)>, ChatError> {
    let Ok(folder): Result<OwnedFd, _> =
        rustix::fs::open(outputs, OFlags::RDONLY | OFlags::DIRECTORY | OFlags::NOFOLLOW | OFlags::CLOEXEC, Mode::empty())
    else {
        return Ok(Vec::new());
    };
    if py_realpath(&path_text(outputs)) != path_text(outputs) {
        return Ok(Vec::new());
    }
    let mut entries: Vec<(Vec<u32>, String, Vec<u8>)> = Vec::new();
    for entry in rustix::fs::Dir::read_from(&folder).map_err(os)? {
        let entry = entry.map_err(os)?;
        let raw = entry.file_name().to_bytes().to_vec();
        if raw == b"." || raw == b".." {
            continue;
        }
        let (units, text) = entry_name(&raw);
        entries.push((units, text, raw));
    }
    entries.sort_by(|a, b| a.0.cmp(&b.0));
    let (mut found, mut taken, mut total): (Outputs, Vec<String>, u64) = (Vec::new(), Vec::new(), 0);
    for (_, text, raw) in entries {
        if found.len() >= limits.max_outputs {
            break;
        }
        let name = std::ffi::OsStr::from_bytes(&raw);
        // Never open a FIFO or device: opening one could block the host forever.
        match rustix::fs::statat(&folder, name, AtFlags::SYMLINK_NOFOLLOW) {
            Ok(info) if FileType::from_raw_mode(info.st_mode) == FileType::RegularFile => {}
            _ => continue,
        }
        let Ok(handle) = rustix::fs::openat(&folder, name, OFlags::RDONLY | OFlags::NOFOLLOW | OFlags::NONBLOCK | OFlags::CLOEXEC, Mode::empty())
        else {
            continue;
        };
        let info = rustix::fs::fstat(&handle).map_err(os)?;
        let size = info.st_size.max(0) as u64;
        if FileType::from_raw_mode(info.st_mode) != FileType::RegularFile
            || info.st_nlink != 1
            || size > limits.max_file
            || total + size > limits.max_total
        {
            continue;
        }
        let mut data = Vec::new();
        std::fs::File::from(handle).take(limits.max_file + 1).read_to_end(&mut data).map_err(os)?;
        let length = data.len() as u64;
        if length > limits.max_file || total + length > limits.max_total {
            continue;
        }
        total += length;
        let safe = safe_name(&Value::String(text), &taken);
        taken.push(safe.clone());
        found.push((safe, data));
    }
    Ok(found)
}

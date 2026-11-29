//! Port of `scripts/developer_projects.py`: host-only, bounded UTF-8 project snapshots; never
//! edits the selected original.
//!
//! Selection/uid/window authorization belongs to the native host caller. This module
//! accepts no planner authority, reads only the explicit root, and imports no assets
//! or dependencies implicitly. `original_unchanged` verifies admitted source bytes
//! and directory identities at the snapshot boundaries; excluded secrets are unread.
//!
//! Every file operation is descriptor-relative with `O_NOFOLLOW`, as the Python module does with
//! `dir_fd=`; the atomic publish is `renameatx_np(…, RENAME_EXCL)` (Python reaches it through
//! ctypes). [`Probes`] are the points the Python tests patch (`os.open`, `os.read`, `_write_file`,
//! `_publish`, `_check_chain`, `_scan`, `_read_file`); they exist in test builds only, and
//! production passes the empty [`Probes::default`].

use crate::resident_model::io::{self, PyExc, PyResult};
use serde_json::{json, Map, Value};
use std::ffi::CString;

/// Known binary assets are explicitly unsupported, rather than decoded or copied.
const BINARY_SUFFIXES: &[&str] = &[
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".avif", ".woff", ".woff2", ".ttf", ".otf", ".pdf", ".zip", ".gz", ".mp3", ".wav",
    ".mp4", ".mov", ".sqlite", ".db", ".wasm",
];
const CACHE_NAMES: &[&str] = &["dist", "cache", "coverage"];

/// `MAX_FILES`, `MAX_FILE_BYTES`, `MAX_SOURCE_BYTES` (from developer_workspace) and
/// `MAX_SCAN_ENTRIES = MAX_FILES * 16`.
#[derive(Debug, Clone, Copy)]
pub struct Limits {
    pub max_files: usize,
    pub max_file_bytes: usize,
    pub max_source_bytes: usize,
    pub max_scan_entries: usize,
}

impl Default for Limits {
    fn default() -> Self {
        Limits { max_files: 128, max_file_bytes: 128 * 1024, max_source_bytes: 1024 * 1024, max_scan_entries: 128 * 16 }
    }
}

/// Why an import failed: a closed reason (`ProjectImportError`), an OS error number (mapped to a
/// reason at the top, as Python's `except OSError`), or an exception from a caller's callback.
#[derive(Debug)]
pub enum ImportError {
    Reason(&'static str),
    Os(i32),
    Other(PyExc),
}

type R<T> = Result<T, ImportError>;

fn last_os() -> ImportError {
    ImportError::Os(std::io::Error::last_os_error().raw_os_error().unwrap_or(libc::EIO))
}

/// The points the Python tests patch, as hooks around the same operations. Every hook defaults
/// to doing nothing. Test builds only: production builds have no hook fields and every hook
/// point is compiled out, so no caller can inject a fault into a real import.
#[cfg(test)]
#[derive(Default)]
#[allow(clippy::type_complexity)]
pub struct Probes<'a> {
    /// Before every `os.open(name, …)`; an error replaces the open.
    pub open: Option<Box<dyn Fn(&str) -> Result<(), i32> + 'a>>,
    /// Before / after every `os.read`.
    pub before_read: Option<Box<dyn Fn() + 'a>>,
    pub after_read: Option<Box<dyn Fn() + 'a>>,
    /// Instead of `_write_file` (an OS error), and after it.
    pub write_fails: Option<Box<dyn Fn() -> Option<i32> + 'a>>,
    pub after_write: Option<Box<dyn Fn() + 'a>>,
    /// Before `_publish`; a reason replaces the publish.
    pub before_publish: Option<Box<dyn Fn() -> Option<&'static str> + 'a>>,
    pub after_check_chain: Option<Box<dyn Fn() + 'a>>,
    pub after_scan: Option<Box<dyn Fn() + 'a>>,
    /// After `_read_file(parent, name, …)` with the name.
    pub after_read_file: Option<Box<dyn Fn(&str) + 'a>>,
}

/// Production form of [`Probes`]: no hooks ([`Probes::default`] is the only value).
#[cfg(not(test))]
#[derive(Default)]
pub struct Probes<'a>(std::marker::PhantomData<&'a ()>);

/// An owned descriptor (closed on drop).
struct Fd(i32);

impl Drop for Fd {
    fn drop(&mut self) {
        // SAFETY: closing a descriptor this value owns.
        unsafe { libc::close(self.0) };
    }
}

fn cstr(name: &str) -> R<CString> {
    CString::new(name).map_err(|_| ImportError::Reason("unsafe_path"))
}

/// `(st_dev, st_ino, st_mode, st_nlink, st_size, st_mtime_ns, st_ctime_ns)`
type Identity = (i64, u64, u32, u64, i64, i128, i128);
/// `(st_dev, st_ino, S_IFMT(st_mode))`
type Node = (i64, u64, u32);

fn identity(st: &libc::stat) -> Identity {
    let ns = |s: i64, n: i64| i128::from(s) * 1_000_000_000 + i128::from(n);
    (
        i64::from(st.st_dev),
        st.st_ino,
        u32::from(st.st_mode),
        u64::from(st.st_nlink),
        st.st_size,
        ns(st.st_mtime, st.st_mtime_nsec),
        ns(st.st_ctime, st.st_ctime_nsec),
    )
}

fn node(st: &libc::stat) -> Node {
    (i64::from(st.st_dev), st.st_ino, u32::from(st.st_mode) & u32::from(libc::S_IFMT))
}

fn fstat(fd: i32) -> R<libc::stat> {
    // SAFETY: fstat fills the zeroed struct.
    let mut st: libc::stat = unsafe { std::mem::zeroed() };
    if unsafe { libc::fstat(fd, &mut st) } != 0 {
        return Err(last_os());
    }
    Ok(st)
}

/// `os.stat(name, dir_fd=parent, follow_symlinks=False)`.
fn lstat_at(parent: i32, name: &str) -> R<libc::stat> {
    let c = cstr(name)?;
    // SAFETY: fstatat with a NUL-terminated name fills the zeroed struct.
    let mut st: libc::stat = unsafe { std::mem::zeroed() };
    if unsafe { libc::fstatat(parent, c.as_ptr(), &mut st, libc::AT_SYMLINK_NOFOLLOW) } != 0 {
        return Err(last_os());
    }
    Ok(st)
}

fn is_dir(st: &libc::stat) -> bool {
    st.st_mode & libc::S_IFMT == libc::S_IFDIR
}
fn is_reg(st: &libc::stat) -> bool {
    st.st_mode & libc::S_IFMT == libc::S_IFREG
}
fn is_lnk(st: &libc::stat) -> bool {
    st.st_mode & libc::S_IFMT == libc::S_IFLNK
}

const DIR_FLAGS: i32 = libc::O_RDONLY | libc::O_DIRECTORY | libc::O_NOFOLLOW;

struct Ctx<'a> {
    cancel: &'a dyn Fn() -> PyResult<bool>,
    limits: Limits,
    #[cfg_attr(not(test), allow(dead_code))]
    probes: &'a Probes<'a>,
}

impl Ctx<'_> {
    fn cancel(&self) -> R<()> {
        if (self.cancel)().map_err(ImportError::Other)? {
            return Err(ImportError::Reason("cancelled"));
        }
        Ok(())
    }

    /// `os.open(name, flags, mode, dir_fd=parent)` (CPython adds O_CLOEXEC).
    fn open(&self, parent: Option<i32>, name: &str, flags: i32, mode: u32) -> R<Fd> {
        #[cfg(test)]
        if let Some(hook) = &self.probes.open {
            hook(name).map_err(ImportError::Os)?;
        }
        let c = cstr(name)?;
        // SAFETY: open/openat with a NUL-terminated name; the descriptor is owned by Fd.
        let fd = unsafe {
            match parent {
                Some(p) => libc::openat(p, c.as_ptr(), flags | libc::O_CLOEXEC, mode as libc::c_uint),
                None => libc::open(c.as_ptr(), flags | libc::O_CLOEXEC, mode as libc::c_uint),
            }
        };
        if fd < 0 {
            return Err(last_os());
        }
        Ok(Fd(fd))
    }
}

fn dup(fd: i32) -> R<Fd> {
    // SAFETY: dup of a valid descriptor (CPython's os.dup is non-inheritable).
    let new = unsafe { libc::fcntl(fd, libc::F_DUPFD_CLOEXEC, 0) };
    if new < 0 {
        return Err(last_os());
    }
    Ok(Fd(new))
}

/// `os.scandir(fd)` / `os.listdir(fd)`: the names (without `.`/`..`), read through a duplicate
/// that is rewound afterwards as CPython does.
fn list_names(fd: i32) -> R<Vec<String>> {
    let copy = dup(fd)?;
    // SAFETY: fdopendir takes ownership of the duplicate on success; readdir entries are read
    // before the next call; rewinddir/closedir end the stream.
    unsafe {
        let dir = libc::fdopendir(copy.0);
        if dir.is_null() {
            return Err(last_os());
        }
        std::mem::forget(copy);
        let mut names = Vec::new();
        let mut failure = None;
        loop {
            *libc::__error() = 0;
            let entry = libc::readdir(dir);
            if entry.is_null() {
                let errno = *libc::__error();
                if errno != 0 {
                    failure = Some(ImportError::Os(errno));
                }
                break;
            }
            let name = std::ffi::CStr::from_ptr((*entry).d_name.as_ptr()).to_bytes();
            if name == b"." || name == b".." {
                continue;
            }
            match std::str::from_utf8(name) {
                Ok(n) => names.push(n.to_string()),
                // Python would carry surrogate escapes; this port refuses such names.
                Err(_) => failure = failure.or(Some(ImportError::Reason("unsafe_path"))),
            }
        }
        libc::rewinddir(dir);
        libc::closedir(dir);
        match failure {
            Some(e) => Err(e),
            None => Ok(names),
        }
    }
}

/// `_absolute(path)`: `None` when the argument is not a `Path`.
fn absolute(path: Option<&str>) -> R<Vec<String>> {
    let Some(text) = path else { return Err(ImportError::Reason("unsafe_path")) };
    if !text.starts_with('/') {
        return Err(ImportError::Reason("unsafe_path"));
    }
    let parts: Vec<String> = text.split('/').filter(|p| !p.is_empty() && *p != ".").map(str::to_string).collect();
    if parts.iter().any(|p| p == "..") || parts.is_empty() || text.contains('\0') {
        return Err(ImportError::Reason("unsafe_path"));
    }
    Ok(parts)
}

/// `_directory(path)`: every ancestor held open, symlinks refused even above the root.
struct Held {
    descriptors: Vec<Fd>,
    /// `(parent fd, name, fd, node)`
    chain: Vec<(i32, String, i32, Node)>,
}

impl Held {
    fn last(&self) -> i32 {
        self.descriptors.last().map(|f| f.0).unwrap_or(-1)
    }
}

fn hold(ctx: &Ctx, parts: &[String]) -> R<Held> {
    let mut held = Held { descriptors: vec![ctx.open(None, "/", DIR_FLAGS, 0o777)?], chain: vec![] };
    for name in parts {
        let parent = held.last();
        let descriptor = ctx.open(Some(parent), name, DIR_FLAGS, 0o777)?;
        let raw = descriptor.0;
        held.descriptors.push(descriptor);
        let info = node(&fstat(raw)?);
        if node(&lstat_at(parent, name)?) != info {
            return Err(ImportError::Reason("source_changed"));
        }
        held.chain.push((parent, name.clone(), raw, info));
    }
    Ok(held)
}

#[cfg_attr(not(test), allow(unused_variables))] // ctx carries the test probes
fn check_chain(ctx: &Ctx, chain: &[(i32, String, i32, Node)]) -> R<()> {
    for (parent, name, descriptor, expected) in chain {
        if node(&fstat(*descriptor)?) != *expected || node(&lstat_at(*parent, name)?) != *expected {
            return Err(ImportError::Reason("source_changed"));
        }
    }
    #[cfg(test)]
    if let Some(hook) = &ctx.probes.after_check_chain {
        hook();
    }
    Ok(())
}

fn excluded(relative: &str, directory: bool) -> R<Option<&'static str>> {
    // _parts is pure; do not construct a Workspace or create source internals.
    match earendel_sandbox::paths::parts(relative, false) {
        Ok(_) => {}
        Err(earendel_sandbox::WorkspaceError::RestrictedFile) => return Ok(Some("restricted_file")),
        Err(_) => return Err(ImportError::Reason("unsafe_path")),
    }
    if relative.split('/').any(|piece| CACHE_NAMES.contains(&pycompat::text::casefold(piece).as_str())) {
        return Ok(Some("generated_or_cache"));
    }
    let last = relative.rsplit('/').next().unwrap_or(relative);
    if !directory && BINARY_SUFFIXES.contains(&pycompat::text::casefold(earendel_sandbox::paths::py_suffix(last)).as_str()) {
        return Ok(Some("unsupported_binary_asset"));
    }
    Ok(None)
}

fn read_file(ctx: &Ctx, parent: i32, name: &str, before: &libc::stat) -> R<Vec<u8>> {
    let descriptor = ctx.open(Some(parent), name, libc::O_RDONLY | libc::O_NOFOLLOW | libc::O_NONBLOCK, 0o777)?;
    let actual = fstat(descriptor.0)?;
    if identity(&actual) != identity(before) || !is_reg(&actual) || actual.st_nlink != 1 {
        return Err(ImportError::Reason("source_changed"));
    }
    let max = ctx.limits.max_file_bytes;
    if actual.st_size as u64 > max as u64 {
        return Err(ImportError::Reason("file_too_large"));
    }
    let mut payload = Vec::new();
    loop {
        ctx.cancel()?;
        let want = 16384.min(max + 1 - payload.len());
        #[cfg(test)]
        if let Some(hook) = &ctx.probes.before_read {
            hook();
        }
        let mut chunk = vec![0u8; want];
        // SAFETY: read into a buffer of `want` bytes.
        let got = unsafe { libc::read(descriptor.0, chunk.as_mut_ptr().cast(), want) };
        if got < 0 {
            return Err(last_os());
        }
        #[cfg(test)]
        if let Some(hook) = &ctx.probes.after_read {
            hook();
        }
        if got == 0 {
            break;
        }
        payload.extend_from_slice(&chunk[..got as usize]);
        if payload.len() > max {
            return Err(ImportError::Reason("file_too_large"));
        }
    }
    if identity(&fstat(descriptor.0)?) != identity(before) || identity(&lstat_at(parent, name)?) != identity(before) {
        return Err(ImportError::Reason("source_changed"));
    }
    if std::str::from_utf8(&payload).is_err() {
        return Err(ImportError::Reason("binary_source"));
    }
    Ok(payload)
}

fn write_file(ctx: &Ctx, root: i32, relative: &str, payload: &[u8]) -> R<()> {
    #[cfg(test)]
    if let Some(errno) = ctx.probes.write_fails.as_ref().and_then(|f| f()) {
        return Err(ImportError::Os(errno));
    }
    let parts: Vec<String> = earendel_sandbox::paths::parts(relative, false)
        .map_err(|_| ImportError::Reason("unsafe_path"))?
        .into_iter()
        .map(str::to_string)
        .collect();
    let mut descriptors = vec![dup(root)?];
    for name in &parts[..parts.len() - 1] {
        let c = cstr(name)?;
        // SAFETY: mkdirat with a NUL-terminated name.
        if unsafe { libc::mkdirat(descriptors.last().map(|f| f.0).unwrap_or(-1), c.as_ptr(), 0o700) } != 0 {
            let errno = std::io::Error::last_os_error().raw_os_error().unwrap_or(0);
            if errno != libc::EEXIST {
                return Err(ImportError::Os(errno));
            }
        }
        let next = ctx.open(descriptors.last().map(|f| f.0), name, DIR_FLAGS, 0o777)?;
        descriptors.push(next);
    }
    let file = ctx.open(
        descriptors.last().map(|f| f.0),
        &parts[parts.len() - 1],
        libc::O_WRONLY | libc::O_CREAT | libc::O_EXCL | libc::O_NOFOLLOW,
        0o600,
    )?;
    let mut written = 0;
    while written < payload.len() {
        // SAFETY: write from the payload slice.
        let n = unsafe { libc::write(file.0, payload[written..].as_ptr().cast(), payload.len() - written) };
        if n < 0 {
            return Err(last_os());
        }
        written += n as usize;
    }
    // SAFETY: fsync of an open descriptor.
    if unsafe { libc::fsync(file.0) } != 0 {
        return Err(last_os());
    }
    drop(file);
    #[cfg(test)]
    if let Some(hook) = &ctx.probes.after_write {
        hook();
    }
    Ok(())
}

#[derive(Debug, Clone, PartialEq)]
pub struct Row {
    pub path: String,
    pub bytes: usize,
    pub sha256: String,
}

type Scan = (Vec<Row>, Vec<(String, &'static str)>, Vec<(String, Identity)>);

fn scan(ctx: &Ctx, root: i32, destination: Option<i32>) -> R<Scan> {
    struct State {
        rows: Vec<Row>,
        excluded: Vec<(String, &'static str)>,
        identities: Vec<(String, Identity)>,
        keys: std::collections::HashSet<String>,
        total: usize,
        entries: usize,
    }
    fn walk(ctx: &Ctx, s: &mut State, descriptor: i32, prefix: &str, destination: Option<i32>) -> R<()> {
        ctx.cancel()?;
        let before = fstat(descriptor)?;
        s.identities.push((prefix.to_string(), identity(&before)));
        let listed = list_names(descriptor)?;
        let mut names = Vec::new();
        for name in listed {
            ctx.cancel()?;
            s.entries += 1;
            if s.entries > ctx.limits.max_scan_entries {
                return Err(ImportError::Reason("scan_limit"));
            }
            names.push(name);
        }
        names.sort();
        for name in names {
            ctx.cancel()?;
            let relative = if prefix.is_empty() { name.clone() } else { format!("{prefix}/{name}") };
            let info = lstat_at(descriptor, &name)?;
            if is_lnk(&info) {
                return Err(ImportError::Reason("unsafe_path"));
            }
            if !(is_dir(&info) || is_reg(&info)) {
                return Err(ImportError::Reason("nonregular_file"));
            }
            if is_reg(&info) && info.st_nlink != 1 {
                return Err(ImportError::Reason("hardlinked_file"));
            }
            if let Some(reason) = excluded(&relative, is_dir(&info))? {
                s.excluded.push((relative, reason));
                continue;
            }
            // One file over the per-file limit (a lock file, a generated bundle) is left out and
            // counted, not a refusal of the whole folder (audit 2026-11-29). A file that grows
            // while it is read is still refused by `read_file`.
            if is_reg(&info) && info.st_size as u64 > ctx.limits.max_file_bytes as u64 {
                s.excluded.push((relative, "too_large"));
                continue;
            }
            let key = pycompat::text::casefold(&pycompat::text::nfc(&relative));
            if !s.keys.insert(key) {
                return Err(ImportError::Reason("path_alias"));
            }
            s.identities.push((relative.clone(), identity(&info)));
            if is_dir(&info) {
                let child = ctx.open(Some(descriptor), &name, DIR_FLAGS, 0o777)?;
                if identity(&fstat(child.0)?) != identity(&info) {
                    return Err(ImportError::Reason("source_changed"));
                }
                walk(ctx, s, child.0, &relative, destination)?;
                if identity(&lstat_at(descriptor, &name)?) != identity(&info) {
                    return Err(ImportError::Reason("source_changed"));
                }
            } else {
                if s.rows.len() >= ctx.limits.max_files {
                    return Err(ImportError::Reason("source_limit"));
                }
                let payload = read_file(ctx, descriptor, &name, &info)?;
                #[cfg(test)]
                if let Some(hook) = &ctx.probes.after_read_file {
                    hook(&name);
                }
                s.total += payload.len();
                if s.total > ctx.limits.max_source_bytes {
                    return Err(ImportError::Reason("source_limit"));
                }
                s.rows.push(Row { path: relative.clone(), bytes: payload.len(), sha256: pycompat::text::sha256_hex(&payload) });
                if let Some(d) = destination {
                    write_file(ctx, d, &relative, &payload)?;
                }
            }
        }
        if identity(&fstat(descriptor)?) != identity(&before) {
            return Err(ImportError::Reason("source_changed"));
        }
        Ok(())
    }
    let mut s = State { rows: vec![], excluded: vec![], identities: vec![], keys: Default::default(), total: 0, entries: 0 };
    walk(ctx, &mut s, root, "", destination)?;
    s.rows.sort_by(|a, b| a.path.cmp(&b.path));
    #[cfg(test)]
    if let Some(hook) = &ctx.probes.after_scan {
        hook();
    }
    Ok((s.rows, s.excluded, s.identities))
}

/// Recheck ALL recorded source identities after the final byte/hash pass.
fn check_snapshot(ctx: &Ctx, root: i32, identities: &[(String, Identity)]) -> R<()> {
    for (relative, expected) in identities {
        ctx.cancel()?;
        let mut descriptors = vec![dup(root)?];
        let actual = if relative.is_empty() {
            fstat(root)?
        } else {
            let pieces: Vec<&str> = relative.split('/').collect();
            for name in &pieces[..pieces.len() - 1] {
                let next = ctx.open(descriptors.last().map(|f| f.0), name, DIR_FLAGS, 0o777)?;
                descriptors.push(next);
            }
            lstat_at(descriptors.last().map(|f| f.0).unwrap_or(-1), pieces[pieces.len() - 1])?
        };
        if identity(&actual) != *expected {
            return Err(ImportError::Reason("source_changed"));
        }
    }
    Ok(())
}

/// FD-relative cleanup cannot follow a replaced staging directory into a root.
fn remove_contents(ctx: &Ctx, descriptor: i32) -> R<()> {
    for name in list_names(descriptor)? {
        let info = lstat_at(descriptor, &name)?;
        let c = cstr(&name)?;
        if is_dir(&info) {
            let child = ctx.open(Some(descriptor), &name, DIR_FLAGS, 0o777)?;
            remove_contents(ctx, child.0)?;
            drop(child);
            // SAFETY: unlinkat with a NUL-terminated name.
            if unsafe { libc::unlinkat(descriptor, c.as_ptr(), libc::AT_REMOVEDIR) } != 0 {
                return Err(last_os());
            }
        } else if unsafe { libc::unlinkat(descriptor, c.as_ptr(), 0) } != 0 {
            return Err(last_os());
        }
    }
    Ok(())
}

/// Atomically rename without ever replacing even an empty existing directory.
#[cfg_attr(not(test), allow(unused_variables))] // ctx carries the test probes
fn publish(ctx: &Ctx, parent: i32, temporary: &str, destination: &str) -> R<()> {
    #[cfg(test)]
    if let Some(reason) = ctx.probes.before_publish.as_ref().and_then(|f| f()) {
        return Err(ImportError::Reason(reason));
    }
    let (from, to) = (cstr(temporary)?, cstr(destination)?);
    // SAFETY: renameatx_np with NUL-terminated names relative to an open directory.
    if unsafe { libc::renameatx_np(parent, from.as_ptr(), parent, to.as_ptr(), libc::RENAME_EXCL) } != 0 {
        let code = std::io::Error::last_os_error().raw_os_error().unwrap_or(0);
        return Err(ImportError::Reason(if code == libc::EEXIST || code == libc::ENOTEMPTY { "destination_exists" } else { "publication_failed" }));
    }
    Ok(())
}

/// The import receipt.
#[derive(Debug, Clone)]
pub struct Receipt {
    pub files: Vec<Row>,
    pub excluded: Vec<(String, &'static str)>,
    pub source_fingerprint: String,
}

impl Receipt {
    pub fn to_value(&self) -> Value {
        let mut counts = Map::new();
        for (_, reason) in &self.excluded {
            let n = counts.get(*reason).and_then(Value::as_i64).unwrap_or(0);
            counts.insert(reason.to_string(), json!(n + 1));
        }
        json!({
            "files": rows_value(&self.files),
            "excluded": {"rows": self.excluded.iter().map(|(p, r)| json!({"path": p, "reason": r})).collect::<Vec<_>>(), "counts": counts},
            "source_fingerprint": self.source_fingerprint,
            "original_unchanged": true,
        })
    }
}

fn rows_value(rows: &[Row]) -> Value {
    Value::Array(rows.iter().map(|r| json!({"path": r.path, "bytes": r.bytes, "sha256": r.sha256})).collect())
}

/// Snapshot an explicitly host-selected project into a NEW controlled root.
///
/// Limits are inherited from Workspace: 128 files, 128 KiB/file, 1 MiB total;
/// traversal additionally bounds metadata to MAX_SCAN_ENTRIES. Unsupported known
/// assets, secrets, generated/cache and hidden paths are excluded without reads.
/// No supported source, invalid UTF-8, races or cancellation publish anything.
///
/// `selected_root`/`destination`: `str(path)` of the `Path` arguments (`None`: not a `Path`).
pub fn import_project(
    selected_root: Option<&str>,
    destination: Option<&str>,
    cancel: &dyn Fn() -> PyResult<bool>,
    limits: Limits,
    probes: &Probes,
) -> Result<Receipt, ImportError> {
    let ctx = Ctx { cancel, limits, probes };
    let source_parts = absolute(selected_root)?;
    let destination_parts = absolute(destination)?;
    ctx.cancel()?;
    match import_inner(&ctx, &source_parts, &destination_parts) {
        Err(ImportError::Os(errno)) => Err(ImportError::Reason(match errno {
            libc::ELOOP | libc::ENOTDIR => "unsafe_path",
            libc::ENOENT => "source_changed",
            _ => "import_io_failed",
        })),
        other => other,
    }
}

fn import_inner(ctx: &Ctx, source_parts: &[String], destination_parts: &[String]) -> R<Receipt> {
    let (name, parent_parts) = destination_parts.split_last().expect("absolute() refuses '/'");
    let source_held = hold(ctx, source_parts)?;
    let parent_held = hold(ctx, parent_parts)?;
    let (source, parent) = (source_held.last(), parent_held.last());
    let source_node = node(&fstat(source)?);
    let mut parents = vec![node(&fstat(parent)?)];
    parents.extend(parent_held.chain.iter().map(|item| item.3));
    if parents.contains(&source_node) {
        return Err(ImportError::Reason("destination_overlap"));
    }
    match lstat_at(parent, name) {
        Err(ImportError::Os(libc::ENOENT)) => {}
        Err(e) => return Err(e),
        Ok(_) => return Err(ImportError::Reason("destination_exists")),
    }
    let temporary = format!(".earendel-import-{}", io::uuid4_hex());
    let c = cstr(&temporary)?;
    // SAFETY: mkdirat with a NUL-terminated name.
    if unsafe { libc::mkdirat(parent, c.as_ptr(), 0o700) } != 0 {
        return Err(last_os());
    }
    let stage_node = node(&lstat_at(parent, &temporary)?);
    let mut stage: Option<Fd> = None;
    let mut published = false;
    let outcome = (|| -> R<Receipt> {
        stage = Some(ctx.open(Some(parent), &temporary, DIR_FLAGS, 0o777)?);
        let stage_fd = stage.as_ref().map(|f| f.0).unwrap_or(-1);
        if node(&fstat(stage_fd)?) != stage_node {
            return Err(ImportError::Reason("destination_changed"));
        }
        let (rows, excluded, identities) = scan(ctx, source, Some(stage_fd))?;
        if rows.is_empty() {
            return Err(ImportError::Reason("no_sources"));
        }
        let (check_rows, check_excluded, check_identities) = scan(ctx, source, None)?;
        let same_identities = identities.len() == check_identities.len() && identities.iter().all(|i| check_identities.contains(i));
        if rows != check_rows || excluded != check_excluded || !same_identities {
            return Err(ImportError::Reason("source_changed"));
        }
        check_snapshot(ctx, source, &identities)?;
        check_chain(ctx, &source_held.chain)?;
        check_chain(ctx, &parent_held.chain)?;
        if node(&lstat_at(parent, &temporary)?) != stage_node {
            return Err(ImportError::Reason("destination_changed"));
        }
        ctx.cancel()?;
        let fingerprint = pycompat::text::sha256_hex(pycompat::json::Dumps::new().sorted(true).compact().dumps(&rows_value(&rows)).as_bytes());
        let receipt = Receipt { files: rows, excluded, source_fingerprint: fingerprint };
        publish(ctx, parent, &temporary, name)?;
        published = true;
        Ok(receipt)
    })();
    let cleanup = (|| -> R<()> {
        if !published {
            if node(&lstat_at(parent, &temporary)?) != stage_node {
                return Err(ImportError::Reason("cleanup_failed"));
            }
            if let Some(stage) = &stage {
                remove_contents(ctx, stage.0)?;
            }
            // SAFETY: unlinkat of the staging directory name.
            if unsafe { libc::unlinkat(parent, c.as_ptr(), libc::AT_REMOVEDIR) } != 0 {
                return Err(last_os());
            }
        }
        Ok(())
    })();
    drop(stage);
    cleanup?;
    outcome
}

// ----------------------------------------------------------------------------- bridge

fn limit(state: &Value, name: &str, default: usize) -> usize {
    state[name].as_u64().map(|n| n as usize).unwrap_or(default)
}

pub fn bridge(function: &str, p: &Value, state: &Value) -> Result<Value, String> {
    io::set_bridge_mode();
    match function {
        "import_project" => {}
        // Differential probes of the pure pieces (tests/rust_port/developer_projects_diff.py).
        "_excluded" => {
            let relative = p["relative"].as_str().ok_or("relative must be a str")?;
            return Ok(match excluded(relative, earendel_core::py::truthy(&p["directory"])) {
                Ok(reason) => json!({"result": reason}),
                Err(ImportError::Reason(r)) => json!({"raise": {"kind": "ProjectImportError", "args": [r]}}),
                Err(e) => return Err(format!("{e:?}")),
            });
        }
        "_alias_key" => {
            let relative = p["relative"].as_str().ok_or("relative must be a str")?;
            return Ok(json!({"result": pycompat::text::casefold(&pycompat::text::nfc(relative))}));
        }
        _ => return Err(format!("developer_projects.{function} is not ported")),
    }
    let d = Limits::default();
    let limits = Limits {
        max_files: limit(state, "MAX_FILES", d.max_files),
        max_file_bytes: limit(state, "MAX_FILE_BYTES", d.max_file_bytes),
        max_source_bytes: limit(state, "MAX_SOURCE_BYTES", d.max_source_bytes),
        max_scan_entries: limit(state, "MAX_SCAN_ENTRIES", d.max_scan_entries),
    };
    let event = earendel_core::rpc::PyObject::from_value(&p["cancel_event"]);
    let cancel = || -> PyResult<bool> {
        match &event {
            None => Ok(false),
            Some(h) => match h.invoke(vec![], Map::new()) {
                Err(e) => Err(PyExc::from_callback(e)),
                Ok(v) if v.get("raise").is_some() => {
                    let mut e = PyExc::new("Exception", "");
                    e.object = Some(v["raise"].clone());
                    Err(e)
                },
                Ok(v) => Ok(earendel_core::py::truthy(&v["ok"])),
            },
        }
    };
    let root = p["selected_root"]["path"].as_str();
    let destination = p["destination"]["path"].as_str();
    for path in [root, destination].into_iter().flatten() {
        io::guard_path(std::path::Path::new(path)).map_err(|e| e.message.clone())?;
    }
    Ok(match import_project(root, destination, &cancel, limits, &Probes::default()) {
        Ok(receipt) => json!({"result": receipt.to_value()}),
        Err(ImportError::Reason(reason)) => json!({"raise": {"kind": "ProjectImportError", "args": [reason]}}),
        Err(ImportError::Os(errno)) => json!({"raise": PyExc::os(i64::from(errno), None).to_value()}),
        Err(ImportError::Other(e)) => json!({"raise": e.to_value()}),
    })
}

#[cfg(test)]
mod tests;

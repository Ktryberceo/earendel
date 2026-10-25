//! Paths as Python's `pathlib`/`os.path` see them (CPython 3.12, POSIX): bytes on disk, `str`
//! with surrogate escapes in Python ([`units`], [`value`], [`bytes`]), `PurePosixPath`
//! normalisation ([`pure`]), `Path.resolve()` ([`resolve`]: `posixpath.realpath` plus the
//! symlink-loop `RuntimeError`), `Path.home()`, and `OSError` as Python builds it ([`os_error`]).

use crate::developer_review_v2::PyFail;
use crate::jobs_host::{JobError, JR};
use earendel_core::developer_context::pyobj;
use serde_json::Value;
use std::collections::HashMap;
use std::ffi::OsStr;
use std::os::unix::ffi::{OsStrExt, OsStringExt};

/// `os.fsdecode(b)`: UTF-8 with `surrogateescape` (each undecodable byte → U+DC80 + byte).
pub fn units(b: &[u8]) -> Vec<u32> {
    let mut out = Vec::with_capacity(b.len());
    let mut rest = b;
    loop {
        match std::str::from_utf8(rest) {
            Ok(text) => {
                out.extend(text.chars().map(|c| c as u32));
                return out;
            }
            Err(error) => {
                let good = error.valid_up_to();
                out.extend(std::str::from_utf8(&rest[..good]).unwrap_or("").chars().map(|c| c as u32));
                let bad = error.error_len().unwrap_or(rest.len() - good);
                out.extend(rest[good..good + bad].iter().map(|&byte| 0xdc00 + byte as u32));
                rest = &rest[good + bad..];
            }
        }
    }
}

/// The Python `str` of a path (tagged when it holds surrogate escapes).
pub fn value(b: &[u8]) -> Value {
    pyobj::units_value(units(b))
}

/// `os.fsencode(s)` of a Python `str` value.
pub fn bytes(v: &Value) -> JR<Vec<u8>> {
    let Some(text) = pyobj::py_str(v) else {
        return Err(JobError::raise("TypeError", format!("expected str, bytes or os.PathLike object, not {}", pyobj::type_name(v))));
    };
    let mut out = Vec::new();
    for unit in text.units() {
        match unit {
            0xdc80..=0xdcff => out.push((unit - 0xdc00) as u8),
            _ => match char::from_u32(unit) {
                Some(c) => {
                    let mut buffer = [0u8; 4];
                    out.extend_from_slice(c.encode_utf8(&mut buffer).as_bytes());
                }
                None => return Err(unicode_encode_error()),
            },
        }
    }
    Ok(out)
}

fn unicode_encode_error() -> JobError {
    error(&["UnicodeEncodeError", "UnicodeError", "ValueError", "Exception", "BaseException"], "'utf-8' codec can't encode character: surrogates not allowed")
}

fn error(kinds: &[&str], message: &str) -> JobError {
    JobError { fail: PyFail::Callback { kinds: kinds.iter().map(|k| k.to_string()).collect(), message: message.to_string(), id: None }, attrs: Box::default() }
}

/// `str(PurePosixPath(p))`
pub fn pure(p: &[u8]) -> Vec<u8> {
    if p.is_empty() {
        return b".".to_vec();
    }
    let root: &[u8] = if p.starts_with(b"//") && !p.starts_with(b"///") {
        b"//"
    } else if p.starts_with(b"/") {
        b"/"
    } else {
        b""
    };
    let parts: Vec<&[u8]> = p.split(|&c| c == b'/').filter(|part| !part.is_empty() && *part != b".").collect();
    let joined = parts.join(&b'/');
    if root.is_empty() && joined.is_empty() {
        return b".".to_vec();
    }
    [root, &joined].concat()
}

/// `PurePosixPath(p).parent` of a normalised path.
pub fn parent(p: &[u8]) -> Vec<u8> {
    let p = pure(p);
    match p.iter().rposition(|&c| c == b'/') {
        None => b".".to_vec(),
        Some(0) => b"/".to_vec(),
        Some(1) if p.starts_with(b"//") => b"//".to_vec(),
        Some(at) => p[..at].to_vec(),
    }
}

/// `Path.home()`
pub fn home() -> Vec<u8> {
    let raw = match std::env::var_os("HOME") {
        Some(home) => home.into_vec(),
        None => earendel_sandbox::ffi::password_home().unwrap_or_default().into_bytes(),
    };
    let mut end = raw.len();
    while end > 0 && raw[end - 1] == b'/' {
        end -= 1;
    }
    pure(if end == 0 { b"/" } else { &raw[..end] })
}

/// `posixpath.normpath`
pub fn normpath(p: &[u8]) -> Vec<u8> {
    if p.is_empty() {
        return b".".to_vec();
    }
    let initial = if p.starts_with(b"//") && !p.starts_with(b"///") { 2 } else if p.starts_with(b"/") { 1 } else { 0 };
    let mut out: Vec<&[u8]> = Vec::new();
    for part in p.split(|&c| c == b'/') {
        if part.is_empty() || part == b"." {
            continue;
        }
        if part != b".." || (initial == 0 && out.is_empty()) || out.last() == Some(&&b".."[..]) {
            out.push(part);
        } else if !out.is_empty() {
            out.pop();
        }
    }
    let body = out.join(&b'/');
    let result = [&b"//"[..initial], &body].concat();
    if result.is_empty() {
        b".".to_vec()
    } else {
        result
    }
}

fn split(p: &[u8]) -> (Vec<u8>, Vec<u8>) {
    let at = p.iter().rposition(|&c| c == b'/').map(|i| i + 1).unwrap_or(0);
    let (head, tail) = (p[..at].to_vec(), p[at..].to_vec());
    let trimmed = if !head.is_empty() && head.iter().any(|&c| c != b'/') {
        let mut end = head.len();
        while end > 0 && head[end - 1] == b'/' {
            end -= 1;
        }
        head[..end].to_vec()
    } else {
        head
    };
    (trimmed, tail)
}

fn join(a: &[u8], b: &[u8]) -> Vec<u8> {
    if b.starts_with(b"/") {
        return b.to_vec();
    }
    if a.is_empty() || a.ends_with(b"/") {
        return [a, b].concat();
    }
    [a, b"/", b].concat()
}

/// `posixpath._joinrealpath(path, rest, strict=False, seen)`
fn joinrealpath(mut path: Vec<u8>, rest: &[u8], seen: &mut HashMap<Vec<u8>, Option<Vec<u8>>>) -> (Vec<u8>, bool) {
    let mut rest = rest.to_vec();
    if rest.starts_with(b"/") {
        rest = rest[1..].to_vec();
        path = b"/".to_vec();
    }
    while !rest.is_empty() {
        let (name, remainder) = match rest.iter().position(|&c| c == b'/') {
            Some(at) => (rest[..at].to_vec(), rest[at + 1..].to_vec()),
            None => (rest.clone(), Vec::new()),
        };
        rest = remainder;
        if name.is_empty() || name == b"." {
            continue;
        }
        if name == b".." {
            if !path.is_empty() {
                let (head, tail) = split(&path);
                path = head;
                if tail == b".." {
                    path = join(&join(&path, b".."), b"..");
                }
            } else {
                path = b"..".to_vec();
            }
            continue;
        }
        let newpath = join(&path, &name);
        let is_link = std::fs::symlink_metadata(OsStr::from_bytes(&newpath)).map(|m| m.file_type().is_symlink()).unwrap_or(false);
        if !is_link {
            path = newpath;
            continue;
        }
        if let Some(known) = seen.get(&newpath) {
            match known {
                Some(resolved) => {
                    path = resolved.clone();
                    continue;
                }
                None => return (join(&newpath, &rest), false),
            }
        }
        seen.insert(newpath.clone(), None);
        let target = std::fs::read_link(OsStr::from_bytes(&newpath)).map(|t| t.into_os_string().into_vec()).unwrap_or_default();
        let (resolved, ok) = joinrealpath(path, &target, seen);
        if !ok {
            return (join(&resolved, &rest), false);
        }
        path = resolved.clone();
        seen.insert(newpath, Some(resolved));
    }
    (path, true)
}

/// `os.path.realpath(p)` (non-strict).
pub fn realpath(p: &[u8]) -> Vec<u8> {
    let (path, _) = joinrealpath(Vec::new(), p, &mut HashMap::new());
    let absolute = if path.starts_with(b"/") {
        path
    } else {
        let cwd = std::env::current_dir().map(|c| c.into_os_string().into_vec()).unwrap_or_else(|_| b"/".to_vec());
        join(&cwd, &path)
    };
    normpath(&absolute)
}

/// `str(Path(p).resolve())`: a symlink loop is `RuntimeError("Symlink loop from '...'")`.
pub fn resolve(p: &[u8]) -> JR<Vec<u8>> {
    let resolved = pure(&realpath(p));
    if let Err(e) = std::fs::metadata(OsStr::from_bytes(&resolved)) {
        if e.raw_os_error() == Some(libc::ELOOP) {
            let shown = pyobj::repr(&value(&resolved));
            return Err(error(&["RuntimeError", "Exception", "BaseException"], &format!("Symlink loop from {shown}")));
        }
    }
    Ok(resolved)
}

/// An `OSError` as Python raises it for `path` (its errno subclass and `str()`).
pub fn os_error(e: &std::io::Error, filename: Option<&[u8]>) -> JobError {
    let errno = e.raw_os_error().unwrap_or(libc::EIO);
    let kind = match errno {
        libc::ENOENT => "FileNotFoundError",
        libc::EEXIST => "FileExistsError",
        libc::EACCES | libc::EPERM => "PermissionError",
        libc::ENOTDIR => "NotADirectoryError",
        libc::EISDIR => "IsADirectoryError",
        libc::EAGAIN | libc::EALREADY | libc::EINPROGRESS => "BlockingIOError",
        libc::EINTR => "InterruptedError",
        libc::ECHILD => "ChildProcessError",
        libc::ESRCH => "ProcessLookupError",
        libc::ETIMEDOUT => "TimeoutError",
        libc::ECONNREFUSED => "ConnectionRefusedError",
        libc::ECONNRESET => "ConnectionResetError",
        libc::EPIPE => "BrokenPipeError",
        _ => "OSError",
    };
    let text = std::io::Error::from_raw_os_error(errno).to_string();
    let text = text.split(" (os error").next().unwrap_or("").to_string();
    let message = match filename {
        Some(name) => format!("[Errno {errno}] {text}: {}", pyobj::repr(&value(name))),
        None => format!("[Errno {errno}] {text}"),
    };
    let mut kinds = vec![kind];
    if kind.starts_with("Connection") || kind == "BrokenPipeError" {
        kinds.push("ConnectionError");
    }
    if kind != "OSError" {
        kinds.push("OSError");
    }
    kinds.extend(["Exception", "BaseException"]);
    error(&kinds, &message)
}

// ---------------------------------------------------------------------------------------------
// D11: descriptor-relative, no-follow access to agent-writable directories

use std::os::fd::{AsRawFd, FromRawFd, OwnedFd, RawFd};

fn last_os() -> std::io::Error {
    std::io::Error::last_os_error()
}

fn cstr(b: &[u8]) -> std::io::Result<std::ffi::CString> {
    std::ffi::CString::new(b.to_vec()).map_err(|_| std::io::Error::from_raw_os_error(libc::EINVAL))
}

/// `open(path, O_DIRECTORY | O_NOFOLLOW)`: the last component must be a real directory.
pub fn open_dir(path: &[u8]) -> std::io::Result<OwnedFd> {
    let c = cstr(path)?;
    // SAFETY: open with a NUL-terminated path; the descriptor is owned below.
    let fd = unsafe { libc::open(c.as_ptr(), libc::O_RDONLY | libc::O_DIRECTORY | libc::O_NOFOLLOW | libc::O_CLOEXEC) };
    if fd < 0 {
        return Err(last_os());
    }
    // SAFETY: a fresh descriptor this function owns.
    Ok(unsafe { OwnedFd::from_raw_fd(fd) })
}

/// `openat(dir, name, flags | O_NOFOLLOW | O_CLOEXEC, mode)`.
pub fn openat(dir: RawFd, name: &[u8], flags: i32, mode: libc::c_uint) -> std::io::Result<OwnedFd> {
    let c = cstr(name)?;
    // SAFETY: openat relative to a descriptor the caller holds, NUL-terminated name.
    let fd = unsafe { libc::openat(dir, c.as_ptr(), flags | libc::O_NOFOLLOW | libc::O_CLOEXEC, mode) };
    if fd < 0 {
        return Err(last_os());
    }
    // SAFETY: a fresh descriptor this function owns.
    Ok(unsafe { OwnedFd::from_raw_fd(fd) })
}

pub fn fstat(fd: RawFd) -> std::io::Result<libc::stat> {
    // SAFETY: fstat into a zeroed struct we own.
    let mut info: libc::stat = unsafe { std::mem::zeroed() };
    if unsafe { libc::fstat(fd, &mut info) } != 0 {
        return Err(last_os());
    }
    Ok(info)
}

/// `fstatat(dir, name, flags)`.
pub fn fstatat(dir: RawFd, name: &[u8], follow: bool) -> std::io::Result<libc::stat> {
    let c = cstr(name)?;
    // SAFETY: fstatat into a zeroed struct we own.
    let mut info: libc::stat = unsafe { std::mem::zeroed() };
    let flags = if follow { 0 } else { libc::AT_SYMLINK_NOFOLLOW };
    if unsafe { libc::fstatat(dir, c.as_ptr(), &mut info, flags) } != 0 {
        return Err(last_os());
    }
    Ok(info)
}

pub fn kind(info: &libc::stat) -> libc::mode_t {
    info.st_mode & libc::S_IFMT
}

/// The entry names of an open directory (`.` and `..` excluded), read through a duplicate.
pub fn list_at(dir: RawFd) -> std::io::Result<Vec<Vec<u8>>> {
    // SAFETY: dup of a descriptor we hold; fdopendir takes ownership of the duplicate.
    let dup = unsafe { libc::dup(dir) };
    if dup < 0 {
        return Err(last_os());
    }
    let stream = unsafe { libc::fdopendir(dup) };
    if stream.is_null() {
        let error = last_os();
        unsafe { libc::close(dup) };
        return Err(error);
    }
    // SAFETY: rewind so a reused descriptor lists from the start.
    unsafe { libc::rewinddir(stream) };
    let mut names = Vec::new();
    loop {
        // SAFETY: readdir on the stream we opened; the entry is copied before the next call.
        let entry = unsafe { libc::readdir(stream) };
        if entry.is_null() {
            break;
        }
        let name = unsafe { std::ffi::CStr::from_ptr((*entry).d_name.as_ptr()) }.to_bytes().to_vec();
        if name != b"." && name != b".." {
            names.push(name);
        }
    }
    // SAFETY: closes the stream and its duplicate descriptor.
    unsafe { libc::closedir(stream) };
    Ok(names)
}

/// Read up to `limit` bytes of an open file.
pub fn read_fd(fd: RawFd, limit: usize) -> std::io::Result<Vec<u8>> {
    let mut out = Vec::new();
    let mut chunk = vec![0u8; 65536];
    while out.len() < limit {
        let want = (limit - out.len()).min(chunk.len());
        // SAFETY: read into a buffer we own.
        let n = unsafe { libc::read(fd, chunk.as_mut_ptr().cast(), want) };
        if n < 0 {
            let error = last_os();
            if error.raw_os_error() == Some(libc::EINTR) {
                continue;
            }
            return Err(error);
        }
        if n == 0 {
            break;
        }
        out.extend_from_slice(&chunk[..n as usize]);
    }
    Ok(out)
}

/// `pread` of the last `n` bytes of an open file and its size.
pub fn tail_fd(fd: RawFd, n: usize) -> std::io::Result<(Vec<u8>, usize)> {
    let size = fstat(fd)?.st_size.max(0) as usize;
    let start = size.saturating_sub(n);
    let mut out = vec![0u8; size - start];
    let mut got = 0;
    while got < out.len() {
        // SAFETY: pread into the unfilled tail of a buffer we own.
        let r = unsafe { libc::pread(fd, out[got..].as_mut_ptr().cast(), out.len() - got, (start + got) as libc::off_t) };
        if r < 0 {
            let error = last_os();
            if error.raw_os_error() == Some(libc::EINTR) {
                continue;
            }
            return Err(error);
        }
        if r == 0 {
            break;
        }
        got += r as usize;
    }
    out.truncate(got);
    Ok((out, size))
}

fn write_all(fd: RawFd, mut data: &[u8]) -> std::io::Result<()> {
    while !data.is_empty() {
        // SAFETY: write from a borrowed slice.
        let n = unsafe { libc::write(fd, data.as_ptr().cast(), data.len()) };
        if n < 0 {
            let error = last_os();
            if error.raw_os_error() == Some(libc::EINTR) {
                continue;
            }
            return Err(error);
        }
        data = &data[n as usize..];
    }
    Ok(())
}

/// A new file `name` in `dir`: whatever is there (a file or a planted link) is unlinked first,
/// then `O_CREAT | O_EXCL | O_NOFOLLOW` creates the file itself. A directory there is an error.
pub fn create_new_at(dir: RawFd, name: &[u8], mode: libc::c_uint) -> std::io::Result<OwnedFd> {
    let c = cstr(name)?;
    // SAFETY: unlinkat relative to a held descriptor.
    if unsafe { libc::unlinkat(dir, c.as_ptr(), 0) } != 0 {
        let error = last_os();
        if error.raw_os_error() != Some(libc::ENOENT) {
            return Err(error);
        }
    }
    openat(dir, name, libc::O_RDWR | libc::O_CREAT | libc::O_EXCL, mode)
}

/// Write `data` to `relative` under the directory `root` without following any link: parents
/// are walked (and created, mode 0777 as `mkdir(parents=True)`) with `O_DIRECTORY | O_NOFOLLOW`
/// from a descriptor of `root`, and the file is created fresh ([`create_new_at`]).
pub fn write_beneath(root: &[u8], relative: &[u8], data: &[u8], mode: libc::c_uint) -> std::io::Result<()> {
    let parts: Vec<&[u8]> = relative.split(|&c| c == b'/').filter(|p| !p.is_empty() && *p != b".").collect();
    if parts.is_empty() || parts.contains(&&b".."[..]) || relative.starts_with(b"/") {
        return Err(std::io::Error::from_raw_os_error(libc::EINVAL));
    }
    let mut current = open_dir(root)?;
    for part in &parts[..parts.len() - 1] {
        let c = cstr(part)?;
        // SAFETY: mkdirat relative to a held descriptor.
        if unsafe { libc::mkdirat(current.as_raw_fd(), c.as_ptr(), 0o777) } != 0 {
            let error = last_os();
            if error.raw_os_error() != Some(libc::EEXIST) {
                return Err(error);
            }
        }
        current = openat(current.as_raw_fd(), part, libc::O_RDONLY | libc::O_DIRECTORY, 0)?;
    }
    let file = create_new_at(current.as_raw_fd(), parts[parts.len() - 1], mode)?;
    write_all(file.as_raw_fd(), data)
}

/// 32 random hex digits (`uuid.uuid4().hex`-like), for the pass's run marker.
pub fn nonce() -> String {
    use std::io::Read;
    let mut bytes = [0u8; 16];
    if let Ok(mut f) = std::fs::File::open("/dev/urandom") {
        let _ = f.read_exact(&mut bytes);
    }
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

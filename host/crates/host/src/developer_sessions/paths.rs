//! The `pathlib` operations `developer_sessions.py` uses, with CPython 3.12's semantics:
//! `PurePosixPath` normalisation (`//` collapses except a leading pair, `.` parts vanish, `..`
//! stays), `absolute()` (prefix the working directory, no resolution), and the `is_symlink` /
//! `is_dir` error rules (ENOENT, ENOTDIR, EBADF and ELOOP mean `False`, anything else raises).

use super::{Res, SessError};
use std::ffi::{CString, OsString};
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::path::{Path, PathBuf};

/// `str(PurePosixPath(text))`
pub fn normalize(text: &str) -> String {
    if text.is_empty() {
        return ".".into();
    }
    let root = if text.starts_with("//") && !text.starts_with("///") {
        "//"
    } else if text.starts_with('/') {
        "/"
    } else {
        ""
    };
    let parts: Vec<&str> = text.split('/').filter(|p| !p.is_empty() && *p != ".").collect();
    let joined = parts.join("/");
    if root.is_empty() && joined.is_empty() {
        return ".".into();
    }
    format!("{root}{joined}")
}

/// `Path(path).absolute()`, normalised.
pub fn absolute(path: &Path) -> PathBuf {
    let text = path.to_string_lossy();
    let normal = normalize(&text);
    if normal.starts_with('/') {
        return PathBuf::from(normal);
    }
    let cwd = std::env::current_dir().map(|p| p.to_string_lossy().into_owned()).unwrap_or_else(|_| "/".into());
    if normal == "." {
        return PathBuf::from(normalize(&cwd));
    }
    PathBuf::from(normalize(&format!("{cwd}/{normal}")))
}

/// `path.parent` of an absolute, normalised path.
pub fn parent(path: &Path) -> PathBuf {
    path.parent().map(Path::to_path_buf).unwrap_or_else(|| path.to_path_buf())
}

/// `(path, *path.parents)`
pub fn with_parents(path: &Path) -> Vec<PathBuf> {
    let mut out = vec![path.to_path_buf()];
    let mut current = path.to_path_buf();
    while let Some(up) = current.parent() {
        out.push(up.to_path_buf());
        current = up.to_path_buf();
    }
    out
}

/// `PurePath(text).name` of a normalised path.
pub fn name(text: &str) -> String {
    let normal = normalize(text);
    if normal == "/" || normal == "//" || normal == "." {
        return String::new();
    }
    normal.rsplit('/').next().unwrap_or("").to_string()
}

fn c(path: &Path) -> Res<CString> {
    CString::new(path.as_os_str().as_bytes()).map_err(|_| SessError::new("ValueError", "embedded null byte"))
}

fn ignored(errno: i32) -> bool {
    matches!(errno, libc::ENOENT | libc::ENOTDIR | libc::EBADF | libc::ELOOP)
}

fn raw_stat(path: &Path, follow: bool) -> Result<libc::stat, i32> {
    let Ok(p) = c(path) else { return Err(libc::EINVAL) };
    // SAFETY: (l)stat of a NUL-terminated path into a zeroed struct we own.
    let mut info: libc::stat = unsafe { std::mem::zeroed() };
    let code = unsafe { if follow { libc::stat(p.as_ptr(), &mut info) } else { libc::lstat(p.as_ptr(), &mut info) } };
    if code != 0 {
        return Err(std::io::Error::last_os_error().raw_os_error().unwrap_or(libc::EIO));
    }
    Ok(info)
}

/// `path.stat()`
pub fn stat(path: &Path) -> Res<libc::stat> {
    raw_stat(path, true).map_err(SessError::os)
}

/// `path.is_symlink()`
pub fn is_symlink(path: &Path) -> Res<bool> {
    match raw_stat(path, false) {
        Ok(info) => Ok((info.st_mode & libc::S_IFMT) == libc::S_IFLNK),
        Err(errno) if ignored(errno) || errno == libc::EINVAL => Ok(false),
        Err(errno) => Err(SessError::os(errno)),
    }
}

/// `path.is_dir()`
pub fn is_dir(path: &Path) -> Res<bool> {
    match raw_stat(path, true) {
        Ok(info) => Ok((info.st_mode & libc::S_IFMT) == libc::S_IFDIR),
        Err(errno) if ignored(errno) || errno == libc::EINVAL => Ok(false),
        Err(errno) => Err(SessError::os(errno)),
    }
}

fn mkdir(path: &Path, mode: libc::mode_t) -> Result<(), i32> {
    let Ok(p) = c(path) else { return Err(libc::EINVAL) };
    // SAFETY: mkdir with a NUL-terminated path.
    if unsafe { libc::mkdir(p.as_ptr(), mode) } != 0 {
        return Err(std::io::Error::last_os_error().raw_os_error().unwrap_or(libc::EIO));
    }
    Ok(())
}

/// `path.mkdir(mode, parents=True, exist_ok=True)`: missing parents get the default mode 0777.
pub fn mkdir_parents(path: &Path, mode: libc::mode_t) -> Res<()> {
    match mkdir(path, mode) {
        Ok(()) => Ok(()),
        Err(libc::ENOENT) => {
            let up = parent(path);
            if up == path {
                return Err(SessError::os(libc::ENOENT));
            }
            mkdir_parents(&up, 0o777)?;
            match mkdir(path, mode) {
                Ok(()) => Ok(()),
                Err(errno) if is_dir(path)? => {
                    let _ = errno;
                    Ok(())
                }
                Err(errno) => Err(SessError::os(errno)),
            }
        }
        Err(errno) => {
            if is_dir(path)? {
                Ok(())
            } else {
                Err(SessError::os(errno))
            }
        }
    }
}

/// The names of `path.iterdir()`.
pub fn list_dir(path: &Path) -> Res<Vec<OsString>> {
    let entries = std::fs::read_dir(path).map_err(|e| SessError::os(e.raw_os_error().unwrap_or(libc::EIO)))?;
    let mut names = Vec::new();
    for entry in entries {
        let entry = entry.map_err(|e| SessError::os(e.raw_os_error().unwrap_or(libc::EIO)))?;
        names.push(OsString::from_vec(entry.file_name().into_vec()));
    }
    Ok(names)
}

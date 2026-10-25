//! Workspace files: the admitted source tree (`_sources`, `list_files`), guarded writes with
//! history (`write_file`, `rollback_file`), host-written outputs under `build/`
//! (`write_output`, `remove_output`, `remove_stray_outputs`) and the project memory `ARC.md`.

use std::os::fd::BorrowedFd;
use std::path::{Path, PathBuf};

use rustix::fs::{AtFlags, FileType, Mode, OFlags};
use rustix::io::Errno;

use crate::exec::uuid4_hex;
use crate::fsops::Failure;
use crate::paths::parts;
use crate::workspace::{digest, Error, Kind, Result, Row, Workspace, MAX_FILES, MAX_SOURCE_BYTES, MEMORY_FILE, MEMORY_MAX_BYTES};
use crate::{WorkspaceError, MAX_FILE_BYTES};

/// What `write_file` returns: `{'path', 'bytes', 'sha256'}`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Written {
    pub path: String,
    pub bytes: u64,
    pub sha256: String,
}

/// One directory of `os.walk(top, followlinks=False)`: its subdirectories (entries that are
/// directories, following links, as `DirEntry.is_dir()`) and other names, in `readdir` order.
/// `None` when the directory cannot be listed (`os.walk` without `onerror` skips it).
/// A name that is not UTF-8 fails closed with `unsafe_path` (Python keeps it with surrogate
/// escapes; D4).
fn listing(directory: &Path) -> Result<Option<(Vec<String>, Vec<String>)>> {
    let Ok(entries) = std::fs::read_dir(directory) else { return Ok(None) };
    let (mut dirs, mut names) = (Vec::new(), Vec::new());
    for entry in entries {
        let Ok(entry) = entry else { return Ok(None) };
        let name = entry.file_name().into_string().map_err(|_| Error::Workspace(WorkspaceError::UnsafePath))?;
        let is_dir = match entry.file_type() {
            Ok(kind) if kind.is_symlink() => std::fs::metadata(entry.path()).map(|m| m.is_dir()).unwrap_or(false),
            Ok(kind) => kind.is_dir(),
            Err(_) => false,
        };
        if is_dir {
            dirs.push(name);
        } else {
            names.push(name);
        }
    }
    Ok(Some((dirs, names)))
}

/// `Path.is_symlink()` (False when it cannot be queried).
pub(crate) fn is_symlink(path: &Path) -> bool {
    path.symlink_metadata().map(|m| m.file_type().is_symlink()).unwrap_or(false)
}

/// The host directories `_sources` and `remove_stray_outputs` skip at the root.
const ROOT_SKIPPED: &[&str] = &[".earendel", ".earendel-tmp", "build"];

fn join(prefix: &str, name: &str) -> String {
    if prefix.is_empty() {
        name.to_owned()
    } else {
        format!("{prefix}/{name}")
    }
}

impl Workspace {
    /// `_sources()`: every admitted source file (regular, one link, UTF-8, not restricted), sorted
    /// by path; fails closed on links, restricted names, binary files and the limits.
    ///
    /// Sibling host modules use it too (developer_context, developer_preview, developer_jobs).
    pub fn sources(&self) -> Result<Vec<Row>> {
        #[cfg(test)]
        {
            let hook = {
                let mut hooks = self.hooks.lock().unwrap_or_else(|e| e.into_inner());
                hooks.sources_calls += 1;
                hooks.sources.take().map(|hook| (hook, hooks.sources_calls))
            };
            if let Some((mut hook, calls)) = hook {
                hook(calls);
                self.hooks.lock().unwrap_or_else(|e| e.into_inner()).sources = Some(hook);
            }
        }
        let mut rows = Vec::new();
        let mut total = 0u64;
        self.walk_sources(self.root.path().to_path_buf(), String::new(), &mut rows, &mut total)?;
        rows.sort_by(|a: &Row, b: &Row| a.path.cmp(&b.path));
        Ok(rows)
    }

    fn walk_sources(&self, base: PathBuf, relative: String, rows: &mut Vec<Row>, total: &mut u64) -> Result<()> {
        let Some((mut dirs, mut names)) = listing(&base)? else { return Ok(()) };
        if relative.is_empty() {
            dirs.retain(|d| !ROOT_SKIPPED.contains(&d.as_str()));
        }
        for name in dirs.clone() {
            if is_symlink(&base.join(&name)) {
                return Err(WorkspaceError::UnsafePath.into());
            }
            if name == "__pycache__" {
                dirs.retain(|d| *d != name);
                continue;
            }
            parts(&join(&relative, &name), false)?;
        }
        names.sort();
        for name in names {
            let path = join(&relative, &name);
            parts(&path, false)?;
            let payload = self.root.read(&path, false)?;
            if std::str::from_utf8(&payload).is_err() {
                return Err(WorkspaceError::BinarySource.into());
            }
            *total += payload.len() as u64;
            let (max_files, max_source_bytes, _) = self.limits();
            if *total > max_source_bytes || rows.len() >= max_files {
                return Err(WorkspaceError::SourceLimit.into());
            }
            rows.push(Row { path, bytes: payload.len() as u64, sha256: digest(&payload), kind: Kind::Source, executable: false, mode: None });
        }
        for name in dirs {
            let child = base.join(&name);
            if !is_symlink(&child) {
                self.walk_sources(child, join(&relative, &name), rows, total)?;
            }
        }
        Ok(())
    }

    /// `{row['path']: row['sha256'] for row in self._sources()}`
    pub(crate) fn source_hashes(&self) -> Result<Vec<(String, String)>> {
        Ok(self.sources()?.into_iter().map(|row| (row.path, row.sha256)).collect())
    }

    /// `remove_stray_outputs()`: delete build/ directories a project's own tests or programs
    /// created below the root (2026-10-20: tests/build/ from a node test made every later listing
    /// fail). The listing stays fail-closed; only real directories inside the root named build
    /// are removed.
    pub fn remove_stray_outputs(&mut self) -> Result<Vec<String>> {
        let mut removed = Vec::new();
        let Some((mut dirs, _)) = listing(self.root.path())? else { return Ok(removed) };
        dirs.retain(|d| !ROOT_SKIPPED.contains(&d.as_str()));
        let root = self.root.path().to_path_buf();
        let mut pending: Vec<(PathBuf, String)> = Vec::new();
        for name in dirs {
            let child = root.join(&name);
            if !is_symlink(&child) {
                pending.push((child, name));
            }
        }
        // os.walk is depth first, top down: a stack of directories still to visit, in order.
        pending.reverse();
        while let Some((base, relative)) = pending.pop() {
            let Some((dirs, _)) = listing(&base)? else { continue };
            let mut children = Vec::new();
            for name in dirs {
                let path = base.join(&name);
                if name == "build" && !is_symlink(&path) && crate::sweep::py_realpath(&path.to_string_lossy()).starts_with(&format!("{}/", self.root_text)) {
                    std::fs::remove_dir_all(&path)?;
                    removed.push(join(&relative, &name));
                    continue;
                }
                if !is_symlink(&path) {
                    children.push((path, join(&relative, &name)));
                }
            }
            for child in children.into_iter().rev() {
                pending.push(child);
            }
        }
        Ok(removed)
    }

    /// `_bytes(relative, internal, limit)`: the no-follow reader sibling host modules use
    /// (developer_preview, developer_sessions).
    pub fn bytes(&self, relative: &str, internal: bool, limit: usize) -> Result<Vec<u8>> {
        Ok(self.root.bytes(relative, internal, limit)?)
    }

    /// `_atomic(relative, payload, internal, mode)`: the no-follow atomic writer (developer_sessions).
    pub fn atomic(&self, relative: &str, payload: &[u8], internal: bool, mode: u32) -> Result<()> {
        Ok(self.root.atomic(relative, payload, internal, mode)?)
    }

    /// `list_files()`
    pub fn list_files(&self) -> Result<Vec<Row>> {
        self.sources()
    }

    /// `read_file(relative_path)`
    pub fn read_file(&self, relative_path: &str) -> Result<String> {
        let payload = self.root.read(relative_path, false)?;
        String::from_utf8(payload).map_err(|_| WorkspaceError::BinarySource.into())
    }

    /// `write_file(relative_path, text)`: the guarded source writer. The previous version (or its
    /// absence) is kept in the history for `rollback_file`; verified artifacts are invalidated.
    pub fn write_file(&mut self, relative_path: &str, text: &str) -> Result<Written> {
        let payload = text.as_bytes();
        if payload.len() > MAX_FILE_BYTES {
            return Err(WorkspaceError::FileTooLarge.into());
        }
        if self.busy() {
            return Err(WorkspaceError::WorkspaceBusy.into());
        }
        parts(relative_path, false)?;
        let rows = self.sources()?;
        let old_row = rows.iter().find(|row| row.path == relative_path);
        let size = rows.iter().map(|row| row.bytes).sum::<u64>() - old_row.map_or(0, |row| row.bytes) + payload.len() as u64;
        if size > MAX_SOURCE_BYTES || (old_row.is_none() && rows.len() >= MAX_FILES) {
            return Err(WorkspaceError::SourceLimit.into());
        }
        let previous = if old_row.is_some() { Some(self.root.read(relative_path, false)?) } else { None };
        match previous {
            Some(previous) => {
                let snapshot = format!(".earendel/history/{}", uuid4_hex());
                self.root.atomic(&snapshot, &previous, true, 0o600)?;
                self.history.entry(relative_path.to_owned()).or_default().push(Some(snapshot));
            }
            None => self.history.entry(relative_path.to_owned()).or_default().push(None),
        }
        self.root.atomic(relative_path, payload, false, 0o600)?;
        self.invalidate_artifacts();
        Ok(Written { path: relative_path.to_owned(), bytes: payload.len() as u64, sha256: digest(payload) })
    }

    /// `rollback_file(relative_path)`: restore the version before the last write (or remove a
    /// file that write created).
    pub fn rollback_file(&mut self, relative_path: &str) -> Result<()> {
        if self.busy() {
            return Err(WorkspaceError::WorkspaceBusy.into());
        }
        parts(relative_path, false)?;
        let previous = match self.history.get(relative_path).and_then(|versions| versions.last()) {
            None => return Err(WorkspaceError::NoPreviousVersion.into()),
            Some(previous) => previous.clone(),
        };
        match previous {
            None => self.root.parent(relative_path, false, false, |parent, name| {
                let info = rustix::fs::statat(parent, name, AtFlags::SYMLINK_NOFOLLOW)?;
                if FileType::from_raw_mode(info.st_mode as _) != FileType::RegularFile {
                    return Err(Failure::Workspace(WorkspaceError::UnsafePath));
                }
                rustix::fs::unlinkat(parent, name, AtFlags::empty())?;
                Ok(())
            })?,
            Some(snapshot) => {
                let payload = self.root.read(&snapshot, true)?;
                let rows = self.sources()?;
                let total = rows.iter().filter(|row| row.path != relative_path).map(|row| row.bytes).sum::<u64>() + payload.len() as u64;
                let existing = rows.iter().any(|row| row.path == relative_path);
                if total > MAX_SOURCE_BYTES || (!existing && rows.len() >= MAX_FILES) {
                    return Err(WorkspaceError::SourceLimit.into());
                }
                self.root.atomic(relative_path, &payload, false, 0o600)?;
            }
        }
        if let Some(versions) = self.history.get_mut(relative_path) {
            versions.pop();
        }
        self.invalidate_artifacts();
        Ok(())
    }

    /// `_output_path(relative)`: a path below `build/` (never `build` itself).
    fn output_path(relative: &str) -> Result<()> {
        if parts(relative, true)?[0] != "build" || !relative.contains('/') {
            return Err(WorkspaceError::UnsafePath.into());
        }
        Ok(())
    }

    /// `write_output(relative, payload)`: host-written input for a program run (input variants):
    /// only under build/, never through a link a program left there. (`None` is a payload that
    /// is not `bytes`.)
    pub fn write_output(&mut self, relative: &str, payload: Option<&[u8]>) -> Result<()> {
        Self::output_path(relative)?;
        let Some(payload) = payload.filter(|p| p.len() <= 1024 * 1024) else {
            return Err(WorkspaceError::FileTooLarge.into());
        };
        if self.busy() {
            return Err(WorkspaceError::WorkspaceBusy.into());
        }
        self.root.atomic(relative, payload, true, 0o600)?;
        Ok(())
    }

    /// `remove_output(relative)`: remove one file or folder under build/; a link is removed,
    /// never followed.
    pub fn remove_output(&mut self, relative: &str) -> Result<()> {
        Self::output_path(relative)?;
        if self.busy() {
            return Err(WorkspaceError::WorkspaceBusy.into());
        }
        self.root.parent(relative, false, true, |parent, name| {
            let removed = match rustix::fs::statat(parent, name, AtFlags::SYMLINK_NOFOLLOW) {
                Ok(info) if FileType::from_raw_mode(info.st_mode as _) == FileType::Directory => remove_tree_at(parent, name),
                Ok(_) => rustix::fs::unlinkat(parent, name, AtFlags::empty()),
                Err(error) => Err(error),
            };
            match removed {
                Ok(()) | Err(Errno::NOENT) => Ok(()),
                Err(error) => Err(Failure::Os(error)),
            }
        })?;
        Ok(())
    }

    /// `read_memory()`: the project's ARC.md (M1.16), or None when missing, a link, or not a
    /// plain file.
    pub fn read_memory(&self) -> Result<Option<String>> {
        match self.root.bytes(MEMORY_FILE, true, MEMORY_MAX_BYTES) {
            Ok(payload) => Ok(String::from_utf8(payload).ok()),
            Err(crate::fsops::FsError::Workspace(_)) => Ok(None),
            Err(error) => Err(error.into()),
        }
    }

    /// `write_memory(text)`: host-owned ARC.md in .earendel/: outside sources, review and export;
    /// refused over the cap. (`None` is a non-`str` argument: `invalid_text`.)
    pub fn write_memory(&mut self, text: Option<&str>) -> Result<()> {
        let payload = text.unwrap_or("").as_bytes();
        if payload.is_empty() || payload.len() > MEMORY_MAX_BYTES {
            return Err(if payload.is_empty() { WorkspaceError::InvalidText } else { WorkspaceError::MemoryTooLarge }.into());
        }
        self.root.atomic(MEMORY_FILE, payload, true, 0o600)?;
        Ok(())
    }
}

/// `shutil.rmtree(name, dir_fd=parent)`: remove a directory tree through descriptors, never
/// following a link (a link inside is unlinked).
pub(crate) fn remove_tree_at(parent: BorrowedFd<'_>, name: &str) -> std::result::Result<(), Errno> {
    let flags = OFlags::RDONLY | OFlags::DIRECTORY | OFlags::NOFOLLOW | OFlags::CLOEXEC;
    let directory = rustix::fs::openat(parent, name, flags, Mode::empty())?;
    let mut children: Vec<(String, bool)> = Vec::new();
    {
        let entries = rustix::fs::Dir::read_from(&directory)?;
        for entry in entries {
            let entry = entry?;
            let child = entry.file_name().to_string_lossy().into_owned();
            if child == "." || child == ".." {
                continue;
            }
            let is_dir = match rustix::fs::statat(&directory, child.as_str(), AtFlags::SYMLINK_NOFOLLOW) {
                Ok(info) => FileType::from_raw_mode(info.st_mode as _) == FileType::Directory,
                Err(Errno::NOENT) => continue,
                Err(error) => return Err(error),
            };
            children.push((child, is_dir));
        }
    }
    for (child, is_dir) in children {
        let removed = if is_dir {
            remove_tree_at(std::os::fd::AsFd::as_fd(&directory), &child)
        } else {
            rustix::fs::unlinkat(&directory, child.as_str(), AtFlags::empty())
        };
        match removed {
            Ok(()) | Err(Errno::NOENT) => {}
            Err(error) => return Err(error),
        }
    }
    drop(directory);
    rustix::fs::unlinkat(parent, name, AtFlags::REMOVEDIR)
}

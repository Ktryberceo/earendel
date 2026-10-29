//! The module-level file helpers of `developer_data.py`: `_parent`, `_check_file`, `_read`,
//! `_directory`, `_write_new`, `_publish`. Every path is walked from `/` with directory
//! descriptors and `O_NOFOLLOW`, as the Python does; errors map to the same closed codes.

use std::os::fd::{AsFd, BorrowedFd, OwnedFd};
use std::sync::atomic::{AtomicBool, Ordering};

use rustix::fs::{AtFlags, FileType, FlockOperation, Mode, OFlags, SeekFrom, Stat, CWD};
use rustix::io::Errno;

use crate::pyjson::{self, Val};
use crate::pypath::PyPath;
use crate::{hash, DataError};

/// `_identity(stat)`: (st_dev, st_ino, st_uid, st_mode, st_nlink, st_size, st_mtime_ns, st_ctime_ns).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Identity(pub [i128; 8]);

impl Identity {
    pub fn of(info: &Stat) -> Identity {
        Identity([
            info.st_dev as i128,
            info.st_ino as i128,
            info.st_uid as i128,
            info.st_mode as i128,
            info.st_nlink as i128,
            info.st_size as i128,
            info.st_mtime as i128 * 1_000_000_000 + info.st_mtime_nsec as i128,
            info.st_ctime as i128 * 1_000_000_000 + info.st_ctime_nsec as i128,
        ])
    }

    /// `_object_identity`: the first five fields.
    pub fn object(&self) -> [i128; 5] {
        [self.0[0], self.0[1], self.0[2], self.0[3], self.0[4]]
    }
}

pub(crate) fn cancel(event: Option<&AtomicBool>) -> Result<(), DataError> {
    if event.is_some_and(|e| e.load(Ordering::SeqCst)) {
        return Err(DataError("cancelled"));
    }
    Ok(())
}

/// `os.getuid()` (tests may substitute it, like `mock.patch.object(data.os, 'getuid')`).
pub(crate) fn getuid() -> u32 {
    #[cfg(test)]
    if let Some(uid) = crate::hooks::uid() {
        return uid;
    }
    rustix::process::getuid().as_raw()
}

fn dir_flags() -> OFlags {
    OFlags::RDONLY | OFlags::DIRECTORY | OFlags::NOFOLLOW | OFlags::CLOEXEC
}

/// `_parent`: walk the literal absolute path with directory descriptors; no symlinks.
pub(crate) fn parent(path: &PyPath) -> Result<(OwnedFd, Vec<u8>), DataError> {
    if !path.is_absolute() || path.rel_parts().iter().any(|p| p == b"..") {
        return Err(DataError("unsafe_path"));
    }
    let walk = || -> Result<OwnedFd, Errno> {
        let mut fd = rustix::fs::openat(CWD, "/", OFlags::RDONLY | OFlags::DIRECTORY | OFlags::CLOEXEC, Mode::empty())?;
        let parts = path.rel_parts();
        if parts.len() > 1 {
            for name in &parts[..parts.len() - 1] {
                fd = rustix::fs::openat(&fd, name.as_slice(), dir_flags(), Mode::empty())?;
            }
        }
        Ok(fd)
    };
    let fd = walk().map_err(|_| DataError("unsafe_path"))?;
    Ok((fd, path.name().to_vec()))
}

fn is_reg(info: &Stat) -> bool {
    FileType::from_raw_mode(info.st_mode as _) == FileType::RegularFile
}

/// `_check_file`.
pub(crate) fn check_file(info: &Stat, private: bool) -> Result<(), DataError> {
    if !is_reg(info) || info.st_nlink != 1 || info.st_uid != getuid() {
        return Err(DataError("unsafe_file"));
    }
    if private && (info.st_mode as u32 & 0o7777) != 0o600 {
        return Err(DataError("unsafe_permissions"));
    }
    Ok(())
}

/// The error of a `_read` step: a closed DataError, or an OSError (mapped to `unsafe_file`).
enum Step {
    Data(DataError),
    Os,
}

impl From<DataError> for Step {
    fn from(e: DataError) -> Step {
        Step::Data(e)
    }
}

impl From<Errno> for Step {
    fn from(_: Errno) -> Step {
        Step::Os
    }
}

fn sys_read(fd: BorrowedFd<'_>, buf: &mut [u8]) -> Result<usize, Errno> {
    loop {
        match rustix::io::read(fd, &mut *buf) {
            Err(Errno::INTR) => continue,
            Ok(n) => {
                #[cfg(test)]
                crate::hooks::after_read(&buf[..n]);
                return Ok(n);
            }
            Err(e) => return Err(e),
        }
    }
}

fn sys_fsync(fd: BorrowedFd<'_>) -> Result<(), Errno> {
    rustix::fs::fsync(fd)?;
    #[cfg(test)]
    crate::hooks::after_fsync(fd);
    Ok(())
}

fn sys_replace(dir: BorrowedFd<'_>, old: &[u8], new: &[u8]) -> Result<(), Errno> {
    #[cfg(test)]
    if crate::hooks::replace_fails() {
        return Err(Errno::IO);
    }
    rustix::fs::renameat(dir, old, dir, new)
}

fn stat_nofollow(dir: BorrowedFd<'_>, name: &[u8]) -> Result<Stat, Errno> {
    rustix::fs::statat(dir, name, AtFlags::SYMLINK_NOFOLLOW)
}

/// `_read(path, limit, private=..., sidecars=..., cancel_event=...)`.
pub fn read(
    path: &PyPath,
    limit: u64,
    private: bool,
    sidecars: bool,
    cancel_event: Option<&AtomicBool>,
) -> Result<(Vec<u8>, Identity), DataError> {
    #[cfg(test)]
    {
        let mut result = read_real(path, limit, private, sidecars, cancel_event);
        if let Ok((_, identity)) = &mut result {
            crate::hooks::after_read_file(path, identity);
        }
        result
    }
    #[cfg(not(test))]
    read_real(path, limit, private, sidecars, cancel_event)
}

fn read_real(
    path: &PyPath,
    limit: u64,
    private: bool,
    sidecars: bool,
    cancel_event: Option<&AtomicBool>,
) -> Result<(Vec<u8>, Identity), DataError> {
    let (parent_fd, name) = parent(path)?;
    let no_sidecars = |dir: BorrowedFd<'_>| -> Result<(), Step> {
        if sidecars {
            for suffix in [&b"-wal"[..], b"-shm", b"-journal"] {
                let mut side = name.clone();
                side.extend_from_slice(suffix);
                match stat_nofollow(dir, &side) {
                    Err(Errno::NOENT) => continue,
                    Err(e) => return Err(e.into()),
                    Ok(_) => return Err(DataError("sqlite_sidecar").into()),
                }
            }
        }
        Ok(())
    };
    let body = || -> Result<(Vec<u8>, Identity), Step> {
        no_sidecars(parent_fd.as_fd())?;
        let fd = rustix::fs::openat(
            &parent_fd,
            name.as_slice(),
            OFlags::RDONLY | OFlags::NOFOLLOW | OFlags::NONBLOCK | OFlags::CLOEXEC,
            Mode::empty(),
        )?;
        let before = rustix::fs::fstat(&fd)?;
        check_file(&before, private)?;
        if !(0 < before.st_size && before.st_size as u64 <= limit) {
            return Err(DataError("file_limit").into());
        }
        let mut raw = Vec::new();
        let mut chunk = vec![0u8; 65536];
        loop {
            cancel(cancel_event)?;
            let n = sys_read(fd.as_fd(), &mut chunk)?;
            if n == 0 {
                break;
            }
            raw.extend_from_slice(&chunk[..n]);
            if raw.len() as u64 > limit {
                return Err(DataError("file_limit").into());
            }
        }
        rustix::fs::seek(&fd, SeekFrom::Start(0))?;
        let mut digest = sha2::Sha256::default();
        loop {
            cancel(cancel_event)?;
            let n = sys_read(fd.as_fd(), &mut chunk)?;
            if n == 0 {
                break;
            }
            sha2::Digest::update(&mut digest, &chunk[..n]);
        }
        let after = rustix::fs::fstat(&fd)?;
        let linked = stat_nofollow(parent_fd.as_fd(), &name)?;
        no_sidecars(parent_fd.as_fd())?;
        let identity = Identity::of(&before);
        if identity != Identity::of(&after)
            || identity != Identity::of(&linked)
            || raw.len() as i64 != before.st_size
            || crate::hex(&sha2::Digest::finalize(digest)) != hash(&raw)
        {
            return Err(DataError("file_changed").into());
        }
        // Re-open the path, checking that a replaced ancestor did not redirect it.
        let (second_parent, second_name) = parent(path)?;
        let current = stat_nofollow(second_parent.as_fd(), &second_name)?;
        if Identity::of(&current) != identity {
            return Err(DataError("file_changed").into());
        }
        Ok((raw, identity))
    };
    body().map_err(|e| match e {
        Step::Data(d) => d,
        Step::Os => DataError("unsafe_file"),
    })
}

/// `_directory(path, create=...)`: returns `Path(path)`.
pub fn directory(path: &PyPath, create: bool) -> Result<PyPath, DataError> {
    let (parent_fd, name) = parent(path)?;
    let body = || -> Result<(), Step> {
        if create {
            match rustix::fs::mkdirat(&parent_fd, name.as_slice(), Mode::from_raw_mode(0o700)) {
                Ok(()) | Err(Errno::EXIST) => {}
                Err(e) => return Err(e.into()),
            }
        }
        let fd = rustix::fs::openat(&parent_fd, name.as_slice(), dir_flags(), Mode::empty())?;
        let info = rustix::fs::fstat(&fd)?;
        if info.st_uid != getuid() || (info.st_mode as u32 & 0o7777) != 0o700 {
            return Err(DataError("unsafe_directory").into());
        }
        Ok(())
    };
    body().map_err(|e| match e {
        Step::Data(d) => d,
        Step::Os => DataError("unsafe_directory"),
    })?;
    Ok(path.clone())
}

fn write_all(fd: BorrowedFd<'_>, mut raw: &[u8]) -> Result<(), Errno> {
    while !raw.is_empty() {
        match rustix::io::write(fd, raw) {
            Err(Errno::INTR) => continue,
            Err(e) => return Err(e),
            Ok(n) => raw = &raw[n..],
        }
    }
    Ok(())
}

fn create_new(dir: BorrowedFd<'_>, name: &[u8]) -> Result<OwnedFd, Errno> {
    rustix::fs::openat(
        dir,
        name,
        OFlags::WRONLY | OFlags::CREATE | OFlags::EXCL | OFlags::NOFOLLOW | OFlags::CLOEXEC,
        Mode::from_raw_mode(0o600),
    )
}

/// `_write_new`.
pub fn write_new(path: &PyPath, raw: &[u8]) -> Result<(), DataError> {
    let (parent_fd, name) = parent(path)?;
    let body = || -> Result<(), Errno> {
        let fd = create_new(parent_fd.as_fd(), &name)?;
        write_all(fd.as_fd(), raw)?;
        sys_fsync(fd.as_fd())?;
        drop(fd);
        sys_fsync(parent_fd.as_fd())
    };
    body().map_err(|_| DataError("write_failed"))
}

/// `uuid.uuid4().hex`.
pub fn uuid4_hex() -> String {
    use std::io::Read;
    let mut bytes = [0u8; 16];
    std::fs::File::open("/dev/urandom")
        .and_then(|mut f| f.read_exact(&mut bytes))
        .expect("/dev/urandom");
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    crate::hex(&bytes)
}

/// `_publish`: only the pointer is replaced; existing databases are never overwritten.
pub fn publish(path: &PyPath, receipt: &Val, cancel_event: Option<&AtomicBool>) -> Result<(), DataError> {
    publish_real(path, receipt, cancel_event)?;
    #[cfg(test)]
    if let Some(error) = crate::hooks::after_publish() {
        return Err(error);
    }
    Ok(())
}

fn publish_real(path: &PyPath, receipt: &Val, cancel_event: Option<&AtomicBool>) -> Result<(), DataError> {
    let (parent_fd, name) = parent(path)?;
    let temporary = format!("receipt-{}.tmp", uuid4_hex());
    let body = || -> Result<(), Step> {
        cancel(cancel_event)?;
        let raw = pyjson::dumps(receipt, true);
        let fd = create_new(parent_fd.as_fd(), temporary.as_bytes())?;
        write_all(fd.as_fd(), raw.as_bytes())?;
        sys_fsync(fd.as_fd())?;
        drop(fd);
        cancel(cancel_event)?;
        sys_replace(parent_fd.as_fd(), temporary.as_bytes(), &name)?;
        sys_fsync(parent_fd.as_fd())?;
        Ok(())
    };
    // Keep the new version and staging files: publication may be ambiguous after replace.
    // A fresh inspect() resolves the authoritative pointer.
    body().map_err(|e| match e {
        Step::Data(d) => d,
        Step::Os => DataError("receipt_publication_failed"),
    })
}

/// `os.fsync(parent)` of `recover_promotion`.
pub fn fsync_parent(path: &PyPath) -> Result<(), DataError> {
    let (parent_fd, _) = parent(path)?;
    sys_fsync(parent_fd.as_fd()).map_err(|_| DataError("receipt_publication_failed"))
}

/// What `DataStore._lock` holds: an open, flocked descriptor.
pub struct Lock(#[allow(dead_code)] OwnedFd);

/// `Path.exists()`: stat following symlinks; ENOENT/ENOTDIR/EBADF/ELOOP mean False.
fn exists(path: &PyPath) -> Result<bool, DataError> {
    match rustix::fs::stat(path.to_os_string().as_os_str()) {
        Ok(_) => Ok(true),
        Err(Errno::NOENT | Errno::NOTDIR | Errno::BADF | Errno::LOOP) => Ok(false),
        Err(_) => Err(DataError("OSError")),
    }
}

/// `DataStore._lock(area)`.
pub fn lock(area: &PyPath) -> Result<Lock, DataError> {
    let lock_path = area.join("lock");
    if !exists(&lock_path)? {
        if let Err(error) = write_new(&lock_path, b"host-lock\n") {
            if !exists(&lock_path)? {
                return Err(error);
            }
        }
    }
    let (parent_fd, name) = parent(&lock_path)?;
    let fd = rustix::fs::openat(&parent_fd, name.as_slice(), OFlags::RDONLY | OFlags::NOFOLLOW | OFlags::CLOEXEC, Mode::empty())
        .map_err(|_| DataError("unsafe_file"))?;
    drop(parent_fd);
    let info = rustix::fs::fstat(&fd).map_err(|_| DataError("OSError"))?;
    check_file(&info, true)?;
    match rustix::fs::flock(&fd, FlockOperation::NonBlockingLockExclusive) {
        Ok(()) => Ok(Lock(fd)),
        Err(Errno::WOULDBLOCK) => Err(DataError("data_busy")),
        Err(_) => Err(DataError("OSError")),
    }
}

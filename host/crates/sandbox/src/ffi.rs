//! The only module with `unsafe` code: libSystem calls Python makes through `ctypes`, and the
//! spawn `_execute` gets from `_posixsubprocess`.
//!
//! Each function copies what it needs out of kernel/libc memory into owned Rust values before
//! returning; parsing happens in safe code (`ports::local_addresses`, `sweep`).

use std::ffi::{c_char, c_int, c_void, CStr, CString};
use std::io;
use std::os::fd::{AsRawFd, BorrowedFd, RawFd};

/// One `struct ifaddrs` entry with an address: its `sa_family` and the first `sa_len` bytes of
/// its `sockaddr` (macOS embeds a link-local IPv6 scope in bytes 2-3 of the address, KAME).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RawInterfaceAddress {
    pub family: u8,
    pub sockaddr: Vec<u8>,
}

/// `getifaddrs(3)`; every entry whose `ifa_addr` is not NULL, in list order.
/// Errors are the `errno` of a failed `getifaddrs` (Python raises `OSError` then).
pub fn getifaddrs() -> Result<Vec<RawInterfaceAddress>, std::io::Error> {
    let mut head: *mut libc::ifaddrs = std::ptr::null_mut();
    // SAFETY: `head` is a valid out-pointer; on success libc owns a list we free below exactly once.
    if unsafe { libc::getifaddrs(&mut head) } != 0 {
        return Err(std::io::Error::last_os_error());
    }
    let mut found = Vec::new();
    let mut node = head;
    while !node.is_null() {
        // SAFETY: `node` is a non-NULL element of the list returned by getifaddrs and not yet freed.
        let item = unsafe { &*node };
        if !item.ifa_addr.is_null() {
            // SAFETY: a non-NULL `ifa_addr` points to a sockaddr whose first two bytes are `sa_len`
            // and `sa_family` (BSD layout), valid until freeifaddrs.
            let (length, family) = unsafe { ((*item.ifa_addr).sa_len as usize, (*item.ifa_addr).sa_family) };
            // SAFETY: the kernel guarantees `sa_len` readable bytes at `ifa_addr` (`ctypes.string_at`
            // reads the same span in Python); copied before the list is freed.
            let bytes = unsafe { std::slice::from_raw_parts(item.ifa_addr as *const u8, length) }.to_vec();
            found.push(RawInterfaceAddress { family, sockaddr: bytes });
        }
        node = item.ifa_next;
    }
    // SAFETY: `head` came from a successful getifaddrs and is freed once; no reference into it survives.
    unsafe { libc::freeifaddrs(head) };
    Ok(found)
}

// ---------------------------------------------------------------------------------------------
// Process inspection for the leftover sweep (`_sandboxed`, `_program_path`, `_working_directories`).


extern "C" {
    /// libsystem_sandbox, re-exported by libSystem: `int sandbox_check(pid_t, const char *op,
    /// enum sandbox_filter_type, ...)`. Python calls it through ctypes with exactly three arguments.
    fn sandbox_check(pid: libc::pid_t, operation: *const c_char, filter: c_int, ...) -> c_int;
}

/// `_sandboxed(pid)`: True only for a process inside a macOS sandbox (`sandbox_check(pid, NULL, 0) == 1`).
pub fn sandboxed(pid: i32) -> bool {
    // SAFETY: a NULL operation with filter type 0 (SANDBOX_FILTER_NONE) asks only "is this pid
    // sandboxed"; no variadic argument is read for that filter type. No memory is passed.
    unsafe { sandbox_check(pid, std::ptr::null(), 0) == 1 }
}

/// `PROC_PIDPATHINFO_MAXSIZE`
const PATH_MAX_SIZE: usize = 4096;

/// `_program_path(pid)` before decoding: the bytes `proc_pidpath` wrote, or None.
pub fn program_path(pid: i32) -> Option<Vec<u8>> {
    let mut buffer = vec![0u8; PATH_MAX_SIZE];
    // SAFETY: `buffer` is a live, writable allocation of exactly PATH_MAX_SIZE bytes, the size passed.
    let size = unsafe { libc::proc_pidpath(pid, buffer.as_mut_ptr().cast::<c_void>(), PATH_MAX_SIZE as u32) };
    if size <= 0 {
        return None;
    }
    buffer.truncate((size as usize).min(PATH_MAX_SIZE));
    Some(buffer)
}

/// `PROC_UID_ONLY`
const PROC_UID_ONLY: u32 = 4;

/// `proc_listpids(PROC_UID_ONLY, uid, ...)` sized like Python: the count the first call reports
/// plus 256 slots. None when either call fails or reports nothing (Python then returns None).
pub fn list_user_pids(uid: u32) -> Option<Vec<i32>> {
    let int = std::mem::size_of::<c_int>();
    // SAFETY: a NULL buffer with size 0 only asks for the needed byte count.
    let size = unsafe { libc::proc_listpids(PROC_UID_ONLY, uid, std::ptr::null_mut(), 0) };
    if size <= 0 {
        return None;
    }
    let mut pids = vec![0 as c_int; size as usize / int + 256];
    let bytes = (pids.len() * int) as c_int;
    // SAFETY: `pids` is a live, writable buffer of `bytes` bytes; the kernel writes at most that.
    let written = unsafe { libc::proc_listpids(PROC_UID_ONLY, uid, pids.as_mut_ptr().cast::<c_void>(), bytes) };
    let count = written / int as c_int;
    if count <= 0 {
        return None;
    }
    pids.truncate((count as usize).min(pids.len()));
    Some(pids)
}

/// The current directory of `pid` from `proc_pidinfo(PROC_PIDVNODEPATHINFO)`, as the bytes before
/// the first NUL of `pvi_cdir.vip_path`; None unless the call returns the whole structure.
pub fn current_directory(pid: i32) -> Option<Vec<u8>> {
    let size = std::mem::size_of::<libc::proc_vnodepathinfo>();
    // SAFETY: proc_vnodepathinfo is plain old data (integers and char arrays); all-zero is valid.
    let mut info: libc::proc_vnodepathinfo = unsafe { std::mem::zeroed() };
    // SAFETY: `info` is a live, writable structure of exactly `size` bytes, the size passed.
    let written = unsafe {
        libc::proc_pidinfo(pid, libc::PROC_PIDVNODEPATHINFO, 0, (&mut info as *mut libc::proc_vnodepathinfo).cast::<c_void>(), size as c_int)
    };
    if written != size as c_int {
        return None;
    }
    // `vip_path` is declared as [[c_char; 32]; 32] (MAXPATHLEN = 1024 contiguous bytes).
    let path: Vec<u8> = info.pvi_cdir.vip_path.iter().flatten().map(|c| *c as u8).collect();
    let end = path.iter().position(|b| *b == 0).unwrap_or(path.len());
    Some(path[..end].to_vec())
}

// ---------------------------------------------------------------------------------------------
// Spawning (`asyncio.create_subprocess_exec(..., start_new_session=True, preexec_fn=limits,
// pass_fds=...)` and `subprocess.run` for lsof/ps).

/// `POSIX_SPAWN_SETSID` (sys/spawn.h, macOS 10.15+; not in the libc crate).
const POSIX_SPAWN_SETSID: c_int = 0x0400;

/// The four limits of `_execute`'s `preexec_fn`, soft = hard, applied in its order.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Limits {
    pub core: u64,
    pub file_size: u64,
    pub open_files: u64,
    pub cpu_seconds: u64,
}

/// Where the child's standard input comes from.
#[derive(Debug, Clone, Copy)]
pub enum Stdin<'a> {
    /// `subprocess.DEVNULL`: `/dev/null` opened `O_RDWR`.
    DevNull,
    Fd(BorrowedFd<'a>),
}

/// One spawn. Every descriptor of the host is closed in the child except 0, 1, 2 (from the file
/// actions) and `inherit` (same numbers): `POSIX_SPAWN_CLOEXEC_DEFAULT`, so a descriptor another
/// thread creates concurrently, before it can set `FD_CLOEXEC`, never reaches the child.
pub struct Spawn<'a> {
    pub path: &'a CStr,
    pub argv: &'a [CString],
    pub envp: &'a [CString],
    pub cwd: Option<&'a CStr>,
    pub stdin: Stdin<'a>,
    pub stdout: BorrowedFd<'a>,
    pub stderr: BorrowedFd<'a>,
    pub inherit: &'a [RawFd],
    /// `start_new_session=True` (setsid in the child).
    pub new_session: bool,
    /// `preexec_fn=limits`. With limits the host forks, the child sets them and replaces itself
    /// with `posix_spawn(POSIX_SPAWN_SETEXEC)`; posix_spawn has no rlimit attribute.
    pub limits: Option<Limits>,
}

fn check(code: c_int) -> io::Result<()> {
    if code == 0 {
        Ok(())
    } else {
        Err(io::Error::from_raw_os_error(code))
    }
}

struct Attributes(libc::posix_spawnattr_t);

impl Drop for Attributes {
    fn drop(&mut self) {
        // SAFETY: initialised by posix_spawnattr_init in `prepare` and destroyed exactly once here.
        unsafe { libc::posix_spawnattr_destroy(&mut self.0) };
    }
}

struct Actions(libc::posix_spawn_file_actions_t);

impl Drop for Actions {
    fn drop(&mut self) {
        // SAFETY: initialised by posix_spawn_file_actions_init in `prepare`, destroyed once here.
        unsafe { libc::posix_spawn_file_actions_destroy(&mut self.0) };
    }
}

extern "C" {
    /// spawn.h (macOS 10.7+): keep `fd` open, same number, under POSIX_SPAWN_CLOEXEC_DEFAULT.
    fn posix_spawn_file_actions_addinherit_np(actions: *mut libc::posix_spawn_file_actions_t, fd: c_int) -> c_int;
}

/// Attributes and file actions, all allocated in the parent before any fork.
fn prepare(spec: &Spawn<'_>, exec_in_place: bool) -> io::Result<(Attributes, Actions)> {
    let mut attributes = Attributes(std::ptr::null_mut());
    // SAFETY: `attributes.0` is a valid out-pointer; on success it owns an allocation freed by Drop.
    check(unsafe { libc::posix_spawnattr_init(&mut attributes.0) })?;
    let mut flags = libc::POSIX_SPAWN_CLOEXEC_DEFAULT | libc::POSIX_SPAWN_SETSIGDEF | libc::POSIX_SPAWN_SETSIGMASK;
    if exec_in_place {
        flags |= libc::POSIX_SPAWN_SETEXEC;
    }
    if spec.new_session {
        flags |= POSIX_SPAWN_SETSID;
    }
    // SAFETY: sigset_t is an integer mask on macOS; the zeroed value is then initialised by
    // sigemptyset, and both sets are only read by the setters below (which copy them).
    unsafe {
        let mut defaults: libc::sigset_t = std::mem::zeroed();
        libc::sigemptyset(&mut defaults);
        // subprocess restore_signals=True: Python resets SIGPIPE and SIGXFSZ (it ignores both) to
        // SIG_DFL in the child. A Rust host ignores SIGPIPE too.
        libc::sigaddset(&mut defaults, libc::SIGPIPE);
        libc::sigaddset(&mut defaults, libc::SIGXFSZ);
        check(libc::posix_spawnattr_setsigdefault(&mut attributes.0, &defaults))?;
        let mut mask: libc::sigset_t = std::mem::zeroed();
        libc::sigemptyset(&mut mask);
        check(libc::posix_spawnattr_setsigmask(&mut attributes.0, &mask))?;
        check(libc::posix_spawnattr_setflags(&mut attributes.0, flags as libc::c_short))?;
    }
    let mut actions = Actions(std::ptr::null_mut());
    // SAFETY: valid out-pointer; on success Drop frees it.
    check(unsafe { libc::posix_spawn_file_actions_init(&mut actions.0) })?;
    // SAFETY: every call receives the initialised actions object and descriptor numbers or a
    // NUL-terminated path that outlive this function's caller (the actions copy the path).
    unsafe {
        match spec.stdin {
            Stdin::DevNull => check(libc::posix_spawn_file_actions_addopen(&mut actions.0, 0, c"/dev/null".as_ptr(), libc::O_RDWR, 0))?,
            Stdin::Fd(fd) => check(libc::posix_spawn_file_actions_adddup2(&mut actions.0, fd.as_raw_fd(), 0))?,
        }
        check(libc::posix_spawn_file_actions_adddup2(&mut actions.0, spec.stdout.as_raw_fd(), 1))?;
        check(libc::posix_spawn_file_actions_adddup2(&mut actions.0, spec.stderr.as_raw_fd(), 2))?;
        for fd in spec.inherit {
            check(posix_spawn_file_actions_addinherit_np(&mut actions.0, *fd))?;
        }
        if let Some(cwd) = spec.cwd {
            check(libc::posix_spawn_file_actions_addchdir_np(&mut actions.0, cwd.as_ptr()))?;
        }
    }
    Ok((attributes, actions))
}

fn pointers(strings: &[CString]) -> Vec<*mut c_char> {
    strings.iter().map(|s| s.as_ptr() as *mut c_char).chain(std::iter::once(std::ptr::null_mut())).collect()
}

/// Start `spec` and return the child's pid. Errors are the spawn's `errno` (the parent sees the
/// child's setrlimit/exec failure through a close-on-exec pipe, like `_posixsubprocess`).
pub fn spawn(spec: &Spawn<'_>) -> io::Result<i32> {
    let argv = pointers(spec.argv);
    let envp = pointers(spec.envp);
    let Some(limits) = spec.limits else {
        let (attributes, actions) = prepare(spec, false)?;
        let mut pid: libc::pid_t = 0;
        // SAFETY: path, argv and envp are NUL-terminated and NULL-terminated arrays that live for
        // the call; attributes and actions are initialised.
        check(unsafe { libc::posix_spawn(&mut pid, spec.path.as_ptr(), &actions.0, &attributes.0, argv.as_ptr(), envp.as_ptr()) })?;
        return Ok(pid);
    };
    let (attributes, actions) = prepare(spec, true)?;
    let (reader, writer) = rustix::pipe::pipe()?;
    rustix::io::fcntl_setfd(&reader, rustix::io::FdFlags::CLOEXEC)?;
    rustix::io::fcntl_setfd(&writer, rustix::io::FdFlags::CLOEXEC)?;
    let resources = [
        (libc::RLIMIT_CORE, limits.core),
        (libc::RLIMIT_FSIZE, limits.file_size),
        (libc::RLIMIT_NOFILE, limits.open_files),
        (libc::RLIMIT_CPU, limits.cpu_seconds),
    ];
    let error_fd = writer.as_raw_fd();
    // Measured: with POSIX_SPAWN_SETEXEC the kernel closes FD_CLOEXEC descriptors before the file
    // actions run, so dup2/inherit of a close-on-exec source fails with EBADF. The child clears
    // the flag on exactly those sources; POSIX_SPAWN_CLOEXEC_DEFAULT still closes every
    // descriptor that is not a dup2 target or inherited.
    let mut sources: Vec<RawFd> = vec![spec.stdout.as_raw_fd(), spec.stderr.as_raw_fd()];
    if let Stdin::Fd(fd) = spec.stdin {
        sources.push(fd.as_raw_fd());
    }
    sources.extend_from_slice(spec.inherit);
    // SAFETY: fork in a multithreaded process. Between fork and exec the child calls only
    // async-signal-safe functions on memory prepared before the fork: fcntl, setrlimit, posix_spawn with
    // POSIX_SPAWN_SETEXEC (a direct __posix_spawn system call on prepared attributes, no
    // allocation), write and _exit. It never returns into Rust code, never unwinds, never locks.
    let pid = unsafe { libc::fork() };
    if pid < 0 {
        return Err(io::Error::last_os_error());
    }
    if pid == 0 {
        // SAFETY: see above; this branch runs only in the child and ends in exec or _exit.
        unsafe {
            let fail = |code: c_int| -> ! {
                let bytes = code.to_ne_bytes();
                libc::write(error_fd, bytes.as_ptr().cast::<c_void>(), bytes.len());
                libc::_exit(127)
            };
            for fd in &sources {
                if libc::fcntl(*fd, libc::F_SETFD, 0) == -1 {
                    fail(*libc::__error());
                }
            }
            for (resource, value) in resources {
                let limit = libc::rlimit { rlim_cur: value, rlim_max: value };
                if libc::setrlimit(resource, &limit) != 0 {
                    fail(*libc::__error());
                }
            }
            let mut ignored: libc::pid_t = 0;
            let code = libc::posix_spawn(&mut ignored, spec.path.as_ptr(), &actions.0, &attributes.0, argv.as_ptr(), envp.as_ptr());
            fail(if code == 0 { libc::EINVAL } else { code });
        }
    }
    drop(writer);
    let mut bytes = [0u8; 4];
    let mut got = 0;
    while got < bytes.len() {
        match rustix::io::read(&reader, &mut bytes[got..]) {
            Ok(0) => break,
            Ok(n) => got += n,
            Err(rustix::io::Errno::INTR) => continue,
            Err(error) => return Err(error.into()),
        }
    }
    if got == 0 {
        return Ok(pid);
    }
    // The child failed before exec: reap it, report its errno.
    let code = if got == bytes.len() { c_int::from_ne_bytes(bytes) } else { libc::EIO };
    if let Some(child) = rustix::process::Pid::from_raw(pid) {
        while let Err(rustix::io::Errno::INTR) = rustix::process::waitpid(Some(child), rustix::process::WaitOptions::empty()) {}
    }
    Err(io::Error::from_raw_os_error(code))
}

/// `F_SETNOSIGPIPE`: a write to this pipe after the reader is gone returns EPIPE instead of
/// raising SIGPIPE in the host (Python ignores SIGPIPE process-wide).
pub fn no_sigpipe(fd: BorrowedFd<'_>) -> io::Result<()> {
    // SAFETY: fcntl on a borrowed, open descriptor with an integer argument; no memory is passed.
    if unsafe { libc::fcntl(fd.as_raw_fd(), libc::F_SETNOSIGPIPE, 1) } == -1 {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

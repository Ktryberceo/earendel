//! `subprocess.Popen(..., start_new_session=True)` with CPython's descriptor rule (`close_fds=True`:
//! only 0, 1 and 2 reach the child), through `posix_spawn` with `POSIX_SPAWN_CLOEXEC_DEFAULT` and
//! `POSIX_SPAWN_SETSID`.

use earendel_host::resident_model::io::PyExc;
use std::ffi::CString;
use std::os::raw::c_char;
use std::os::unix::ffi::OsStrExt;

/// `<spawn.h>`: start the child in a new session (macOS 10.15+).
const POSIX_SPAWN_SETSID: libc::c_int = 0x0400;

/// Where a standard descriptor of the child comes from.
#[derive(Clone, Copy)]
pub enum Stdio {
    /// The parent's own descriptor with the same number.
    Inherit,
    /// `subprocess.DEVNULL`
    Null,
    /// A descriptor of the parent, duplicated onto the standard number.
    Fd(i32),
}

fn cstr(s: &[u8]) -> Result<CString, PyExc> {
    CString::new(s).map_err(|_| PyExc::new("ValueError", "embedded null byte"))
}

/// Spawn `argv` (`argv[0]` is searched on `PATH` when it has no slash) and return its pid.
pub fn spawn(argv: &[std::ffi::OsString], env: Option<&[(std::ffi::OsString, std::ffi::OsString)]>, stdio: [Stdio; 3], setsid: bool) -> Result<libc::pid_t, PyExc> {
    let args: Vec<CString> = argv.iter().map(|a| cstr(a.as_bytes())).collect::<Result<_, _>>()?;
    let mut arg_ptrs: Vec<*mut c_char> = args.iter().map(|a| a.as_ptr() as *mut c_char).collect();
    arg_ptrs.push(std::ptr::null_mut());
    let env_pairs: Vec<(std::ffi::OsString, std::ffi::OsString)> = match env {
        Some(e) => e.to_vec(),
        None => std::env::vars_os().collect(),
    };
    let envs: Vec<CString> = env_pairs
        .iter()
        .map(|(k, v)| {
            let mut kv = k.as_bytes().to_vec();
            kv.push(b'=');
            kv.extend_from_slice(v.as_bytes());
            cstr(&kv)
        })
        .collect::<Result<_, _>>()?;
    let mut env_ptrs: Vec<*mut c_char> = envs.iter().map(|e| e.as_ptr() as *mut c_char).collect();
    env_ptrs.push(std::ptr::null_mut());
    let devnull = cstr(b"/dev/null")?;
    // SAFETY: the attribute and file-action objects are initialised, used and destroyed here;
    // every pointer handed to posix_spawn outlives the call.
    unsafe {
        let mut actions: libc::posix_spawn_file_actions_t = std::mem::zeroed();
        let mut attr: libc::posix_spawnattr_t = std::mem::zeroed();
        libc::posix_spawn_file_actions_init(&mut actions);
        libc::posix_spawnattr_init(&mut attr);
        let mut flags = libc::POSIX_SPAWN_CLOEXEC_DEFAULT;
        if setsid {
            flags |= POSIX_SPAWN_SETSID;
        }
        libc::posix_spawnattr_setflags(&mut attr, flags as libc::c_short);
        for (target, how) in stdio.iter().enumerate() {
            let target = target as i32;
            match how {
                Stdio::Inherit => {
                    libc::posix_spawn_file_actions_adddup2(&mut actions, target, target);
                }
                Stdio::Null => {
                    let mode = if target == 0 { libc::O_RDONLY } else { libc::O_WRONLY };
                    libc::posix_spawn_file_actions_addopen(&mut actions, target, devnull.as_ptr(), mode, 0);
                }
                Stdio::Fd(fd) => {
                    libc::posix_spawn_file_actions_adddup2(&mut actions, *fd, target);
                }
            }
        }
        let mut pid: libc::pid_t = 0;
        let program = &args[0];
        let rc = if argv[0].as_bytes().contains(&b'/') {
            libc::posix_spawn(&mut pid, program.as_ptr(), &actions, &attr, arg_ptrs.as_ptr(), env_ptrs.as_ptr())
        } else {
            libc::posix_spawnp(&mut pid, program.as_ptr(), &actions, &attr, arg_ptrs.as_ptr(), env_ptrs.as_ptr())
        };
        libc::posix_spawn_file_actions_destroy(&mut actions);
        libc::posix_spawnattr_destroy(&mut attr);
        if rc != 0 {
            return Err(PyExc::os(i64::from(rc), Some(std::path::Path::new(&argv[0]))));
        }
        Ok(pid)
    }
}

/// `waitpid(pid, 0)`: the returncode as Python reports it (negative for a signal).
pub fn wait(pid: libc::pid_t) -> i32 {
    let mut status = 0;
    loop {
        // SAFETY: plain syscall.
        let rc = unsafe { libc::waitpid(pid, &mut status, 0) };
        if rc == pid {
            break;
        }
        if rc < 0 && std::io::Error::last_os_error().kind() != std::io::ErrorKind::Interrupted {
            return 1;
        }
    }
    decode(status)
}

/// `waitpid(pid, WNOHANG)`: `Some(returncode)` once the child has exited.
pub fn try_wait(pid: libc::pid_t) -> Option<i32> {
    let mut status = 0;
    // SAFETY: plain syscall.
    let rc = unsafe { libc::waitpid(pid, &mut status, libc::WNOHANG) };
    (rc == pid).then(|| decode(status))
}

fn decode(status: i32) -> i32 {
    if libc::WIFEXITED(status) {
        libc::WEXITSTATUS(status)
    } else if libc::WIFSIGNALED(status) {
        -libc::WTERMSIG(status)
    } else {
        1
    }
}

/// `shutil.which(name)` on `PATH`.
pub fn which(name: &str) -> Option<std::path::PathBuf> {
    let path = std::env::var_os("PATH")?;
    std::env::split_paths(&path).map(|d| d.join(name)).find(|p| {
        use std::os::unix::fs::PermissionsExt;
        std::fs::metadata(p).map(|m| m.is_file() && m.permissions().mode() & 0o111 != 0).unwrap_or(false)
    })
}

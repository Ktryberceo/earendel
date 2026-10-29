//! Host helper processes that run outside the sandbox: `xcrun`, `node --help`, `rustup which`,
//! `codesign`, `ditto`, `swiftc`, `lsof`, `ps` and the screen-pattern fixture.
//!
//! Python starts them with `subprocess.run(argv, capture_output=True, timeout=..., env=...)` or
//! `subprocess.Popen`. Here every one goes through [`ffi::spawn`] (`POSIX_SPAWN_CLOEXEC_DEFAULT`):
//! `std::process::Command` lets a concurrently created descriptor (another run's output pipe)
//! reach the child, measured in slice 2.

use std::ffi::CString;
use std::os::fd::{AsFd, OwnedFd};
use std::os::unix::ffi::OsStrExt;
use std::path::Path;
use std::time::{Duration, Instant};

use rustix::event::{PollFd, PollFlags, Timespec};
use rustix::io::Errno;
use rustix::process::{Pid, Signal, WaitOptions};

use crate::ffi;

/// What `subprocess.run` returns when it returns: the exit status (minus the signal) and output.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct HostOutput {
    pub code: i32,
    pub stdout: Vec<u8>,
    pub stderr: Vec<u8>,
}

/// What `subprocess.run` raises.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum HostError {
    /// `OSError` from the spawn (the errno, e.g. ENOENT for a missing program).
    Os(i32),
    /// `ValueError`: an argument or environment entry holds NUL.
    Value,
    /// `subprocess.TimeoutExpired` (the child was killed and reaped).
    Timeout,
}

/// The environment a host child gets: exactly `env`, or the host's own when `None`.
fn environment(env: Option<&[(&str, &str)]>) -> Result<Vec<CString>, HostError> {
    match env {
        Some(pairs) => pairs
            .iter()
            .map(|(k, v)| CString::new(format!("{k}={v}")).map_err(|_| HostError::Value))
            .collect(),
        None => Ok(std::env::vars_os()
            .filter_map(|(k, v)| {
                let mut entry = k.as_bytes().to_vec();
                entry.push(b'=');
                entry.extend_from_slice(v.as_bytes());
                CString::new(entry).ok()
            })
            .collect()),
    }
}

fn cloexec_pipe() -> Result<(OwnedFd, OwnedFd), HostError> {
    let (reader, writer) = rustix::pipe::pipe().map_err(|e| HostError::Os(e.raw_os_error()))?;
    for fd in [&reader, &writer] {
        rustix::io::fcntl_setfd(fd, rustix::io::FdFlags::CLOEXEC)
            .map_err(|e| HostError::Os(e.raw_os_error()))?;
    }
    Ok((reader, writer))
}

/// The program `subprocess` executes for `argv[0]`: a name without `/` is looked up in `PATH`
/// (the child's `env` PATH when given, as `os.execvpe` does, else the host's).
fn executable(argv0: &str, env: Option<&[(&str, &str)]>) -> Option<String> {
    if argv0.contains('/') {
        return Some(argv0.to_owned());
    }
    let path = match env {
        Some(pairs) => pairs
            .iter()
            .find(|(k, _)| *k == "PATH")
            .map(|(_, v)| (*v).to_owned()),
        None => std::env::var("PATH").ok(),
    }
    .unwrap_or_else(|| "/bin:/usr/bin".to_owned());
    path.split(':')
        .map(|dir| {
            if dir.is_empty() {
                argv0.to_owned()
            } else {
                format!("{dir}/{argv0}")
            }
        })
        .find(|candidate| {
            rustix::fs::access(candidate.as_str(), rustix::fs::Access::EXEC_OK).is_ok()
                && !Path::new(candidate).is_dir()
        })
}

/// `subprocess.run(argv, capture_output=True, timeout=timeout, env=env)`: both outputs read to
/// end of file; on timeout the child is killed, reaped and [`HostError::Timeout`] returned.
pub fn run(
    argv: &[&str],
    env: Option<&[(&str, &str)]>,
    timeout: Duration,
) -> Result<HostOutput, HostError> {
    let args: Vec<CString> = argv
        .iter()
        .map(|a| CString::new(*a).map_err(|_| HostError::Value))
        .collect::<Result<_, _>>()?;
    let envp = environment(env)?;
    let program =
        executable(argv.first().copied().unwrap_or(""), env).ok_or(HostError::Os(libc::ENOENT))?;
    let path = CString::new(program).map_err(|_| HostError::Value)?;
    let (out_r, out_w) = cloexec_pipe()?;
    let (err_r, err_w) = cloexec_pipe()?;
    let pid = ffi::spawn(&ffi::Spawn {
        path: &path,
        argv: &args,
        envp: &envp,
        cwd: None,
        stdin: ffi::Stdin::DevNull,
        stdout: out_w.as_fd(),
        stderr: err_w.as_fd(),
        inherit: &[],
        new_session: false,
        limits: None,
    })
    .map_err(|e| HostError::Os(e.raw_os_error().unwrap_or(libc::EIO)))?;
    drop(out_w);
    drop(err_w);
    let child = Pid::from_raw(pid).ok_or(HostError::Os(libc::ECHILD))?;
    let deadline = Instant::now() + timeout;
    let mut outputs = [(out_r, Vec::new(), false), (err_r, Vec::new(), false)];
    let mut timed_out = false;
    while outputs.iter().any(|(_, _, done)| !done) {
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            timed_out = true;
            break;
        }
        let open: Vec<usize> = (0..outputs.len()).filter(|i| !outputs[*i].2).collect();
        let mut fds: Vec<PollFd<'_>> = open
            .iter()
            .map(|i| PollFd::new(&outputs[*i].0, PollFlags::IN))
            .collect();
        let wait = Timespec {
            tv_sec: remaining.as_secs() as i64,
            tv_nsec: i64::from(remaining.subsec_nanos()),
        };
        match rustix::event::poll(&mut fds, Some(&wait)) {
            Ok(_) | Err(Errno::INTR) => {}
            Err(_) => break,
        }
        let ready: Vec<bool> = fds.iter().map(|fd| !fd.revents().is_empty()).collect();
        drop(fds);
        for (slot, is_ready) in open.into_iter().zip(ready) {
            if !is_ready {
                continue;
            }
            let mut buffer = [0u8; 8192];
            let (fd, data, done) = &mut outputs[slot];
            match rustix::io::read(&*fd, &mut buffer) {
                Ok(0) => *done = true,
                Ok(n) => data.extend_from_slice(&buffer[..n]),
                Err(Errno::INTR) | Err(Errno::AGAIN) => {}
                Err(_) => *done = true,
            }
        }
    }
    if timed_out {
        let _ = rustix::process::kill_process(child, Signal::KILL);
    }
    let code = reap(child);
    if timed_out {
        return Err(HostError::Timeout);
    }
    let [(_, stdout, _), (_, stderr, _)] = outputs;
    Ok(HostOutput {
        code,
        stdout,
        stderr,
    })
}

/// Block until `pid` is reaped; `Popen.returncode` (the exit status, or minus the signal).
fn reap(pid: Pid) -> i32 {
    loop {
        match rustix::process::waitpid(Some(pid), WaitOptions::empty()) {
            Ok(Some((_, status))) => {
                return status
                    .exit_status()
                    .or_else(|| status.terminating_signal().map(|s| -s))
                    .unwrap_or(-1)
            }
            Ok(None) | Err(Errno::INTR) => continue,
            Err(_) => return -libc::SIGKILL,
        }
    }
}

/// `subprocess.Popen(argv, stdout=DEVNULL, stderr=DEVNULL)`: a host child that runs beside the
/// caller (the screen-pattern fixture of `observe_app`).
#[derive(Debug)]
pub struct Detached {
    pid: Pid,
    reaped: bool,
}

impl Detached {
    pub fn spawn(argv: &[&str]) -> Result<Detached, HostError> {
        let args: Vec<CString> = argv
            .iter()
            .map(|a| CString::new(*a).map_err(|_| HostError::Value))
            .collect::<Result<_, _>>()?;
        let envp = environment(None)?;
        let program = executable(argv.first().copied().unwrap_or(""), None)
            .ok_or(HostError::Os(libc::ENOENT))?;
        let path = CString::new(program).map_err(|_| HostError::Value)?;
        let null = rustix::fs::open(
            "/dev/null",
            rustix::fs::OFlags::WRONLY | rustix::fs::OFlags::CLOEXEC,
            rustix::fs::Mode::empty(),
        )
        .map_err(|e| HostError::Os(e.raw_os_error()))?;
        let pid = ffi::spawn(&ffi::Spawn {
            path: &path,
            argv: &args,
            envp: &envp,
            cwd: None,
            stdin: ffi::Stdin::DevNull,
            stdout: null.as_fd(),
            stderr: null.as_fd(),
            inherit: &[],
            new_session: false,
            limits: None,
        })
        .map_err(|e| HostError::Os(e.raw_os_error().unwrap_or(libc::EIO)))?;
        Ok(Detached {
            pid: Pid::from_raw(pid).ok_or(HostError::Os(libc::ECHILD))?,
            reaped: false,
        })
    }

    /// `terminate()`, then `wait(timeout=5)`, then `kill()` when it did not end in time.
    pub fn stop(&mut self) {
        if self.reaped {
            return;
        }
        let _ = rustix::process::kill_process(self.pid, Signal::TERM);
        let deadline = Instant::now() + Duration::from_secs(5);
        loop {
            match rustix::process::waitpid(Some(self.pid), WaitOptions::NOHANG) {
                Ok(Some(_)) | Err(Errno::CHILD) => {
                    self.reaped = true;
                    return;
                }
                Ok(None) | Err(Errno::INTR) if Instant::now() < deadline => {
                    std::thread::sleep(Duration::from_millis(20))
                }
                _ => break,
            }
        }
        let _ = rustix::process::kill_process(self.pid, Signal::KILL);
        reap(self.pid);
        self.reaped = true;
    }
}

impl Drop for Detached {
    fn drop(&mut self) {
        self.stop();
    }
}

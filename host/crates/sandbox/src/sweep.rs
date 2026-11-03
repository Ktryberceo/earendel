//! The leftover sweep: `Workspace._sweep` with `_working_directories`, `_program_path` and
//! `_sandboxed` (LEARNINGS 2026-10-19, 2026-10-24, 2026-10-25).
//!
//! A child can leave the run's process group (setsid) and survive the `killpg` in `_execute`;
//! it then keeps the output pipes open. The sweep kills it before the output is drained.

use std::collections::{BTreeSet, HashMap};
use std::ffi::CString;
use std::os::fd::AsFd;
use std::time::{Duration, Instant};

use crate::ffi;
use crate::policy::{PyPath, Tools};

/// `{pid: current directory}` in insertion order (a Python dict: a repeated pid keeps its first
/// position and takes the last value).
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Directories {
    rows: Vec<(i32, String)>,
    index: HashMap<i32, usize>,
}

impl Directories {
    pub fn insert(&mut self, pid: i32, directory: String) {
        match self.index.get(&pid) {
            Some(at) => self.rows[*at].1 = directory,
            None => {
                self.index.insert(pid, self.rows.len());
                self.rows.push((pid, directory));
            }
        }
    }

    pub fn get(&self, pid: i32) -> Option<&str> {
        self.index.get(&pid).map(|at| self.rows[*at].1.as_str())
    }

    pub fn rows(&self) -> &[(i32, String)] {
        &self.rows
    }

    pub fn len(&self) -> usize {
        self.rows.len()
    }

    pub fn is_empty(&self) -> bool {
        self.rows.is_empty()
    }
}

/// `_working_directories()`: `{pid: current directory}` of this user's processes from libproc, or
/// None if unavailable.
///
/// The same source lsof reads, without lsof: 2026-10-24, lsof took 0.38 s of the 0.47 s each
/// sandboxed command cost; this takes a few milliseconds.
pub fn working_directories() -> Option<Directories> {
    let uid = rustix::process::getuid().as_raw();
    let mut found = Directories::default();
    for pid in ffi::list_user_pids(uid)? {
        if pid > 0 {
            if let Some(raw) = ffi::current_directory(pid) {
                found.insert(pid, String::from_utf8_lossy(&raw).into_owned());
            }
        }
    }
    Some(found)
}

/// `str.strip()` without arguments: Python's whitespace is Unicode White_Space plus the
/// information separators U+001C..U+001F.
pub(crate) fn py_strip(text: &str) -> &str {
    text.trim_matches(|c: char| c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c))
}

/// A host helper process (`subprocess.run(argv, capture_output=True, timeout=..., env=...)`):
/// its stdout, or None on a spawn error or timeout (the child is then killed and reaped).
/// Spawned like every host child: no descriptor but 0, 1, 2 reaches it.
pub fn capture(argv: &[&str], env: Option<&[(&str, &str)]>, timeout: Duration) -> Option<Vec<u8>> {
    let args: Vec<CString> = argv
        .iter()
        .map(|a| CString::new(*a).ok())
        .collect::<Option<_>>()?;
    let envp: Vec<CString> = match env {
        Some(pairs) => pairs
            .iter()
            .map(|(k, v)| CString::new(format!("{k}={v}")).ok())
            .collect::<Option<_>>()?,
        None => std::env::vars_os()
            .filter_map(|(k, v)| {
                use std::os::unix::ffi::OsStrExt;
                let mut entry = k.as_bytes().to_vec();
                entry.push(b'=');
                entry.extend_from_slice(v.as_bytes());
                CString::new(entry).ok()
            })
            .collect(),
    };
    let (out_r, out_w) = rustix::pipe::pipe().ok()?;
    let (err_r, err_w) = rustix::pipe::pipe().ok()?;
    for fd in [&out_r, &out_w, &err_r, &err_w] {
        rustix::io::fcntl_setfd(fd, rustix::io::FdFlags::CLOEXEC).ok()?;
    }
    let pid = ffi::spawn(&ffi::Spawn {
        path: &args[0],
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
    .ok()?;
    drop(out_w);
    drop(err_w);
    let child = rustix::process::Pid::from_raw(pid)?;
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
        let mut fds: Vec<rustix::event::PollFd<'_>> = open
            .iter()
            .map(|i| rustix::event::PollFd::new(&outputs[*i].0, rustix::event::PollFlags::IN))
            .collect();
        let wait = rustix::event::Timespec {
            tv_sec: remaining.as_secs() as i64,
            tv_nsec: i64::from(remaining.subsec_nanos()),
        };
        match rustix::event::poll(&mut fds, Some(&wait)) {
            Ok(_) | Err(rustix::io::Errno::INTR) => {}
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
                Err(rustix::io::Errno::INTR) | Err(rustix::io::Errno::AGAIN) => {}
                Err(_) => *done = true,
            }
        }
    }
    if timed_out {
        let _ = rustix::process::kill_process(child, rustix::process::Signal::KILL);
    }
    while let Err(rustix::io::Errno::INTR) =
        rustix::process::waitpid(Some(child), rustix::process::WaitOptions::empty())
    {}
    if timed_out {
        return None;
    }
    let [(_, stdout, _), _] = outputs;
    Some(stdout)
}

/// The lsof fallback of `_sweep` when libproc is unavailable; None when lsof cannot run.
pub fn lsof_directories() -> Option<Directories> {
    let uid = rustix::process::getuid().as_raw().to_string();
    let listing = capture(
        &[
            "/usr/sbin/lsof",
            "-nP",
            "-a",
            "-d",
            "cwd",
            "-u",
            &uid,
            "-Fpn",
        ],
        Some(&[("PATH", "/usr/bin:/bin")]),
        Duration::from_secs(10),
    )?;
    let listing = String::from_utf8_lossy(&listing);
    let mut directories = Directories::default();
    let mut pid: Option<i32> = None;
    for line in py_splitlines(&listing) {
        if let Some(rest) = line.strip_prefix('p') {
            // `int(line[1:]) if line[1:].isdigit() else None`; a pid of 0 is falsy below.
            pid = if !rest.is_empty() && rest.chars().all(|c| c.is_ascii_digit()) {
                rest.parse().ok()
            } else {
                None
            };
        } else if let Some(rest) = line.strip_prefix('n') {
            if let Some(found) = pid.filter(|p| *p != 0) {
                directories.insert(found, rest.to_owned());
            }
        }
    }
    Some(directories)
}

/// `str.splitlines()` (without keepends): Python's line boundaries.
pub(crate) fn py_splitlines(text: &str) -> Vec<&str> {
    let mut lines = Vec::new();
    let mut start = 0;
    let mut chars = text.char_indices().peekable();
    while let Some((at, c)) = chars.next() {
        let boundary = matches!(
            c,
            '\n' | '\r'
                | '\u{0b}'
                | '\u{0c}'
                | '\u{1c}'
                | '\u{1d}'
                | '\u{1e}'
                | '\u{85}'
                | '\u{2028}'
                | '\u{2029}'
        );
        if boundary {
            lines.push(&text[start..at]);
            let mut end = at + c.len_utf8();
            if c == '\r' {
                if let Some((_, '\n')) = chars.peek() {
                    chars.next();
                    end += 1;
                }
            }
            start = end;
        }
    }
    if start < text.len() {
        lines.push(&text[start..]);
    }
    lines
}

/// `os.path.realpath(path)` (non-strict, Python 3.15): absolute, symlinks resolved component by
/// component, `..` applied to the resolved prefix, a component that cannot be queried kept as is.
/// Symlink loops end after 40 links with the unresolved link kept (Python: on the revisit).
pub fn py_realpath(path: &str) -> String {
    let mut rest: Vec<String> = path
        .trim_end_matches('/')
        .split('/')
        .rev()
        .map(str::to_owned)
        .collect();
    let mut resolved: Vec<String> = if path.starts_with('/') {
        Vec::new()
    } else {
        let cwd = std::env::current_dir()
            .map(|p| p.to_string_lossy().into_owned())
            .unwrap_or_default();
        cwd.split('/')
            .filter(|p| !p.is_empty())
            .map(str::to_owned)
            .collect()
    };
    let mut links = 0;
    while let Some(name) = rest.pop() {
        if name.is_empty() || name == "." {
            continue;
        }
        if name == ".." {
            resolved.pop();
            continue;
        }
        resolved.push(name);
        let candidate = format!("/{}", resolved.join("/"));
        let Ok(meta) = std::fs::symlink_metadata(&candidate) else {
            continue;
        };
        if !meta.file_type().is_symlink() || links >= 40 {
            continue;
        }
        let Ok(target) = std::fs::read_link(&candidate) else {
            continue;
        };
        links += 1;
        resolved.pop();
        let target = target.to_string_lossy().into_owned();
        if target.starts_with('/') {
            resolved.clear();
        }
        rest.extend(target.split('/').rev().map(str::to_owned));
    }
    format!("/{}", resolved.join("/"))
}

/// Which programs a leftover may run, besides those from the allowed homes: `_sweep(programs)`.
/// The homes: by installation directory, because macOS reports Python as the framework's inner
/// Python.app binary, not the bin/python3.x path the workspace starts.
pub fn homes(root: &str, tools: &Tools) -> BTreeSet<String> {
    let mut homes: BTreeSet<String> = tools
        .items()
        .into_iter()
        .filter(|(name, path)| {
            path.is_some() && matches!(*name, "python" | "node" | "ffmpeg" | "ffprobe")
        })
        .map(|(_, path)| {
            PyPath::new(path.unwrap_or_default())
                .parent()
                .parent()
                .as_string()
                + "/"
        })
        .collect();
    homes.insert(PyPath::new(root).join("build").as_string() + "/"); // the project's own programs (launch_cli)
    homes
}

/// `Workspace._sweep(programs)`: kill what a run left behind outside its process group.
///
/// A child can leave the group (setsid) and survive the killpg in _execute. A leftover is
/// identified by three facts together: it runs inside a macOS sandbox (sandbox_check; the
/// person's own processes never do), from this workspace (current directory inside it), and
/// its program is one the sandbox lets children execute or one of the project's built
/// programs. A Python the person starts in a terminal inside the project is never touched.
pub fn sweep(root: &str, tools: &Tools, programs: &BTreeSet<String>) -> Vec<i32> {
    sweep_sparing(root, tools, programs, &[])
}

/// [`sweep`] that leaves alone the processes of the runs whose markers are `spare` (another run
/// beside this one: a background server and the command that talks to it).
pub fn sweep_sparing(root: &str, tools: &Tools, programs: &BTreeSet<String>, spare: &[String]) -> Vec<i32> {
    let directories = match working_directories() {
        Some(found) => found,
        None => match lsof_directories() {
            Some(found) => found,
            None => return Vec::new(),
        },
    };
    sweep_directories_sparing(root, tools, programs, &directories, spare)
}

/// The sweep over a given directory table (libproc's or lsof's).
pub fn sweep_directories(
    root: &str,
    tools: &Tools,
    programs: &BTreeSet<String>,
    directories: &Directories,
) -> Vec<i32> {
    sweep_directories_sparing(root, tools, programs, directories, &[])
}

/// [`sweep_directories`] without the processes of the runs whose markers are `spare`.
pub fn sweep_directories_sparing(
    root: &str,
    tools: &Tools,
    programs: &BTreeSet<String>,
    directories: &Directories,
    spare: &[String],
) -> Vec<i32> {
    let homes = homes(root, tools);
    let own = std::process::id() as i32;
    let inside = format!("{root}/");
    let mut killed = Vec::new();
    for (pid, cwd) in directories.rows() {
        let pid = *pid;
        if pid == own || cwd != root && !cwd.starts_with(&inside) {
            continue;
        }
        let program = match ffi::program_path(pid) {
            Some(raw) => String::from_utf8_lossy(&raw).into_owned(),
            None => match capture(
                &["/bin/ps", "-o", "comm=", "-p", &pid.to_string()],
                None,
                Duration::from_secs(5),
            ) {
                Some(out) => py_strip(&String::from_utf8_lossy(&out)).to_owned(),
                None => continue,
            },
        };
        if program.is_empty() {
            continue;
        }
        let real = py_realpath(&program);
        if (homes.iter().any(|home| real.starts_with(home.as_str())) || programs.contains(&real))
            && ffi::sandboxed(pid)
            && !spare.iter().any(|marker| ffi::sandbox_allows_lookup(pid, marker) == Some(true))
        {
            if let Some(target) = rustix::process::Pid::from_raw(pid) {
                // ProcessLookupError and PermissionError are ignored, like Python.
                if rustix::process::kill_process(target, rustix::process::Signal::KILL).is_ok() {
                    killed.push(pid);
                }
            }
        }
    }
    killed
}

/// D10 (M1, stricter than Python): kill every process of this user that runs the profile whose
/// run marker is `marker` ([`crate::policy::run_marker`]), wherever it stands and whatever it
/// runs, repeating until a round finds none; the pids killed.
///
/// Python's three facts (sandboxed, current directory in the workspace, program from an allowed
/// home) let a leftover escape with `setsid` + `chdir("/")` or by exec'ing an allowed program
/// outside the homes (security review M1). Here a process matches only when all of these hold:
/// it is sandboxed (`sandbox_check(pid, NULL, 0) == 1`: the person's own processes never are);
/// its sandbox allows looking up `marker` (only this run's profile names it); and its sandbox
/// denies a fresh control name (a broad sandbox such as `(allow default)`, Claude Code's or a
/// verifier's, allows both and never matches). Sandboxes are inherited and `sandbox-exec` cannot
/// be nested, so a descendant of the run can neither leave the marker nor fake it.
pub fn sweep_marker(marker: &str) -> Vec<i32> {
    let uid = rustix::process::getuid().as_raw();
    let own = std::process::id() as i32;
    let control = format!(
        "{}control-{}",
        crate::policy::RUN_MARKER_PREFIX,
        crate::exec::uuid4_hex()
    );
    let deadline = Instant::now() + Duration::from_secs(3);
    let mut killed: Vec<i32> = Vec::new();
    let mut quiet_rounds = 0;
    // A process may still fork while its SIGKILL is pending: two consecutive rounds without a
    // new match, a few milliseconds apart, end the sweep.
    while quiet_rounds < 2 && Instant::now() < deadline {
        let Some(pids) = ffi::list_user_pids(uid) else {
            break;
        };
        let mut found = false;
        for pid in pids {
            if pid <= 0 || pid == own || killed.contains(&pid) || !ffi::sandboxed(pid) {
                continue;
            }
            if ffi::sandbox_allows_lookup(pid, marker) != Some(true)
                || ffi::sandbox_allows_lookup(pid, &control) != Some(false)
            {
                continue;
            }
            if let Some(target) = rustix::process::Pid::from_raw(pid) {
                if rustix::process::kill_process(target, rustix::process::Signal::KILL).is_ok() {
                    killed.push(pid);
                    found = true;
                }
            }
        }
        quiet_rounds = if found { 0 } else { quiet_rounds + 1 };
        std::thread::sleep(Duration::from_millis(5));
    }
    killed
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn splitlines_matches_python_boundaries() {
        assert_eq!(
            py_splitlines("a\nb\r\nc\rd\u{85}e\u{2028}f\u{1c}g\n"),
            ["a", "b", "c", "d", "e", "f", "g"]
        );
        assert_eq!(py_splitlines(""), Vec::<&str>::new());
        assert_eq!(py_splitlines("\n\n"), ["", ""]);
        assert_eq!(py_splitlines("x"), ["x"]);
    }

    #[test]
    fn strip_matches_python_whitespace() {
        assert_eq!(py_strip("\u{1f} /bin/sleep\n\u{a0}"), "/bin/sleep");
    }

    #[test]
    fn realpath_resolves_links_and_keeps_missing_tails() {
        assert_eq!(py_realpath("/tmp"), "/private/tmp");
        assert_eq!(
            py_realpath("/tmp/earendel-missing-x/../y"),
            "/private/tmp/y"
        );
        assert_eq!(py_realpath("/"), "/");
        assert_eq!(py_realpath("/usr/bin/../bin/true"), "/usr/bin/true");
    }

    #[test]
    fn directories_keep_first_position_and_last_value() {
        let mut d = Directories::default();
        d.insert(5, "a".into());
        d.insert(3, "b".into());
        d.insert(5, "c".into());
        assert_eq!(d.rows(), &[(5, "c".to_owned()), (3, "b".to_owned())]);
    }
}

//! Every program the host process starts with `std::process::Command` starts from [`command`]: the
//! child keeps only its standard streams and what `Command` itself hands it.
//!
//! macOS has no `pipe2`/`SOCK_CLOEXEC`: close-on-exec is set on a new pipe or socket in a second
//! step. Before the program starts, [`command`]'s child closes every descriptor above the standard
//! three that is not marked close-on-exec; the ones marked (Rust's own exec-error pipe among them)
//! close at exec as always. A child of the host process thus keeps only its standard streams and
//! what `Command` hands it, whatever another thread is opening at that moment. The host's other
//! children go through `earendel_sandbox::ffi::spawn` (`POSIX_SPAWN_CLOEXEC_DEFAULT`), which gives
//! the same guarantee.

use std::ffi::OsStr;
use std::os::unix::process::CommandExt;
use std::process::Command;

/// A `Command` for `program` whose child inherits no stray descriptor.
pub fn command(program: impl AsRef<OsStr>) -> Command {
    let mut c = Command::new(program);
    // SAFETY: the closure runs in the forked child before exec and calls only getrlimit, fcntl and
    // close, which are async-signal-safe; it allocates nothing and touches no lock.
    unsafe {
        c.pre_exec(|| {
            close_stray_descriptors();
            Ok(())
        });
    }
    c
}

/// Closes every descriptor from 3 up to the open-files limit (at most 65,536) that is not marked
/// close-on-exec. Async-signal-safe.
fn close_stray_descriptors() {
    let mut limit = libc::rlimit { rlim_cur: 0, rlim_max: 0 };
    // SAFETY: plain system calls on integers and a local struct.
    unsafe {
        let top = if libc::getrlimit(libc::RLIMIT_NOFILE, &mut limit) == 0 { limit.rlim_cur.min(65_536) as libc::c_int } else { 10_240 };
        for fd in 3..top {
            let flags = libc::fcntl(fd, libc::F_GETFD);
            if flags >= 0 && flags & libc::FD_CLOEXEC == 0 {
                libc::close(fd);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A descriptor open without close-on-exec when the host starts a child (what a pipe made by
    /// another thread is for a moment) is not in the child; a plain `Command` would hand it over.
    #[test]
    fn a_child_never_keeps_a_descriptor_the_host_left_open() {
        let mut fds = [0 as libc::c_int; 2];
        // SAFETY: a fresh pipe whose ends are moved to high numbers without close-on-exec, all
        // closed below.
        let (r, w) = unsafe {
            assert_eq!(libc::pipe(fds.as_mut_ptr()), 0);
            let r = libc::fcntl(fds[0], libc::F_DUPFD, 200);
            let w = libc::fcntl(fds[1], libc::F_DUPFD, 200);
            libc::close(fds[0]);
            libc::close(fds[1]);
            (r, w)
        };
        assert!(r >= 200 && w >= 200);
        let script = format!("for fd in 0 1 2 {r} {w}; do if [ -e /dev/fd/$fd ]; then echo $fd; fi; done");
        let open_in = |mut c: Command| -> Vec<i32> {
            let out = c.args(["-c", &script]).output().unwrap();
            String::from_utf8_lossy(&out.stdout).split_whitespace().filter_map(|n| n.parse().ok()).collect()
        };
        let guarded = open_in(command("/bin/sh"));
        let plain = open_in(Command::new("/bin/sh"));
        // SAFETY: closing the descriptors made above.
        unsafe {
            libc::close(r);
            libc::close(w);
        }
        assert_eq!(plain, vec![0, 1, 2, r, w], "the control: a plain Command hands them over");
        assert_eq!(guarded, vec![0, 1, 2], "only the standard streams reach the child");
    }

    /// No program in the host process (the host crate and the crates it links) is started with a
    /// bare `Command::new` outside tests: each goes through [`command`] (or
    /// `earendel_sandbox::ffi::spawn`).
    #[test]
    fn every_child_of_the_host_process_starts_from_the_guarded_command() {
        fn walk(dir: &std::path::Path, out: &mut Vec<std::path::PathBuf>) {
            for entry in std::fs::read_dir(dir).unwrap().flatten() {
                let path = entry.path();
                let name = entry.file_name().to_string_lossy().into_owned();
                if path.is_dir() {
                    if name != "bin" && name != "tests" {
                        walk(&path, out);
                    }
                } else if name.ends_with(".rs") && name != "tests.rs" && !name.ends_with("_tests.rs") {
                    out.push(path);
                }
            }
        }
        let crates = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("..");
        let mut files = vec![];
        for linked in ["host", "job", "sandbox", "data", "core", "web", "documents", "tables", "media", "address", "i18n", "pycompat"] {
            walk(&crates.join(linked).join("src"), &mut files);
        }
        assert!(files.len() > 100, "the sources were found: {}", files.len());
        let needle = ["Command", "::new("].concat();
        let mut found = vec![];
        for file in files {
            let text = std::fs::read_to_string(&file).unwrap();
            let code = text.find("#[cfg(test)]\nmod ").map_or(&text[..], |at| &text[..at]);
            for (n, line) in code.lines().enumerate() {
                if line.contains(&needle) && !line.trim_start().starts_with("//") {
                    found.push(format!("{}:{}: {}", file.display(), n + 1, line.trim()));
                }
            }
        }
        assert!(found.is_empty(), "start these through earendel_child::command:\n{}", found.join("\n"));
    }
}

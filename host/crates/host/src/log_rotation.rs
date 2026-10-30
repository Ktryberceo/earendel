//! Logs that outlive a restart: at a start the current log becomes `<log>.1`, the older ones move
//! up to `<log>.<KEEP>`, and the oldest are dropped while the kept ones exceed `BUDGET` (the
//! previous run is always kept). Links are never followed: a link in place of a log is moved or
//! removed as a link, and logs are opened with `O_NOFOLLOW`.

use std::fs::{File, OpenOptions};
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};

/// Runs kept besides the current one.
pub const KEEP: usize = 5;
/// The kept runs together stay under this, except the previous run, which is always kept.
pub const BUDGET: u64 = 50 * 1024 * 1024;

fn numbered(log: &Path, n: usize) -> PathBuf {
    let mut name = log.as_os_str().to_owned();
    name.push(format!(".{n}"));
    PathBuf::from(name)
}

/// Size of a regular file, never through a link; None for links, folders and missing paths.
fn file_size(path: &Path) -> Option<u64> {
    std::fs::symlink_metadata(path).ok().filter(|m| m.file_type().is_file()).map(|m| m.len())
}

/// Removes a regular file or a link (the link only); never a folder.
fn remove(path: &Path) {
    if std::fs::symlink_metadata(path).is_ok_and(|m| !m.is_dir()) {
        let _ = std::fs::remove_file(path);
    }
}

/// Keeps the current log as the previous run. Nothing happens when it is missing or empty.
pub fn rotate(log: &Path, keep: usize, budget: u64) {
    let Ok(meta) = std::fs::symlink_metadata(log) else { return };
    if meta.is_dir() || keep == 0 || (meta.file_type().is_file() && meta.len() == 0) {
        return;
    }
    remove(&numbered(log, keep));
    for n in (1..keep).rev() {
        let from = numbered(log, n);
        if std::fs::symlink_metadata(&from).is_ok_and(|m| !m.is_dir()) {
            let _ = std::fs::rename(&from, numbered(log, n + 1));
        }
    }
    // rename() moves a link itself, never its target.
    let _ = std::fs::rename(log, numbered(log, 1));
    let mut total = file_size(&numbered(log, 1)).unwrap_or(0);
    for n in 2..=keep {
        let path = numbered(log, n);
        match file_size(&path) {
            Some(size) if total + size <= budget => total += size,
            Some(_) => {
                for older in n..=keep {
                    remove(&numbered(log, older));
                }
                break;
            }
            None => remove(&path),
        }
    }
}

/// [`rotate`] when the log is larger than `limit` (a log that grows within one run).
pub fn rotate_if_larger(log: &Path, limit: u64, keep: usize, budget: u64) {
    if std::fs::symlink_metadata(log).is_ok_and(|m| !m.file_type().is_file() || m.len() > limit) {
        rotate(log, keep, budget);
    }
}

/// Opens a log for appending, creating it 0600; refuses a link in its place.
pub fn open_append(log: &Path) -> std::io::Result<File> {
    OpenOptions::new().create(true).append(true).mode(0o600).custom_flags(libc::O_NOFOLLOW | libc::O_CLOEXEC).open(log)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    struct Dir(PathBuf);
    impl Drop for Dir {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    fn dir(tag: &str) -> Dir {
        let path = std::env::temp_dir().join(format!("earendel-logs-{tag}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&path);
        std::fs::create_dir_all(&path).unwrap();
        Dir(path.canonicalize().unwrap())
    }

    fn run(log: &Path, text: &str) {
        rotate(log, KEEP, BUDGET);
        open_append(log).unwrap().write_all(text.as_bytes()).unwrap();
    }

    fn read(path: PathBuf) -> String {
        std::fs::read_to_string(path).unwrap_or_default()
    }

    #[test]
    fn a_restart_keeps_the_previous_run() {
        let d = dir("restart");
        let log = d.0.join("llama-server.log");
        run(&log, "first run: image tokens 1024\n");
        run(&log, "second run\n");
        assert_eq!(read(log.clone()), "second run\n");
        assert_eq!(read(numbered(&log, 1)), "first run: image tokens 1024\n");
        // An empty log is not a run.
        rotate(&log, KEEP, BUDGET);
        std::fs::write(&log, "").unwrap();
        rotate(&log, KEEP, BUDGET);
        assert_eq!(read(numbered(&log, 1)), "second run\n");
        assert_eq!(read(numbered(&log, 2)), "first run: image tokens 1024\n");
    }

    #[test]
    fn rotation_stays_bounded_by_count_and_size() {
        let d = dir("bounded");
        let log = d.0.join("engine.log");
        for n in 0..9 {
            run(&log, &format!("run {n}\n"));
        }
        let kept: Vec<String> = (1..=KEEP + 2).map(|n| read(numbered(&log, n))).collect();
        assert_eq!(kept, ["run 7\n", "run 6\n", "run 5\n", "run 4\n", "run 3\n", "", ""]);
        // By size: three runs of 30 bytes under a budget of 70 keep two; the previous run is always kept.
        let small = d.0.join("small.log");
        for n in 0..4 {
            rotate(&small, KEEP, 70);
            std::fs::write(&small, format!("{n}").repeat(30)).unwrap();
        }
        rotate(&small, KEEP, 70);
        assert_eq!(read(numbered(&small, 1)), "3".repeat(30));
        assert_eq!(read(numbered(&small, 2)), "2".repeat(30));
        assert!(!numbered(&small, 3).exists() && !numbered(&small, 4).exists());
        let huge = d.0.join("huge.log");
        std::fs::write(&huge, "x".repeat(100)).unwrap();
        rotate(&huge, KEEP, 10);
        assert_eq!(read(numbered(&huge, 1)).len(), 100, "the previous run is kept even over the budget");
    }

    #[test]
    fn links_are_never_followed() {
        let d = dir("links");
        let outside = d.0.join("outside.txt");
        std::fs::write(&outside, "someone else's file").unwrap();
        let log = d.0.join("open-webui.log");
        // A link in place of the log: opening refuses it, rotation moves the link, not the file.
        std::os::unix::fs::symlink(&outside, &log).unwrap();
        assert!(open_append(&log).is_err());
        rotate(&log, KEEP, BUDGET);
        assert!(std::fs::symlink_metadata(numbered(&log, 1)).unwrap().file_type().is_symlink());
        assert_eq!(std::fs::read_to_string(&outside).unwrap(), "someone else's file");
        // Old numbered links are shifted or dropped as links; the target is never touched.
        for _ in 0..KEEP + 1 {
            run(&log, "run\n");
        }
        assert_eq!(std::fs::read_to_string(&outside).unwrap(), "someone else's file");
        assert!(outside.exists());
        for n in 1..=KEEP {
            let kind = std::fs::symlink_metadata(numbered(&log, n)).map(|m| m.file_type().is_symlink());
            assert_ne!(kind.ok(), Some(true), "no link left among the kept runs ({n})");
        }
        // A folder named like a log is left alone.
        let folder = d.0.join("folder.log");
        std::fs::create_dir(&folder).unwrap();
        rotate(&folder, KEEP, BUDGET);
        assert!(folder.is_dir());
    }

    #[test]
    fn a_log_is_created_private() {
        use std::os::unix::fs::PermissionsExt;
        let d = dir("mode");
        let log = d.0.join("new.log");
        open_append(&log).unwrap();
        assert_eq!(std::fs::metadata(&log).unwrap().permissions().mode() & 0o777, 0o600);
    }
}

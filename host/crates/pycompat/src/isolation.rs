//! Test isolation, shared by every crate that resolves the founder's real Earendel state (STATE
//! "Open problems"): under test isolation no path may resolve into the account's real
//! `~/Library/Application Support/Earendel` or its Desktop, whether it came from a default or an
//! environment variable. The app never sets any of this; production behaviour is unchanged.
//!
//! Isolation holds when the process is test tooling: a bridge entry point ran
//! ([`set_bridge_mode`]), a harness set `EARENDEL_TEST_ISOLATION=1`, or a crate's own unit tests
//! ask for it (`cfg!(test)` there, see `earendel_host::resident_model::io::test_isolation`).
//! `EARENDEL_BRIDGE_ALLOW_HOME=1` lifts it (never set by the app or the harnesses).
//!
//! "Real" is decided against the account's home from the password database, whatever `$HOME`
//! says, lexically first and then through symlinks, without case (APFS).

use std::path::{Component, Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};

static BRIDGE: AtomicBool = AtomicBool::new(false);

/// Called by bridge entry points: from then on this process is test tooling.
pub fn set_bridge_mode() {
    BRIDGE.store(true, Ordering::Relaxed);
}

pub fn bridge_mode() -> bool {
    BRIDGE.load(Ordering::Relaxed)
}

/// `EARENDEL_BRIDGE_ALLOW_HOME=1`: the guards are off.
pub fn allow_home() -> bool {
    std::env::var("EARENDEL_BRIDGE_ALLOW_HOME").as_deref() == Ok("1")
}

/// Test isolation without a crate's own `cfg!(test)`: bridge mode or `EARENDEL_TEST_ISOLATION=1`.
pub fn test_isolation() -> bool {
    test_isolation_with(|name| std::env::var(name).ok())
}

/// [`test_isolation`] with the environment read through `var`: the bridge answers Python's
/// `test_isolation()` from the caller's environment, which a test may have patched.
pub fn test_isolation_with(var: impl Fn(&str) -> Option<String>) -> bool {
    var("EARENDEL_BRIDGE_ALLOW_HOME").as_deref() != Some("1")
        && (bridge_mode() || var("EARENDEL_TEST_ISOLATION").as_deref() == Some("1"))
}

/// The real account's home from the password database (not `$HOME`).
pub fn account_home() -> Option<PathBuf> {
    // SAFETY: getpwuid returns a pointer into static storage or null; read immediately.
    unsafe {
        let pw = libc::getpwuid(libc::getuid());
        if pw.is_null() || (*pw).pw_dir.is_null() {
            return None;
        }
        let dir = std::ffi::CStr::from_ptr((*pw).pw_dir);
        Some(PathBuf::from(<std::ffi::OsStr as std::os::unix::ffi::OsStrExt>::from_bytes(dir.to_bytes())))
    }
}

/// `path` absolute and lexically normalised (`.`/`..` removed), lower case.
fn lexical(path: &Path) -> String {
    let absolute = if path.is_absolute() { path.to_path_buf() } else { std::env::current_dir().unwrap_or_default().join(path) };
    let mut out = PathBuf::from("/");
    for component in absolute.components() {
        match component {
            Component::ParentDir => {
                out.pop();
            }
            Component::Normal(c) => out.push(c),
            _ => {}
        }
    }
    out.to_string_lossy().to_lowercase()
}

/// `path` lexically normalised, with its longest existing prefix resolved through symlinks,
/// lower case.
fn comparable(path: &Path) -> String {
    let absolute = if path.is_absolute() { path.to_path_buf() } else { std::env::current_dir().unwrap_or_default().join(path) };
    let mut parts: Vec<std::ffi::OsString> = Vec::new();
    for component in absolute.components() {
        match component {
            Component::ParentDir => {
                parts.pop();
            }
            Component::Normal(p) => parts.push(p.to_os_string()),
            _ => {}
        }
    }
    let mut existing = PathBuf::from("/");
    let mut rest = Vec::new();
    for (i, part) in parts.iter().enumerate() {
        let next = existing.join(part);
        if std::fs::symlink_metadata(&next).is_err() {
            rest = parts[i..].to_vec();
            break;
        }
        existing = next;
    }
    let mut resolved = existing.canonicalize().unwrap_or(existing);
    for part in rest {
        resolved.push(part);
    }
    resolved.to_string_lossy().to_lowercase()
}

fn inside(folder: &str, candidate: &str) -> bool {
    candidate == folder || candidate.starts_with(&format!("{folder}/"))
}

/// Whether `path` is the real Earendel support folder or inside it.
pub fn in_real_support(path: &Path) -> bool {
    let Some(home) = account_home() else { return false };
    in_support_of(&home, path)
}

/// Whether `path` is `home`'s Earendel support folder or inside it, in any spelling: case, `..`,
/// or a link that resolves into it. [`in_real_support`] with `home` given (a test's stand-in).
pub fn in_support_of(home: &Path, path: &Path) -> bool {
    let real = home.join("Library/Application Support/Earendel");
    // Lexically first: a path inside the real folder is refused without looking at it.
    if inside(&lexical(&real), &lexical(path)) {
        return true;
    }
    // Then through links: a scratch path that resolves into it is refused too.
    inside(&comparable(&real), &comparable(path))
}

/// Whether `path` is the account's real Desktop or inside it.
pub fn in_real_desktop(path: &Path) -> bool {
    let Some(home) = account_home() else { return false };
    let desktop = home.join("Desktop");
    inside(&lexical(&desktop), &lexical(path)) || inside(&comparable(&desktop), &comparable(path))
}

/// Whether a crate whose own unit tests also count (`own_tests` = its `cfg!(test)`) must refuse
/// `path`: the real support folder or the real Desktop, under isolation.
pub fn refuses(path: &Path, own_tests: bool) -> bool {
    let isolated = test_isolation() || (own_tests && !allow_home());
    isolated && (in_real_support(path) || in_real_desktop(path))
}

/// [`refuses`] as `PermissionError(EPERM, …, path)`.
pub fn guard(path: &Path, own_tests: bool) -> std::io::Result<()> {
    if refuses(path, own_tests) {
        return Err(std::io::Error::from_raw_os_error(libc::EPERM));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn real() -> PathBuf {
        account_home().expect("account home").join("Library/Application Support/Earendel")
    }

    #[test]
    fn the_real_folders_are_refused_and_scratch_is_not() {
        let scratch = std::env::temp_dir().join(format!("earendel-isolation-{}", std::process::id()));
        for path in [real(), real().join("SkillUsage/usage.json"), real().join("x/../Projects"), account_home().unwrap().join("Desktop/out.zip")] {
            assert!(refuses(&path, true), "{}", path.display());
            assert!(guard(&path, true).is_err());
        }
        // Case and `..` do not escape it.
        let upper = PathBuf::from(real().to_string_lossy().to_uppercase());
        assert!(in_real_support(&upper));
        assert!(in_real_support(&real().join("Projects/../../Earendel/Tools")));
        for path in [scratch.join("home/Library/Application Support/Earendel"), scratch.join("Desktop"), account_home().unwrap().join("Library/Application Support/EarendelOther")] {
            assert!(!refuses(&path, true), "{}", path.display());
            assert!(guard(&path, true).is_ok());
        }
    }

    #[test]
    fn a_scratch_link_into_the_real_folder_is_refused() {
        use std::{fs, os::unix::fs::symlink};

        let scratch = std::env::temp_dir().join(format!("earendel-isolation-link-{}-{}",
            std::process::id(), std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
        fs::create_dir(&scratch).unwrap();
        let home = scratch.join("fixture-home");
        let parent = home.join("Library/Application Support");
        fs::create_dir_all(&parent).unwrap();
        let support = parent.join("Earendel");
        let child = Path::new("SkillUsage/usage.json");

        // Fresh installation: the parent resolves before the Earendel directory exists.
        let via_parent = scratch.join("fixture-parent");
        symlink(&parent, &via_parent).unwrap();
        assert!(!support.exists());
        assert!(in_support_of(&home, &via_parent.join("Earendel").join(child)));
        assert!(!in_support_of(&home, &via_parent.join("EarendelOther").join(child)));

        // Direct links require an existing target for canonicalization. A dangling symlink
        // itself cannot be canonicalized by the test guard; never depend on an installed app.
        fs::create_dir(&support).unwrap();
        let direct = scratch.join("fixture-support");
        symlink(&support, &direct).unwrap();
        assert!(in_support_of(&home, &direct));
        assert!(in_support_of(&home, &direct.join(child)));

        // Exercise the real-account entry point with a link to an existing ancestor. All
        // writes stay in scratch, including when a fresh account has no Library yet.
        let real_support = real();
        let ancestor = real_support.parent().unwrap().ancestors().find(|p| p.is_dir()).unwrap();
        let account_link = scratch.join("account-parent");
        symlink(ancestor, &account_link).unwrap();
        let destination = account_link.join(real_support.strip_prefix(ancestor).unwrap());
        assert!(in_real_support(&destination));
        assert!(in_real_support(&destination.join(child)));
        assert!(guard(&destination.join(child), true).is_err());
        fs::remove_dir_all(&scratch).unwrap();
    }

    #[test]
    fn production_is_not_isolated_without_a_harness() {
        if std::env::var_os("EARENDEL_TEST_ISOLATION").is_none() && !bridge_mode() {
            assert!(!refuses(&real(), false), "the app (no isolation) is never refused");
        }
    }
}

//! Rust equivalents of the tests/test_developer_projects.py cases that patch internals
//! (`os.open`, `os.read`, `_write_file`, `_publish`, `_check_chain`, `_scan`, `_read_file`,
//! `MAX_SCAN_ENTRIES`): the same scenario through [`Probes`], same names.

use super::*;
use std::cell::Cell;
use std::path::{Path, PathBuf};

struct Fixture {
    base: PathBuf,
    source: PathBuf,
    destination: PathBuf,
}

impl Fixture {
    fn new() -> Fixture {
        let base = std::env::temp_dir().join(format!("earendel-project-import-{}", io::uuid4_hex()));
        std::fs::create_dir_all(&base).unwrap();
        // macOS /var and /tmp aliases are intentionally not granted authority.
        let base = base.canonicalize().unwrap();
        let source = base.join("selected");
        std::fs::create_dir(&source).unwrap();
        Fixture { destination: base.join("managed-copy"), base, source }
    }

    fn file(&self, relative: &str, payload: &[u8]) -> PathBuf {
        let path = self.source.join(relative);
        std::fs::create_dir_all(path.parent().unwrap()).unwrap();
        std::fs::write(&path, payload).unwrap();
        path
    }

    fn run(&self, cancel: &dyn Fn() -> PyResult<bool>, limits: Limits, probes: &Probes) -> Result<Receipt, ImportError> {
        import_project(self.source.to_str(), self.destination.to_str(), cancel, limits, probes)
    }

    fn assert_no_copy(&self) {
        assert!(!self.destination.exists());
        let staging = std::fs::read_dir(&self.base).unwrap().filter(|e| e.as_ref().unwrap().file_name().to_string_lossy().starts_with(".earendel-import-")).count();
        assert_eq!(staging, 0);
    }

    fn rejected(&self, reason: &str, cancel: &dyn Fn() -> PyResult<bool>, limits: Limits, probes: &Probes) {
        match self.run(cancel, limits, probes) {
            Err(ImportError::Reason(r)) => assert_eq!(r, reason),
            other => panic!("expected {reason}, got {other:?}"),
        }
        self.assert_no_copy();
    }
}

impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.base);
    }
}

fn never() -> PyResult<bool> {
    Ok(false)
}

const APP: &[u8] = b"export const value = 1;\n";

#[test]
fn test_secrets_dependencies_and_binary_assets_excluded_without_open() {
    let f = Fixture::new();
    f.file("app.js", APP);
    let skipped = [
        ".env", ".env.local", ".git/config", ".svn/wc.db", "credentials.json", "id_rsa", "cert.key", "secrets/token",
        "node_modules/pkg/index.js", "target/build.rs", "build/app", ".earendel/state.json", "__pycache__/x.pyc", "dist/app.js",
        "cache/state.json", "assets/photo.png", "assets/font.woff2",
    ];
    for name in skipped {
        f.file(name, b"\xffPRIVATE unread contents");
    }
    let opened = std::cell::RefCell::new(Vec::new());
    let probes = Probes {
        open: Some(Box::new(|name: &str| {
            opened.borrow_mut().push(name.to_string());
            Ok(())
        })),
        ..Default::default()
    };
    let receipt = f.run(&never, Limits::default(), &probes).unwrap();
    assert_eq!(receipt.files.iter().map(|r| r.path.as_str()).collect::<Vec<_>>(), ["app.js"]);
    let value = receipt.to_value();
    let counts = value["excluded"]["counts"].as_object().unwrap();
    assert_eq!(counts.values().map(|v| v.as_i64().unwrap()).sum::<i64>() as usize, receipt.excluded.len());
    assert_eq!(counts["binary"], json!(2));
    for leaf in [
        ".env", ".env.local", ".git", ".svn", "credentials.json", "id_rsa", "cert.key", "secrets", "node_modules", "target", "build",
        ".earendel", "__pycache__", "dist", "cache", "photo.png", "font.woff2",
    ] {
        assert!(!opened.borrow().iter().any(|n| n == leaf), "{leaf} opened");
    }
    assert!(!value.to_string().contains("PRIVATE"));
    assert!(!f.destination.join("assets/photo.png").exists());
}

#[test]
fn test_destination_created_at_publish_is_not_replaced_even_empty() {
    let f = Fixture::new();
    f.file("app.js", APP);
    let destination = f.destination.clone();
    let probes = Probes {
        before_publish: Some(Box::new(move || {
            std::fs::create_dir(&destination).unwrap();
            None
        })),
        ..Default::default()
    };
    match f.run(&never, Limits::default(), &probes) {
        Err(ImportError::Reason("destination_exists")) => {}
        other => panic!("{other:?}"),
    }
    assert_eq!(std::fs::read_dir(&f.destination).unwrap().count(), 0);
    std::fs::remove_dir(&f.destination).unwrap();
    f.assert_no_copy();
}

/// Audit 2026-11-29: an ordinary repository was refused: past 128 files or 1 MiB (`source_limit`),
/// past 2048 entries (`scan_limit`), at the first symlink (a venv's bin/python), FIFO, hard link,
/// non-UTF-8 file or case clash. It now imports: what is not source is left out, each by name with
/// its reason, and lock files and large generated text come with the sources.
#[test]
fn an_ordinary_repository_imports_and_names_what_it_left_out() {
    let f = Fixture::new();
    for i in 0..3000 {
        f.file(&format!("src/m{:04}.js", i), format!("export const v{i} = {i};\n").as_bytes());
    }
    f.file("package-lock.json", &vec![b'a'; 600 * 1024]);
    f.file("Cargo.lock", b"version = 3\n");
    f.file("generated/schema.js", &vec![b'b'; 2 * 1024 * 1024]);
    f.file(".gitignore", b"node_modules\n");
    f.file(".github/workflows/ci.yml", b"on: push\n");
    f.file(".git/HEAD", b"ref: refs/heads/main\n");
    f.file("node_modules/left-pad/index.js", b"x");
    f.file("venv/pyvenv.cfg", b"home = /usr/bin\n");
    std::os::unix::fs::symlink("/usr/bin/python3", f.source.join("venv/python")).unwrap();
    f.file("tools/env/pyvenv.cfg", b"home = /usr/bin\n");
    f.file("dist/bundle.js", b"x");
    f.file("assets/logo.png", b"\x89PNG");
    f.file("data/blob.bin", b"\xff\xfe\x00binary");
    f.file("huge.txt", &vec![b'c'; earendel_sandbox::terminal::TOLERANT_MAX_FILE_BYTES + 1]);
    f.file(".env", b"SECRET=1\n");
    f.file("deploy/secrets.sh", b"export TOKEN=abc\n");
    std::os::unix::fs::symlink(f.source.join("src/m0000.js"), f.source.join("link.js")).unwrap();
    f.file("shared.txt", b"also elsewhere\n");
    std::fs::hard_link(f.source.join("shared.txt"), f.base.join("outside-hard-link")).unwrap();
    let fifo = std::ffi::CString::new(f.source.join("pipe").to_string_lossy().as_bytes()).unwrap();
    assert_eq!(unsafe { libc::mkfifo(fifo.as_ptr(), 0o600) }, 0);
    // A case clash (README and readme) is left out as `name_clash`; this Mac's volume cannot hold one.
    f.file("README", b"one\n");
    let receipt = f.run(&never, Limits::default(), &Probes::default()).unwrap();
    let copied: Vec<&str> = receipt.files.iter().map(|r| r.path.as_str()).collect();
    assert_eq!(copied.len(), 3000 + 6, "{:?}", &copied[3000..]);
    for kept in ["package-lock.json", "Cargo.lock", "generated/schema.js", ".gitignore", ".github/workflows/ci.yml", "README"] {
        assert!(copied.contains(&kept), "{kept}");
        assert!(f.destination.join(kept).is_file(), "{kept}");
    }
    let excluded: std::collections::BTreeMap<&str, &str> = receipt.excluded.iter().map(|(p, r)| (p.as_str(), *r)).collect();
    let expected = [
        (".env", "secret"),
        (".git", "version_control"),
        ("deploy/secrets.sh", "secret"),
        ("assets/logo.png", "binary"),
        ("data/blob.bin", "binary"),
        ("dist", "build_output"),
        ("huge.txt", "too_large"),
        ("link.js", "link"),
        ("node_modules", "dependencies"),
        ("pipe", "not_a_file"),
        ("shared.txt", "hard_link"),
        ("tools/env", "dependencies"),
        ("venv", "dependencies"),
    ];
    // shared.txt has a second link outside the folder: it is left out, never read.
    assert_eq!(excluded, expected.into_iter().collect(), "{excluded:?}");
}

#[test]
fn test_cancel_before_read_and_after_first_copy_leaves_no_destination() {
    let f = Fixture::new();
    f.file("a.js", APP);
    f.file("b.js", APP);
    let event = Cell::new(true);
    let cancel = || Ok(event.get());
    f.rejected("cancelled", &cancel, Limits::default(), &Probes::default());
    event.set(false);
    let probes = Probes { after_write: Some(Box::new(|| event.set(true))), ..Default::default() };
    f.rejected("cancelled", &cancel, Limits::default(), &probes);
    event.set(false);
    assert!(f.run(&cancel, Limits::default(), &Probes::default()).is_ok());
}

#[test]
fn test_cancel_at_final_identity_boundary_prevents_publication() {
    let f = Fixture::new();
    f.file("app.js", APP);
    let event = Cell::new(false);
    let cancel = || Ok(event.get());
    let probes = Probes { after_check_chain: Some(Box::new(|| event.set(true))), ..Default::default() };
    f.rejected("cancelled", &cancel, Limits::default(), &probes);
}

#[test]
fn test_changed_source_between_copy_and_verification_rejected() {
    let f = Fixture::new();
    let path = f.file("app.js", b"original");
    let changed = path.clone();
    let probes = Probes { after_write: Some(Box::new(move || std::fs::write(&changed, "external change").unwrap())), ..Default::default() };
    f.rejected("source_changed", &never, Limits::default(), &probes);
    assert_eq!(std::fs::read_to_string(&path).unwrap(), "external change");
}

#[test]
fn test_file_renamed_during_fd_read_rejected_without_following_replacement() {
    let f = Fixture::new();
    let path = f.file("app.js", b"original");
    let fired = Cell::new(false);
    let saved = f.source.join(".saved-original");
    let probes = Probes {
        before_read: Some(Box::new(|| {
            if !fired.get() {
                fired.set(true);
                std::fs::rename(&path, &saved).unwrap();
                std::fs::write(&path, "replacement").unwrap();
            }
        })),
        ..Default::default()
    };
    f.rejected("source_changed", &never, Limits::default(), &probes);
    assert_eq!(std::fs::read_to_string(&saved).unwrap(), "original");
    assert_eq!(std::fs::read_to_string(&path).unwrap(), "replacement");
}

#[test]
fn test_directory_swapped_for_symlink_before_open_fails_closed() {
    let f = Fixture::new();
    f.file("sub/app.js", APP);
    let outside = f.base.join("outside");
    std::fs::create_dir(&outside).unwrap();
    std::fs::write(outside.join("app.js"), "outside unchanged").unwrap();
    let fired = Cell::new(false);
    let probes = Probes {
        open: Some(Box::new(|name: &str| {
            if name == "sub" && !fired.get() {
                fired.set(true);
                std::fs::rename(f.source.join("sub"), f.source.join(".saved-sub")).unwrap();
                std::os::unix::fs::symlink(&outside, f.source.join("sub")).unwrap();
            }
            Ok(())
        })),
        ..Default::default()
    };
    f.rejected("unsafe_path", &never, Limits::default(), &probes);
    assert_eq!(std::fs::read_to_string(outside.join("app.js")).unwrap(), "outside unchanged");
}

#[test]
fn test_selected_root_renamed_and_replaced_after_snapshot_is_rejected() {
    let f = Fixture::new();
    f.file("app.js", b"original");
    let count = Cell::new(0);
    let probes = Probes {
        after_scan: Some(Box::new(|| {
            count.set(count.get() + 1);
            if count.get() == 1 {
                std::fs::rename(&f.source, f.base.join("retained-original")).unwrap();
                std::fs::create_dir(&f.source).unwrap();
                std::fs::write(f.source.join("app.js"), "new root").unwrap();
            }
        })),
        ..Default::default()
    };
    f.rejected("source_changed", &never, Limits::default(), &probes);
    assert_eq!(std::fs::read_to_string(f.base.join("retained-original/app.js")).unwrap(), "original");
    assert_eq!(std::fs::read_to_string(f.source.join("app.js")).unwrap(), "new root");
}

#[test]
fn test_source_ancestor_renamed_and_replaced_with_symlink_is_rejected() {
    let mut f = Fixture::new();
    let holder = f.base.join("selection-parent");
    std::fs::create_dir(&holder).unwrap();
    std::fs::rename(&f.source, holder.join("selected")).unwrap();
    f.source = holder.join("selected");
    f.file("app.js", b"original");
    let outsider = f.base.join("outside-parent");
    std::fs::create_dir_all(outsider.join("selected")).unwrap();
    std::fs::write(outsider.join("selected/app.js"), "outside unchanged").unwrap();
    let count = Cell::new(0);
    let base = f.base.clone();
    let probes = Probes {
        after_scan: Some(Box::new(|| {
            count.set(count.get() + 1);
            if count.get() == 1 {
                std::fs::rename(&holder, base.join("retained-parent")).unwrap();
                std::os::unix::fs::symlink(&outsider, &holder).unwrap();
            }
        })),
        ..Default::default()
    };
    f.rejected("source_changed", &never, Limits::default(), &probes);
    assert_eq!(std::fs::read_to_string(outsider.join("selected/app.js")).unwrap(), "outside unchanged");
    assert_eq!(std::fs::read_to_string(f.base.join("retained-parent/selected/app.js")).unwrap(), "original");
}

#[test]
fn test_earlier_file_changed_later_in_final_byte_pass_is_detected() {
    let f = Fixture::new();
    let earlier = f.file("a.js", b"original");
    f.file("b.js", APP);
    let count = Cell::new(0);
    let probes = Probes {
        after_read_file: Some(Box::new(|name: &str| {
            if name == "b.js" {
                count.set(count.get() + 1);
                if count.get() == 2 {
                    std::fs::write(&earlier, "external later change").unwrap();
                }
            }
        })),
        ..Default::default()
    };
    f.rejected("source_changed", &never, Limits::default(), &probes);
    assert_eq!(std::fs::read_to_string(&earlier).unwrap(), "external later change");
}

#[test]
fn test_cancel_during_actual_read_removes_staging() {
    let f = Fixture::new();
    f.file("app.js", "a".repeat(40000).as_bytes());
    let event = Cell::new(false);
    let cancel = || Ok(event.get());
    let probes = Probes { after_read: Some(Box::new(|| event.set(true))), ..Default::default() };
    f.rejected("cancelled", &cancel, Limits::default(), &probes);
}

#[test]
fn test_staging_descriptor_open_failure_removes_empty_staging() {
    let f = Fixture::new();
    f.file("app.js", APP);
    let probes = Probes {
        open: Some(Box::new(|name: &str| if name.starts_with(".earendel-import-") { Err(libc::EIO) } else { Ok(()) })),
        ..Default::default()
    };
    f.rejected("import_io_failed", &never, Limits::default(), &probes);
}

#[test]
fn test_write_io_failure_and_publish_failure_cleanup_and_recovery() {
    let f = Fixture::new();
    f.file("app.js", APP);
    let probes = Probes { write_fails: Some(Box::new(|| Some(libc::EIO))), ..Default::default() };
    f.rejected("import_io_failed", &never, Limits::default(), &probes);
    let probes = Probes { before_publish: Some(Box::new(|| Some("publication_failed"))), ..Default::default() };
    f.rejected("publication_failed", &never, Limits::default(), &probes);
    assert!(f.run(&never, Limits::default(), &Probes::default()).is_ok());
}

#[test]
fn exact_bytes_hashes_and_fingerprint() {
    let f = Fixture::new();
    f.file("src/app.js", "Caffè & tè\n".as_bytes());
    let receipt = f.run(&never, Limits::default(), &Probes::default()).unwrap();
    assert_eq!(std::fs::read(f.destination.join("src/app.js")).unwrap(), "Caffè & tè\n".as_bytes());
    let canonical = pycompat::json::Dumps::new().sorted(true).compact().dumps(&rows_value(&receipt.files));
    assert_eq!(receipt.source_fingerprint, pycompat::text::sha256_hex(canonical.as_bytes()));
    let _ = Path::new("/");
}

/// Audit 2026-11-29: one lock file above 128 KiB refused the whole folder (`file_too_large`), then
/// was left out. A lock file is a source and is copied; only text past the size of one source
/// (TOLERANT_MAX_FILE_BYTES) is left out, named `too_large`.
#[test]
fn a_lock_file_is_copied_and_only_text_past_one_sources_size_is_left_out() {
    let f = Fixture::new();
    f.file("app.js", APP);
    f.file("package-lock.json", &vec![b'a'; 200 * 1024]);
    f.file("trace.log", &vec![b'b'; earendel_sandbox::terminal::TOLERANT_MAX_FILE_BYTES + 1]);
    let receipt = f.run(&never, Limits::default(), &Probes::default()).unwrap();
    assert_eq!(receipt.files.iter().map(|r| r.path.as_str()).collect::<Vec<_>>(), ["app.js", "package-lock.json"]);
    assert_eq!(receipt.excluded, vec![("trace.log".to_string(), "too_large")]);
    assert!(f.destination.join("package-lock.json").exists());
    assert!(!f.destination.join("trace.log").exists());
}

//! Checks of `tests/test_developer_workspace.py` (FileSafety, StrayOutputs, HostExecution) that no
//! Rust test held yet, or held only in part, ported against the shipped `Workspace` through its
//! public API. Each test keeps its Python name and ports the whole Python test, with the same
//! inputs and expected values; the run-dependent ones use the real `/usr/bin/sandbox-exec`,
//! Python and (when installed) rustc and node.
//!
//! Where Python reached a private attribute the public equivalent is used and said in place:
//! `_verified` is `verified_rows()`, `_running` is `set_running`/`running`, `_api_sessions` is
//! `state().set_api_sessions`, `_policy` is `sandbox_snapshot().policy`, and task cancellation is
//! `set_abort`.

use std::io::{BufRead, BufReader, Read, Write};
use std::os::fd::AsRawFd;
use std::os::raw::{c_char, c_int, c_ulong, c_void};
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::{Duration, Instant};

use earendel_sandbox::exec::{uuid4_hex, Event, MAX_OUTPUT_BYTES};
use earendel_sandbox::policy::Options;
use earendel_sandbox::runs::Report;
use earendel_sandbox::workspace::{
    digest, Error, HostConfig, Kind, Workspace, MAX_FILES, MAX_SOURCE_BYTES,
};
use earendel_sandbox::{ffi, sweep, WorkspaceError, MAX_FILE_BYTES};
use serde_json::{json, Value};

// ------------------------------------------------------------------------------------- helpers

struct Temp(PathBuf);

impl Temp {
    fn new() -> Temp {
        let path =
            std::env::temp_dir().join(format!("earendel-workspace-test-{}", &uuid4_hex()[..12]));
        std::fs::create_dir_all(&path).unwrap();
        Temp(path.canonicalize().unwrap())
    }
}

impl Drop for Temp {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn python() -> String {
    ["/opt/homebrew/bin/python3", "/usr/bin/python3"]
        .iter()
        .find(|p| Path::new(p).exists())
        .expect("python3")
        .to_string()
}

fn open(root: &Path) -> Workspace {
    Workspace::new(
        root,
        &HostConfig {
            python: python(),
            support_dir: None,
        },
    )
    .expect("workspace")
}

/// `with self.assertRaises(WorkspaceError)`: the refusal, which must be a WorkspaceError.
fn refused<T: std::fmt::Debug>(result: Result<T, Error>) -> WorkspaceError {
    match result {
        Ok(value) => panic!("expected a WorkspaceError, got {value:?}"),
        Err(Error::Workspace(error)) => error,
        Err(error) => panic!("expected a WorkspaceError, got {error:?}"),
    }
}

/// `assertRaisesRegex(WorkspaceError, '^code$')`: the refusal's code.
fn code<T: std::fmt::Debug>(result: Result<T, Error>) -> &'static str {
    refused(result).code()
}

fn make_test_source(workspace: &mut Workspace, body: &str) {
    let indented: String = body.lines().map(|line| format!("  {line}\n")).collect();
    workspace
        .write_file(
            "tests/test_case.py",
            &format!("import unittest\nclass Check(unittest.TestCase):\n def test_real(self):\n{indented}"),
        )
        .unwrap();
}

fn rustc_available(workspace: &Workspace) -> bool {
    let available = workspace.tools.rustc.is_some()
        && workspace.tools.clang.is_some()
        && workspace.sdk.is_some();
    if !available {
        eprintln!("SKIPPED: rustc, clang or the macOS SDK unavailable");
    }
    available
}

fn paths(rows: &[earendel_sandbox::workspace::Row]) -> Vec<String> {
    rows.iter().map(|row| row.path.clone()).collect()
}

/// `list((root / '.earendel-tmp').iterdir())`
fn private_entries(workspace: &Workspace) -> Vec<String> {
    std::fs::read_dir(workspace.root().join(".earendel-tmp"))
        .unwrap()
        .map(|entry| entry.unwrap().file_name().to_string_lossy().into_owned())
        .collect()
}

/// `sorted(str(path.relative_to(root)) for path in root.rglob('*'))`
fn tree(root: &Path) -> Vec<String> {
    fn walk(root: &Path, directory: &Path, found: &mut Vec<String>) {
        for entry in std::fs::read_dir(directory).unwrap() {
            let path = entry.unwrap().path();
            found.push(path.strip_prefix(root).unwrap().to_string_lossy().into_owned());
            if path.symlink_metadata().unwrap().is_dir() {
                walk(root, &path, found);
            }
        }
    }
    let mut found = Vec::new();
    walk(root, root, &mut found);
    found.sort();
    found
}

/// The tests that start real sandboxed runs take this, one at a time: their time limits (a
/// marker within four seconds, a compiler seen while it compiles) are the Python test's own and
/// were measured with one run at a time.
fn one_run_at_a_time() -> MutexGuard<'static, ()> {
    static RUNS: Mutex<()> = Mutex::new(());
    RUNS.lock().unwrap_or_else(|e| e.into_inner())
}

// --------------------------------------------------------------------------------- zip reading

/// One member of an archive as `zipfile.ZipFile.infolist()` and `.read()` give it.
#[derive(Debug)]
struct Member {
    name: String,
    create_system: u8,
    dos_date: u16,
    dos_time: u16,
    /// `external_attr >> 16`
    mode: u32,
    data: Vec<u8>,
}

#[repr(C)]
struct ZStream {
    next_in: *const u8,
    avail_in: u32,
    total_in: c_ulong,
    next_out: *mut u8,
    avail_out: u32,
    total_out: c_ulong,
    msg: *const c_char,
    state: *mut c_void,
    zalloc: *const c_void,
    zfree: *const c_void,
    opaque: *mut c_void,
    data_type: c_int,
    adler: c_ulong,
    reserved: c_ulong,
}

#[link(name = "z")]
extern "C" {
    fn zlibVersion() -> *const c_char;
    fn inflateInit2_(
        strm: *mut ZStream,
        window_bits: c_int,
        version: *const c_char,
        stream_size: c_int,
    ) -> c_int;
    fn inflate(strm: *mut ZStream, flush: c_int) -> c_int;
    fn inflateEnd(strm: *mut ZStream) -> c_int;
    fn crc32(crc: c_ulong, buffer: *const u8, length: u32) -> c_ulong;
}

/// A raw deflate stream of exactly `size` bytes, inflated by the system's zlib.
fn raw_inflate(compressed: &[u8], size: usize) -> Vec<u8> {
    let mut output = vec![0u8; size + 1];
    let mut stream = ZStream {
        next_in: compressed.as_ptr(),
        avail_in: compressed.len() as u32,
        total_in: 0,
        next_out: output.as_mut_ptr(),
        avail_out: output.len() as u32,
        total_out: 0,
        msg: std::ptr::null(),
        state: std::ptr::null_mut(),
        zalloc: std::ptr::null(),
        zfree: std::ptr::null(),
        opaque: std::ptr::null_mut(),
        data_type: 0,
        adler: 0,
        reserved: 0,
    };
    // SAFETY: a zeroed z_stream with the default allocators; next_in/avail_in describe
    // `compressed` and next_out/avail_out describe `output`, both alive for the three calls.
    let (started, ended, produced) = unsafe {
        let started = inflateInit2_(
            &mut stream,
            -15,
            zlibVersion(),
            std::mem::size_of::<ZStream>() as c_int,
        );
        let ended = inflate(&mut stream, 4); // Z_FINISH
        let produced = stream.total_out as usize;
        inflateEnd(&mut stream);
        (started, ended, produced)
    };
    assert_eq!(started, 0, "inflateInit2");
    assert_eq!(ended, 1, "the member must inflate to its end (Z_STREAM_END)");
    assert_eq!(produced, size, "the member's size is the one its header states");
    output.truncate(size);
    output
}

fn u16_at(payload: &[u8], at: usize) -> usize {
    u16::from_le_bytes([payload[at], payload[at + 1]]) as usize
}

fn u32_at(payload: &[u8], at: usize) -> usize {
    u32::from_le_bytes(payload[at..at + 4].try_into().unwrap()) as usize
}

/// `zipfile.ZipFile(io.BytesIO(payload))`: the members in central-directory order, each read
/// (inflated and checked against its CRC-32).
fn unzip(payload: &[u8]) -> Vec<Member> {
    let end = payload.len() - 22;
    assert_eq!(&payload[end..end + 4], b"PK\x05\x06", "end record without a comment");
    let count = u16_at(payload, end + 10);
    let mut at = u32_at(payload, end + 16);
    let mut members = Vec::new();
    for _ in 0..count {
        assert_eq!(&payload[at..at + 4], b"PK\x01\x02", "central directory entry");
        let method = u16_at(payload, at + 10);
        let crc = u32_at(payload, at + 16);
        let (compressed, size) = (u32_at(payload, at + 20), u32_at(payload, at + 24));
        let (name_len, extra_len, comment_len) = (
            u16_at(payload, at + 28),
            u16_at(payload, at + 30),
            u16_at(payload, at + 32),
        );
        let local = u32_at(payload, at + 42);
        assert_eq!(&payload[local..local + 4], b"PK\x03\x04", "local header");
        let start = local + 30 + u16_at(payload, local + 26) + u16_at(payload, local + 28);
        let stored = &payload[start..start + compressed];
        let data = match method {
            0 => stored.to_vec(),
            8 => raw_inflate(stored, size),
            other => panic!("unexpected compression method {other}"),
        };
        // SAFETY: the pointer and length describe `data`.
        let actual = unsafe { crc32(0, data.as_ptr(), data.len() as u32) } as usize;
        assert_eq!(actual, crc, "CRC-32 of the member");
        members.push(Member {
            name: String::from_utf8(payload[at + 46..at + 46 + name_len].to_vec()).unwrap(),
            create_system: payload[at + 5],
            dos_time: u16_at(payload, at + 12) as u16,
            dos_date: u16_at(payload, at + 14) as u16,
            mode: (u32_at(payload, at + 38) >> 16) as u32,
            data,
        });
        at += 46 + name_len + extra_len + comment_len;
    }
    members
}

/// `archive.namelist()`
fn names(members: &[Member]) -> Vec<&str> {
    members.iter().map(|member| member.name.as_str()).collect()
}

/// `archive.read(name)`
fn member<'a>(members: &'a [Member], name: &str) -> &'a Member {
    members
        .iter()
        .find(|member| member.name == name)
        .unwrap_or_else(|| panic!("{name} is not in the archive: {:?}", names(members)))
}

// ------------------------------------------------------------------------------------ FileSafety

/// Ports `FileSafety::test_symlink_directory_leaf_and_hardlink_are_rejected`.
#[test]
fn test_symlink_directory_leaf_and_hardlink_are_rejected() {
    let temp = Temp::new();
    let root = temp.0.join("project");
    let mut workspace = open(&root);
    let outside = temp.0.join("outside");
    std::fs::write(&outside, "unchanged").unwrap();
    std::os::unix::fs::symlink(&outside, root.join("link")).unwrap();
    refused(workspace.read_file("link"));
    refused(workspace.write_file("link", "bad"));
    // The strict listing fails on a link in the root (it does not skip it).
    refused(workspace.list_files());
    std::fs::remove_file(root.join("link")).unwrap();
    std::os::unix::fs::symlink(&temp.0, root.join("folder")).unwrap();
    refused(workspace.write_file("folder/outside", "bad"));
    std::fs::remove_file(root.join("folder")).unwrap();
    std::fs::hard_link(&outside, root.join("linked")).unwrap();
    refused(workspace.read_file("linked"));
    assert_eq!(std::fs::read_to_string(&outside).unwrap(), "unchanged");
}

/// Ports `FileSafety::test_unicode_byte_limit_and_total_limit`.
#[test]
fn test_unicode_byte_limit_and_total_limit() {
    let temp = Temp::new();
    let mut workspace = open(&temp.0.join("project"));
    workspace
        .write_file("utf8.txt", &"é".repeat(MAX_FILE_BYTES / 2))
        .unwrap();
    assert_eq!(
        code(workspace.write_file("utf8.txt", &"é".repeat(MAX_FILE_BYTES / 2 + 1))),
        "file_too_large"
    );
    for index in 1..(MAX_SOURCE_BYTES as usize / MAX_FILE_BYTES) {
        workspace
            .write_file(&format!("file{index}.txt"), &"a".repeat(MAX_FILE_BYTES))
            .unwrap();
    }
    assert_eq!(code(workspace.write_file("extra.txt", "a")), "source_limit");
}

/// Ports `FileSafety::test_file_count_limit`.
#[test]
fn test_file_count_limit() {
    let temp = Temp::new();
    let mut workspace = open(&temp.0.join("project"));
    for index in 0..MAX_FILES {
        workspace.write_file(&format!("{index}.txt"), "").unwrap();
    }
    assert_eq!(code(workspace.write_file("extra.txt", "")), "source_limit");
    workspace.write_file("0.txt", "allowed overwrite").unwrap();
}

/// Ports `FileSafety::test_overwrite_snapshot_rollback_and_source_only_zip`.
#[test]
fn test_overwrite_snapshot_rollback_and_source_only_zip() {
    let temp = Temp::new();
    let root = temp.0.join("project");
    let mut workspace = open(&root);
    workspace.write_file("src/main.py", "print(\"prima\")\n").unwrap();
    workspace.write_file("src/main.py", "print(\"dopo\")\n").unwrap();
    workspace.rollback_file("src/main.py").unwrap();
    assert_eq!(workspace.read_file("src/main.py").unwrap(), "print(\"prima\")\n");
    std::fs::write(root.join("build/unverified"), b"not an artifact").unwrap();
    let rows = workspace.artifacts().unwrap();
    assert_eq!(rows.len(), 1, "{rows:?}");
    let archive = unzip(&workspace.export_zip().unwrap());
    assert_eq!(names(&archive), ["src/main.py"]);
    assert_eq!(digest(&member(&archive, "src/main.py").data), rows[0].sha256);
    workspace.rollback_file("src/main.py").unwrap();
    assert_eq!(workspace.list_files().unwrap(), []);
}

/// Ports `FileSafety::test_delete_removes_one_source_only_and_can_be_rolled_back`.
#[test]
fn test_delete_removes_one_source_only_and_can_be_rolled_back() {
    let temp = Temp::new();
    let root = temp.0.join("project");
    let mut workspace = open(&root);
    workspace.write_file("main.rs", "fn main() {}\n").unwrap();
    workspace.write_file("esempio.csv", "a,b\n1,2\n").unwrap();
    assert_eq!(
        workspace.delete_file("esempio.csv").unwrap(),
        json!({"path": "esempio.csv", "deleted": true})
    );
    assert_eq!(paths(&workspace.list_files().unwrap()), ["main.rs"]);
    assert_eq!(names(&unzip(&workspace.export_zip().unwrap())), ["main.rs"]);
    workspace.rollback_file("esempio.csv").unwrap();
    assert_eq!(workspace.read_file("esempio.csv").unwrap(), "a,b\n1,2\n");
    std::fs::create_dir_all(root.join("build")).unwrap();
    std::fs::write(root.join("build/out.txt"), "x").unwrap();
    let outside = temp.0.join("outside");
    std::fs::write(&outside, "unchanged").unwrap();
    let absolute = outside.to_string_lossy().into_owned();
    for path in [
        "missing.csv",
        "build/out.txt",
        "../outside",
        absolute.as_str(),
        ".earendel/history",
        "a/../main.rs",
    ] {
        match workspace.delete_file(path) {
            Err(Error::Workspace(_)) => {}
            other => panic!("deleting {path} must be refused with a WorkspaceError: {other:?}"),
        }
    }
    assert_eq!(std::fs::read_to_string(&outside).unwrap(), "unchanged");
    assert!(root.join("build/out.txt").exists());
}

/// The three sources of the determinism test, in the order Python's dict held them.
const DETERMINISTIC_SOURCES: [(&str, &str); 3] = [
    ("src/app.py", "print(\"unfinished\")\n"),
    ("earendel_macos.rs", "// prepared SDK\n"),
    ("earendel-report.json", "{\"user_source\":true}\n"),
];

/// Ports `FileSafety::test_incomplete_source_zip_is_deterministic_metadata_only_and_nonexecutable`.
#[test]
fn test_incomplete_source_zip_is_deterministic_metadata_only_and_nonexecutable() {
    let temp = Temp::new();
    let root = temp.0.join("project");
    let mut workspace = open(&root);
    for (path, text) in DETERMINISTIC_SOURCES {
        workspace.write_file(path, text).unwrap();
    }
    std::fs::set_permissions(root.join("src/app.py"), std::fs::Permissions::from_mode(0o755))
        .unwrap();
    std::fs::write(root.join("build/app"), b"UNVERIFIED_BINARY").unwrap();
    std::fs::write(root.join(".earendel/history/private.log"), "PRIVATE_RAW_LOG").unwrap();
    std::fs::write(root.join(".earendel-tmp/private.log"), "PRIVATE_TEMP_LOG").unwrap();
    let app = root.join("Excluded.app/Contents");
    std::fs::create_dir_all(&app).unwrap();
    std::fs::write(app.join("source.py"), "excluded app contents").unwrap();
    let exported = workspace.export_source_zip("test_failed").unwrap();
    // `set(exported) == {'payload', 'sha256', 'sources'}` is the `SourceExport` type itself.
    assert_eq!(exported.sha256, digest(&exported.payload));
    let mut sorted = DETERMINISTIC_SOURCES;
    sorted.sort();
    let expected: Vec<(String, u64, String)> = sorted
        .iter()
        .map(|(path, text)| (path.to_string(), text.len() as u64, digest(text.as_bytes())))
        .collect();
    assert_eq!(exported.sources, expected);
    let expected_json: Vec<Value> = expected
        .iter()
        .map(|(path, bytes, sha256)| json!({"path": path, "bytes": bytes, "sha256": sha256}))
        .collect();
    let archive = unzip(&exported.payload);
    let mut expected_names: Vec<String> =
        expected.iter().map(|(path, _, _)| format!("sources/{path}")).collect();
    expected_names.push("earendel-report.json".into());
    assert_eq!(names(&archive), expected_names);
    let report_bytes = &member(&archive, "earendel-report.json").data;
    let report: Value = serde_json::from_slice(report_bytes).unwrap();
    assert_eq!(
        report,
        json!({"incomplete": true, "reason": "test_failed", "verification": "incomplete",
               "verified_build": false, "sources": expected_json})
    );
    assert!(!String::from_utf8(report_bytes.clone())
        .unwrap()
        .contains(&*root.to_string_lossy()));
    for (path, text) in DETERMINISTIC_SOURCES {
        assert_eq!(member(&archive, &format!("sources/{path}")).data, text.as_bytes());
    }
    for item in &archive {
        assert_eq!(item.create_system, 3, "{item:?}");
        // date_time == (1980, 1, 1, 0, 0, 0)
        assert_eq!((item.dos_date, item.dos_time), (1 << 5 | 1, 0), "{}", item.name);
        assert_eq!(item.mode & 0o170000, 0o100000, "{} is a regular file", item.name);
        assert_eq!(item.mode & 0o7777, 0o644, "{}", item.name);
    }
    // os.utime(root / 'src/app.py', (100, 200))
    let times = std::fs::FileTimes::new()
        .set_accessed(std::time::UNIX_EPOCH + Duration::from_secs(100))
        .set_modified(std::time::UNIX_EPOCH + Duration::from_secs(200));
    std::fs::File::options()
        .write(true)
        .open(root.join("src/app.py"))
        .unwrap()
        .set_times(times)
        .unwrap();
    assert_eq!(workspace.export_source_zip("test_failed").unwrap(), exported);
    let mut other = open(&temp.0.join("different-root"));
    for (path, text) in DETERMINISTIC_SOURCES.iter().rev() {
        other.write_file(path, text).unwrap();
    }
    assert_eq!(other.export_source_zip("test_failed").unwrap(), exported);
}

/// Ports
/// `FileSafety::test_incomplete_source_zip_empty_sdk_only_and_blank_sources_create_no_output`.
#[test]
fn test_incomplete_source_zip_empty_sdk_only_and_blank_sources_create_no_output() {
    let temp = Temp::new();
    let cases: [&[(&str, &str)]; 3] = [
        &[],
        &[("earendel_macos.rs", "// immutable prepared support")],
        &[("earendel_macos.rs", "// support"), ("main.rs", " \n\t")],
    ];
    for files in cases {
        let root = temp.0.join(format!("empty-{}", files.len()));
        let mut workspace = open(&root);
        for (path, text) in files {
            workspace.write_file(path, text).unwrap();
        }
        let before = tree(&root);
        assert_eq!(
            code(workspace.export_source_zip("developer_failed")),
            "source_creation_required",
            "{files:?}"
        );
        assert_eq!(tree(&root), before, "{files:?}");
        assert_eq!(workspace.verified_rows(), [], "{files:?}");
    }
}

/// Ports `FileSafety::test_incomplete_source_zip_rejects_raw_reason_and_busy_workspace`.
///
/// Python's reasons that are not strings (`None`, `True`, `1`, `{}`) cannot be passed here: the
/// argument is a `&str`. Every string reason of the Python test is tried.
#[test]
fn test_incomplete_source_zip_rejects_raw_reason_and_busy_workspace() {
    let temp = Temp::new();
    let mut workspace = open(&temp.0.join("project"));
    workspace.write_file("app.mjs", "export const value = 1;").unwrap();
    let long = "x".repeat(65);
    for reason in [
        "",
        "A_reason",
        long.as_str(),
        "../private",
        "/private/tmp/log",
        "failure: secret",
        "failed\nRAW_LOG",
    ] {
        assert_eq!(
            code(workspace.export_source_zip(reason)),
            "invalid_export_reason",
            "{reason:?}"
        );
    }
    // patch.object(workspace, '_running', True)
    workspace.set_running(true);
    assert_eq!(code(workspace.export_source_zip("developer_deadline")), "workspace_busy");
    workspace.set_running(false);
    // patch.object(workspace, '_api_sessions', {'owned': object()})
    workspace
        .state()
        .set_api_sessions(vec![("owned".to_owned(), Arc::new(|| {}))]);
    assert_eq!(code(workspace.export_source_zip("developer_deadline")), "workspace_busy");
    workspace.state().set_api_sessions(Vec::new());
    let archive = unzip(&workspace.export_source_zip("developer_deadline").unwrap().payload);
    let report: Value =
        serde_json::from_slice(&member(&archive, "earendel-report.json").data).unwrap();
    assert_eq!(report["reason"], "developer_deadline");
}

/// Ports `FileSafety::test_incomplete_source_zip_rejects_links_secrets_and_binary_sources`.
#[test]
fn test_incomplete_source_zip_rejects_links_secrets_and_binary_sources() {
    let temp = Temp::new();
    let root = temp.0.join("project");
    let mut workspace = open(&root);
    workspace.write_file("app.mjs", "export const value = 1;").unwrap();
    let outside = temp.0.join("outside");
    std::fs::write(&outside, "OUTSIDE_SECRET").unwrap();
    let leaf = root.join("linked.txt");
    std::os::unix::fs::symlink(&outside, &leaf).unwrap();
    assert_eq!(code(workspace.export_source_zip("test_failed")), "unsafe_path", "symlink leaf");
    std::fs::remove_file(&leaf).unwrap();
    std::fs::hard_link(&outside, &leaf).unwrap();
    assert_eq!(code(workspace.export_source_zip("test_failed")), "unsafe_path", "hard link");
    std::fs::remove_file(&leaf).unwrap();
    let directory = root.join("linked-dir");
    std::os::unix::fs::symlink(&temp.0, &directory).unwrap();
    assert_eq!(code(workspace.export_source_zip("test_failed")), "unsafe_path", "linked directory");
    std::fs::remove_file(&directory).unwrap();
    for (name, data, error) in [
        (".env", &b"SECRET"[..], "restricted_file"),
        ("credentials.json", &b"SECRET"[..], "restricted_file"),
        ("data.bin", &b"\xff"[..], "binary_source"),
    ] {
        std::fs::write(root.join(name), data).unwrap();
        assert_eq!(code(workspace.export_source_zip("test_failed")), error, "{name}");
        std::fs::remove_file(root.join(name)).unwrap();
    }
    assert_eq!(std::fs::read_to_string(&outside).unwrap(), "OUTSIDE_SECRET");
}

/// `self.workspace._policy(private, loopback=...)`
fn policy(workspace: &Workspace, private: &Path, loopback: bool) -> String {
    workspace
        .sandbox_snapshot()
        .policy(
            private,
            &Options {
                loopback,
                ..Options::default()
            },
        )
        .unwrap()
}

/// `_lease_loopback_listener(ipv6=11434)` where a value that is not a bool can still arrive: the
/// JSON boundary of the workspace (the `earendel-sandbox-helper` binary, parity tooling). Returns
/// the answer to the call.
fn lease_with_ipv6_11434(root: &Path) -> Value {
    let mut helper = std::process::Command::new(env!("CARGO_BIN_EXE_earendel-sandbox-helper"))
        .stdin(std::process::Stdio::piped())
        .stdout(std::process::Stdio::piped())
        .spawn()
        .expect("earendel-sandbox-helper");
    let mut input = helper.stdin.take().unwrap();
    let mut output = BufReader::new(helper.stdout.take().unwrap());
    let mut ask = |request: Value| -> Value {
        writeln!(input, "{request}").unwrap();
        input.flush().unwrap();
        loop {
            let mut line = String::new();
            assert!(output.read_line(&mut line).unwrap() > 0, "the helper closed its output");
            let answer: Value = serde_json::from_str(&line).unwrap();
            if answer["id"] == request["id"] {
                return answer;
            }
        }
    };
    let opened = ask(json!({"id": 1, "op": "new", "root": root.to_string_lossy(), "python": python()}));
    let handle = opened["ok"].as_u64().unwrap_or_else(|| panic!("no workspace: {opened}"));
    let answer = ask(json!({"id": 2, "op": "call", "handle": handle,
                            "method": "_lease_loopback_listener", "args": {"ipv6": 11434}}));
    drop(ask);
    drop(input);
    helper.wait().unwrap();
    answer
}

/// Ports `FileSafety::test_loopback_capability_is_listener_bound_not_a_port_list_or_receipt`.
///
/// Reshaped where Python reached into private state, each said in place: the value that is not a
/// bool goes through the JSON boundary; the endpoint that no longer matches its socket is made by
/// putting another socket on the lease's descriptor (Python changed the recorded endpoint, which
/// has no setter here: the comparison refused is the same); a lease cannot be inserted into
/// another workspace; and the «new run» of the last check is a real run.
#[test]
fn test_loopback_capability_is_listener_bound_not_a_port_list_or_receipt() {
    let _runs = one_run_at_a_time();
    let temp = Temp::new();
    let mut workspace = open(&temp.0.join("project"));
    let private = workspace.root().join(".earendel-tmp/test");
    assert!(!policy(&workspace, &private, true).contains("network-"));
    // with self.assertRaises(WorkspaceError): self.workspace._lease_loopback_listener(ipv6=11434)
    let answer = lease_with_ipv6_11434(&temp.0.join("boundary"));
    assert_eq!(
        answer["error"],
        json!({"type": "WorkspaceError", "message": "invalid_loopback_lease"}),
        "{answer}"
    );
    let lease = workspace.lease_loopback_listener(false).unwrap();
    assert!(lease.fileno() >= 0);
    let (address, port) = lease.endpoint();
    assert_eq!(address, "127.0.0.1");
    assert!(port > 0);
    // `lease.listener.getsockname()`: the real socket is on that address and port.
    let bound = lease
        .with_listener(|listener| listener.local_addr().unwrap().as_socket().unwrap())
        .unwrap();
    assert_eq!(bound, std::net::SocketAddr::from((std::net::Ipv4Addr::LOCALHOST, port)));
    let granted = policy(&workspace, &private, true);
    assert!(granted.contains(&format!("localhost:{port}")));
    assert!(!granted.contains("localhost:*"));
    assert!(!policy(&workspace, &private, false).contains("network-"));
    // `lease._endpoint = ('127.0.0.1', port + 1)`: the recorded endpoint and the socket on the
    // lease's descriptor no longer agree. Here the socket is the one replaced, then put back.
    let decoy = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    assert_ne!(decoy.local_addr().unwrap().port(), port);
    let descriptor = lease.fileno();
    // SAFETY: `descriptor` is the lease's open listener and `decoy` an open socket; dup keeps
    // the listener alive on `saved` while the decoy stands on its number, and dup2 puts it back.
    let saved = unsafe { libc::dup(descriptor) };
    assert!(saved >= 0);
    assert_eq!(unsafe { libc::dup2(decoy.as_raw_fd(), descriptor) }, descriptor);
    let tampered = policy(&workspace, &private, true);
    assert_eq!(unsafe { libc::dup2(saved, descriptor) }, descriptor);
    unsafe { libc::close(saved) };
    drop(decoy);
    assert!(
        !tampered.contains("network-"),
        "a lease whose endpoint is not its socket's grants nothing"
    );
    assert!(policy(&workspace, &private, true).contains(&format!("localhost:{port}")));
    // The guard holds the other family on the same port.
    let alternate =
        socket2::Socket::new(socket2::Domain::IPV6, socket2::Type::STREAM, None).unwrap();
    alternate.set_only_v6(true).unwrap();
    assert!(alternate
        .bind(&std::net::SocketAddr::from((std::net::Ipv6Addr::LOCALHOST, port)).into())
        .is_err());
    // Another workspace: Python put the lease into the other's dict; here a lease belongs to
    // its workspace's state and cannot be inserted. The other grants nothing, and releasing its
    // leases closes nothing here.
    let other = open(&temp.0.join("other"));
    assert!(!policy(&other, &private, true).contains("network-"));
    other.release_loopback_leases();
    assert!(lease.fileno() >= 0);
    lease.close_listener();
    // A closed/reused FD must not revive an old capability.
    let replacement = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    assert!(!policy(&workspace, &private, true).contains("network-"));
    drop(replacement);
    lease.close();
    // `self.workspace._running = True; self.workspace._lease_cancel = asyncio.Event()`: a real
    // run, which is what sets them.
    make_test_source(&mut workspace, "import time\ntime.sleep(1)");
    let next_lease = workspace.lease_loopback_listener(false).unwrap();
    assert_eq!(workspace.lease_snapshot().len(), 1);
    let state = workspace.state();
    let result = std::thread::scope(|scope| {
        let run = scope.spawn(|| workspace.run("python_test", "", None, 120.0).unwrap());
        let deadline = Instant::now() + Duration::from_secs(10);
        while state.lease_cancel().is_none() && Instant::now() < deadline && !run.is_finished() {
            std::thread::sleep(Duration::from_millis(2));
        }
        assert_eq!(state.lease_cancel(), Some(false), "the run and its cancel event are live");
        lease.close(); // A delayed old cleanup must not cancel a new run.
        assert_eq!(state.lease_cancel(), Some(false));
        // `len(_lease_snapshot()) == 1`: the new lease is still open and not revoked (the
        // workspace itself is held by the run here).
        assert!(next_lease.fileno() >= 0 && !next_lease.revoked());
        run.join().unwrap()
    });
    assert!(result.ok && !result.cancelled, "{result:?}");
    next_lease.close();
}

// ---------------------------------------------------------------------------------- StrayOutputs

/// Ports `StrayOutputs::test_nested_build_is_removed_and_the_listing_stays_strict`.
#[test]
fn test_nested_build_is_removed_and_the_listing_stays_strict() {
    let temp = Temp::new();
    let root = temp.0.join("project");
    let mut workspace = open(&root);
    workspace.write_file("tests/main.test.js", "test").unwrap();
    std::fs::create_dir_all(root.join("tests/build/x")).unwrap();
    std::fs::write(root.join("tests/build/x/data.json"), "{}").unwrap();
    refused(workspace.list_files());
    let outside = temp.0.join("outside");
    std::fs::create_dir(&outside).unwrap();
    std::fs::create_dir(root.join("src")).unwrap();
    std::os::unix::fs::symlink(&outside, root.join("src/build")).unwrap();
    assert_eq!(workspace.remove_stray_outputs().unwrap(), ["tests/build"]);
    assert!(outside.is_dir()); // a symlink is never followed or removed
    std::fs::remove_file(root.join("src/build")).unwrap();
    assert_eq!(paths(&workspace.list_files().unwrap()), ["tests/main.test.js"]);
}

// --------------------------------------------------------------------------------- HostExecution

/// Ports
/// `HostExecution::test_incomplete_source_zip_after_real_valid_build_and_failed_test_omits_artifacts`.
#[test]
fn test_incomplete_source_zip_after_real_valid_build_and_failed_test_omits_artifacts() {
    let _runs = one_run_at_a_time();
    let temp = Temp::new();
    let mut workspace = open(&temp.0.join("project"));
    if !rustc_available(&workspace) {
        return;
    }
    let source = "fn main(){}\n#[test] fn actual_failure(){assert_eq!(2+2,5);}\n";
    workspace.write_file("main.rs", source).unwrap();
    let built = workspace.run("rust_build", "", None, 120.0).unwrap();
    assert!(built.ok, "{built:?}");
    assert!(paths(&workspace.verified_rows()).contains(&"build/app".to_owned()));
    let checked = workspace.run("rust_test", "", None, 120.0).unwrap();
    assert!(!checked.ok, "{checked:?}");
    assert!(checked.stdout.contains("actual_failure"), "{checked:?}");
    assert!(paths(&workspace.verified_rows()).contains(&"build/app".to_owned()));
    let verified = workspace.verified_rows();
    assert!(names(&unzip(&workspace.export_zip().unwrap())).contains(&"build/app"));
    let exported = workspace.export_source_zip("test_failed").unwrap();
    let archive = unzip(&exported.payload);
    assert_eq!(names(&archive), ["sources/main.rs", "earendel-report.json"]);
    assert_eq!(member(&archive, "sources/main.rs").data, source.as_bytes());
    let report: Value =
        serde_json::from_slice(&member(&archive, "earendel-report.json").data).unwrap();
    assert_eq!(report["incomplete"], true);
    assert_eq!(report["verified_build"], false);
    assert_eq!(report["verification"], "incomplete");
    let listed: Vec<Value> = exported
        .sources
        .iter()
        .map(|(path, bytes, sha256)| json!({"path": path, "bytes": bytes, "sha256": sha256}))
        .collect();
    assert_eq!(report["sources"], Value::Array(listed));
    assert_eq!(workspace.verified_rows(), verified);
    assert_eq!(private_entries(&workspace), Vec::<String>::new());
}

/// Ports `HostExecution::test_admission_real_denied_read_write_network_and_private_environment`.
#[test]
fn test_admission_real_denied_read_write_network_and_private_environment() {
    let _runs = one_run_at_a_time();
    let temp = Temp::new();
    let mut workspace = open(&temp.0.join("project"));
    let value = workspace.admission().unwrap();
    assert_eq!(value["ok"], true, "{value}");
    assert_eq!(value["gui_verified"], false, "{value}");
    let home = earendel_sandbox::workspace::home();
    make_test_source(
        &mut workspace,
        &format!(
            "import os\nself.assertNotEqual(os.environ[\"HOME\"], {home:?})\n\
             self.assertNotIn(\"EAR_TEST_SECRET\", os.environ)\nself.assertEqual(os.environ[\"PYTHONNOUSERSITE\"],\"1\")"
        ),
    );
    // patch.dict(os.environ, {'EAR_TEST_SECRET': 'must stay outside'}): set in this process
    // while the run spawns its program.
    std::env::set_var("EAR_TEST_SECRET", "must stay outside");
    let result = workspace.run("python_test", "", None, 120.0);
    std::env::remove_var("EAR_TEST_SECRET");
    let result = result.unwrap();
    assert!(result.ok, "{result:?}");
    assert_eq!(private_entries(&workspace), Vec::<String>::new());
}

/// Accept one connection on the lease's real listener, as the Python test's `serve` thread:
/// what was received, or the name of what went wrong.
fn serve(lease: &earendel_sandbox::leases::LoopbackLease) -> Vec<Result<Vec<u8>, String>> {
    let served = lease.with_listener(|listener| -> Result<Vec<u8>, String> {
        // lease.listener.settimeout(6)
        listener.set_nonblocking(true).map_err(|e| e.to_string())?;
        let deadline = Instant::now() + Duration::from_secs(6);
        let connection = loop {
            match listener.accept() {
                Ok((connection, _)) => break connection,
                Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                    if Instant::now() >= deadline {
                        return Err("TimeoutError".into());
                    }
                    std::thread::sleep(Duration::from_millis(5));
                }
                Err(error) => return Err(error.to_string()),
            }
        };
        connection.set_nonblocking(false).map_err(|e| e.to_string())?;
        let mut stream: std::net::TcpStream = connection.into();
        stream
            .set_read_timeout(Some(Duration::from_secs(3)))
            .map_err(|e| e.to_string())?;
        let mut buffer = [0u8; 64];
        let count = stream.read(&mut buffer).map_err(|e| e.to_string())?;
        stream.write_all(b"OWNED_API_OK").map_err(|e| e.to_string())?;
        Ok(buffer[..count].to_vec())
    });
    vec![served.unwrap_or_else(|| Err("closed".into()))]
}

/// Ports `HostExecution::test_host_leased_api_only_python_and_node_ipv4_ipv6`.
#[test]
fn test_host_leased_api_only_python_and_node_ipv4_ipv6() {
    let _runs = one_run_at_a_time();
    let temp = Temp::new();
    let mut workspace = open(&temp.0.join("project"));
    for ipv6 in [false, true] {
        for runtime in ["python", "node"] {
            let case = format!("ipv6={ipv6} runtime={runtime}");
            if runtime == "node" && !workspace.node_isolation_supported {
                eprintln!("SKIPPED ({case}): Node --test-isolation=none required");
                continue;
            }
            let family = if ipv6 { "socket.AF_INET6" } else { "socket.AF_INET" };
            let address = if ipv6 { "::1" } else { "127.0.0.1" };
            let foreign = std::net::TcpListener::bind((address, 0)).unwrap();
            let foreign_port = foreign.local_addr().unwrap().port();
            // First run has no host capability: even our own reachable canary must be denied
            // without contacting any shared port.
            make_test_source(&mut workspace, &format!(
                "import socket,errno\ns=socket.socket({family})\nself.addCleanup(s.close)\n\
                 with self.assertRaises(OSError) as e: s.connect(({address:?},{foreign_port}))\n\
                 self.assertIn(e.exception.errno,(errno.EPERM,errno.EACCES))"
            ));
            let denied = workspace.run("python_test", "", None, 120.0).unwrap();
            assert!(denied.ok, "{case}: {denied:?}");
            if runtime == "node" {
                workspace.write_file("deny.test.cjs", &format!(
                    "const test=require(\"node:test\"),assert=require(\"node:assert/strict\"),net=require(\"node:net\");\n\
                     test(\"no lease denies loopback\",async()=>{{await new Promise((resolve,reject)=>{{const s=net.createConnection({{host:{address:?},port:{foreign_port}}});s.on(\"connect\",()=>{{s.destroy();reject(new Error(\"default allowed\"))}});s.on(\"error\",e=>{{try{{assert.ok([\"EPERM\",\"EACCES\"].includes(e.code));resolve()}}catch(e){{reject(e)}}}})}});}});"
                )).unwrap();
                let denied = workspace.run("node_test", "deny.test.cjs", None, 120.0).unwrap();
                assert!(denied.ok, "{case}: {denied:?}");
            }
            let lease = workspace.lease_loopback_listener(ipv6).unwrap();
            let port = lease.endpoint().1;
            let serving = lease.clone();
            let worker = std::thread::spawn(move || serve(&serving));
            let result = if runtime == "python" {
                make_test_source(&mut workspace, &format!(
                    "import socket,errno\ns=socket.socket({family})\nself.addCleanup(s.close)\n\
                     s.settimeout(3); s.connect(({address:?},{port})); s.sendall(b\"request\"); self.assertEqual(s.recv(64),b\"OWNED_API_OK\")\n\
                     other=socket.socket({family}); self.addCleanup(other.close)\n\
                     with self.assertRaises(OSError) as e: other.connect(({address:?},{foreign_port}))\n\
                     self.assertIn(e.exception.errno,(errno.EPERM,errno.EACCES))\n\
                     udp=socket.socket({family},socket.SOCK_DGRAM); self.addCleanup(udp.close)\n\
                     with self.assertRaises(OSError) as e: udp.sendto(b\"denied\",({address:?},{port}))\n\
                     self.assertIn(e.exception.errno,(errno.EPERM,errno.EACCES))"
                ));
                workspace.run("python_test", "", None, 120.0).unwrap()
            } else {
                workspace.write_file("api.test.cjs", &format!(
                    "const test=require(\"node:test\"), assert=require(\"node:assert/strict\"),net=require(\"node:net\");\n\
                     test(\"owned API only\",async()=>{{\n\
                     await new Promise((resolve,reject)=>{{const s=net.createConnection({{host:{address:?},port:{port}}}); s.setTimeout(3000,()=>{{s.destroy();reject(new Error(\"timeout\"))}}); s.on(\"error\",reject); s.on(\"connect\",()=>s.write(\"request\")); s.on(\"data\",d=>{{try{{assert.equal(d.toString(),\"OWNED_API_OK\");s.end();resolve()}}catch(e){{s.destroy();reject(e)}}}})}});\n\
                     await new Promise((resolve,reject)=>{{const s=net.createConnection({{host:{address:?},port:{foreign_port}}});s.on(\"connect\",()=>{{s.destroy();reject(new Error(\"foreign allowed\"))}});s.on(\"error\",e=>{{try{{assert.ok([\"EPERM\",\"EACCES\"].includes(e.code));resolve()}}catch(e){{reject(e)}}}})}});}});"
                )).unwrap();
                workspace.run("node_test", "api.test.cjs", None, 120.0).unwrap()
            };
            let received = worker.join().unwrap();
            assert!(result.ok, "{case}: {result:?}");
            assert_eq!(received, [Ok(b"request".to_vec())], "{case}");
            assert_eq!(lease.fileno(), -1, "{case}");
            assert!(workspace.lease_snapshot().is_empty(), "{case}");
            assert_eq!(workspace.probe_cache_len(), 0, "{case}");
            drop(foreign);
        }
    }
}

/// Ports `HostExecution::test_loopback_lease_revocation_stop_and_first_recovery`.
///
/// `task.cancel()` is `set_abort`: the call then ends with `Error::Aborted` where Python raised
/// `asyncio.CancelledError`.
#[test]
fn test_loopback_lease_revocation_stop_and_first_recovery() {
    let _runs = one_run_at_a_time();
    let temp = Temp::new();
    let root = temp.0.join("project");
    let mut workspace = open(&root);
    for stop_kind in ["lease", "thread", "event", "task", "before_start"] {
        let lease = workspace.lease_loopback_listener(false).unwrap();
        let (address, port) = lease.endpoint();
        let ready = root.join(".earendel-tmp/lease-ready");
        let _ = std::fs::remove_file(&ready);
        make_test_source(
            &mut workspace,
            "import pathlib,time\npathlib.Path(\".earendel-tmp/lease-ready\").write_text(\"ready\")\ntime.sleep(30)",
        );
        let cancel = Event::new();
        if stop_kind == "before_start" {
            cancel.set();
            let result = workspace.run("python_test", "", Some(&cancel), 120.0).unwrap();
            assert!(result.cancelled, "{stop_kind}: {result:?}");
            assert!(!ready.exists(), "{stop_kind}");
            assert_eq!(lease.fileno(), -1, "{stop_kind}");
            make_test_source(&mut workspace, "self.assertEqual(1+1,2)");
            let next = workspace.run("python_test", "", None, 120.0).unwrap();
            assert!(next.ok, "{stop_kind}: {next:?}");
            continue;
        }
        let abort = Event::new();
        if stop_kind == "task" {
            workspace.set_abort(Some(abort.clone()));
        }
        let outcome: Result<Report, Error> = std::thread::scope(|scope| {
            let task = scope.spawn(|| workspace.run("python_test", "", Some(&cancel), 8.0));
            for _ in 0..200 {
                if ready.exists() || task.is_finished() {
                    break;
                }
                std::thread::sleep(Duration::from_millis(20));
            }
            let started = ready.exists();
            if started {
                match stop_kind {
                    "lease" | "thread" => {
                        if stop_kind == "thread" {
                            let closing = lease.clone();
                            std::thread::spawn(move || closing.close()).join().unwrap();
                        } else {
                            lease.close();
                        }
                        // The port stays held until the run has ended.
                        assert!(lease.fileno() >= 0, "{stop_kind}");
                        let challenger =
                            socket2::Socket::new(socket2::Domain::IPV4, socket2::Type::STREAM, None)
                                .unwrap();
                        let taken: std::net::SocketAddr = format!("{address}:{port}").parse().unwrap();
                        assert!(challenger.bind(&taken.into()).is_err(), "{stop_kind}");
                    }
                    "event" => cancel.set(),
                    _ => abort.set(),
                }
            } else {
                cancel.set(); // let the run end; the assertion below fails the test
            }
            let outcome = task.join().unwrap();
            assert!(started, "{stop_kind}: the test must be running before the stop: {outcome:?}");
            outcome
        });
        workspace.set_abort(None);
        if stop_kind == "task" {
            assert_eq!(outcome, Err(Error::Aborted), "{stop_kind}");
        } else {
            let result = outcome.unwrap();
            assert!(result.cancelled, "{stop_kind}: {result:?}");
        }
        assert_eq!(lease.fileno(), -1, "{stop_kind}");
        assert!(!workspace.running(), "{stop_kind}");
        assert!(workspace.lease_snapshot().is_empty(), "{stop_kind}");
        assert_eq!(workspace.probe_cache_len(), 0, "{stop_kind}");
        make_test_source(&mut workspace, "self.assertEqual(1+1,2)");
        let next = workspace.run("python_test", "", None, 120.0).unwrap();
        assert!(next.ok, "{stop_kind}: {next:?}");
    }
}

/// The test's own canary under `/opt/homebrew/var`: one new folder with one file, removed by
/// name when the test ends (`tempfile.TemporaryDirectory(prefix='earendel-owned-canary-', dir=...)`).
struct Canary {
    directory: PathBuf,
    file: PathBuf,
}

impl Drop for Canary {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(&self.file);
        let _ = std::fs::remove_dir(&self.directory);
    }
}

/// Ports `HostExecution::test_homebrew_variable_data_is_not_a_system_dependency_read`.
#[test]
fn test_homebrew_variable_data_is_not_a_system_dependency_read() {
    let _runs = one_run_at_a_time();
    let var = Path::new("/opt/homebrew/var");
    let directory = var.join(format!("earendel-owned-canary-{}", &uuid4_hex()[..12]));
    if !var.is_dir() || std::fs::create_dir(&directory).is_err() {
        eprintln!("SKIPPED: writable Homebrew var required for owned canary");
        return;
    }
    let canary = Canary {
        file: directory.join("owned.txt"),
        directory,
    };
    std::fs::write(&canary.file, "controlled fixture").unwrap();
    let temp = Temp::new();
    let mut workspace = open(&temp.0.join("project"));
    make_test_source(
        &mut workspace,
        &format!(
            "import errno\nwith self.assertRaises(OSError) as denied: open({:?}).read()\n\
             self.assertIn(denied.exception.errno,(errno.EPERM,errno.EACCES))",
            canary.file.to_string_lossy()
        ),
    );
    let result = workspace.run("python_test", "", None, 120.0).unwrap();
    assert!(result.ok, "{result:?}");
    assert_eq!(std::fs::read_to_string(&canary.file).unwrap(), "controlled fixture");
}

/// Ports `HostExecution::test_output_is_bounded_and_source_modification_fails`.
#[test]
fn test_output_is_bounded_and_source_modification_fails() {
    let _runs = one_run_at_a_time();
    let temp = Temp::new();
    let mut workspace = open(&temp.0.join("project"));
    make_test_source(
        &mut workspace,
        "import sys\nprint(\"x\"*200000,flush=True)\nsys.stdout.buffer.write(b\"\\xff\"*100000)",
    );
    let result = workspace.run("python_test", "", None, 120.0).unwrap();
    assert!(result.ok, "{result:?}");
    assert!(result.stdout.len() <= MAX_OUTPUT_BYTES, "{} bytes", result.stdout.len());
    make_test_source(
        &mut workspace,
        "from pathlib import Path\nPath(\"tests/test_case.py\").write_text(\"changed\")",
    );
    let result = workspace.run("python_test", "", None, 120.0).unwrap();
    assert!(!result.ok, "{result:?}");
    assert_eq!(result.reason.as_deref(), Some("sources_changed"), "{result:?}");
}

/// Ports
/// `HostExecution::test_stop_observed_real_rustc_group_then_first_build_test_export_succeeds`.
///
/// Python wrapped `asyncio.create_subprocess_exec` to learn the compiler's pid and asked `ps`;
/// here the compiler is found as the sweep finds a run's processes (libproc: a process whose
/// program is rustc and whose working directory is the workspace).
#[test]
fn test_stop_observed_real_rustc_group_then_first_build_test_export_succeeds() {
    let _runs = one_run_at_a_time();
    let temp = Temp::new();
    let mut workspace = open(&temp.0.join("project"));
    if !rustc_available(&workspace) {
        return;
    }
    // Bounded, ordinary compiler work: no recursion, large allocation or dependencies.
    let functions: String = (0..1000)
        .map(|i| format!("#[inline(never)]fn f{i}(v:u64)->u64{{v.rotate_left(7).wrapping_add({i})}}\n"))
        .collect();
    let calls: String = (0..1000).map(|i| format!("v=f{i}(v);")).collect();
    let heavy = format!("{functions}fn main(){{let mut v=1u64;{calls}println!(\"{{}}\",v);}}");
    assert!(heavy.len() < MAX_FILE_BYTES);
    workspace.write_file("main.rs", &heavy).unwrap();
    assert_eq!(workspace.admission().unwrap()["ok"], true);
    let root = workspace.root().to_string_lossy().into_owned();
    let rustc = workspace.tools.rustc.clone().unwrap();
    let cancel = Event::new();
    let (result, pid) = std::thread::scope(|scope| {
        let task = scope.spawn(|| workspace.run("rust_build", "", Some(&cancel), 30.0).unwrap());
        let mut observed: Option<(i32, i32)> = None;
        let deadline = Instant::now() + Duration::from_secs(15);
        while observed.is_none() && Instant::now() < deadline && !task.is_finished() {
            if let Some(directories) = sweep::working_directories() {
                for (pid, cwd) in directories.rows() {
                    if *cwd == root
                        && ffi::program_path(*pid)
                            .is_some_and(|program| String::from_utf8_lossy(&program) == rustc)
                    {
                        let pgid = rustix::process::getpgid(rustix::process::Pid::from_raw(*pid))
                            .map(|group| group.as_raw_nonzero().get())
                            .unwrap_or(0);
                        observed = Some((*pid, pgid));
                    }
                }
            }
        }
        cancel.set();
        let stopped = Instant::now();
        let result = task.join().unwrap();
        // result = await asyncio.wait_for(task, 10)
        assert!(stopped.elapsed() < Duration::from_secs(10), "the stopped build must end within 10 s");
        let (pid, pgid) = observed.expect("real rustc process must be observed before Stop");
        // The compiler leads the run's own process group.
        assert_eq!(pid, pgid);
        (result, pid)
    });
    assert!(result.cancelled, "{result:?}");
    assert!(!result.ok, "{result:?}");
    assert!(!result.timed_out, "{result:?}");
    let rows = result.artifacts.as_ref().expect("the result lists its artifacts");
    assert!(!rows.iter().any(|row| row.kind == Kind::Artifact), "{result:?}");
    assert_eq!(workspace.verified_rows(), []);
    // with self.assertRaises(ProcessLookupError): os.kill(compiler.pid, 0)
    assert_eq!(
        rustix::process::test_kill_process(rustix::process::Pid::from_raw(pid).unwrap()),
        Err(rustix::io::Errno::SRCH)
    );
    let mut group = None;
    for _ in 0..100 {
        group = std::process::Command::new("/usr/bin/pgrep")
            .args(["-g", &pid.to_string()])
            .output()
            .unwrap()
            .status
            .code();
        if group == Some(1) {
            break;
        }
        assert_eq!(group, Some(0));
        std::thread::sleep(Duration::from_millis(20));
    }
    assert_eq!(group, Some(1), "owned compiler process group must be empty");
    assert_eq!(workspace.read_file("main.rs").unwrap(), heavy);
    assert_eq!(private_entries(&workspace), Vec::<String>::new());
    let small = "fn main(){println!(\"first recovery\");}\n#[test] fn actual(){assert_eq!(2+2,4);}";
    workspace.write_file("main.rs", small).unwrap();
    let built = workspace.run("rust_build", "", None, 120.0).unwrap();
    assert!(built.ok, "{built:?}");
    let tested = workspace.run("rust_test", "", None, 120.0).unwrap();
    assert!(tested.ok, "{tested:?}");
    let archive = unzip(&workspace.export_zip().unwrap());
    assert_eq!(member(&archive, "main.rs").data, small.as_bytes());
    let verified = workspace.verified_rows();
    let app = verified
        .iter()
        .find(|row| row.path == "build/app")
        .expect("build/app is verified");
    assert_eq!(digest(&member(&archive, "build/app").data), app.sha256);
    assert_eq!(member(&archive, "build/app").mode & 0o777, 0o755);
}

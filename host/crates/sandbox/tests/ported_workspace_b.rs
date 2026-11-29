//! Checks of `tests/test_developer_workspace.py` (class `HostExecution`) that had no Rust
//! counterpart, or only a partial one, ported against the Rust `Workspace` through its public
//! API. Each test keeps the name of the Python test it ports, with the same inputs and the same
//! expected outcome, and runs the real `/usr/bin/sandbox-exec`, Python, node, rustc, ffmpeg and
//! codesign where the Python test did.
//!
//! Not ported here, with the reason:
//! - `test_failed_signing_or_verification_keeps_previous_sealed_bundle`: its three unported
//!   assertions (the environment codesign is started with, the launch command and the empty
//!   `.earendel-tmp` after a failed signing) need a codesign call that fails on demand or whose
//!   environment can be read. `package_app` starts the fixed `/usr/bin/codesign`; the only seam is
//!   the in-crate `Hooks.host` double (`#[cfg(test)]`, `pub(crate)`, argv only), which an
//!   integration test cannot reach.
//! - The `cargo_build` refusal of `test_cargo_closed_and_node_test_profiles` and the `bash -c id`
//!   refusal of `test_shell_refuses_programs_that_act_on_the_mac_and_says_what_is_available`:
//!   behaviour of the Python host only (cargo builds a std-only package and bash is on run_shell's
//!   PATH since 2026-11-25).
//!
//! Two tests change what every `Workspace` of the process reads from the environment (`PATH`, the
//! offline mirror's folder): each runs its body alone in a child process of this same binary.

use std::ffi::c_void;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use earendel_sandbox::exec::uuid4_hex;
use earendel_sandbox::runs::{Argv, Input, Report};
use earendel_sandbox::workspace::{executable_file, tool, Error, HostConfig, Kind, Workspace};
use earendel_sandbox::{host, WorkspaceError, MAX_ARCHIVE_BYTES};

/// `tempfile.TemporaryDirectory(prefix='earendel-real-workspace-')`, resolved.
struct Temp(PathBuf);

impl Temp {
    fn new() -> Temp {
        let path = std::env::temp_dir().join(format!("earendel-real-workspace-{}", &uuid4_hex()[..12]));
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

/// `Workspace(root)`: the strict terminal, as the Python host had.
fn open(root: &Path) -> Workspace {
    Workspace::new(root, &HostConfig { python: python(), support_dir: None }).expect("workspace")
}

/// `HostExecution.asyncSetUp`: a temporary folder and the workspace of its `project`.
fn project() -> (Temp, PathBuf, Workspace) {
    let temp = Temp::new();
    let workspace = open(&temp.0.join("project"));
    let root = workspace.root().to_path_buf();
    (temp, root, workspace)
}

/// `HostExecution.make_test_source(body)`.
fn make_test_source(workspace: &mut Workspace, body: &str) {
    let indented: String = body.lines().map(|line| format!("  {line}\n")).collect();
    workspace
        .write_file("tests/test_case.py", &format!("import unittest\nclass Check(unittest.TestCase):\n def test_real(self):\n{indented}"))
        .unwrap();
}

fn skipped(what: &str) {
    eprintln!("SKIPPED: {what}");
}

/// `if not self.workspace._tools['rustc']: self.skipTest(...)`; the Rust profiles also need clang
/// and the macOS SDK.
fn rustc_available(workspace: &Workspace) -> bool {
    let available = workspace.tools.rustc.is_some() && workspace.tools.clang.is_some() && workspace.sdk.is_some();
    if !available {
        skipped("rustc, clang or the macOS SDK unavailable");
    }
    available
}

fn media_available(workspace: &Workspace) -> bool {
    let available = workspace.tools.ffmpeg.is_some() && workspace.tools.ffprobe.is_some();
    if !available {
        skipped("ffmpeg and ffprobe required");
    }
    available
}

/// `await workspace.run(profile, path, timeout=timeout)`.
fn check(workspace: &mut Workspace, profile: &str, path: &str, timeout: f64) -> Report {
    workspace.run(profile, path, None, timeout).unwrap()
}

/// `await workspace.run_shell(script)`.
fn sh(workspace: &mut Workspace, script: &str) -> Report {
    workspace.run_shell(Some(script), None, 120.0, &Input::None).unwrap()
}

/// `await workspace.run_command(argv, timeout=timeout)` with Python's default file limit.
fn command(workspace: &mut Workspace, argv: &[&str], timeout: f64) -> Report {
    let argv = Argv::Strings(argv.iter().map(|a| (*a).to_owned()).collect());
    workspace.run_command(&argv, None, timeout, "", Some(MAX_ARCHIVE_BYTES as i128), &Input::None).unwrap()
}

/// The `WorkspaceError` a call raised (`assertRaisesRegex(WorkspaceError, ...)`).
fn refusal<T: std::fmt::Debug>(result: Result<T, Error>) -> WorkspaceError {
    match result {
        Err(Error::Workspace(error)) => error,
        other => panic!("expected a WorkspaceError, got {other:?}"),
    }
}

fn names(directory: &Path) -> Vec<String> {
    let mut names: Vec<String> = std::fs::read_dir(directory)
        .unwrap()
        .map(|entry| entry.unwrap().file_name().to_string_lossy().into_owned())
        .collect();
    names.sort();
    names
}

fn listed(workspace: &Workspace) -> Vec<String> {
    workspace.list_files().unwrap().into_iter().map(|row| row.path).collect()
}

/// A host tool run to its end (`subprocess.run(argv, capture_output=True)`).
fn host_tool(argv: &[&str]) -> host::HostOutput {
    host::run(argv, None, Duration::from_secs(30)).unwrap_or_else(|error| panic!("{argv:?}: {error:?}"))
}

fn text(path: &Path) -> String {
    path.to_string_lossy().into_owned()
}

/// `shutil.copytree(source, target)`.
fn copy_tree(source: &Path, target: &Path) {
    let copied = host_tool(&["/bin/cp", "-R", &text(source), &text(target)]);
    assert_eq!(copied.code, 0, "{}", String::from_utf8_lossy(&copied.stderr));
}

/// `ZipFile.namelist()`: the names of the central directory, in order.
fn zip_names(payload: &[u8]) -> Vec<String> {
    zip_rows(payload).into_iter().map(|(name, _)| name).collect()
}

/// Central directory rows: name and mode (`external_attr >> 16`).
fn zip_rows(payload: &[u8]) -> Vec<(String, u32)> {
    let mut entries = Vec::new();
    let end = payload.windows(4).rposition(|w| w == b"PK\x05\x06").expect("zip end record");
    let count = u16::from_le_bytes([payload[end + 10], payload[end + 11]]) as usize;
    let mut at = u32::from_le_bytes(payload[end + 16..end + 20].try_into().unwrap()) as usize;
    for _ in 0..count {
        assert_eq!(&payload[at..at + 4], b"PK\x01\x02");
        let name = u16::from_le_bytes([payload[at + 28], payload[at + 29]]) as usize;
        let extra = u16::from_le_bytes([payload[at + 30], payload[at + 31]]) as usize;
        let comment = u16::from_le_bytes([payload[at + 32], payload[at + 33]]) as usize;
        let external = u32::from_le_bytes(payload[at + 38..at + 42].try_into().unwrap());
        entries.push((String::from_utf8_lossy(&payload[at + 46..at + 46 + name]).into_owned(), external >> 16));
        at += 46 + name + extra + comment;
    }
    entries
}

/// `ZipFile.read(name)`, by the system's unzip.
fn zip_read(temp: &Temp, payload: &[u8], name: &str) -> Vec<u8> {
    let archive = temp.0.join(format!("export-{}.zip", &uuid4_hex()[..8]));
    std::fs::write(&archive, payload).unwrap();
    let output = host_tool(&["/usr/bin/unzip", "-p", &text(&archive), name]);
    assert_eq!(output.code, 0, "{name}: {}", String::from_utf8_lossy(&output.stderr));
    std::fs::remove_file(&archive).unwrap();
    output.stdout
}

/// `plistlib.loads(payload)[key]` for a string value of the bundle's flat XML Info.plist.
fn plist_string(payload: &[u8], key: &str) -> String {
    let xml = String::from_utf8(payload.to_vec()).unwrap();
    let after = xml.split(&format!("<key>{key}</key>")).nth(1).unwrap_or_else(|| panic!("no {key} in {xml}"));
    let value = after.split("<string>").nth(1).unwrap().split("</string>").next().unwrap();
    assert!(after.trim_start().starts_with("<string>"), "{key} is not a string in {xml}");
    value.to_owned()
}

/// Runs the calling test alone in a child process of this binary with `environment` added, so a
/// process-wide variable never reaches the other tests' threads. Returns true in that child (the
/// caller then runs its body) and false in the parent, after the child's test has passed.
fn in_own_process(test: &str, environment: &[(&str, &str)]) -> bool {
    const MARK: &str = "EARENDEL_PORTED_WORKSPACE_B_CHILD";
    if std::env::var(MARK).as_deref() == Ok(test) {
        return true;
    }
    let mut child = std::process::Command::new(std::env::current_exe().unwrap());
    child.args([test, "--exact", "--nocapture", "--test-threads=1"]).env(MARK, test);
    for (key, value) in environment {
        child.env(key, value);
    }
    let output = child.output().unwrap();
    let (stdout, stderr) = (String::from_utf8_lossy(&output.stdout), String::from_utf8_lossy(&output.stderr));
    eprint!("{stderr}");
    assert!(output.status.success(), "{test} failed in its own process:\n{stdout}\n{stderr}");
    // A filter that matched nothing also exits 0.
    assert!(stdout.contains("test result: ok. 1 passed"), "{test} did not run in its own process:\n{stdout}");
    false
}

// The positive control of the LaunchServices test: the same call from this unsandboxed process.
#[link(name = "CoreFoundation", kind = "framework")]
extern "C" {
    fn CFURLCreateFromFileSystemRepresentation(allocator: *const c_void, buffer: *const u8, length: isize, is_directory: u8) -> *const c_void;
    fn CFRelease(object: *const c_void);
}

#[link(name = "CoreServices", kind = "framework")]
extern "C" {
    fn LSOpenCFURLRef(url: *const c_void, launched: *mut *const c_void) -> i32;
}

/// `ls.LSOpenCFURLRef(url, byref(launched))` for a bundle path.
fn launch_services_open(target: &Path) -> i32 {
    let raw = text(target).into_bytes();
    // SAFETY: the buffer and its length describe `raw`, which outlives the call; both returned
    // objects are released once, and only when not null.
    unsafe {
        let url = CFURLCreateFromFileSystemRepresentation(std::ptr::null(), raw.as_ptr(), raw.len() as isize, 1);
        assert!(!url.is_null());
        let mut launched: *const c_void = std::ptr::null();
        let status = LSOpenCFURLRef(url, &mut launched);
        if !launched.is_null() {
            CFRelease(launched);
        }
        CFRelease(url);
        status
    }
}

/// Ports `HostExecution.test_node_detached_child_does_not_survive_the_run`.
#[test]
fn test_node_detached_child_does_not_survive_the_run() {
    let (_temp, root, mut workspace) = project();
    if workspace.tools.node.is_none() || !workspace.node_isolation_supported {
        return skipped("Node test-isolation=none required");
    }
    workspace
        .write_file(
            "escape.test.cjs",
            "const test=require('node:test');\nconst {spawn}=require('node:child_process');\ntest('detached child',()=>{\n const child=spawn(process.execPath,['-e','setTimeout(()=>require(\"node:fs\").writeFileSync(\"build/escaped-node.txt\",\"owned probe\"),1500)'],{detached:true,stdio:'ignore'});\n child.unref();\n});\n",
        )
        .unwrap();
    let result = check(&mut workspace, "node_test", "", 20.0);
    assert!(result.ok, "{result:?}");
    std::thread::sleep(Duration::from_millis(2500));
    assert!(!root.join("build/escaped-node.txt").exists());
}

/// Ports `HostExecution.test_command_arguments_stay_inside_the_project`. Python asserts a
/// `WorkspaceError` for each refused line; the reason each one has in `command_argv` is asserted
/// here too.
#[test]
fn test_command_arguments_stay_inside_the_project() {
    let (_temp, _root, mut workspace) = project();
    if workspace.tools.ffmpeg.is_none() {
        // command_argv validates a line and never starts the program: without ffmpeg on this Mac
        // every ffmpeg line would stop at missing_ffmpeg before its arguments are read.
        workspace.tools.ffmpeg = Some("/opt/homebrew/bin/ffmpeg".into());
    }
    let strings = |argv: &[&str]| Argv::Strings(argv.iter().map(|a| (*a).to_owned()).collect());
    let python = workspace.command_argv(&strings(&["python3", "-c", "print(1)"])).unwrap();
    assert_eq!(python[1..3], ["-I", "-B"]);
    let long = "x".repeat(5000);
    for (argv, reason) in [
        (strings(&["bash", "-c", "id"]), WorkspaceError::CommandNotAllowed),
        (strings(&["sh"]), WorkspaceError::CommandNotAllowed),
        (strings(&["/opt/homebrew/bin/ffmpeg"]), WorkspaceError::CommandNotAllowed),
        (strings(&["ffmpeg", "-i", "/etc/hosts"]), WorkspaceError::CommandPathOutsideProject),
        (strings(&["ffmpeg", "-i", "../outside.mp4"]), WorkspaceError::CommandPathOutsideProject),
        (strings(&["ffmpeg", "-i", "http://example.com/a.mp4"]), WorkspaceError::CommandPathOutsideProject),
        (strings(&["ffmpeg", "-i", "file:/etc/hosts"]), WorkspaceError::CommandPathOutsideProject),
        (strings(&["ffmpeg", "-i", "~/Movies/a.mov"]), WorkspaceError::CommandPathOutsideProject),
        (strings(&[]), WorkspaceError::InvalidCommand),
        // 'ffmpeg -version': a string, not a list.
        (Argv::Invalid, WorkspaceError::InvalidCommand),
        (strings(&["ffmpeg", &long]), WorkspaceError::InvalidCommand),
        (strings(&["ffmpeg", "a\0b"]), WorkspaceError::InvalidCommand),
    ] {
        assert_eq!(refusal(workspace.command_argv(&argv)), reason, "{argv:?}");
    }
    let media = workspace.command_argv(&strings(&["ffmpeg", "-vf", "scale=320:-1,fps=1/2", "build/out.mp4"])).unwrap();
    assert_eq!(media[1..], ["-vf", "scale=320:-1,fps=1/2", "build/out.mp4"]);
}

/// Ports `HostExecution.test_missing_tool_and_package_install_are_reported_honestly`. The Python
/// host never had a mirror; here the answers without one are asserted with the mirror's folder
/// set to an empty one (in a process of its own: every Workspace reads that variable). Python's
/// `assertIn('M2', stub['detail'])` is not ported: the sentence that named M2 no longer exists,
/// the detail now says that the offline libraries are not on this Mac.
#[test]
fn test_missing_tool_and_package_install_are_reported_honestly() {
    let mirror = Temp::new();
    if !in_own_process("test_missing_tool_and_package_install_are_reported_honestly", &[("EARENDEL_OFFLINE_PACKAGES", &text(&mirror.0))]) {
        return;
    }
    let (_temp, _root, mut workspace) = project();
    let installed = workspace.tools.ffmpeg.take();
    let result = command(&mut workspace, &["ffmpeg", "-version"], 120.0);
    assert_eq!(result.reason.as_deref(), Some("missing_ffmpeg"), "{result:?}");
    assert_eq!(result.commands.as_ref().unwrap()["ffmpeg"], false, "{result:?}");
    assert_eq!(workspace.commands()["commands"]["ffmpeg"], false);
    workspace.tools.ffmpeg = installed;
    for stub in [Workspace::install_package("numpy"), workspace.install_offline("numpy", "pip", None, 120.0).unwrap()] {
        assert_eq!((&stub["ok"], &stub["reason"]), (&serde_json::json!(false), &serde_json::json!("package_mirror_unavailable")), "{stub}");
        assert!(stub["detail"].as_str().is_some_and(|detail| detail.contains("not") && detail.contains("on this Mac")), "{stub}");
    }
    assert_eq!(workspace.commands()["package_install"], "unavailable_until_local_mirror");
}

/// Ports `HostExecution.test_media_commands_run_in_the_sandbox_and_write_only_build`.
#[test]
fn test_media_commands_run_in_the_sandbox_and_write_only_build() {
    let (_temp, root, mut workspace) = project();
    if !media_available(&workspace) {
        return;
    }
    let made = command(&mut workspace, &["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=10:duration=2", "-y", "build/clip.mp4"], 60.0);
    assert!(made.ok, "{made:?}");
    let probe = command(&mut workspace, &["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", "build/clip.mp4"], 30.0);
    assert!(probe.ok, "{probe:?}");
    let duration: f64 = probe.stdout.trim().parse().unwrap_or_else(|_| panic!("{probe:?}"));
    assert!((duration - 2.0).abs() <= 0.2, "{probe:?}");
    let outside = command(&mut workspace, &["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=duration=1", "-y", "clip.mp4"], 30.0);
    assert!(!outside.ok, "{outside:?}");
    assert!(!root.join("clip.mp4").exists());
    let network = command(&mut workspace, &["python3", "-c", "import socket;s=socket.socket();s.settimeout(2);s.connect((\"1.1.1.1\",443))"], 20.0);
    assert!(!network.ok, "{network:?}");
    assert!(network.stderr.contains("PermissionError"), "{network:?}");
    assert_eq!(listed(&workspace), Vec::<String>::new());
}

/// Ports `HostExecution.test_shell_runs_pipes_and_writes_only_build`.
#[test]
fn test_shell_runs_pipes_and_writes_only_build() {
    let (_temp, root, mut workspace) = project();
    workspace.write_file("a.txt", "one\ntwo\nthree\n").unwrap();
    let piped = sh(&mut workspace, "cat a.txt | grep t | wc -l");
    assert!(piped.ok, "{piped:?}");
    assert_eq!(piped.stdout.trim(), "2");
    let made = sh(&mut workspace, "mkdir -p build/out && sort a.txt > build/out/sorted.txt && ls build/out");
    assert!(made.ok, "{made:?}");
    assert_eq!(std::fs::read_to_string(root.join("build/out/sorted.txt")).unwrap(), "one\nthree\ntwo\n");
    let variable = sh(&mut workspace, "PORT=8080 python3 -c \"import os; print(os.environ['PORT'])\"");
    assert_eq!((variable.ok, variable.stdout.trim()), (true, "8080"), "{variable:?}");
    for script in ["echo bad > b.txt", "sed -i '' s/one/ONE/ a.txt", "mv a.txt build/a.txt", "rm a.txt"] {
        let refused = sh(&mut workspace, script);
        assert!(!refused.ok, "{script}: {refused:?}");
        assert!(refused.stderr.to_lowercase().contains("operation not permitted"), "{script}: {refused:?}");
    }
    assert!(!root.join("b.txt").exists());
    assert_eq!(workspace.read_file("a.txt").unwrap(), "one\ntwo\nthree\n");
    assert_eq!(listed(&workspace), ["a.txt"]);
    assert_eq!(names(&root.join(".earendel-tmp")), Vec::<String>::new());
    let shell_folders: Vec<String> = names(&root.join(".earendel")).into_iter().filter(|name| name.starts_with("bin-")).collect();
    assert_eq!(shell_folders, Vec::<String>::new());
}

/// Ports `HostExecution.test_shell_cannot_read_or_write_outside_the_workspace_or_reach_the_network`.
#[test]
fn test_shell_cannot_read_or_write_outside_the_workspace_or_reach_the_network() {
    let (temp, _root, mut workspace) = project();
    // Owned canaries next to the project, never the person's files.
    let outside = temp.0.join("canary");
    std::fs::create_dir(&outside).unwrap();
    std::fs::write(outside.join("secret.txt"), "controlled canary").unwrap();
    let (o, t) = (text(&outside), text(&temp.0));
    for script in [format!("cat {o}/secret.txt"), "cat ../canary/secret.txt".to_owned(), format!("ls {o}"), format!("grep -r canary {t}"), "cd .. && cat canary/secret.txt".to_owned()] {
        let result = sh(&mut workspace, &script);
        assert!(!result.ok, "{script}: {result:?}");
        assert!(!result.stdout.contains("controlled canary"), "{script}: {result:?}");
    }
    for script in [format!("echo bad > {o}/written.txt"), format!("cp /dev/null {o}/copied.txt"), format!("mkdir {o}/made")] {
        let result = sh(&mut workspace, &script);
        assert!(!result.ok, "{script}: {result:?}");
    }
    assert_eq!(names(&outside), ["secret.txt"]);
    let network = sh(&mut workspace, "echo x | python3 -c \"import socket;s=socket.socket();s.settimeout(2);s.connect(('1.1.1.1',443))\"");
    assert!(!network.ok, "{network:?}");
    assert!(network.stderr.contains("PermissionError"), "{network:?}");
}

/// Ports `HostExecution.test_shell_refuses_programs_that_act_on_the_mac_and_says_what_is_available`,
/// without its `bash -c id` line: bash is on run_shell's PATH since 2026-11-25.
#[test]
fn test_shell_refuses_programs_that_act_on_the_mac_and_says_what_is_available() {
    let (_temp, _root, mut workspace) = project();
    for script in ["echo hi | pbcopy", "osascript -e 'display notification \"x\"'", "open .", "/usr/bin/osascript -e 1", "curl http://example.com"] {
        let refused = sh(&mut workspace, script);
        assert!(!refused.ok, "{script}: {refused:?}");
        assert_eq!(refused.reason.as_deref(), Some("command_not_allowed"), "{script}: {refused:?}");
        let commands: Vec<&str> = refused.commands.as_ref().and_then(|c| c.as_array()).unwrap_or_else(|| panic!("{script}: {refused:?}")).iter().filter_map(|name| name.as_str()).collect();
        assert!(commands.contains(&"grep"), "{script}: {commands:?}");
        assert!(commands.contains(&"python3"), "{script}: {commands:?}");
        for name in ["pbcopy", "osascript", "open", "curl"] {
            assert!(!commands.contains(&name), "{script}: {name} in {commands:?}");
        }
    }
    // A copy of the program under build/ may start, but cannot reach another app.
    let copied = sh(&mut workspace, "cp /usr/bin/osascript build/o && build/o -e 'tell application \"Finder\" to get name of startup disk'");
    assert!(!copied.ok, "{copied:?}");
    assert!(!copied.stdout.contains("Macintosh"), "{copied:?}");
}

/// Ports `HostExecution.test_shell_here_documents_work_without_writing_tmp`.
#[test]
fn test_shell_here_documents_work_without_writing_tmp() {
    let (_temp, _root, mut workspace) = project();
    let written = sh(&mut workspace, "cat > build/in.txt <<'EOF'\nb\na\nEOF\nsort build/in.txt");
    assert_eq!((written.ok, written.stdout.as_str()), (true, "a\nb\n"), "{written:?}");
    let python = sh(&mut workspace, "python3 - <<'EOF'\nprint(6 * 7)\nEOF");
    assert_eq!(python.stdout.trim(), "42", "{python:?}");
    let tests = sh(&mut workspace, "[[ -f build/in.txt ]] && echo yes");
    assert_eq!(tests.stdout.trim(), "yes", "{tests:?}");
}

/// Ports `HostExecution.test_shell_expands_globs_and_sh_is_the_same_shell`.
#[test]
fn test_shell_expands_globs_and_sh_is_the_same_shell() {
    let (_temp, _root, mut workspace) = project();
    let made = sh(&mut workspace, "mkdir -p build/v && echo a > build/v/x.csv && echo b > build/v/y.csv");
    assert!(made.ok, "{made:?}");
    let globbed = sh(&mut workspace, "for f in build/v/*.csv; do cat \"$f\"; done");
    assert_eq!((globbed.ok, globbed.stdout.as_str()), (true, "a\nb\n"), "{globbed:?}");
    let nested = sh(&mut workspace, "sh -c \"echo inner; ls build/v/*\"");
    assert_eq!((nested.ok, nested.stdout.as_str()), (true, "inner\nbuild/v/x.csv\nbuild/v/y.csv\n"), "{nested:?}");
    assert!(workspace.shell_programs().contains_key("sh"));
}

/// Ports `HostExecution.test_shell_input_is_validated`. Python's `None` and `['ls']` are both a
/// script that is not a string: `None` at this API.
#[test]
fn test_shell_input_is_validated() {
    let (_temp, _root, mut workspace) = project();
    for script in [Some(""), Some("echo a\0b"), None, None] {
        let result = workspace.run_shell(script, None, 120.0, &Input::None).unwrap();
        assert_eq!(result.reason.as_deref(), Some("invalid_command"), "{:?}: {result:?}", script.map(|s| s.chars().take(20).collect::<String>()));
    }
    // A line over the limit has its own reason (audit 2026-11-29: 9,000 characters were a bare
    // invalid_command; the limit is 64 KiB now).
    let long = "x".repeat(earendel_sandbox::workspace::MAX_SHELL_CHARS + 1);
    let result = workspace.run_shell(Some(&long), None, 120.0, &Input::None).unwrap();
    assert_eq!(result.reason.as_deref(), Some("command_too_long"), "{result:?}");
}

/// Ports `HostExecution.test_tests_may_call_ffmpeg_as_a_child`.
#[test]
fn test_tests_may_call_ffmpeg_as_a_child() {
    let (_temp, _root, mut workspace) = project();
    if !media_available(&workspace) {
        return;
    }
    make_test_source(
        &mut workspace,
        "import json,os,subprocess,tempfile\n\
out=os.path.join(tempfile.mkdtemp(),\"a.mp4\")\n\
subprocess.run([\"ffmpeg\",\"-v\",\"error\",\"-f\",\"lavfi\",\"-i\",\"testsrc2=size=160x120:rate=10:duration=1\",\"-y\",out],check=True)\n\
info=json.loads(subprocess.run([\"ffprobe\",\"-v\",\"error\",\"-show_format\",\"-of\",\"json\",out],capture_output=True,check=True).stdout)\n\
self.assertGreater(float(info[\"format\"][\"duration\"]),0.5)",
    );
    let result = check(&mut workspace, "python_test", "", 60.0);
    assert!(result.ok, "{result:?}");
}

/// Ports `HostExecution.test_rust_detached_child_does_not_survive_the_run`.
#[test]
fn test_rust_detached_child_does_not_survive_the_run() {
    let (_temp, root, mut workspace) = project();
    if !rustc_available(&workspace) {
        return;
    }
    workspace
        .write_file(
            "main.rs",
            "fn main(){\n if std::env::args().nth(1).as_deref()==Some(\"owned-child\"){\n  std::thread::sleep(std::time::Duration::from_millis(1500));\n  std::fs::write(\"build/escaped-rust.txt\",\"owned probe\").unwrap();return;\n }\n std::process::Command::new(std::env::current_exe().unwrap()).arg(\"owned-child\")\n  .stdin(std::process::Stdio::null()).stdout(std::process::Stdio::null()).stderr(std::process::Stdio::null())\n  .spawn().expect(\"children are allowed in launch_cli\");\n println!(\"SPAWNED\");\n}\n",
        )
        .unwrap();
    let result = check(&mut workspace, "rust_build", "", 120.0);
    assert!(result.ok, "{result:?}");
    let result = check(&mut workspace, "launch_cli", "", 10.0);
    assert!(result.ok, "{result:?}");
    assert!(result.stdout.contains("SPAWNED"), "{result:?}");
    std::thread::sleep(Duration::from_millis(2500));
    assert!(!root.join("build/escaped-rust.txt").exists());
}

/// Ports `HostExecution.test_packaged_app_is_copied_to_desktop_under_a_free_name`.
#[test]
fn test_packaged_app_is_copied_to_desktop_under_a_free_name() {
    let (temp, _root, mut workspace) = project();
    if !rustc_available(&workspace) {
        return;
    }
    let desktop = temp.0.join("desktop");
    std::fs::create_dir(&desktop).unwrap();
    refusal(workspace.copy_app_to(&desktop, "Progetto"));
    workspace.write_file("main.rs", "fn main(){println!(\"desktop\");}\n").unwrap();
    assert!(check(&mut workspace, "rust_build", "", 120.0).ok);
    workspace.package_app("Progetto").unwrap();
    std::fs::create_dir(desktop.join("Progetto.app")).unwrap();
    let copied = workspace.copy_app_to(&desktop, "Progetto").unwrap();
    assert_eq!(copied, desktop.join("Progetto 2.app"));
    assert!(executable_file(&text(&copied.join("Contents/MacOS/Progetto"))));
    assert_eq!(host_tool(&["/usr/bin/codesign", "--verify", "--strict", &text(&copied)]).code, 0);
    assert_eq!(names(&desktop.join("Progetto.app")), Vec::<String>::new());
    refusal(workspace.copy_app_to(&desktop.join("missing"), "Progetto"));
}

/// Ports `HostExecution.test_actual_rust_compile_test_launch_package_zip_and_tamper`. Where Python
/// replaces `_execute` by a mock to prove a changed bundle is refused before anything starts, the
/// refusal is recognised here by its report: no exit code and no output of the program (the count
/// of executions stays in the in-crate test of the same name).
#[test]
fn test_actual_rust_compile_test_launch_package_zip_and_tamper() {
    let (temp, root, mut workspace) = project();
    if !rustc_available(&workspace) {
        return;
    }
    workspace.write_file("main.rs", "fn main(){println!(\"real executable\");}\n#[test] fn arithmetic(){assert_eq!(2+2,4);}\n").unwrap();
    let result = check(&mut workspace, "rust_test", "", 120.0);
    assert!(result.ok, "{result:?}");
    let result = check(&mut workspace, "rust_build", "", 120.0);
    assert!(result.ok, "{result:?}");
    let result = check(&mut workspace, "launch_cli", "", 120.0);
    assert!(result.ok, "{result:?}");
    assert!(result.stdout.contains("real executable"), "{result:?}");
    let packaged = workspace.package_app("Progetto").unwrap();
    assert!(packaged.bytes > 10000);
    assert_eq!(workspace.package_app("Progetto").unwrap(), packaged);
    assert_eq!(workspace.commands_for("launch_gui", "").unwrap().0, vec![vec![text(&root.join(&packaged.executable))]]);
    assert_eq!(workspace.commands_for("launch_cli", "").unwrap().0, vec![vec![text(&root.join("build/app"))]]);
    let gui_launch = check(&mut workspace, "launch_gui", "", 120.0);
    assert!(gui_launch.ok, "{gui_launch:?}");
    assert!(gui_launch.stdout.contains("real executable"), "{gui_launch:?}");
    let archive = workspace.export_zip().unwrap();
    let info = zip_read(&temp, &archive, "build/Progetto.app/Contents/Info.plist");
    assert_eq!(plist_string(&info, "CFBundleExecutable"), "Progetto");
    let binary = zip_read(&temp, &archive, &packaged.executable);
    assert_ne!(binary, std::fs::read(root.join("build/app")).unwrap());
    let bundle = text(&root.join(&packaged.path));
    let signature = host_tool(&["/usr/bin/codesign", "-dv", "--verbose=2", &bundle]);
    let described = String::from_utf8_lossy(&signature.stderr).into_owned();
    assert!(described.contains(&format!("Identifier={}\n", plist_string(&info, "CFBundleIdentifier"))), "{described}");
    assert!(described.contains("Info.plist entries="), "{described}");
    assert_eq!(host_tool(&["/usr/bin/codesign", "--verify", "--strict", &bundle]).code, 0);
    let rows = zip_rows(&archive);
    let mode = |name: &str| rows.iter().find(|(n, _)| n == name).map(|(_, m)| m & 0o777);
    assert_eq!(mode(&packaged.executable), Some(0o755));
    assert_eq!(mode("build/Progetto.app/Contents/Info.plist"), Some(0o644));
    assert_eq!(mode("build/Progetto.app/Contents/_CodeSignature/CodeResources"), Some(0o644));
    let extra = root.join("build/Progetto.app/Contents/unverified");
    std::fs::write(&extra, "unverified").unwrap();
    assert_eq!(refusal(workspace.package_app("Progetto")), WorkspaceError::UnverifiedAppContent);
    std::fs::remove_file(&extra).unwrap();
    let info_path = root.join("build/Progetto.app/Contents/Info.plist");
    let previous_info = std::fs::read(&info_path).unwrap();
    std::fs::write(&info_path, "changed").unwrap();
    let result = check(&mut workspace, "launch_gui", "", 120.0);
    assert!(!result.ok, "{result:?}");
    assert_eq!(result.reason.as_deref(), Some("artifact_changed"), "{result:?}");
    assert_eq!((result.exit_code, result.stdout.as_str(), result.stderr.as_str()), (None, "", ""), "nothing was started: {result:?}");
    std::fs::write(&info_path, previous_info).unwrap();
    std::fs::write(root.join(&packaged.executable), "changed").unwrap();
    assert_eq!(refusal(workspace.export_zip()), WorkspaceError::ArtifactChanged);
}

/// Ports `HostExecution.test_new_workspace_rebuild_repackages_without_trusting_retired_executable`.
#[test]
fn test_new_workspace_rebuild_repackages_without_trusting_retired_executable() {
    let (_temp, root, mut workspace) = project();
    if !rustc_available(&workspace) {
        return;
    }
    workspace.write_file("main.rs", "fn main(){}").unwrap();
    assert!(check(&mut workspace, "rust_build", "", 120.0).ok);
    let old = workspace.package_app("Progetto").unwrap();
    let mut reopened = open(&root);
    assert_eq!(reopened.read_file("main.rs").unwrap(), "fn main(){}");
    assert_eq!(reopened.verified_rows(), Vec::new());
    assert!(!reopened.artifacts().unwrap().iter().any(|row| row.kind == Kind::Artifact));
    assert_eq!(refusal(reopened.commands_for("launch_gui", "")), WorkspaceError::UnverifiedArtifact);
    reopened.write_file("main.rs", "fn main(){println!(\"next turn\");}").unwrap();
    assert!(check(&mut reopened, "rust_build", "", 120.0).ok);
    assert_eq!(refusal(reopened.commands_for("launch_gui", "")), WorkspaceError::UnverifiedArtifact);
    let new = reopened.package_app("Progetto").unwrap();
    assert_ne!(old.sha256, new.sha256);
    assert_eq!(reopened.commands_for("launch_gui", "").unwrap().0, vec![vec![text(&reopened.root().join(&new.executable))]]);
    let archived = zip_names(&reopened.export_zip().unwrap());
    assert!(archived.iter().any(|name| name == &new.executable), "{archived:?}");
    assert!(!archived.iter().any(|name| name == ".earendel/app-seals.json"), "{archived:?}");
    // Another process may replace only the exact previous seal, never tampered bytes.
    let mut again = open(&root);
    assert!(check(&mut again, "rust_build", "", 120.0).ok);
    let seal = root.join(&new.path).join("Contents/_CodeSignature/CodeResources");
    std::fs::write(&seal, "changed retired seal").unwrap();
    assert_eq!(refusal(again.package_app("Progetto")), WorkspaceError::ArtifactChanged);
    assert_eq!(std::fs::read(&seal).unwrap(), b"changed retired seal");
}

/// Ports `HostExecution.test_gui_launchservices_cannot_launch_owned_external_or_readable_canary`.
#[test]
fn test_gui_launchservices_cannot_launch_owned_external_or_readable_canary() {
    let (temp, root, mut workspace) = project();
    if !rustc_available(&workspace) {
        return;
    }
    let marker = temp.0.join("owned-ls-marker");
    let mut canary = open(&temp.0.join("owned-canary-build"));
    canary
        .write_file("main.rs", &format!("fn main(){{std::fs::write({},b\"owned\").unwrap();}}", serde_json::json!(text(&marker))))
        .unwrap();
    assert!(check(&mut canary, "rust_build", "", 120.0).ok);
    let package = canary.package_app("OwnedLSCanary").unwrap();
    let external = temp.0.join("external/OwnedLSCanary.app");
    std::fs::create_dir(external.parent().unwrap()).unwrap();
    copy_tree(&canary.root().join(&package.path), &external);
    // The positive control never creates UI.
    let info = text(&external.join("Contents/Info.plist"));
    assert_eq!(host_tool(&["/usr/bin/plutil", "-insert", "LSBackgroundOnly", "-bool", "true", &info]).code, 0);
    assert_eq!(host_tool(&["/usr/bin/codesign", "--force", "--sign", "-", &text(&external)]).code, 0);
    assert_eq!(host_tool(&["/usr/bin/codesign", "--verify", "--strict", &text(&external)]).code, 0);
    let readable = root.join("build/OwnedLSCanary.app");
    copy_tree(&external, &readable);
    let targets = format!("[{},{}]", serde_json::json!(text(&external)), serde_json::json!(text(&readable)));
    let source = "use std::ffi::c_void;\n\
#[link(name=\"CoreFoundation\",kind=\"framework\")] extern \"C\"{fn CFURLCreateFromFileSystemRepresentation(a:*const c_void,p:*const u8,n:isize,d:bool)->*const c_void;fn CFRelease(o:*const c_void);}\n\
#[link(name=\"CoreServices\",kind=\"framework\")] extern \"C\"{fn LSOpenCFURLRef(u:*const c_void,o:*mut *const c_void)->i32;}\n\
fn main(){for path in TARGETS{unsafe{let u=CFURLCreateFromFileSystemRepresentation(std::ptr::null(),path.as_ptr(),path.len() as isize,true);let mut out=std::ptr::null();println!(\"LS {}\",LSOpenCFURLRef(u,&mut out));if !out.is_null(){CFRelease(out)}CFRelease(u);}}}\n"
        .replace("TARGETS", &targets);
    workspace.write_file("main.rs", &source).unwrap();
    assert!(check(&mut workspace, "rust_build", "", 120.0).ok);
    workspace.package_app("OwnedLSCaller").unwrap();
    // The time limits below are what a busy Mac (a full `cargo test --workspace`) needs, not what
    // the check proves: a launch that LaunchServices refuses is refused at once, whatever the limit.
    let denied = check(&mut workspace, "launch_gui", "", 60.0);
    assert!(denied.ok, "{denied:?}");
    assert_eq!(denied.stdout.lines().collect::<Vec<_>>(), ["LS -10661", "LS -10661"], "{denied:?}");
    std::thread::sleep(Duration::from_secs(1));
    assert!(!marker.exists());
    // Same sealed targets and same LS API must work in the trusted positive control.
    let executable = plist_string(&std::fs::read(external.join("Contents/Info.plist")).unwrap(), "CFBundleExecutable");
    for target in [&external, &readable] {
        assert_eq!(launch_services_open(target), 0, "{target:?}");
        let deadline = Instant::now() + Duration::from_secs(60);
        while !marker.exists() && Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(100));
        }
        assert_eq!(std::fs::read(&marker).unwrap_or_default(), b"owned", "{target:?}");
        std::fs::remove_file(&marker).unwrap();
        // Both copies carry one bundle identifier: while the first canary is still running,
        // LaunchServices may hand the second open to it instead of starting the second copy, and
        // the marker never comes back. Wait until the canary that wrote it has exited.
        wait_until_exited(&target.join("Contents/MacOS").join(&executable));
    }
}

/// Waits (at most 60 s) until no process runs `program`; panics past that.
fn wait_until_exited(program: &Path) {
    let deadline = Instant::now() + Duration::from_secs(60);
    loop {
        // pgrep: 0 a process matches, 1 none does, anything else is its own error.
        let found = host_tool(&["/usr/bin/pgrep", "-f", &text(program)]);
        match found.code {
            1 => return,
            0 => assert!(Instant::now() < deadline, "{program:?} still runs after 60 s"),
            code => panic!("pgrep exited {code}: {}", String::from_utf8_lossy(&found.stderr)),
        }
        std::thread::sleep(Duration::from_millis(100));
    }
}

/// Ports `HostExecution.test_generated_code_cannot_rewrite_unlink_or_move_protected_receipt`.
#[test]
fn test_generated_code_cannot_rewrite_unlink_or_move_protected_receipt() {
    let (_temp, root, mut workspace) = project();
    let receipt = root.join(".earendel/app-seals.json");
    std::fs::write(&receipt, "owned protected receipt").unwrap();
    workspace
        .write_file(
            "tests/test_receipt.py",
            "import errno,os,pathlib,unittest\nclass Receipt(unittest.TestCase):\n def test_protected(self):\n  path=pathlib.Path('.earendel/app-seals.json')\n  self.assertEqual(path.read_bytes(),b'owned protected receipt')\n  for operation in (lambda:path.write_bytes(b'changed'),lambda:path.unlink(),\n                    lambda:os.rename('.earendel','build/moved-receipts')):\n   with self.assertRaises(OSError) as caught:operation()\n   self.assertIn(caught.exception.errno,(errno.EPERM,errno.EACCES))\n",
        )
        .unwrap();
    let result = check(&mut workspace, "python_test", "tests", 120.0);
    assert!(result.ok, "{result:?}");
    assert_eq!(std::fs::read(&receipt).unwrap(), b"owned protected receipt");
    assert!(!root.join("build/moved-receipts").exists());
}

/// Ports `HostExecution.test_runtime_source_addition_invalidates_build_and_fresh_request_recovers`.
#[test]
fn test_runtime_source_addition_invalidates_build_and_fresh_request_recovers() {
    let (_temp, root, mut workspace) = project();
    if !rustc_available(&workspace) {
        return;
    }
    workspace.write_file("main.rs", "fn main(){println!(\"recovered build\");}").unwrap();
    make_test_source(&mut workspace, "from pathlib import Path\nPath(\"added.py\").write_text(\"value = 1\\n\")");
    assert!(check(&mut workspace, "rust_build", "", 120.0).ok);
    assert!(workspace.verified_rows().iter().any(|row| row.path == "build/app"));
    let result = check(&mut workspace, "python_test", "", 120.0);
    assert!(!result.ok, "{result:?}");
    assert_eq!(result.reason.as_deref(), Some("sources_changed"), "{result:?}");
    assert_eq!(result.artifacts, Some(Vec::new()), "{result:?}");
    assert_eq!(workspace.read_file("added.py").unwrap(), "value = 1\n");
    assert_eq!(workspace.verified_rows(), Vec::new());
    assert_eq!(refusal(workspace.commands_for("launch_cli", "")), WorkspaceError::UnverifiedArtifact);
    let archived = zip_names(&workspace.export_zip().unwrap());
    assert!(archived.iter().any(|name| name == "main.rs"), "{archived:?}");
    assert!(!archived.iter().any(|name| name.starts_with("build/")), "{archived:?}");
    make_test_source(&mut workspace, "self.assertEqual(2 + 2, 4)");
    assert!(check(&mut workspace, "python_test", "", 120.0).ok);
    assert!(check(&mut workspace, "rust_build", "", 120.0).ok);
    let launch = check(&mut workspace, "launch_cli", "", 120.0);
    assert!(launch.ok, "{launch:?}");
    assert!(launch.stdout.contains("recovered build"), "{launch:?}");
    assert_eq!(names(&root.join(".earendel-tmp")), Vec::<String>::new());
}

/// Ports `HostExecution.test_bundle_identifier_distinguishes_workspace_roots`.
#[test]
fn test_bundle_identifier_distinguishes_workspace_roots() {
    let (temp, _root, workspace) = project();
    if !rustc_available(&workspace) {
        return;
    }
    let mut identifiers = Vec::new();
    for index in 0..2 {
        let mut workspace = open(&temp.0.join(format!("project-{index}")));
        workspace.write_file("main.rs", "fn main(){}").unwrap();
        assert!(check(&mut workspace, "rust_build", "", 120.0).ok);
        workspace.package_app("Progetto").unwrap();
        let info = std::fs::read(workspace.root().join("build/Progetto.app/Contents/Info.plist")).unwrap();
        identifiers.push(plist_string(&info, "CFBundleIdentifier"));
    }
    assert!(identifiers.iter().all(|identifier| !identifier.is_empty()), "{identifiers:?}");
    assert_ne!(identifiers[0], identifiers[1]);
}

/// Ports `HostExecution.test_restricted_native_path_discovers_real_rustc_and_builds`. Python
/// patches `PATH` around the discovery and the workspace's creation; here the whole body runs in
/// a process of its own whose `PATH` is `/usr/bin:/bin`.
#[test]
fn test_restricted_native_path_discovers_real_rustc_and_builds() {
    let launcher = PathBuf::from(earendel_sandbox::workspace::home()).join(".cargo/bin/rustc");
    if !launcher.is_file() {
        return skipped("local Cargo rustc launcher required");
    }
    if !in_own_process("test_restricted_native_path_discovers_real_rustc_and_builds", &[("PATH", "/usr/bin:/bin")]) {
        return;
    }
    assert_eq!(std::env::var("PATH").as_deref(), Ok("/usr/bin:/bin"));
    let discovered = tool("rustc").expect("rustc is discovered without its folder on PATH");
    assert!(Path::new(&discovered).is_file(), "{discovered}");
    assert_ne!(Path::new(&discovered).file_name().unwrap(), "rustup", "{discovered}");
    let temp = Temp::new();
    let mut workspace = open(&temp.0.join("restricted-path"));
    assert_eq!(workspace.prerequisites().tools.rustc, Some(discovered.clone()));
    assert_eq!(workspace.prerequisites().to_json()["tools"]["rustc"], discovered.as_str());
    workspace.write_file("main.rs", "fn main(){println!(\"restricted path build\");}\n").unwrap();
    let result = check(&mut workspace, "rust_build", "", 120.0);
    assert!(result.ok, "{result:?}");
    let result = check(&mut workspace, "launch_cli", "", 120.0);
    assert!(result.ok, "{result:?}");
    assert!(result.stdout.contains("restricted path build"), "{result:?}");
}

/// Ports `HostExecution.test_appkit_foundation_ffi_links_without_crates`.
#[test]
fn test_appkit_foundation_ffi_links_without_crates() {
    let (_temp, _root, mut workspace) = project();
    if !rustc_available(&workspace) {
        return;
    }
    workspace
        .write_file("main.rs", "#[link(name=\"AppKit\",kind=\"framework\")] extern \"C\" {}\n#[link(name=\"Foundation\",kind=\"framework\")] extern \"C\" {}\nfn main() {}\n")
        .unwrap();
    let result = check(&mut workspace, "rust_build", "", 120.0);
    assert!(result.ok, "{result:?}");
}

/// Ports `HostExecution.test_general_canvas_fixture_compiles_and_logic_tests_run_without_gui`.
/// The fixture is still `tests/fixtures/developer-gui/main.rs` of the repository: it has to stay
/// (or move, with this path) when the Python test that used it is deleted.
#[test]
fn test_general_canvas_fixture_compiles_and_logic_tests_run_without_gui() {
    let (_temp, root, mut workspace) = project();
    if !rustc_available(&workspace) || !cfg!(target_arch = "aarch64") {
        return skipped("macOS arm64 rustc required");
    }
    let repository = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../..");
    let read = |relative: &str| std::fs::read_to_string(repository.join(relative)).unwrap_or_else(|error| panic!("{relative}: {error}"));
    workspace.write_file("earendel_macos.rs", &read("scripts/developer-support/earendel_macos.rs")).unwrap();
    workspace.write_file("main.rs", &read("tests/fixtures/developer-gui/main.rs")).unwrap();
    let result = check(&mut workspace, "rust_test", "", 120.0);
    assert!(result.ok, "{result:?}");
    assert!(result.stdout.contains("fixture_state_changes_only_on_space"), "{result:?}");
    let result = check(&mut workspace, "rust_build", "", 120.0);
    assert!(result.ok, "{result:?}");
    let package = workspace.package_app("Canvas Fixture").unwrap();
    assert!(root.join(&package.executable).is_file());
}

/// Ports the node half of `HostExecution.test_cargo_closed_and_node_test_profiles`, with the same
/// files in the project. Its cargo half (`cargo_build` refused for a std-only package) was the
/// Python host's behaviour only: the Rust host builds that package, as
/// `cargo_builds_and_tests_a_std_only_package_and_refuses_one_that_runs_other_code` asserts.
#[test]
fn test_cargo_closed_and_node_test_profiles() {
    let (_temp, _root, mut workspace) = project();
    if workspace.tools.node.is_none() {
        return skipped("node unavailable");
    }
    workspace.write_file("Cargo.toml", "[package]\nname=\"offline_fixture\"\nversion=\"0.1.0\"\nedition=\"2021\"\n").unwrap();
    workspace.write_file("src/main.rs", "fn main(){println!(\"offline\");}\n").unwrap();
    workspace.write_file("main.js", "const sum=(a,b)=>a+b;\n").unwrap();
    let result = check(&mut workspace, "node_check", "", 120.0);
    assert!(result.ok, "{result:?}");
    workspace
        .write_file("logic.test.cjs", "const test=require(\"node:test\");const assert=require(\"node:assert/strict\");test(\"sum\",()=>assert.equal(2+2,4));\n")
        .unwrap();
    let result = check(&mut workspace, "node_test", "", 120.0);
    assert!(result.ok, "{result:?}");
}

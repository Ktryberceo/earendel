//! `tests/test_developer_check_identity.py`, ported: check aliases resolve the actual command
//! inputs without granting admission. Each test keeps its Python name and its Python inputs and
//! expectations, against the Rust `Workspace::check_identity` / `commands_for` / `sources`.
//!
//! Command resolution only, as in Python: no generated code is executed, so nothing here needs
//! `sandbox-exec`. Tools are fixture paths (`/fixture/node`, ...), never what the Mac has
//! installed. `Workspace::new` gives the strict workspace the Python tests describe (a foreign
//! binary, a hard link or a linked folder refuses the whole source tree).
//!
//! `Identity::Raw` is the fallback for any error, so wherever the fixture holds a valid file the
//! admitted identity is asserted first: a broken fixture cannot pass as «raw».

use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicUsize, Ordering};

use earendel_sandbox::runs::Identity;
use earendel_sandbox::workspace::{Error, HostConfig, Workspace};
use earendel_sandbox::WorkspaceError;
use serde_json::{json, Value};

static NEXT: AtomicUsize = AtomicUsize::new(0);

/// `tempfile.TemporaryDirectory(prefix='earendel-check-identity-')`, removed on drop.
struct Temp(PathBuf);

impl Temp {
    fn new() -> Temp {
        let path = std::env::temp_dir().join(format!(
            "earendel-check-identity-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::SeqCst)
        ));
        let _ = std::fs::remove_dir_all(&path);
        std::fs::create_dir_all(&path).unwrap();
        Temp(path.canonicalize().unwrap())
    }
    fn project(&self) -> PathBuf {
        self.0.join("project")
    }
}

impl Drop for Temp {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn python() -> String {
    ["/opt/homebrew/bin/python3", "/usr/bin/python3"].iter().find(|p| Path::new(p).exists()).expect("python3").to_string()
}

/// `setUp`: a workspace in `<temp>/project` with a fixture node and test isolation supported.
fn setup() -> (Temp, Workspace) {
    let temp = Temp::new();
    let mut workspace = Workspace::new(&temp.project(), &HostConfig { python: python(), support_dir: None }).expect("workspace");
    workspace.tools.node = Some("/fixture/node".into());
    workspace.node_isolation_supported = true;
    (temp, workspace)
}

/// `self.workspace._tools.update({'rustc': '/fixture/rustc', 'clang': '/fixture/clang'})` and
/// `self.workspace._sdk = '/fixture/sdk'`.
fn fixture_rust(workspace: &mut Workspace) {
    workspace.tools.rustc = Some("/fixture/rustc".into());
    workspace.tools.clang = Some("/fixture/clang".into());
    workspace.sdk = Some("/fixture/sdk".into());
}

fn node(files: &[&str]) -> Identity {
    Identity::Node("node_test".into(), files.iter().map(|f| (*f).to_owned()).collect())
}

/// `with self.assertRaises(WorkspaceError): self.workspace._commands(profile, path)`; the code.
#[track_caller]
fn refused(workspace: &Workspace, profile: &str, path: &str) -> WorkspaceError {
    match workspace.commands_for(profile, path) {
        Ok(commands) => panic!("commands_for({profile:?}, {path:?}) resolved: {commands:?}"),
        Err(Error::Workspace(error)) => error,
        Err(other) => panic!("commands_for({profile:?}, {path:?}) failed with {other:?}, not a WorkspaceError"),
    }
}

/// Ports `test_single_default_node_file_equals_explicit_exact_command`.
#[test]
fn test_single_default_node_file_equals_explicit_exact_command() {
    let (_temp, mut workspace) = setup();
    workspace.write_file("server.test.mjs", "// source\n").unwrap();
    let default = workspace.check_identity("node_test", "");
    let explicit = workspace.check_identity("node_test", "server.test.mjs");
    assert_eq!(default, node(&["server.test.mjs"]));
    assert_eq!(default, explicit);
    assert_eq!(
        workspace.commands_for("node_test", "").unwrap(),
        workspace.commands_for("node_test", "server.test.mjs").unwrap()
    );
}

/// Ports `test_multi_file_default_is_distinct_from_each_explicit_file`.
#[test]
fn test_multi_file_default_is_distinct_from_each_explicit_file() {
    let (_temp, mut workspace) = setup();
    let paths = ["nested/a.test.cjs", "b.test.js", "c.test.mjs"];
    for path in paths {
        workspace.write_file(path, "// source\n").unwrap();
    }
    workspace.write_file("ignored.js", "// not a default test\n").unwrap();
    let default = workspace.check_identity("node_test", "");
    let mut sorted = paths;
    sorted.sort();
    assert_eq!(sorted, ["b.test.js", "c.test.mjs", "nested/a.test.cjs"]);
    assert_eq!(default, node(&sorted));
    for path in paths {
        let explicit = workspace.check_identity("node_test", path);
        assert_ne!(default, explicit, "{path}");
        // Not vacuous: the explicit member is admitted on its own.
        assert_eq!(explicit, node(&[path]), "{path}");
    }
}

/// Ports `test_nested_single_file_and_explicit_non_default_suffix_follow_commands`.
#[test]
fn test_nested_single_file_and_explicit_non_default_suffix_follow_commands() {
    let (_temp, mut workspace) = setup();
    workspace.write_file("tests/deep/example.test.js", "// source\n").unwrap();
    let default = workspace.check_identity("node_test", "");
    assert_ne!(default, Identity::Raw);
    assert_eq!(default, workspace.check_identity("node_test", "tests/deep/example.test.js"));
    workspace.write_file("manual.js", "// admitted explicit command input\n").unwrap();
    assert_eq!(workspace.check_identity("node_test", "manual.js"), node(&["manual.js"]));
    assert_ne!(workspace.check_identity("node_test", ""), workspace.check_identity("node_test", "manual.js"));
}

/// Ports `test_python_default_alias_is_tests_but_other_directories_are_distinct`.
#[test]
fn test_python_default_alias_is_tests_but_other_directories_are_distinct() {
    let (_temp, mut workspace) = setup();
    workspace.write_file("tests/test_example.py", "# source\n").unwrap();
    workspace.write_file("other/test_example.py", "# source\n").unwrap();
    assert_eq!(workspace.check_identity("python_test", ""), Identity::Python("python_test".into(), "tests".into()));
    assert_eq!(workspace.check_identity("python_test", ""), workspace.check_identity("python_test", "tests"));
    assert_ne!(workspace.check_identity("python_test", ""), workspace.check_identity("python_test", "other"));
    // Not vacuous: `other` is admitted, as its own directory.
    assert_eq!(workspace.check_identity("python_test", "other"), Identity::Python("python_test".into(), "other".into()));
}

/// Ports `test_rust_check_identity_invalid_inputs_and_missing_prerequisites_remain_raw`.
#[test]
fn test_rust_check_identity_invalid_inputs_and_missing_prerequisites_remain_raw() {
    let (_temp, mut workspace) = setup();
    workspace.write_file("main.rs", "fn main() {}\n").unwrap();
    fixture_rust(&mut workspace);
    for profile in ["rust_build", "rust_test"] {
        // The fixture is admitted before anything is taken away.
        assert!(matches!(workspace.check_identity(profile, ""), Identity::Rust(..)), "{profile}");
        for path in ["missing.rs", "../main.rs", "./main.rs", ".env", "a//b.rs"] {
            assert_eq!(workspace.check_identity(profile, path), Identity::Raw, "{profile} {path}");
            refused(&workspace, profile, path);
        }
        // `patch.dict(self.workspace._tools, {'rustc': None})`
        workspace.tools.rustc = None;
        assert_eq!(workspace.check_identity(profile, ""), Identity::Raw, "{profile} without rustc");
        assert_eq!(refused(&workspace, profile, ""), WorkspaceError::MissingRustc);
        assert_eq!(refused(&workspace, profile, "").code(), "missing_rustc");
        workspace.tools.rustc = Some("/fixture/rustc".into());
        // `patch.dict(self.workspace._tools, {'clang': None})`
        workspace.tools.clang = None;
        assert_eq!(workspace.check_identity(profile, ""), Identity::Raw, "{profile} without clang");
        assert_eq!(refused(&workspace, profile, ""), WorkspaceError::MissingMacosSdk);
        assert_eq!(refused(&workspace, profile, "").code(), "missing_macos_sdk");
        workspace.tools.clang = Some("/fixture/clang".into());
        // `patch.object(self.workspace, '_sdk', None)`
        workspace.sdk = None;
        assert_eq!(workspace.check_identity(profile, "main.rs"), Identity::Raw, "{profile} without the SDK");
        assert_eq!(refused(&workspace, profile, "main.rs"), WorkspaceError::MissingMacosSdk);
        assert_eq!(refused(&workspace, profile, "main.rs").code(), "missing_macos_sdk");
        workspace.sdk = Some("/fixture/sdk".into());
    }
}

/// Ports `test_rust_check_identity_rechecks_source_admission_without_caching`.
#[test]
fn test_rust_check_identity_rechecks_source_admission_without_caching() {
    let (temp, mut workspace) = setup();
    workspace.write_file("main.rs", "fn main() {}\n").unwrap();
    fixture_rust(&mut workspace);
    let admitted = workspace.check_identity("rust_build", "");
    assert!(matches!(admitted, Identity::Rust(..)), "{admitted:?}");
    let outside = temp.0.join("outside.rs");
    std::fs::write(&outside, "fn main() {}\n").unwrap();
    let main = temp.project().join("main.rs");
    std::fs::remove_file(&main).unwrap();
    std::os::unix::fs::symlink(&outside, &main).unwrap();
    for profile in ["rust_build", "rust_test"] {
        for path in ["", "main.rs"] {
            assert_eq!(workspace.check_identity(profile, path), Identity::Raw, "{profile} {path:?}");
            refused(&workspace, profile, path);
        }
    }
    std::fs::remove_file(&main).unwrap();
    workspace.write_file("main.rs", "fn main() {}\n").unwrap();
    assert_eq!(workspace.check_identity("rust_build", ""), admitted);
    std::fs::write(temp.project().join("foreign.bin"), b"\xff").unwrap();
    for profile in ["rust_build", "rust_test"] {
        assert_eq!(workspace.check_identity(profile, ""), Identity::Raw, "{profile} with a foreign binary");
    }
    match workspace.sources() {
        Err(Error::Workspace(_)) => {}
        other => panic!("sources() with a foreign binary: {other:?}"),
    }
    assert_eq!(std::fs::read_to_string(&outside).unwrap(), "fn main() {}\n");
}

/// Ports `test_other_profiles_keep_raw_identity_even_when_defaults_exist`.
#[test]
fn test_other_profiles_keep_raw_identity_even_when_defaults_exist() {
    let (_temp, mut workspace) = setup();
    workspace.write_file("main.rs", "// source\n").unwrap();
    for profile in ["cargo_build", "cargo_test", "node_check", "python_check", "launch_gui", "launch_cli", "sqlite_migrate", "unknown"] {
        for path in ["", "main.rs", "../invalid"] {
            assert_eq!(workspace.check_identity(profile, path), Identity::Raw, "{profile} {path:?}");
        }
    }
}

/// Ports `test_missing_files_tools_and_isolation_keep_raw_identity`.
#[test]
fn test_missing_files_tools_and_isolation_keep_raw_identity() {
    let (_temp, mut workspace) = setup();
    for (profile, path) in [("node_test", ""), ("node_test", "absent.js"), ("python_test", ""), ("python_test", "tests")] {
        assert_eq!(workspace.check_identity(profile, path), Identity::Raw, "{profile} {path:?}");
        refused(&workspace, profile, path);
    }
    workspace.write_file("a.test.js", "// source\n").unwrap();
    // With node and isolation the file is admitted: what follows is the tool or isolation missing.
    assert_eq!(workspace.check_identity("node_test", ""), node(&["a.test.js"]));
    for (node, isolation) in [(None, true), (Some("/fixture/node"), false)] {
        workspace.tools.node = node.map(str::to_owned);
        workspace.node_isolation_supported = isolation;
        assert_eq!(workspace.check_identity("node_test", ""), Identity::Raw, "node {node:?}, isolation {isolation}");
        refused(&workspace, "node_test", "");
    }
}

/// Ports `test_invalid_paths_preserve_original_rejection_and_raw_identity`.
#[test]
fn test_invalid_paths_preserve_original_rejection_and_raw_identity() {
    let (_temp, mut workspace) = setup();
    workspace.write_file("a.test.js", "// source\n").unwrap();
    workspace.write_file("tests/test_a.py", "# source\n").unwrap();
    // The fixture is admitted for both profiles: a raw identity below is the path's doing.
    assert_eq!(workspace.check_identity("node_test", "a.test.js"), node(&["a.test.js"]));
    assert_eq!(workspace.check_identity("python_test", "tests"), Identity::Python("python_test".into(), "tests".into()));
    for profile in ["node_test", "python_test"] {
        for path in ["../outside", "./a.test.js", "a//b", "a\\b", "/tmp/a", ".earendel/history/x", ".env", "a:b", "a\0b"] {
            assert_eq!(workspace.check_identity(profile, path), Identity::Raw, "{profile} {path:?}");
            refused(&workspace, profile, path);
        }
    }
}

/// Ports `test_same_name_becomes_directory_then_foreign_symlink_not_cached_alias`.
#[test]
fn test_same_name_becomes_directory_then_foreign_symlink_not_cached_alias() {
    let (temp, mut workspace) = setup();
    workspace.write_file("a.test.js", "// source\n").unwrap();
    let admitted = workspace.check_identity("node_test", "a.test.js");
    assert_eq!(admitted, node(&["a.test.js"]));
    let source = temp.project().join("a.test.js");
    std::fs::remove_file(&source).unwrap();
    std::fs::create_dir(&source).unwrap();
    assert_ne!(workspace.check_identity("node_test", "a.test.js"), admitted);
    assert_eq!(workspace.check_identity("node_test", "a.test.js"), Identity::Raw);
    refused(&workspace, "node_test", "a.test.js");
    std::fs::remove_dir(&source).unwrap();
    let outside = temp.0.join("outside");
    std::fs::write(&outside, "// unchanged\n").unwrap();
    std::os::unix::fs::symlink(&outside, &source).unwrap();
    assert_eq!(workspace.check_identity("node_test", "a.test.js"), Identity::Raw);
    assert_eq!(workspace.check_identity("node_test", ""), Identity::Raw);
    refused(&workspace, "node_test", "a.test.js");
    assert_eq!(std::fs::read_to_string(&outside).unwrap(), "// unchanged\n");
}

/// Ports `test_hardlink_binary_and_parent_symlink_ineligible_sources_keep_raw`.
#[test]
fn test_hardlink_binary_and_parent_symlink_ineligible_sources_keep_raw() {
    let (temp, mut workspace) = setup();
    workspace.write_file("a.test.js", "// source\n").unwrap();
    let admitted = node(&["a.test.js"]);
    assert_eq!(workspace.check_identity("node_test", "a.test.js"), admitted);
    let outside = temp.0.join("outside");
    std::fs::write(&outside, "// unchanged\n").unwrap();
    let root = temp.project();
    std::fs::hard_link(&outside, root.join("other.js")).unwrap();
    assert_eq!(workspace.check_identity("node_test", "a.test.js"), Identity::Raw, "hard-linked sibling");
    std::fs::remove_file(root.join("other.js")).unwrap();
    // Each ineligible sibling alone is the cause: admitted again once it is gone.
    assert_eq!(workspace.check_identity("node_test", ""), admitted);
    std::fs::write(root.join("binary.bin"), b"\xff").unwrap();
    assert_eq!(workspace.check_identity("node_test", ""), Identity::Raw, "foreign binary sibling");
    std::fs::remove_file(root.join("binary.bin")).unwrap();
    assert_eq!(workspace.check_identity("node_test", ""), admitted);
    std::os::unix::fs::symlink(&temp.0, root.join("linked")).unwrap();
    assert_eq!(workspace.check_identity("node_test", ""), Identity::Raw, "folder linked outside");
}

/// The JSON-lines helper of this crate (`src/bin/earendel-sandbox-helper.rs`): the only place in
/// the sandbox crate where `check_identity` receives values that may not be strings.
struct Helper {
    child: std::process::Child,
    stdin: std::process::ChildStdin,
    stdout: BufReader<std::process::ChildStdout>,
    next: u64,
}

impl Helper {
    fn start() -> Helper {
        let mut child = Command::new(env!("CARGO_BIN_EXE_earendel-sandbox-helper"))
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .expect("earendel-sandbox-helper");
        let stdin = child.stdin.take().unwrap();
        let stdout = BufReader::new(child.stdout.take().unwrap());
        Helper { child, stdin, stdout, next: 0 }
    }

    /// One request, its `ok` answer (a failure panics with the helper's error).
    fn ask(&mut self, mut request: Value) -> Value {
        self.next += 1;
        request["id"] = json!(self.next);
        writeln!(self.stdin, "{request}").unwrap();
        self.stdin.flush().unwrap();
        loop {
            let mut line = String::new();
            assert!(self.stdout.read_line(&mut line).unwrap() > 0, "the helper closed its output");
            let answer: Value = serde_json::from_str(&line).unwrap();
            if answer["id"] == json!(self.next) {
                assert!(answer.get("error").is_none(), "{request} -> {answer}");
                return answer["ok"].clone();
            }
        }
    }
}

impl Drop for Helper {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

/// Ports `test_invalid_argument_types_return_raw_without_resolving_or_executing`.
///
/// The Rust method takes `&str`, so a non-string cannot reach it: the Python check lives at the
/// JSON boundary. From this crate that boundary is the helper binary (the job crate's
/// `RustWs::check_identity` makes the same match and is not reachable from here). Python patched
/// `_commands` to fail if called; here the workspace holds a `tests/` folder and a test file, so
/// a call that did resolve would answer the admitted identity (the two controls), not the raw one.
#[test]
fn test_invalid_argument_types_return_raw_without_resolving_or_executing() {
    let temp = Temp::new();
    let root = temp.project();
    let mut helper = Helper::start();
    let handle = helper.ask(json!({"op": "new", "root": root.to_string_lossy(), "python": python(), "support_dir": null}));
    let mut call = |method: &str, args: Value| helper.ask(json!({"op": "call", "handle": handle, "method": method, "args": args}));
    call("write_file", json!({"relative_path": "tests/test_a.py", "text": "# source\n"}));
    assert!(root.join("tests/test_a.py").is_file(), "the helper did not write the fixture");
    // Controls: with strings, the same workspace resolves (so «raw» below is the type's doing).
    assert_eq!(
        call("check_identity", json!({"profile": "python_test", "path": ""})),
        json!({"$tuple": ["python_test", "tests"]})
    );
    assert_eq!(
        call("check_identity", json!({"profile": "python_test", "path": "tests"})),
        json!({"$tuple": ["python_test", "tests"]})
    );
    for (profile, path) in [
        (Value::Null, json!("")),
        (json!([]), json!("")),
        (json!("node_test"), Value::Null),
        (json!("python_test"), json!([])),
    ] {
        assert_eq!(
            call("check_identity", json!({"profile": profile, "path": path})),
            json!({"$tuple": [profile, path]}),
            "{profile} {path}"
        );
    }
}

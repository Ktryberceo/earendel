//! Recipe steps run for real in the workspace sandbox (no network, writes only build/), on copies
//! of the fixture projects. A step whose tool is not installed here is skipped with a note.

use earendel_sandbox::recipe;
use earendel_sandbox::runs::Report;
use earendel_sandbox::workspace::{HostConfig, Workspace};
use serde_json::json;
use std::path::{Path, PathBuf};

struct Temp(PathBuf);

impl Drop for Temp {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn copy(from: &Path, to: &Path) {
    std::fs::create_dir_all(to).unwrap();
    for entry in std::fs::read_dir(from).unwrap() {
        let path = entry.unwrap().path();
        let target = to.join(path.file_name().unwrap());
        if path.is_dir() {
            copy(&path, &target);
        } else {
            std::fs::copy(&path, &target).unwrap();
        }
    }
}

fn project(name: &str) -> (Temp, Workspace) {
    // The clock alone is not unique: macOS time moves in microseconds and three tests copy
    // `python-unittest` at the same moment; a shared folder was then removed under another test
    // (`Workspace(FileNotFound)` under the parallel workspace run). Process id and a counter make
    // every copy its own.
    static NEXT: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
    let id: String = format!(
        "{:x}-{}-{}",
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos(),
        std::process::id(),
        NEXT.fetch_add(1, std::sync::atomic::Ordering::SeqCst)
    );
    let root = std::env::temp_dir().join(format!("earendel-recipe-{name}-{id}"));
    copy(
        &Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("tests/fixtures/recipes")
            .join(name),
        &root,
    );
    let root = root.canonicalize().unwrap();
    let python = ["/opt/homebrew/bin/python3", "/usr/bin/python3"]
        .iter()
        .find(|p| Path::new(p).exists())
        .expect("python3")
        .to_string();
    let workspace = Workspace::new(
        &root,
        &HostConfig {
            python,
            support_dir: None,
        },
    )
    .expect("workspace");
    (Temp(root), workspace)
}

fn output(report: &Report) -> String {
    format!("{}{}", report.stdout, report.stderr)
}

fn has(workspace: &Workspace, tool: &str) -> bool {
    let found = workspace.recipe_program(tool).is_some();
    if !found {
        eprintln!("SKIPPED: {tool} is not installed");
    }
    found
}

#[test]
fn import_writes_both_files_and_python_steps_run_in_the_sandbox() {
    let (temp, mut workspace) = project("python-unittest");
    let recipe = workspace.write_recipe().unwrap();
    assert_eq!(recipe["commands"]["test"]["available"], true, "{recipe}");
    assert!(temp.0.join(recipe::FILE).is_file());
    let doc = std::fs::read_to_string(temp.0.join(recipe::DOC)).unwrap();
    assert!(
        doc.contains("python3 -m unittest discover -s tests"),
        "{doc}"
    );
    assert_eq!(workspace.read_recipe().unwrap().unwrap(), recipe);
    // The recipe is host-owned: never a project source the model could rewrite.
    assert!(workspace
        .list_files()
        .unwrap()
        .iter()
        .all(|row| !row.path.starts_with(".earendel")));

    let before = workspace.list_files().unwrap();
    let test = workspace.run_recipe("test", None, 60.0).unwrap();
    assert!(test.ok, "{test:?}");
    assert!(output(&test).contains("OK"), "{test:?}");
    let run = workspace.run_recipe("run", None, 60.0).unwrap();
    assert!(run.ok && run.stdout.contains("hello"), "{run:?}");
    let build = workspace.run_recipe("build", None, 60.0).unwrap();
    assert!(build.ok, "{build:?}");
    assert_eq!(
        workspace.list_files().unwrap(),
        before,
        "a recipe run must not change sources"
    );
}

#[test]
fn cargo_builds_and_tests_offline_inside_the_sandbox() {
    let (_temp, mut workspace) = project("rust-cli");
    if !has(&workspace, "cargo") {
        return;
    }
    workspace.write_recipe().unwrap();
    let test = workspace.run_recipe("test", None, 300.0).unwrap();
    assert!(test.ok, "{}", output(&test));
    let run = workspace.run_recipe("run", None, 300.0).unwrap();
    assert!(run.ok && run.stdout.contains("ok"), "{}", output(&run));
}

#[test]
fn go_tests_run_offline_inside_the_sandbox() {
    let (_temp, mut workspace) = project("go-missing");
    if !has(&workspace, "go") {
        return;
    }
    workspace.write_recipe().unwrap();
    let test = workspace.run_recipe("test", None, 300.0).unwrap();
    assert!(test.ok, "{}", output(&test));
}

#[test]
fn a_missing_tool_is_reported_by_name_without_running_anything() {
    let (_temp, mut workspace) = project("python-unittest");
    workspace.write_recipe().unwrap();
    let edited = workspace
        .edit_recipe(&json!({"test": "nosuchtool-earendel test"}))
        .unwrap()
        .unwrap();
    assert_eq!(
        edited["missing"],
        json!([{"tool": "nosuchtool-earendel", "steps": ["test"]}])
    );
    let report = workspace.run_recipe("test", None, 30.0).unwrap();
    assert!(!report.ok);
    assert_eq!(report.reason.as_deref(), Some("recipe_tool_missing"));
    assert!(report.stderr.contains("nosuchtool-earendel"), "{report:?}");
    assert_eq!(report.exit_code, None, "nothing ran");
    let doc = std::fs::read_to_string(_temp.0.join(recipe::DOC)).unwrap();
    assert!(doc.contains("modificati dalla persona"), "{doc}");
}

#[test]
fn recipe_tools_never_reach_the_models_shell() {
    let (_temp, mut workspace) = project("rust-cli");
    if !has(&workspace, "cargo") {
        return;
    }
    workspace.write_recipe().unwrap();
    let report = workspace
        .run_shell(
            Some("cargo --version"),
            None,
            30.0,
            &earendel_sandbox::runs::Input::None,
        )
        .unwrap();
    assert!(!report.ok);
    assert_eq!(
        report.reason.as_deref(),
        Some("command_not_allowed"),
        "{report:?}"
    );
}

#[test]
fn steps_without_a_recipe_or_a_command_are_refused() {
    let (_temp, mut workspace) = project("python-unittest");
    assert_eq!(
        workspace
            .run_recipe("test", None, 30.0)
            .unwrap()
            .reason
            .as_deref(),
        Some("recipe_missing")
    );
    workspace.write_recipe().unwrap();
    workspace.edit_recipe(&json!({"run": ""})).unwrap().unwrap();
    assert_eq!(
        workspace
            .run_recipe("run", None, 30.0)
            .unwrap()
            .reason
            .as_deref(),
        Some("recipe_step_missing")
    );
}

#[test]
fn exec_roots_never_open_the_home_folder_or_cargo_home() {
    let home = earendel_sandbox::workspace::home();
    let roots = recipe::exec_roots(&[
        format!("{home}/.cargo/bin/some-tool"),
        format!("{home}/bin/x/y"),
        format!("{home}/.rustup/toolchains/stable-aarch64-apple-darwin/bin/cargo"),
        "/opt/homebrew/bin/x".to_string(),
        "/opt/homebrew/Cellar/go/1.23.2/libexec/bin/go".to_string(),
    ]);
    // HOME and its tool folders may be links (check.sh links them): the toolchain comes back resolved.
    let toolchain = earendel_sandbox::sweep::py_realpath(&format!(
        "{home}/.rustup/toolchains/stable-aarch64-apple-darwin"
    ));
    assert_eq!(
        roots,
        [
            toolchain,
            "/opt/homebrew/Cellar/go/1.23.2/libexec".to_string()
        ]
    );
}

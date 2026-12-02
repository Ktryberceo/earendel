//! Contract checks for the same project viewed by recipe discovery and run_check.
use earendel_sandbox::exec::uuid4_hex;
use earendel_sandbox::terminal::Terminal;
use earendel_sandbox::workspace::{HostConfig, Workspace};
use std::fs;
use std::path::PathBuf;
use std::process::Command;

struct Project(PathBuf);

impl Project {
    fn open(files: &[(&str, &str)]) -> (Self, Workspace) {
        let project =
            Self(std::env::temp_dir().join(format!("earendel-check-scope-{}", uuid4_hex())));
        let mut ws = Workspace::new(
            &project.0,
            &HostConfig {
                python: "/usr/bin/python3".into(),
                support_dir: None,
            },
        )
        .unwrap();
        ws.set_terminal(Terminal::Open);
        for (path, body) in files {
            ws.write_file(path, body).unwrap();
        }
        (project, ws)
    }
}

impl Drop for Project {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

const ROOT_SUITE: &str = "import unittest\nclass Root(unittest.TestCase):\n def test_root(self): self.assertEqual(4, 2+2)\n";

#[test]
fn nested_node_project_runs_its_declared_test_script() {
    let (project, mut ws) = Project::open(&[
        (
            "ui/package.json",
            r#"{"scripts":{"test":"node verify.cjs"}}"#,
        ),
        (
            "ui/verify.cjs",
            "console.log('NESTED_SCRIPT_RAN'); process.exitCode = 17;",
        ),
        (
            "ui/smoke.test.cjs",
            "require('node:test')('smoke', () => {});",
        ),
    ]);
    let control = Command::new("npm")
        .arg("test")
        .current_dir(project.0.join("ui"))
        .output()
        .unwrap();
    assert_eq!(control.status.code(), Some(17));
    assert!(String::from_utf8_lossy(&control.stdout).contains("NESTED_SCRIPT_RAN"));
    let recipe = ws.write_recipe().unwrap();
    assert_eq!(recipe["commands"]["test"]["source"], "ui/package.json");
    let mut legacy = recipe.clone();
    legacy["commands"].as_object_mut().unwrap().remove("test");
    legacy["ecosystems"] = serde_json::json!([]);
    fs::write(
        project.0.join(earendel_sandbox::recipe::FILE),
        legacy.to_string(),
    )
    .unwrap();
    assert_eq!(
        ws.read_recipe().unwrap().unwrap()["commands"]["test"],
        recipe["commands"]["test"]
    );
    let from_recipe = ws.run_recipe("test", None, 15.0).unwrap();
    assert!(
        from_recipe.stdout.contains("NESTED_SCRIPT_RAN") && from_recipe.exit_code == Some(17),
        "nested recipe step: {from_recipe:?}"
    );
    let profile = ws.run("node_test", "", None, 12.0).unwrap();
    assert!(
        profile.stdout.contains("NESTED_SCRIPT_RAN") && profile.exit_code == Some(17),
        "default node_test did not run the sole package's test command: {profile:?}"
    );
}

#[test]
fn polyglot_recipe_runs_the_documented_project_wide_test_target() {
    let (project, mut ws) = Project::open(&[
        ("pyproject.toml", "[project]\nname='fixture'\nversion='1.0'\n"),
        ("README.md", "Run the full test suite:\n\n```sh\nmake test\n```\n"),
        ("Makefile", "build:\n\t@echo BUILD_ONLY\ntest:\n\tnpm test\n\tpython3 -m unittest discover -s tests\n"),
        ("tests/test_service.py", "import unittest\nclass Service(unittest.TestCase):\n def test_service(self): self.fail('SERVICE_SUITE_RAN')\n"),
        ("package.json", r#"{"scripts":{"test":"node --test smoke.test.cjs"}}"#),
        ("smoke.test.cjs", "require('node:test')('smoke', () => {});"),
    ]);
    let control = Command::new("make")
        .arg("test")
        .current_dir(&project.0)
        .output()
        .unwrap();
    assert!(!control.status.success());
    assert!(String::from_utf8_lossy(&control.stderr).contains("SERVICE_SUITE_RAN"));
    let recipe = ws.write_recipe().unwrap();
    assert!(recipe["documented"]
        .as_array()
        .unwrap()
        .iter()
        .any(|line| line == "make test"));
    let build = ws.run_recipe("build", None, 15.0).unwrap();
    assert!(build.ok && build.stdout.contains("BUILD_ONLY"), "{build:?}");
    let line = recipe["commands"]["test"]["line"]
        .as_str()
        .expect("detected test command");
    // A copy imported on the RC stored this competing component step.
    let mut legacy = recipe.clone();
    legacy["commands"]["test"] = serde_json::json!({"line":"npm test","source":"package.json","available":true,"tool":"npm"});
    let file = project.0.join(earendel_sandbox::recipe::FILE);
    for marker in [None, Some(true)] {
        let mut personal = legacy.clone();
        match marker {
            Some(value) => {
                personal["edited"] = value.into();
            }
            None => {
                personal.as_object_mut().unwrap().remove("edited");
            }
        }
        fs::write(&file, personal.to_string()).unwrap();
        assert_eq!(ws.read_recipe().unwrap().unwrap(), personal);
    }
    fs::write(&file, legacy.to_string()).unwrap();
    assert_eq!(
        ws.read_recipe().unwrap().unwrap()["commands"]["test"]["line"],
        line
    );
    let actual = ws.run_recipe("test", None, 15.0).unwrap();
    let log = format!("{}{}", actual.stdout, actual.stderr);
    assert!(
        actual.exit_code.is_some(),
        "recipe failed to launch: {actual:?}"
    );
    assert!(
        log.contains("smoke")
            && log.contains("tests 1")
            && log.contains("SERVICE_SUITE_RAN")
            && !actual.ok,
        "finish's only recipe test step returned {:?} for {line:?}: {log}",
        actual.exit_code
    );

    // Another documented target, plus an unrelated build/run preference: only
    // tests get the tie-break. An old npm-based recipe resolves the same way.
    ws.write_file(
        "README.md",
        "```sh\nmake check-all\nmake build\nmake run\n```",
    )
    .unwrap();
    ws.write_file("Makefile", "build:\n\t@echo make\ntest:\n\t@echo unit\ncheck-all:\n\t@echo integrated\nrun:\n\t@echo run\n").unwrap();
    ws.write_file(
        "package.json",
        r#"{"scripts":{"test":"node --test","build":"echo build","start":"echo run"}}"#,
    )
    .unwrap();
    let selected = ws.write_recipe().unwrap();
    assert_eq!(selected["commands"]["test"]["line"], "make check-all");
    assert_eq!(selected["commands"]["build"]["line"], "npm run build");
    assert_eq!(selected["commands"]["run"]["line"], "npm start");
    legacy["documented"] = selected["documented"].clone();
    fs::write(file, legacy.to_string()).unwrap();
    assert_eq!(
        ws.read_recipe().unwrap().unwrap()["commands"]["test"]["line"],
        "make check-all"
    );
}

#[test]
fn legacy_root_node_script_and_python_tests_directory_keep_their_scope() {
    let (_project, mut ws) = Project::open(&[
        ("package.json", r#"{"scripts":{"test":"node verify.cjs"}}"#),
        (
            "verify.cjs",
            "console.log('ROOT_SCRIPT_RAN'); process.exitCode = 17;",
        ),
        ("tests/test_root.py", ROOT_SUITE),
    ]);
    let node = ws.run("node_test", "", None, 12.0).unwrap();
    assert_eq!(node.exit_code, Some(17), "{node:?}");
    assert!(node.stdout.contains("ROOT_SCRIPT_RAN"));
    let python = ws.run("python_test", "", None, 12.0).unwrap();
    assert_eq!(python.exit_code, Some(0), "{python:?}");
    assert!(python.ok);
}

#[test]
fn one_nested_script_under_a_placeholder_keeps_its_working_directory() {
    let (project, mut ws) = Project::open(&[
        (
            "package.json",
            r#"{"scripts":{"test":"echo no test specified"}}"#,
        ),
        (
            "ui & tools/package.json",
            r#"{"scripts":{"test":"node verify.cjs"}}"#,
        ),
        (
            "ui & tools/verify.cjs",
            "console.log(require('node:fs').readFileSync('message.txt','utf8'));",
        ),
        ("ui & tools/message.txt", "SCOPED_MESSAGE"),
        (
            "vendor/example/package.json",
            r#"{"scripts":{"test":"exit 16"}}"#,
        ),
    ]);
    let modules = project.0.join("ui & tools/node_modules/other");
    fs::create_dir_all(&modules).unwrap();
    fs::write(
        modules.join("package.json"),
        r#"{"scripts":{"test":"exit 18"}}"#,
    )
    .unwrap();

    let recipe = ws.write_recipe().unwrap();
    assert_eq!(
        recipe["commands"]["test"]["source"],
        "ui & tools/package.json"
    );
    for report in [
        ws.run_recipe("test", None, 15.0).unwrap(),
        ws.run("node_test", "", None, 15.0).unwrap(),
    ] {
        assert!(
            report.ok && report.stdout.contains("SCOPED_MESSAGE"),
            "{report:?}"
        );
    }
}

#[test]
fn several_packages_require_a_scope_and_keep_explicit_file_filters() {
    let (_project, mut ws) = Project::open(&[
        ("a/package.json", r#"{"scripts":{"test":"exit 11"}}"#),
        ("b/package.json", r#"{"scripts":{"test":"exit 12"}}"#),
        (
            "a/smoke.test.cjs",
            "require('node:test')('A_ONLY', () => {});",
        ),
    ]);
    let ambiguous = ws.run("node_test", "", None, 15.0).unwrap();
    assert_eq!(
        ambiguous.reason.as_deref(),
        Some("ambiguous_node_test_scope"),
        "{ambiguous:?}"
    );
    assert!(ambiguous.exit_code.is_none());
    let specific = ws.run("node_test", "a/smoke.test.cjs", None, 15.0).unwrap();
    assert!(
        specific.ok && specific.stdout.contains("A_ONLY"),
        "{specific:?}"
    );

    ws.write_file(
        "package.json",
        r#"{"scripts":{"test":"node -e \"console.log('ROOT_OWNS_TEST')\" "}}"#,
    )
    .unwrap();
    let root = ws.run("node_test", "", None, 15.0).unwrap();
    assert!(
        root.ok && root.stdout.contains("ROOT_OWNS_TEST"),
        "{root:?}"
    );
    ws.set_terminal(Terminal::Strict);
    let (commands, _) = ws.commands_for("node_test", "").unwrap();
    assert_eq!(commands[0][1], "--test");
}

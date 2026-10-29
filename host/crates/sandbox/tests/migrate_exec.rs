//! S4: a migration stage runs the host's `earendel-migrate` binary, which lives beside the host
//! (`Earendel.app/Contents/Resources/`), outside every subpath the profile allows. The stage
//! profile allows exec and read of exactly that file (`policy::migration_policy_with_runner`).
//! Each test runs the real `/usr/bin/sandbox-exec` with the profile the workspace writes; the
//! "runner" is a copy of `/bin/echo`, so a successful exec prints its argument.
use std::path::{Path, PathBuf};

use earendel_sandbox::exec::{uuid4_hex, Outcome, Request, Sandbox, Sweep};
use earendel_sandbox::fsops::Root;
use earendel_sandbox::policy::{self, Host, Tools};

const SANDBOX_EXEC: &str = "/usr/bin/sandbox-exec";

fn resolved(path: &str) -> Option<String> {
    std::fs::canonicalize(path)
        .ok()
        .map(|p| p.to_string_lossy().into_owned())
}

struct Fixture {
    temp: PathBuf,
    sandbox: Sandbox,
    /// `<bundle>/Resources`: the folder of the host binary and its runner.
    resources: PathBuf,
}

impl Fixture {
    fn new() -> Fixture {
        let temp =
            std::env::temp_dir().join(format!("earendel-migrate-exec-{}", &uuid4_hex()[..12]));
        std::fs::create_dir(&temp).unwrap();
        let temp = temp.canonicalize().unwrap();
        let root = Root::create(&temp.join("project")).unwrap();
        for directory in [
            ".earendel",
            ".earendel/data",
            ".earendel-tmp",
            ".earendel-tmp/data-stages",
            "build",
        ] {
            root.mkdir(directory).unwrap();
        }
        let tools = Tools {
            python: resolved("/opt/homebrew/bin/python3")
                .or_else(|| resolved("/usr/bin/python3"))
                .expect("python3"),
            sandbox_exec: Some(SANDBOX_EXEC.into()),
            ..Tools::default()
        };
        let host = Host {
            root: root.path().to_string_lossy().into_owned(),
            tools,
            lease_ports: vec![],
        };
        let resources = temp.join("Earendel.app/Contents/Resources");
        std::fs::create_dir_all(&resources).unwrap();
        Fixture {
            temp,
            sandbox: Sandbox {
                root,
                host,
                sdk: None,
                arm64: cfg!(target_arch = "aarch64"),
            },
            resources,
        }
    }

    /// A runner binary at `path` (a copy of `/bin/echo`).
    fn binary(&self, path: &Path) -> PathBuf {
        std::fs::copy("/bin/echo", path).unwrap();
        path.to_path_buf()
    }

    /// A fresh stage directory (each run creates its private `home`/`tmp` there exclusively).
    fn stage(&self) -> PathBuf {
        let stage = self
            .sandbox
            .root
            .path()
            .join(".earendel-tmp/data-stages")
            .join(uuid4_hex());
        std::fs::create_dir(&stage).unwrap();
        std::fs::write(stage.join("migration.sql"), "select 1;").unwrap();
        stage
    }

    /// The stage profile the workspace writes for `stage`, with `runner` as the store's runner.
    fn policy(&self, stage: &Path, runner: Option<&Path>) -> String {
        let text = |p: &Path| p.to_string_lossy().into_owned();
        let runner = runner.map(text);
        policy::migration_policy_with_runner(
            &self.sandbox.host,
            &text(stage),
            &text(&stage.join("migration.sql")),
            runner.as_deref(),
        )
        .unwrap()
    }

    /// Run `program marker` in a fresh stage whose profile names `runner`.
    fn run(&self, program: &Path, runner: Option<&Path>) -> Outcome {
        let stage = self.stage();
        let argv = vec![program.to_string_lossy().into_owned(), "runner-ran".into()];
        let mut request = Request::new(argv, self.policy(&stage, runner), &stage, 30.0);
        request.sweep = Sweep::No;
        self.sandbox.execute(request).unwrap()
    }
}

impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.temp);
    }
}

fn ran(outcome: &Outcome) -> bool {
    outcome.ok && outcome.stdout.trim() == "runner-ran"
}

/// `sandbox-exec` started inside the profile and the exec of the program was refused (EPERM),
/// not some other failure.
fn denied(outcome: &Outcome) -> bool {
    !outcome.ok
        && outcome.reason.is_none()
        && !outcome.stdout.contains("runner-ran")
        && outcome.stderr.contains("Operation not permitted")
}

/// The exact runner runs; without the allowance the same file is refused (the measured S4
/// EPERM), so the allowance is what grants it.
#[test]
fn the_exact_runner_runs_only_with_its_allowance() {
    let f = Fixture::new();
    let runner = f.binary(&f.resources.join("earendel-migrate"));
    let allowed = f.run(&runner, Some(&runner));
    assert!(ran(&allowed), "{allowed:?}");
    let plain = f.run(&runner, None);
    assert!(denied(&plain), "{plain:?}");
}

/// A sibling binary, a renamed runner and a hard link to it elsewhere are all still denied:
/// the allowance names one path, nothing beside or behind it.
#[test]
fn a_sibling_renamed_or_linked_binary_is_still_denied() {
    let f = Fixture::new();
    let runner = f.resources.join("earendel-migrate");
    f.binary(&runner);

    let sibling = f.binary(&f.resources.join("earendel-migrate2"));
    let outcome = f.run(&sibling, Some(&runner));
    assert!(denied(&outcome), "sibling {outcome:?}");
    let other = f.binary(&f.resources.join("earendel-host"));
    let outcome = f.run(&other, Some(&runner));
    assert!(denied(&outcome), "host binary {outcome:?}");

    let linked = f.resources.join("linked-runner");
    std::fs::hard_link(&runner, &linked).unwrap();
    let outcome = f.run(&linked, Some(&runner));
    assert!(denied(&outcome), "hard link {outcome:?}");

    let renamed = f.resources.join("renamed-runner");
    std::fs::rename(&runner, &renamed).unwrap();
    let outcome = f.run(&renamed, Some(&runner));
    assert!(denied(&outcome), "renamed {outcome:?}");
}

/// The profile text: exactly two lines more than Python's migration policy, both literals of the
/// runner; a runner inside the workspace (which a program could replace) gets none.
#[test]
fn the_allowance_is_two_literal_lines_and_never_inside_the_workspace() {
    let f = Fixture::new();
    let runner = f.resources.join("earendel-migrate");
    let stage = f.stage();
    let base = f.policy(&stage, None);
    let with = f.policy(&stage, Some(&runner));
    let quoted = policy::quote(&runner.to_string_lossy());
    assert_eq!(
        with,
        format!("{base}\n(allow process-exec (literal {quoted}))\n(allow file-read* (literal {quoted}))")
    );
    for inside in [
        f.sandbox.root.path().join("build/earendel-migrate"),
        f.sandbox.root.path().to_path_buf(),
        PathBuf::from("earendel-migrate"),
    ] {
        assert_eq!(
            f.policy(&stage, Some(&inside)),
            base,
            "{}",
            inside.display()
        );
    }
}

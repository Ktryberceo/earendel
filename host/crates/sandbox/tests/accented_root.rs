//! A project or home folder whose name is not plain ASCII (an accent, another script, an emoji)
//! works under the real `/usr/bin/sandbox-exec` exactly like an ASCII one: the policy names the
//! folder as it is on disk, so the workspace's allows match (sources and `build/` are written) and
//! its denials still bite (`.earendel` is not written, the copied data is not read).

use std::path::PathBuf;

use earendel_sandbox::exec::{uuid4_hex, Request, Sandbox, Sweep};
use earendel_sandbox::fsops::Root;
use earendel_sandbox::policy::{Host, Options, Tools};

const SANDBOX_EXEC: &str = "/usr/bin/sandbox-exec";

fn python() -> String {
    ["/opt/homebrew/bin/python3", "/usr/bin/python3"]
        .iter()
        .find_map(|p| std::fs::canonicalize(p).ok())
        .map(|p| p.to_string_lossy().into_owned())
        .expect("python3")
}

const STEPS: &str = "import os,errno\n\
def step(name, f):\n    try:\n        f()\n        print(name, 'OK', flush=True)\n    \
except OSError as e:\n        print(name, 'ERR', errno.errorcode.get(e.errno, e.errno), flush=True)\n\
step('write source', lambda: open('main.py','w').write('x'))\n\
step('write build', lambda: open('build/out.txt','w').write('x'))\n\
step('write earendel', lambda: open('.earendel/planted','w').write('x'))\n\
step('read data', lambda: open('.earendel/data/copy.sqlite').read())\n";

#[test]
fn a_project_folder_with_accents_or_other_scripts_is_confined_like_any_other() {
    // (name stored on disk, name the host is handed): the same folder written composed (è, NFC) or
    // decomposed (e + U+0301, NFD); APFS keeps the spelling it was made with and finds either.
    for (stored, given) in [
        ("progetto-è", "progetto-è"),
        ("プロジェクト-日本", "プロジェクト-日本"),
        ("project 😀", "project 😀"),
        ("caffe\u{301}", "caff\u{e9}"),
        ("caff\u{e9}", "caffe\u{301}"),
    ] {
        let temp = std::env::temp_dir().join(format!("earendel-accent-{}", &uuid4_hex()[..12]));
        std::fs::create_dir(&temp).unwrap();
        let temp = temp.canonicalize().unwrap();
        std::fs::create_dir(temp.join(stored)).unwrap();
        let name = given;
        let root = Root::create(&temp.join(given)).unwrap();
        for directory in [".earendel", ".earendel/data", ".earendel-tmp", "build"] {
            root.mkdir(directory).unwrap();
        }
        std::fs::write(root.path().join(".earendel/data/copy.sqlite"), "PERSON'S DATA").unwrap();
        let host = Host {
            root: root.path().to_string_lossy().into_owned(),
            tools: Tools { python: python(), sandbox_exec: Some(SANDBOX_EXEC.into()), ..Tools::default() },
            lease_ports: vec![],
        };
        let sandbox = Sandbox { root, host, sdk: None, arm64: cfg!(target_arch = "aarch64") };
        let private: PathBuf = sandbox.root.path().join(".earendel-tmp").join(uuid4_hex());
        std::fs::create_dir(&private).unwrap();
        let text = sandbox.policy(&private, &Options::default()).unwrap();
        assert!(text.contains(stored) || text.contains(name), "the policy names the folder: {name}");
        let argv = vec![sandbox.host.tools.python.clone(), "-I".into(), "-B".into(), "-c".into(), STEPS.into()];
        let mut request = Request::new(argv, text, private, 60.0);
        request.sweep = Sweep::No;
        let outcome = sandbox.execute(request).unwrap();
        let out: Vec<&str> = outcome.stdout.lines().collect();
        assert_eq!(
            out,
            ["write source OK", "write build OK", "write earendel ERR EPERM", "read data ERR EPERM"],
            "{name}: {outcome:?}"
        );
        assert!(!sandbox.root.path().join(".earendel/planted").exists());
        let _ = std::fs::remove_dir_all(&temp);
    }
}

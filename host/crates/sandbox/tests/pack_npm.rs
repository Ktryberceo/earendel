//! A Node project's `npm test` recipe on a Mac whose Node is the toolchain pack's (the engine
//! downloads it when the Mac has none, engine/src/mirror.rs): npm is the one beside that node, as
//! run_shell and the terminals already take it (`offline::npm_scripts`), not a search of Homebrew's
//! folders that finds nothing on such a Mac, or another Node's npm on one that has it.
//! One test in its own binary: it sets `EARENDEL_TOOLCHAINS` for the whole process.

use earendel_sandbox::workspace::{HostConfig, Workspace};
use std::os::unix::fs::PermissionsExt;
use std::path::Path;

fn write(path: &Path, text: &str, mode: u32) {
    std::fs::create_dir_all(path.parent().unwrap()).unwrap();
    std::fs::write(path, text).unwrap();
    std::fs::set_permissions(path, std::fs::Permissions::from_mode(mode)).unwrap();
}

#[test]
fn the_recipe_npm_is_the_one_beside_the_packs_node() {
    let temp = std::env::temp_dir().join(format!("earendel-pack-npm-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&temp);
    let pack = temp.join("toolchains");
    let node = "#!/bin/sh\necho v24.19.0\n";
    write(&pack.join("node/bin/node"), node, 0o755);
    for script in ["npm-cli.js", "npx-cli.js"] {
        write(&pack.join("node/lib/node_modules/npm/bin").join(script), "#!/usr/bin/env node\n", 0o755);
    }
    std::fs::write(pack.join("manifest.json"), format!(r#"{{"schema": 1, "tools": {{"node": {{"path": "node/bin/node", "bytes": {}}}}}}}"#, node.len())).unwrap();
    std::env::set_var("EARENDEL_TOOLCHAINS", &pack);
    let project = temp.join("project");
    write(&project.join("package.json"), r#"{"name": "t", "version": "1.0.0", "scripts": {"test": "node --test"}}"#, 0o644);
    let project = std::fs::canonicalize(&project).unwrap();
    let python = ["/opt/homebrew/bin/python3", "/usr/bin/python3"].into_iter().find(|p| Path::new(p).exists()).unwrap().to_string();
    let workspace = Workspace::new(&project, &HostConfig { python, support_dir: None }).unwrap();
    let real = |p: &Path| std::fs::canonicalize(p).unwrap().to_string_lossy().into_owned();
    assert_eq!(workspace.recipe_program("node"), Some(real(&pack.join("node/bin/node"))), "the job's node is the pack's");
    assert_eq!(workspace.recipe_program("npm"), Some(real(&pack.join("node/lib/node_modules/npm/bin/npm-cli.js"))));
    assert_eq!(workspace.recipe_program("npx"), Some(real(&pack.join("node/lib/node_modules/npm/bin/npx-cli.js"))));
    let _ = std::fs::remove_dir_all(&temp);
}

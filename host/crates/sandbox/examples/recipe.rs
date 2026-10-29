//! Detect a folder's recipe and run its steps in the workspace sandbox, without the app or a model:
//! `cargo run -p earendel-sandbox --example recipe -- <folder> [build|test|run ...]`.
//! The folder gets `.earendel/` and `build/` like an imported copy: point it at a copy.

use earendel_sandbox::workspace::{HostConfig, Workspace};
use std::path::Path;

fn main() {
    let mut args = std::env::args().skip(1);
    let Some(folder) = args.next() else {
        eprintln!("usage: recipe <folder> [build|test|run ...]");
        std::process::exit(2);
    };
    let python = ["/opt/homebrew/bin/python3", "/usr/bin/python3"]
        .into_iter()
        .find(|p| Path::new(p).exists())
        .unwrap_or("/usr/bin/python3");
    let root = Path::new(&folder).canonicalize().expect("folder");
    let mut workspace = Workspace::new(
        &root,
        &HostConfig {
            python: python.into(),
            support_dir: None,
        },
    )
    .expect("workspace");
    let recipe = workspace.write_recipe().expect("recipe");
    println!("{}", earendel_sandbox::recipe::render(&recipe));
    let mut failed = false;
    for step in args {
        let started = std::time::Instant::now();
        let report = workspace.run_recipe(&step, None, 600.0).expect("run");
        let output = format!("{}{}", report.stdout, report.stderr);
        let tail: Vec<&str> = output.lines().rev().take(15).collect();
        println!(
            "== {step}: ok={} exit={:?} reason={:?} {:.1}s\n{}",
            report.ok,
            report.exit_code,
            report.reason,
            started.elapsed().as_secs_f64(),
            tail.into_iter().rev().collect::<Vec<_>>().join("\n")
        );
        failed |= !report.ok;
    }
    std::process::exit(i32::from(failed));
}

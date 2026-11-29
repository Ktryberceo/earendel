//! `earendel-verify export --run-id <id> --destination <path>`: the same arguments, outputs and
//! exit codes as `python3 -B portable_verification.py export ...` (0 exported, 1 failed, 2 bad
//! command line).
//!
//! The diagnostics summary identifies the build from the folder holding the host sources, as
//! Python's `identifiers()` does from its own folder: `EARENDEL_RESOURCES_DIR`, else this
//! executable's folder when it holds them, else `../Resources` next to it (the app bundle).

use std::path::PathBuf;

fn resources() -> PathBuf {
    if let Some(dir) = std::env::var_os("EARENDEL_RESOURCES_DIR").filter(|d| !d.is_empty()) {
        return PathBuf::from(dir);
    }
    let exe = std::env::current_exe().ok().and_then(|p| p.canonicalize().ok());
    let dir = exe.as_ref().and_then(|p| p.parent()).map(|d| d.to_path_buf()).unwrap_or_else(|| PathBuf::from("."));
    if dir.join("write_file_tool.py").exists() {
        return dir;
    }
    let bundle = dir.join("../Resources");
    if bundle.is_dir() {
        return bundle.canonicalize().unwrap_or(bundle);
    }
    dir
}

fn main() {
    // The report the person opens (LEGGIMI.txt) follows the app's language (2026-11-29).
    earendel_i18n::install();
    let args: Vec<String> = std::env::args().skip(1).collect();
    std::process::exit(earendel_verify::export::main(&args, resources()));
}

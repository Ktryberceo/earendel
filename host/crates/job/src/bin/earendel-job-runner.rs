//! `earendel-job-runner`: one developer job on the Rust host, for `tests/rust_port/bench/run_rust.py`
//! (bench/run.py's `run_job` with the job in Rust; see `earendel_job::job_runner`).
//!
//!     earendel-job-runner < spec.json
//!     earendel-job-runner --export-html < authored.html > standalone.html
//!
//! The spec is one JSON object: `request`, `task` (task.json's `language`, `graphical`, `desktop`),
//! `model`, `loop` (`tool` | `plan`), `project`, `python`, `scripts_dir`, optional `ollama_url`
//! (else `OLLAMA_URL`, else the engine's address, earendel-address), `review_model`, `brief`, `acceptance`,
//! `shell`, `migrate`, `max_turns`. Output: JSON lines on stdout, the last one `result`,
//! `harness_error` or `exception`. Exit 0 when a final line was written, 2 on a bad spec.

use earendel_job::job_runner::{run, Out, Spec};
use std::io::{Read, Write};

/// The same packaging used for verified archives and artifact downloads, without starting a job.
fn export_html() -> Result<(), String> {
    let limit = earendel_sandbox::MAX_ARCHIVE_BYTES;
    let mut source = Vec::new();
    std::io::stdin().take(limit as u64 + 1).read_to_end(&mut source).map_err(|e| e.to_string())?;
    let page = earendel_sandbox::offline_html::package("document.html", source, limit).map_err(|e| e.code().to_owned())?;
    std::io::stdout().lock().write_all(&page).map_err(|e| e.to_string())
}

fn main() {
    if std::env::args_os().nth(1).as_deref() == Some(std::ffi::OsStr::new("--export-html")) {
        if let Err(error) = export_html() {
            eprintln!("earendel-job-runner: HTML export failed: {error}");
            std::process::exit(2);
        }
        return;
    }
    let mut text = String::new();
    if let Err(error) = std::io::stdin().read_to_string(&mut text) {
        eprintln!("earendel-job-runner: cannot read the spec: {error}");
        std::process::exit(2);
    }
    let spec = match serde_json::from_str(&text).map_err(|e| e.to_string()).and_then(|v| Spec::from_json(&v)) {
        Ok(spec) => spec,
        Err(error) => {
            eprintln!("earendel-job-runner: bad spec: {error}");
            std::process::exit(2);
        }
    };
    let out = Out::stdout();
    let outcome = earendel_job::bridge::block_on(run(&spec, &out));
    out.send(&outcome.to_line());
}

//! `earendel-job-runner`: one developer job on the Rust host, for `tests/rust_port/bench/run_rust.py`
//! (bench/run.py's `run_job` with the job in Rust; see `earendel_job::job_runner`).
//!
//!     earendel-job-runner < spec.json
//!
//! The spec is one JSON object: `request`, `task` (task.json's `language`, `graphical`, `desktop`),
//! `model`, `loop` (`tool` | `plan`), `project`, `python`, `scripts_dir`, optional `ollama_url`
//! (else `OLLAMA_URL`, else http://127.0.0.1:11434), `review_model`, `brief`, `acceptance`,
//! `shell`, `migrate`, `max_turns`. Output: JSON lines on stdout, the last one `result`,
//! `harness_error` or `exception`. Exit 0 when a final line was written, 2 on a bad spec.

use earendel_job::job_runner::{run, Out, Spec};
use std::io::Read;

fn main() {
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

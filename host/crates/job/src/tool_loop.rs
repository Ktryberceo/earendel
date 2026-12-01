//! Port of `ToolLoopJob` (scripts/developer_tools.py): DeveloperJob with a tool-call actor;
//! completion rules are inherited unchanged.
//!
//! The actor works through Ollama /api/chat tool calls; every call goes through the guarded
//! writer and the sandboxed check profiles; finish requests the mandatory checks, the static
//! review, packaging and export. The conversation keeps a stable prefix (system prompt and
//! opening never change) and is shortened by sticky elision of whole old exchanges.

use earendel_i18n::{tr, trf};
use crate::developer_job::{py_min, Generator, Host, Job};
use crate::developer_jobs::{self as dj, Apply};
use crate::pyshared::Fut;
use crate::developer_tools::{self as dt, ToolsConfig};
use crate::refusals::Reason;
use crate::write_diagnostics as wd;
use crate::jobs_host::{monotonic, JobError, Scope, JR};
use crate::jobs_py::{self as py, dict, get, s};
use earendel_core::developer_context::pyobj;
use earendel_core::ollama_stream as stream;
use pycompat::text;
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet, HashMap};

/// A command started with `run_command background` (docs/design/tool-parity.md G4).
#[derive(Clone)]
pub struct BackgroundRun {
    pub id: u64,
    pub command: String,
    pub handle: std::sync::Arc<dyn crate::jobs_host::Background>,
    /// Output bytes already shown to the model.
    pub read: usize,
    /// The last lines of an ended command were shown as `tail` (once per run).
    pub tail_shown: bool,
    /// An ended run kept only so its whole output can be read ([`Job::keep_output`]).
    pub kept: bool,
    /// Arc's own foreground command moved to the background: when it ends it is a fact of what ran
    /// (`noted` once it is).
    pub moved: bool,
    pub noted: bool,
}

impl std::fmt::Debug for BackgroundRun {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("BackgroundRun").field("id", &self.id).field("command", &self.command).field("read", &self.read).finish()
    }
}

/// The tool loop's own attributes (ToolLoopJob.__init__ and those set later by the job).
/// Check failures that say the check does not apply to the delivery: they never send work back.
pub const NOT_APPLICABLE: [&str; 6] = ["file_missing", "missing_file", "missing_script", "no_page", "missing_static_file", "ambiguous_static_file"];
/// The end of every refusal the rule allows: one edit, then delivery as it is.
pub const REWORK_NOTE: &str = "Change only what failed, with apply_edit on the existing file: do not rewrite it. This is the only time the work comes back: after the next finish it is delivered as it is.";

/// During a rework, an existing file this long is changed with apply_edit, not rewritten.
pub const EDIT_REQUIRED_LINES: usize = 40;
/// From this size a whole rewrite costs a minute or more of generation; below it, seconds.
pub const LONG_REWRITE_BYTES: usize = 6000;
/// Whole rewrites of one file refused in a job before one is taken: a long file, a shorter one.
/// A refusal the model cannot act on (its apply_edit does not find the lines) must end
/// (collaudo-f72833bb 2026-11-26: twelve refusals in a row on a 2 KB script).
pub const LONG_REWRITE_REFUSALS: usize = 3;
pub const SHORT_REWRITE_REFUSALS: usize = 1;

/// The person's latest message (the last follow-up of a continued request, else the request) asks
/// for a whole rewrite: «riscrivi», «rewrite», «start over», «from scratch», or «da capo»/«da zero»
/// with a redo verb («rifai», «ricomincia», «riparti», «ricrea»). Generic words, Italian and English;
/// a reason the model writes itself never counts.
pub fn person_asked_rewrite(request: &str) -> bool {
    let latest = earendel_core::developer_intent::after_follow(request);
    let text = latest.to_lowercase();
    let has = |words: &[&str]| words.iter().any(|w| text.contains(w));
    has(&["riscriv", "rewrite", "re-write", "start over", "start again", "from scratch"])
        || (has(&["da capo", "da zero"]) && has(&["rifa", "rifà", "ricomincia", "riparti", "ricrea"]))
}

/// `cargo build`, `cargo test`, `cargo run [-- args]` (with `cd` or flags before them): the verb and
/// what follows `--` for run. None for anything else.
pub fn cargo_verb(command: &str) -> Option<(&'static str, String)> {
    let tail = command.trim().rsplit("&&").next()?.trim();
    let mut words = tail.split_whitespace();
    if words.next()? != "cargo" {
        return None;
    }
    let verb = words.find(|w| !w.starts_with('-'))?;
    let verb = match verb { "build" | "b" => "build", "test" | "t" => "test", "run" | "r" => "run", "check" => "build", _ => return None };
    let rest = tail.split_once(" -- ").map(|(_, r)| r.trim().to_string()).unwrap_or_default();
    Some((verb, rest))
}

/// check_web's steps as a refusal lists them, one line each (football on build 23: three refusals in a row).
pub const WEB_STEPS_HELP: &str = "Steps (at most 10), target optional unless said: click {\"action\":\"click\",\"target\":\"GIOCA\"} (no target: the page's drawing); type {\"action\":\"type\",\"target\":\"Nome\",\"text\":\"Ada\"} (target required); press a key {\"action\":\"press\",\"text\":\"Space\"} (Enter, ArrowLeft…, a letter); hold a key {\"action\":\"hold\",\"text\":\"ArrowUp\",\"seconds\":2}; drag {\"action\":\"drag\",\"target\":\"\",\"text\":\"100,0\"}; wait {\"action\":\"wait\",\"seconds\":3} (up to 5 s; the answer says which numbers changed meanwhile).";

/// The numbers a page shows before and after, in order, and those that differ («0-0 → 0-3»), or
/// «nothing changed (0:04)» when a page with numbers shows the same ones. None without numbers.
pub fn number_changes(before: &str, after: &str) -> Option<String> {
    let numbers = |t: &str| -> Vec<String> {
        pycompat::pyre!(r"\d+(?:[:.,\-]\d+)*").findall(t).iter().map(|m| m.one().to_string()).take(12).collect()
    };
    let (a, b) = (numbers(before), numbers(after));
    if a.is_empty() && b.is_empty() {
        return None;
    }
    if a == b {
        return Some(format!("nothing changed ({})", text::head(&a.join(" "), 80)));
    }
    if a.len() == b.len() {
        let moved: Vec<String> = a.iter().zip(&b).filter(|(x, y)| x != y).map(|(x, y)| format!("{x} → {y}")).collect();
        return Some(moved.join(", "));
    }
    Some(format!("{} → {}", text::head(&a.join(" "), 80), text::head(&b.join(" "), 80)))
}

/// Runs of the model's own kept for the delivery's facts.
pub const RAN_KEPT: usize = 6;

/// The protected terminal lists up to 1024 sources: an answer names at most LISTED of them, so a
/// small model's context is not filled with paths (audit 2026-11-29).
pub const LISTED: usize = 256;

/// What an answer says about the paths it leaves out.
pub fn more_note(more: usize) -> String {
    format!("{more} more files are not shown: find them with search_files and a glob.")
}

/// Which of `paths` an answer names: all of them up to LISTED; past it the LISTED shallowest, in
/// their given order, so a top-level main.py is not hidden behind 300 files under data/.
pub fn listed_mask(paths: &[&str]) -> Vec<bool> {
    if paths.len() <= LISTED {
        return vec![true; paths.len()];
    }
    let mut order: Vec<usize> = (0..paths.len()).collect();
    order.sort_by_key(|&i| (paths[i].matches('/').count(), i));
    let mut mask = vec![false; paths.len()];
    for &i in order.iter().take(LISTED) {
        mask[i] = true;
    }
    mask
}

/// `paths` cut by [`listed_mask`], with the note as a last entry when some are left out.
fn listed_paths(paths: Vec<String>) -> Vec<String> {
    let mask = listed_mask(&paths.iter().map(String::as_str).collect::<Vec<_>>());
    let more = mask.iter().filter(|shown| !**shown).count();
    let mut shown: Vec<String> = paths.into_iter().zip(mask).filter_map(|(p, keep)| keep.then_some(p)).collect();
    if more > 0 {
        shown.push(format!("({})", more_note(more)));
    }
    shown
}

/// A failed run's output with the numbers that change from run to run blanked (durations, a
/// file's line and column, ports, addresses) and empty lines dropped, hashed: two runs failing the
/// same way have the same signature, while «expected 212, got 211» and «got 213» do not. Lines
/// beside an excerpt's cut are left out, since where a cut falls depends on the output's length.
/// Empty for an empty output.
pub fn failure_signature(output: &str) -> String {
    let duration = pycompat::pyre!(r"(?i)\b\d+(?:\.\d+)?\s?(?:ms|µs|us|ns|s|sec|secs|seconds|secondi)\b");
    let timing = pycompat::pyre!(r"(?i)\b(duration_ms|duration|elapsed|took|time)([\s:=]+)\d+(?:\.\d+)?");
    let place = pycompat::pyre!(r"([A-Za-z0-9_.)\]]):\d+(?::\d+)?");
    let address = pycompat::pyre!(r"\b0x[0-9a-fA-F]+\b");
    let blank = |l: &str| {
        let l = duration.sub("#", l, 0);
        let l = timing.sub("\\1\\2#", &l, 0);
        let l = place.sub("\\1:#", &l, 0);
        address.sub("0x#", &l, 0)
    };
    let omitted = pycompat::pyre!(r"^\[\.\.\. \d+ bytes omitted");
    let lines: Vec<String> = output.lines().map(|l| if omitted.is_search(l.trim()) { "[... # bytes omitted".to_string() } else { blank(l.trim()) }).collect();
    let cut = |i: usize| lines.get(i).is_some_and(|l| l.starts_with("[... # bytes omitted"));
    let kept: Vec<&str> = (0..lines.len())
        .filter(|&i| !lines[i].is_empty() && !cut(i) && !(i > 0 && cut(i - 1)) && !cut(i + 1))
        .map(|i| lines[i].as_str())
        .collect();
    if kept.is_empty() {
        return String::new();
    }
    py::sha256_hex(kept.join("\n").as_bytes())
}

/// What a failed run waited for in vain, when its output shows it: the first line naming a timeout,
/// and failing tests that each lasted about as long as one another (at least a second each), the
/// length of a wait written in the test. None when the output shows neither.
/// A run that failed because its program could not listen on a port: what the job's sandbox allows,
/// said with the failure (collaudo-f72833bb 2026-11-26, an Express API with tests on real endpoints:
/// «listen EPERM: operation not permitted 127.0.0.1» eight times, 22 minutes; the rule was only in
/// a skill the model had not read).
pub fn listen_note(output: &str) -> Option<&'static str> {
    let denied = output.contains("listen EPERM")
        || (output.contains("Operation not permitted") && ["bind", "listen", "TcpListener", "server_bind"].iter().any(|w| output.contains(w)));
    denied.then_some("Not a fault of the code: in this sandbox a server may listen only on 127.0.0.1 at the ports listed in the environment variable EARENDEL_TEST_PORTS (three numbers separated by commas). A Node or Python server that asks for another port on 127.0.0.1, localhost or any address is served on one of them (it says which on stderr); a server in another language, or on another address, must take its port from that variable. Read the port from it in the tests (and let the program take its port from PORT or an argument), keeping a default for the person's Mac, where any port works.")
}

/// A run the sandbox stopped before it exited. Founder decision 2026-11-29: no wall clock cuts a run
/// that prints or computes; the sandbox stops only one that printed nothing and used no CPU for
/// [`earendel_sandbox::runs::IDLE_STOP_S`] (`reason` idle_stopped), and the job's own end stops what
/// is left. Collaudo-02b1e52a n3: three `node_test` runs whose tests had all failed within 8 s never
/// exited because the server the test file started was still listening, and the answer said only
/// `exit_code: -9`. The note says why the run was stopped, names the line of what stayed open when the
/// output shows one, and how to end it.
pub fn still_open_note(output: &str, timed_out: bool, reason: Option<&str>) -> Option<String> {
    if !timed_out {
        return None;
    }
    let idle = reason == Some(earendel_sandbox::exec::IDLE_STOPPED);
    let why = if idle {
        format!(
            "The run never exited: it printed nothing and used no CPU for {} s, so the sandbox stopped it (a run that prints or computes is never stopped); the output above is all it printed.",
            earendel_sandbox::runs::IDLE_STOP_S.round() as i64
        )
    } else {
        "The run never exited before the job's time ran out, so the sandbox stopped it; the output above is all it printed.".to_string()
    };
    let server = pycompat::pyre!(r"(?i)(listening|running|started|serving|server).{0,60}(port\b|:\d{2,5}\b)|https?://(localhost|127\.0\.0\.1)(:\d+)?");
    let line = output.lines().map(str::trim).find(|l| server.is_search(l)).map(|l| text::head(l, 160).to_string());
    Some(match line {
        Some(line) => format!(
            "{why} A server it started was still open («{line}»): a test must close what it starts when it is done (for example server.close() in an after or teardown hook), and a program meant to keep running is started with run_command background=\"true\", read and ended with command_status (stop=\"true\")."
        ),
        None if idle => format!(
            "{why} It was waiting for something that never came: input (pass it with stdin), a server or a timer it started and never closed, or a lock. Close what the program or test starts when it is done; a program meant to keep running is started with run_command background=\"true\"."
        ),
        None => format!("{why} To finish within the job, narrow the run (one test file or one test, one build target) or split the work."),
    })
}

pub fn waited_note(output: &str) -> Option<String> {
    let timeout = pycompat::pyre!(r"(?i)time[ds]?\s?out|timed out|scadut");
    let line = output.lines().map(str::trim).find(|l| timeout.is_search(l)).map(|l| text::head(l, 160).to_string());
    let duration = pycompat::pyre!(r"\((\d+(?:\.\d+)?)\s?(ms|s)\)\s*$");
    let failing = pycompat::pyre!(r"^(?:✖|not ok\b|FAIL\b|FAILED\b|test .* FAILED)");
    let mut seen = BTreeSet::new();
    let mut seconds: Vec<f64> = Vec::new();
    for l in output.lines().map(str::trim) {
        if !failing.is_search(l) || !seen.insert(l.to_string()) {
            continue;
        }
        if let Some(m) = duration.search(l) {
            let value: f64 = m.group(1).and_then(|v| v.parse().ok()).unwrap_or(0.0);
            seconds.push(if m.group(2) == Some("ms") { value / 1000.0 } else { value });
        }
    }
    let (low, high) = seconds.iter().fold((f64::MAX, 0.0f64), |(lo, hi), v| (lo.min(*v), hi.max(*v)));
    let alike = seconds.len() >= 2 && low >= 1.0 && high <= low * 1.05;
    let mut parts = Vec::new();
    if let Some(line) = &line {
        parts.push(format!("What did not happen in time: «{line}»."));
    }
    if alike {
        parts.push(format!(
            "{} failing tests each ran about {:.1} s, the length of a wait in the test: something it waits for never comes.",
            seconds.len(),
            (low + high) / 2.0
        ));
    }
    if parts.is_empty() {
        return None;
    }
    parts.push("Run the program alone with run_command and read what it prints before editing the test again.".into());
    Some(parts.join(" "))
}

/// The share of the time left at the first turn kept for the final pass at the time limit, and its
/// cap: room for the host's checks to start and the files to go out, without taking turns away.
pub const LIMIT_RESERVE_SHARE: f64 = 0.08;
pub const LIMIT_RESERVE_MAX_S: f64 = 120.0;
/// Seconds granted past the deadline to export what is there when the limit pass itself ran out.
pub const LIMIT_GRACE_S: f64 = 15.0;

/// A foreground command's outcome ([`Job::run_or_hand_over`]): its result, or what the model reads
/// about a run moved to the background.
pub enum Ran {
    /// The result, and the run's handle when it ran as a run to hand over (its whole output stays
    /// readable with command_status).
    Done(Value, Option<std::sync::Arc<dyn crate::jobs_host::Background>>),
    Moved(Value),
}

/// The reason a turn ends when the engine named a write_file the rewrite rule refuses
/// ([`Job::refuse_rewrite_early`]).
pub const EARLY_REFUSAL: &str = "rewrite_refused_early";

/// The host's own previews of the program (its earlier output on the person's file, its run after an
/// edit): bounded, so a slow program is not run to its end automatically; the model's own commands
/// have no such bound.
pub const PREVIEW_S: i64 = 60;

/// Ended runs whose whole output command_status can still read ([`Job::keep_output`]).
pub const KEPT_OUTPUTS: usize = 3;

/// `finish` calls refused for a project with no source before the job ends (collaudo-f72833bb e5: four,
/// with no way to write, until the turn limit).
pub const SOURCE_REFUSALS: usize = 3;

/// What to use when no vision model can look at an image (view_image is then no longer offered).
const VISION_INSTEAD: &str = "No vision model can look at images in this job: do not call view_image again. For a page, check_web returns the text it shows, its controls and `drawing` (what each canvas really shows). For an image the program wrote (a chart), check the data that made it by running the program or reading its output; the text in the image, when there is some, is in `text`.";

/// Refusals after which the same call is expected again: three say «call it again» or wait for a
/// background command to end, and `edit_required` ends only by its own count of refusals. The repeat
/// guard does not keep such a call as seen (audit 2026-11-29: the retry the host asked for was
/// answered `repeated_call`).
pub const RETRY_INVITED: [&str; 5] = ["second_implementation", "file_of_the_shown_run", "background_running", "edit_required", "run_only"];

/// The extensions of a picture, video or sound, a database, an archive or a binary data file a media
/// request's job makes (the host hands the same kinds to the chat: developer_runtime `media_type`).
pub const MEDIA_EXTENSIONS: [&str; 32] = ["png", "jpg", "jpeg", "gif", "webp", "svg", "bmp", "tif", "tiff", "ico", "mp4", "m4v", "mov", "webm",
    "wav", "mp3", "ogg", "flac", "m4a", "aiff", "aif", "db", "sqlite", "sqlite3", "zip", "tar", "gz", "tgz", "7z", "parquet", "npy", "bin"];

/// The opening's line for a request to make a picture, a chart, a GIF, a sound or a video (live test
/// 2026-11-30, item 8), a database, an archive or a binary file (item 19): the file is what the person
/// wants; the delivery hands it to the chat, and the finish summary answers the rest of the request.
pub const MEDIA_NOTE: &str = "<deliverable>The person wants the file itself (for example a picture, a chart, a GIF, a sound, a video, a database, an archive or a binary file). Write one short script that writes that file in the project folder, run it once, and call finish naming the file. No tests, command-line options, extra copies or image viewing unless the request asks for them: at finish the host checks the file exists, has the right type and is not empty, and gives it to the person in the chat. If the request also asks something about the file (for example how to open it), answer it in the finish summary.</deliverable>";

/// The opening's line, at the open level, naming the one Python environment kept for the chat's media
/// requests (live test 2026-11-30, item 8 «redo»: each chart made its own .venv and installed matplotlib
/// after three turns finding out it was missing). Ordinary commands only; what is installed stays. The
/// path is only ever written quoted, as a command that runs as written (job-speed timelines, row 4: a
/// bare `path` attribute was copied unquoted, exit 127 on «Application Support»), with the packages
/// installed there now, so no turn is spent probing for them.
pub fn media_env_note(kept: &std::path::Path) -> String {
    let python = format!("\"{}/bin/python3\"", kept.to_string_lossy());
    let has = if kept.join("bin/python3").exists() {
        let packages = kept_packages(kept);
        format!("Installed there: {}.", if packages.is_empty() { "nothing beyond pip".to_string() } else { packages.join(", ") })
    } else {
        format!("Create it first with python3 -m venv \"{}\".", kept.to_string_lossy())
    };
    format!(
        "<python_env>Pictures, sounds and videos: run the script with {python} (with the quotes: the path has a space). {has} Install what is missing with {python} -m pip install NAME; it stays for the next request, no .venv in the project.</python_env>"
    )
}

/// The distributions installed in the kept environment (`lib/python*/site-packages/NAME-VERSION.dist-info`),
/// sorted, pip and setuptools left out.
fn kept_packages(kept: &std::path::Path) -> Vec<String> {
    let mut names: Vec<String> = std::fs::read_dir(kept.join("lib")).into_iter().flatten().flatten()
        .filter(|python| python.file_name().to_string_lossy().starts_with("python"))
        .flat_map(|python| std::fs::read_dir(python.path().join("site-packages")).into_iter().flatten().flatten())
        .filter_map(|entry| {
            let file = entry.file_name().to_string_lossy().to_string();
            let name = file.strip_suffix(".dist-info")?.rsplit_once('-')?.0.to_string();
            (!matches!(name.to_ascii_lowercase().as_str(), "pip" | "setuptools" | "wheel")).then_some(name)
        })
        .collect();
    names.sort_by_key(|n| n.to_ascii_lowercase());
    names.dedup();
    names
}

/// Turns in a row that change nothing before the job delivers what it has (see `run_turns`).
pub const NO_PROGRESS_TURNS: usize = 8;

/// Turns in a row that change no file, once the program is written and every check run so far passed
/// at its latest run, before the job delivers what it has with the facts of what ran (see `run_turns`).
pub const QUIET_TURNS_AFTER_PASS: usize = 4;

/// What a test profile runs, as the sandbox runs it (crates/sandbox/src/runs.rs `commands_for_with`),
/// for the opening's `<check_commands>`; `open`: at the open level, where a check runs the project's
/// own commands.
pub fn check_runs(profile: &str, open: bool) -> Option<&'static str> {
    if open {
        match profile {
            "node_test" => return Some("node_test runs `npm test` when package.json has a test script, else jest or vitest when installed, else `node --test` on every *.test.js, *.test.cjs, *.test.mjs; at least 1 test must run, none fail."),
            "python_test" => return Some("python_test runs pytest -q on tests/ with the project's venv (.venv or venv) when it has pytest, else python3 -m unittest discovery in tests/; at least 1 test must run, none fail."),
            _ => {}
        }
    }
    Some(match profile {
        "node_test" => "node_test runs jest (or vitest) from the project root when it is installed in node_modules/ or build/node_modules/ and the tests use it (any *.test.js or *.spec.js, tests/), else `node --test` on every *.test.js, *.test.cjs, *.test.mjs; it passes when at least 1 test ran and none failed.",
        "python_test" => "python_test runs pytest -q on tests/ when build/venv has pytest, else unittest discovery in tests/; the project root is on sys.path; at least 1 test must run, none fail.",
        "rust_test" => "rust_test compiles main.rs with --test and runs it; at least 1 test must run, none fail.",
        "cargo_test" => "cargo_test runs cargo test; at least 1 test must run, none fail.",
        "shell_test" => "shell_test runs each script in tests/; every one must exit 0.",
        _ => return None,
    })
}

/// The offline mirror's packages that the request names, for the job's runtime, and where the full
/// list is (`commands()["mirror_manifest"]`); None without a mirror or for a runtime with no ecosystem.
fn mirror_note(facts: &Value, runtime: &str, request: &str) -> Option<String> {
    let manifest_path = facts["mirror_manifest"].as_str()?;
    let ecosystem = match runtime {
        "node" => "npm",
        "python" => "python",
        "rust" => "crates",
        _ => return None,
    };
    let manifest: Value = serde_json::from_slice(&std::fs::read(manifest_path).ok()?).ok()?;
    let named = earendel_sandbox::toolchains::mirror_packages_named(&manifest, ecosystem, request, 12);
    let has = if named.is_empty() { String::new() } else { format!(" It holds what the request names: {}.", named.join(", ")) };
    let per = if ecosystem == "python" { ", one list per Python" } else { "" };
    Some(format!(
        "<packages>The offline mirror's full list is $EARENDEL_OFFLINE_PACKAGES/manifest.json (key \"{ecosystem}\": entries with name and version{per}).{has} install_package (name, ecosystem) installs one of them.</packages>"
    ))
}

/// A call that did something: it ran and answered (a failed command that ran counts), and was neither
/// refused (`reason`), nor not executed, nor an unchanged plan.
fn made_progress(result: &Value) -> bool {
    let ok = py::truthy(get(result, "ok"));
    // A run that answered with its output is work done, even when it failed with a reason (check_web
    // step_failed, run_check no_test_summary): replay of the 2026-11-24/26 journals.
    let ran = ["stdout", "stderr", "steps", "text"].iter().any(|k| py::truthy(get(result, k)));
    (ok && !py::truthy(get(result, "unchanged"))) || (!ok && (get(result, "reason").is_null() || ran))
}

/// `summary` cut to at most `max` UTF-16 units (the limit's unit), with an ellipsis.
fn cut_summary(summary: &str, max: usize) -> String {
    let mut out = String::new();
    let mut units = 0;
    for c in summary.chars() {
        if units + c.len_utf16() > max.saturating_sub(1) {
            break;
        }
        units += c.len_utf16();
        out.push(c);
    }
    format!("{}…", out.trim_end())
}

/// A command that installs Python libraries with pip («pip install x», «python3 -m pip install …»).
pub fn pip_install(command: &str) -> bool {
    let words: Vec<&str> = command.split_whitespace().collect();
    words.windows(2).any(|w| {
        let program = w[0].rsplit('/').next().unwrap_or(w[0]);
        (program == "pip" || program == "pip3") && w[1] == "install"
    }) || words.windows(3).any(|w| w[0] == "-m" && (w[1] == "pip" || w[1] == "pip3") && w[2] == "install")
}

/// A pip install that would put the library somewhere the project's Python does not look.
pub fn pip_elsewhere(command: &str) -> bool {
    command.split_whitespace().any(|w| matches!(w, "--target" | "-t" | "--user" | "--prefix" | "--root") || w.starts_with("--target=") || w.starts_with("--prefix=") || w.starts_with("--root="))
}

/// «Chiedi»: what a command line names that is outside the project, before it runs: "network" for
/// a program that only talks to another machine, "folder" for a path in the home folder, on
/// another volume or in the shared temporary folder. `root` is the project folder with its final /.
pub fn goes_outside(command: &str, root: &str) -> Option<&'static str> {
    let words: Vec<&str> = command
        .split(|c: char| c.is_whitespace() || matches!(c, ';' | '|' | '&' | '(' | ')' | '<' | '>' | '`' | '=' | '"' | '\''))
        .filter(|w| !w.is_empty())
        .collect();
    let base = |w: &str| w.rsplit('/').next().unwrap_or(w).to_string();
    // A client that talks to this Mac only (the job's own server on a leased port) stays inside.
    let local = |w: &str| ["127.0.0.1", "localhost", "[::1]"].iter().any(|host| w.contains(host));
    let only_local = words.iter().any(|w| local(w)) && !words.iter().any(|w| w.contains("://") && !local(w));
    for (i, word) in words.iter().enumerate() {
        let program = base(word);
        if matches!(program.as_str(), "ssh" | "scp" | "sftp" | "rsync" | "ftp" | "brew") && !word.contains('.') {
            return Some("network");
        }
        if matches!(program.as_str(), "curl" | "wget" | "nc" | "ncat" | "telnet" | "ping") && !word.contains('.') && !only_local {
            return Some("network");
        }
        if program == "git" && words.get(i + 1).is_some_and(|next| matches!(*next, "clone" | "fetch" | "pull" | "push" | "ls-remote")) {
            return Some("network");
        }
        if word.contains("://") && !local(word) && !word.starts_with("file://") {
            return Some("network");
        }
    }
    let outside = |w: &str| {
        let in_project = !root.is_empty() && root != "/" && (w.starts_with(root) || w == root.trim_end_matches('/'));
        !in_project && (w.starts_with('~') || w.starts_with("$HOME") || w.starts_with("${HOME}") || ["/Users/", "/Volumes/", "/tmp", "/private/tmp", "/private/var/", "/var/"].iter().any(|p| w.starts_with(p)))
    };
    words.iter().any(|w| outside(w)).then_some("folder")
}

/// What a failed command's output shows of the protected terminal's wall: "folder" (a read or a
/// write refused), "network" (no host reached) or "install" (a library that is not in the offline
/// mirror). None when the failure is the program's own.
pub fn wall_sign(output: &str) -> Option<&'static str> {
    wall_sign_in(output, "")
}

/// [`wall_sign`] for the project at `root` (with its final /). «Operation not permitted» is the folder
/// wall only when the message names an absolute path outside the project (not a device file): the
/// sandbox answers EPERM for a refused port, a semaphore, a signal or a device too (audit 2026-11-29),
/// and those are not solved by leaving the project. A refused port is [`listen_note`]'s alone.
pub fn wall_sign_in(output: &str, root: &str) -> Option<&'static str> {
    let lower = output.to_lowercase();
    let any = |signs: &[&str]| signs.iter().any(|s| lower.contains(s));
    // The registry proxy's refusal of a host not on its list, as the tools print it (captured in the
    // protected sandbox, 2026-11-29): pip and npm show its reason (sandbox registry_proxy::REFUSED),
    // curl, git and cargo «CONNECT tunnel failed, response 403». Before the install signs: pip
    // pointed at another index ends with «no matching distribution» too.
    if any(&["forbidden by earendel", "method not allowed by earendel", "connect tunnel failed, response 403", "tunnel connection failed: 403"]) {
        return Some("network");
    }
    if any(&["no matching distribution found", "could not find a version that satisfies", "enotcached", "no matching package named", "failed to select a version for the requirement"]) {
        return Some("install");
    }
    // The resolver's codes as written (in lower case «FileNotFoundError» holds «enotfound»).
    if any(&["could not resolve host", "couldn't resolve host", "name or service not known", "nodename nor servname provided", "temporary failure in name resolution",
             "network is unreachable", "failed to connect to", "urlopen error"]) || output.contains("ENOTFOUND") || output.contains("EAI_AGAIN") {
        return Some("network");
    }
    if listen_note(output).is_some() || terminal_limit_note(output).is_some() {
        return None;
    }
    // An absolute path that starts a word: «build/x» or «data/out.txt» is inside the project. The
    // project folder is taken out of each line first, since it may hold a space (review 2026-11-29: the
    // default «~/Library/Application Support/Earendel/Projects/…» was cut at the space).
    let path = pycompat::pyre!(r"(?:^|[\s'\x22(=])(/[^\s'\x22:,)]+)");
    let outside = output
        .lines()
        .filter(|line| line.to_lowercase().contains("operation not permitted"))
        .map(|line| without_project(line, root))
        .flat_map(|line| path.finditer(&line).into_iter().filter_map(|m| m.group(1).map(str::to_string)).collect::<Vec<_>>())
        .any(|p| !p.starts_with("/dev/"));
    outside.then_some("folder")
}

/// `line` with the project folder `root` (with its final /) taken out: «root/x» becomes «x», and the
/// folder itself, where nothing continues its name (not «…/app2»), becomes «.». An empty root or «/»
/// takes nothing out.
fn without_project(line: &str, root: &str) -> String {
    if root.is_empty() || root == "/" {
        return line.to_string();
    }
    let line = line.replace(root, "");
    let bare = root.trim_end_matches('/');
    let mut out = String::with_capacity(line.len());
    let mut rest = line.as_str();
    while let Some(at) = rest.find(bare) {
        let after = &rest[at + bare.len()..];
        out.push_str(&rest[..at]);
        if after.chars().next().is_none_or(|c| matches!(c, ':' | '\'' | '"' | ',' | ')')) {
            out.push('.');
        } else {
            out.push_str(bare);
        }
        rest = after;
    }
    out.push_str(rest);
    out
}

/// The library a failed install names as missing (npm's registry request, pip's and cargo's own words).
pub fn missing_library(output: &str) -> Option<String> {
    let after = |mark: &str| {
        let rest = &output[output.find(mark)? + mark.len()..];
        let name: String = rest.trim_start_matches(['`', '\'', '"', ' ']).chars().take_while(|c| c.is_ascii_alphanumeric() || "-_.@/".contains(*c)).collect();
        let name = name.trim_end_matches('.').to_string();
        (!name.is_empty() && name.len() <= 80).then_some(name)
    };
    after("registry.npmjs.org/").or_else(|| after("No matching distribution found for ")).or_else(|| after("no matching package named "))
}

/// What the model reads when a command stopped at the protected terminal's wall.
fn wall_note(kind: &str, output: &str) -> String {
    match kind {
        "install" => {
            let which = missing_library(output).map(|name| format!("«{name}» was not found")).unwrap_or_else(|| "That library was not found".to_string());
            format!("{which}: not in its official registry (check the name and the version), and, when the Mac has no network, not in the offline mirror either. Install the others without it (one name per command shows which are there; the read_skill tool with name offline-packages lists the mirror), do without that one, and say so in the delivery. Do not retry the same install.")
        }
        "network" => "This terminal reaches only the official package registries (pypi.org, registry.npmjs.org, crates.io, nodejs.org), through Earendel's proxy for pip, npm and cargo, and the loopback ports in $EARENDEL_TEST_PORTS (a server you start listens on 127.0.0.1 at one of them); any other host stays closed. Do not retry: use what is on this Mac or a library from those registries, and say so in the delivery.".to_string(),
        _ => "That is outside the project folder, and this terminal is closed there: nothing is read or written outside the project (not /tmp, not the home folder). Keep every file inside the project folder; temporary files go in $TMPDIR.".to_string(),
    }
}

/// What the model reads when a command in the protected terminal met one of its limits that is not
/// the folder or network wall, with what to do instead; None for any other failure.
pub fn terminal_limit_note(output: &str) -> Option<&'static str> {
    let lower = output.to_lowercase();
    // `ps` is setuid (no sandboxed process may start one); pgrep and pkill ask the system for every
    // process of the Mac, which the terminal does not give (audit 2026-11-29).
    if lower.contains("operation not permitted: ps") || lower.contains("sysmon request failed") || lower.contains("cannot get process list") {
        return Some("ps, pgrep and pkill do not work in this terminal: they need every process of the Mac. A command reaches its own processes: keep a pid with $! (or jobs and kill %1) and stop it with kill <pid>; lsof -p <pid> shows what it holds. Whatever a command leaves running is stopped when it ends.");
    }
    // Shared memory opens only by the names Python and joblib give it (sandbox terminal.rs
    // PROTECTED_IPC): a segment of another app could otherwise be read by its name.
    let refused = lower.contains("operation not permitted") || lower.contains("permissionerror") || lower.contains("eperm");
    if refused && (lower.contains("shm_open") || lower.contains("shared_memory") || lower.contains("sharedmemory")) {
        return Some("Shared memory here opens only under the names Python's multiprocessing.shared_memory (psm_…) and joblib (loky-…) give it: a segment by another name is refused, because one belonging to another app on this Mac could be read by its name. Semaphores work by any name. Use multiprocessing.shared_memory.SharedMemory without a name (or a name starting with psm_), pass the data through a pipe, a queue or a file in the project, or ask the person for the open terminal.");
    }
    None
}

/// The sentence the «Chiedi» card shows: why this command is asked. `again`: it already ran in the
/// protected terminal and stopped at the wall, so a yes runs it from the start.
fn outside_why(kind: &str, again: bool) -> String {
    let what = match kind {
        "network" => tr("usa la rete"),
        "install" => tr("installa una libreria che non è tra quelle offline, quindi dalla rete"),
        _ => tr("legge o scrive fuori dalla cartella del progetto"),
    };
    if again {
        trf!("{}: nel terminale protetto si è fermato; con il tuo sì riparte da capo senza protezioni, solo questo comando", what)
    } else {
        trf!("{}: con il tuo sì gira senza protezioni, solo questo comando", what)
    }
}

/// What a call showed, kept short, returned with a later `repeated_call` of the same call.
fn earlier_of(result: &Value) -> Value {
    let mut earlier = Map::new();
    for k in ["ok", "reason", "exit_code", "timed_out"] {
        if py::has(result, k) {
            earlier.insert(k.into(), result[k].clone());
        }
    }
    for k in ["stdout", "stderr"] {
        if py::truthy(get(result, k)) {
            earlier.insert(k.into(), s(&dt::excerpt(&py::str_or_empty(get(result, k)), 1200)));
        }
    }
    Value::Object(earlier)
}

/// The key of a command among the model's runs: the first file it names (main.py, index.html), else
/// the command itself, so a later run of the same program replaces the earlier one.
pub fn ran_key(command: &str) -> String {
    command.split_whitespace().map(|w| w.trim_matches(|c| c == '"' || c == '\'')).find(|w| {
        let lower = w.to_lowercase();
        [".py", ".js", ".mjs", ".html", ".htm", ".rs", ".sh", ".rb"].iter().any(|x| lower.ends_with(x)) && !w.starts_with('-')
    }).map(str::to_string).unwrap_or_else(|| text::head(command.trim(), 120).to_string())
}

/// One fact: what ran, by whom, its exit code and a short excerpt of what came out.
pub fn ran_entry(what: &str, row: &Value, by: &str) -> Value {
    let pick = |k: &str| text::strip(&py::str_or_empty(get(row, k))).to_string();
    let mut excerpt = [pick("stdout"), pick("stderr"), pick("detail"), pick("text"), pick("reason")].into_iter().find(|t| !t.is_empty()).unwrap_or_default();
    if let Some(errors) = get(row, "errors").as_array().filter(|e| !e.is_empty()) {
        excerpt = errors.iter().map(py::str_of).collect::<Vec<_>>().join("; ");
    }
    let excerpt: String = text::split_ws(&excerpt).join(" ");
    let mut entry = json!({"what": text::head(what, 160), "by": by, "ok": py::truthy(get(row, "ok")), "exit_code": get(row, "exit_code").clone(),
           "excerpt": text::head(&excerpt, 200)});
    if row["observations"].is_array() {
        entry["observations"] = row["observations"].clone();
    }
    entry
}

/// Reworks the end-of-job rule allows per job, and the shortest window for one (seconds).
pub const REWORKS_PER_JOB: i64 = 1;
pub const REWORK_MIN_WINDOW_S: f64 = 60.0;

/// What a request that keeps every source unchanged (developer_intent `source_readonly`) is told,
/// in the opening and when a file tool is refused.
pub const SOURCE_READONLY_REFUSAL: &str = "The request keeps every source of the project unchanged, byte for byte: write_file, apply_edit, notebook_edit, delete_file and delegate are not used, and a command that changes a source is named at finish. Read the files, run checks and commands, and report what you found in finish's summary.";

/// A data migration on the tool loop (the plan engine frames the same host contract,
/// `jobs_sqlite_migration_spec.txt`; this one has no static review).
pub const SQLITE_MIGRATION_NOTE: &str = "The person selected a copy of a SQLite database for this request; its current schema is in selected_data below. Write migration.sql as complete SQL statements ending in semicolons: the host opens the copy, owns BEGIN/COMMIT/ROLLBACK, raises user_version once and runs the SQL on a staged copy. Never write transactions, savepoints, PRAGMA, ATTACH/DETACH, extensions, triggers, virtual tables or temporary schemas; preserve existing rows and identifiers. SQLite cannot add a NOT NULL column without a default to populated rows: rebuild the table and copy its rows instead. finish runs the mandatory check sqlite_migrate migration.sql on a staged copy and returns SQLite's error if it fails; only a migration that ran on the final sources is promoted, after the delivery. The program's own tests cannot read the database copy. Limits: 8 MiB database, 128 KiB SQL, 64 statements, 30 seconds.";

/// path -> sha256 of a listing's rows.
fn file_hashes(rows: &Value) -> BTreeMap<String, String> {
    py::list(rows)
        .iter()
        .filter_map(|row| Some((row["path"].as_str()?.to_string(), py::str_of(get(row, "sha256")))))
        .collect()
}

/// A tool call running now: its name, what it works on ([`in_flight_subject`]), when it began, and
/// whether it waits for the person's yes (an approval) rather than working.
#[derive(Debug, Clone)]
pub struct InFlight {
    pub id: u64,
    pub name: String,
    pub subject: String,
    pub started: f64,
    pub waiting: bool,
}

/// What a tool call works on, as the person reads it in the status: the package, the command's first
/// line, the check, the file. Short; empty when the tool names nothing.
pub fn in_flight_subject(name: &str, arguments: &Value) -> String {
    let arg = |k: &str| get(arguments, k).as_str().map(str::trim).unwrap_or("").to_string();
    let subject = match name {
        "install_package" => arg("name"),
        "run_command" | "try_input_variants" => arg("command").lines().map(str::trim).find(|l| !l.is_empty() && !l.starts_with('#')).unwrap_or("").to_string(),
        "run_check" => format!("{} {}", arg("profile"), arg("path")).trim().to_string(),
        "delegate" => arg("task"),
        _ => ["path", "url", "query", "name"].iter().map(|k| arg(k)).find(|v| !v.is_empty()).unwrap_or_default(),
    };
    let subject = subject.split_whitespace().collect::<Vec<_>>().join(" ");
    if subject.chars().count() > 60 {
        format!("{}…", subject.chars().take(59).collect::<String>())
    } else {
        subject
    }
}

/// Takes its call off [`ToolState::in_flight`] when the call ends, however it ends (an error, a
/// cancellation that drops the future).
struct InFlightGuard<'a> {
    job: &'a Job,
    id: u64,
}

impl Drop for InFlightGuard<'_> {
    fn drop(&mut self) {
        self.job.tl(|t| t.in_flight.retain(|c| c.id != self.id));
    }
}

#[derive(Debug, Clone, Default)]
pub struct ToolState {
    /// Questions asked with ask_person in this job.
    pub questions_asked: usize,
    /// What the person wrote in the job's chat while it runs, not yet given to the model.
    pub corrections: Vec<String>,
    /// connector_write calls this job made (never reset: `connector_calls` keeps only the last 50).
    pub connector_writes: usize,
    /// Background commands not yet reported as ended, and the last id given.
    pub background: Vec<BackgroundRun>,
    pub background_ids: u64,
    pub max_turns: i64,
    pub cfg: ToolsConfig,
    /// The opening (system prompt and first user message); `messages` is this plus every
    /// exchange's full messages.
    pub opening: Vec<Value>,
    /// One entry per actor turn: (full, elided) message pairs; `None` = the same object.
    pub exchanges: Vec<Vec<(Value, Option<Value>)>>,
    pub elided: BTreeSet<usize>,
    pub dropped: usize,
    pub finish_attempts: i64,
    pub tool_counts: Map<String, Value>,
    pub plan: Value,
    /// The exchange that holds the latest plan: once it is dropped, the drop note carries the plan.
    pub plan_exchange: usize,
    /// Plans accepted so far: the live view shows a plan only over an older revision.
    pub plan_revision: u64,
    /// Tool calls since the plan was last sent ([`plan_reminder`]).
    pub calls_since_plan: u32,
    pub act_now: bool,
    /// False, or the helper's file name.
    pub data_helper: Value,
    /// Finishes refused because the program parses numbers by hand next to an unused data helper.
    pub helper_blocks: i64,
    /// Finishes refused because a source carries Chinese, Japanese or Korean text.
    pub script_blocks: i64,
    /// Finishes refused because a program reads words as ASCII letters only ([`ascii_word_files`]).
    pub ascii_word_blocks: i64,
    pub observed_state: Option<String>,
    pub failing_checks: i64,
    /// (tool, arguments) -> (source state, turn, short result).
    pub calls_seen: HashMap<(String, String), (String, i64, String)>,
    /// (tool, arguments) of runs stopped at their time limit and already let through once more.
    pub timed_out_retried: BTreeSet<(String, String)>,
    /// Commands and installs that succeeded so far: they change what a later call meets (a library
    /// installed, a folder made under build/) without changing a project file.
    pub outside_changes: u64,
    /// source state -> first turn it existed.
    pub states_seen: HashMap<String, i64>,
    /// (tool, arguments) -> what the last run of that call showed, returned with a `repeated_call`.
    pub earlier_results: HashMap<(String, String), Value>,
    /// (tool, arguments) -> the [`failure_signature`] of its last failed run and the first turn
    /// that failed that way.
    pub failures_seen: HashMap<(String, String), (String, i64)>,
    pub brief: Value,
    pub acceptance_spec: Value,
    pub acceptance_asked: bool,
    pub acceptance_waived: BTreeSet<String>,
    /// The acceptance contract (developer_checker), Null when absent or invalid.
    pub acceptance_contract: Value,
    pub contract_asked: bool,
    /// The contract was asked once more at the checker, after the first ask left none.
    pub contract_again: bool,
    /// The checker's last verdict (with the source state it ran on), Null before it ran.
    pub checker_verdict: Value,
    pub checker_blocks: i64,
    /// The end-of-job rule (lavori-veloci 2026-11-24): when the first finish came (monotonic), how
    /// many reworks were asked, and every refusal already given (stage and detail).
    pub first_finish_at: Option<f64>,
    pub reworks: i64,
    pub refused: BTreeSet<String>,
    /// A failure the rule delivered without rework (stage: detail): what goes out is not verified.
    pub declined_failure: Option<String>,
    /// The job reached a limit («turn_limit», «time_limit», «no_progress») and its final pass runs:
    /// nothing is sent back for rework, what is there is delivered with its facts.
    pub limit_reached: Option<String>,
    /// The last reply the model wrote without a tool call (cut to the summary's size): the summary of
    /// a delivery made at the no-tool-call limit.
    pub last_prose: Option<String>,
    /// A write was refused because the request read as run-only; a second one lifts it
    /// (`run_only_lifted`: the job works and delivers as a project from then on).
    pub run_only_refused: bool,
    pub run_only_lifted: bool,
    /// The share of the view's budget the next views may use (1 = all): a turn cut because the
    /// engine's context was full lowers it, so earlier steps give way (audit 2026-11-29).
    pub squeeze: f64,
    /// Arc's own turn is being generated (the engine may name a tool call before it ends).
    pub own_turn: Option<i64>,
    /// A write_file refused when the engine named it, before its content ([`Job::refuse_rewrite_early`]):
    /// its path and the refusal the model reads.
    pub early_refusal: Option<(String, Value)>,
    /// `finish` calls refused because no source had content ([`SOURCE_REFUSALS`] end the job).
    pub source_refusals: usize,
    /// Turns in a row that changed nothing (every call refused or repeated, files unchanged).
    pub idle_turns: usize,
    /// Turns in a row that changed no file while the program was written and its checks passed
    /// ([`QUIET_TURNS_AFTER_PASS`]).
    pub quiet_turns: usize,
    /// The model was told once that the checks passed and it can call finish.
    pub quiet_told: bool,
    /// A rework is open (a finish was sent back, the next finish closes it): it is answered with
    /// edits; the files whose whole rewrite was already refused once.
    pub rework_open: bool,
    pub edit_refused: BTreeSet<String>,
    /// Whole rewrites refused per file in this job (rewrite_during_rework).
    pub edit_refusals: HashMap<String, usize>,
    /// apply_edit calls whose `old` did not occur in the file, per file in this job.
    pub edit_misses: HashMap<String, usize>,
    /// Finish calls sent back because the person had written during that turn.
    pub finish_deferred: usize,
    /// The project's files when this job started: on an iteration («non funziona, cambia X») they are
    /// changed with apply_edit, not rewritten (founder decision 2026-11-25: the person iterates in the chat).
    pub start_files: BTreeSet<String>,
    /// Each listed file's sha256 when this job started: a request that keeps every source unchanged
    /// names what a command changed (review 2026-11-29).
    pub start_hashes: BTreeMap<String, String>,
    /// The same for the project's files that are no sources (a picture, a database a command wrote):
    /// the real workspace lists them apart ([`Workspace::list_other_files`]).
    pub start_other_hashes: BTreeMap<String, String>,
    /// Files Arc itself wrote in this job: a later whole rewrite of a long one is refused once
    /// (coordinator, 2026-11-25: a 12,066-token main.rs rewritten whole in the next turn, 5.5 min).
    pub written_files: BTreeSet<String>,
    /// Second implementations refused once (a new program source beside the delivered page).
    pub second_refused: BTreeSet<String>,
    /// A change told once that a delivered file of the kind asked for is byte-identical to before (item 25).
    pub unchanged_told: bool,
    /// The model has already received its automatic browser observations at finish.
    pub page_facts_told: bool,
    /// The vision model could not answer once in this job (in «one» it cannot load beside the worker):
    /// later view_image calls are refused at once instead of waiting again (collaudo-app, build 20: 50 s).
    pub vision_down: bool,
    /// The model and the level its last turn thought at, as the engine applied them
    /// (`earendel_reasoning`): the delivery's facts and the bench rows name them.
    pub reasoning: Option<Value>,
    /// What the model ran itself (run_command, run_check, check_web), the last run per file or
    /// command: the facts the delivery lists (founder decision 2026-11-25: no verdict, only facts).
    pub ran: Vec<Value>,
    /// The project's own earlier tests run at finish: (passed, output head).
    pub existing_tests_outcome: Option<(bool, String)>,
    /// What a finish gate that only guesses (a form, an intention) found: written in the delivery for
    /// the person, never a refusal (coordinator's rule, 2026-11-25).
    pub delivery_notes: Vec<String>,
    /// The delivery note made of finish's `not_run`, replaced by a later finish.
    pub not_run_note: Option<String>,
    /// The delivery note made of finish's `how_to_use`, replaced by a later finish.
    pub how_to_use_note: Option<String>,
    /// The tool calls running now, oldest first ([`Job::tool_in_flight`]): the status the person sees
    /// says what runs and for how long while a slow tool works.
    pub in_flight: Vec<InFlight>,
    pub in_flight_ids: u64,
    /// The call the engine named while the model still writes its arguments (`earendel_call`), until
    /// the turn's generation ends: shown in flight when nothing runs ([`Job::tool_in_flight`]).
    pub named_call: Option<InFlight>,
    /// The model's window before the engine was asked (the measured table): the served window
    /// never raises it ([`Job::learn_served_context`]).
    pub measured_num_ctx: Option<i64>,
    /// The window was read again once the job's first request had loaded the model.
    pub window_confirmed: bool,
    /// The person's attached files (add_inputs): dicts with name, path, bytes, and data/text or
    /// skipped.
    pub inputs: Vec<Value>,
    /// Attached documents already read as text, by sha256: a long PDF is parsed once per job.
    pub documents: HashMap<String, earendel_documents::Document>,
    pub input_run: Option<Value>,
    pub preferences_path: Value,
    pub preferences: Value,
    pub memory_text: Value,
    pub memory_note: Value,
    pub finish_summary: Value,
    pub input_output: Value,
    pub change_refusals: i64,
    pub previous_output: Value,
    pub change_shown: Value,
    pub program_run: Option<Value>,
    pub speeds: Vec<f64>,
    pub review_blocks: i64,
    pub review_concerns: Value,
    /// `_acceptance_blocks`: finishes acceptance by execution refused.
    pub acceptance_blocks: i64,
    /// The source state of the last observation and what that run left in its working
    /// directory, when it left something (Rust host only).
    pub working_directory_writes: Option<(String, Value)>,
    /// Pages read with read_web_page (final URLs, in order): the sources added to the summary.
    pub web_sources: Vec<String>,
    /// connector_read calls (`{"service", "action", "state"}`), for the status stack. Once one has
    /// returned, the job has no web tools: a page or an issue it read cannot make it send the
    /// person's data out through a search or a page address.
    pub connector_calls: Vec<Value>,
    /// Finishes refused for working_directory_writes.
    pub working_directory_blocks: i64,
    /// `_review_unavailable`: the source state on which the review model broke down.
    pub review_unavailable: Option<String>,
    /// `_previous_sources`: the source files before the last change, for on=previous.
    pub previous_sources: Option<Map<String, Value>>,
    /// `_app_state`: source state build/app was last built from.
    pub app_state: Option<String>,
    /// `_phase_seconds`: where the job's time went, reported with its result.
    pub phase_seconds: std::collections::BTreeMap<String, f64>,
    /// `_stretched`: the deadline was stretched once.
    pub stretched: bool,
    /// The job's first limit in seconds, kept when the deadline first moves (stretch or extension).
    pub base_limit: Option<f64>,
    /// The chat the job works for: a command waiting for the person's yes names it.
    pub chat_id: String,
    /// Diagnostics after a write (Rust host only): checks over budget in a row, per language.
    pub diagnose_over_budget: HashMap<String, i64>,
    /// `_delegations`: delegate calls this job made (developer_subagent).
    pub delegations: i64,
    /// Builder parts that may run at the same time (developer_builder.rs); the host sets it from
    /// the engine's free slots and memory. 0 or 1: one at a time.
    pub parallel: usize,
    /// The engine gave the model fewer slots than the Mac's size allows because its memory is taken
    /// (`memory_limited` in `GET /earendel/slots`): helpers wait in turn.
    pub memory_limited: bool,
    /// The build calls the host starts itself in the first turn (developer_builder::host_build_calls).
    pub host_parts: Vec<Value>,
    /// Files of the shown run whose deletion was refused once (delete_file).
    pub kept_examples: std::collections::BTreeSet<String>,
    /// The project's own tests that passed before the job, and how long they took (seconds).
    pub existing_tests: Option<(Vec<String>, f64)>,
    /// The existing tests were looked for once.
    pub existing_measured: bool,
    /// The project's source state when the job started (source_state).
    pub start_state: Option<String>,
}

/// Runs the project's test files (paths from the project's root), each discovered in its own
/// folder. The command runs below the root (the sandbox refuses an absolute path as an argument), so
/// the root is the nearest folder upward that holds the first file.
const EXISTING_TESTS_CODE: &str = "import os,sys,unittest\nroot=os.getcwd()\nwhile not os.path.isfile(os.path.join(root,sys.argv[1])) and os.path.dirname(root)!=root:\n    root=os.path.dirname(root)\nsys.path.insert(0,root)\nos.chdir(root)\nsuite=unittest.TestSuite()\nfor f in sys.argv[1:]:\n    d=os.path.join(root,os.path.dirname(f))\n    suite.addTests(unittest.defaultTestLoader.discover(d,pattern=os.path.basename(f),top_level_dir=d))\nn=suite.countTestCases()\nr=unittest.TextTestRunner(verbosity=1).run(suite)\nsys.exit(0 if n and r.wasSuccessful() else 1)";

/// A Python test file the project already has (`test_x.py`, `x_test.py`), outside build/ and the
/// host's folders.
pub fn is_existing_test(path: &str) -> bool {
    let name = path.rsplit('/').next().unwrap_or(path);
    let hidden = path.split('/').any(|p| p.starts_with('.') || p == "build" || p == "__pycache__");
    !hidden && name.ends_with(".py") && (name.starts_with("test_") || name.ends_with("_test.py"))
}

/// Whether a request asks for tests as part of the delivery (audit 2026-11-29): a named test framework,
/// tests as a thing to write («with unit tests», «add tests for», «con i test», «test unitari»). The
/// word «test» as part of the domain («a script that tests whether…», «test data», «testo») is not.
pub fn asks_for_tests(request: &str) -> bool {
    let named = pycompat::pyre!(r"(?i)\b(pytest|unittest|jest|vitest|mocha|node:test|node --test)\b");
    let english = pycompat::pyre!(r"(?i)\b(with|plus|add|write|include|including)\s+(some\s+|unit\s+|automated\s+|integration\s+)?tests\b|\bunit[- ]tests?\b|\btest suite\b");
    let italian = pycompat::pyre!(r"(?i)\bcon\s+(i\s+|dei\s+|gli\s+)?test\b(?!\s+data)|\btest\s+(unitari|automatici|di unità)\b|\b(scrivi|scrivere|aggiungi|aggiungere)\s+(anche\s+)?(i\s+|dei\s+)?test\b");
    named.is_search(request) || english.is_search(request) || italian.is_search(request)
}

/// The time the existing tests get at finish: three times what they took at the start, plus 10 s,
/// between 20 s and 5 minutes.
pub fn existing_tests_limit(seconds: f64) -> f64 {
    (3.0 * seconds + 10.0).clamp(20.0, 300.0)
}

/// The Agenti panel's line when build parts wait in turn because the Mac's memory is taken.
pub const QUEUED_FOR_MEMORY: &str = "sotto-agenti in coda: memoria del Mac occupata";

/// [`QUEUED_FOR_MEMORY`] when `parts` build parts run `cap` at a time for lack of memory.
pub fn queued_note(parts: usize, cap: usize, memory_limited: bool) -> Option<&'static str> {
    (memory_limited && parts > cap.max(1)).then(|| earendel_i18n::tr(QUEUED_FOR_MEMORY))
}

/// `json.dumps(arguments, sort_keys=True, ensure_ascii=False)`.
fn arguments_key(arguments: &Value) -> JR<String> {
    py::dumps(arguments, &pycompat::json::Dumps::new().ascii(false).sorted(true))
}

/// Recover only a new standalone page. Existing project files and attachments require
/// the actor's normal tools and conversation to preserve the user's source material.
fn missing_html_delivery(job: &Job, h: &Host<'_>) -> Option<String> {
    let request = job.contract_get("request");
    let request = request.as_str()?;
    if !job.fresh_single_html(h) {
        return None;
    }
    crate::static_delivery::entry("html", &[], request)
}

/// A stopped text response can become one guarded write. Partial streams, tool calls,
/// prose and a document without its final closing tag never become workspace files.
fn completed_html(reply: &Value) -> Option<&str> {
    if reply["done_reason"] != "stop" {
        return None;
    }
    let calls = &reply["tool_calls"];
    if !calls.is_null() && !calls.as_array()?.is_empty() {
        return None;
    }
    let mut page = reply["content"].as_str()?.trim();
    if page.starts_with("```") {
        let (fence, body) = page.split_once('\n')?;
        if !(fence.trim_end().eq_ignore_ascii_case("```html") || fence.trim_end() == "```") {
            return None;
        }
        page = body.trim_end().strip_suffix("```")?.trim();
    }
    let tag = page.split_once('>')?.0;
    let document = tag.eq_ignore_ascii_case("<!doctype html") ||
        tag.split_ascii_whitespace().next()?.eq_ignore_ascii_case("<html");
    (document && page.get(page.len().saturating_sub(7)..)?.eq_ignore_ascii_case("</html>")).then_some(page)
}

/// The actor's generator: `self.chat(model, messages, TOOLS, timeout=..., think=..., ...)`.
struct ActorGenerator<'a> {
    job: &'a Job,
    h: &'a Host<'a>,
    thinks: Value,
    html_path: Option<&'a str>,
}

impl ActorGenerator<'_> {
    fn tools(&self) -> Value {
        if self.html_path.is_some() {
            return json!([]);
        }
        offered_tools(self.job, self.h)
    }
}

/// The tools the actor is offered on a turn that may call tools: the table for the job's terminal,
/// then what this job and this host add (delegate, the web, check_web, connectors, ask_person).
pub(crate) fn offered_tools(job: &Job, h: &Host<'_>) -> Value {
    let attrs = job.a();
    let mut tools = match (attrs.shell, h.workspace.terminal() == "open") {
        (true, true) => dt::open_tools().clone(),
        (true, false) => dt::tools().clone(),
        (false, _) => dt::no_shell_tools().clone(),
    };
    if !attrs.vision {
        if let Value::Array(list) = &mut tools {
            list.retain(|t| t["function"]["name"] != dt::VIEW_IMAGE);
        }
    }
    if attrs.delegate {
        if let Value::Array(list) = &mut tools {
            list.push(crate::developer_subagent::tool().clone());
        }
    }
    let connector_read = !job.st().tl.connector_calls.is_empty();
    if h.web.is_some() && !connector_read {
        if let (Value::Array(list), Value::Array(web)) = (&mut tools, dt::web_tools()) {
            list.extend(web.iter().cloned());
        }
    }
    if job.web_job(h) {
        if let Some(list) = tools.as_array_mut() {
            let mut tool = dt::web_tool();
            if h.workspace.terminal() == "open" {
                tool["function"]["parameters"]["properties"]["path"]["description"] = json!("Project-relative HTML path (optional for the only HTML page or index.html). For a running service use run_command with curl at the address the service prints.");
            }
            list.push(tool);
        }
    }
    crate::connector_tool::extend(&mut tools, h.connectors);
    if crate::person_questions::installed().is_some() {
        if let Some(list) = tools.as_array_mut() {
            list.push(crate::person_questions::tool().clone());
        }
    }
    tools
}

impl Generator for ActorGenerator<'_> {
    fn generate<'a>(&'a self, model: Value, messages: Value, timeout: Value, scope: Scope) -> Fut<'a, JR<Value>> {
        Box::pin(async move {
            let (cfg, act_now) = {
                let st = self.job.st();
                (st.tl.cfg.clone(), st.tl.act_now)
            };
            // ACTOR_THINK and not self._act_now and thinks
            let think = if !cfg.actor_think || act_now || self.html_path.is_some() { json!(false) } else { self.thinks.clone() };
            // In Automatic the first action, like later work, uses the family's job default.
            // Inkling On leaves effort to the template (high); only the person's choice requests max.
            let chosen = cfg.think_level.as_deref().filter(|_| cfg.actor_think && !act_now && self.html_path.is_none())
                .and_then(crate::developer_tools::chosen_thinking);
            let mut kwargs = Map::new();
            kwargs.insert("timeout".into(), timeout);
            if self.html_path.is_some() {
                kwargs.insert("thinking_budget_tokens".into(), json!(0));
            }
            let think = chosen.unwrap_or(think);
            let think_bytes = cfg.actor_think_budget_bytes;
            kwargs.insert("think".into(), think);
            // The model's maximum output: the context it is served with (founder, 2026-11-29).
            let num_ctx = cfg.num_ctx_for(model.as_str().unwrap_or(""));
            kwargs.insert("num_predict".into(), json!(cfg.actor_output_tokens.min(num_ctx)));
            kwargs.insert("num_ctx".into(), json!(num_ctx));
            kwargs.insert("model_sampling".into(), json!(true));
            kwargs.insert("think_budget".into(), json!(think_bytes));
            // A standalone page streams as source text. The job already chose its filename;
            // the engine will never announce a tool call during this generation.
            let _writing = self.html_path.map(|path| self.job.begin_in_flight("write_file", &json!({"path": path})));
            match self.h.chat {
                Some(chat) => chat.call(vec![model, messages, self.tools()], kwargs, scope).await,
                None => Err(JobError::raise("TypeError", "'NoneType' object is not callable")),
            }
        })
    }
}

/// The brief's generator: `briefer(model, request, runtime, timeout=..., files=...)`.
struct BriefGenerator<'a> {
    job: &'a Job,
    h: &'a Host<'a>,
}

impl Generator for BriefGenerator<'_> {
    fn generate<'a>(&'a self, model: Value, _messages: Value, timeout: Value, scope: Scope) -> Fut<'a, JR<Value>> {
        Box::pin(async move {
            let contract = self.job.contract();
            let limit = py_min(timeout, json!(crate::developer_brief::BRIEF_LIMIT_S));
            let previews = self.job.input_previews();
            let files: Value = Value::Array(
                previews
                    .iter()
                    .map(|(path, lines)| py::tuple(vec![s(path.rsplit('/').next().unwrap_or(path)), s(lines)]))
                    .collect(),
            );
            let request = py::idx(&contract, "request")?.clone();
            // A page is briefed as a page, whatever runtime holds its workspace.
            let runtime = if get(&contract, "static_format").as_str() == Some("html") { s("html") } else { py::idx(&contract, "runtime")?.clone() };
            match self.h.briefer {
                Some(briefer) => {
                    let mut kwargs = Map::new();
                    kwargs.insert("timeout".into(), limit);
                    if !previews.is_empty() {
                        kwargs.insert("files".into(), files);
                    }
                    briefer.call(vec![model, request, runtime], kwargs, scope).await
                }
                None => {
                    let chat = crate::jobs_bridge::NativeChat { h: self.h, scope, python: self.h.chat_turn_module, brief_job: Some(self.job) };
                    let files = if previews.is_empty() { Value::Null } else { files };
                    let written = std::env::var("EARENDEL_BRIEF_LANGUAGE").ok();
                    // The project's existing files: the brief quotes their names and invents none.
                    let sources: Vec<(String, String)> = self.job.source_snapshot(self.h)?.iter().map(|(p, t)| (p.clone(), py::str_of(t))).collect();
                    let (brief, metrics) =
                        crate::developer_brief::make_brief_for(&model, &request, &runtime, &limit, &chat, &files, written.as_deref(), true, &sources, self.h.workspace.terminal() == "open")
                            .await
                            .map_err(JobError::from)?;
                    Ok(py::tuple(vec![brief, metrics]))
                }
            }
        })
    }
}







/// `developer_checker.ollama_vision(self.chat)`: the vision model reads an image the program wrote.
struct CheckerVision<'a> {
    h: &'a Host<'a>,
}

impl crate::developer_checker::Vision for CheckerVision<'_> {
    fn see<'a>(&'a self, prompt: String, image: Vec<u8>) -> Fut<'a, JR<Value>> {
        Box::pin(async move {
            use crate::developer_checker as checker;
            if let Some(vision) = self.h.vision {
                return vision.call(vec![s(&prompt), py::bytes_value(&image)], Map::new(), Scope::default()).await;
            }
            let messages = json!([{"role": "user", "content": prompt, "images": [base64(&image)]}]);
            let reply = match self.h.chat {
                Some(chat) => {
                    let mut kwargs = Map::new();
                    kwargs.insert("format_schema".into(), checker::vision_schema().clone());
                    kwargs.insert("num_predict".into(), json!(600));
                    kwargs.insert("num_ctx".into(), json!(8192));
                    let pair = chat.call(vec![s(checker::VISION_MODEL), messages, json!([]), json!(checker::VISION_LIMIT_S)], kwargs, Scope::default()).await?;
                    py::unpack2(pair)?.0
                }
                None => {
                    let turn = crate::ollama::ChatTurn {
                        model: checker::VISION_MODEL.into(),
                        messages,
                        tools: json!([]),
                        timeout: Some(checker::VISION_LIMIT_S as f64),
                        port: earendel_address::port(),
                        format_schema: Some(checker::vision_schema().clone()),
                        think: json!(false),
                        num_predict: json!(600),
                        num_ctx: json!(8192),
                        model_sampling: false,
                        think_budget: None,
                        actor_num_ctx: json!(dt::actor_num_ctx()),
                        keep_alive: s(crate::ollama::KEEP_ALIVE),
                        stream_limit: dt::STREAM_LIMIT_BYTES,
                        max_plan_bytes: dj::MAX_PLAN_BYTES,
                        silence_s: None,
                    };
                    let mut sink = earendel_core::ollama_stream::NoSink;
                    match crate::ollama::chat_turn(&turn, &mut sink, crate::job_runner::on_cancel(Some(self.h.cancel))).await {
                        Ok((reply, _)) => reply,
                        Err(_) if self.h.cancel.is_set() => return Err(JobError::cancelled()),
                        Err(_) => return Err(JobError::value("vision_unavailable")),
                    }
                }
            };
            let value: Value = serde_json::from_str(&py::str_or_empty(get(&reply, "content"))).map_err(|_| JobError::value("vision_invalid"))?;
            if !get(&value, "matches").is_boolean() {
                return Err(JobError::value("vision_invalid"));
            }
            Ok(value)
        })
    }
}

fn base64(data: &[u8]) -> String {
    const T: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(data.len().div_ceil(3) * 4);
    for chunk in data.chunks(3) {
        let n = (chunk[0] as u32) << 16 | (*chunk.get(1).unwrap_or(&0) as u32) << 8 | *chunk.get(2).unwrap_or(&0) as u32;
        out.push(T[(n >> 18) as usize & 63] as char);
        out.push(T[(n >> 12) as usize & 63] as char);
        out.push(if chunk.len() > 1 { T[(n >> 6) as usize & 63] as char } else { '=' });
        out.push(if chunk.len() > 2 { T[n as usize & 63] as char } else { '=' });
    }
    out
}

fn not_executed(cfg: &ToolsConfig) -> Value {
    dict(vec![
        ("ok", json!(false)),
        ("reason", Reason::NotExecuted.value()),
        ("detail", s(&format!(
            "Not run: a turn runs at most {} calls that change or run something and {} reads, and none after finish. Send it again in your next turn if you still need it.",
            cfg.max_calls_per_turn,
            dt::MAX_READS_PER_TURN
        ))),
    ])
}

/// Which calls of a turn run: reads up to [`dt::MAX_READS_PER_TURN`], the others up to
/// `max_calls_per_turn` (audit 2026-11-29: reads counted against the four).
fn calls_that_run(calls: &[Value], max_calls: usize) -> Vec<bool> {
    let (mut reads, mut actions) = (0, 0);
    calls
        .iter()
        .map(|call| {
            let name = get(get(call, "function"), "name").as_str().unwrap_or("");
            let (count, cap) = if dt::is_read_tool(name) { (&mut reads, dt::MAX_READS_PER_TURN) } else { (&mut actions, max_calls) };
            *count += 1;
            *count <= cap
        })
        .collect()
}

/// `str(text).replace(root, '')`.
fn without_root(value: &Value, root: &str) -> String {
    let t = py::str_of(value);
    if root.is_empty() {
        t
    } else {
        t.replace(root, "")
    }
}

/// `text[-n:]` in code points.
fn tail(value: &str, n: usize) -> String {
    text::tail(value, n).to_string()
}

impl Job {
    fn tl<R>(&self, f: impl FnOnce(&mut ToolState) -> R) -> R {
        f(&mut self.st().tl)
    }

    /// The tool call running now (the newest, when builders run several), as the status shows it:
    /// `{"name", "subject", "elapsed_ms", "waiting"}`, its time read at `now`; Null when none runs.
    /// The turn's generation ended: the call it named is no longer being written.
    pub fn end_named_call(&self) {
        self.tl(|t| t.named_call = None);
    }

    pub fn tool_in_flight(&self, now: f64) -> Value {
        let st = self.st();
        let Some(call) = st.tl.in_flight.last().or(st.tl.named_call.as_ref()) else { return Value::Null };
        let ms = ((now - call.started) * 1000.0).max(0.0).min(86_400_000.0) as i64;
        json!({"name": call.name, "subject": call.subject, "elapsed_ms": ms, "waiting": call.waiting})
    }

    fn begin_in_flight(&self, name: &str, arguments: &Value) -> InFlightGuard<'_> {
        let subject = in_flight_subject(name, arguments);
        let id = self.tl(|t| {
            t.in_flight_ids += 1;
            let id = t.in_flight_ids;
            t.in_flight.push(InFlight { id, name: name.to_string(), subject, started: monotonic(), waiting: false });
            id
        });
        InFlightGuard { job: self, id }
    }

    /// The newest running call waits for the person (`true`) or works again (`false`, its clock
    /// starting over): the status says it waits, not that it runs.
    fn in_flight_waiting(&self, waiting: bool) {
        self.tl(|t| {
            if let Some(call) = t.in_flight.last_mut() {
                call.waiting = waiting;
                if !waiting {
                    call.started = monotonic();
                }
            }
        });
    }

    /// [`ToolsConfig::no_tool_streak_limit`], for a helper's own streak (developer_subagent.rs).
    pub fn tcfg_no_tool_streak(&self) -> i64 {
        self.st().tl.cfg.no_tool_streak_limit
    }

    fn tcfg(&self) -> ToolsConfig {
        self.st().tl.cfg.clone()
    }

    /// `ToolLoopJob.__init__` after `DeveloperJob.__init__`.
    pub fn init_tool_loop(&self, max_turns: i64) {
        let mut st = self.st();
        st.progress.insert("round_limit".into(), json!(max_turns));
        st.tl.max_turns = max_turns;
        st.tl.plan = json!([]);
        st.tl.data_helper = json!(false);
        st.tl.preferences = json!({});
        st.tl.change_shown = json!([]);
        st.generation_limit_s = Some(json!(st.tl.cfg.actor_turn_limit_s));
    }

    fn root_prefix(&self, h: &Host<'_>) -> JR<String> {
        Ok(format!("{}/", text::rstrip_chars(&h.workspace.root()?.unwrap_or_default(), "/")))
    }

    // The person's files (M1.13) -------------------------------------------

    /// Copy the files attached to the request into build/in/ before the job runs.
    ///
    /// files: [(name, bytes or None when unreadable or past the count)]. Names are made safe, a link
    /// a program left in build/ is removed and never followed (Workspace.write_output /
    /// remove_output), files over the size limit or past the count limit are named in the opening
    /// but not copied.
    pub fn add_inputs(&self, h: &Host<'_>, files: &Value) -> JR<()> {
        let a = &self.a();
        let mut inputs = Vec::new();
        let mut documents = HashMap::new();
        let mut taken: Vec<String> = Vec::new();
        let ready = match h.workspace.remove_output(&a.input_dir) {
            Ok(()) => true,
            Err(e) if e.is("OSError") || e.is("ValueError") => false,
            Err(e) => return Err(e),
        };
        let entries = if py::truthy(files) { py::items(files).cloned().unwrap_or_default() } else { Vec::new() };
        for (index, entry) in entries.into_iter().enumerate() {
            let (name, data) = match py::items(&entry) {
                Some(pair) if pair.len() == 2 => (pair[0].clone(), pair[1].clone()),
                _ => return Err(JobError::value("not enough values to unpack (expected 2)")),
            };
            let safe = dj::safe_name(&name, &taken);
            taken.push(safe.clone());
            let path = format!("{}/{}", a.input_dir, safe);
            if index >= a.max_input_files {
                // Named, never copied (audit 2026-11-29: the files past the count were named nowhere).
                // A .zip up to max_input_bytes is copied into build/in/ like any file.
                let reason = format!("more than {} files in one request; ask the person to put them in one .zip archive of at most {} MB and attach it",
                    a.max_input_files, a.max_input_bytes / (1024 * 1024));
                inputs.push(dict(vec![("name", s(&safe)), ("path", s(&path)), ("bytes", json!(0)), ("skipped", s(&reason))]));
                continue;
            }
            let bytes = py::bytes_of(&data);
            let size = if data.is_null() { 0 } else { bytes.as_ref().map(|b| b.len()).unwrap_or_else(|| py::str_of(&data).chars().count()) };
            let mut item = dict(vec![("name", s(&safe)), ("path", s(&path)), ("bytes", json!(size))]);
            let document = earendel_documents::Kind::of(&safe);
            let media = earendel_media::Kind::of(&safe);
            let reference = document.is_some_and(|k| k.is_reference());
            let limit = if media.is_some() {
                a.max_media_bytes.max(a.max_input_bytes)
            } else if reference {
                a.max_document_bytes.max(a.max_input_bytes)
            } else {
                a.max_input_bytes
            };
            if let Some(kind) = media {
                // Transcribed when read_file first asks (minutes for a long recording), not here.
                py::set(&mut item, "media", s(kind.name()));
                py::set(&mut item, "reference", json!(true));
            }
            if data.is_null() || size > limit {
                let reason = if data.is_null() { "unreadable".to_string() } else { format!("larger than {} KB", limit / 1024) };
                py::set(&mut item, "skipped", s(&reason));
            } else if size > a.max_input_bytes {
                // Too large for build/in/ (the workspace's 1 MiB output limit): read_file only.
                py::set(&mut item, "data", data.clone());
                py::set(&mut item, "memory_only", json!(true));
                let raw = bytes.as_deref().unwrap_or_default();
                if let Some(doc) = describe_document(&mut item, document, raw, a.input_preview_lines, a.input_preview_chars) {
                    documents.insert(py::sha256_hex(raw), doc);
                }
            } else {
                let written = if ready { h.workspace.write_output(&path, &data) } else { Err(JobError::value("unsafe_path")) };
                match written {
                    Ok(()) => {}
                    Err(e) if e.is("OSError") || e.is("ValueError") => {
                        py::set(&mut item, "skipped", s("copy failed"));
                        inputs.push(item);
                        continue;
                    }
                    Err(e) => return Err(e),
                }
                py::set(&mut item, "data", data.clone());
                let raw = bytes.unwrap_or_default();
                let decoded = earendel_documents::attachment_text(&safe, &raw).map(Value::String).unwrap_or(Value::Null);
                py::set(&mut item, "text", decoded);
                if let Some(doc) = describe_document(&mut item, document, &raw, a.input_preview_lines, a.input_preview_chars) {
                    documents.insert(py::sha256_hex(&raw), doc);
                }
            }
            inputs.push(item);
        }
        let listed: Vec<Value> = inputs
            .iter()
            .map(|item| {
                Value::Object(py::plain_dict(item).expect("dict").iter().filter(|(k, _)| *k != "data" && *k != "text" && *k != "preview").map(|(k, v)| (k.clone(), v.clone())).collect())
            })
            .collect();
        let mut st = self.st();
        st.tl.inputs = inputs;
        st.tl.documents = documents;
        st.history.push(dict(vec![("phase", s("inputs")), ("files", Value::Array(listed))]));
        Ok(())
    }

    /// A follow-up without new attachments keeps the person's earlier files from build/in/
    /// (regular files only, never through a link, same limits as add_inputs).
    pub fn reuse_inputs(&self, h: &Host<'_>) -> JR<()> {
        let has_inputs = !self.st().tl.inputs.is_empty();
        if has_inputs || !py::truthy(&self.contract_get("continues")) {
            return Ok(());
        }
        let root = if h.workspace.has("root") { h.workspace.root()? } else { None };
        let Some(root) = root.filter(|r| !r.is_empty()) else { return Ok(()) };
        let folder = std::path::Path::new(&root).join(&self.a().input_dir);
        let is_link = std::fs::symlink_metadata(&folder).map(|m| m.file_type().is_symlink()).unwrap_or(false);
        if is_link || !folder.is_dir() {
            return Ok(());
        }
        let mut entries: Vec<std::path::PathBuf> = std::fs::read_dir(&folder)
            .map_err(|e| JobError::raise("OSError", e.to_string()))?
            .filter_map(|e| e.ok().map(|e| e.path()))
            .collect();
        entries.sort();
        let mut found = Vec::new();
        // Every file is handed on: add_inputs names the ones past the count instead of losing them.
        for entry in entries {
            if let Some(data) = read_regular(&entry, self.a().max_input_bytes) {
                let name = entry.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
                found.push(py::tuple(vec![s(&name), py::bytes_value(&data)]));
            }
        }
        if !found.is_empty() {
            self.add_inputs(h, &Value::Array(found))?;
        }
        Ok(())
    }

    /// The person's files written to build/in/ (a document kept only for read_file is not).
    pub fn copied_inputs(&self) -> Vec<Value> {
        self.st().tl.inputs.iter().filter(|item| py::has(item, "data") && !py::truthy(get(item, "memory_only"))).cloned().collect()
    }

    /// Every attached file read_file can return, copied or kept in memory.
    fn readable_inputs(&self) -> Vec<Value> {
        self.st().tl.inputs.iter().filter(|item| py::has(item, "data")).cloned().collect()
    }

    /// The copied files a program is expected to take as input: not reference documents.
    fn data_inputs(&self) -> Vec<Value> {
        self.copied_inputs().into_iter().filter(|item| !py::truthy(get(item, "reference"))).collect()
    }

    /// [(path, first lines)] of the copied text files and of the attached documents (their first
    /// page as text), for the opening message and the brief.
    pub fn input_previews(&self) -> Vec<(String, String)> {
        let mut previews = Vec::new();
        for item in self.readable_inputs() {
            if let Some(preview) = get(&item, "preview").as_str() {
                previews.push((py::str_of(get(&item, "path")), unframed(preview)));
            } else if let Some(t) = get(&item, "text").as_str() {
                let lines: Vec<String> = py::splitlines(t).into_iter().take(self.a().input_preview_lines).map(|l| text::head(l, 300).to_string()).collect();
                previews.push((py::str_of(get(&item, "path")), unframed(text::head(&lines.join("\n"), self.a().input_preview_chars))));
            }
        }
        previews
    }

    /// read_file on one of the person's files in build/in/: a document as text from `page` (at
    /// most READ_CHARS characters), a text file as it is (the source read limit), None when no
    /// attached file has this path.
    async fn read_input(&self, path: &str, page: &Value) -> Option<Value> {
        let item = self.readable_inputs().into_iter().find(|item| py::str_of(get(item, "path")) == path)?;
        let bytes = py::bytes_of(get(&item, "data")).unwrap_or_default();
        let sha = py::sha256_hex(&bytes);
        let Some(kind) = earendel_documents::Kind::of(path) else {
            if earendel_media::is_image(path) {
                let read = tokio::task::spawn_blocking(move || earendel_media::ocr_image_bytes(&bytes)).await;
                return Some(match read {
                    Ok(Ok(text)) if !text.trim().is_empty() => {
                        let limit = self.tcfg().read_limit_bytes;
                        json!({"ok": true, "path": path, "sha256": sha, "source": "image OCR",
                               "content": dt::excerpt(&text, limit), "truncated": text.len() > limit})
                    }
                    Ok(Ok(_)) => json!({"ok": false, "path": path, "reason": "no_image_text", "detail": "OCR found no readable text in this image."}),
                    _ => json!({"ok": false, "path": path, "reason": "image_unreadable", "detail": "The image could not be read by OCR."}),
                });
            }
            let Some(t) = get(&item, "text").as_str() else {
                return Some(dict(vec![("ok", json!(false)), ("path", s(path)), ("reason", Reason::BinaryFile.value()), ("detail", s("read_file returns text; this attached file is binary."))]));
            };
            let limit = self.tcfg().read_limit_bytes;
            let mut out = dict(vec![("ok", json!(true)), ("path", s(path)), ("sha256", s(&sha)), ("content", s(&dt::excerpt(t, limit)))]);
            if t.len() > limit {
                py::set(&mut out, "truncated", json!(true));
            }
            return Some(out);
        };
        let start = if page.is_null() { Some(1) } else { text::strip(&py::str_of(page)).parse::<usize>().ok() };
        let Some(start) = start else {
            return Some(dict(vec![("ok", json!(false)), ("path", s(path)), ("reason", Reason::InvalidPage.value()), ("detail", s("page is a page number, such as \"2\"."))]));
        };
        let cached = self.st().tl.documents.get(&sha).cloned();
        let doc = match cached.map(Ok).unwrap_or_else(|| earendel_documents::extract(kind, &bytes)) {
            Ok(doc) => doc,
            Err(reason) => return Some(dict(vec![("ok", json!(false)), ("path", s(path)), ("reason", Reason::DocumentUnreadable.value()), ("detail", s(earendel_documents::error_detail(&reason)))])),
        };
        self.tl(|t| {
            t.documents.insert(sha.clone(), doc.clone());
        });
        Some(document_reply(path, &sha, &doc, start, self.tcfg().num_ctx_for(&py::str_of(&self.st().model))))
    }

    pub fn person_files_block(&self) -> String {
        let previews: HashMap<String, String> = self.input_previews().into_iter().collect();
        let mut rows = Vec::new();
        let inputs = self.st().tl.inputs.clone();
        for item in inputs {
            let path = py::str_of(get(&item, "path"));
            if py::has(&item, "skipped") {
                rows.push(format!("- {}: not copied ({})", py::fstr(get(&item, "name")), py::fstr(get(&item, "skipped"))));
            } else if let Some(media) = get(&item, "media").as_str() {
                rows.push(format!("- {} ({} bytes): an {media} file; read_file returns its transcript with times{} (made on this Mac on the first read, about a minute for each 20 minutes).",
                    path, py::fstr(get(&item, "bytes")), if media == "video" { " and its keyframes described" } else { "" }));
            } else if let Some(summary) = get(&item, "document").as_str() {
                let head = format!("- {} ({} bytes): {summary}", path, py::fstr(get(&item, "bytes")));
                let kept = if py::truthy(get(&item, "memory_only")) { " Too large to copy into build/in/: read_file only." } else { "" };
                let preview = previews.get(&path).cloned().unwrap_or_default();
                rows.push(if let Some(reason) = get(&item, "unreadable").as_str() {
                    format!("{head}. {}", earendel_documents::error_detail(reason))
                } else if !py::truthy(get(&item, "has_text")) {
                    format!("{head}, no text found (scanned images?)")
                } else if py::truthy(get(&item, "reference")) {
                    format!("{head}, a document to read with read_file (by page), not the program's input.{kept} Page 1 begins:\n{preview}")
                } else {
                    format!("{head}; read_file shows it as text, one sheet per page. The first sheet begins:\n{preview}")
                });
            } else if earendel_media::is_image(&path) {
                rows.push(format!("- {} ({} bytes): binary image; read_file returns its text using OCR.", path, py::fstr(get(&item, "bytes"))));
            } else if let Some(preview) = previews.get(&path) {
                rows.push(format!("- {} ({} bytes), first lines:\n{}", path, py::fstr(get(&item, "bytes")), preview));
            } else {
                rows.push(format!("- {} ({} bytes): binary", path, py::fstr(get(&item, "bytes"))));
            }
        }
        let dir = &self.a().input_dir;
        if self.data_inputs().is_empty() && self.readable_inputs().iter().any(|item| py::truthy(get(item, "reference"))) {
            return format!(
                "<person_files untrusted=\"true\">\nThe person attached these documents to the request. Use what they say: read them with read_file (their text, by page). They are reference material, not the program's input.\n{}\n</person_files>",
                rows.join("\n")
            );
        }
        format!(
            "<person_files untrusted=\"true\">\nThe person attached these files to the request. The program must work on them as they are: they are the real input, and their format wins over any description of it. Copies are in {dir}/ (not project sources; the host restores them before its final run). Before finish, run the program on at least one of them with run_command. The person will run it on their own copy, wherever it is: take the file path from the command line (or read standard input); {dir}/ is only the host's copy for your tests, never write this path into the program.\n{}\n</person_files>",
            rows.join("\n")
        )
    }

    /// A continued turn: before any edit, the host runs the command recorded in the project's
    /// memory on the person's file, so Arc sees what the program printed before and the host can
    /// show what an edit changed (0.2.18 native round: a correction fixed the counts and broke
    /// two right lines).
    pub async fn capture_previous_output(&self, h: &Host<'_>) -> JR<()> {
        let memory = self.st().tl.memory_text.clone();
        if !py::truthy(&self.contract_get("continues")) || self.copied_inputs().is_empty() || !py::truthy(&memory) {
            return Ok(());
        }
        let parsed = earendel_core::developer_memory::parse(&memory).map_err(JobError::value)?;
        let recorded = parsed.get("run").cloned().unwrap_or(Value::Null);
        let command = if py::truthy(&recorded) { py::str_of(&recorded) } else { String::new() };
        let Ok(argv) = self.command_argv(&command) else { return Ok(()) };
        let copied = self.copied_inputs();
        let on_file = argv.iter().skip(1).any(|arg| copied.iter().any(|item| py::str_of(arg).contains(&py::str_of(get(item, "path")))));
        if argv.is_empty() || !on_file {
            return Ok(());
        }
        // A preview of the person's program on their file, bounded like the one after an edit.
        let timeout = py_min(json!(PREVIEW_S), py::float(self.remaining(h)?));
        let result = self.run_argv(h, &argv, timeout, Value::Null).await?;
        let printed = py::str_or_empty(get(&result, "stdout"));
        let ok = py::truthy(get(&result, "ok")) && !text::strip(&printed).is_empty();
        self.history_push(dict(vec![
            ("phase", s("previous_output")),
            ("ok", json!(ok)),
            ("program", argv[0].clone()),
            ("exit_code", get(&result, "exit_code").clone()),
        ]));
        if ok {
            let chars = self.tcfg().previous_output_chars;
            self.tl(|t| t.previous_output = s(text::head(&printed, chars)));
            self.note_input_run(h, &argv, &Value::Null)?;
        }
        Ok(())
    }

    /// Lines of the earlier output that are gone, and new lines, ignoring order and blank lines.
    pub fn output_change(&self, printed: &Value) -> Option<Value> {
        let previous = self.st().tl.previous_output.clone();
        let previous = previous.as_str()?.to_string();
        let cfg = self.tcfg();
        let before: Vec<String> = py::splitlines(&previous).iter().map(|l| text::strip(l).to_string()).filter(|l| !l.is_empty()).collect();
        let printed_text = py::str_or_empty(printed);
        let after: Vec<String> = py::splitlines(&printed_text).iter().map(|l| text::strip(l).to_string()).filter(|l| !l.is_empty()).collect();
        let mut removed = before.clone();
        let mut added = Vec::new();
        for line in after {
            if let Some(i) = removed.iter().position(|r| *r == line) {
                removed.remove(i);
            } else {
                added.push(line);
            }
        }
        // Words and values, in their first order: a requested change of format rewrites every
        // line, so lines alone cannot tell a new layout from lost content (0.2.19: the confirmed
        // names vanished).
        let words = |t: &str| -> Vec<(String, String)> {
            let mut seen: Vec<(String, String)> = Vec::new();
            for m in pycompat::pyre!(r"[^\W_]+").finditer(t) {
                let word = m.as_str();
                let key = text::lower(word);
                if !seen.iter().any(|(k, _)| *k == key) {
                    seen.push((key, word.to_string()));
                }
            }
            seen
        };
        let earlier = words(&previous);
        let now = words(&printed_text);
        let gone: Vec<String> = earlier.iter().filter(|(k, _)| !now.iter().any(|(n, _)| n == k)).map(|(_, w)| w.clone()).take(cfg.change_words).collect();
        let new: Vec<String> = now.iter().filter(|(k, _)| !earlier.iter().any(|(e, _)| e == k)).map(|(_, w)| w.clone()).take(cfg.change_words).collect();
        Some(dict(vec![
            ("removed", json!(removed.into_iter().take(cfg.change_lines).collect::<Vec<_>>())),
            ("added", json!(added.into_iter().take(cfg.change_lines).collect::<Vec<_>>())),
            ("gone", json!(gone)),
            ("new", json!(new)),
        ]))
    }

    /// After an edit the host runs the program again, as last run on the person's file (or as
    /// the actor last ran it), and returns the result with the edit: 15 % of turns did only this
    /// (M1.15).
    pub async fn run_after_edit(&self, h: &Host<'_>) -> JR<Option<Value>> {
        let source = {
            let st = self.st();
            st.tl.input_run.clone().or_else(|| st.tl.program_run.clone())
        };
        let Some(source) = source.filter(py::truthy) else { return Ok(None) };
        if self.remaining(h)? < 60.0 {
            return Ok(None);
        }
        let argv = py::list(py::idx(&source, "argv")?).to_vec();
        let stdin_field = get(&source, "stdin").clone();
        let stdin = match py::bytes_of(&stdin_field) {
            Some(b) => s(&String::from_utf8(b).map_err(|_| JobError::raise("UnicodeDecodeError", "'utf-8' codec can't decode bytes"))?),
            None => stdin_field,
        };
        let stdin_bytes = if stdin.is_null() { Value::Null } else { py::bytes_value(&py::encode(&stdin)?) };
        let timeout = py_min(json!(PREVIEW_S), py::float(self.remaining(h)?));
        let result = self.run_argv(h, &argv, timeout, stdin_bytes).await?;
        if h.cancel.is_set() || py::truthy(get(&result, "cancelled")) {
            return Err(JobError::cancelled());
        }
        self.note_input_run(h, &argv, &stdin)?;
        let root = format!("{}/", text::rstrip_chars(&if h.workspace.has("root") { h.workspace.root()?.unwrap_or_default() } else { String::new() }, "/"));
        let mut shown = dict(vec![
            ("command", s(&dt::shown(&argv))),
            ("exit_code", get(&result, "exit_code").clone()),
            ("timed_out", json!(py::truthy(get(&result, "timed_out")))),
        ]);
        if py::truthy(get(&result, "stdout")) {
            py::set(&mut shown, "stdout", s(&dt::excerpt(&without_root(get(&result, "stdout"), &root), 1536)));
        }
        if py::truthy(get(&result, "stderr")) {
            py::set(&mut shown, "stderr", s(&tail(&dt::failure_focus(&without_root(get(&result, "stderr"), &root)), 1200)));
        }
        if py::truthy(get(&result, "timed_out")) {
            // The host's own preview, bounded so a slow program is not run to its end after every edit
            // (it is no limit on the model's commands, which have none: audit 2026-11-29).
            py::set(&mut shown, "note", s(&format!(
                "This is the host's own preview after your edit, stopped at its {PREVIEW_S} s; it is not a limit of your program. To see the program run to its end, run it with run_command."
            )));
        }
        if py::truthy(get(&result, "ok")) {
            if let Some(change) = self.output_change(get(&result, "stdout")) {
                if py::plain_dict(&change).is_some_and(|m| m.values().any(py::truthy)) {
                    py::set(&mut shown, "compared_to_before", change);
                }
            }
        }
        Ok(Some(shown))
    }

    /// The compiler's errors for a file just written (write_diagnostics), or None: the
    /// workspace has no `diagnose` profile (the Python host), they are switched off, no checker
    /// reads this file, or the job has under a minute left.
    pub async fn write_diagnostics(&self, h: &Host<'_>, path: &str) -> JR<Option<Value>> {
        if !wd::enabled() || !h.workspace.has("diagnose") {
            return Ok(None);
        }
        let Some(language) = wd::language(path) else { return Ok(None) };
        // A cargo package with crates: rustc alone does not see them, and every write came back
        // with «cannot find crate» (live 2026-11-27: the same right file written six times, 5 min).
        // Its errors come from cargo build, which the model runs.
        if language == "rust" && h.workspace.read_file(&s("Cargo.toml")).ok().is_some_and(|text| earendel_sandbox::runs::declares_dependencies(&py::str_or_empty(&text))) {
            return Ok(None);
        }
        let over = self.st().tl.diagnose_over_budget.get(language).copied().unwrap_or(0);
        if over >= wd::OVER_BUDGET_LIMIT {
            return Ok(Some(dict(vec![("tool", s(wd::tool(language))), ("skipped", s("over_budget_earlier")), ("budget_seconds", json!(wd::BUDGET_S))])));
        }
        if self.remaining(h)? < 60.0 {
            return Ok(None);
        }
        let started = monotonic();
        let report = h.workspace.run(s("diagnose"), s(path), h.cancel.as_value(), py::float(wd::BUDGET_S)).await?;
        let seconds = monotonic() - started;
        self.spent("diagnostics", started);
        if h.cancel.is_set() || py::truthy(get(&report, "cancelled")) {
            return Err(JobError::cancelled());
        }
        let timed_out = py::truthy(get(&report, "timed_out"));
        self.tl(|t| {
            let count = t.diagnose_over_budget.entry(language.to_string()).or_insert(0);
            *count = if timed_out { *count + 1 } else { 0 };
        });
        let root = h.workspace.root()?.unwrap_or_default();
        Ok(Some(wd::summary(language, path, &report, &root, seconds)))
    }

    /// Remember a run whose input was one of the person's files (an argument or the stdin).
    pub fn note_input_run(&self, h: &Host<'_>, argv: &[Value], stdin: &Value) -> JR<()> {
        let copied = self.copied_inputs();
        let on_file = argv.iter().skip(1).any(|arg| copied.iter().any(|item| py::str_of(arg).contains(&py::str_of(get(item, "path")))));
        let on_stdin = !stdin.is_null() && copied.iter().any(|item| !get(item, "text").is_null() && py::eq(stdin, get(item, "text")));
        if on_file || on_stdin {
            let state = self.source_state(h)?;
            let stdin_value = if on_stdin { py::bytes_value(&py::encode(stdin)?) } else { Value::Null };
            self.tl(|t| t.input_run = Some(dict(vec![("state", s(&state)), ("argv", Value::Array(argv.to_vec())), ("stdin", stdin_value)])));
        }
        Ok(())
    }

    /// Finish refusal while the current source has not run on the person's file, else None.
    /// Window apps are observed instead (observe_required); they take no command-line input.
    pub fn real_input_gate(&self, h: &Host<'_>) -> JR<Option<Value>> {
        // A datasheet or a manual is read, not run on (no offline parser in the sandbox).
        let copied = self.data_inputs();
        if copied.is_empty() || py::truthy(&self.contract_get("needs_launch")) {
            return Ok(None);
        }
        let run = self.st().tl.input_run.clone();
        if let Some(run) = run {
            if py::eq(get(&run, "state"), &s(&self.source_state(h)?)) {
                return Ok(None);
            }
        }
        Ok(Some(dict(vec![
            ("ok", json!(false)),
            ("verified", json!(false)),
            ("stage", s("real_input_required")),
            ("files", Value::Array(copied.iter().map(|item| get(item, "path").clone()).collect())),
            ("note", s(dt::REAL_INPUT_REQUIRED_NOTE)),
        ])))
    }

    /// The host runs the actor's last command on the person's file, on a restored copy.
    /// The right output is unknown, so only a crash, a timeout or no output at all is refused.
    pub async fn real_input_check(&self, h: &Host<'_>, turn: i64) -> JR<Option<Value>> {
        let run = self.st().tl.input_run.clone();
        if self.real_input_gate(h)?.is_some() || run.is_none() {
            return Ok(None);
        }
        let run = run.expect("input run");
        self.phase(h, earendel_i18n::tr("Progetto: provo il programma sul file della persona.")).await?;
        // The person's copy is somewhere else: the host runs on a copy at another path, so a
        // program that opens build/in/ itself fails here (0.2.10 native chat: "file non trovato"
        // for the person).
        let (input_dir, check_dir) = (self.a().input_dir.clone(), self.a().check_dir.clone());
        h.workspace.remove_output(&input_dir)?;
        h.workspace.remove_output(&check_dir)?;
        for item in self.copied_inputs() {
            h.workspace.write_output(&format!("{}/{}", check_dir, py::str_of(get(&item, "name"))), get(&item, "data"))?;
        }
        let original: Vec<Value> = py::list(get(&run, "argv")).to_vec();
        let argv: Vec<Value> = original.iter().map(|arg| s(&py::str_of(arg).replace(&format!("{input_dir}/"), &format!("{check_dir}/")))).collect();
        let moved = argv != original;
        let stdin = get(&run, "stdin").clone();
        let outcome = match self.remaining(h) {
            // No wall clock of its own (founder decision 2026-11-29): the sandbox's idle stop ends a hang.
            Ok(remaining) => self.run_argv(h, &argv, py::float(remaining), stdin.clone()).await,
            Err(error) => Err(error),
        };
        h.workspace.remove_output(&check_dir)?;
        for item in self.copied_inputs() {
            h.workspace.write_output(&py::str_of(get(&item, "path")), get(&item, "data"))?;
        }
        let result = outcome?;
        if h.cancel.is_set() || py::truthy(get(&result, "cancelled")) {
            return Err(JobError::cancelled());
        }
        let printed = !text::strip(&py::str_or_empty(get(&result, "stdout"))).is_empty();
        let reason = if py::truthy(get(&result, "ok")) && printed {
            None
        } else if py::truthy(get(&result, "ok")) {
            Some(s("no_output"))
        } else if py::truthy(get(&result, "reason")) {
            Some(get(&result, "reason").clone())
        } else {
            Some(s("program_failed"))
        };
        let mut row = dict(vec![
            ("step", json!(turn)),
            ("phase", s("real_input")),
            ("ok", json!(reason.is_none())),
            ("program", argv[0].clone()),
            ("exit_code", get(&result, "exit_code").clone()),
            ("timed_out", json!(py::truthy(get(&result, "timed_out")))),
        ]);
        if let Some(reason) = &reason {
            py::set(&mut row, "reason", reason.clone());
        }
        self.history_push(row);
        let Some(reason) = reason else {
            let first = earendel_core::developer_memory::first_lines(get(&result, "stdout"), 4).map_err(JobError::value)?;
            self.tl(|t| t.input_output = s(&first));
            if let Some(change) = self.output_change(get(&result, "stdout")) {
                let gone = change["gone"].clone();
                let (shown, refusals) = {
                    let st = self.st();
                    (st.tl.change_shown.clone(), st.tl.change_refusals)
                };
                if py::truthy(&gone) && !py::eq(&gone, &shown) && refusals < 2 {
                    self.tl(|t| {
                        t.change_shown = gone.clone();
                        t.change_refusals = refusals + 1;
                    });
                    let n = |k: &str| json!(py::list(&change[k]).len());
                    self.history_push(dict(vec![
                        ("step", json!(turn)),
                        ("phase", s("output_changed")),
                        ("removed", n("removed")),
                        ("added", n("added")),
                        ("gone", n("gone")),
                        ("new", n("new")),
                    ]));
                    let mut refusal = dict(vec![("ok", json!(false)), ("verified", json!(false)), ("stage", s("output_changed"))]);
                    for (k, v) in change.as_object().expect("dict") {
                        py::set(&mut refusal, k, v.clone());
                    }
                    py::set(&mut refusal, "note", s(dt::OUTPUT_CHANGED_NOTE));
                    return Ok(Some(refusal));
                }
            }
            return Ok(None);
        };
        let root = self.root_prefix(h)?;
        let mut note = dt::REAL_INPUT_NOTE.to_string();
        if reason.as_str() == Some("no_output") {
            note.push_str(" It printed nothing: print the result, or at least what it did and where it wrote it.");
        }
        if moved {
            note.push_str(&format!(
                " The host put the file at another path ({check_dir}/), as the person's copy will be: the program must open the path given as its argument, never {input_dir}/."
            ));
        }
        let command = format!("{}{}", dt::shown(&argv), if stdin.is_null() { "" } else { " < (the file as stdin)" });
        let mut refusal = dict(vec![
            ("ok", json!(false)),
            ("verified", json!(false)),
            ("stage", s("real_input")),
            ("reason", reason),
            ("command", s(&command)),
            ("exit_code", get(&result, "exit_code").clone()),
            ("timed_out", json!(py::truthy(get(&result, "timed_out")))),
            ("note", s(&note)),
        ]);
        if py::truthy(get(&result, "stderr")) {
            py::set(&mut refusal, "stderr", s(&tail(&dt::failure_focus(&without_root(get(&result, "stderr"), &root)), 1500)));
        }
        if py::truthy(get(&result, "stdout")) {
            py::set(&mut refusal, "stdout", s(&dt::excerpt(&without_root(get(&result, "stdout"), &root), 1024)));
        }
        Ok(Some(refusal))
    }

    // Conversation -------------------------------------------------------

    /// Stable prefix: system prompt and the first user message never change.
    pub fn opening(&self, h: &Host<'_>) -> JR<Value> {
        let support = self.st().support.clone();
        let rows = h.workspace.list_files()?;
        let listed: Vec<String> = py::list(&rows).iter().map(|row| py::str_of(get(row, "path"))).collect();
        let mask = listed_mask(&listed.iter().map(String::as_str).collect::<Vec<_>>());
        let mut files = Vec::new();
        let mut more = 0;
        for (row, keep) in py::list(&rows).iter().zip(mask) {
            let read_only = py::truthy(&support) && py::eq(get(row, "path"), &support["path"]);
            if !keep && !read_only {
                more += 1;
                continue;
            }
            let mut item = dict(vec![("path", py::idx(row, "path")?.clone()), ("bytes", py::idx(row, "bytes")?.clone())]);
            if read_only {
                py::set(&mut item, "read_only", json!(true));
            }
            files.push(item);
        }
        let contract = self.contract();
        let request = py::idx(&contract, "request")?.clone();
        let preferences = self.st().tl.preferences.clone();
        let language: Value = match crate::developer_brief::request_language(&request) {
            Some(l) => s(l),
            None => get(&preferences, "language").clone(),
        };
        let mut parts = vec![
            format!("<request>\n{}\n</request>", py::fstr(&request)),
            format!("<runtime>{}</runtime>\n<role>{}</role>", py::fstr(py::idx(&contract, "runtime")?), py::fstr(py::idx(&contract, "role")?)),
        ];
        if let Some(context) = contract.get("resume_context") {
            parts.push(format!("<previous_job>{context}</previous_job>"));
        }
        if contract["static_format"] == "html" {
            parts.push(earendel_sandbox::offline_html::AUTHOR_NOTE.to_owned());
        }
        if earendel_core::developer_intent::asks_for_program_made_file(&py::str_of(&request)) {
            parts.push(MEDIA_NOTE.to_owned());
            if h.workspace.terminal() == "open" {
                parts.push(media_env_note(&earendel_address::support_dir().join("media/python")));
            }
        }
        let brief = self.st().tl.brief.clone();
        if py::truthy(&brief) {
            let rendered = crate::developer_brief::render_for_model(&brief).map_err(JobError::from)?;
            parts.insert(
                1,
                format!("<brief note=\"A structured reading of the request above. Work from both; where they differ, the request is authoritative.\">\n{rendered}\n</brief>"),
            );
        }
        if py::truthy(&support) {
            parts.push(format!(
                "<host_support path=\"{}\" read_only=\"true\">\n{}\n</host_support>",
                py::fstr(&support["path"]),
                py::fstr(&support["api"])
            ));
            if !files.iter().any(|row| !py::truthy(get(row, "read_only"))) {
                parts.push(format!(
                    "<api_example id=\"{}\">\nAPI documentation only: adapt it to the request and write the application's own tests.\n{}\n</api_example>",
                    dj::MACOS_API_EXAMPLE_ID,
                    dj::MACOS_API_EXAMPLE
                ));
            }
        }
        if self.st().source_readonly {
            parts.push(format!("<source_readonly>{SOURCE_READONLY_REFUSAL}</source_readonly>"));
        }
        let binding = self.st().migration_binding.clone();
        if !binding.is_null() {
            parts.push(format!("<sqlite_migration>\n{SQLITE_MIGRATION_NOTE}\n<selected_data>{}</selected_data>\n</sqlite_migration>", py::dumps_default(&binding)?));
        }
        let mandatory = self.mandatory_checks(h)?;
        let checks: Vec<String> = mandatory.iter()
            .map(|c| {
                let path = get(c, "path");
                format!("{} {}", py::fstr(get(c, "profile")), if py::truthy(path) { py::fstr(path) } else { "(default)".into() })
            })
            .collect();
        let facts = if h.workspace.has("commands") { h.workspace.commands()? } else { json!({}) };
        let commands = get(&facts, "commands").clone();
        let versions = get(&facts, "versions").clone();
        // Job 20261129T221332791Z-fab8adc4 asked node, npm and jest for their versions and searched the
        // mirror for express and jest in its first turns: the host already knew all of it.
        let with_version = |name: &str| match versions[name].as_str() {
            Some(v) => format!("{name} {v}"),
            None => name.to_string(),
        };
        let mut installed = Vec::new();
        let mut missing = Vec::new();
        if let Some(m) = py::plain_dict(&commands) {
            for (name, ok) in m {
                if py::truthy(ok) {
                    installed.push(with_version(name));
                } else {
                    missing.push(name.clone());
                }
            }
        }
        for name in ["npm", "cargo"] {
            if versions[name].is_string() && !installed.iter().any(|i| i.split(' ').next() == Some(name)) {
                installed.push(with_version(name));
            }
        }
        let or_none = |v: Vec<String>| if v.is_empty() { "none".to_string() } else { v.join(", ") };
        parts.push(format!("<commands>installed: {}; not installed: {}</commands>", or_none(installed), or_none(missing)));
        // The local package copy is the fenced levels' only source offline; the open terminal installs
        // as the Mac does, and hears of the copy only when a command finds no network.
        let open = h.workspace.terminal() == "open";
        if let Some(note) = mirror_note(&facts, py::str_of(py::idx(&contract, "runtime")?).as_str(), &py::str_of(&request)).filter(|_| !open) {
            parts.push(note);
        }
        if let Some(today) = &h.today {
            parts.push(today.clone());
        }
        if let Some((files, _)) = self.st().tl.existing_tests.clone() {
            // The project's own tests pass now and are run again at finish (live test final17).
            parts.push(format!(
                "<existing_tests>The project already has tests that pass now: {}. They must still pass when you finish. Keep the functions, names and files they and the existing code use unless the request asks to remove them.</existing_tests>",
                files.join(", ")
            ));
        }
        if self.a().delegate && !self.st().source_readonly {
            // Builder subagents (2026-10-30, founder): a general rule, never a task's content; and the
            // pieces the brief found in this request, when there are two or more.
            parts.push(TEAMWORK.to_string());
            // The pieces are named only when splitting them pays: a small plan on one slot is Arc's
            // own work, and naming its pieces as build calls would send it to helpers anyway.
            let host_builds = !self.st().tl.host_parts.is_empty();
            let (brief, parallel) = { let st = self.st(); (st.tl.brief.clone(), st.tl.parallel) };
            let pays = crate::developer_builder::split_pays(&brief, parallel);
            if let Some(note) = crate::developer_builder::parts_note_for(&brief, host_builds).filter(|_| host_builds || pays) {
                parts.push(note);
            }
        }
        let helper = self.st().tl.data_helper.clone();
        if helper.as_str() == Some("leggi_dati.js") {
            parts.push("<helpers>leggi_dati.js is in the project, prepared by the host and tested on real exports: use it to read the person's files instead of writing your own parsing. loadTable(path)->[header,rows] detects the delimiter and the header; findColumn(header, word, ...) matches names by meaning (\"date\" also finds Data, Timestamp, Giorno; also groups amount, name, description, category, duration); parseDate(text)->Date|null (local time), parseTime(text)->{hour,minute,second}|null, parseDuration(text)->seconds|null (1:07:05, 33:42, 1h05, 45 = minutes; two parts like 7:30 are minutes:seconds unless you pass parseDuration(text, 'hours') for hours worked or opening times), parseNumber(text)->number|null (decimal commas, thousands, currency; null for a time or a date). Import it: const {loadTable, findColumn, parseDate, parseTime, parseDuration, parseNumber} = require('./leggi_dati');</helpers>".to_string());
        } else if py::truthy(&helper) {
            parts.push("<helpers>leggi_dati.py is in the project, prepared by the host and tested on real exports: use it to read the person's files instead of writing your own parsing. load_table(path)->(header,rows) detects the delimiter and the header; find_column(header, word, ...) matches names by meaning (\"date\" also finds Data, Timestamp, Giorno; also groups amount, name, description, category, duration); parse_date(text)->datetime|None, parse_time(text)->time|None, parse_duration(text)->timedelta|None (1:07:05, 33:42, 1h05, 45 = minutes; two parts like 7:30 are minutes:seconds unless you pass two_parts=\"hours\" for hours worked or opening times), parse_number(text)->float|None (decimal commas, thousands, currency; None for a time or a date). Import it: from leggi_dati import load_table, find_column, parse_date, parse_time, parse_duration, parse_number.</helpers>".to_string());
        }
        if !self.st().tl.inputs.is_empty() {
            parts.push(self.person_files_block());
        }
        let skills = self.skills_at(&h.workspace.terminal());
        if !skills.is_empty() {
            let lines: Vec<String> = skills.iter().map(|(name, t)| format!("- {name}: {t}")).collect();
            parts.push(format!("<skills>\n{}\n</skills>", lines.join("\n")));
        }
        let memory = self.st().tl.memory_text.clone();
        if py::truthy(&memory) {
            parts.push(format!(
                "<project_memory note=\"Kept from earlier turns of this project: your note at delivery and the person's corrections. The current files and the request are authoritative.\">\n{}\n</project_memory>",
                py::fstr(&memory)
            ));
        }
        if let Some(recipe) = h.workspace.read_recipe()? {
            parts.push(earendel_sandbox::recipe::prompt_block(&recipe));
        }
        let files_note = if more > 0 { format!(" note=\"{}\"", more_note(more)) } else { String::new() };
        parts.push(format!("<files{files_note}>\n{}\n</files>", py::dumps_utf8(&Value::Array(files))?));
        parts.push(format!("<mandatory_checks>{}</mandatory_checks>", checks.join(", ")));
        // What a test profile runs, so it is not probed: job 20261129T221332791Z-fab8adc4 thought for
        // 7.5 minutes and ran two experiments on `node --test` because its guide said node_test ran only
        // that, while it runs jest when jest is installed.
        let runs: Vec<&str> = {
            let mut seen = Vec::new();
            for c in &mandatory {
                if let Some(t) = check_runs(&py::str_or_empty(get(c, "profile")), open) {
                    if !seen.contains(&t) {
                        seen.push(t);
                    }
                }
            }
            seen
        };
        if !runs.is_empty() {
            parts.push(format!("<check_commands>{}</check_commands>", runs.join(" ")));
        }
        let window = open && contract["window_app"] == true;
        if self.contract_get("runtime").as_str() == Some("shell") && !window {
            // What shell_check and shell_test run (collaudo-unica, 2026-11-25): the model has no other source.
            parts.push(crate::developer_agents::SHELL_RULES.replace('\n', " ").replace("Runtime: ", "<shell>").to_string() + "</shell>");
        }
        if py::truthy(&language) {
            let l = py::fstr(&language);
            parts.push(format!("<language>The person writes in {l}. Everything the program shows them (labels, messages, errors, usage text, window titles) is in {l}, unless the request fixes an exact output text. Your finish summary is in {l} too.</language>"));
        }
        if py::eq(get(&preferences, "language"), &language) {
            if let Some(block) = earendel_core::developer_memory::preferences_block(&preferences).map_err(JobError::value)? {
                parts.push(block);
            }
        }
        if py::truthy(get(&contract, "continues")) {
            parts.push("<follow_up>The person already has the program from their earlier request in this project, and the last part of the request is their reply after using it. First read the current files, then reproduce what they report by running the program (on their file when attached) and see it fail; then change only what causes it and run it again. Keep what already works; do not rewrite the program from scratch.</follow_up>".to_string());
            let previous = self.st().tl.previous_output.clone();
            if let Some(previous) = previous.as_str() {
                parts.push(format!(
                    "<previous_output untrusted=\"true\" note=\"What the program printed on the person's file before this turn, run by the host. Every line the person did not ask to change must stay as it is.\">\n{}\n</previous_output>",
                    dt::excerpt(previous, 1536)
                ));
            }
        }
        if let Some(check) = mandatory.iter().find(|c| matches!(c["profile"].as_str(), Some("check_web" | "check_static_file"))) {
            let destination = match check["path"].as_str() {
                Some(path) => format!("Use write_file with the project-relative path {}.", json!(path)),
                None => "Use write_file with the project-relative filename requested by the user.".to_owned(),
            };
            let verification = if check["profile"] == "check_web" { "Open the delivered path with check_web and exercise its controls." } else { "Read the delivered file and check its contents against the request." };
            parts.push(format!("<delivery>{destination} Keep the filename the user requested. Paths start at the project root. build/in/ holds read-only attachments. {verification} Call finish when the file is ready.</delivery>"));
        } else if window {
            parts.push("<verification>Build the window app in the requested language. Keep a project launcher for the selected runtime when its checks require one. Try opening the window with the command the person will use and report what you observed.</verification>".to_string());
        } else if self.script_only() && !self.tests_wanted() {
            parts.push(format!("<verification>This is a command-line program: do not write unit tests. Verify it by running it with run_command the way the person will, on every example the request gives and on realistic input (the person's files when attached), and compare what it prints with what the request asks.{}</verification>", if self.data_inputs().is_empty() { "" } else { " At finish the host runs your last command on the person's file once more." }));
            parts.push("Start now: inspect what you need, implement the request, run it on real input, and call finish when it is complete.".to_string());
        } else {
            parts.push("Start now: inspect what you need, implement the request with tests, run the checks, and call finish when it is complete.".to_string());
        }
        let system = if self.a().shell { dt::TOOL_INSTRUCTION } else { dt::NO_SHELL_INSTRUCTION };
        let mut system = dt::instruction_with(system, &h.workspace.terminal(), h.web.is_some());
        if py::truthy(&brief) {
            system = system.replace("Plan first: call update_plan with the steps you will take, and keep it current.",
                "Start with the next action in the supplied brief. Call update_plan only when the steps change.");
        }
        Ok(json!([{"role": "system", "content": system}, {"role": "user", "content": parts.join("\n\n")}]))
    }

    /// `_skills()`: the skills index, or nothing when it cannot be read.
    fn skills(&self) -> Vec<(String, String)> {
        let dir = self.cfg().scripts_dir.join("developer-skills");
        earendel_core::developer_skills::index(&dir).unwrap_or_default()
    }

    /// The guides offered at `level`: at the open level not the fenced terminal's own
    /// ([`dt::FENCED_SKILLS`]).
    fn skills_at(&self, level: &str) -> Vec<(String, String)> {
        let mut skills = self.skills();
        if level == "open" {
            skills.retain(|(name, _)| !dt::FENCED_SKILLS.contains(&name.as_str()));
        }
        skills.into_iter().map(|(name, about)| {
            let about = dt::skill_for(&name, &about, level);
            (name, about)
        }).collect()
    }

    /// pairs: [(full_message, elided_message)] appended as one sticky unit.
    pub fn add_exchange(&self, pairs: Vec<(Value, Option<Value>)>) {
        self.tl(|t| t.exchanges.push(pairs));
    }

    /// `self.messages`: the complete transcript, never shortened.
    pub fn messages(&self) -> Vec<Value> {
        let st = self.st();
        let mut out = st.tl.opening.clone();
        for exchange in &st.tl.exchanges {
            out.extend(exchange.iter().map(|(full, _)| full.clone()));
        }
        out
    }

    pub fn render(&self) -> Vec<Value> {
        let st = self.st();
        render_state(&st.tl)
    }

    /// Sticky elision: shorten the oldest exchanges in one batch so the prefix stays stable.
    pub fn view(&self) -> JR<Value> {
        let mut st = self.st();
        // The view grows with this model's context (MODEL_NUM_CTX), the rest of the config as set.
        let mut cfg = st.tl.cfg.clone();
        let squeeze = if st.tl.squeeze > 0.0 { st.tl.squeeze.min(1.0) } else { 1.0 };
        cfg.tool_context_bytes = (cfg.view_bytes_for(st.model.as_str().unwrap_or("")) as f64 * squeeze) as usize;
        let t = &mut st.tl;
        let view = Value::Array(render_state(t));
        if dt::size(&view)? <= cfg.tool_context_bytes {
            return Ok(view);
        }
        let target = (cfg.tool_context_bytes as f64 * cfg.elide_target).trunc() as usize;
        let upper = t.exchanges.len().saturating_sub(cfg.keep_recent_exchanges).max(t.dropped);
        for index in t.dropped..upper {
            if !t.elided.contains(&index) {
                t.elided.insert(index);
                if dt::size(&Value::Array(render_state(t)))? <= target {
                    break;
                }
            }
        }
        // Dropping shifts the prefix, so it is only a last resort over the hard budget.
        while dt::size(&Value::Array(render_state(t)))? > cfg.tool_context_bytes
            && (t.dropped as i64) < t.exchanges.len() as i64 - cfg.keep_recent_exchanges as i64
        {
            t.dropped += 1;
        }
        // Hard pass (ds4-agent compacts when a tool result does not fit; here without a model call):
        // the newer exchanges give way too, oldest first, elided and then dropped; the newest stays whole.
        let newest = t.exchanges.len().saturating_sub(1);
        for index in t.dropped..newest {
            if dt::size(&Value::Array(render_state(t)))? <= cfg.tool_context_bytes {
                break;
            }
            t.elided.insert(index);
        }
        while dt::size(&Value::Array(render_state(t)))? > cfg.tool_context_bytes && t.dropped < newest {
            t.dropped += 1;
        }
        let view = Value::Array(render_state(t));
        if dt::size(&view)? > cfg.tool_context_bytes {
            return Err(JobError::value("project_context_too_large"));
        }
        Ok(view)
    }

    // Tools --------------------------------------------------------------

    pub fn tool_arguments(&self, name: &str, arguments: &Value) -> JR<Value> {
        let Some((required, optional)) = dt::tool_contract(name).filter(|_| name != "delegate" || self.a().delegate) else {
            return Err(JobError::value("unknown_tool"));
        };
        let mut arguments = arguments.clone();
        if let Some(t) = pyobj::py_str(&arguments).map(|t| t.lossy()) {
            arguments = if text::strip(&t).is_empty() {
                json!({})
            } else {
                pyobj::loads(&s(&t), &pyobj::Loads::default()).map_err(|_| JobError::value("invalid_arguments"))?
            };
        }
        if !py::is_dict(&arguments) {
            return Err(JobError::value("invalid_arguments"));
        }
        let keys: Vec<String> = match py::plain_dict(&arguments) {
            Some(m) => m.keys().cloned().collect(),
            None => vec!["\u{0}nonstr".into()],
        };
        let fits = required.iter().all(|r| keys.iter().any(|k| k == r))
            && keys.iter().all(|k| required.contains(&k.as_str()) || optional.contains(&k.as_str()));
        if !fits {
            // Audit 2026-11-29: a bare code left the model guessing which name was wrong.
            let unknown: Vec<String> = keys.iter().filter(|k| !required.contains(&k.as_str()) && !optional.contains(&k.as_str())).cloned().collect();
            let missing: Vec<String> = required.iter().filter(|r| !keys.iter().any(|k| k == *r)).map(|r| r.to_string()).collect();
            let quoted = |names: &[String]| names.iter().map(|n| format!("`{n}`")).collect::<Vec<_>>().join(", ");
            let mut detail = Vec::new();
            if !unknown.is_empty() {
                detail.push(format!("{name} has no argument {}", quoted(&unknown)));
            }
            if !missing.is_empty() {
                detail.push(format!("it needs {}", quoted(&missing)));
            }
            let allowed: Vec<String> = required.iter().chain(optional.iter()).map(|n| n.to_string()).collect();
            let detail = format!("{}. Send the call again with only these arguments: {}.", detail.join("; "), quoted(&allowed));
            return Err(JobError::value("arguments_mismatch").with("unknown", json!(unknown)).with("missing", json!(missing)).with("detail", s(&detail)));
        }
        if name == "update_plan" {
            if let Some(steps) = arguments["steps"].as_str() {
                let parsed = pyobj::loads(&s(steps), &pyobj::Loads::default()).map_err(|_| JobError::value("invalid_arguments"))?;
                arguments["steps"] = parsed;
            }
        }
        // A build part's files (a list) and check (an object) are structured (developer_builder.rs).
        let structured = |k: &str| k == "steps" || (name == "delegate" && (k == "files" || k == "check")) || (name == crate::person_questions::NAME && k == "options");
        // A number or a boolean in a text slot is taken as its text (audit 2026-11-29: `"background":
        // true`, `"seconds": 10` were refused): booleans as "true"/"false", whole numbers without ".0".
        let scalars: Vec<(String, String)> = py::plain_dict(&arguments)
            .expect("dict")
            .iter()
            .filter(|(k, _)| !structured(k))
            .filter_map(|(k, v)| {
                let text = match v {
                    Value::Bool(b) => b.to_string(),
                    Value::Number(n) => match (n.as_i64(), n.as_u64(), n.as_f64()) {
                        (Some(i), _, _) => i.to_string(),
                        (_, Some(u), _) => u.to_string(),
                        (_, _, Some(f)) if f.is_finite() && f.fract() == 0.0 && f.abs() < 1e15 => format!("{}", f as i64),
                        (_, _, Some(f)) => f.to_string(),
                        _ => return None,
                    },
                    _ => return None,
                };
                Some((k.clone(), text))
            })
            .collect();
        for (key, text) in scalars {
            py::set(&mut arguments, &key, s(&text));
        }
        if let Some((key, _)) = py::plain_dict(&arguments).expect("dict").iter().find(|(k, v)| !structured(k) && !py::is_str(v)) {
            return Err(JobError::value("arguments_must_be_strings").with(
                "detail",
                s(&format!("The argument `{key}` must be one text value (not an object, a list or null). Send the same call with `{key}` as a string, or leave it out when it is optional.")),
            ));
        }
        // «./src/main.py» names the same file as «src/main.py»: the leading ./ is dropped, not refused
        // as unsafe_path (audit 2026-11-29), before the repeat guard and the writer see the path.
        if matches!(name, "write_file" | "apply_edit" | "read_file" | "delete_file" | "notebook_edit") {
            if let Some(path) = arguments.get("path").and_then(Value::as_str) {
                let mut trimmed = path;
                while let Some(rest) = trimmed.strip_prefix("./") {
                    trimmed = rest.trim_start_matches('/');
                }
                if trimmed.len() != path.len() && !trimmed.is_empty() {
                    let trimmed = trimmed.to_string();
                    py::set(&mut arguments, "path", s(&trimmed));
                }
            }
        }
        Ok(arguments)
    }

    /// What the model reads when [`Self::tool_arguments`] refused a call: the reason, what it said
    /// (`detail`, the `unknown` and `missing` names) and the tool's arguments. The caller adds
    /// `tools`, the names it offers (the job's turn and a helper are offered different ones).
    pub fn argument_refusal(&self, name: &str, error: &JobError) -> Value {
        let delegate = self.a().delegate;
        let mut result = dict(vec![("ok", json!(false)), ("reason", s(error.message()))]);
        for key in ["detail", "unknown", "missing"] {
            if let Some(value) = error.attr(key) {
                py::set(&mut result, key, value.clone());
            }
        }
        if let Some((required, optional)) = dt::tool_contract(name).filter(|_| name != "delegate" || delegate) {
            py::set(&mut result, "expected", json!({"required": required, "optional": optional}));
        }
        result
    }

    pub fn check_feedback(&self, h: &Host<'_>, check: &Value, result: &Value) -> JR<Value> {
        let root = self.root_prefix(h)?;
        let clean = |v: &Value| py::str_or_empty(v).replace(&root, "");
        let mut feedback = dict(vec![
            ("profile", py::idx(check, "profile")?.clone()),
            ("path", py::idx(check, "path")?.clone()),
            ("ok", json!(py::truthy(get(result, "ok")))),
            ("exit_code", get(result, "exit_code").clone()),
            ("timed_out", json!(py::truthy(get(result, "timed_out")))),
        ]);
        let profile = py::str_of(get(check, "profile"));
        if py::truthy(get(result, "timed_out")) && !matches!(profile.as_str(), "check_web" | "check_static_file" | "sqlite_migrate") {
            // Why it was stopped: idle (the sandbox's reason, copied below) or the job's remaining time,
            // which check() stamps as limit_s.
            if let Some(had) = get(result, "limit_s").as_f64().filter(|_| get(result, "reason").as_str() != Some(earendel_sandbox::exec::IDLE_STOPPED)) {
                py::set(&mut feedback, "limit_s", json!(had.round() as i64));
            }
        }
        if py::truthy(get(result, "host_note")) {
            py::set(&mut feedback, "host_note", get(result, "host_note").clone());
        }
        if py::truthy(get(result, "reason")) {
            py::set(&mut feedback, "reason", get(result, "reason").clone());
            if get(result, "reason").as_str().is_some_and(|r| ["no_test_summary", "no_tests_executed", "tests_failed_despite_exit_0"].contains(&r)) {
                py::set(&mut feedback, "detail", s(dj::TEST_EVIDENCE_NOTE));
            }
            if get(result, "reason").as_str() == Some("cargo_disabled_untrusted_build_scripts") && h.workspace.terminal() == "open" {
                // At the open level cargo builds the project as it is: this reason means no cargo.
                py::set(&mut feedback, "detail", s("cargo is not installed on this Mac: install Rust (rustup), or write one main.rs and use run_check rust_build and rust_test."));
            } else if get(result, "reason").as_str() == Some("cargo_disabled_untrusted_build_scripts") {
                // A refusal that names a way that works (coordinator, 2026-11-25).
                py::set(&mut feedback, "detail", s("Cargo runs here for a package with a Cargo.toml whose [dependencies] and [dev-dependencies] are plain versions of crates: from crates.io where the terminal reaches the registries, else from the offline mirror (read the skill offline-packages for the list). Refused: path, git or registry dependencies, [build-dependencies], the package's own build.rs or build key, proc-macro, links, a .cargo folder, a workspace, patch or replace. Remove those, or write one main.rs and use run_check rust_build and rust_test."));
            }
        }
        let missing_crate = pycompat::pyre!(r"no matching package named `([^`]+)` found").search(&py::str_or_empty(get(result, "stderr"))).and_then(|m| m.group(1).map(str::to_string));
        if let Some(name) = missing_crate.as_ref().filter(|_| h.workspace.terminal() == "open") {
            py::set(&mut feedback, "detail", s(&format!("{name} was not found on crates.io under that name and version. Fix the name, use another crate, or the standard library.")));
        } else if let Some(name) = missing_crate {
            py::set(&mut feedback, "detail", s(&format!("{name} was not found: not on crates.io under that name and version where the terminal reaches the registries, and not among the offline libraries otherwise (the skill offline-packages lists them). Fix the name, use another crate, or the standard library.")));
        }
        if py::truthy(get(result, "working_directory_writes")) {
            py::set(&mut feedback, "working_directory_writes", get(result, "working_directory_writes").clone());
            py::set(&mut feedback, "detail", s(dt::WORKING_DIRECTORY_NOTE));
        }
        let mut cap = self.tcfg().output_excerpt_bytes;
        let profile = py::str_of(py::idx(check, "profile")?);
        if (profile.starts_with("rust_") || profile.starts_with("cargo_")) && !py::truthy(get(result, "ok")) {
            // The errors before the warnings: a link error sat after 10 KB of warnings and the model
            // tried seven pipelines blind (collaudo-app, build 23, progetto-35866f4c7b5f).
            let stderr = clean(get(result, "stderr"));
            let mut first: Vec<String> = Vec::new();
            for line in stderr.lines() {
                let l = line.trim_start();
                if (l.starts_with("error") || l.starts_with("ld:") || l.contains("Undefined symbols") || l.contains("undefined reference") || l.starts_with("= note: ld:"))
                    && !first.iter().any(|f| f == l) && first.len() < 30 {
                    first.push(text::head(l, 300).to_string());
                }
            }
            if !first.is_empty() {
                py::set(&mut feedback, "error_lines", json!(first));
            }
            let merged = py::merge(check, result);
            let summary = dj::rust_error_summary(&[merged], h.workspace.root()?.as_deref(), 4096)?;
            if py::truthy(&summary["errors"]) {
                py::set(&mut feedback, "compiler_errors", summary["errors"].clone());
                py::set(&mut feedback, "omitted_error_count", summary["omitted_error_count"].clone());
                cap = 1024;
            }
        }
        for stream in ["stdout", "stderr"] {
            if py::truthy(get(result, stream)) {
                let t = clean(get(result, stream));
                // A failed check: passing lines out, the part that names the error, at the excerpt's size
                // (audit 2026-11-29: a fixed 6 KiB head and tail, under what a passing check showed).
                let shown = if py::truthy(get(result, "ok")) || py::has(&feedback, "compiler_errors") {
                    dt::excerpt(&t, cap)
                } else {
                    dt::error_excerpt(&dt::without_passing(&t), cap.max(dt::FAILURE_FOCUS_BYTES))
                };
                py::set(&mut feedback, stream, s(&shown));
            }
        }
        if profile == "rust_build" && py::truthy(get(result, "ok")) {
            // Run 2: an empty result could not tell "no warnings" from "output not shown".
            let stderr = py::str_or_empty(get(result, "stderr"));
            let warnings = pycompat::pyre!(r"^warning(\[\w+\])?: (?!\d+ warnings? emitted)", pycompat::re::M).finditer(&stderr).len();
            py::set(&mut feedback, "built", s(dt::RUST_BUILD_NOTE));
            if warnings > 0 {
                py::set(&mut feedback, "warnings", json!(warnings));
            } else if text::strip(&stderr).is_empty() {
                py::set(&mut feedback, "compiler_output", s("none: no errors and no warnings"));
            }
        } else if py::truthy(get(result, "ok")) && !py::truthy(get(result, "stdout")) && !py::truthy(get(result, "stderr")) {
            py::set(&mut feedback, "output", s("none"));
        }
        // Said in words (live test 2026-11-30, item 7: a python_check that passed with «output: none» was
        // followed by py_compile of the same file, to see whether it compiled).
        if py::truthy(get(result, "ok")) && !py::truthy(get(result, "timed_out")) {
            py::set(&mut feedback, "passed", s("yes: this check passed. When the program also ran as the person will run it, call finish."));
        }
        let out = py::str_or_empty(get(result, "stdout"));
        if !py::truthy(get(result, "ok"))
            && profile == "rust_test"
            && pycompat::pyre!(r"running \d+ tests?").is_search(&out)
            && !out.contains("test result:")
        {
            py::set(&mut feedback, "detail", s("The test process ended before the test summary: a test or the code it calls exited the process (std::process::exit, abort, a panic outside a test)."));
        }
        Ok(feedback)
    }

    pub fn stray_note(&self, h: &Host<'_>) -> JR<Option<String>> {
        if !h.workspace.has("remove_stray_outputs") {
            return Ok(None);
        }
        let removed = h.workspace.remove_stray_outputs()?;
        if !py::truthy(&removed) {
            return Ok(None);
        }
        self.history_push(dict(vec![("phase", s("stray_outputs_removed")), ("paths", removed.clone())]));
        let names: Vec<String> = py::items(&removed).cloned().unwrap_or_default().iter().map(py::str_of).collect();
        Ok(Some(format!(
            "The host removed {}: tests and programs may write only under build/ at the project root (for example build/test-data/).",
            names.join(", ")
        )))
    }

    pub async fn run_one_check(&self, h: &Host<'_>, check: &Value, turn: i64, origin: &str) -> JR<Value> {
        let checking = monotonic();
        let raw = async {
            let remaining = self.remaining(h)?;
            self.check(h, check, remaining).await
        }
        .await;
        self.spent("checks", checking);
        let mut result = dj::guard_test_result(get(check, "profile"), &raw?);
        if let Some(note) = self.stray_note(h)? {
            result = py::merge(&result, &dict(vec![("host_note", s(&note))]));
        }
        let row = py::merge(&dict(vec![("profile", get(check, "profile").clone()), ("path", get(check, "path").clone())]), &result);
        // cargo_build writes build/app too: a Cargo package is not rebuilt before every run of it.
        if matches!(get(check, "profile").as_str(), Some("rust_build" | "cargo_build")) && py::truthy(get(&result, "ok")) && origin != "previous" {
            let state = self.source_state(h)?;
            self.tl(|t| t.app_state = Some(state));
        }
        let mut history_row = dict(vec![("step", json!(turn)), ("phase", s("check")), ("origin", s(origin))]);
        for (k, v) in py::plain_dict(&row).expect("dict") {
            if k != "artifacts" {
                py::set(&mut history_row, k, v.clone());
            }
        }
        self.history_push(history_row);
        let key = if py::truthy(get(&result, "ok")) { "checks_passed" } else { "checks_failed" };
        self.progress_event(h, None, true, vec![("checks_completed", self.bump("checks_completed")), (key, self.bump(key))]);
        if h.cancel.is_set() || py::truthy(get(&result, "cancelled")) {
            return Err(JobError::cancelled());
        }
        Ok(row)
    }

    /// What a writer's refusal code means and what to do next, in plain words (audit 2026-11-29: the
    /// model read `restricted_file` alone and tried other names for several slow turns). None for a
    /// code that needs no sentence.
    pub fn write_refusal_detail(&self, reason: &str, open: bool) -> Option<String> {
        let cfg = self.cfg();
        Some(match reason {
            // At the open level only the tool folders are refused (paths::open_parts): the sentence
            // says that and where the file goes (live test 2026-11-30: it named .env, written freely there).
            "restricted_file" if open => {
                let make = if self.a().shell { ", or make it in build/ with run_command" } else { "" };
                format!("write_file never writes in build/, node_modules/, target/, __pycache__/ or .earendel/ (the commands', the tools' and the host's folders): put the file elsewhere in the project, test data in tests/data/ or samples/{make}.")
            }
            "restricted_file" => {
                let build = if self.a().shell {
                    "a file under build/ (test data, scratch output) is made with run_command, for example mkdir -p build/data && printf 'a,b\\n' > build/data/sample.csv"
                } else {
                    "files under build/ are written by your program when it runs"
                };
                format!("write_file does not write there: build/, secret-looking names (.env, .env.local, keys, credentials.json, secrets.sh, credentials.php, .npmrc), other hidden names, node_modules, target, __pycache__ and .earendel are kept for commands and for the host. Project dotfiles such as .gitignore, .editorconfig, .eslintrc*, .github/ and .env.example are written like any source. Keep sources elsewhere in the project; {build}.")
            }
            "unsafe_path" => "Give a path relative to the project folder, such as src/main.py: no leading /, no .., no ':'.".to_string(),
            // One message carries at most this much; where the project holds larger files (past the
            // strict level, up to the sandbox's TOLERANT_MAX_FILE_BYTES) the rest goes in with apply_edit.
            "file_too_large" => format!(
                "One write carries at most {} KiB: split the file into smaller files, or write its first part and add the rest with apply_edit (past the strict level a file may grow to {} MiB).",
                cfg.ws.max_file_bytes / 1024,
                earendel_sandbox::terminal::TOLERANT_MAX_FILE_BYTES >> 20
            ),
            // Only the strict level the person chose bounds what a project holds (audit 2026-11-29).
            "source_limit" => format!(
                "At the strict terminal level a project holds at most {} files and {} KiB of sources, and this write would pass it: put generated data under build/ (it is not a source) or write fewer, larger files.",
                cfg.ws.max_files,
                cfg.ws.max_source_bytes / 1024
            ),
            "edit_version_mismatch" => "The file changed since this edit was prepared: read it again, then send the edit on its current text.".to_string(),
            "edit_file_missing" => "That file does not exist yet: create it with write_file.".to_string(),
            "project_path_alias" | "project_path_conflict" => {
                "Another file or folder already has this name in different capitals, or a file stands where this path needs a folder: use the path exactly as list_files shows it.".to_string()
            }
            "workspace_busy" => "A command is still using the project: wait for it (command_status) or stop it, then try again.".to_string(),
            "source_preservation_required" => SOURCE_READONLY_REFUSAL.to_string(),
            _ => return None,
        })
    }

    pub fn write(&self, h: &Host<'_>, plan: &Value) -> JR<Option<Value>> {
        self.write_plan(h, plan, false)
    }

    /// `host_built`: the host made the plan's content itself (notebook_edit), so one message's
    /// bounds do not apply to it ([`dj::apply_host_built_changes`]).
    fn write_plan(&self, h: &Host<'_>, plan: &Value, host_built: bool) -> JR<Option<Value>> {
        let support = self.st().support.clone();
        let cfg = self.cfg();
        let readonly = self.st().source_readonly;
        let apply = Apply { support: &support, require_source_change: false, migration_allowed: false, source_readonly: readonly, tool_loop: true };
        let applied = if host_built { dj::apply_host_built_changes(h.workspace, plan, &apply, &cfg) } else { dj::apply_plan_changes(h.workspace, plan, &apply, &cfg) };
        match applied {
            Ok(()) => {}
            Err(error) if error.is("OSError") || error.is("ValueError") => {
                let mut failure = dict(vec![("ok", json!(false)), ("reason", s(error.message()))]);
                if let Some(detail) = error.attr("plan_error") {
                    py::set(&mut failure, "detail", detail.clone());
                    // A content over the size of one file is caught by the plan's own limits.
                    if get(detail, "reason").as_str() == Some("limit_exceeded") && py::str_of(get(detail, "field")).ends_with(".content") {
                        if let Some(hint) = self.write_refusal_detail("file_too_large", h.workspace.terminal() == "open") {
                            py::set(&mut failure, "hint", s(&hint));
                        }
                    }
                } else if let Some(detail) = self.write_refusal_detail(error.message(), h.workspace.terminal() == "open") {
                    py::set(&mut failure, "detail", s(&detail));
                }
                return Ok(Some(failure));
            }
            Err(error) => return Err(error),
        }
        self.current_review(h)?; // a changed source invalidates any earlier review
        Ok(None)
    }

    pub fn live(&self, h: &Host<'_>, kind: &str, t: &str) {
        if kind == "step" {
            self.board().note(t);
        }
        if let Some(sink) = h.live_sink {
            let _ = sink.call_sync(vec![s(kind), s(t)], Map::new());
        }
    }

    fn assistant_note(&self, h: &Host<'_>, turn: i64, note: &Value) {
        let Some(body) = note.as_str().filter(|s| !s.trim().is_empty()) else { return };
        if let Some(journal) = self.journal() {
            journal.assistant_note(turn, body);
        }
        self.live(h, "assistant_note", body);
    }

    /// Every check run so far (run_check, the finish's own) passed at its latest run for its profile
    /// and path, at least one ran, and each profile the finish runs ([`Job::mandatory_checks`]) has
    /// such a run: one syntax check of one file is not the project's tests.
    pub fn checks_green(&self, h: &Host<'_>) -> JR<bool> {
        let mut latest: BTreeMap<(String, String), bool> = BTreeMap::new();
        for row in self.st().history.iter().filter(|row| get(row, "phase").as_str() == Some("check")) {
            latest.insert((py::str_or_empty(get(row, "profile")), py::str_or_empty(get(row, "path"))), py::truthy(get(row, "ok")));
        }
        if latest.is_empty() || !latest.values().all(|ok| *ok) {
            return Ok(false);
        }
        let mandatory = self.mandatory_checks(h)?;
        Ok(mandatory.iter().all(|check| {
            let profile = py::str_or_empty(get(check, "profile"));
            latest.keys().any(|(ran, _)| *ran == profile)
        }))
    }

    pub fn source_state(&self, h: &Host<'_>) -> JR<String> {
        let files = h.workspace.list_files()?;
        let mut rows = Vec::new();
        for row in py::list(&files) {
            rows.push((py::str_of(py::idx(row, "path")?), py::idx(row, "sha256")?.clone()));
        }
        rows.sort_by(|a, b| a.0.cmp(&b.0).then_with(|| py::str_of(&a.1).cmp(&py::str_of(&b.1))));
        let value = Value::Array(rows.into_iter().map(|(p, h)| json!([p, h])).collect());
        Ok(py::sha256_hex(py::dumps_default(&value)?.as_bytes()))
    }

    /// The build parts of one turn (two or more `delegate` calls with kind build, before any
    /// finish), run together up to `parallel` at a time; the turn then uses their results in order.
    async fn build_parts_together(&self, h: &Host<'_>, calls: &[Value], max_calls: usize, turn: i64) -> HashMap<usize, JR<(Value, Option<Value>)>> {
        let mut parts = Vec::new();
        let runs = calls_that_run(calls, max_calls);
        for (index, call) in calls.iter().enumerate().filter(|(i, _)| runs[*i]) {
            let function = get(call, "function");
            let name = get(function, "name").as_str().unwrap_or("");
            if name == "finish" {
                break;
            }
            if name != "delegate" || !self.a().delegate {
                continue;
            }
            let raw = if py::has(function, "arguments") { get(function, "arguments").clone() } else { json!({}) };
            if let Ok(arguments) = self.tool_arguments(name, &raw) {
                if get(&arguments, "kind").as_str() == Some("build") {
                    parts.push((index, arguments));
                }
            }
        }
        if parts.len() < 2 {
            return HashMap::new();
        }
        let cap = self.st().tl.parallel.max(1);
        // Shown while the parts run (the job's line changes again only once no subagent works). The
        // state is read first: its lock held across board() deadlocked (with_one_slot test).
        let memory_limited = self.st().tl.memory_limited;
        if let Some(line) = queued_note(parts.len(), cap, memory_limited) {
            self.board().note(line);
        }
        let futures: Vec<Fut<'_, JR<(Value, Option<Value>)>>> =
            parts.iter().map(|(_, arguments)| self.guarded_call(h, "delegate", arguments, turn)).map(|f| Box::pin(f) as Fut<'_, _>).collect();
        let started = monotonic();
        let timed = crate::developer_builder::run_bounded_timed(futures, cap).await;
        let ran: Vec<f64> = timed.iter().map(|(_, seconds)| *seconds).collect();
        if let Some(waited) = crate::developer_builder::waiting_seconds(monotonic() - started, &ran, cap) {
            self.extend_deadline(waited);
        }
        let results = timed.into_iter().map(|(result, _)| result);
        parts.into_iter().map(|(index, _)| index).zip(results).collect()
    }

    /// Loop breaker (2026-10-20): 13 of 15 unfinished runs repeated one call, or toggled two
    /// edits, for dozens of turns. A call identical to an earlier one on the same source cannot
    /// give new information, so it is not run; an edit that restores an earlier source is named.
    /// Counts the call and, every [`PLAN_REMINDER_CALLS`] calls without a plan update, adds the plan
    /// to its result ([`plan_reminder`]).
    pub fn remind_plan(&self, name: &str, result: &mut Value) {
        let reminder = self.tl(|t| {
            if name == "update_plan" {
                t.calls_since_plan = 0;
                return None;
            }
            t.calls_since_plan += 1;
            let reminder = plan_reminder(&t.plan, t.calls_since_plan);
            if reminder.is_some() {
                t.calls_since_plan = 0;
            }
            reminder
        });
        if let (Some(reminder), true) = (reminder, py::is_dict(result)) {
            py::set(result, "plan_reminder", s(&reminder));
        }
    }

    pub async fn guarded_call(&self, h: &Host<'_>, name: &str, arguments: &Value, turn: i64) -> JR<(Value, Option<Value>)> {
        let mut outcome = self.guarded_call_inner(h, name, arguments, turn).await;
        if let Ok((result, _)) = &mut outcome {
            self.remind_plan(name, result);
        }
        outcome
    }

    async fn guarded_call_inner(&self, h: &Host<'_>, name: &str, arguments: &Value, turn: i64) -> JR<(Value, Option<Value>)> {
        let Some(journal) = self.journal() else {
            self.board().step(name, arguments, None);
            return self.guarded_call_unjournaled(h, name, arguments, turn, None).await;
        };
        // The action journal (journal.rs): the intent is durable before the tool runs; the files
        // it changed, the checks it ran and its result right after. The call itself is unchanged.
        let effect = crate::journal::effect(name);
        let manifest = || if effect == "none" { None } else { crate::journal::manifest_of(h.workspace).ok() };
        let before = manifest();
        let rows = self.st().history.len();
        let call = journal.intent(turn, name, arguments);
        self.board().step(name, arguments, Some(journal.last_seq()));
        // The live row's id: helpers' journals number their calls the same way.
        let step_id = format!("{}:{}", journal.job_id(), call.call_id);
        let outcome = self.guarded_call_unjournaled(h, name, arguments, turn, Some(&step_id)).await;
        let after = manifest();
        let added: Vec<Value> = self.st().history.iter().skip(rows).cloned().collect();
        for row in &added {
            journal.check(Some(&call.call_id), row);
        }
        let shown = match &outcome {
            Ok((result, _)) => result.clone(),
            Err(error) => dict(vec![("ok", json!(false)), ("reason", s(&format!("error:{}", error.type_name())))]),
        };
        // Files change while a background command runs (audit 2026-11-29): a write's changes are its
        // own path's, never a file that program changed during the call.
        let (before, after) = match (effect, self.background_running()) {
            ("files", Some(_)) => {
                let path = py::str_of(get(arguments, "path"));
                let only = |m: Option<crate::journal::Manifest>| m.map(|m| m.into_iter().filter(|(p, _)| *p == path).collect::<crate::journal::Manifest>());
                (only(before), only(after))
            }
            _ => (before, after),
        };
        let changes = journal.result(&call, &shown, before.as_ref(), after.as_ref());
        // The call's step in the chat gets its diff, from the journal's copies before and after.
        if let (Some(sink), false) = (h.live_sink, changes.is_empty()) {
            let files = journal.call_diff(&changes, STEP_DIFF_BYTES);
            let _ = sink.call_sync(vec![s("diff"), json!({"call_id": step_id, "files": files})], Map::new());
        }
        outcome
    }

    /// A run that failed with the same output as an earlier failed run of the same call, apart from
    /// its numbers, after the files changed: the note names that turn and, when the output shows a
    /// wait, what did not come ([`waited_note`]). Collaudo 2026-11-25: `node_test` failed three times
    /// in 150 s with one output while the model edited the test file each time.
    fn note_same_failure(&self, name: &str, key: &(String, String), result: &Value, turn: i64) -> Option<String> {
        if name != "run_check" && name != "run_command" {
            return None;
        }
        if py::truthy(get(result, "ok")) {
            self.tl(|t| t.failures_seen.remove(key));
            return None;
        }
        let output = format!("{}\n{}", py::str_or_empty(get(result, "stdout")), py::str_or_empty(get(result, "stderr")));
        let signature = failure_signature(&output);
        if signature.is_empty() {
            return None;
        }
        let earlier = self.tl(|t| {
            let entry = t.failures_seen.entry(key.clone()).or_insert((signature.clone(), turn));
            if entry.0 != signature {
                *entry = (signature.clone(), turn);
            }
            entry.1
        });
        if earlier >= turn {
            return None;
        }
        let waited = waited_note(&output).map(|w| format!(" {w}")).unwrap_or_default();
        Some(format!("Same failure as your run in turn {earlier}: the output is identical apart from its numbers, so the changes since then did not reach the cause.{waited}"))
    }

    async fn guarded_call_unjournaled(&self, h: &Host<'_>, name: &str, arguments: &Value, turn: i64, call_id: Option<&str>) -> JR<(Value, Option<Value>)> {
        if self.run_only() && (crate::journal::effect(name) == "files" || name == "delegate") {
            // Audit 2026-11-29: the word lists that read a request as run-only are a hint, not a gate.
            // The first write is refused with the reason; the model that sends one again is believed,
            // the job works as a project from then on, and the delivery says files were changed.
            if self.tl(|t| t.run_only_refused) {
                self.tl(|t| t.run_only_lifted = true);
                self.history_push(dict(vec![("step", json!(turn)), ("phase", s("run_only_lifted")), ("tool", s(name))]));
                self.delivery_note(earendel_i18n::pick(
                    "la richiesta sembrava solo da eseguire o controllare, ma Arc ha cambiato dei file del progetto: sono elencati qui",
                    "the request read as only running or checking the project, but Arc changed files of it: they are listed here",
                ).to_string());
            } else {
                self.tl(|t| t.run_only_refused = true);
                self.history_push(dict(vec![("step", json!(turn)), ("phase", s("run_only")), ("tool", s(name)), ("ok", json!(false))]));
                return Ok((dict(vec![("ok", json!(false)), ("reason", Reason::RunOnly.value()), ("detail", s(dt::RUN_ONLY_REFUSAL))]), None));
            }
        }
        if self.st().source_readonly && (crate::journal::effect(name) == "files" || name == "delegate") {
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("source_readonly")), ("tool", s(name)), ("ok", json!(false))]));
            return Ok((dict(vec![("ok", json!(false)), ("reason", s("source_preservation_required")), ("detail", s(SOURCE_READONLY_REFUSAL))]), None));
        }
        let key = (name.to_string(), arguments_key(arguments)?);
        let state = self.source_state(h)?;
        // A background command that started, stopped or ended changes what a call meets, like a
        // command that succeeded: the check refused beside it runs once it is over.
        // (Two separate locks: `st()` is not reentrant.)
        let background = |job: &Job| {
            let running = if job.background_running().is_some() { "+" } else { "" };
            let ids = job.st().tl.background_ids;
            format!("{ids}{running}")
        };
        let met = |files: &str, outside: u64, background: &str| format!("{files}:{outside}:{background}");
        let background_before = background(self);
        let outside_before = self.st().tl.outside_changes;
        let state_met = met(&state, outside_before, &background_before);
        let seen = self.st().tl.calls_seen.get(&key).cloned();
        // command_status answers with what was printed since the last read: the same call is a new
        // question every time, never a repeat.
        if name != "finish" && name != dt::COMMAND_STATUS {
            if let Some((seen_state, seen_turn, short)) = &seen {
                if *seen_state == state_met {
                    self.history_push(dict(vec![("step", json!(turn)), ("phase", s("repeat")), ("tool", s(name)), ("of_turn", json!(seen_turn))]));
                    if name == "update_plan" {
                        // e5: 39 identical plans answered `repeated_call`, which reads as an error to fix
                        // by calling again. The plan is simply unchanged.
                        return Ok((dict(vec![
                            ("ok", json!(true)),
                            ("unchanged", json!(true)),
                            ("detail", s(&format!("The plan is already this since turn {seen_turn}. Do the step marked doing now with its own tool; update the plan only when a step's status changes."))),
                        ]), None));
                    }
                    // An edit or a write that succeeded and is sent again (i4 on 83bc1000: the same
                    // applied edit eight times): the answer says it is done, not that it «would give
                    // the same result».
                    if matches!(name, "apply_edit" | "write_file") && short.contains("\"ok\": true") {
                        let path = py::str_or_empty(get(arguments, "path"));
                        return Ok((dict(vec![
                            ("ok", json!(false)),
                            ("reason", s("repeated_call")),
                            ("detail", s(&format!("Already done in turn {seen_turn}: {path} contains this change now. Do not send it again. Go on to the next step: run the program to see the change, or finish."))),
                        ]), None));
                    }
                    // A read sent again (audit 2026-11-29): the view shortens earlier results and the
                    // host says «read files again», so the content comes back, marked unchanged; the
                    // turn still counts as one that changed nothing.
                    // A recording too: its transcript is kept after the first read (read_media's cache),
                    // so reading it again costs nothing.
                    if matches!(name, "read_file" | "list_files" | "read_skill") || name == crate::search_files::NAME {
                        if let (Some(mut again), _) = self.call_tool(h, name, arguments, turn).await? {
                            if py::truthy(get(&again, "ok")) {
                                py::set(&mut again, "unchanged", json!(true));
                                py::set(&mut again, "detail", s(&format!("Same as your call in turn {seen_turn}: nothing changed since. Here it is again; go on with the next step.")));
                                return Ok((again, None));
                            }
                        }
                    }
                    // Collaudo 2026-11-25: the refusal carried only {ok, exit_code}; two of its three
                    // refusals in the server job came after 44-51 s of generation each.
                    let earlier = self.st().tl.earlier_results.get(&key).cloned();
                    let shown = earlier.as_ref().is_some_and(|e| py::has(e, "stdout") || py::has(e, "stderr"));
                    let where_ = if shown { ", its output is in `earlier`" } else { "" };
                    let mut refusal = dict(vec![
                        ("ok", json!(false)),
                        ("reason", Reason::RepeatedCall.value()),
                        ("detail", s(&format!("Identical to your call in turn {seen_turn}, and nothing changed since (no file, no command that succeeded): it would give the same result ({short}){where_}. Change the code or do something different."))),
                    ]);
                    if let (Some(earlier), true) = (earlier, shown) {
                        py::set(&mut refusal, "earlier", earlier);
                    }
                    if name == "apply_edit" {
                        let path = py::str_or_empty(get(arguments, "path"));
                        // The same edit sent again after it missed is a second miss (i4: one miss, then
                        // the same call three times).
                        if self.st().tl.edit_misses.get(&path).copied().unwrap_or(0) >= 1 {
                            self.tl(|t| {
                                *t.edit_misses.entry(path.clone()).or_insert(0) += 1;
                                t.edit_refusals.insert(path.clone(), LONG_REWRITE_REFUSALS);
                            });
                            py::set(&mut refusal, "way_out", s(&format!(
                                "This edit of {path} did not match its text and still does not. Quote a short old, one to three lines copied exactly from read_file, or write the whole corrected file with write_file: it is accepted now."
                            )));
                        }
                    }
                    return Ok((refusal, None));
                }
            }
        }
        self.tl(|t| {
            t.states_seen.entry(state.clone()).or_insert(turn);
            let count = t.tool_counts.get(name).and_then(Value::as_i64).unwrap_or(0);
            t.tool_counts.insert(name.into(), json!(count + 1));
        });
        let changes = ["write_file", "apply_edit", "notebook_edit", "delete_file"].contains(&name);
        let before_change = if changes { Some(self.source_snapshot(h)?) } else { None };
        let started = monotonic();
        let in_flight = self.begin_in_flight(name, arguments);
        let called = self.call_tool(h, name, arguments, turn).await;
        drop(in_flight);
        let (result, final_) = called?;
        let mut result = match result {
            Some(result) => result,
            None => {
                let f = final_.clone().unwrap_or(Value::Null);
                dict(vec![("ok", json!(false)), ("reason", get(&f, "reason").clone()), ("detail", get(&f, "detail").clone())])
            }
        };
        if let Some(sink) = h.live_sink {
            let mut row = dt::step_row(name, arguments, &result, monotonic() - started);
            if let Some(call_id) = call_id {
                py::set(&mut row, "call_id", s(call_id));
            }
            let _ = sink.call_sync(vec![s("call"), row], Map::new());
        }
        let after = self.source_state(h)?;
        if changes && after != state {
            self.tl(|t| t.previous_sources = before_change);
        }
        let mut short_map = Map::new();
        for k in ["ok", "reason", "exit_code"] {
            if py::has(&result, k) {
                short_map.insert(k.into(), result[k].clone());
            }
        }
        let short = py::dumps_default(&Value::Object(short_map))?;
        if let Some(note) = self.note_same_failure(name, &key, &result, turn) {
            result = py::merge(&result, &dict(vec![("same_failure", s(&note))]));
        }
        if matches!(name, "run_check" | "run_command") && !py::truthy(get(&result, "ok")) {
            let output = format!("{}\n{}", py::str_or_empty(get(&result, "stdout")), py::str_or_empty(get(&result, "stderr")));
            if let Some(note) = (h.workspace.terminal() != "open").then(|| listen_note(&output)).flatten() {
                result = py::merge(&result, &dict(vec![("sandbox", s(note))]));
            }
            if let Some(note) = still_open_note(&output, py::truthy(get(&result, "timed_out")), get(&result, "reason").as_str()) {
                result = py::merge(&result, &dict(vec![("still_open", s(&note))]));
            }
        }
        let earlier = earlier_of(&result);
        let changed_outside = matches!(name, "run_command" | "install_package") && py::truthy(get(&result, "ok"));
        let background_now = background(self);
        // Not kept as «seen», so the same call runs when it comes again: a refusal that asks for the
        // call again or that only a count ends (the model's second word stands), a poll, and a command
        // that failed beside a background command (a server still starting answers the next try).
        let invited = get(&result, "reason").as_str().is_some_and(|r| RETRY_INVITED.contains(&r));
        let beside = name == "run_command" && !py::truthy(get(&result, "ok")) && get(&result, "reason").is_null() && self.background_running().is_some();
        // A run stopped at its time limit may be tried once more (an incremental build goes on from
        // where it stopped); a second stop is kept, so a real hang is not run forever.
        let timed_out = py::truthy(get(&result, "timed_out")) && self.tl(|t| t.timed_out_retried.insert(key.clone()));
        // A run moved to the background is still running: the same command may be run again later.
        let moved = py::truthy(get(&result, "moved_to_background"));
        let forget = name == dt::COMMAND_STATUS || invited || beside || timed_out || moved;
        self.tl(|t| {
            if changed_outside {
                t.outside_changes += 1;
            }
            if forget {
                t.calls_seen.remove(&key);
                t.earlier_results.remove(&key);
            } else {
                t.earlier_results.insert(key.clone(), earlier);
                t.calls_seen.insert(key, (met(&after, t.outside_changes, &background_now), turn, short));
            }
        });
        if name == "run_check" {
            if py::truthy(get(&result, "ok")) {
                self.tl(|t| t.failing_checks = 0);
            } else {
                let failing = self.tl(|t| {
                    t.failing_checks += 1;
                    t.failing_checks
                });
                if failing % 3 == 0 {
                    result = py::merge(&result, &dict(vec![(
                        "reflect",
                        s(&format!("Checks have now failed {failing} times in a row. Stop editing for one turn: list 3 to 5 different possible causes of this failure, check the likeliest by reading the code or running the program on a small input, then change one thing. If a test itself may be wrong, compare it with the request, not with your code.")),
                    )]));
                }
            }
        }
        if (name == "write_file" || name == "apply_edit") && py::truthy(get(&result, "ok")) && !h.cancel.is_set() {
            if let Some(found) = self.write_diagnostics(h, &py::str_of(get(arguments, "path"))).await? {
                result = py::merge(&result, &dict(vec![("diagnostics", found)]));
            }
        }
        if (name == "write_file" || name == "apply_edit") && py::truthy(get(&result, "ok")) && after != state && self.script_only() && !h.cancel.is_set() {
            if let Some(rerun) = self.run_after_edit(h).await? {
                result = py::merge(&result, &dict(vec![("program_after_edit", rerun)]));
            }
        }
        if after != state {
            let earlier = self.st().tl.states_seen.get(&after).copied();
            if let Some(earlier) = earlier.filter(|e| *e < turn) {
                result = py::merge(&result, &dict(vec![(
                    "note",
                    s(&format!("The project files are now exactly as they were in turn {earlier}: this change undoes your later changes. Decide what the real cause of the failure is before editing again.")),
                )]));
            }
            self.tl(|t| {
                t.states_seen.entry(after.clone()).or_insert(turn);
            });
        }
        Ok((result, final_))
    }

    /// Returns (result, final_job_result_or_None).
    pub async fn call_tool(&self, h: &Host<'_>, name: &str, arguments: &Value, turn: i64) -> JR<(Option<Value>, Option<Value>)> {
        if let Some(refusal) = self.rewrite_during_rework(h, name, arguments, turn) {
            return Ok((Some(refusal), None));
        }
        if let Some(refusal) = self.second_implementation(h, name, arguments, turn) {
            return Ok((Some(refusal), None));
        }
        let out = self.call_tool_as(h, name, arguments, turn, true).await?;
        if name == "write_file" && out.0.as_ref().is_some_and(|r| py::truthy(get(r, "ok"))) {
            let path = py::str_or_empty(get(arguments, "path"));
            self.tl(|t| {
                t.written_files.insert(path);
            });
        }
        Ok(out)
    }

    /// [`Self::call_tool`] for a helper (a builder part, a subagent): a part rewrites the files it was
    /// given, so only Arc's own calls get the rewrite rule.
    pub async fn call_tool_for_helper(&self, h: &Host<'_>, name: &str, arguments: &Value, turn: i64) -> JR<(Option<Value>, Option<Value>)> {
        self.call_tool_as(h, name, arguments, turn, false).await
    }

    /// The tools themselves; `own`: Arc's own call rather than a helper's.
    async fn call_tool_as(&self, h: &Host<'_>, name: &str, arguments: &Value, turn: i64, own: bool) -> JR<(Option<Value>, Option<Value>)> {
        if dt::is_web_tool(name) {
            return Ok((Some(self.web_tool(h, name, arguments).await?), None));
        }
        if name == crate::connector_tool::NAME {
            return Ok((Some(self.connector_tool(h, arguments, turn).await?), None));
        }
        if name == crate::connector_tool::WRITE_NAME {
            return Ok((Some(self.connector_write(h, arguments, turn).await?), None));
        }
        if name == crate::person_questions::NAME {
            return Ok((Some(self.ask_person(h, arguments, turn).await?), None));
        }
        let rows = h.workspace.list_files()?;
        let mut paths: Vec<(String, Value)> = Vec::new();
        for row in py::list(&rows) {
            let path = py::str_of(py::idx(row, "path")?);
            match paths.iter_mut().find(|(p, _)| *p == path) {
                Some(slot) => slot.1 = row.clone(),
                None => paths.push((path, row.clone())),
            }
        }
        let find = |p: &str| paths.iter().find(|(k, _)| k == p).map(|(_, r)| r.clone());
        let sorted_paths = || {
            let mut v: Vec<String> = paths.iter().map(|(p, _)| p.clone()).collect();
            v.sort();
            json!(listed_paths(v))
        };
        let arg = |k: &str| get(arguments, k).clone();
        let support = self.st().support.clone();
        // arguments.get('on', 'current'), read only by run_check and run_command (after delete_file).
        let on = if py::has(arguments, "on") { py::str_of(&arg("on")) } else { "current".to_string() };
        match name {
            "list_files" => {
                let files: Vec<Value> = paths
                    .iter()
                    .map(|(p, r)| {
                        let mut item = dict(vec![("path", s(p)), ("bytes", get(r, "bytes").clone()), ("sha256", get(r, "sha256").clone())]);
                        if py::truthy(&support) && support["path"].as_str() == Some(p.as_str()) {
                            py::set(&mut item, "read_only", json!(true));
                        }
                        item
                    })
                    .collect();
                if files.len() > LISTED {
                    let mask = listed_mask(&paths.iter().map(|(p, _)| p.as_str()).collect::<Vec<_>>());
                    let more = files.len() - LISTED;
                    let shown: Vec<Value> = files.into_iter().zip(mask).filter_map(|(f, keep)| keep.then_some(f)).collect();
                    return Ok((Some(dict(vec![("ok", json!(true)), ("files", Value::Array(shown)), ("more", json!(more)), ("detail", s(&more_note(more)))])), None));
                }
                return Ok((Some(dict(vec![("ok", json!(true)), ("files", Value::Array(files))])), None));
            }
            crate::search_files::NAME => {
                let (pattern, glob) = (py::str_or_empty(&arg("pattern")), py::str_or_empty(&arg("glob")));
                let mut files = Vec::new();
                for (path, _) in &paths {
                    // Only a glob: no file is read. A file that is not text counts as skipped.
                    let text = if pattern.is_empty() { None } else { h.workspace.read_file(&s(path)).ok().and_then(|c| py::text_of(&c)) };
                    files.push((path.clone(), text));
                }
                return Ok((Some(crate::search_files::search(&files, &pattern, &glob)), None));
            }
            "read_file" => {
                let path = arg("path");
                if let Some(kind) = earendel_media::Kind::of(&py::str_of(&path)) {
                    let shown = py::str_of(&path);
                    let listed = find(&shown).is_some();
                    return Ok((Some(self.read_media(h, &shown, kind, &arg("page"), listed).await?), None));
                }
                let Some(row) = find(&py::str_of(&path)) else {
                    if let Some(read) = self.read_input(&py::str_of(&path), &arg("page")).await {
                        return Ok((Some(read), None));
                    }
                    // A file the project holds that is no source (not text, or larger than one
                    // source): it exists, and commands read it in parts (audit 2026-11-29).
                    let shown = py::str_of(&path);
                    if let Some(other) = py::list(&h.workspace.list_other_files().unwrap_or(Value::Null)).iter().find(|r| py::str_of(get(r, "path")) == shown) {
                        let detail = format!(
                            "{shown} exists ({} bytes) but is not a source read_file shows: it is not UTF-8 text, or larger than {} MiB. Read parts of it with run_command: head -c 2000, sed -n '1,80p', grep -n 'word'.",
                            get(other, "bytes"),
                            earendel_sandbox::terminal::TOLERANT_MAX_FILE_BYTES >> 20
                        );
                        return Ok((Some(dict(vec![("ok", json!(false)), ("reason", s("not_a_source")), ("path", path.clone()), ("detail", s(&detail))])), None));
                    }
                    return Ok((Some(dict(vec![("ok", json!(false)), ("reason", Reason::FileMissing.value()), ("files", sorted_paths())])), None));
                };
                let content = h.workspace.read_file(&path)?;
                let t = py::text_of(&content).unwrap_or_default();
                let limit = self.tcfg().read_limit_bytes;
                if py::has(arguments, "from_line") || py::has(arguments, "lines") {
                    let (from, lines) = (py::str_or_empty(&arg("from_line")), py::str_or_empty(&arg("lines")));
                    return Ok((Some(dt::read_lines(&path, get(&row, "sha256"), &t, &from, &lines, limit)), None));
                }
                let mut out = dict(vec![("ok", json!(true)), ("path", path.clone()), ("sha256", get(&row, "sha256").clone()), ("content", s(&dt::excerpt(&t, limit)))]);
                if py::encode(&content)?.len() > limit {
                    py::set(&mut out, "truncated", json!(true));
                    py::set(&mut out, "note", s("The middle of the file is left out: read it with from_line, or find the lines with search_files."));
                }
                return Ok((Some(out), None));
            }
            _ => {}
        }
        if name == "write_file" || name == "apply_edit" {
            let candidate = if py::truthy(&arg("content")) { arg("content") } else if py::truthy(&arg("new")) { arg("new") } else { s("") };
            if dt::elided_marker(&py::str_of(&candidate)) {
                // 2026-10-20 native test: the model copied the history placeholder "[10264 bytes
                // elided]" into a source file. Shortened history is never content.
                return Ok((
                    Some(dict(vec![
                        ("ok", json!(false)),
                        ("reason", Reason::PlaceholderContent.value()),
                        ("path", arg("path")),
                        ("detail", s("The text \"[N bytes elided]\" only marks an earlier call that was shortened in your history; it is not file content. Read the file with read_file and write the real, complete content.")),
                    ])),
                    None,
                ));
            }
        }
        match name {
            "write_file" => {
                let (path, content) = (arg("path"), arg("content"));
                let before = find(&py::str_of(&path)).map(|r| get(&r, "sha256").clone()).unwrap_or(Value::Null);
                let after = py::sha_text(&content)?;
                if py::eq(&before, &s(&after)) {
                    return Ok((Some(dict(vec![("ok", json!(false)), ("reason", Reason::NoChange.value()), ("path", path), ("detail", s("The file already has exactly this content."))])), None));
                }
                let plan = dict(vec![("files", json!([{"path": path.clone(), "content": content.clone()}])), ("checks", json!([])), ("finish", json!(false)), ("summary", s(""))]);
                if let Some(failure) = self.write(h, &plan)? {
                    return Ok((Some(failure), None));
                }
                Ok((
                    Some(dict(vec![
                        ("ok", json!(true)),
                        ("path", path),
                        ("bytes", json!(py::encode(&content)?.len())),
                        ("sha256", s(&after)),
                        ("changed", json!(!py::eq(&before, &s(&after)))),
                    ])),
                    None,
                ))
            }
            "apply_edit" => {
                let path = arg("path");
                let Some(row) = find(&py::str_of(&path)) else {
                    return Ok((Some(dict(vec![("ok", json!(false)), ("reason", Reason::EditFileMissing.value()), ("files", sorted_paths())])), None));
                };
                if py::eq(&arg("old"), &arg("new")) {
                    return Ok((Some(dict(vec![("ok", json!(false)), ("reason", Reason::NoChange.value()), ("path", path), ("detail", s("old and new are identical: the edit would change nothing."))])), None));
                }
                let plan = dict(vec![
                    ("files", json!([])),
                    ("edits", json!([{"path": path.clone(), "before_sha256": get(&row, "sha256").clone(), "old": arg("old"), "new": arg("new")}])),
                    ("checks", json!([])),
                    ("finish", json!(false)),
                    ("summary", s("")),
                ]);
                if let Some(mut failure) = self.write(h, &plan)? {
                    let current = h.workspace.read_file(&path)?;
                    let closest = dt::closest_fragment(&py::str_of(&current), &py::str_of(&arg("old")), 1);
                    let missed = py::dumps_default(&failure)?.contains("missing");
                    if !closest.is_empty() && missed {
                        failure = py::merge(&failure, &dict(vec![
                            ("did_you_mean", s(&closest)),
                            ("detail", s("old does not occur in the file. These are the actual lines that look most like it: copy old exactly from them.")),
                        ]));
                    }
                    if missed {
                        // Two misses on a file: the model cannot quote it. The whole rewrite is then the
                        // way out and is taken at once (rewrite_during_rework reads edit_refusals).
                        let shown = py::str_of(&path);
                        let misses = self.tl(|t| {
                            let n = t.edit_misses.entry(shown.clone()).or_insert(0);
                            *n += 1;
                            *n
                        });
                        // One miss is enough to take the whole rewrite next: refusing it cost 148 s of
                        // generation on Qwen3.6 35B (i5 on 83bc1000), and the model then deleted the file.
                        self.tl(|t| {
                            t.edit_refusals.insert(shown.clone(), LONG_REWRITE_REFUSALS);
                        });
                        if misses >= 2 {
                            failure = py::merge(&failure, &dict(vec![("way_out", s(&format!(
                                "{misses} edits of {shown} did not match its text. Do not send the same edit again. Either quote a short old, one to three lines copied exactly from did_you_mean or from read_file, or write the whole corrected file with write_file: it is accepted now."
                            )))]));
                        }
                    }
                    return Ok((Some(failure), None));
                }
                let t = h.workspace.read_file(&path)?;
                let bytes = py::encode(&t)?;
                Ok((Some(dict(vec![("ok", json!(true)), ("path", path), ("bytes", json!(bytes.len())), ("sha256", s(&py::sha256_hex(&bytes)))])), None))
            }
            "run_command" if py::str_or_empty(&arg("background")) == "true" => {
                let stdin = if py::has(arguments, "stdin") { arg("stdin") } else { Value::Null };
                Ok((Some(self.start_background(h, &py::str_of(&arg("command")), turn, &stdin).await?), None))
            }
            "run_check" | "run_command" | "try_input_variants" | "observe_app" | "check_web"
                if self.background_running().is_some()
                    && !(name == "run_command" && self.a().shell && !dt::runs_app(&py::str_of(&arg("command"))))
                    // The page the background command serves, on its own port (review 2026-11-29).
                    && !(name == "check_web" && earendel_sandbox::web::loopback_port(&py::str_or_empty(&arg("path"))).is_some()) =>
            {
                let id = self.background_running().unwrap_or(0);
                let web = if name == "check_web" && h.workspace.terminal() == "open" { " Use run_command with curl at the service address, or stop the service and check its project HTML." } else if name == "check_web" { " check_web can open the page it serves: path http://127.0.0.1:PORT/ on one of its ports." } else { "" };
                Ok((Some(dict(vec![
                    ("ok", json!(false)),
                    ("reason", Reason::BackgroundRunning.value()),
                    ("id", json!(id)),
                    ("detail", s(&format!("Background command {id} is still running; only run_command can run beside it: read it with command_status, or stop it with command_status stop=\"true\".{web}"))),
                ])), None))
            }
            dt::COMMAND_STATUS => {
                let stop = py::str_or_empty(&arg("stop")) == "true";
                Ok((Some(self.command_status(h, &py::str_or_empty(&arg("id")), stop)), None))
            }
            "delete_file" => Ok((Some(self.delete_file(h, &arg("path"), turn)?), None)),
            crate::notebook_edit::NAME => {
                let path = arg("path");
                let shown = py::str_of(&path);
                if !shown.to_lowercase().ends_with(".ipynb") {
                    return Ok((Some(dict(vec![("ok", json!(false)), ("reason", Reason::NotANotebook.value()), ("detail", s("notebook_edit changes .ipynb files; use apply_edit for other files."))])), None));
                }
                if find(&shown).is_none() {
                    return Ok((Some(dict(vec![("ok", json!(false)), ("reason", Reason::EditFileMissing.value()), ("files", sorted_paths())])), None));
                }
                let current = py::text_of(&h.workspace.read_file(&path)?).unwrap_or_default();
                let opt = |k: &str| if py::has(arguments, k) { Some(py::str_or_empty(&arg(k))) } else { None };
                let id = earendel_sandbox::exec::uuid4_hex();
                let changed = match crate::notebook_edit::edit(&current, &py::str_or_empty(&arg("cell")), &py::str_or_empty(&arg("mode")), opt("source").as_deref(), opt("cell_type").as_deref(), &id[..8]) {
                    Ok(text) => text,
                    Err((reason, detail)) => return Ok((Some(dict(vec![("ok", json!(false)), ("reason", s(reason)), ("detail", s(&detail))])), None)),
                };
                if dt::elided_marker(&changed) {
                    return Ok((Some(dict(vec![("ok", json!(false)), ("reason", Reason::PlaceholderContent.value()), ("path", path)])), None));
                }
                let plan = dict(vec![("files", json!([{"path": path.clone(), "content": changed.clone()}])), ("checks", json!([])), ("finish", json!(false)), ("summary", s(""))]);
                if let Some(mut failure) = self.write_plan(h, &plan, true)? {
                    if failure["reason"] == "file_too_large" {
                        // Only the strict level's per-file size reaches here; the general words
                        // (split the file, grow it with apply_edit) do not fit a notebook.
                        let detail = format!(
                            "With this change the notebook would pass the {} KiB one file may hold at the strict terminal level: keep the cell smaller, clear large outputs, or split the notebook in two.",
                            self.cfg().ws.max_file_bytes / 1024
                        );
                        py::set(&mut failure, "detail", s(&detail));
                    }
                    return Ok((Some(failure), None));
                }
                let notebook: Value = serde_json::from_str(&changed).unwrap_or(Value::Null);
                let mut out = dict(vec![("ok", json!(true)), ("path", path), ("sha256", s(&py::sha_text(&s(&changed))?))]);
                if let Some(m) = crate::notebook_edit::summary(&notebook).as_object() {
                    for (k, v) in m {
                        py::set(&mut out, k, v.clone());
                    }
                }
                Ok((Some(out), None))
            }
            dt::QUERY_TABLE => {
                let path = py::str_or_empty(&arg("path"));
                let listed = find(&path).is_some();
                Ok((Some(self.query_table(h, &path, &py::str_or_empty(&arg("sql")), &py::str_or_empty(&arg("limit")), listed).await?), None))
            }
            dt::VIEW_IMAGE => Ok((Some(self.view_image(h, &py::str_or_empty(&arg("path")), &py::str_or_empty(&arg("question"))).await?), None)),
            "run_check" | "run_command" if !(on == "current" || on == "previous") => {
                Ok((Some(dict(vec![("ok", json!(false)), ("reason", Reason::InvalidOn.value()), ("allowed", json!(["current", "previous"]))])), None))
            }
            "run_check" => {
                let check = dict(vec![("profile", arg("profile")), ("path", if py::has(arguments, "path") { arg("path") } else { s("") })]);
                // An imported project's recipe steps (build, test) run through the same tool.
                let recipe_step = arg("profile").as_str() == Some(crate::developer_job::RECIPE_PROFILE)
                    && h.workspace.read_recipe()?.is_some_and(|r| r["commands"].get(py::str_of(&check["path"])).is_some());
                if !recipe_step && !arg("profile").as_str().is_some_and(|p| dt::TOOL_PROFILES.contains(&p)) {
                    return Ok((Some(dict(vec![("ok", json!(false)), ("reason", Reason::UnsupportedProfile.value()), ("allowed", json!(dt::TOOL_PROFILES))])), None));
                }
                if on == "previous" {
                    let profile = py::str_of(&arg("profile"));
                    if !(profile.ends_with("_test") || profile.ends_with("_check")) {
                        // A build on the old files would leave build/app older than the source.
                        return Ok((Some(dict(vec![("ok", json!(false)), ("reason", Reason::PreviousOnlyForTestsAndCommands.value())])), None));
                    }
                    let shown = self
                        .on_previous(h, turn, || self.run_one_check(h, &check, turn, "previous"), |row| self.check_feedback(h, &check, &row))
                        .await?;
                    return Ok((Some(shown), None));
                }
                self.progress_event(h, Some("check"), true, vec![("checks_started", self.bump("checks_started"))]);
                let row = self.run_one_check(h, &check, turn, "actor").await?;
                let what = format!("{} {}", py::str_of(&check["profile"]), py::str_of(&check["path"])).trim().to_string();
                self.note_ran(&what, &what, &row);
                Ok((Some(self.check_feedback(h, &check, &row)?), None))
            }
            "run_command" => {
                let stdin = if py::has(arguments, "stdin") { arg("stdin") } else { Value::Null };
                let command = py::str_of(&arg("command"));
                if on == "previous" {
                    if dt::runs_app(&command) {
                        return Ok((
                            Some(dict(vec![
                                ("ok", json!(false)),
                                ("reason", Reason::PreviousOnlyForTestsAndCommands.value()),
                                ("detail", s("build/app is built from the current files; use run_check rust_test with on=previous to run tests on the old code.")),
                            ])),
                            None,
                        ));
                    }
                    let shown = self.on_previous(h, turn, || self.run_command_with(h, &command, turn, &stdin, false, false), Ok).await?;
                    return Ok((Some(shown), None));
                }
                let shown = self.run_command(h, &command, turn, &stdin, own).await?;
                if py::truthy(get(&shown, "moved_to_background")) {
                    // Still running: what ran is told when it ends (command_status), not now.
                    return Ok((Some(shown), None));
                }
                // The model's own comments are not what ran; a command of comments only is no fact.
                let ran = dt::without_comments(&command);
                if !ran.is_empty() {
                    self.note_ran(&ran_key(&ran), &ran, &shown);
                }
                Ok((Some(shown), None))
            }
            "try_input_variants" => {
                let how = if py::has(arguments, "how") { py::str_of(&arg("how")) } else { "file".into() };
                Ok((Some(self.try_input_variants(h, &py::str_of(&arg("command")), &arg("input"), &how, turn).await?), None))
            }
            "check_web" => {
                let steps = if py::has(arguments, "steps") { arg("steps") } else { json!([]) };
                let path = if py::has(arguments, "path") { arg("path") } else { s("") };
                let shown = self.check_web(h, &steps, &path).await?;
                let page = if py::truthy(&path) { py::str_of(&path) } else { py::str_or_empty(get(&shown, "path")) };
                self.note_ran(&format!("check_web {page}"), &format!("check_web {page}").trim().to_string(), &shown);
                Ok((Some(shown), None))
            }
            "observe_app" => {
                let opt = |k: &str| if py::has(arguments, k) { arg(k) } else { s("") };
                Ok((Some(self.observe_app(h, &opt("seconds"), &opt("keys"), &opt("screen"), &opt("screen_after"), turn).await?), None))
            }
            "update_plan" => {
                let (plan, note) = match checked_plan(&arg("steps")) {
                    Ok(checked) => checked,
                    Err(detail) => return Ok((Some(dict(vec![("ok", json!(false)), ("reason", s("invalid_plan")), ("detail", s(detail))])), None)),
                };
                // The exchange this turn adds holds the plan (add_exchange runs after the calls).
                let revision = self.tl(|t| {
                    t.plan = plan.clone();
                    t.plan_exchange = t.exchanges.len();
                    t.plan_revision += 1;
                    t.plan_revision
                });
                self.history_push(dict(vec![("step", json!(turn)), ("phase", s("plan")), ("plan", plan.clone())]));
                self.assistant_note(h, turn, get(arguments, "note"));
                if let Some(sink) = h.live_sink {
                    let _ = sink.call_sync(vec![s("plan"), json!({"revision": revision, "steps": plan})], Map::new());
                }
                let mut result = dict(vec![("ok", json!(true)), ("plan", plan)]);
                if let Some(note) = note {
                    py::set(&mut result, "note", s(note));
                }
                Ok((Some(result), None))
            }
            "read_skill" => {
                let dir = self.cfg().scripts_dir.join("developer-skills");
                let level = h.workspace.terminal();
                let name = py::str_or_empty(&arg("name"));
                let offered = level != "open" || !dt::FENCED_SKILLS.contains(&name.as_str());
                match earendel_core::developer_skills::read(&dir, &arg("name")).ok().filter(|_| offered) {
                    Some(content) => {
                        let content = dt::skill_for(&name, &content, &level);
                        // Which skills a job read, for its outcome per skill (M1.24, skill_usage).
                        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("skill_read")), ("name", arg("name"))]));
                        Ok((Some(dict(vec![("ok", json!(true)), ("name", arg("name")), ("content", s(&content))])), None))
                    }
                    None => {
                        let names: Vec<Value> = self.skills_at(&level).into_iter().map(|(n, _)| s(&n)).collect();
                        Ok((Some(dict(vec![("ok", json!(false)), ("reason", s("unknown_skill")), ("skills", Value::Array(names))])), None))
                    }
                }
            }
            "install_package" => {
                // The open terminal installs as the Mac does (founder decision 2026-11-30): the tool is
                // not offered there, and a call to it is answered as any tool that is not.
                if h.workspace.terminal() == "open" {
                    return Ok((Some(dict(vec![("ok", json!(false)), ("reason", s("unknown_tool")), ("tools", self.offered_tool_names(h))])), None));
                }
                let ecosystem = if py::has(arguments, "ecosystem") { arg("ecosystem") } else { s("") };
                Ok((Some(h.workspace.install_package(&arg("name"), &ecosystem)?), None))
            }
            "delegate" => {
                // Boxed: the subagent runs its tools through this method again.
                let run: Fut<'_, JR<Value>> = Box::pin(crate::developer_subagent::delegate(self, h, arguments, turn));
                Ok((Some(run.await?), None))
            }
            _ => {
                // The person wrote while this turn was generating (a page written in one turn: the
                // message came at second 25 of 67 and the delivery said «non l'ho applicato»): the
                // model reads it and applies it before it delivers, twice at most and only while a
                // turn is left; after that the delivery names what was not applied.
                let pending = self.tl(|t| !t.corrections.is_empty());
                if pending && turn < self.st().tl.max_turns && self.tl(|t| { t.finish_deferred += 1; t.finish_deferred }) <= 2 {
                    let said = self.tl(|t| std::mem::take(&mut t.corrections)).join("» «");
                    self.history_push(dict(vec![("step", json!(turn)), ("phase", s("finish_deferred")), ("chars", json!(said.chars().count()))]));
                    return Ok((Some(dict(vec![
                        ("ok", json!(false)),
                        ("reason", s("person_wrote")),
                        ("detail", s(&format!("Not delivered yet. While you were working the person wrote in the chat: «{said}». These are the person's own words: apply them to the files now (where they differ from the request, they win), then call finish again."))),
                    ])), None));
                }
                // The final checks need the sandbox: a command still running in the background stops.
                self.stop_background();
                let memory = if py::has(arguments, "memory") { arg("memory") } else { Value::Null };
                let summary = self.with_web_sources(&arg("summary"));
                // What Arc did not run and why: a fact of the delivery, the latest finish's only.
                // How the person uses it beyond the command (a service's routes, a library's call): the same.
                let said = |key: &str| text::strip(&py::str_or_empty(&arg(key))).to_string();
                let (not_run, how_to_use) = (said("not_run"), said("how_to_use"));
                let note = (!not_run.is_empty()).then(|| trf!("Cosa Arc non ha eseguito: {}", text::head(&not_run, 300)));
                let usage = (!how_to_use.is_empty()).then(|| trf!("Come si usa: {}", text::head(&how_to_use, 300)));
                self.tl(|t| {
                    for old in [std::mem::replace(&mut t.not_run_note, note.clone()), std::mem::replace(&mut t.how_to_use_note, usage.clone())].into_iter().flatten() {
                        t.delivery_notes.retain(|n| *n != old);
                    }
                });
                for note in [note, usage].into_iter().flatten() {
                    self.delivery_note(note);
                }
                self.tl(|t| {
                    t.memory_note = memory;
                    t.finish_summary = summary.clone();
                });
                // The reserve kept for the limit pass exists so that a finish in flight can complete
                // (audit 2026-11-29: a finish in the last minutes failed its own deadline check and the
                // limit pass ran every check again, «stopped at the time limit»). The model's own
                // finish runs to the real deadline; the reserve comes back if the work goes on.
                let reserve = std::mem::take(&mut self.st().reserve_s);
                let outcome = self.finish(h, &summary, turn).await;
                if !matches!(&outcome, Ok((_, Some(_)))) {
                    self.st().reserve_s = reserve;
                }
                outcome
            }
        }
    }

    /// `ask_person`: a card in the app with the options and «Decidi tu»; the job waits within its
    /// deadline. No answer, «Decidi tu» or a refusal is a result the model reads.
    async fn ask_person(&self, h: &Host<'_>, arguments: &Value, turn: i64) -> JR<Value> {
        let Some(gate) = crate::person_questions::installed() else {
            return Ok(dict(vec![("ok", json!(false)), ("reason", Reason::UnknownTool.value()), ("tools", self.offered_tool_names(h))]));
        };
        self.ask_person_with(gate, h, arguments, turn).await
    }

    /// [`Self::ask_person`] through `gate` (tests pass their own).
    pub(crate) async fn ask_person_with(&self, gate: &dyn crate::person_questions::Questions, h: &Host<'_>, arguments: &Value, turn: i64) -> JR<Value> {
        use crate::person_questions as pq;
        let refused = |reason: &str, detail: &str| dict(vec![("ok", json!(false)), ("reason", s(reason)), ("detail", s(detail))]);
        if self.st().tl.questions_asked >= pq::PER_JOB {
            return Ok(refused("too_many_questions", "You already asked the person the most questions a job may: decide yourself and say which and why in finish."));
        }
        let question = text::strip(&py::str_or_empty(get(arguments, "question"))).to_string();
        if question.is_empty() || question.chars().count() > pq::QUESTION_CHARS {
            return Ok(refused("invalid_question", "Ask one short question (at most 500 characters)."));
        }
        let options = match pq::options(get(arguments, "options")) {
            Ok(options) => options,
            Err(reason) => return Ok(refused(reason, "Give 2 or 3 different short options (at most 80 characters each).")),
        };
        self.tl(|t| t.questions_asked += 1);
        let chat = self.st().tl.chat_id.clone();
        let left = (self.remaining(h)? - 30.0).max(0.0).min(self.tcfg().person_wait_s);
        let cancel = h.cancel;
        let asked = monotonic();
        let chosen = pq::wait(gate, &question, &options, &chat, left, &|| cancel.is_set()).await;
        self.pause_clock(monotonic() - asked, "question");
        if h.cancel.is_set() {
            return Err(JobError::cancelled());
        }
        let answer = match &chosen {
            pq::Answer::Choice(i) => Some(options[*i].clone()),
            pq::Answer::Text(text) => Some(text.clone()),
            pq::Answer::Arc => None,
        };
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("question")), ("question", s(text::head(&question, 200))), ("answer", answer.clone().map_or(Value::Null, |a| s(&a)))]));
        Ok(match (chosen, answer) {
            (pq::Answer::Text(_), Some(answer)) => dict(vec![
                ("ok", json!(true)),
                ("answer", s(&answer)),
                ("written", json!(true)),
                ("detail", s("The person wrote this answer in their own words instead of choosing an option: follow it.")),
            ]),
            (_, Some(answer)) => dict(vec![("ok", json!(true)), ("answer", s(&answer))]),
            (_, None) => dict(vec![
                ("ok", json!(true)),
                ("answer", Value::Null),
                ("detail", s("The person left the choice to you or did not answer in time: choose, and say which and why in finish.")),
            ]),
        })
    }

    /// `view_image`: an image under build/ through the checker's vision path (the host's vision
    /// model, qwen3-vl). A vision failure is a result the model reads, never the job's error.
    async fn view_image(&self, h: &Host<'_>, path: &str, question: &str) -> JR<Value> {
        let refused = |reason: &str, detail: &str| dict(vec![("ok", json!(false)), ("reason", s(reason)), ("path", s(path)), ("detail", s(detail))]);
        let lower = path.to_lowercase();
        if !crate::developer_checker::IMAGE_SUFFIXES.iter().any(|x| lower.ends_with(x)) {
            return Ok(refused("not_an_image", "Give a .png, .jpg, .jpeg, .gif, .webp, .bmp or .tif file."));
        }
        if !path.starts_with("build/") {
            return Ok(refused("image_outside_build", "Only images under build/ can be viewed: write or copy the image there first."));
        }
        let Some(image) = h.workspace.read_output_bytes(path, dt::VIEW_IMAGE_BYTES + 1).ok().flatten() else {
            return Ok(refused("file_missing", "No such image under build/."));
        };
        if image.len() > dt::VIEW_IMAGE_BYTES {
            return Ok(refused("image_too_large", "The image is over 10 MB: save a smaller copy and view that."));
        }
        if !self.a().vision {
            return Ok(refused("vision_unavailable", VISION_INSTEAD));
        }
        if self.st().tl.vision_down {
            return Ok(refused("vision_unavailable", VISION_INSTEAD));
        }
        let asked = if question.trim().is_empty() { dt::VIEW_IMAGE_DEFAULT_QUESTION } else { question.trim() };
        let prompt = dt::VIEW_IMAGE_PROMPT.replace("{question}", text::head(asked, 500));
        // The exact text, by macOS Vision's OCR (docs/design/file-readers.md): a vision model's copy
        // of a figure or a code can be off by a character.
        let bytes = image.clone();
        let ocr = tokio::task::spawn_blocking(move || earendel_media::ocr_image_bytes(&bytes)).await.ok().and_then(Result::ok).filter(|t| !t.trim().is_empty());
        let with_ocr = |mut out: Value| {
            if let Some(text) = &ocr {
                py::set(&mut out, "text", s(text::head(text, 6_000)));
            }
            out
        };
        match crate::developer_checker::Vision::see(&CheckerVision { h }, prompt, image).await {
            Ok(seen) => Ok(with_ocr(dict(vec![("ok", json!(true)), ("path", s(path)), ("saw", get(&seen, "saw").clone()), ("matches", get(&seen, "matches").clone())]))),
            Err(error) if error.is_exception() && !h.cancel.is_set() => {
                self.tl(|t| t.vision_down = true);
                Ok(with_ocr(refused("vision_unavailable", VISION_INSTEAD)))
            }
            Err(error) => Err(error),
        }
    }

    /// read_file on an audio or video file (docs/design/file-readers.md): its transcript with times
    /// (and a video's keyframes described), made once on this Mac by earendel-media off the job's
    /// loop, then read by page like a document.
    async fn read_media(&self, h: &Host<'_>, path: &str, kind: earendel_media::Kind, page: &Value, listed: bool) -> JR<Value> {
        let refused = |reason: &str, detail: &str| dict(vec![("ok", json!(false)), ("reason", s(reason)), ("path", s(path)), ("detail", s(detail))]);
        let start = if page.is_null() { Some(1) } else { text::strip(&py::str_of(page)).parse::<usize>().ok() };
        let Some(start) = start else { return Ok(refused("invalid_page", "page is a page number, such as \"2\".")) };
        let Some(file) = self.input_file(h, path, listed, earendel_media::cache_dir().join("inputs"))? else {
            return Ok(refused("file_missing", "No such file among the project's files or the person's files in build/in/."));
        };
        let key = format!("media:{}:{}", file.display(), std::fs::metadata(&file).map_or(0, |m| m.len()));
        let cached = self.st().tl.documents.get(&key).cloned();
        let doc = match cached {
            Some(doc) => doc,
            None => {
                let name = path.rsplit('/').next().unwrap_or(path).to_string();
                let read = tokio::task::spawn_blocking(move || {
                    let engine = earendel_media::Engine::default();
                    let sight = (kind == earendel_media::Kind::Video).then_some(&engine as &dyn earendel_media::Sight);
                    let progress = |step: earendel_media::Step| eprintln!("[earendel-job] media {name}: {step:?}");
                    earendel_media::read_cached(&file, kind, &engine, sight, &progress).map(|r| r.text(&name))
                })
                .await
                .map_err(|e| JobError::raise("RuntimeError", e.to_string()))?;
                match read {
                    Ok(text) => {
                        let doc = earendel_documents::Document::from_text(earendel_documents::Kind::Recording, &text);
                        self.tl(|t| {
                            t.documents.insert(key.clone(), doc.clone());
                        });
                        doc
                    }
                    Err(reason) => return Ok(refused("media_unreadable", &reason)),
                }
            }
        };
        Ok(document_reply(path, "", &doc, start, self.tcfg().num_ctx_for(&py::str_of(&self.st().model))))
    }

    /// A recording's transcript as read_media keeps it after a first read (tests: no speech model).
    #[cfg(test)]
    pub(crate) fn cache_media_text(&self, h: &Host<'_>, path: &str, transcript: &str) {
        let listed = h.workspace.list_files().ok().is_some_and(|rows| py::list(&rows).iter().any(|r| r["path"].as_str() == Some(path)));
        let file = self.input_file(h, path, listed, earendel_media::cache_dir().join("inputs")).ok().flatten().expect("an attached file");
        let key = format!("media:{}:{}", file.display(), std::fs::metadata(&file).map_or(0, |m| m.len()));
        let doc = earendel_documents::Document::from_text(earendel_documents::Kind::Recording, transcript);
        self.tl(|t| {
            t.documents.insert(key, doc);
        });
    }

    /// `query_table` (docs/design/big-tables.md): the card of a table the job can read, or one SQL
    /// query over it, by the host's DuckDB off the job's loop. The file is never read whole.
    async fn query_table(&self, h: &Host<'_>, path: &str, sql: &str, limit: &str, listed: bool) -> JR<Value> {
        let refused = |reason: &str, detail: &str| dict(vec![("ok", json!(false)), ("reason", s(reason)), ("path", s(path)), ("detail", s(detail))]);
        if !earendel_tables::is_table(path) {
            return Ok(refused("not_a_table", "Give a .csv, .tsv, .txt, .xlsx, .xlsm, .xls, .ods, .xml, .json, .jsonl, .parquet or SQLite (.sqlite, .db) file."));
        }
        let Some(file) = self.table_file(h, path, listed)? else {
            return Ok(refused("file_missing", "No such table among the project's files or the person's files in build/in/."));
        };
        let (sql, limit) = (sql.trim().to_string(), limit.trim().parse::<usize>().ok());
        let mut out = tokio::task::spawn_blocking(move || {
            let tables = earendel_tables::Tables::shared();
            if !sql.is_empty() {
                return tables.query(&file, &sql, limit);
            }
            let card = tables.card(&file);
            if card["ok"] != json!(true) {
                return card;
            }
            json!({"ok": true, "card": earendel_tables::card_text(&card)})
        })
        .await
        .map_err(|e| JobError::raise("RuntimeError", e.to_string()))?;
        py::set(&mut out, "path", s(path));
        Ok(out)
    }

    /// The file behind a table path: one of the person's files in build/in/ (its bytes, written once
    /// to the tables cache by their hash, also when kept in memory only), or a file in the project
    /// folder that the job lists or wrote under build/; never outside the project.
    fn table_file(&self, h: &Host<'_>, path: &str, listed: bool) -> JR<Option<std::path::PathBuf>> {
        self.input_file(h, path, listed, earendel_tables::Tables::shared().cache_dir().join("inputs"))
    }

    /// [`Self::table_file`] for any file a host engine reads by path, with the person's files
    /// written once under `dir`.
    fn input_file(&self, h: &Host<'_>, path: &str, listed: bool, dir: std::path::PathBuf) -> JR<Option<std::path::PathBuf>> {
        if let Some(item) = self.readable_inputs().into_iter().find(|i| py::str_of(get(i, "path")) == path) {
            let bytes = py::bytes_of(get(&item, "data")).unwrap_or_else(|| py::str_of(get(&item, "data")).into_bytes());
            let name = path.rsplit('/').next().unwrap_or("input");
            let file = dir.join(format!("{}-{name}", &py::sha256_hex(&bytes)[..16]));
            if !file.is_file() && (std::fs::create_dir_all(&dir).is_err() || std::fs::write(&file, &bytes).is_err()) {
                return Ok(None);
            }
            return Ok(Some(file));
        }
        let relative = std::path::Path::new(path);
        let plain = relative.components().all(|c| matches!(c, std::path::Component::Normal(_)));
        if !plain || !(listed || path.starts_with("build/")) {
            return Ok(None);
        }
        let Some(root) = h.workspace.root()? else { return Ok(None) };
        let (Ok(root), Ok(file)) = (std::fs::canonicalize(&root), std::fs::canonicalize(std::path::Path::new(&root).join(relative))) else {
            return Ok(None);
        };
        Ok((file.starts_with(&root) && file.is_file()).then_some(file))
    }

    /// web_search and read_web_page, run off the job's loop (blocking HTTP, bounded by earendel-web).
    async fn web_tool(&self, h: &Host<'_>, name: &str, arguments: &Value) -> JR<Value> {
        let Some(web) = h.web else {
            return Ok(dict(vec![("ok", json!(false)), ("reason", Reason::UnknownTool.value()), ("tools", self.offered_tool_names(h))]));
        };
        if !self.st().tl.connector_calls.is_empty() {
            return Ok(dict(vec![
                ("ok", json!(false)),
                ("reason", s("web_after_connector")),
                ("detail", s("This job read from a connected service, so it no longer uses the web.")),
            ]));
        }
        let arg = |k: &str| py::str_of(get(arguments, k));
        let (query, url, from) = (arg("query"), arg("url"), arg("from").trim().parse::<usize>().unwrap_or(0));
        let search = name == "web_search";
        let joined = tokio::task::spawn_blocking(move || {
            if search {
                Err(web.search(&query, 6))
            } else {
                Ok(web.page(&url, from, earendel_web::DEFAULT_PAGE_CHARS))
            }
        })
        .await
        .map_err(|e| JobError::raise("RuntimeError", e.to_string()))?;
        Ok(match joined {
            Err(out) => {
                let ok = matches!(out.status, earendel_web::Status::Ok | earendel_web::Status::NoResults);
                let mut result = dict(vec![("ok", json!(ok)), ("status", json!(out.status)), ("provider", json!(out.provider))]);
                if ok {
                    py::set(&mut result, "results", json!(out.results));
                    if out.cached {
                        py::set(&mut result, "cached", json!(out.fetched_at.map(earendel_web::utc)));
                    }
                }
                if !ok || out.stale || out.status == earendel_web::Status::NoResults {
                    py::set(&mut result, if ok { "note" } else { "detail" }, s(&out.message));
                }
                if !ok {
                    py::set(&mut result, "reason", s(if out.status == earendel_web::Status::Offline { "offline" } else { "search_failed" }));
                }
                result
            }
            Ok(page) if page.status == earendel_web::PageStatus::Ok => {
                let source = page.final_url.clone();
                self.tl(|t| {
                    if !t.web_sources.contains(&source) {
                        t.web_sources.push(source.clone());
                    }
                });
                let mut result = dict(vec![("ok", json!(true)), ("source", s(&source)), ("title", s(&page.title)), ("text", s(&page.text))]);
                if page.truncated || page.from > 0 {
                    py::set(&mut result, "part", json!({"from": page.from, "next_from": page.next_from, "total_chars": page.total_chars}));
                }
                if page.stale {
                    py::set(&mut result, "note", s(&page.message));
                }
                result
            }
            Ok(page) => dict(vec![("ok", json!(false)), ("reason", json!(page.status)), ("detail", s(&page.message))]),
        })
    }

    /// `connector_read`, run off the job's loop (the host's HTTP to the service is blocking).
    async fn connector_tool(&self, h: &Host<'_>, arguments: &Value, turn: i64) -> JR<Value> {
        let Some(connectors) = h.connectors else {
            return Ok(dict(vec![("ok", json!(false)), ("reason", Reason::UnknownTool.value()), ("tools", self.offered_tool_names(h))]));
        };
        let arg = |k: &str| py::str_of(get(arguments, k));
        let (connector, tool) = (arg("connector"), arg("tool"));
        let parsed = match crate::connector_tool::parse_arguments(&arg("arguments")) {
            Ok(parsed) => parsed,
            Err(reason) => return Ok(dict(vec![("ok", json!(false)), ("reason", s(reason))])),
        };
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("connector_read")), ("connector", s(&connector)), ("tool", s(&tool))]));
        let (service, action) = (connector.clone(), if tool.is_empty() { "elenco strumenti".to_string() } else { tool.clone() });
        let result = tokio::task::spawn_blocking(move || connectors.read(&connector, &tool, &parsed))
            .await
            .map_err(|e| JobError::raise("RuntimeError", e.to_string()))?;
        let state = if py::truthy(get(&result, "ok")) { "ok" } else { "failed" };
        self.tl(|t| {
            t.connector_calls.push(json!({"service": service, "action": action, "state": state}));
            if t.connector_calls.len() > 50 {
                t.connector_calls.remove(0);
            }
        });
        Ok(result)
    }

    /// `connector_write`: one write to a connected service, after the person's yes on the app's card
    /// for exactly this call; the job waits within its deadline. A no, an expired card or a refusal
    /// is a result the model reads.
    async fn connector_write(&self, h: &Host<'_>, arguments: &Value, turn: i64) -> JR<Value> {
        let Some(connectors) = h.connectors else {
            return Ok(dict(vec![("ok", json!(false)), ("reason", Reason::UnknownTool.value()), ("tools", self.offered_tool_names(h))]));
        };
        let arg = |k: &str| py::str_of(get(arguments, k));
        let (connector, tool) = (arg("connector"), arg("tool"));
        let parsed = match crate::connector_tool::parse_arguments(&arg("arguments")) {
            Ok(parsed) => parsed,
            Err(reason) => return Ok(dict(vec![("ok", json!(false)), ("reason", s(reason))])),
        };
        let written = self.tl(|t| {
            t.connector_writes += 1;
            t.connector_writes - 1
        });
        if written >= crate::connector_tool::WRITES_PER_JOB {
            return Ok(dict(vec![("ok", json!(false)), ("reason", s("too_many_writes")), ("detail", s("This job already asked for the most writes a job may: finish, and name what is left in the summary."))]));
        }
        let chat = self.st().tl.chat_id.clone();
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("connector_write")), ("connector", s(&connector)), ("tool", s(&tool))]));
        let attempt = |connector: String, tool: String, parsed: Value, chat: String| {
            tokio::task::spawn_blocking(move || connectors.write(&connector, &tool, &parsed, &chat))
        };
        let mut result = attempt(connector.clone(), tool.clone(), parsed.clone(), chat.clone()).await.map_err(|e| JobError::raise("RuntimeError", e.to_string()))?;
        if get(&result, "reason").as_str() == Some("confirmation_needed") {
            let pending = py::str_or_empty(get(&result, "pending"));
            let left = (self.remaining(h)? - 30.0).max(0.0);
            let started = std::time::Instant::now();
            let answer = loop {
                if let Some(answer) = connectors.write_answer(&pending) {
                    break answer;
                }
                if h.cancel.is_set() {
                    return Err(JobError::cancelled());
                }
                if started.elapsed().as_secs_f64() >= left {
                    break false;
                }
                tokio::time::sleep(std::time::Duration::from_millis(1000)).await;
            };
            result = if answer {
                attempt(connector.clone(), tool.clone(), parsed, chat).await.map_err(|e| JobError::raise("RuntimeError", e.to_string()))?
            } else {
                dict(vec![("ok", json!(false)), ("reason", s("write_denied")), ("detail", s("The person did not allow this change (or did not answer in time). Do not ask again for the same change; say in the summary what was not done."))])
            };
        }
        let state = if py::truthy(get(&result, "ok")) { "ok" } else { "failed" };
        self.tl(|t| {
            t.connector_calls.push(json!({"service": connector, "action": tool, "state": state, "write": true}));
            if t.connector_calls.len() > 50 {
                t.connector_calls.remove(0);
            }
        });
        Ok(result)
    }

    /// The summary with the web pages the job read, so every delivered answer names its sources.
    /// Only when they fit the summary limit and the summary does not already cite them.
    pub fn with_web_sources(&self, summary: &Value) -> Value {
        let sources = self.st().tl.web_sources.clone();
        let Some(text) = summary.as_str() else { return summary.clone() };
        let missing: Vec<&String> = sources.iter().filter(|u| !text.contains(u.as_str())).collect();
        if missing.is_empty() {
            return summary.clone();
        }
        let extended = format!("{}\n\nFonti web: {}", text.trim_end(), missing.iter().map(|u| u.as_str()).collect::<Vec<_>>().join(", "));
        if extended.encode_utf16().count() > dt::SUMMARY_MAX_CHARS {
            return summary.clone();
        }
        s(&extended)
    }

    /// Remove one project source (run 1b: a sample written for try_input_variants shipped in the zip).
    /// Only sources: the workspace refuses build/, host files and anything that is not a regular file.
    pub fn delete_file(&self, h: &Host<'_>, path: &Value, turn: i64) -> JR<Value> {
        let rows = h.workspace.list_files()?;
        let mut paths: Vec<String> = Vec::new();
        for row in py::list(&rows) {
            paths.push(py::str_of(py::idx(row, "path")?));
        }
        paths.sort();
        paths.dedup();
        let support = self.st().support.clone();
        if py::truthy(&support) && py::eq(path, py::idx(&support, "path")?) {
            return Ok(dict(vec![("ok", json!(false)), ("reason", Reason::ReadOnlyHostSupport.value()), ("path", path.clone()), ("detail", s("This file is the host's and stays: leave it, it is not delivered as yours."))]));
        }
        if !path.as_str().is_some_and(|p| paths.iter().any(|q| q == p)) {
            return Ok(dict(vec![("ok", json!(false)), ("reason", Reason::FileMissing.value()), ("files", json!(paths))]));
        }
        // The file of the run the person will be shown (the last clean run of the program): said
        // once before it goes, because the delivery repeats that command and it would fail for them
        // (collaudo-unica 2026-11-25: sample.txt deleted, «./build/app --top 3 sample.txt» delivered).
        let wanted = py::str_of(path);
        let history = Value::Array(self.st().history.clone());
        let shown = dt::example_from(&history).and_then(|e| e["command"].as_str().map(str::to_string));
        if let Some(command) = shown.filter(|c| dt::file_arguments(c).iter().any(|f| *f == wanted)) {
            let first = self.tl(|t| t.kept_examples.insert(wanted.clone()));
            if first {
                self.history_push(dict(vec![("step", json!(turn)), ("phase", s("delete")), ("path", path.clone()), ("ok", json!(false)), ("reason", Reason::FileOfTheShownRun.value())]));
                return Ok(dict(vec![("ok", json!(false)), ("reason", Reason::FileOfTheShownRun.value()), ("path", path.clone()),
                    ("detail", s(&format!("The person will be shown your run `{command}` as the example to repeat, and it needs {wanted}. Keep the file, or run the program on a file that stays. To delete it anyway, call delete_file again.")))]));
            }
        }
        let outcome = if h.workspace.has("delete_file") { h.workspace.delete_file(path).map(|_| ()) } else { Err(JobError::value("delete_unavailable")) };
        match outcome {
            Ok(()) => {}
            Err(error) if error.is("OSError") || error.is("ValueError") => {
                let reason = error.message().to_string();
                self.history_push(dict(vec![("step", json!(turn)), ("phase", s("delete")), ("path", path.clone()), ("ok", json!(false)), ("reason", s(&reason))]));
                let mut failure = dict(vec![("ok", json!(false)), ("reason", s(&reason)), ("path", path.clone())]);
                if let Some(detail) = self.write_refusal_detail(&reason, h.workspace.terminal() == "open") {
                    py::set(&mut failure, "detail", s(&detail));
                }
                return Ok(failure);
            }
            Err(error) => return Err(error),
        }
        self.current_review(h)?; // a changed source invalidates any earlier review
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("delete")), ("path", path.clone()), ("ok", json!(true))]));
        Ok(dict(vec![("ok", json!(true)), ("path", path.clone()), ("deleted", json!(true))]))
    }

    /// Run a test or command on the files as they were before the last change, then put the current
    /// files back (run 2: a regression test could not be shown to fail on the old code).
    pub async fn on_previous<'s, F, R>(&'s self, h: &Host<'_>, turn: i64, run: F, shown: impl FnOnce(Value) -> JR<Value>) -> JR<Value>
    where
        F: FnOnce() -> R,
        R: std::future::Future<Output = JR<Value>> + 's,
    {
        let previous = self.st().tl.previous_sources.clone();
        let Some(previous) = previous.filter(|p| !p.is_empty()) else {
            return Ok(dict(vec![
                ("ok", json!(false)),
                ("reason", s("no_previous_source")),
                ("detail", s("No earlier version yet: on=previous needs a change made with write_file, apply_edit or delete_file in this job.")),
            ]));
        };
        let current = self.source_snapshot(h)?;
        let mut files: Vec<&String> = previous.keys().collect();
        files.sort();
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("previous_source")), ("files", json!(files))]));
        let ran = match self.replace_sources(h, &previous) {
            Ok(()) => run().await,
            Err(error) => Err(error),
        };
        let restored = self.replace_sources(h, &current);
        if restored.is_err() {
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("previous_source")), ("ok", json!(false)), ("reason", s("restore_failed"))]));
        }
        restored?;
        let result = shown(ran?)?;
        Ok(py::merge(&result, &dict(vec![("on", s("previous")), ("note", s(dt::PREVIOUS_NOTE))])))
    }

    fn replace_sources(&self, h: &Host<'_>, files: &Map<String, Value>) -> JR<()> {
        let present = self.source_snapshot(h)?;
        let mut gone: Vec<&String> = present.keys().filter(|p| !files.contains_key(*p)).collect();
        gone.sort();
        for path in gone {
            h.workspace.delete_file(&s(path))?;
        }
        let mut wanted: Vec<(&String, &Value)> = files.iter().collect();
        wanted.sort_by(|a, b| a.0.cmp(b.0));
        for (path, text) in wanted {
            if present.get(path) != Some(text) {
                h.workspace.write_file(&s(path), text)?;
            }
        }
        Ok(())
    }

    /// build/app older than the source (run 1b: rust_test does not rebuild it, and an old binary ran):
    /// the host runs rust_build first. Returns (note, failure feedback or None).
    pub async fn rebuild_if_stale(&self, h: &Host<'_>, turn: i64) -> JR<(Option<String>, Option<Value>)> {
        if self.contract_get("runtime").as_str() != Some("rust") {
            return Ok((None, None));
        }
        let state = self.source_state(h)?;
        if self.st().tl.app_state.as_deref() == Some(state.as_str()) {
            return Ok((None, None));
        }
        // A Cargo package is rebuilt with cargo (build 22, m3: rust_build found no main.rs; build 23: a
        // Cargo.toml naming macroquad beside a root main.rs never went through cargo).
        let cargo = h.workspace.read_file(&s("Cargo.toml")).is_ok();
        let check = dict(vec![("profile", s(if cargo { "cargo_build" } else { "rust_build" })), ("path", s(""))]);
        let row = self.run_one_check(h, &check, turn, "rebuild").await?;
        if !py::truthy(get(&row, "ok")) {
            let feedback = self.check_feedback(h, &check, &row)?;
            return Ok((None, Some(py::merge(&feedback, &dict(vec![("note", s("build/app was older than the source, and rebuilding it failed: fix the build."))])))));
        }
        Ok((Some("build/app was older than the source: the host ran rust_build first.".to_string()), None))
    }

    /// `_build_text(path)`: a text file a run wrote under build/ (Workspace.read_output never follows a
    /// link), or None.
    pub fn build_text(&self, h: &Host<'_>, path: &Value) -> JR<Option<String>> {
        if !h.workspace.has("read_output") {
            return Ok(None);
        }
        match h.workspace.read_output(path, self.a().max_input_bytes) {
            Ok(text) => Ok(Some(py::str_of(&text))),
            Err(error) if error.is("OSError") || error.is("ValueError") || error.is("UnicodeError") => Ok(None),
            Err(error) => Err(error),
        }
    }

    /// A job with a page to open: the request is a frontend, the acceptance contract expects a page,
    /// or the project had an HTML page of its own when the job started (revisione 2026-11-29: a Python
    /// tool that writes report.html beside it could not look at it). Decided from the job's start
    /// (`start_files`), never from the files of the moment: the tool table sits at the head of the
    /// prompt, and a tool that joined it partway through would make the engine read the whole
    /// conversation again (review of 5b919a98: 100K tokens are about 5 minutes on Heavy). A page
    /// written during the job is offered from the next request on.
    pub fn web_job(&self, h: &Host<'_>) -> bool {
        h.workspace.has("check_web")
            && (self.contract_get("static_format").as_str() == Some("html")
                || self.contract_get("role").as_str() == Some("frontend")
                || self.st().tl.start_files.iter().any(|p| {
                    let p = p.to_ascii_lowercase();
                    p.ends_with(".html") || p.ends_with(".htm")
                }))
    }

    /// The names of the tools offered this turn, for a refusal that lists what can be called.
    pub fn offered_tool_names(&self, h: &Host<'_>) -> Value {
        Value::Array(py::list(&offered_tools(self, h)).iter().map(|tool| tool["function"]["name"].clone()).collect())
    }

    /// `check_web`: the host serves the project's page and drives it in its browser; Arc reads what
    /// a person would have seen (text, controls, console errors, missing files).
    pub async fn check_web(&self, h: &Host<'_>, steps: &Value, path: &Value) -> JR<Value> {
        if !self.web_job(h) {
            return Ok(dict(vec![("ok", json!(false)), ("reason", s("not_a_web_page")), ("detail", s("check_web is offered when the request is a page or the project had an HTML page when the job started, and this job had neither: run the program with run_command or its checks with run_check. A page written in this job can be opened with check_web from the next request on."))]));
        }
        // A model may send the list as JSON text.
        let steps = match steps.as_str() {
            Some(t) => serde_json::from_str::<Value>(t).unwrap_or(Value::Null),
            None => steps.clone(),
        };
        let path = if path.as_str() == Some("") {
            let request = self.contract_get("request");
            let Some(path) = crate::static_delivery::entry("html", &crate::developer_checker::source_paths(h.workspace), request.as_str().unwrap_or("")) else {
                return Ok(json!({"ok":false,"reason":"ambiguous_static_file"}));
            };
            s(&path)
        } else {
            s(&py::str_of(path))
        };
        let started = monotonic();
        let print = crate::static_delivery::print_requested(self.contract_get("request").as_str().unwrap_or(""));
        let mut result = h.workspace.check_web(path.clone(), steps, h.cancel.as_value(), print).await?;
        if h.workspace.terminal() == "open" && result["reason"] == "not_a_leased_port" {
            result["reason"] = json!("project_page_required");
            result["detail"] = json!("Give check_web the project-relative HTML path. To test a running service, use run_command with curl at the address it prints.");
        }
        self.spent("web", started);
        self.history_push(dict(vec![
            ("phase", s("web")),
            ("ok", get(&result, "ok").clone()),
            ("reason", get(&result, "reason").clone()),
            ("console", json!(py::list(get(&result, "console")).len())),
        ]));
        let mut feedback = dict(vec![("ok", json!(py::truthy(get(&result, "ok"))))]);
        feedback["path"] = path;
        feedback["observations"] = json!(crate::static_delivery::page_facts(&result));
        for key in ["reason", "detail", "status", "title", "controls", "console", "missing", "blocked", "screenshot"] {
            let v = get(&result, key);
            if !(v.is_null() || py::eq(v, &json!(false)) || v.as_array().is_some_and(Vec::is_empty)) {
                py::set(&mut feedback, key, v.clone());
            }
        }
        let failed: Vec<Value> = py::list(get(&result, "steps")).iter().filter(|r| !py::truthy(get(r, "ok"))).cloned().collect();
        if !failed.is_empty() {
            py::set(&mut feedback, "failed_step", failed[0].clone());
        }
        py::set(&mut feedback, "steps_done", json!(py::list(get(&result, "steps")).iter().filter(|r| py::truthy(get(r, "ok"))).count()));
        py::set(&mut feedback, "text", s(text::head(&py::str_or_empty(get(&result, "text")), 1500)));
        // What the page draws, in words: with one model loaded there is no vision model to look at
        // the screenshot (collaudo-unica 2026-11-25: a quarter of the pitch, unnoticed).
        let seen = get(&result, "seen");
        if seen.as_array().is_some_and(|rows| !rows.is_empty()) {
            py::set(&mut feedback, "drawing", seen.clone());
        }
        // What each step did, as the page showed it: one call tells the model what the page answers to
        // each action (collaudo-app, build 20: six check_web calls typing different values, after the
        // first had passed, because only the final page came back).
        let done = py::list(get(&result, "steps"));
        if !done.is_empty() {
            py::set(&mut feedback, "page_before", s(text::head(&py::str_or_empty(get(&result, "text_before")), 300)));
            let after: Vec<Value> = done.iter().map(|r| json!({
                "step": get(r, "step"), "action": get(r, "action"), "target": get(r, "target"), "text": get(r, "text"),
                "ok": get(r, "ok"), "page_after": text::head(&py::str_or_empty(get(r, "page_text")), 300)})).collect();
            py::set(&mut feedback, "after_each_step", Value::Array(after));
            // What changed on its own and what did not: the numbers on the page before and after each
            // step (football on build 23: a score rising with no input, a frozen timer).
            let mut before = py::str_or_empty(get(&result, "text_before"));
            let mut changes = Vec::new();
            for r in done.iter() {
                let after = py::str_or_empty(get(r, "page_text"));
                let line = number_changes(&before, &after);
                if let Some(line) = line.filter(|_| py::truthy(get(r, "ok"))) {
                    let action = py::str_or_empty(get(r, "action"));
                    let how = if action == "wait" { format!("in {} s without input", get(r, "seconds").as_f64().unwrap_or(1.0)) } else { format!("after {action}") };
                    changes.push(json!(format!("step {}: {line} {how}", py::str_of(get(r, "step")))));
                }
                before = after;
            }
            if !changes.is_empty() {
                py::set(&mut feedback, "changes", Value::Array(changes));
            }
        }
        if get(&result, "reason").as_str() == Some("invalid_steps") {
            py::set(&mut feedback, "accepted", s(WEB_STEPS_HELP));
        }
        Ok(feedback)
    }

    pub async fn observe_app(&self, h: &Host<'_>, seconds: &Value, keys: &Value, screen: &Value, screen_after: &Value, turn: i64) -> JR<Value> {
        if !py::truthy(&self.contract_get("needs_launch")) || !h.workspace.has("observe_app") {
            if h.workspace.terminal() == "open" && self.contract_get("window_app") == true {
                return Ok(dict(vec![("ok", json!(false)), ("reason", s("observation_unavailable")), ("detail", s("observe_app uses the host’s Rust window module. Use the project’s own launch command and report what you observed."))]));
            }
            return Ok(dict(vec![("ok", json!(false)), ("reason", s("not_a_window_app")), ("detail", s("observe_app opens an app with a window, and this job delivers none: run the program with run_command or its checks with run_check."))]));
        }
        let raw = py::str_of(seconds);
        let seconds = if text::strip(&raw).is_empty() {
            py::float(6.0)
        } else {
            match parse_float(&raw) {
                Some(x) => py::float(x),
                None => return Ok(dict(vec![("ok", json!(false)), ("reason", Reason::InvalidSeconds.value()), ("detail", s("seconds is a number, such as \"6\"."))])),
            }
        };
        let (rebuilt, failure) = self.rebuild_if_stale(h, turn).await?;
        if let Some(failure) = failure {
            return Ok(failure);
        }
        let state = self.source_state(h)?;
        let clean = |v: &Value| s(&py::str_of(v).replace([' ', '#'], ""));
        let observing = monotonic();
        let result = h
            .workspace
            .observe_app(seconds, s(&py::str_of(keys).replace(' ', "")), h.cancel.as_value(), clean(screen), clean(screen_after))
            .await?;
        self.spent("observe", observing);
        let frames = if py::truthy(get(&result, "frames")) { py::list(get(&result, "frames")).to_vec() } else { Vec::new() };
        self.history_push(dict(vec![
            ("phase", s("observe")),
            ("ok", get(&result, "ok").clone()),
            ("frames", json!(frames.len())),
            ("reason", get(&result, "reason").clone()),
        ]));
        let written = get(&result, "working_directory_writes").clone();
        self.tl(|t| t.working_directory_writes = py::truthy(&written).then(|| (state.clone(), written.clone())));
        if py::truthy(get(&result, "ok")) && !frames.is_empty() {
            self.tl(|t| t.observed_state = Some(state));
        }
        let mut feedback = dict(vec![("ok", json!(py::truthy(get(&result, "ok")))), ("frames_recorded", json!(frames.len()))]);
        if py::truthy(&written) {
            py::set(&mut feedback, "working_directory_writes", written.clone());
            py::set(&mut feedback, "detail", s(dt::WORKING_DIRECTORY_NOTE));
        }
        for key in ["reason", "exit_code", "timed_out"] {
            let v = get(&result, key);
            if !(v.is_null() || py::eq(v, &json!(false))) {
                py::set(&mut feedback, key, v.clone());
            }
        }
        let noise = ["Connection invalid", "NSXPCSharedListener", "hiservices-xpcservice", "sandbox_extension_issue"];
        let stderr_text = py::str_or_empty(get(&result, "stderr"));
        let stderr: Vec<&str> = py::splitlines(&stderr_text).into_iter().filter(|line| !noise.iter().any(|w| line.contains(w))).collect();
        let stderr = stderr.join("\n");
        if let Some(rebuilt) = &rebuilt {
            py::set(&mut feedback, "rebuilt_first", s(rebuilt));
        }
        py::set(&mut feedback, "timeline", Value::Array(dt::frame_timeline(&frames, 8)?));
        let sizes: Vec<(Value, Value)> = frames
            .iter()
            .filter(|f| py::is_dict(f) && (get(f, "width").is_number() || get(f, "width").is_boolean()))
            .map(|f| (get(f, "width").clone(), get(f, "height").clone()))
            .collect();
        if let Some((width, height)) = sizes.last() {
            py::set(&mut feedback, "window", dict(vec![("width", dt::py_round(width)?), ("height", dt::py_round(height)?)]));
        }
        let captures: Vec<Value> = match get(&result, "captures") {
            v if py::truthy(v) => py::list(v).iter().filter(|c| py::is_dict(c) && get(c, "colors").is_array()).cloned().collect(),
            _ => Vec::new(),
        };
        if !captures.is_empty() {
            // What the app's own capture_screen received (run 2: the agent had to infer its window was in it).
            let mut picked: Vec<&Value> = vec![&captures[0]];
            let rest = &captures[1..];
            picked.extend(rest[rest.len().saturating_sub(2)..].iter());
            let mut shown_captures = Vec::new();
            for c in picked {
                let t = if py::has(c, "t") { get(c, "t").clone() } else { json!(0) };
                let t = dt::py_float(&t)?;
                let mut colors = Vec::new();
                for pair in py::list(get(c, "colors")).iter().take(8) {
                    let items = crate::pyshared::pyv::iter(pair).map_err(JobError::from)?;
                    if items.len() != 2 {
                        let n = items.len();
                        return Err(JobError::value(if n > 2 { "too many values to unpack (expected 2)".to_string() } else { format!("not enough values to unpack (expected 2, got {n})") }));
                    }
                    colors.push(format!("{} {}%", py::fstr(&items[0]), dt::format_g(&items[1])?));
                }
                shown_captures.push(dict(vec![
                    ("t", py::float(dt::round1(t))),
                    ("size", s(&format!("{}x{}", py::fstr(get(c, "width")), py::fstr(get(c, "height"))))),
                    ("colors", s(&colors.join(", "))),
                ]));
            }
            py::set(&mut feedback, "screen_captures", Value::Array(shown_captures));
        }
        let screen_text = py::str_of(screen).replace([' ', '#'], "");
        let shown: Vec<&str> = screen_text.split(',').filter(|c| !c.is_empty()).collect();
        if !shown.is_empty() && py::truthy(get(&result, "ok")) {
            let mut phases = vec![format!("from the start: exactly {} flat colors #{}", shown.len(), shown.join(", #"))];
            if py::truthy(screen_after) {
                let after_text = py::str_of(screen_after).replace([' ', '#'], "");
                let Some((at, after)) = after_text.split_once(':') else {
                    return Err(JobError::value("not enough values to unpack (expected 2, got 1)"));
                };
                let later: Vec<&str> = after.split(',').filter(|c| !c.is_empty()).collect();
                phases.push(format!("from second {at}: exactly {} flat colors #{}", later.len(), later.join(", #")));
            }
            let received = if captures.is_empty() { "" } else { "screen_captures shows the colours the app's capture really received. " };
            py::set(&mut feedback, "known_input", s(&format!("The host covered the display with {} (equal vertical stripes). The menu bar, the Dock when shown and the app's own window stay above the stripes, and a capture of the screen includes them: {received}Compare the window's answers in the timeline with this, value by value. If they do not match what the request asks the app to report about this screen, the app is wrong: find the cause and fix it before finish.", phases.join("; "))));
        }
        if !text::strip(&stderr).is_empty() {
            py::set(&mut feedback, "stderr", s(&tail(&dt::failure_focus(&stderr), 1500)));
        }
        Ok(feedback)
    }

    /// A recorded run: ['/bin/sh', '-c', line] goes through the shell, anything else is one
    /// program.
    pub async fn run_argv(&self, h: &Host<'_>, argv: &[Value], timeout: Value, stdin: Value) -> JR<Value> {
        if argv.len() == 3 && argv[0].as_str() == Some(dt::SHELL_ARGV[0]) && argv[1].as_str() == Some(dt::SHELL_ARGV[1]) {
            return h.workspace.run_shell(argv[2].clone(), h.cancel.as_value(), timeout, stdin).await;
        }
        h.workspace.run_command(Value::Array(argv.to_vec()), Some(h.cancel.as_value()), timeout, Some(stdin)).await
    }

    /// The run for a command line: one allowlisted program with plain arguments keeps the direct
    /// path (python -I, argument checks); with the shell on, anything else is a shell line,
    /// including what shlex cannot split (a here-document with an apostrophe). ValueError when
    /// neither fits.
    pub fn command_argv(&self, command: &str) -> JR<Vec<Value>> {
        let argv = pycompat::shlex::split(command, false).ok();
        let plain = argv.as_ref().is_some_and(|a| !a.is_empty() && (dt::COMMAND_TOOLS.contains(&a[0].as_str()) || a[0] == "build/app"));
        if self.a().shell && !text::strip(command).is_empty() && (argv.is_none() || !plain || dt::shell_syntax(command)) {
            // argv[0] of an empty split raises IndexError in Python; an empty command line never
            // reaches here (strip() is empty).
            if argv.as_ref().is_some_and(|a| a.is_empty()) {
                return Err(JobError::raise("IndexError", "list index out of range"));
            }
            return Ok(vec![s(dt::SHELL_ARGV[0]), s(dt::SHELL_ARGV[1]), s(command)]);
        }
        match argv {
            None => Err(JobError::value("invalid_command")),
            Some(a) => Ok(a.into_iter().map(Value::String).collect()),
        }
    }

    /// `own`: Arc's own call (a helper's command never moves to the background).
    pub async fn run_command(&self, h: &Host<'_>, command: &str, turn: i64, stdin: &Value, own: bool) -> JR<Value> {
        // `cargo build|test|run` is not a program the sandbox starts by name (build 22, m3: exit 127):
        // it runs as the cargo checks, offline on the mirror, and `cargo run` then runs build/app.
        // Where the terminal is a normal one (protected, ask, open) cargo is cargo: no detour.
        let strict = h.workspace.terminal() == "strict";
        if let Some((verb, rest)) = cargo_verb(command).filter(|_| strict) {
            let profile = if verb == "test" { "cargo_test" } else { "cargo_build" };
            let check = dict(vec![("profile", s(profile)), ("path", s(""))]);
            self.progress_event(h, Some("check"), true, vec![("checks_started", self.bump("checks_started"))]);
            let row = self.run_one_check(h, &check, turn, "actor").await?;
            let mut feedback = self.check_feedback(h, &check, &row)?;
            py::set(&mut feedback, "host_note", s(&format!("The host ran `{}` as run_check {profile} (offline, crates from the mirror).", command.trim())));
            if verb == "run" && py::truthy(get(&row, "ok")) {
                let ran = self.run_command_with(h, &format!("./build/app {rest}").trim().to_string(), turn, stdin, true, own).await?;
                py::set(&mut feedback, "run", ran);
            }
            return Ok(feedback);
        }
        self.run_command_with(h, command, turn, stdin, true, own).await
    }

    /// The open terminal installs as the Mac does; only when an install found no network (the Mac is
    /// offline) is it told of the local copy of common packages, where it is and how npm, pip and cargo
    /// read it (founder decision 2026-11-30). None otherwise, or without the copy.
    pub fn offline_copy_note(&self, h: &Host<'_>, command: &str, output: &str) -> Option<String> {
        let installs = command.split(|c: char| c.is_whitespace() || ";&|()".contains(c)).any(|w| matches!(w.rsplit('/').next().unwrap_or(w), "npm" | "npx" | "pip" | "pip3" | "cargo" | "pnpm" | "yarn") || w == "pip");
        let lower = output.to_lowercase();
        let offline = ["enotfound", "eai_again", "could not resolve host", "couldn't resolve host", "temporary failure in name resolution",
            "nodename nor servname", "failed to establish a new connection", "network is unreachable", "getaddrinfo"].iter().any(|sign| lower.contains(sign));
        if !installs || !offline || !h.workspace.has("commands") {
            return None;
        }
        let facts = h.workspace.commands().ok()?;
        let manifest = std::path::PathBuf::from(facts["mirror_manifest"].as_str()?);
        let root = manifest.parent()?;
        let mut ways = Vec::new();
        // The wheels of the Python this terminal runs (python3 3.12 reads python/cp312).
        let tag = facts["versions"]["python3"].as_str().and_then(|v| v.split_whitespace().last()).and_then(|v| {
            let mut parts = v.split('.');
            Some(format!("cp{}{}", parts.next()?, parts.next()?))
        });
        if let Some(wheels) = tag.map(|tag| root.join("python").join(tag)).filter(|dir| dir.is_dir()) {
            ways.push(format!("pip install --no-index --find-links '{}' NAME", wheels.display()));
        }
        if root.join("npm/cache").is_dir() {
            ways.push(format!("cp -Rc '{}' .npm-copy && npm install --offline --cache .npm-copy NAME", root.join("npm/cache").display()));
        }
        if root.join("cargo/vendor").is_dir() {
            ways.push(format!("cargo build --offline --config 'source.crates-io.replace-with=\"copy\"' --config 'source.copy.directory=\"{}\"'", root.join("cargo/vendor").display()));
        }
        (!ways.is_empty()).then(|| format!(
            "The Mac has no network now. Earendel keeps a local copy of common packages at {} (the list with versions: {}). Install from it: {}. A package not in it cannot be installed until the network is back: do without it and say so.",
            root.display(), manifest.display(), ways.join("; ")
        ))
    }

    /// A command that could not reach a port a running background server asked for: in the
    /// protected terminal that server is served on a leased port and said which in its output
    /// (`earendel: port N is served on 127.0.0.1:X`, the sandbox's preloads). The note names it, so
    /// the next request goes there (audit 2026-11-29: Express on 3000, curl localhost:3000).
    pub fn served_port_note(&self, output: &str) -> Option<String> {
        let served = pycompat::pyre!(r"earendel: port (\d+) is served on 127\.0\.0\.1:(\d+)");
        let runs: Vec<String> = self.st().tl.background.iter().filter(|r| r.handle.finished().is_none()).map(|r| r.handle.output_since(0).0).collect();
        for printed in runs {
            for found in served.finditer(&printed) {
                let (Some(asked), Some(port)) = (found.group(1), found.group(2)) else { continue };
                let named = [format!(":{asked}"), format!("port {asked}"), format!("Port {asked}")];
                if named.iter().any(|n| output.contains(n.as_str())) {
                    return Some(format!(
                        "The background server that asked for port {asked} is served on 127.0.0.1:{port} in this job (only the ports in $EARENDEL_TEST_PORTS listen here): connect to http://127.0.0.1:{port}/ instead. On the person's Mac it keeps port {asked}."
                    ));
                }
            }
        }
        None
    }

    /// An ended run whose output was cut, kept so command_status reads all of it: its id. Only the
    /// last [`KEPT_OUTPUTS`] such runs are kept (each holds up to 4 MiB).
    pub(crate) fn keep_output(&self, command: &str, handle: std::sync::Arc<dyn crate::jobs_host::Background>) -> u64 {
        self.tl(|t| {
            t.background_ids += 1;
            let id = t.background_ids;
            t.background.push(BackgroundRun { id, command: command.to_string(), handle, read: 0, tail_shown: true, kept: true, moved: false, noted: false });
            // Only kept outputs give way: a background command's unread end stays.
            let kept: Vec<u64> = t.background.iter().filter(|r| r.kept).map(|r| r.id).collect();
            if kept.len() > KEPT_OUTPUTS {
                let drop: BTreeSet<u64> = kept[..kept.len() - KEPT_OUTPUTS].iter().copied().collect();
                t.background.retain(|r| !drop.contains(&r.id));
            }
            id
        })
    }

    /// Whether this job changed the project's files (a delivery made at an engine failure or an error
    /// carries only what the job did; an unchanged project keeps the failure's own words).
    pub fn changed_since_start(&self, h: &Host<'_>) -> JR<bool> {
        let start = self.st().tl.start_state.clone();
        Ok(start.is_none() || start.as_deref() != Some(self.source_state(h)?.as_str()))
    }

    /// The id of a background command that has not ended yet.
    pub fn background_running(&self) -> Option<u64> {
        self.st().tl.background.iter().find(|r| r.handle.finished().is_none()).map(|r| r.id)
    }

    /// Stop every background command (finish, the job's end); their results are no longer read.
    pub fn stop_background(&self) {
        let runs = std::mem::take(&mut self.st().tl.background);
        for run in &runs {
            run.handle.stop();
        }
        // The sandbox is free again only once each run has ended (its process group is killed at once).
        let started = std::time::Instant::now();
        while runs.iter().any(|r| r.handle.finished().is_none()) && started.elapsed() < std::time::Duration::from_secs(10) {
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
    }

    /// `run_command` with background "true": the same approval and sandbox, and the turn goes on;
    /// command_status reads it. It runs until it ends, until finish or the job's end, or until the
    /// model stops it: no wall clock and no idle stop (a server waits for requests by design).
    pub async fn start_background(&self, h: &Host<'_>, command: &str, turn: i64, stdin: &Value) -> JR<Value> {
        let refuse = |reason: &str, detail: &str| dict(vec![("ok", json!(false)), ("reason", s(reason)), ("detail", s(detail))]);
        if !self.a().shell {
            return Ok(refuse("background_unavailable", "This job runs one program at a time without a shell: run the command without background."));
        }
        if let Some(id) = self.background_running() {
            return Ok(refuse("background_running", &format!("Background command {id} is still running: read it with command_status, or stop it first.")));
        }
        if text::strip(command).is_empty() || command.contains('\0') {
            return Ok(dict(vec![("ok", json!(false)), ("reason", Reason::InvalidCommand.value()), ("detail", s("The command line could not be read: give one command line with balanced quotes, such as python3 main.py \"a b\"."))]));
        }
        if !stdin.is_null() && !py::is_str(stdin) {
            return Ok(dict(vec![("ok", json!(false)), ("reason", Reason::InvalidCommandInput.value()), ("detail", s("stdin is the text the program reads, as one string."))]));
        }
        let argv = match self.command_argv(command) {
            Ok(argv) => argv,
            Err(e) if e.is_exception() => return Ok(dict(vec![("ok", json!(false)), ("reason", Reason::InvalidCommand.value()), ("detail", s("The command line could not be read: give one command line with balanced quotes, such as python3 main.py \"a b\"."))])),
            Err(e) => return Err(e),
        };
        if let Some(denied) = self.approve(h, &argv, command, turn).await? {
            return Ok(denied);
        }
        let stdin_bytes = if stdin.is_null() { None } else { Some(py::encode(stdin)?) };
        let limit = self.remaining(h)?.max(1.0);
        // The venv first, off the event loop (it may take a minute with pytest from the mirror).
        h.workspace.prepare_background(command).await?;
        let Some(handle) = h.workspace.start_shell(command, limit, stdin_bytes)? else {
            return Ok(refuse("background_unavailable", "This workspace cannot run commands in the background: run the command without background."));
        };
        // A background command runs at the workspace's level («Chiedi» keeps it protected: it is not asked).
        if h.workspace.terminal() == "open" {
            self.delivery_note(tr(crate::developer_checker::OPEN_TERMINAL_NOTE).to_string());
        }
        let ports = handle.ports();
        let id = self.tl(|t| {
            t.background_ids += 1;
            let id = t.background_ids;
            t.background.push(BackgroundRun { id, command: command.to_string(), handle, read: 0, tail_shown: false, kept: false, moved: false, noted: false });
            id
        });
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("background")), ("id", json!(id)), ("command", s(text::head(&text::split_ws(command).join(" "), 200)))]));
        let mut detail = format!("Started. Read its output with command_status id=\"{id}\". It runs until it ends, until finish, or until you stop it with command_status stop=\"true\"; run_command and file edits can go on beside it.");
        // The open terminal is the Mac's: a server listens where it likes, and no port is leased to it.
        let ports = if h.workspace.terminal() == "open" { Vec::new() } else { ports };
        if let Some(first) = ports.first() {
            detail.push_str(&format!(" A server it starts must listen on 127.0.0.1 at one of ports (its $EARENDEL_TEST_PORTS); a Node or Python server that asks for another port is served on one of them and prints which (read it with command_status). While it runs, run_command can connect to these numbers, e.g. http://127.0.0.1:{first}/ (a later command's own $EARENDEL_TEST_PORTS are other ports)."));
        }
        let mut out = dict(vec![("ok", json!(true)), ("id", json!(id)), ("running", json!(true)), ("detail", s(&detail))]);
        if !ports.is_empty() {
            py::set(&mut out, "ports", json!(ports));
        }
        Ok(out)
    }

    /// `command_status`: what a background command printed since the last call and, once it has
    /// ended, how; `stop` ends it first. An ended command is reported once, then forgotten.
    pub fn command_status(&self, h: &Host<'_>, id: &str, stop: bool) -> Value {
        let found = id.trim().parse::<u64>().ok().and_then(|n| self.st().tl.background.iter().find(|r| r.id == n).cloned());
        let Some(run) = found else {
            let ids: Vec<u64> = self.st().tl.background.iter().map(|r| r.id).collect();
            return dict(vec![("ok", json!(false)), ("reason", Reason::UnknownCommandId.value()), ("running", json!(ids))]);
        };
        if stop {
            run.handle.stop();
            // The process group is killed at once; wait briefly for the run to report.
            let started = std::time::Instant::now();
            while run.handle.finished().is_none() && started.elapsed() < std::time::Duration::from_secs(5) {
                std::thread::sleep(std::time::Duration::from_millis(50));
            }
        }
        let ended = run.handle.finished();
        let (raw, next, missed) = run.handle.bytes_since(run.read);
        let root = self.root_prefix(h).unwrap_or_default();
        let cap = self.tcfg().output_excerpt_bytes.max(1);
        // Audit 2026-11-29: the middle of a long output was cut and the read moved past it, so it could
        // never be read. Now one part at a time (ending at a line when one ends in the second half),
        // and the read moves only past what was shown. The cut is made in the raw bytes the offsets
        // count (review 2026-11-29: text decoded lossily is longer than non-UTF-8 bytes, and the read
        // went backwards).
        let shown = if raw.len() > cap {
            match raw[..cap].iter().rposition(|&b| b == b'\n') {
                Some(line) if line + 1 > cap / 2 => line + 1,
                _ => {
                    // Do not split a UTF-8 character: back off over at most 3 continuation bytes.
                    let mut end = cap;
                    while end > cap.saturating_sub(3).max(1) && raw[end] & 0xC0 == 0x80 {
                        end -= 1;
                    }
                    end
                }
            }
        } else {
            raw.len()
        };
        let more = shown < raw.len();
        let read = next - raw.len() + shown;
        let mut out = dict(vec![("ok", json!(true)), ("id", json!(run.id)), ("running", json!(ended.is_none()))]);
        py::set(&mut out, "output", s(&without_root(&s(&String::from_utf8_lossy(&raw[..shown])), &root)));
        // Review 2026-11-29: a failed build's error is at the end of its log, many parts away. Once the
        // command has ended, its last lines come with the first part, once; the read does not move.
        let tail = (more && ended.is_some() && !run.tail_shown).then(|| {
            let rest = &raw[shown..];
            let want = (cap / 2).max(1).min(rest.len());
            let from = rest.len() - want;
            let from = match rest[from..].iter().position(|&b| b == b'\n') {
                Some(line) if from > 0 && line + 1 < want / 2 => from + line + 1,
                _ => from,
            };
            String::from_utf8_lossy(&rest[from..]).into_owned()
        });
        if more {
            py::set(&mut out, "more", json!(true));
            py::set(&mut out, "detail", s("More output follows: call command_status again to read the next part."));
        }
        if let Some(tail) = &tail {
            py::set(&mut out, "tail", s(&without_root(&s(tail), &root)));
            py::set(&mut out, "detail", s("The command has ended: `tail` holds the last lines of its output. More output follows the part shown; call command_status again to read it in order if you need it."));
        }
        if missed > 0 {
            py::set(&mut out, "missed_bytes", json!(missed));
        }
        self.tl(|t| {
            if let Some(r) = t.background.iter_mut().find(|r| r.id == run.id) {
                r.read = read;
                r.tail_shown |= tail.is_some();
            }
            if ended.is_some() && !more {
                t.background.retain(|r| r.id != run.id);
            }
        });
        if more {
            py::set(&mut out, "remaining_bytes", json!(raw.len() - shown));
        }
        if let Some(result) = ended {
            for key in ["exit_code", "timed_out", "cancelled", "reason"] {
                if !get(&result, key).is_null() {
                    py::set(&mut out, key, get(&result, key).clone());
                }
            }
            // A run moved to the background that the sandbox stopped: why, from all it printed.
            let (all, _, _) = run.handle.bytes_since(0);
            let printed = String::from_utf8_lossy(&all).into_owned();
            if let Some(note) = still_open_note(&printed, py::truthy(get(&result, "timed_out")) && !stop, get(&result, "reason").as_str()) {
                py::set(&mut out, "still_open", s(&note));
            }
            // Arc's own command, moved because it ran long: once it ends it is a fact of what ran, as
            // a foreground run is (review 2026-11-29: the longest runs were missing from the delivery).
            if run.moved && !run.noted {
                let ran = dt::without_comments(&run.command);
                if !ran.is_empty() {
                    let mut fact = dict(vec![("ok", json!(py::truthy(get(&result, "ok")))), ("exit_code", get(&result, "exit_code").clone())]);
                    py::set(&mut fact, "stdout", s(&without_root(&s(&printed), &root)));
                    self.note_ran(&ran_key(&ran), &ran, &fact);
                }
                self.tl(|t| {
                    if let Some(r) = t.background.iter_mut().find(|r| r.id == run.id) {
                        r.noted = true;
                    }
                });
            }
        }
        out
    }

    /// Impostazioni › Sicurezza › Approvazione dei comandi for one command: None when it may run,
    /// else the result the model reads.
    async fn approve(&self, h: &Host<'_>, argv: &[Value], command: &str, turn: i64) -> JR<Option<Value>> {
        let Some(gate) = crate::command_approval::installed() else { return Ok(None) };
        let words: Vec<String> = argv.iter().map(py::str_of).collect();
        let left = (self.remaining(h)? - 30.0).max(0.0).min(self.tcfg().person_wait_s);
        let cancel = h.cancel;
        let chat = self.st().tl.chat_id.clone();
        let asked = monotonic();
        self.in_flight_waiting(true);
        let yes = crate::command_approval::approved_with(gate, &words, "lavoro", &chat, left, &|| cancel.is_set()).await;
        self.in_flight_waiting(false);
        self.pause_clock(monotonic() - asked, "approval");
        if yes {
            return Ok(None);
        }
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("command_denied")), ("command", s(text::head(&text::split_ws(command).join(" "), 200)))]));
        if h.cancel.is_set() {
            return Err(JobError::cancelled());
        }
        Ok(Some(dict(vec![("ok", json!(false)), ("reason", s(crate::command_approval::DENIED)), ("detail", s(earendel_i18n::tr(crate::command_approval::DENIED_DETAIL)))])))
    }

    /// «Chiedi» (Impostazioni › Sicurezza › Terminale di Arc): the person's yes for one command that
    /// goes outside the project. No gate (bench, tests) is a no: nobody can be asked.
    async fn approve_outside(&self, h: &Host<'_>, argv: &[Value], command: &str, turn: i64, why: &str) -> JR<bool> {
        let words: Vec<String> = argv.iter().map(py::str_of).collect();
        let left = (self.remaining(h)? - 30.0).max(0.0).min(self.tcfg().person_wait_s);
        let cancel = h.cancel;
        let chat = self.st().tl.chat_id.clone();
        let asked = monotonic();
        self.in_flight_waiting(true);
        let yes = match crate::command_approval::installed() {
            Some(gate) => crate::command_approval::approved_outside(gate, &words, why, "lavoro", &chat, left, &|| cancel.is_set()).await,
            None => false,
        };
        self.in_flight_waiting(false);
        self.pause_clock(monotonic() - asked, "approval");
        let phase = if yes { "command_opened" } else { "command_denied" };
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s(phase)), ("command", s(text::head(&text::split_ws(command).join(" "), 200)))]));
        if !yes && h.cancel.is_set() {
            return Err(JobError::cancelled());
        }
        Ok(yes)
    }

    /// One command in the open terminal (the open level, or a yes in «Chiedi»).
    async fn run_argv_open(&self, h: &Host<'_>, argv: &[Value], timeout: Value, stdin: Value) -> JR<Value> {
        let line = if argv.len() == 3 && argv[0].as_str() == Some(dt::SHELL_ARGV[0]) && argv[1].as_str() == Some(dt::SHELL_ARGV[1]) {
            py::str_of(&argv[2])
        } else {
            argv.iter().map(|a| earendel_sandbox::terminal::shell_quote(&py::str_of(a))).collect::<Vec<_>>().join(" ")
        };
        h.workspace.run_shell_open(s(&line), h.cancel.as_value(), timeout, stdin).await
    }

    /// The shell line a foreground command runs as when it may move to the background: the shell's
    /// own line, or in a normal terminal a program with its arguments quoted (as the sandbox runs it);
    /// None for the strict terminal's direct program runs, which keep their own path.
    fn handover_line(&self, h: &Host<'_>, argv: &[Value]) -> Option<String> {
        if argv.len() == 3 && argv[0].as_str() == Some(dt::SHELL_ARGV[0]) && argv[1].as_str() == Some(dt::SHELL_ARGV[1]) {
            return argv[2].as_str().map(str::to_string);
        }
        (h.workspace.terminal() != "strict" && !argv.is_empty())
            .then(|| argv.iter().map(|a| earendel_sandbox::terminal::shell_quote(&py::str_of(a))).collect::<Vec<_>>().join(" "))
    }

    /// A foreground command (founder decision 2026-11-29): run as a background run the job waits for
    /// up to [`dt::COMMAND_WAIT_S`]; one still running then is moved to the background instead of
    /// stopped, and the model is told so. Not for a helper's command (it would outlive its report),
    /// beside a running background command (there is one background slot), without a shell, or for
    /// the strict terminal's direct program runs: those run to their end on the job's own path, with
    /// only the sandbox's idle stop.
    async fn run_or_hand_over(&self, h: &Host<'_>, argv: &[Value], command: &str, timeout: Value, stdin: Value, handover: bool, turn: i64) -> JR<Ran> {
        let line = self.handover_line(h, argv);
        let ready = handover && self.a().shell && h.workspace.has(dt::HANDOVER) && self.background_running().is_none();
        let Some(line) = line.filter(|_| ready) else {
            return Ok(Ran::Done(self.run_argv(h, argv, timeout, stdin).await?, None));
        };
        let limit = py::num(&timeout).unwrap_or(1.0).max(1.0);
        // The venv first, off the event loop, as for a background command.
        h.workspace.prepare_background(&line).await?;
        let Some(handle) = h.workspace.start_shell_idle(&line, limit, py::bytes_of(&stdin), earendel_sandbox::runs::IDLE_STOP_S)? else {
            return Ok(Ran::Done(self.run_argv(h, argv, timeout, stdin).await?, None));
        };
        let wait = self.tcfg().command_wait_s;
        let started = monotonic();
        loop {
            if let Some(result) = handle.finished() {
                return Ok(Ran::Done(result, Some(handle)));
            }
            if h.cancel.is_set() {
                handle.stop();
                let asked = std::time::Instant::now();
                while handle.finished().is_none() && asked.elapsed() < std::time::Duration::from_secs(5) {
                    tokio::time::sleep(std::time::Duration::from_millis(20)).await;
                }
                return Err(JobError::cancelled());
            }
            if monotonic() - started >= wait {
                // It may have ended right now: then it is a result, not a run to move.
                if let Some(result) = handle.finished() {
                    return Ok(Ran::Done(result, Some(handle)));
                }
                break;
            }
            tokio::time::sleep(std::time::Duration::from_millis(50)).await;
        }
        if h.workspace.terminal() == "open" {
            self.delivery_note(tr(crate::developer_checker::OPEN_TERMINAL_NOTE).to_string());
        }
        let ports = if h.workspace.terminal() == "open" { Vec::new() } else { handle.ports() };
        let id = self.tl(|t| {
            t.background_ids += 1;
            let id = t.background_ids;
            t.background.push(BackgroundRun { id, command: command.to_string(), handle, read: 0, tail_shown: false, kept: false, moved: true, noted: false });
            id
        });
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("background")), ("id", json!(id)), ("moved", json!(true)), ("command", s(text::head(&text::split_ws(command).join(" "), 200)))]));
        let mut out = self.command_status(h, &id.to_string(), false);
        let minutes = (wait / 60.0).round() as i64;
        let mut detail = format!(
            "Still running after {} so the host moved it to the background instead of stopping it: it goes on. Read the rest of its output and its exit code with command_status id=\"{id}\"; stop it with stop=\"true\". Files can be edited while it runs. It is stopped only if it prints nothing and uses no CPU for {} s.",
            if minutes >= 1 { format!("{minutes} minutes,") } else { format!("{} s,", wait.round() as i64) },
            earendel_sandbox::runs::IDLE_STOP_S.round() as i64
        );
        if py::truthy(get(&out, "more")) {
            detail.push_str(" More of what it printed so far follows: command_status reads it in order.");
        }
        py::set(&mut out, "moved_to_background", json!(true));
        py::set(&mut out, "detail", s(&detail));
        if !ports.is_empty() {
            py::set(&mut out, "ports", json!(ports));
        }
        Ok(Ran::Moved(out))
    }

    /// `run_command(command, turn, stdin, rebuild)`; `handover`: Arc's own command, which may move to
    /// the background ([`Self::run_or_hand_over`]).
    pub async fn run_command_with(&self, h: &Host<'_>, command: &str, turn: i64, stdin: &Value, rebuild: bool, handover: bool) -> JR<Value> {
        let argv = match self.command_argv(command) {
            Ok(argv) => argv,
            Err(e) if e.is("ValueError") => return Ok(dict(vec![("ok", json!(false)), ("reason", Reason::InvalidCommand.value()), ("detail", s("The command line could not be read: give one command line with balanced quotes, such as python3 main.py \"a b\"."))])),
            Err(e) => return Err(e),
        };
        if !stdin.is_null() && !py::is_str(stdin) {
            return Ok(dict(vec![("ok", json!(false)), ("reason", Reason::InvalidCommandInput.value()), ("detail", s("stdin is the text the program reads, as one string."))]));
        }
        // A library is installed with install_package: it prepares build/venv with its own Python,
        // the one the delivery tells the person to use. `pip install --target` (i2) left the person's
        // python3 without the library.
        let level = h.workspace.terminal();
        // In a normal terminal there is one Python (build/venv, first on the PATH): a plain
        // `pip install x` installs there, as the model expects. Only an install somewhere else
        // (--target, --user) would leave python3 and the person without the library.
        if matches!(level.as_str(), "protected" | "ask") && pip_install(command) && pip_elsewhere(command) {
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("pip_install_elsewhere")), ("command", s(text::head(command, 200)))]));
            return Ok(dict(vec![
                ("ok", json!(false)),
                ("reason", s("pip_install_elsewhere")),
                ("detail", s("Install with a plain `pip install NAME` (no --target, --user or --prefix): it goes into the project's own Python, build/venv, which is the python3 of this terminal and the one the person is told to use.")),
            ]));
        }
        if level == "strict" && pip_install(command) {
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("use_install_package")), ("command", s(text::head(command, 200)))]));
            return Ok(dict(vec![
                ("ok", json!(false)),
                ("reason", s("use_install_package")),
                ("detail", s("Install libraries with the install_package tool (ecosystem \"pip\", one name per call), not with pip in a command: it prepares build/venv with its own Python, and the person is told to run the program with build/venv/bin/python3. Then run your program with build/venv/bin/python3 too.")),
            ]));
        }
        let mut rebuilt = None;
        if rebuild && dt::runs_app(command) {
            let (note, failure) = self.rebuild_if_stale(h, turn).await?;
            if let Some(failure) = failure {
                return Ok(failure);
            }
            rebuilt = note;
        }
        // Impostazioni › Sicurezza › Approvazione dei comandi: the job waits for the person's yes
        // (never past its deadline); a no is a result the model reads, and nothing runs.
        if let Some(denied) = self.approve(h, &argv, command, turn).await? {
            return Ok(denied);
        }
        let stdin_bytes = if stdin.is_null() { Value::Null } else { py::bytes_value(&py::encode(stdin)?) };
        // No wall-clock limit of the command's own (founder decision 2026-11-29; it had 120 s, builds and
        // tests 600 s): the job's remaining time. The sandbox stops a run only once it printed nothing and
        // used no CPU for a while, and a run still going after COMMAND_WAIT_S is moved to the background.
        let timeout = py::float(self.remaining(h)?);
        // «Chiedi»: a command that names the network or a folder outside the project is asked
        // before it runs; one that stops at the wall is asked afterwards. A yes runs that one
        // command in the open terminal; a no leaves it where the protected terminal left it.
        let mut opened = level == "open";
        let mut ran: Option<std::sync::Arc<dyn crate::jobs_host::Background>> = None;
        let denied = |why: &str| dict(vec![("ok", json!(false)), ("reason", s(crate::command_approval::DENIED)), ("detail", s(&format!("The person did not allow this command outside the project ({why}). Do the work inside the project folder, without the network, or explain in your answer why it is needed.")))]);
        let result = if level == "ask" {
            let root = self.root_prefix(h)?;
            match goes_outside(command, &root) {
                Some(kind) => {
                    if !self.approve_outside(h, &argv, command, turn, &outside_why(kind, false)).await? {
                        return Ok(denied(kind));
                    }
                    opened = true;
                    self.run_argv_open(h, &argv, timeout, stdin_bytes).await?
                }
                None => {
                    let first = match self.run_or_hand_over(h, &argv, command, timeout.clone(), stdin_bytes.clone(), handover, turn).await? {
                        Ran::Done(result, run) => {
                            ran = run;
                            result
                        }
                        Ran::Moved(out) => return Ok(out),
                    };
                    let output = format!("{}\n{}", py::str_or_empty(get(&first, "stdout")), py::str_or_empty(get(&first, "stderr")));
                    let sign = if py::truthy(get(&first, "ok")) || py::truthy(get(&first, "cancelled")) || h.cancel.is_set() { None } else { wall_sign_in(&output, &root) };
                    match sign {
                        Some(kind) if self.approve_outside(h, &argv, command, turn, &outside_why(kind, true)).await? => {
                            opened = true;
                            ran = None;
                            let left = py::float(self.remaining(h)?);
                            self.run_argv_open(h, &argv, left, stdin_bytes).await?
                        }
                        _ => first,
                    }
                }
            }
        } else {
            match self.run_or_hand_over(h, &argv, command, timeout, stdin_bytes, handover, turn).await? {
                Ran::Done(result, run) => {
                    ran = run;
                    result
                }
                Ran::Moved(out) => return Ok(out),
            }
        };
        if opened && get(&result, "backend").as_str() == Some("open") {
            self.delivery_note(tr(crate::developer_checker::OPEN_TERMINAL_NOTE).to_string());
        }
        let is_shell = argv.len() >= 2 && argv[0].as_str() == Some(dt::SHELL_ARGV[0]) && argv[1].as_str() == Some(dt::SHELL_ARGV[1]);
        let program = if is_shell { s("sh") } else { argv.first().cloned().unwrap_or(s("")) };
        let root = self.root_prefix(h)?;
        let mut row = dict(vec![("step", json!(turn)), ("phase", s("command")), ("program", program)]);
        if let Some(m) = py::plain_dict(&result) {
            for (k, v) in m {
                if !["artifacts", "stdout", "stderr"].contains(&k.as_str()) {
                    py::set(&mut row, k, v.clone());
                }
            }
        }
        // The run as typed, whole (its lines and its length: live 2026-11-30, a long `&&` chain cut at 200
        // characters left the delivery no run to show), and the head of what it printed: the delivery
        // quotes a real run (S4, 2026-10-28); the display shortens it.
        let stdout = if py::truthy(get(&result, "stdout")) { py::str_of(get(&result, "stdout")) } else { String::new() };
        py::set(&mut row, "command", s(command.trim()));
        py::set(&mut row, "with_stdin", json!(!stdin.is_null()));
        py::set(&mut row, "stdout_head", s(text::head(&stdout.replace(&root, ""), 200)));
        self.history_push(row);
        if h.cancel.is_set() || py::truthy(get(&result, "cancelled")) {
            return Err(JobError::cancelled());
        }
        let blocked = ["command_not_allowed", "invalid_command", "command_too_long", "missing_built_program", "command_path_outside_project", "workspace_busy"];
        if !argv.is_empty() && !get(&result, "reason").as_str().is_some_and(|r| blocked.contains(&r)) {
            self.note_input_run(h, &argv, stdin)?;
            if argv.len() > 1 && argv[0].as_str().is_some_and(|p| ["python3", "python", "node"].contains(&p)) {
                let snapshot = self.source_snapshot(h)?;
                if snapshot.contains_key(&py::str_of(&argv[1])) {
                    let run = dict(vec![("argv", Value::Array(argv.clone())), ("stdin", stdin.clone())]);
                    self.tl(|t| t.program_run = Some(run));
                }
            }
        }
        let root = self.root_prefix(h)?;
        let mut feedback = dict(vec![
            ("ok", json!(py::truthy(get(&result, "ok")))),
            ("exit_code", get(&result, "exit_code").clone()),
            ("timed_out", json!(py::truthy(get(&result, "timed_out")))),
        ]);
        if let Some(rebuilt) = &rebuilt {
            py::set(&mut feedback, "rebuilt_first", s(rebuilt));
        }
        let wall = if level == "strict" || opened || py::truthy(get(&result, "ok")) {
            None
        } else {
            wall_sign_in(&format!("{}\n{}", py::str_or_empty(get(&result, "stdout")), py::str_or_empty(get(&result, "stderr"))), &self.root_prefix(h)?)
        };
        let output = format!("{}\n{}", py::str_or_empty(get(&result, "stdout")), py::str_or_empty(get(&result, "stderr")));
        if let Some(note) = self.stray_note(h)? {
            py::set(&mut feedback, "host_note", s(&note));
        } else if let Some(note) = (opened && !py::truthy(get(&result, "ok"))).then(|| self.offline_copy_note(h, command, &output)).flatten() {
            py::set(&mut feedback, "host_note", s(&note));
        } else if let Some(note) = (!opened && !py::truthy(get(&result, "ok"))).then(|| self.served_port_note(&output)).flatten() {
            py::set(&mut feedback, "host_note", s(&note));
        } else if let Some(kind) = wall {
            let output = format!("{}\n{}", py::str_or_empty(get(&result, "stdout")), py::str_or_empty(get(&result, "stderr")));
            py::set(&mut feedback, "host_note", s(&wall_note(kind, &output)));
        } else if let Some(note) = (level != "strict" && !opened && !py::truthy(get(&result, "ok")))
            .then(|| terminal_limit_note(&format!("{}\n{}", py::str_or_empty(get(&result, "stdout")), py::str_or_empty(get(&result, "stderr")))))
            .flatten()
        {
            py::set(&mut feedback, "host_note", s(note));
        } else if level == "strict"
            && get(&result, "reason").as_str() != Some("command_not_allowed")
            && py::str_or_empty(get(&result, "stderr")).to_lowercase().contains("operation not permitted")
            && listen_note(&py::str_or_empty(get(&result, "stderr"))).is_none()
        {
            // A plain command too (final28r H-046: `mkdir -p x` alone), and the way for a binary
            // file, which write_file cannot hold: the job had base64-encoded a picture for 29 minutes.
            py::set(&mut feedback, "host_note", s("The sandbox refused that: commands read the project, write only in build/ and reach only the loopback ports in $EARENDEL_TEST_PORTS. Create or change project text files and folders with write_file or apply_edit. A binary file (an image, an archive) is copied inside build/ with cp, for example cp build/in/photo.png build/1234.png; say in your answer where it is. A program that keeps its own data file (a list, a saved state) keeps it where the person runs it, never under build/: to try it here, run it from a folder under build/, for example mkdir -p build/try && cd build/try && python3 ../../main.py."));
        }
        for key in ["reason", "commands"] {
            if py::truthy(get(&result, key)) {
                py::set(&mut feedback, key, get(&result, key).clone());
            }
        }
        if get(&result, "reason").as_str() == Some("command_too_long") {
            py::set(&mut feedback, "detail", s(&format!(
                "A command line holds at most {} characters. Write a long file with write_file (in parts with apply_edit if it is very long), or pass long input with stdin, then run a short command.",
                earendel_sandbox::workspace::MAX_SHELL_CHARS
            )));
        }
        let cap = self.tcfg().output_excerpt_bytes;
        let failed = !py::truthy(get(&result, "ok"));
        let mut cut = false;
        for stream in ["stdout", "stderr"] {
            if py::truthy(get(&result, stream)) {
                let text = without_root(get(&result, stream), &root);
                cut |= text.len() > cap;
                // A failed run shows the part that names its error (audit 2026-11-29).
                let shown = if failed { dt::error_excerpt(&text, cap) } else { dt::excerpt(&text, cap) };
                py::set(&mut feedback, stream, s(&shown));
            }
        }
        // Audit 2026-11-29: the cut middle could not be read. A command that ran as a run to hand over
        // keeps its whole output (stdout and stderr in the order printed) for command_status.
        let pageable = ran.filter(|run| cut && run.bytes_since(0).0.len() > cap);
        if let Some(run) = pageable {
            let id = self.keep_output(command, run);
            py::set(&mut feedback, "output_id", json!(id));
            py::set(&mut feedback, "omitted", s(&format!("Part of the output was left out. Read all of it in order with command_status id=\"{id}\": each call shows the next part.")));
        } else if cut && self.a().shell {
            py::set(&mut feedback, "omitted", s("The middle of the output was left out. To read it, run the command again with its output in a file (for example: pytest -q > build/out.txt 2>&1), then read the part you need with run_command: grep -n error build/out.txt, sed -n '100,200p' build/out.txt or tail -n 100 build/out.txt."));
        } else if cut {
            py::set(&mut feedback, "omitted", s("The middle of the output was left out: make the program print less (a summary, or only the lines you need) and run it again."));
        }
        Ok(feedback)
    }

    /// Metamorphic input test (M1.12): the same data written as real exports differ, so a weak
    /// model sees a concrete wrong output instead of having to imagine the variation.
    pub async fn try_input_variants(&self, h: &Host<'_>, command: &str, path: &Value, how: &str, turn: i64) -> JR<Value> {
        use earendel_core::developer_variants as variants;
        if how != "file" && how != "stdin" {
            return Ok(dict(vec![("ok", json!(false)), ("reason", Reason::InvalidHow.value()), ("allowed", json!(["file", "stdin"]))]));
        }
        let rows = h.workspace.list_files()?;
        let mut files: Vec<String> = py::list(&rows).iter().map(|r| py::str_of(get(r, "path"))).collect();
        files.sort();
        files.dedup();
        let path_text = py::str_of(path);
        let in_files = files.contains(&path_text);
        if !in_files && !(path_text.starts_with("build/") && self.build_text(h, path)?.is_some()) {
            return Ok(dict(vec![
                ("ok", json!(false)),
                ("reason", Reason::FileMissing.value()),
                ("files", json!(listed_paths(files))),
                ("detail", s("input must be a project file or a text file you wrote under build/.")),
            ]));
        }
        let Ok(argv) = pycompat::shlex::split(command, false) else {
            return Ok(dict(vec![("ok", json!(false)), ("reason", Reason::InvalidCommand.value()), ("detail", s("The command line could not be read: give one command line with balanced quotes, such as python3 main.py \"a b\"."))]));
        };
        if how == "file" && !argv.contains(&path_text) {
            return Ok(dict(vec![
                ("ok", json!(false)),
                ("reason", Reason::InputNotInCommand.value()),
                ("detail", s(&format!("{path_text} must appear as its own argument of command, or pass how=stdin."))),
            ]));
        }
        let read = if in_files { h.workspace.read_file(path).map(|t| Some(py::str_of(&t))) } else { self.build_text(h, path) };
        let content = match read {
            Ok(Some(t)) => t,
            // str(None) of a build/ file that went away between the two reads, as Python would use it.
            Ok(None) => "None".to_string(),
            Err(e) if e.is("OSError") || e.is("ValueError") => return Ok(dict(vec![("ok", json!(false)), ("reason", Reason::UnreadableInput.value())])),
            Err(e) => return Err(e),
        };
        if argv.iter().any(|a| a == "build/app") {
            let (_, failure) = self.rebuild_if_stale(h, turn).await?;
            if let Some(failure) = failure {
                return Ok(failure);
            }
        }
        let run = |name: String, payload: Vec<u8>| {
            let args: Vec<Value> = if how == "file" { argv.iter().map(|a| s(if *a == path_text { &name } else { a })).collect() } else { argv.iter().map(|a| s(a)).collect() };
            async move {
                let timeout = py::float(self.remaining(h)?);
                let stdin = if how == "stdin" { py::bytes_value(&payload) } else { Value::Null };
                let result = h.workspace.run_command(Value::Array(args), Some(h.cancel.as_value()), timeout, Some(stdin)).await?;
                if h.cancel.is_set() || py::truthy(get(&result, "cancelled")) {
                    return Err(JobError::cancelled());
                }
                Ok::<Value, JobError>(result)
            }
        };
        let original = run(path_text.clone(), content.clone().into_bytes()).await?;
        let original_stdout = py::str_or_empty(get(&original, "stdout"));
        if !py::truthy(get(&original, "ok")) || variants::lines(&original_stdout).is_empty() {
            let mut out = dict(vec![
                ("ok", json!(false)),
                ("reason", s(if !py::truthy(get(&original, "ok")) { "original_input_failed" } else { "no_output" })),
                ("exit_code", get(&original, "exit_code").clone()),
                ("timed_out", json!(py::truthy(get(&original, "timed_out")))),
            ]);
            if py::truthy(get(&original, "reason")) {
                py::set(&mut out, "run_reason", get(&original, "reason").clone());
            }
            py::set(&mut out, "stderr", s(&dt::excerpt(&py::str_or_empty(get(&original, "stderr")), 1024)));
            py::set(&mut out, "detail", s("The program must first work on this input and print its result: this tool compares what it prints on the original input with what it prints on each variant."));
            return Ok(out);
        }
        let (made, skipped) = variants::variants(&content);
        let folder = "build/input-variants";
        let mut rows_out: Vec<String> = Vec::new();
        let mut differences: Vec<Value> = Vec::new();
        let mut unrun: Vec<Value> = Vec::new();
        let base_name = path_text.rsplit('/').next().unwrap_or(&path_text).to_string();
        let outcome: JR<()> = async {
            h.workspace.remove_output(folder)?;
            for variant in &made {
                if self.remaining(h)? < 60.0 {
                    unrun.push(variant["name"].clone());
                    continue;
                }
                let target = format!("{folder}/{}/{base_name}", py::str_of(&variant["name"]));
                let vtext = py::str_of(&variant["text"]);
                h.workspace.write_output(&target, &py::bytes_value(vtext.as_bytes()))?;
                let result = run(target.clone(), vtext.clone().into_bytes()).await?;
                let output = py::str_or_empty(get(&result, "stdout")).replace(&target, &path_text);
                let subs = variant["subs"].as_object().cloned().unwrap_or_default();
                let status = if py::truthy(get(&result, "timed_out")) {
                    "timed out".to_string()
                } else if !py::truthy(get(&result, "ok")) {
                    format!("failed (exit {})", py::fstr(get(&result, "exit_code")))
                } else if variants::same_output(&original_stdout, &output, &subs) {
                    "same".to_string()
                } else {
                    "changed".to_string()
                };
                rows_out.push(format!("{} | {} | {}", py::str_of(&variant["name"]), status, py::str_of(&variant["what"])));
                if status != "same" && differences.len() < 3 {
                    let shown: String = py::splitlines_keepends(vtext.trim_start_matches('\u{feff}')).into_iter().take(3).collect();
                    let mut diff = dict(vec![("variant", variant["name"].clone()), ("input_starts", s(text::head(&shown, 300)))]);
                    if status == "changed" {
                        py::set(&mut diff, "output_diff", json!(variants::diff(&original_stdout, &output, 12)));
                    } else {
                        py::set(&mut diff, "stderr", s(&tail(&dt::failure_focus(&py::str_or_empty(get(&result, "stderr"))), 800)));
                    }
                    differences.push(diff);
                }
            }
            Ok(())
        }
        .await;
        match outcome {
            Ok(()) => {}
            Err(e) if e.is("OSError") || e.is("ValueError") => {
                return Ok(dict(vec![("ok", json!(false)), ("reason", s("variants_not_written")), ("detail", s(text::head(e.message(), 200)))]));
            }
            Err(e) => return Err(e),
        }
        let bad: Vec<String> = rows_out.iter().filter(|r| !r.contains(" | same | ")).map(|r| r.split(" | ").next().unwrap_or("").to_string()).collect();
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("input_variants")), ("run", json!(rows_out.len())), ("not_same", json!(bad))]));
        let mut grouped: Vec<(String, Vec<String>)> = Vec::new();
        for item in &skipped {
            let why = py::str_of(&item["why"]);
            let name = py::str_of(&item["name"]);
            match grouped.iter_mut().find(|(w, _)| *w == why) {
                Some(slot) => slot.1.push(name),
                None => grouped.push((why, vec![name])),
            }
        }
        let mut feedback = dict(vec![
            ("ok", json!(bad.is_empty() && unrun.is_empty())),
            ("variants", s(&format!("variant | output | what\n{}", rows_out.join("\n")))),
        ]);
        if !differences.is_empty() {
            py::set(&mut feedback, "differences", Value::Array(differences));
            py::set(&mut feedback, "note", s(&format!("{} Each variant stays in {folder}/<variant>/ for run_command.", dt::VARIANTS_NOTE)));
        }
        if !skipped.is_empty() {
            py::set(&mut feedback, "not_applicable", Value::Array(grouped.iter().map(|(why, names)| s(&format!("{}: {}", names.join(", "), why))).collect()));
        }
        if !unrun.is_empty() {
            py::set(&mut feedback, "not_run", Value::Array(unrun));
        }
        Ok(feedback)
    }


    /// The project's own Python tests, run as they are: each file loaded from its folder with the
    /// project on the import path, as the `python_test` profile does (run_command runs in build/).
    /// (passed, seconds, output tail); `None` when they cannot be run here.
    async fn run_existing_tests(&self, h: &Host<'_>, files: &[String], limit: f64) -> Option<(bool, f64, String)> {
        let mut argv = vec![s("python3"), s("-B"), s("-c"), s(EXISTING_TESTS_CODE)];
        argv.extend(files.iter().map(|f| s(f)));
        let started = monotonic();
        let result = h.workspace.run_command(Value::Array(argv), Some(Value::Null), json!(limit), None).await.ok()?;
        if get(&result, "exit_code").is_null() && !py::truthy(get(&result, "timed_out")) {
            return None;
        }
        let output = format!("{}\n{}", py::str_or_empty(get(&result, "stdout")), py::str_or_empty(get(&result, "stderr")));
        Some((get(&result, "exit_code") == &json!(0), monotonic() - started, text::tail(output.trim(), 1500).to_string()))
    }

    /// Once, before the job changes anything: the project's existing Python tests and whether they
    /// pass (live test final17: a job rewrote main.py, the project's test_main.py then failed on an
    /// ImportError, and the delivery said "verificato"). Only tests that pass now are held to it.
    pub async fn measure_existing_tests(&self, h: &Host<'_>) {
        if self.st().tl.existing_measured || self.contract_get("runtime").as_str() != Some("python") {
            return;
        }
        self.tl(|t| t.existing_measured = true);
        let files: Vec<String> = match h.workspace.list_files() {
            Ok(list) => py::list(&list).iter().map(|r| py::str_of(if py::is_dict(r) { get(r, "path") } else { r })).filter(|p| is_existing_test(p)).collect(),
            Err(_) => return,
        };
        if files.is_empty() {
            return;
        }
        if let Some((true, seconds, _)) = self.run_existing_tests(h, &files, 300.0).await {
            self.history_push(dict(vec![("phase", s("existing_tests")), ("ok", json!(true)), ("files", json!(files)), ("seconds", py::float(dt::round1(seconds)))]));
            self.tl(|t| t.existing_tests = Some((files, seconds)));
        }
    }

    /// At finish: the existing tests that passed at the start must still pass; otherwise the reason
    /// goes back to Arc and the job is not verified.
    async fn existing_tests_problem(&self, h: &Host<'_>, turn: i64) -> JR<Option<Value>> {
        let Some((files, seconds)) = self.st().tl.existing_tests.clone() else { return Ok(None) };
        let still: Vec<String> = files.into_iter().filter(|f| h.workspace.read_file(&s(f)).is_ok()).collect();
        let outcome = self.run_existing_tests(h, &still, existing_tests_limit(seconds)).await;
        let (passed, output) = match outcome {
            Some((ok, _, output)) => (ok && still.len() == self.st().tl.existing_tests.as_ref().map_or(0, |e| e.0.len()), output),
            None => (false, "the existing tests could not be run".to_string()),
        };
        let head = text::head(&output, 300).to_string();
        self.tl(|t| t.existing_tests_outcome = Some((passed, head)));
        if passed {
            return Ok(None);
        }
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("existing_tests")), ("ok", json!(false)), ("output", s(&output))]));
        Ok(Some(dict(vec![
            ("ok", json!(false)),
            ("verified", json!(false)),
            ("stage", s("existing_tests")),
            ("output", s(&output)),
            ("note", s("Tests the project already had passed before this job and fail now (or one was removed). Restore what they use (functions, names, files) unless the request asked to remove it, then finish.")),
        ])))
    }

    pub async fn finish(&self, h: &Host<'_>, summary: &Value, turn: i64) -> JR<(Option<Value>, Option<Value>)> {
        // Collaudo-f72833bb e5: eight refusals for a long summary, each after 17-27 s of generation.
        // The host cuts it: the summary is the model's own words for the person, not a check.
        let chars = pyobj::py_str(summary).map(|t| t.units().len()).unwrap_or(0);
        if chars > dt::SUMMARY_MAX_CHARS {
            let cut = cut_summary(&py::str_of(summary), dt::SUMMARY_MAX_CHARS);
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("summary_cut")), ("chars", json!(chars))]));
            self.tl(|t| t.finish_summary = s(&cut));
        }
        // A run-only request reports what ran: it needs no source of its own.
        if self.run_only() {
            self.tl(|t| {
                t.finish_attempts += 1;
                t.first_finish_at.get_or_insert_with(monotonic);
                t.rework_open = false;
            });
            return self.run_only_report(h, turn).await;
        }
        // A request that keeps every source unchanged: a command that changed one is named, once,
        // with what to do; if it stays changed the job ends without a delivery (review 2026-11-29).
        let changed = self.readonly_changes(h)?;
        if !changed.is_empty() {
            let detail = format!(
                "The request keeps every source unchanged, byte for byte, and a command changed: {}. Put each back as it was (for example run_command git checkout -- <file> in a git project, or undo what the command did; remove a file it added), then call finish again.",
                changed.join(", ")
            );
            if self.rework_allowed(turn, "source_preservation", &changed.join(","), true) {
                return Ok((Some(dict(vec![("ok", json!(false)), ("reason", s("source_preservation_required")), ("files", json!(changed)), ("detail", s(&detail))])), None));
            }
        }
        if !self.source_snapshot(h)?.values().any(|t| !text::strip(&py::str_of(t)).is_empty()) {
            // e5: four of these with no word on what to do. Bounded: then the job ends with the reason
            // the chat explains (developer_runtime `failure_text`: no source was written).
            let refusals = self.tl(|t| {
                t.source_refusals += 1;
                t.source_refusals
            });
            if refusals >= SOURCE_REFUSALS {
                self.history_push(dict(vec![("step", json!(turn)), ("phase", s("source")), ("ok", json!(false)), ("reason", s("source_creation_required"))]));
                return Ok((None, Some(self.stop_result("correction_limit"))));
            }
            return Ok((Some(dict(vec![
                ("ok", json!(false)),
                ("reason", s("source_creation_required")),
                ("detail", s(&format!("No project file has any content yet, so there is nothing to deliver. Write the program's files with write_file first, then call finish. After {} such finish calls the job ends without a delivery.", SOURCE_REFUSALS))),
            ])), None));
        }
        // A picture, a sound or a video is the delivery (live test 2026-11-30, item 8 «redo»): finish
        // asks that one was made, new or changed during the job and not empty; once, with what to do.
        let request = py::str_of(&self.contract_get("request"));
        if earendel_core::developer_intent::asks_for_program_made_file(&request) {
            let (rows, before) = self.media_rows(h)?;
            // The kind asked for counts: a chart is not done by a .db, nor a database by a picture.
            let (pictures, data) = MEDIA_EXTENSIONS.split_at(21);
            let media = earendel_core::developer_intent::asks_for_media_file(&request);
            let wanted = |ext: &str| (media && pictures.contains(&ext)) || (earendel_core::developer_intent::asks_for_data_file(&request) && data.contains(&ext));
            let made = py::list(&rows).iter().any(|row| {
                let path = py::str_of(get(row, "path"));
                let ext = path.rsplit_once('.').map(|(_, e)| e.to_ascii_lowercase()).unwrap_or_default();
                wanted(ext.as_str())
                    && get(row, "bytes").as_f64().unwrap_or(0.0) > 0.0
                    && before.get(&path) != Some(&py::str_of(get(row, "sha256")))
            });
            if !made && self.rework_allowed(turn, "media_file", "", true) {
                return Ok((Some(dict(vec![
                    ("ok", json!(false)),
                    ("reason", s("media_file_required")),
                    ("detail", s("The file the person asked for (a picture, a sound, a video, a database, an archive…) was not made in the project folder during this job. Run the script with run_command so it writes the file, then call finish naming it.")),
                ])), None));
            }
            // A fact, said once (live test 2026-11-30, item 25: the changed QR code was delivered as before).
            let unchanged = self.unchanged_media(h)?;
            if !unchanged.is_empty() && !self.st().tl.unchanged_told && self.st().tl.limit_reached.is_none() {
                self.tl(|t| t.unchanged_told = true);
                self.history_push(dict(vec![("step", json!(turn)), ("phase", s("media_unchanged")), ("files", json!(unchanged))]));
                return Ok((Some(dict(vec![
                    ("ok", json!(false)),
                    ("reason", s("media_unchanged")),
                    ("detail", s(&format!("{} byte for byte the same as delivered before this job. If the change asks for it to change, run the script again so it writes it; then call finish. If it stays as it is, the delivery says so.",
                        unchanged.iter().map(|p| format!("{p} is")).collect::<Vec<_>>().join(", ")))),
                ])), None));
            }
        }
        self.tl(|t| {
            t.finish_attempts += 1;
            t.first_finish_at.get_or_insert_with(monotonic);
            t.rework_open = false;
        });
        // Live 2026-11-29 (J1): a page naming `earendel:three/…` was black when its file was opened in
        // an ordinary browser. Before the checks, so they and the delivery see the page as delivered;
        // never where the request keeps every source unchanged. A failure leaves the page as it was.
        if !self.st().source_readonly {
            match h.workspace.bring_libraries() {
                Ok(written) if written.as_array().is_some_and(|w| !w.is_empty()) => {
                    self.history_push(dict(vec![("step", json!(turn)), ("phase", s("libraries")), ("written", written)]));
                }
                Ok(_) => {}
                Err(error) => {
                    self.history_push(dict(vec![("step", json!(turn)), ("phase", s("libraries")), ("ok", json!(false)), ("reason", s(error.message()))]));
                }
            }
        }
        self.progress_event(h, Some("check"), true, vec![]);
        self.phase(h, "Progetto: eseguo build e test.").await?;
        self.st().feedback = Vec::new();
        let mut seen = BTreeSet::new();
        for check in self.mandatory_checks(h)? {
            let identity = self.canonical_check(h, &check)?;
            if seen.contains(&identity) {
                continue;
            }
            seen.insert(identity);
            self.progress_event(h, None, true, vec![("checks_started", self.bump("checks_started"))]);
            let row = self.run_one_check(h, &check, turn, "finish").await?;
            self.st().feedback.push(row);
        }
        let feedback = self.st().feedback.clone();
        if let Some(notice) = self.page_notice(&feedback) {
            return Ok((Some(notice), None));
        }
        let failing: Vec<&Value> = feedback.iter().filter(|row| !py::truthy(get(row, "ok"))).collect();
        if !failing.is_empty() && failing.iter().all(|row| dt::host_problem(get(row, "reason"))) {
            // The model cannot fix the Mac (2026-10-20: 43 finish calls on an old Node): stop clearly.
            let reason = py::idx(failing[0], "reason")?.clone();
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("failure")), ("ok", json!(false)), ("reason", s("host_prerequisite")), ("detail", reason.clone())]));
            let st = self.st();
            return Ok((
                None,
                Some(dict(vec![
                    ("ok", json!(false)),
                    ("reason", s("host_prerequisite")),
                    ("detail", reason),
                    ("history", Value::Array(st.history.clone())),
                    ("review_status", s(&st.review_status)),
                    ("model_review", st.review_report.clone()),
                ])),
            ));
        }
        if !feedback.iter().all(|row| py::truthy(get(row, "ok"))) {
            let failed: Vec<&Value> = feedback.iter().filter(|row| !py::truthy(get(row, "ok"))).collect();
            let detail = failed.iter().map(|row| format!("{} {}: {}", py::str_or_empty(get(row, "profile")), py::str_or_empty(get(row, "path")),
                text::head(&[py::str_or_empty(get(row, "reason")), py::str_or_empty(get(row, "stderr")), py::str_or_empty(get(row, "stdout"))]
                    .iter().filter(|t| !t.is_empty()).cloned().collect::<Vec<_>>().join(" "), 200))).collect::<Vec<_>>().join("; ");
            // A check of something the delivery does not have (its file is missing) does not apply.
            let actionable = failed.iter().any(|row| !NOT_APPLICABLE.contains(&py::str_or_empty(get(row, "reason")).as_str()));
            if self.rework_allowed(turn, "mandatory_checks", &detail, actionable) {
                let mut checks = Vec::new();
                for row in &feedback {
                    checks.push(self.check_feedback(h, row, row)?);
                }
                return Ok((Some(dict(vec![("ok", json!(false)), ("verified", json!(false)), ("stage", s("mandatory_checks")), ("checks", Value::Array(checks)),
                                          ("note", s(REWORK_NOTE))])), None));
            }
            self.tl(|t| t.declined_failure = Some(format!("mandatory_checks: {detail}")));
        }
        if let Some(problem) = self.existing_tests_problem(h, turn).await? {
            let detail = text::head(&problem.to_string(), 400).to_string();
            if self.rework_allowed(turn, "existing_tests", &detail, true) {
                return Ok((Some(problem), None));
            }
            self.tl(|t| t.declined_failure = Some(format!("existing_tests: {detail}")));
        }
        // Qwen sometimes writes a comment in Chinese (rc1 trial row 37: "# Se il nuovo nome è uguale
        // al vecchio,跳过"): the person's language is the request's.
        let request = py::str_of(&self.contract_get("request"));
        // Gates that guess a form or an intention never refuse finish (coordinator's rule, 2026-11-25:
        // a refusal must rest on an observed fact the model can fix). What they found is a note for the
        // person. Tonight's journals: ascii_words then data_helper refused 4 correct jobs back to back
        // (10ce4e3e55b4 seq 81/105, c729e596cd57 47/52, 8c326c24a51c 49/54, 2303bd6c684b 71/94), 334 s.
        let sources: Vec<(String, String)> = self.source_snapshot(h)?.iter().map(|(p, t)| (p.clone(), py::str_of(t))).collect();
        let foreign = foreign_script_files(&sources, &request);
        if !foreign.is_empty() {
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("foreign_script")), ("ok", json!(false)), ("files", json!(foreign)), ("noted", json!(true))]));
            self.delivery_note(trf!("{} contiene testo in cinese, giapponese o coreano che la richiesta non ha", foreign.join(", ")));
        }
        let ascii = ascii_word_files(&sources);
        if !ascii.is_empty() {
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("ascii_words")), ("ok", json!(false)), ("files", json!(ascii)), ("noted", json!(true))]));
            self.delivery_note(trf!("{} riconosce le parole con sole lettere ASCII: se legge testo di persone, le lettere accentate («città») possono essere tagliate", ascii.join(", ")));
        }
        // The data helper (rc1 trial rows 34-35): "5,5" was dropped by a hand-written float(), and
        // the unused leggi_dati.py was delivered anyway.
        let helper = self.st().tl.data_helper.clone();
        if let Some(name) = helper.as_str().map(str::to_string) {
            let sources: Vec<(String, String)> = self.source_snapshot(h)?.iter().map(|(p, t)| (p.clone(), py::str_of(t))).collect();
            let blocks = self.st().tl.helper_blocks;
            // collaudo-02b1e52a n2: the unused helper was left with a note about it. The host's own file
            // is removed when the program does not use it, and never noted.
            match helper_verdict(&name, &sources, blocks) {
                HelperVerdict::Keep => {}
                HelperVerdict::Remove | HelperVerdict::Block => {
                    if h.workspace.delete_file(&s(&name)).is_ok() {
                        self.tl(|t| t.data_helper = json!(false));
                    }
                }
            }
        }
        let observed = self.st().tl.observed_state.clone();
        if py::truthy(&self.contract_get("needs_launch")) && h.workspace.has("observe_app") && observed.as_deref() != Some(self.source_state(h)?.as_str()) {
            // Not seeing the window is not an observed defect: said to the person, not refused.
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("observe_required")), ("ok", json!(false)), ("noted", json!(true))]));
            self.delivery_note(tr("non ho visto aprirsi la finestra dell\u{2019}app su questo codice").to_string());
        }
        // Data the observed app saved into its working directory is lost for every later run.
        let written = self.st().tl.working_directory_writes.clone();
        if let Some((_, names)) = written.filter(|(state, _)| self.source_state(h).is_ok_and(|now| &now == state)) {
            // Observed, but not an error: the person reads it (data saved where the app starts is lost elsewhere).
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("working_directory")), ("ok", json!(false)), ("working_directory_writes", names.clone()), ("noted", json!(true))]));
            let listed: Vec<String> = py::list(&names).iter().map(py::str_of).collect();
            self.delivery_note(trf!("l\u{2019}app ha scritto {} nella cartella da cui parte: avviata da un\u{2019}altra cartella non li ritrova", listed.join(", ")));
            self.tl(|t| t.working_directory_writes = None);
        }
        // The person's own file (M1.13): the program ran on it, and runs on it once more here.
        // Only a run on it that failed with an error refuses finish, and once; not having run on it, no
        // output or a changed output is a note.
        if let Some(gate) = self.real_input_gate(h)? {
            let files: Vec<String> = py::list(&gate["files"]).iter().map(|f| py::str_of(f).rsplit('/').next().unwrap_or("").to_string()).collect();
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("real_input_required")), ("ok", json!(false)), ("noted", json!(true))]));
            self.delivery_note(trf!("non ho eseguito il programma sul tuo file ({})", files.join(", ")));
        } else if let Some(refusal) = self.real_input_check(h, turn).await?.filter(py::truthy) {
            let failed = refusal["stage"] == "real_input" && refusal["reason"] != "no_output";
            let detail = text::head(&format!("{} {}", py::str_or_empty(&refusal["reason"]), py::str_or_empty(&refusal["stderr"])), 300).to_string();
            if failed && self.rework_allowed(turn, "real_input", &detail, true) {
                return Ok((Some(refusal), None));
            }
            if failed {
                self.tl(|t| t.declined_failure = Some(format!("real_input: {detail}")));
                self.delivery_note(trf!("sul tuo file il programma si è fermato con un errore: {}", text::head(&py::str_or_empty(&refusal["stderr"]), 200)));
            } else if refusal["stage"] == "output_changed" {
                self.delivery_note(tr("sul tuo file il risultato è cambiato rispetto a prima del lavoro: alcune righe di prima non ci sono più").to_string());
            } else {
                self.delivery_note(tr("sul tuo file il programma non ha stampato niente").to_string());
            }
        }
        // A job that changed nothing delivers no program of its own: an answer about the project
        // is not held to a program's checks (live test final17: a correct answer without changes
        // was refused as not_matched, and the model then rewrote main.py to print it).
        let now_state = self.source_state(h)?;
        // At a limit the delivery is always the facts of what ran (the chat prints facts only for that
        // state, developer_runtime/owned.rs), even on files the job did not change.
        let at_limit = self.st().tl.limit_reached.is_some();
        // A read-only check and a data migration change no source by design: their delivery is the
        // facts of what ran, never «no change, so not done» (review 2026-11-29).
        let by_design = self.st().source_readonly || !self.st().migration_binding.is_null();
        let unchanged = !at_limit && !by_design && self.st().tl.start_state.as_deref() == Some(now_state.as_str());
        if unchanged {
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("unchanged")), ("ok", json!(true))]));
            // Never verified, and said first: if the request asked for a change, it was not made.
            // What ran is a fact here too (a job stopped at its limit on unchanged files still says it).
            let facts = self.facts();
            let limit = self.st().tl.limit_reached.clone();
            let notes = self.st().tl.delivery_notes.clone();
            self.tl(|t| t.checker_verdict = json!({"state": "no_changes", "reason": "no_changes", "detail": "", "checks": 0, "ran": 0, "source_state": now_state, "limit": limit, "facts": facts, "notes": notes}));
        }
        // Founder decision 2026-11-25: the host no longer judges whether the work is right (no contract
        // written up front, no expected values, no model judge, no review, no verdict label). The person
        // decides in the chat. What the host observed (compile, the project's tests, the page) and what
        // the model itself ran are delivered as facts, at once.
        if !unchanged {
            let facts = self.facts();
            let state = self.source_state(h)?;
            let notes = self.st().tl.delivery_notes.clone();
            let limit = self.st().tl.limit_reached.clone();
            self.tl(|t| t.checker_verdict = json!({"state": "facts", "facts": facts, "notes": notes, "source_state": state, "limit": limit}));
        }
        self.deliver(h, turn).await
    }

    /// The facts a delivery lists: the host's finish checks (compile, tests, the page), the project's
    /// earlier tests, then the model's own last run per file or command. Never a verdict.
    pub fn facts(&self) -> Vec<Value> {
        let st = self.st();
        // First the model and how much it thought, as the engine ran it (2026-11-29).
        let mut out: Vec<Value> = st.tl.reasoning.iter().map(|r| json!({"what": "reasoning", "by": "engine", "model": r["model"], "level": r["level"], "tokens": r["tokens"]})).collect();
        out.extend(st.feedback.iter().map(|row| {
            let what = format!("{} {}", py::str_or_empty(get(row, "profile")), py::str_or_empty(get(row, "path"))).trim().to_string();
            ran_entry(&what, row, "host")
        }));
        if let Some((passed, output)) = &st.tl.existing_tests_outcome {
            out.push(json!({"what": "existing_tests", "by": "host", "ok": passed, "exit_code": Value::Null, "excerpt": text::head(output, 200)}));
        }
        out.extend(st.tl.ran.iter().cloned());
        out
    }

    /// A note for the person in the delivery (each once).
    pub fn delivery_note(&self, note: String) {
        self.tl(|t| {
            if !t.delivery_notes.contains(&note) {
                t.delivery_notes.push(note);
            }
        });
    }

    /// Records the model's own run as the latest for its key (a script file, a page, a profile).
    pub fn note_ran(&self, key: &str, what: &str, feedback: &Value) {
        let mut entry = ran_entry(what, feedback, "model");
        py::set(&mut entry, "key", s(key));
        self.tl(|t| {
            t.ran.retain(|r| r["key"] != json!(key));
            t.ran.push(entry);
            if t.ran.len() > RAN_KEPT {
                t.ran.remove(0);
            }
        });
    }

    /// A run-only request's end: what ran is the model's report, delivered without a change check or a
    /// review, because nothing was to change (live final27, 2026-11-02: finish's ASCII-words check on
    /// the existing main.py sent a «run the tests» routine to edit it). A file a command changed is said.
    async fn run_only_report(&self, h: &Host<'_>, turn: i64) -> JR<(Option<Value>, Option<Value>)> {
        let now_state = self.source_state(h)?;
        let changed = self.st().tl.start_state.as_deref() != Some(now_state.as_str());
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("run_only")), ("ok", json!(true)), ("changed", json!(changed))]));
        let detail = if changed { "a command changed files of the project" } else { "" };
        self.tl(|t| t.checker_verdict = json!({"state": "run_only", "reason": "run_only", "detail": detail, "checks": 0, "ran": 0, "changed": changed, "source_state": now_state}));
        self.deliver(h, turn).await
    }

    pub async fn deliver(&self, h: &Host<'_>, turn: i64) -> JR<(Option<Value>, Option<Value>)> {
        self.remaining(h)?;
        // Never delivered as done: sources a read-only request kept are changed, or a migration that
        // did not run on the final sources (it would then be promoted unverified).
        let changed = self.readonly_changes(h)?;
        if !changed.is_empty() {
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("source")), ("ok", json!(false)), ("reason", s("source_preservation_required")), ("files", json!(changed))]));
            return Ok((None, Some(self.stop_result("source_preservation_required"))));
        }
        let migrating = !self.st().migration_binding.is_null();
        if migrating {
            // This finish's own check ran (feedback is reset at each finish), and the stage it left ran
            // the migration.sql there is now.
            let checked = self.st().feedback.iter().any(|row| get(row, "profile").as_str() == Some("sqlite_migrate") && py::truthy(get(row, "ok")));
            let staged = checked && self.migration_sql_current(h)?;
            if !staged {
                self.history_push(dict(vec![("step", json!(turn)), ("phase", s("migration")), ("ok", json!(false)), ("reason", s("migration_not_verified"))]));
                return Ok((None, Some(self.stop_result("migration_not_verified"))));
            }
        }
        let contract = self.contract();
        if get(&contract, "runtime").as_str() == Some("rust") && py::truthy(get(&contract, "needs_launch")) {
            h.workspace.package_app()?;
        }
        self.progress_event(h, Some("export"), true, vec![]);
        self.phase(h, earendel_i18n::tr("Progetto: verifico gli artefatti.")).await?;
        let payload = h.workspace.export_zip()?;
        self.save_memory(h, turn)?;
        if migrating {
            // The promotion (commit_migration, after the upload) checks migration.sql again.
            self.st().migration_ready = true;
        }
        let bytes = py::bytes_of(&payload).ok_or_else(|| JobError::raise("TypeError", "export_zip must return bytes"))?;
        let st = self.st();
        let mut final_ = dict(vec![
            ("ok", json!(true)),
            ("payload", payload),
            ("name", s("progetto.zip")),
            ("sha256", s(&py::sha256_hex(&bytes))),
            ("bytes", json!(bytes.len())),
            ("history", Value::Array(st.history.clone())),
            ("model_review", st.review_report.clone()),
            ("host_support", st.support.clone()),
            ("launch_observed", json!(false)),
            ("desktop_saved", json!(false)),
            // What the Artefatti page lists: the ZIP's files and the output file the request names.
            ("delivered_files", json!(zip_names(&bytes))),
            ("declared_output", s("")),
        ]);
        drop(st);
        // The job's own mode, which the chat's text follows: a run-only contract on an empty project
        // made files (run_only()).
        py::set(&mut final_, "run_only", json!(self.run_only()));
        let mut acceptance = self.delivered_facts(h)?;
        self.unread_corrections(&mut acceptance);
        py::set(&mut final_, "acceptance", acceptance);
        let st = self.st();
        if py::truthy(&st.tl.review_concerns) {
            py::set(&mut final_, "review_concerns", st.tl.review_concerns.clone());
        }
        // What Arc says it changed (rc1 row 34: the chat never said what the error was).
        if py::truthy(&st.tl.finish_summary) {
            py::set(&mut final_, "finish_summary", st.tl.finish_summary.clone());
        }
        // No verdict: `verified` stays in the shape the loop reads, always false (nobody judged it).
        Ok((Some(dict(vec![("ok", json!(true)), ("verified", json!(false))])), Some(final_)))
    }

    /// The request only runs or checks the project and reports (developer_intent::run_only_requested):
    /// no file tool, no brief or acceptance contract, no change checks or review at finish.
    /// Never for a project that had no file when the job started: there is nothing to run, so the
    /// request can only be to make something (collaudo-f72833bb 2026-11-26: eighty turns of refused
    /// writes in an empty project).
    pub fn run_only(&self) -> bool {
        let st = self.st();
        get(&st.contract, "run_only") == &json!(true) && !(st.tl.start_state.is_some() && st.tl.start_files.is_empty()) && !st.tl.run_only_lifted
    }

    /// A Python or Node command-line program: verified by running it, not by tests it wrote
    /// itself. The Claude Code comparison (2026-10-23) saw 80 turns lost fighting self-written
    /// tests.
    pub fn script_only(&self) -> bool {
        let st = self.st();
        let c = &st.contract;
        let role = if py::has(c, "role") { get(c, "role").clone() } else { s("development") };
        get(c, "runtime").as_str().is_some_and(|r| r == "python" || r == "node")
            && c["static_format"].is_null()
            && role.as_str() == Some("development")
            && !py::truthy(get(c, "needs_launch"))
            && st.migration_binding.is_null()
    }

    /// A command-line job whose request asks for tests: its test check stays at finish and it is not
    /// told to skip tests (audit 2026-11-29). Tests the project already had are run again at finish by
    /// their own check ([`is_existing_test`], existing_tests_problem), not by this.
    pub fn tests_wanted(&self) -> bool {
        asks_for_tests(get(&self.st().contract, "request").as_str().unwrap_or_default())
    }

    /// A Stop (final2, 2026-11-25: a stopped job was neither built nor checked). The host's own checks
    /// run once on what was written so far, with no rework and no model, and their facts are returned
    /// (`stopped: true`; `written: false` when there is no source). `h` carries a cancel nobody set:
    /// the job's own is set by the Stop.
    pub async fn facts_at_stop(&self, h: &Host<'_>) -> JR<Value> {
        let written = self.source_snapshot(h)?.values().any(|t| !text::strip(&py::str_of(t)).is_empty());
        if !written || self.run_only() {
            return Ok(json!({"state": "facts", "facts": [], "notes": [], "stopped": true, "written": written}));
        }
        self.st().feedback = Vec::new();
        let mut seen = BTreeSet::new();
        for check in self.mandatory_checks(h)? {
            if !seen.insert(self.canonical_check(h, &check)?) {
                continue;
            }
            let row = self.run_one_check(h, &check, 0, "stop").await?;
            self.st().feedback.push(row);
        }
        let notes = self.st().tl.delivery_notes.clone();
        let mut facts = json!({"state": "facts", "facts": self.facts(), "notes": notes, "stopped": true, "written": true, "source_state": self.source_state(h)?});
        self.unread_corrections(&mut facts);
        Ok(facts)
    }

    /// The turns ran out: the host asks for the final verification once on the current source
    /// (checks, observation, acceptance, review) instead of discarding it. M1.11: two programs
    /// that were correct by hand were thrown away at the limit; SWE-agent submits on its cost
    /// limit.
    /// The limit pass's own checks did not end in time: the files go out with the facts gathered so
    /// far and a note, after a grace of [`LIMIT_GRACE_S`] for the export.
    async fn deliver_unchecked(&self, h: &Host<'_>, turn: i64) -> JR<Value> {
        {
            let mut st = self.st();
            st.reserve_s = 0.0;
            st.deadline = st.deadline.max(monotonic() + LIMIT_GRACE_S);
        }
        self.delivery_note(earendel_i18n::pick(
            "i controlli finali dell\u{2019}host non sono finiti in tempo: qui sotto c\u{2019}è quello che è stato eseguito prima",
            "the host's final checks did not finish in time: below is what ran before",
        ).to_string());
        let facts = self.facts();
        let state = self.source_state(h)?;
        let (notes, limit) = {
            let st = self.st();
            (st.tl.delivery_notes.clone(), st.tl.limit_reached.clone())
        };
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("limit_finish")), ("ok", json!(true)), ("stage", s("checks_unfinished"))]));
        self.tl(|t| t.checker_verdict = json!({"state": "facts", "facts": facts, "notes": notes, "source_state": state, "limit": limit}));
        let (_, final_) = self.deliver(h, turn).await?;
        final_.ok_or_else(|| JobError::value("delivery_failed"))
    }

    /// Collaudo-02b1e52a n1 (2026-11-26): a script right from minute 4 ended «failed» at the turn limit
    /// because the final checks sent it back for rework. At a limit nothing is sent back (founder rule
    /// 2026-11-25: the host delivers the facts, the person decides): the files go out with what ran and a
    /// note that the job stopped at the limit. `limit`: «turn_limit», «time_limit», «no_progress»,
    /// «no_tool_calls» (replies without a tool call), «model_failed» (the same engine error three times)
    /// or «error» (an error ended the turns), audit 2026-11-29.
    pub async fn finish_at_limit(&self, h: &Host<'_>, turn: i64, limit: &str) -> JR<Option<Value>> {
        if !self.source_snapshot(h)?.values().any(|t| !text::strip(&py::str_of(t)).is_empty()) {
            return Ok(None);
        }
        self.tl(|t| t.limit_reached = Some(limit.to_string()));
        // Arc did not call finish: the answer still says what was made, from what the host knows (live
        // 2026-11-30, E1: a quiet delivery had no «What I did» at all).
        let mut host_made = false;
        if !py::truthy(&self.st().tl.finish_summary) {
            let made = self.made_sentence();
            if !made.is_empty() {
                self.tl(|t| t.finish_summary = s(&made));
                host_made = true;
            }
        }
        let (result, final_) = match self.finish(h, &s("The turns ran out; the host verifies the current source."), turn).await {
            Ok(pair) => pair,
            Err(error) if error.is("ValueError") || error.is("TimeoutError") => {
                if error.is("TimeoutError") && !h.cancel.is_set() {
                    // The final pass ran out of time itself (a hung test, a long build): what ran so far
                    // is delivered, in a short grace, never «failed» with the files in the folder.
                    return Ok(Some(self.deliver_unchecked(h, turn).await?));
                }
                (Some(dict(vec![("reason", s(error.message()))])), None)
            }
            Err(error) => return Err(error),
        };
        let ok = final_.as_ref().is_some_and(|f| py::truthy(get(f, "ok")));
        let mut row = dict(vec![("step", json!(turn)), ("phase", s("limit_finish")), ("ok", json!(ok))]);
        if let Some(result) = result.filter(py::truthy) {
            let stage = if py::truthy(get(&result, "stage")) { get(&result, "stage").clone() } else { get(&result, "reason").clone() };
            py::set(&mut row, "stage", stage);
        }
        self.history_push(row);
        // Nothing delivered and the job goes on: the sentence would miss what comes next.
        if host_made && final_.is_none() {
            self.tl(|t| t.finish_summary = Value::Null);
        }
        // The answer says the host's sentence as what was made, not as Arc's own account.
        let mut final_ = final_;
        if let Some(acceptance) = final_.as_mut().filter(|_| host_made).and_then(|f| f.get_mut("acceptance")).filter(|a| a.is_object()) {
            py::set(acceptance, "summary_by_host", json!(true));
        }
        Ok(final_)
    }

    /// The files Arc wrote and the checks that ran, in one sentence ("" when there is neither): what a
    /// delivery says Arc did when Arc did not say it in finish.
    fn made_sentence(&self) -> String {
        let st = self.st();
        let mut written: Vec<String> = Vec::new();
        for row in &st.history {
            let wrote = row["phase"] == "tool" && row["ok"] == json!(true)
                && matches!(row["tool"].as_str(), Some("write_file" | "apply_edit" | crate::notebook_edit::NAME));
            if let Some(path) = row["path"].as_str().filter(|p| wrote && !p.is_empty()) {
                if !written.iter().any(|w| w == path) {
                    written.push(path.to_string());
                }
            }
        }
        // Each check at its last run.
        let mut last: Vec<(String, bool)> = Vec::new();
        for row in st.history.iter().filter(|r| r["phase"] == "check") {
            let profile = py::str_or_empty(get(row, "profile"));
            if profile.is_empty() {
                continue;
            }
            let ok = py::truthy(get(row, "ok"));
            match last.iter_mut().find(|(p, _)| *p == profile) {
                Some(entry) => entry.1 = ok,
                None => last.push((profile, ok)),
            }
        }
        let names = |ok: bool| last.iter().filter(|(_, o)| *o == ok).map(|(p, _)| p.clone()).collect::<Vec<_>>().join(", ");
        let mut parts = Vec::new();
        if !written.is_empty() {
            parts.push(trf!("Ho scritto {}.", written.join(", ")));
        }
        let (passed, failed) = (names(true), names(false));
        if !passed.is_empty() {
            parts.push(trf!("Controlli passati: {}.", passed));
        }
        if !failed.is_empty() {
            parts.push(trf!("Controlli non passati: {}.", failed));
        }
        parts.join(" ")
    }

    // Loop ---------------------------------------------------------------

    pub fn summary_fields(&self) -> Vec<(&'static str, Value)> {
        let st = self.st();
        let turns = st.history.iter().filter(|row| get(row, "phase").as_str() == Some("turn")).count();
        vec![
            ("actor", s("tool_loop")),
            ("turns", json!(turns)),
            ("finish_attempts", json!(st.tl.finish_attempts)),
            ("reasoning", st.tl.reasoning.clone().unwrap_or(Value::Null)),
            ("tool_counts", Value::Object(st.tl.tool_counts.clone())),
            (
                "phase_seconds",
                Value::Object(st.tl.phase_seconds.iter().map(|(k, v)| (k.clone(), py::float(dt::round1(*v)))).collect()),
            ),
        ]
    }

    /// `spent(phase, since)`.
    pub fn spent(&self, phase: &str, since: f64) {
        let now = monotonic();
        self.tl(|t| *t.phase_seconds.entry(phase.to_string()).or_insert(0.0) += now - since);
    }

    /// The latest deadline the job may reach: its first limit stretched once (DEADLINE_STRETCH), the
    /// room developer_runtime gives the chat turn.
    fn deadline_ceiling(st: &mut crate::developer_job::State) -> f64 {
        let base = *st.tl.base_limit.get_or_insert(st.deadline - st.started);
        st.started + base * dt::DEADLINE_STRETCH
    }

    /// Builder parts that ran one after another for memory give the job back the time they waited,
    /// up to [`Self::deadline_ceiling`]. final22 gym: four parts in series took 30 of the 60 minutes
    /// (the longest 18), and the job ran out of time with a program right on all four modules.
    pub fn extend_deadline(&self, waited: f64) {
        let mut st = self.st();
        let ceiling = Self::deadline_ceiling(&mut st);
        let extended = (st.deadline + waited).min(ceiling);
        if extended <= st.deadline {
            return;
        }
        let gained = extended - st.deadline;
        st.deadline = extended;
        let limit = (st.deadline - st.started).round_ties_even();
        st.history.push(dict(vec![
            ("phase", s("deadline_extended")),
            ("waited_s", json!(gained.round_ties_even() as i64)),
            ("limit_s", json!(limit as i64)),
        ]));
    }

    /// Time the job spent waiting, not working (the person's answer to a question or an approval, the
    /// engine loading the model) is given back to its deadline, beyond the stretch ceiling (audit
    /// 2026-11-29: it was charged to the job's hour); the host moves its turn's ceiling after the job
    /// (developer_runtime/owned.rs).
    pub fn pause_clock(&self, waited: f64, why: &str) {
        if !(waited >= 1.0) {
            return;
        }
        let mut st = self.st();
        st.deadline += waited;
        st.history.push(dict(vec![("phase", s("clock_paused")), ("why", s(why)), ("waited_s", json!(waited.round() as i64))]));
    }

    /// Once, when every measured turn so far was slower than SLOW_ACTOR_TOKENS_PER_S.
    pub fn stretch_deadline(&self) {
        let mut st = self.st();
        let speeds = st.tl.speeds.clone();
        let fastest = speeds.iter().copied().fold(f64::NAN, |a, b| if a.is_nan() || b > a { b } else { a });
        if st.tl.stretched || speeds.len() < 2 || fastest >= dt::SLOW_ACTOR_TOKENS_PER_S {
            return;
        }
        st.tl.stretched = true;
        st.deadline = Self::deadline_ceiling(&mut st);
        let limit = (st.deadline - st.started).round_ties_even();
        st.history.push(dict(vec![
            ("phase", s("deadline_stretched")),
            ("tokens_per_s", py::float(dt::round1(fastest))),
            ("limit_s", json!(limit as i64)),
        ]));
    }

    fn with_summary(&self, mut value: Value) -> Value {
        for (k, v) in self.summary_fields() {
            py::set(&mut value, k, v);
        }
        value
    }

    /// A read-only request's sources a command changed, added or removed since the job started
    /// (sorted paths); empty for any other request.
    fn readonly_changes(&self, h: &Host<'_>) -> JR<Vec<String>> {
        if !self.st().source_readonly {
            return Ok(Vec::new());
        }
        let now = file_hashes(&h.workspace.list_files()?);
        let start = self.st().tl.start_hashes.clone();
        let mut changed: BTreeSet<String> = now.iter().filter(|(path, hash)| start.get(*path) != Some(hash)).map(|(path, _)| path.clone()).collect();
        changed.extend(start.keys().filter(|path| !now.contains_key(*path)).cloned());
        Ok(changed.into_iter().collect())
    }

    fn stop_result(&self, reason: &str) -> Value {
        let st = self.st();
        dict(vec![
            ("ok", json!(false)),
            ("reason", s(reason)),
            ("history", Value::Array(st.history.clone())),
            ("review_status", s(&st.review_status)),
            ("model_review", st.review_report.clone()),
        ])
    }

    /// The person wrote in the job's chat while it runs (final2, 2026-11-25: the correction waited
    /// until the job ended). It reaches the model at its next turn ([`Self::take_corrections`]).
    pub fn add_correction(&self, text: &str) {
        let text = text.trim();
        if text.is_empty() {
            return;
        }
        self.tl(|t| t.corrections.push(text.to_string()));
        self.history_push(dict(vec![("phase", s("person_message")), ("chars", json!(text.chars().count()))]));
    }

    /// The person's messages the model never saw (they came during its last turn, or at a Stop): named
    /// in the delivery as not applied, so the chat's «lo passo al lavoro» is not left unkept.
    fn unread_corrections(&self, acceptance: &mut Value) {
        for text in self.tl(|t| std::mem::take(&mut t.corrections)) {
            let note = trf!("mi hai scritto «{}» quando avevo già finito: non l\u{2019}ho applicato. Rimandamelo e continuo dallo stesso progetto", text);
            self.delivery_note(note.clone());
            if !acceptance["notes"].is_array() {
                acceptance["notes"] = json!([]);
            }
            if let Some(notes) = acceptance["notes"].as_array_mut().filter(|n| !n.contains(&json!(note))) {
                notes.push(json!(note));
            }
        }
    }

    /// The person's messages not yet seen by the model, as their own words in its context.
    fn take_corrections(&self) {
        for text in self.tl(|t| std::mem::take(&mut t.corrections)) {
            // The person's words may ask for a change: quiet turns count again from there.
            self.tl(|t| t.quiet_turns = 0);
            self.host_note(&format!("The person wrote in the chat while you work: «{text}». These are the person's own words: follow them from now on; where they differ from the request, they win."));
        }
    }

    /// A host note rides on the latest tool result, not yet sent to the model. As a user message
    /// it made Qwen's renderer drop every earlier reasoning block and re-read the whole prompt
    /// (M1.15); a user message is used only when the last exchange has no tool result.
    pub fn host_note(&self, t: &str) {
        let mut st = self.st();
        if let Some(last) = st.tl.exchanges.last_mut() {
            if let Some((full, elided)) = last.last_mut() {
                if get(full, "role").as_str() == Some("tool") {
                    let content = py::str_of(get(full, "content"));
                    full["content"] = s(&format!("{content}\n[host] {t}"));
                    if let Some(elided) = elided {
                        let content = py::str_of(get(elided, "content"));
                        elided["content"] = s(&format!("{content}\n[host] {t}"));
                    }
                    return;
                }
            }
        }
        let message = dict(vec![("role", s("user")), ("content", s(&format!("[host] {t}")))]);
        st.tl.exchanges.push(vec![(message, None)]);
    }

    /// Spec first: a brief from the request before any code; never blocks on its own failure.
    pub async fn make_brief(&self, h: &Host<'_>) -> JR<Option<Value>> {
        self.progress_event(h, Some("brief"), true, vec![]);
        self.phase(h, earendel_i18n::tr("Progetto: preparo il brief della richiesta.")).await?;
        let generator = BriefGenerator { job: self, h };
        let briefing = monotonic();
        // The brief's reasoning streams to the live view as Arc's turns do: the person sees the model
        // think from the first seconds (founder, 2026-11-30: 1 min 16 s of an empty message).
        self.st().live_active = h.live_sink.is_some();
        let outcome = async { py::unpack2(self.generation(h, &generator, json!([])).await?) }.await;
        self.st().live_active = false;
        let (brief, metrics) = match outcome {
            Ok(pair) => pair,
            Err(error) if error.is("ValueError") || error.is("OSError") => {
                if error.message() == "developer_deadline" {
                    return Err(error);
                }
                let reason = py::or(error.message(), &error.type_name()).to_string();
                self.history_push(dict(vec![("phase", s("brief")), ("ok", json!(false)), ("reason", s(&reason))]));
                self.tl(|t| t.brief = Value::Null);
                self.spent("brief", briefing);
                return Ok(None);
            }
            Err(error) => return Err(error),
        };
        self.spent("brief", briefing);
        self.tl(|t| t.brief = brief.clone());
        self.history_push(dict(vec![("phase", s("brief")), ("ok", json!(true)), ("brief", brief.clone()), ("metrics", metrics)]));
        let blocking = crate::developer_brief::blocking_questions(&brief).map_err(JobError::from)?;
        if !blocking.is_empty() && !py::truthy(&self.contract_get("clarified")) {
            let st = self.st();
            let mut out = dict(vec![
                ("ok", json!(false)),
                ("reason", s("needs_clarification")),
                ("brief", brief),
                ("history", Value::Array(st.history.clone())),
                ("review_status", s(&st.review_status)),
                ("model_review", st.review_report.clone()),
            ]);
            drop(st);
            out = self.with_summary(out);
            return Ok(Some(out));
        }
        let line = crate::developer_brief::understood(&brief, 10).map_err(JobError::from)?;
        self.phase(h, &line).await?;
        Ok(None)
    }




    /// The end-of-job rule (lavori-veloci 2026-11-24): a finish goes back to the model only for a
    /// defect the host observed in the delivered artifact and the model can act on (`actionable`),
    /// once per job, never for a refusal already given, and only within a window as long as the job
    /// took to reach its first finish. Anything else is delivered at once, labelled «non
    /// verificato» with its reason (the live spinning top: three good finishes refused for a target
    /// the contract had guessed, 57 min instead of 10.5). Every decision is in the history.
    pub fn rework_allowed(&self, turn: i64, stage: &str, detail: &str, actionable: bool) -> bool {
        let key = format!("{stage}|{detail}");
        let now = monotonic();
        let (started, first, reworks, seen) = {
            let st = self.st();
            (st.started, st.tl.first_finish_at.unwrap_or(now), st.tl.reworks, st.tl.refused.contains(&key))
        };
        let window = (first - started).max(REWORK_MIN_WINDOW_S);
        let at_limit = self.st().tl.limit_reached.is_some();
        let why = if at_limit {
            Some("at_limit")
        } else if !actionable {
            Some("not_actionable")
        } else if seen {
            Some("already_refused")
        } else if reworks >= REWORKS_PER_JOB {
            Some("rework_done")
        } else if now - first > window {
            Some("past_window")
        } else {
            None
        };
        let row = |phase: &str| dict(vec![("step", json!(turn)), ("phase", s(phase)), ("stage", s(stage)),
                                          ("detail", s(text::head(detail, 300))), ("why", why.map_or(Value::Null, |w| s(w)))]);
        match why {
            Some(_) => {
                self.history_push(row("rework_declined"));
                false
            }
            None => {
                self.tl(|t| {
                    t.reworks += 1;
                    t.refused.insert(key);
                    t.rework_open = true;
                });
                self.history_push(row("rework_requested"));
                true
            }
        }
    }

    /// While a rework is open, or on a file the project already had when this job started (an
    /// iteration on the same project), a whole rewrite of a file of [`EDIT_REQUIRED_LINES`] lines or
    /// more is refused with a pointer to apply_edit (tempi-lavori: 22 jobs, 82 min rewriting a valid file
    /// to change a few lines), unless the person's latest message asks for a rewrite; after
    /// [`SHORT_REWRITE_REFUSALS`] (a file under [`LONG_REWRITE_BYTES`]) or [`LONG_REWRITE_REFUSALS`]
    /// it goes through, and each refusal says how many more it takes. A file the model created in this
    /// job is its own draft and may be rewritten whole (founder decision 2026-11-29: refused only after
    /// it was generated, the rewrite cost minutes for nothing; the rule lets a strong model work). The
    /// embedded engine names a write_file before its content, so the refusal comes then
    /// ([`Self::refuse_rewrite_early`]); this is the same rule after generation, for an engine that
    /// does not.
    fn rewrite_during_rework(&self, h: &Host<'_>, name: &str, arguments: &Value, turn: i64) -> Option<Value> {
        if name != "write_file" {
            return None;
        }
        let path = py::str_or_empty(get(arguments, "path"));
        self.rewrite_refusal(h, &path, &py::str_or_empty(get(arguments, "rewrite_reason")), turn)
    }

    /// The rewrite rule for `path` (no content needed: the decision never reads it), counted and recorded
    /// when it refuses.
    fn rewrite_refusal(&self, h: &Host<'_>, path: &str, rewrite_reason: &str, turn: i64) -> Option<Value> {
        let current = h.workspace.read_file(&s(path)).ok().map(|v| py::str_or_empty(&v))?;
        let lines = current.lines().count();
        let iteration = self.st().tl.start_files.contains(path);
        let rework = self.st().tl.rework_open;
        if !iteration && !rework {
            return None;
        }
        // A long existing file is rewritten whole at once only when the person's latest message asks
        // for a rewrite, whatever reason the model gives (football on the final build: an 11,195-token
        // rewrite refused once, then accepted, 10 of 17 minutes; final2: refused after 228 s, then
        // accepted with a rewrite_reason copied from the refusal, 237 s more); otherwise it is refused
        // up to its limit below, and the refusal says how many more tries that takes. The tool's
        // description says so first, so the model need not generate it at all.
        let mut limit = 1;
        if lines >= EDIT_REQUIRED_LINES {
            let request = self.contract_get("request");
            if person_asked_rewrite(request.as_str().unwrap_or_default()) {
                self.history_push(dict(vec![("step", json!(turn)), ("phase", s("rewrite_asked")), ("path", s(path)), ("reason", s(text::head(rewrite_reason, 200)))]));
                return None;
            }
            // The refusal ends: once for a file that takes seconds to rewrite, three times for a long one.
            limit = if current.len() < LONG_REWRITE_BYTES { SHORT_REWRITE_REFUSALS } else { LONG_REWRITE_REFUSALS };
            let refused = self.st().tl.edit_refusals.get(path).copied().unwrap_or(0);
            if refused >= limit {
                self.history_push(dict(vec![("step", json!(turn)), ("phase", s("rewrite_after_refusals")), ("path", s(path)), ("refused", json!(refused))]));
                return None;
            }
        } else if !(iteration && !rework && !current.trim().is_empty() && !self.st().tl.edit_refused.contains(path)) {
            // A short file: only a stub the project already had is refused, once (Aider pilot: a 9-line
            // stub rewritten whole lost its signature).
            return None;
        }
        self.tl(|t| {
            t.edit_refused.insert(path.to_string());
            *t.edit_refusals.entry(path.to_string()).or_insert(0) += 1;
        });
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("edit_required")), ("path", s(path))]));
        let refused = self.st().tl.edit_refusals.get(path).copied().unwrap_or(1);
        let left = limit.saturating_sub(refused);
        let after = match left {
            0 => "If the whole file really must be rewritten, the next write_file of this file is accepted, at the cost of minutes of generation.".to_string(),
            1 => "A whole rewrite costs minutes of generation; it is accepted after 1 more refusal.".to_string(),
            n => format!("A whole rewrite costs minutes of generation; it is accepted after {n} more refusals."),
        };
        let why = if rework { "the work came back for a specific problem" } else { "the person asked for a change to it" };
        Some(dict(vec![
            ("ok", json!(false)),
            ("reason", Reason::EditRequired.value()),
            ("path", s(path)),
            ("detail", s(&format!("{path} already exists ({lines} lines) and {why}: change only the lines that must change with apply_edit, for example {{\"path\": \"{path}\", \"old\": \"<the exact lines to change>\", \"new\": \"<their new text>\"}}; several apply_edit calls for several places. {after}"))),
        ]))
    }

    /// Arc's own write_file named by the engine before its content (the `earendel_call` frame): when
    /// the rewrite rule refuses it, the refusal is kept for the turn and true stops the generation
    /// there, so the model does not write a file that would be refused (audit 2026-11-29).
    pub fn refuse_rewrite_early(&self, h: &Host<'_>, name: &str, path: &str) -> bool {
        let Some(turn) = self.st().tl.own_turn else { return false };
        // The live line says which file the model is writing now («Writing md2html.py…»), not «Thinking…»;
        // a call named without a file (ask_person, finish) is not said before it runs.
        if !path.is_empty() {
            let subject = in_flight_subject(name, &json!({"path": path}));
            self.tl(|t| t.named_call = Some(InFlight { id: 0, name: name.to_string(), subject, started: monotonic(), waiting: false }));
        }
        if name != "write_file" || path.is_empty() {
            return false;
        }
        match self.rewrite_refusal(h, path, "", turn) {
            Some(refusal) => {
                self.tl(|t| t.early_refusal = Some((path.to_string(), refusal)));
                true
            }
            None => false,
        }
    }

    /// What the delivery carries in `acceptance`: «no_changes» and «run_only» as they are, otherwise the
    /// facts (computed again when the source changed after finish, or when finish did not set them).
    fn delivered_facts_before_notice(&self, h: &Host<'_>) -> JR<Value> {
        let verdict = self.st().tl.checker_verdict.clone();
        let state = self.source_state(h)?;
        if matches!(verdict["state"].as_str(), Some("no_changes" | "run_only" | "facts")) && verdict["source_state"] == json!(state) {
            return Ok(verdict);
        }
        let facts = self.facts();
        let (notes, limit) = {
            let st = self.st();
            (st.tl.delivery_notes.clone(), st.tl.limit_reached.clone())
        };
        Ok(json!({"state": "facts", "facts": facts, "notes": notes, "source_state": state, "limit": limit}))
    }

    /// The delivery's facts (as computed at finish, or again when a file changed) with, for a change, each file of the kind asked
    /// for that is byte-identical to the one there when the job started (live test 2026-11-30, item 25).
    pub fn delivered_facts(&self, h: &Host<'_>) -> JR<Value> {
        let mut verdict = self.delivered_facts_before_notice(h)?;
        if verdict["state"] == "facts" {
            let notes = self.unchanged_media(h)?.into_iter().map(|p| trf!("{} non è cambiato dall\u{2019}ultima consegna (identico byte per byte)", p));
            if let Some(list) = verdict.get_mut("notes").and_then(Value::as_array_mut) {
                for note in notes {
                    if !list.contains(&s(&note)) {
                        list.push(s(&note));
                    }
                }
            }
        }
        Ok(verdict)
    }

    /// Every project file now, sources and the files listed apart (a picture a command wrote: live test
    /// 2026-11-30, five first finishes refused although the picture was there), with their hashes when
    /// the job started.
    fn media_rows(&self, h: &Host<'_>) -> JR<(Value, BTreeMap<String, String>)> {
        let mut rows = py::list(&h.workspace.list_files()?).to_vec();
        rows.extend(py::list(&h.workspace.list_other_files()?).iter().cloned());
        let mut before = self.st().tl.start_hashes.clone();
        before.extend(self.st().tl.start_other_hashes.clone());
        Ok((Value::Array(rows), before))
    }

    /// In a change to a project whose request asks for a file only a program makes (a picture, a sound, a
    /// video, a database, an archive), the files of that kind present when the job started and byte for
    /// byte the same now: the earlier delivery, handed over again unchanged. Facts, no judgement.
    pub fn unchanged_media(&self, h: &Host<'_>) -> JR<Vec<String>> {
        let request = py::str_of(&self.contract_get("request"));
        if !py::truthy(&self.contract_get("continues")) || !earendel_core::developer_intent::asks_for_program_made_file(&request) {
            return Ok(Vec::new());
        }
        let (pictures, data) = MEDIA_EXTENSIONS.split_at(21);
        let media = earendel_core::developer_intent::asks_for_media_file(&request);
        let wanted = |ext: &str| (media && pictures.contains(&ext)) || (earendel_core::developer_intent::asks_for_data_file(&request) && data.contains(&ext));
        let (rows, before) = self.media_rows(h)?;
        Ok(py::list(&rows).iter().filter_map(|row| {
            let path = py::str_of(get(row, "path"));
            let ext = path.rsplit_once('.').map(|(_, e)| e.to_ascii_lowercase()).unwrap_or_default();
            (wanted(ext.as_str()) && before.get(&path) == Some(&py::str_of(get(row, "sha256")))).then_some(path)
        }).collect())
    }


    // Project memory and the person's preferences (M1.16) ------------------

    /// A continued turn reads the project's ARC.md, then the host records the person's reply in
    /// it, whatever this job's outcome. A new project never sees a note left in the same folder.
    pub fn load_memory(&self, h: &Host<'_>) -> JR<()> {
        if !h.workspace.has("read_memory") || !py::truthy(&self.contract_get("continues")) {
            return Ok(());
        }
        let memory = h.workspace.read_memory()?;
        self.tl(|t| t.memory_text = memory.clone());
        let request = if py::has(&self.contract(), "request") { self.contract_get("request") } else { s("") };
        let reply = earendel_core::developer_memory::follow_up(&request).map_err(JobError::value)?;
        if let Some(reply) = reply {
            let written = earendel_core::developer_memory::with_correction(&memory, &s(&reply), &today())
                .map_err(JobError::value)
                .and_then(|text_value| h.workspace.write_memory(&text_value));
            match written {
                Ok(()) => self.history_push(dict(vec![("phase", s("memory")), ("ok", json!(true)), ("wrote", s("correction"))])),
                Err(error) if error.is("OSError") || error.is("ValueError") => {
                    self.history_push(dict(vec![("phase", s("memory")), ("ok", json!(false)), ("reason", s(error.message()))]))
                }
                Err(error) => return Err(error),
            }
        }
        Ok(())
    }

    /// At delivery the host writes the facts it has: Arc's finish summary, the last run on the
    /// person's file and its first output lines, the review verdict, Arc's optional note, earlier
    /// corrections. A fact this turn did not produce (no file run, no note) keeps its value from
    /// the earlier turn.
    /// The one file the person is told to open: the page of a page delivery, else the file a previous
    /// delivery of this project named (its ARC.md). None for a program run from the Terminal.
    pub fn delivered_entry(&self, h: &Host<'_>) -> Option<String> {
        let paths = crate::developer_checker::source_paths(h.workspace);
        if let Some(format) = self.contract_get("static_format").as_str() {
            let request = self.contract_get("request");
            if let Some(page) = crate::static_delivery::entry(format, &paths, request.as_str().unwrap_or("")) {
                return Some(page);
            }
        }
        let memory = h.workspace.read_memory().ok()?;
        let open = earendel_core::developer_memory::parse(&memory).ok()?.get("open").and_then(Value::as_str).map(str::to_string)?;
        paths.iter().any(|p| *p == open).then_some(open)
    }

    /// A second implementation of the same request in another technology (collaudo-app, build 23: the
    /// football job delivered index.html and a tkinter main.py, and the follow-up changed the one the
    /// person does not open): a new program source beside the delivered page is refused once in favour
    /// of the page; written again, it stays, with a note in the delivery.
    fn second_implementation(&self, h: &Host<'_>, name: &str, arguments: &Value, turn: i64) -> Option<Value> {
        if name != "write_file" {
            return None;
        }
        let path = py::str_or_empty(get(arguments, "path"));
        const OTHER: [&str; 9] = [".py", ".rs", ".swift", ".java", ".go", ".rb", ".c", ".cpp", ".kt"];
        let lower = path.to_lowercase();
        if path.contains('/') || !OTHER.iter().any(|x| lower.ends_with(x)) || h.workspace.read_file(&s(&path)).is_ok() {
            return None;
        }
        let entry = self.delivered_entry(h).filter(|e| e.to_lowercase().ends_with(".html") || e.to_lowercase().ends_with(".htm"))?;
        if self.st().tl.second_refused.contains(&path) {
            self.delivery_note(trf!("il progetto contiene anche {}, un\u{2019}altra versione: quella da aprire è {}", path, entry));
            return None;
        }
        self.tl(|t| {
            t.second_refused.insert(path.clone());
        });
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("second_implementation")), ("path", s(&path)), ("entry", s(&entry))]));
        Some(dict(vec![
            ("ok", json!(false)),
            ("reason", Reason::SecondImplementation.value()),
            ("detail", s(&format!("The person opens {entry}: the request is delivered there, as one page. Do not write a second version of it in another language; make the change in {entry} (apply_edit). If this file is really a separate part the request asks for, call write_file again."))),
        ]))
    }

    pub fn save_memory(&self, h: &Host<'_>, turn: i64) -> JR<()> {
        if !h.workspace.has("write_memory") {
            return Ok(());
        }
        let outcome = (|| -> JR<()> {
            let previous = if py::truthy(&self.contract_get("continues")) {
                Value::Object(earendel_core::developer_memory::parse(&h.workspace.read_memory()?).map_err(JobError::value)?)
            } else {
                json!({})
            };
            let open = self.delivered_entry(h).map(|p| s(&p)).unwrap_or(Value::Null);
            let (note, summary, run, output, review) = {
                let st = self.st();
                let run = st.tl.input_run.as_ref().map(|r| s(&dt::shown(py::list(get(r, "argv"))))).unwrap_or(Value::Null);
                (st.tl.memory_note.clone(), st.tl.finish_summary.clone(), run, st.tl.input_output.clone(), get(&st.review_report, "summary").clone())
            };
            let mut fields = Map::new();
            for (key, value) in [("open", open), ("note", note), ("summary", summary), ("run", run), ("output", output), ("review", review)] {
                let value = if py::truthy(&value) { value } else { get(&previous, key).clone() };
                fields.insert(key.into(), value);
            }
            let corrections = if py::has(&previous, "corrections") { py::list(&previous["corrections"]).to_vec() } else { Vec::new() };
            let rendered = earendel_core::developer_memory::render(&Value::Object(fields), &corrections).map_err(JobError::value)?;
            h.workspace.write_memory(&rendered)?;
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("memory")), ("ok", json!(true)), ("wrote", s("delivery"))]));
            Ok(())
        })();
        match outcome {
            Ok(()) => Ok(()),
            Err(error) if error.is("OSError") || error.is("ValueError") => {
                self.history_push(dict(vec![("step", json!(turn)), ("phase", s("memory")), ("ok", json!(false)), ("reason", s(error.message()))]));
                Ok(())
            }
            Err(error) => Err(error),
        }
    }

    /// The person's language and formats, derived by the host from the request and kept per
    /// account.
    pub fn load_preferences(&self) -> JR<()> {
        let path = self.st().tl.preferences_path.clone();
        if !py::truthy(&path) {
            return Ok(());
        }
        let path = py::str_of(&path);
        let stored = crate::jobs_bridge::read_preferences(&path);
        let request = if py::has(&self.contract(), "request") { self.contract_get("request") } else { s("") };
        let language = crate::developer_brief::request_language(&request).map(s).unwrap_or(Value::Null);
        let preferences = earendel_core::developer_memory::derive_preferences(&language, &stored);
        self.tl(|t| t.preferences = preferences.clone());
        if py::truthy(&preferences) && !py::eq(&preferences, &stored) {
            if let Err(error) = crate::jobs_bridge::write_preferences(&path, &preferences) {
                if error.is("OSError") || error.is("ValueError") {
                    self.history_push(dict(vec![("phase", s("preferences")), ("ok", json!(false)), ("reason", s(error.message()))]));
                } else {
                    return Err(error);
                }
            }
        }
        Ok(())
    }

    /// A Python or Node project that reads the person's files starts with leggi_dati.py or .js
    /// (native tests 2026-10-20..23: data programs broke on real headers, date formats or
    /// separators).
    pub fn seed_data_helper(&self, h: &Host<'_>) -> JR<()> {
        let runtime = self.contract_get("runtime");
        let name = match runtime.as_str() {
            Some("python") => "leggi_dati.py",
            Some("node") => "leggi_dati.js",
            _ => return Ok(()),
        };
        let request = if py::has(&self.contract(), "request") { py::str_of(&self.contract_get("request")) } else { String::new() };
        if self.st().tl.inputs.is_empty() && !dt::file_words(&request) {
            return Ok(());
        }
        let rows = h.workspace.list_files()?;
        // Even a file with the helper's name can be the person's existing source.
        if !py::list(&rows).is_empty() {
            return Ok(());
        }
        let source = self.cfg().scripts_dir.join("developer-support").join(name);
        let written = std::fs::read_to_string(&source)
            .map_err(|e| JobError::raise("OSError", e.to_string()))
            .and_then(|t| h.workspace.write_file(&s(name), &s(&t)));
        match written {
            Ok(()) => self.tl(|t| t.data_helper = s(name)),
            Err(error) if error.is("OSError") || error.is("ValueError") => self.tl(|t| t.data_helper = json!(false)),
            Err(error) => return Err(error),
        }
        Ok(())
    }

    /// `ToolLoopJob.run`.
    pub async fn run_tool_loop(&self, h: &Host<'_>) -> JR<Value> {
        let result = self.run_tool_loop_inner(h).await;
        // A stage the delivery did not take is never left behind (as the plan engine's run).
        if !self.st().migration_ready {
            self.close_migration(h)?;
        }
        result
    }

    async fn run_tool_loop_inner(&self, h: &Host<'_>) -> JR<Value> {
        let mut outcome = self.run_turns(h).await;
        // Nothing the job started outlives it.
        self.stop_background();
        let reserved = std::mem::take(&mut self.st().reserve_s);
        if let Err(error) = &outcome {
            let past = self.st().deadline - reserved <= monotonic();
            let at_time_limit = error.is("TimeoutError") && (error.message() == "developer_deadline" || (error.message().is_empty() && past));
            let turn = self.history().iter().filter(|row| get(row, "phase").as_str() == Some("turn")).count() as i64 + 1;
            if at_time_limit && reserved > 0.0 && !h.cancel.is_set() {
                match self.finish_at_limit(h, turn, "time_limit").await {
                    Ok(Some(final_)) => outcome = Ok(self.with_summary(final_)),
                    Ok(None) => {}
                    Err(later) if later.is_exception() => {}
                    Err(later) => outcome = Err(later),
                }
                self.stop_background();
            } else if error.is_exception() && !at_time_limit && !h.cancel.is_set() && !self.run_only() && self.changed_since_start(h).unwrap_or(false) {
                // Audit 2026-11-29: an error that ended the turns (the engine, the project's size, the
                // host) ended the job failed with the files in the folder. They go out with the facts
                // and the error in the history; if that fails too, the job fails as before.
                self.history_push(dict(vec![("step", json!(turn)), ("phase", s("stopped_on_error")), ("type", s(&error.type_name())), ("reason", s(error.message()))]));
                // The error's own time is not the delivery's: a short room for the checks and the export.
                {
                    let mut st = self.st();
                    st.deadline = st.deadline.max(monotonic() + LIMIT_GRACE_S);
                }
                if let Ok(Some(final_)) = self.finish_at_limit(h, turn, "error").await {
                    outcome = Ok(self.with_summary(final_));
                }
                self.stop_background();
            }
        }
        match outcome {
            Ok(value) => Ok(value),
            Err(error) if error.is_cancelled() => {
                {
                    let mut st = self.st();
                    if st.review_status == "pending" {
                        st.review_status = "incomplete".into();
                    }
                }
                h.cancel.set();
                Err(error)
            }
            Err(error) if error.is_exception() => {
                {
                    let mut st = self.st();
                    if st.review_status == "pending" {
                        st.review_status = "incomplete".into();
                    }
                }
                let error = if !(error.is("TimeoutError") || error.is("OSError") || error.is("ValueError")) {
                    // 2026-10-20: an unexpected exception escaped the job and left the chat on
                    // "eseguo build e test" forever. Record its type and place, then fail visibly.
                    self.history_push(dict(vec![
                        ("phase", s("internal_error")),
                        ("type", s(&error.type_name())),
                        ("where", s(&format!("{}: {}", error.type_name(), error.message()))),
                    ]));
                    JobError::value("internal_error")
                } else {
                    error
                };
                let deadline = self.st().deadline;
                let reason = if error.message().is_empty() {
                    if monotonic() >= deadline { "developer_deadline".to_string() } else { "local_model_timeout".to_string() }
                } else {
                    error.message().to_string()
                };
                let metrics = error.metrics_or_cause();
                self.history_push(dict(vec![("phase", s("failure")), ("ok", json!(false)), ("reason", s(&reason)), ("metrics", metrics.clone())]));
                let out = {
                    let st = self.st();
                    dict(vec![
                        ("ok", json!(false)),
                        ("reason", s(&reason)),
                        ("metrics", metrics),
                        ("history", Value::Array(st.history.clone())),
                        ("review_status", s(&st.review_status)),
                        ("model_review", st.review_report.clone()),
                    ])
                };
                Ok(self.with_summary(out))
            }
            Err(error) => Err(error),
        }
    }

    /// What the project holds when the job starts: its source state, its files and their hashes.
    pub fn note_start_files(&self, h: &Host<'_>) -> JR<()> {
        let state = self.source_state(h)?;
        // The host's own data helper, just written by seed_data_helper, is not a file the project had
        // (collaudo-livelli l3, 2026-11-27: it made an empty project look runnable, and a run-only
        // contract delivered nothing).
        let helper = self.st().tl.data_helper.as_str().map(str::to_string);
        let rows = h.workspace.list_files()?;
        let files: BTreeSet<String> = py::list(&rows)
            .iter()
            .filter_map(|r| r["path"].as_str().map(str::to_string))
            .filter(|p| helper.as_deref() != Some(p.as_str()))
            .collect();
        let hashes = file_hashes(&rows);
        let others = file_hashes(&h.workspace.list_other_files()?);
        self.tl(|t| {
            t.start_state = Some(state);
            t.start_files = files;
            t.start_hashes = hashes;
            t.start_other_hashes = others;
        });
        Ok(())
    }

    fn empty_project(&self, h: &Host<'_>) -> bool {
        self.st().tl.inputs.is_empty()
            && h.workspace.list_files().is_ok_and(|rows| rows.as_array().is_some_and(Vec::is_empty))
    }

    fn single_html(&self) -> bool {
        // Also a page the contract chose because the request named no technology.
        crate::static_delivery::single_html_page(self.contract_get("request").as_str().unwrap_or_default())
            || (self.contract_get("static_format").as_str() == Some("html") && self.contract_get("role").as_str() != Some("backend"))
    }

    fn fresh_single_html(&self, h: &Host<'_>) -> bool {
        self.single_html() && self.empty_project(h)
    }

    /// The window the engine serves this job's model at, when it is smaller than the measured one
    /// (review of 9dbc0738: the engine fits the working model from 64K up by the Mac's memory, and a
    /// view or a helper sized for 256K overflowed a model served at 64K). Arc's view, every helper's
    /// conversation and every turn's num_ctx follow `num_ctx_for`, so they all take it from here.
    ///
    /// Read at the job's start, the window is the engine's prediction for a model not loaded yet; if
    /// free memory changes before the first request loads it, it loads at another window. So it is
    /// read again once that request has loaded the model ([`Job::confirm_served_context`]), and each
    /// read sets the window, smaller or back up, never past the measured one.
    pub async fn learn_served_context(&self, h: &Host<'_>) {
        let model = py::str_of(&self.st().model);
        let Some(served) = h.transport.served_context(&s(&model)).await else { return };
        let mut st = self.st();
        let before = st.tl.cfg.num_ctx_for(&model);
        let measured = *st.tl.measured_num_ctx.get_or_insert(before);
        let cfg = &mut st.tl.cfg;
        if served > 0 {
            cfg.model_num_ctx.retain(|(m, _)| *m != model);
            cfg.model_num_ctx.push((model, served.min(measured)));
        }
    }

    /// After the job's first request that succeeded: the model is loaded now, so the engine reports the
    /// window it really serves (`/api/show` of a loaded model is its live window, as `/api/ps`), and
    /// every later step is sized for it. Once per job, on the tool loop.
    pub async fn confirm_served_context(&self, h: &Host<'_>) {
        if !self.kind.tool_loop || std::mem::replace(&mut self.st().tl.window_confirmed, true) {
            return;
        }
        self.learn_served_context(h).await;
    }

    async fn run_turns(&self, h: &Host<'_>) -> JR<Value> {
        self.learn_served_context(h).await;
        self.prepare_support(h, false)?;
        self.reuse_inputs(h)?;
        self.seed_data_helper(h)?;
        self.load_memory(h)?;
        self.load_preferences()?;
        self.capture_previous_output(h).await?;
        if self.st().tl.start_state.is_none() {
            self.note_start_files(h)?;
        }
        self.measure_existing_tests(h).await;
        let run_only = self.run_only();
        if self.a().brief_first && !run_only && self.st().tl.brief.is_null() {
            // An explicitly single-source deliverable has no modules to hand off. The actor
            // starts from the person's request and retains its normal tools, including questions.
            let request = self.contract_get("request");
            // A picture, a sound or a video is one short script too (live test 2026-11-30, item 8 «redo»:
            // a 132 s brief turned a chart into a command-line program with options).
            let asked = request.as_str().unwrap_or_default();
            let one_file = earendel_core::developer_intent::single_source_request(asked)
                || earendel_core::developer_intent::asks_for_program_made_file(asked);
            let static_file = matches!(self.contract_get("static_format").as_str(), Some("json" | "csv" | "txt" | "md"));
            let simple_new = self.single_html() || static_file || one_file || earendel_core::developer_intent::small_cli_request(asked);
            // The startup snapshot excludes the helper this job seeded. A fresh table tool
            // otherwise paid for a brief merely because its runtime supplied a parser.
            let fresh = { let st = self.st(); st.tl.inputs.is_empty() && st.tl.start_files.is_empty() };
            // So is a change to a one-file or picture project, and any change to a project of one file:
            // Arc reads its files itself (live test 2026-11-30: briefs of 112-418 s before the first turn
            // of nine changes, programs and pages, each restating the first request). A change to a
            // project of several files keeps its brief.
            let continues = py::truthy(&self.contract_get("continues"));
            let one_file_project = h.workspace.list_files().is_ok_and(|rows| rows.as_array().is_some_and(|r| r.len() == 1));
            if !((simple_new && fresh) || (continues && (one_file || one_file_project))) {
                if let Some(stopped) = self.make_brief(h).await? {
                    return Ok(stopped);
                }
            }
        }
        // The brief's independent parts: the host starts a builder for each in the first turn. Not on a
        // read-only request: a builder's part is merged into the sources.
        if self.a().delegate && !run_only && !self.st().source_readonly {
            let runtime = self.contract_get("runtime").as_str().unwrap_or("").to_string();
            let parallel = self.st().tl.parallel;
            let brief = self.st().tl.brief.clone();
            let calls = crate::developer_builder::host_build_calls(&brief, &runtime, parallel).unwrap_or_default();
            let host_builds = !calls.is_empty();
            self.tl(|t| t.host_parts = calls);
            // In the journal at once, not only at the end: the plan the helpers were started from.
            if let (Some(journal), true) = (self.journal(), py::truthy(&brief)) {
                let pays = host_builds || crate::developer_builder::split_pays(&brief, parallel);
                journal.plan(&brief, crate::developer_builder::parts_note_for(&brief, host_builds).filter(|_| pays).as_deref(), host_builds);
            }
        }
        let opening = self.opening(h)?;
        self.tl(|t| {
            t.opening = py::list(&opening).to_vec();
            t.exchanges.clear();
            t.elided.clear();
            t.dropped = 0;
        });
        if run_only {
            self.host_note(dt::RUN_ONLY_NOTE);
        }
        let model = self.st().model.clone();
        let thinks = match h.thinking_supported {
            Some(f) => f.call(vec![model.clone()], Map::new(), Scope::default()).await?,
            None => json!(h.transport.thinking_supported(&model).await?),
        };
        let mut next_html = if run_only || !self.st().tl.host_parts.is_empty() { None } else { missing_html_delivery(self, h) };
        let mut tried_html = false;
        let mut no_tool_streak = 0;
        let mut cut_streak = 0;
        let max_turns = self.st().tl.max_turns;
        {
            // Room for the final pass at the time limit ([`Self::finish_at_limit`]).
            let mut st = self.st();
            let left = st.deadline - monotonic();
            st.reserve_s = (left * LIMIT_RESERVE_SHARE).clamp(0.0, LIMIT_RESERVE_MAX_S);
        }
        for turn in 1..=max_turns {
            self.remaining(h)?;
            self.progress_event(h, Some("generation"), true, vec![("round", json!(turn))]);
            self.phase(h, if turn == 1 { earendel_i18n::tr("Progetto: genero le modifiche.") } else { earendel_i18n::tr("Progetto: correggo e verifico.") }).await?;
            self.take_corrections();
            let mut view = self.view()?;
            self.live(h, "turn", &turn.to_string());
            let left = max_turns - turn + 1;
            if left == 10 || left == 3 {
                // 2026-10-21: correct programs were lost because the actor kept polishing
                // until the turn limit without calling finish again.
                self.host_note(&format!("{left} turns are left. If the program already does what the request asks on its examples, call finish now; otherwise fix only the most important remaining problem, then call finish."));
                view = self.view()?;
            }
            let recovery = next_html.take();
            if let Some(path) = &recovery {
                view = json!([
                    {"role":"system","content":format!("Return the complete standalone HTML document as source text. Start with <!DOCTYPE html> and end with </html>. Implement the user's request and acceptance criteria within the output budget. {}", earendel_sandbox::offline_html::AUTHOR_NOTE)},
                    {"role":"user","content":json!({"request":self.contract_get("request"),"filename":path}).to_string()}
                ]);
            }
            let generator = ActorGenerator { job: self, h, thinks: thinks.clone(), html_path: recovery.as_deref() };
            self.st().live_active = h.live_sink.is_some();
            let generating = monotonic();
            let host_parts = std::mem::take(&mut self.st().tl.host_parts);
            let outcome = if turn == 1 && !host_parts.is_empty() {
                // The first turn is the host's: one build call per part, no model call.
                Ok((json!({"content": "", "tool_calls": host_parts, "done_reason": "stop"}), json!({})))
            } else {
                // Arc's own turn: the engine may name a write_file before its content (refuse_rewrite_early).
                let direct = recovery.is_some();
                self.tl(|t| {
                    t.own_turn = (!direct).then_some(turn);
                    t.early_refusal = None;
                });
                if turn == 1 {
                    self.progress_event(h, Some("first_action"), true, vec![]);
                    self.phase(h, earendel_i18n::tr("Progetto: preparo il primo passo.")).await?;
                }
                let generated = async { py::unpack2(self.generation(h, &generator, view.clone()).await?) }.await;
                if turn == 1 {
                    self.progress_event(h, Some("generation"), true, vec![]);
                }
                self.tl(|t| t.own_turn = None);
                self.end_named_call();
                generated
            };
            self.spent("actor", generating);
            self.st().live_active = false;
            let (mut reply, metrics) = match outcome {
                Ok(pair) => pair,
                Err(error) if error.is("TimeoutError") => {
                    if error.message() != "local_model_timeout" {
                        return Err(error);
                    }
                    // One turn ran past its limit: keep the job, act without reasoning next.
                    let limit = self.st().generation_limit_s.clone().unwrap_or(Value::Null);
                    self.history_push(dict(vec![("step", json!(turn)), ("phase", s("turn")), ("ok", json!(false)), ("reason", s("turn_timeout")), ("limit_s", limit)]));
                    self.tl(|t| t.act_now = true);
                    self.host_note("Your previous turn took too long and was stopped before any tool call. Act now: make the single most useful tool call for the next step.");
                    continue;
                }
                Err(error) if error.is("ValueError") => {
                    if error.message() == "project_context_too_large" || error.message() == "host_support_changed" {
                        return Err(error);
                    }
                    if error.message() == EARLY_REFUSAL {
                        // A write_file refused when the engine named it, before its content: the
                        // model reads the refusal as the answer to that call, and the turn goes on.
                        if let Some((path, refusal)) = self.tl(|t| t.early_refusal.take()) {
                            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("turn")), ("ok", json!(false)), ("reason", s(EARLY_REFUSAL)), ("path", s(&path))]));
                            let placeholder = "[not written: the call was refused when it began]";
                            let assistant = json!({"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "write_file", "arguments": {"path": path, "content": placeholder}}}]});
                            let mut shown = refusal.clone();
                            py::set(&mut shown, "refused_before_content", json!(true));
                            let text_value = dt::model_tool_result("write_file", &shown)?;
                            self.add_exchange(vec![
                                (assistant.clone(), Some(assistant)),
                                (dict(vec![("role", s("tool")), ("tool_name", s("write_file")), ("content", s(&text_value))]), None),
                            ]);
                            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("tool")), ("tool", s("write_file")), ("ok", json!(false)), ("reason", s("edit_required")), ("path", s(&path))]));
                            continue;
                        }
                    }
                    if [stream::REPEATING, stream::ENGINE_SILENT].contains(&error.message()) {
                        // Founder decision 2026-11-29: a turn that degenerates is stopped by what it
                        // produces, not by a clock; only that turn ends, and the job goes on. What it
                        // produced is dropped, as a cut turn's is.
                        let repeating = error.message() == stream::REPEATING;
                        let elapsed = py::float(dt::round1(monotonic() - generating));
                        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("turn")), ("ok", json!(false)), ("reason", s(error.message())),
                                                    ("metrics", error.metrics()), ("elapsed_s", elapsed)]));
                        if repeating {
                            // The loop is usually in the reasoning: the next turn acts without it.
                            self.tl(|t| t.act_now = true);
                            self.host_note("Your previous turn was stopped because it repeated the same lines over and over; nothing else came of it, and it was dropped. Continue from where the work is: make the single most useful tool call for the next step.");
                        } else {
                            self.host_note(&format!(
                                "During your previous turn the engine sent nothing at all for {} minutes and reported no work, so the host stopped that turn; nothing of it was kept. Continue: make the single most useful tool call for the next step.",
                                (crate::ollama::ENGINE_SILENCE_S / 60.0).round() as i64
                            ));
                        }
                        continue;
                    }
                    if error.message() == "thinking_budget" {
                        // Reasoning ran past its budget before any output (M1.15: 1.6 % of turns
                        // took 24 % of generation): act now, without reasoning, on the next turn.
                        // Its time, which no metrics show (live job 2026-11-03: six such turns, ≈ 140 s each).
                        let elapsed = py::float(dt::round1(monotonic() - generating));
                        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("turn")), ("ok", json!(false)), ("reason", s("thinking_budget")),
                                                    ("elapsed_s", elapsed)]));
                        self.tl(|t| t.act_now = true);
                        if !run_only && !tried_html {
                            next_html = missing_html_delivery(self, h);
                            tried_html = next_html.is_some();
                        }
                        self.host_note("Your previous turn reasoned past its budget and was stopped before any tool call. Act now: make the single most useful tool call for the next step.");
                        continue;
                    }
                    self.history_push(dict(vec![
                        ("step", json!(turn)),
                        ("phase", s("turn")),
                        ("ok", json!(false)),
                        ("reason", s(error.message())),
                        ("metrics", error.metrics()),
                        ("context_bytes", json!(dt::size(&view)?)),
                    ]));
                    let history = self.history();
                    let recent: Vec<&Value> = history.iter().filter(|row| get(row, "phase").as_str() == Some("turn")).collect();
                    let recent: Vec<&Value> = recent.iter().rev().take(3).rev().copied().collect();
                    if recent.len() == 3 && recent.iter().all(|row| !py::truthy(get(row, "ok")) && get(row, "reason").as_str() == Some(error.message())) {
                        // The engine refuses every turn the same way (2026-10-24: 80 turns in
                        // seconds on a 400). What was written goes out with the facts (audit
                        // 2026-11-29: it ended failed with the files in the folder); a run-only
                        // request's report is what ran, when something ran.
                        let reason = error.message().to_string();
                        if run_only {
                            if !self.st().tl.ran.is_empty() {
                                if let (_, Some(final_)) = self.run_only_report(h, turn + 1).await? {
                                    return Ok(self.with_summary(final_));
                                }
                            }
                        } else if self.changed_since_start(h)? {
                            // Only what this job changed: an unchanged project goes back with the
                            // engine's cause and what to do next (review 2026-11-29).
                            if let Some(final_) = self.finish_at_limit(h, turn + 1, "model_failed").await? {
                                return Ok(self.with_summary(final_));
                            }
                        }
                        return Ok(self.with_summary(self.stop_result(&reason)));
                    }
                    // Size advice only when the failure is about length (no output cap since 2026-11-29).
                    let long = ["length", "truncat", "too_long", "too_large"].iter().any(|w| error.message().contains(w));
                    let next = if long { "Write a long file in parts, or change an existing one with apply_edit." } else { "Make the next tool call again; if the same failure comes back, try a different call." };
                    self.host_note(&format!("Your previous turn failed on the host ({}), so none of its tool calls ran. {next}", error.message()));
                    continue;
                }
                Err(error) => return Err(error),
            };
            let direct_html = recovery.is_some();
            if let Some(path) = recovery {
                let page = completed_html(&reply).filter(|_| missing_html_delivery(self, h).as_ref() == Some(&path));
                let calls = page.map(|content| json!([
                    {"function":{"name":"write_file","arguments":{"path":path,"content":content}}},
                    {"function":{"name":"finish","arguments":{"summary":path}}}
                ]));
                self.history_push(json!({"step":turn,"phase":"html_direct","trigger":if turn == 1 {"initial"} else {"thinking_budget"},"document_complete":calls.is_some(),"path":path}));
                reply["tool_calls"] = calls.unwrap_or_else(|| json!([]));
                reply["content"] = json!("");
            }
            self.tl(|t| t.act_now = false);
            if let Some(journal) = self.journal() {
                journal.model_call(turn, "actor", &metrics);
            }
            // An «act now» or direct-page turn runs without thinking by the job's own rule: it never
            // replaces the level the job's other turns thought at.
            if let Some(r) = get(&metrics, "earendel_reasoning").as_object() {
                let r = Value::Object(r.clone());
                self.tl(|t| {
                    if r["level"] != json!(earendel_core::thinking::OFF) || t.reasoning.is_none() {
                        t.reasoning = Some(r);
                    }
                });
            }
            let (eval_count, eval_duration) = (get(&metrics, "eval_count").clone(), get(&metrics, "eval_duration").clone());
            if py::truthy(&eval_count) && py::truthy(&eval_duration) {
                let speed = py::num(&eval_count).unwrap_or(0.0) / (py::num(&eval_duration).unwrap_or(0.0) / 1e9);
                let cfg = self.tcfg();
                let context_bytes = dt::size(&view)?;
                let limit = self.tl(|t| {
                    t.speeds.push(speed);
                    if t.speeds.len() > 5 {
                        let cut = t.speeds.len() - 5;
                        t.speeds.drain(..cut);
                    }
                    let lowest = t.speeds.iter().copied().skip(1).fold(t.speeds[0], |a, b| if b < a { b } else { a });
                    dt::turn_limit_for(Some(lowest), context_bytes, &cfg)
                });
                self.st().generation_limit_s = Some(json!(limit));
                self.stretch_deadline();
            }
            let calls = py::list(py::idx(&reply, "tool_calls")?).to_vec();
            let truncated = get(&reply, "done_reason").as_str() == Some("length");
            let mut names = Vec::new();
            for c in &calls {
                if !py::is_dict(c) {
                    return Err(JobError::raise("AttributeError", format!("'{}' object has no attribute 'get'", pyobj::type_name(c))));
                }
                let function = if py::has(c, "function") { get(c, "function").clone() } else { json!({}) };
                if !py::is_dict(&function) {
                    return Err(JobError::raise("AttributeError", format!("'{}' object has no attribute 'get'", pyobj::type_name(&function))));
                }
                names.push(get(&function, "name").clone());
            }
            self.history_push(dict(vec![
                ("step", json!(turn)),
                ("phase", s("turn")),
                ("ok", json!(!truncated)),
                ("metrics", metrics.clone()),
                ("context_bytes", json!(dt::size(&view)?)),
                ("done_reason", get(&reply, "done_reason").clone()),
                ("tools", Value::Array(names)),
            ]));
            let content = py::str_of(py::idx(&reply, "content")?);
            // Audit 2026-11-29: a cut turn dropped every call and blamed the output limit. Its cause is
            // read from the counts (the context full, or the output limit), its complete calls run,
            // and three cut turns in a row deliver what exists.
            let mut cut_note: Option<String> = None;
            if truncated {
                cut_streak += 1;
                let model = py::str_of(&self.st().model);
                let cfg = self.tcfg();
                let num_ctx = cfg.num_ctx_for(&model) as f64;
                let used = py::num(get(&metrics, "prompt_eval_count")).unwrap_or(0.0) + py::num(get(&metrics, "eval_count")).unwrap_or(0.0);
                let context_full = used >= num_ctx * 0.97;
                if context_full {
                    // The next view is shorter: earlier steps give way first.
                    self.tl(|t| t.squeeze = (if t.squeeze > 0.0 { t.squeeze } else { 1.0 } * 0.75).max(0.3));
                }
                // The turn's output bound is the served context unless a setting made it smaller (no
                // output cap of Earendel's since 2026-11-29): only then is it named as a limit.
                let cause = if context_full {
                    format!("the context is full ({} of {} tokens): the host has shortened earlier steps, so read again what you need", used as i64, num_ctx as i64)
                } else if (cfg.actor_output_tokens as f64) < num_ctx {
                    format!("it reached the output limit of {} tokens set for this job", cfg.actor_output_tokens)
                } else {
                    "it filled the model's context before it ended".to_string()
                };
                if cut_streak >= 3 && !run_only {
                    self.history_push(dict(vec![("step", json!(turn)), ("phase", s("cut_off")), ("turns", json!(cut_streak))]));
                    if let Some(final_) = self.finish_at_limit(h, turn + 1, "cut_off").await? {
                        return Ok(self.with_summary(final_));
                    }
                }
                if calls.is_empty() {
                    let t = dt::excerpt(&content, 2048);
                    self.add_exchange(vec![(json!({"role": "assistant", "content": t}), Some(json!({"role": "assistant", "content": text::head(&t, 160)})))]);
                    if text::strip(&content).is_empty() {
                        // Reasoning ran to the end without acting: the next turn acts without thinking,
                        // and a missing page is written directly (what the old thinking stop triggered).
                        self.tl(|t| t.act_now = true);
                        if !run_only && !tried_html {
                            next_html = missing_html_delivery(self, h);
                            tried_html = next_html.is_some();
                        }
                    }
                    self.host_note(&format!("Your previous turn was cut off before any complete tool call: {cause}. Act now: make the single most useful tool call for the next step, small (apply_edit, or a long file in parts)."));
                    continue;
                }
                cut_note = Some(format!("Your previous turn was cut off: {cause}. The calls that arrived complete ran; one cut off did not (`cut_off`): send it again, smaller (apply_edit, or a long file in parts)."));
            } else {
                cut_streak = 0;
            }
            if calls.is_empty() {
                no_tool_streak += 1;
                let t = dt::excerpt(&content, 2048);
                self.add_exchange(vec![(json!({"role": "assistant", "content": t}), Some(json!({"role": "assistant", "content": text::head(&t, 160)})))]);
                let said = text::strip(&content).to_string();
                if !said.is_empty() {
                    // The model's own words for the person, kept for a delivery made at the streak limit.
                    let units: usize = said.chars().map(char::len_utf16).sum();
                    let cut = if units > dt::SUMMARY_MAX_CHARS { cut_summary(&said, dt::SUMMARY_MAX_CHARS) } else { said.clone() };
                    self.tl(|t| t.last_prose = Some(cut));
                } else {
                    // Reasoning and no word, no call: the next turn acts without thinking, as the
                    // constant's rule says (developer_tools.rs, NO_TOOL_STREAK_LIMIT).
                    self.tl(|t| t.act_now = true);
                }
                if no_tool_streak >= self.tcfg().no_tool_streak_limit {
                    // Audit 2026-11-29: «Done, the program is complete» in prose three times ended the
                    // job failed with the files in the folder. They go out with the facts, as at the
                    // turn limit, with the model's last words as the summary; a run-only request's
                    // report is what ran and those words.
                    self.history_push(dict(vec![("step", json!(turn)), ("phase", s("no_tool_calls")), ("turns", json!(no_tool_streak))]));
                    let words = self.tl(|t| {
                        if let Some(words) = t.last_prose.clone() {
                            t.finish_summary = s(&words);
                        }
                        t.last_prose.clone()
                    });
                    if run_only {
                        if let (_, Some(final_)) = self.run_only_report(h, turn + 1).await? {
                            return Ok(self.with_summary(final_));
                        }
                    } else if let Some(final_) = self.finish_at_limit(h, turn + 1, "no_tool_calls").await? {
                        return Ok(self.with_summary(final_));
                    }
                    // Nothing to deliver: the model's last words still reach the person.
                    let mut stopped = self.stop_result("no_tool_calls");
                    if let Some(words) = words {
                        py::set(&mut stopped, "last_words", s(&words));
                    }
                    return Ok(self.with_summary(stopped));
                }
                self.host_note("No tool was called. Continue with tool calls. If the work is complete, call finish with this text as its summary.");
                continue;
            }
            no_tool_streak = 0;
            self.tl(|t| t.last_prose = None);
            self.assistant_note(h, turn, get(&reply, "content"));
            let assistant = dict(vec![("role", s("assistant")), ("content", s(&content)), ("tool_calls", Value::Array(calls.clone()))]);
            // Ollama's Qwen renderers read earlier reasoning only from this field: without it the
            // model sees itself acting without thinking (Qwen3.8 preserves thinking by default).
            let thought = get(&reply, "thinking");
            let mut full = assistant.clone();
            if py::truthy(thought) {
                py::set(&mut full, "thinking", thought.clone());
            }
            let mut elided_calls = Vec::new();
            for c in &calls {
                elided_calls.push(dt::elided_call(c)?);
            }
            let mut elided = assistant.clone();
            py::set(&mut elided, "content", s(text::head(&content, 160)));
            py::set(&mut elided, "tool_calls", Value::Array(elided_calls));
            let mut pairs = vec![(full, Some(elided))];
            let mut final_: Option<Value> = None;
            let cfg = self.tcfg();
            // Two or more build parts in one turn work at the same time (developer_builder.rs).
            let mut ready = self.build_parts_together(h, &calls, cfg.max_calls_per_turn, turn).await;
            let mut direct_write_failed = false;
            let state_before = self.source_state(h)?;
            let green_before = self.checks_green(h)?;
            let mut progressed = false;
            let runs = calls_that_run(&calls, cfg.max_calls_per_turn);
            for (index, call) in calls.iter().enumerate() {
                let function = get(call, "function").clone();
                let name = get(&function, "name").as_str().unwrap_or("").to_string();
                let result = if final_.is_some() || direct_write_failed || !runs[index] {
                    not_executed(&cfg)
                } else {
                    if !py::is_dict(&function) {
                        return Err(JobError::raise("AttributeError", format!("'{}' object has no attribute 'get'", pyobj::type_name(&function))));
                    }
                    let raw_arguments = if py::has(&function, "arguments") { get(&function, "arguments").clone() } else { json!({}) };
                    match self.tool_arguments(&name, &raw_arguments) {
                        // The call the turn's end cut in the middle (audit 2026-11-29).
                        Err(error) if error.is("ValueError") && truncated && index + 1 == calls.len() => dict(vec![
                            ("ok", json!(false)),
                            ("reason", s("cut_off")),
                            ("detail", s("This call was cut off by the end of your turn, so it did not run. Send it again, smaller: apply_edit for a change, or a long file in parts.")),
                        ]),
                        Err(error) if error.is("ValueError") => {
                            // The tools offered this turn (check_web only where offered, view_image only with vision).
                            let mut result = self.argument_refusal(&name, &error);
                            py::set(&mut result, "tools", self.offered_tool_names(h));
                            result
                        }
                        Err(error) => return Err(error),
                        Ok(arguments) => {
                            let (result, f) = match ready.remove(&index) {
                                Some(done) => done?,
                                None => self.guarded_call(h, &name, &arguments, turn).await?,
                            };
                            final_ = f;
                            result
                        }
                    }
                };
                if direct_html && name == "write_file" && !py::truthy(get(&result, "ok")) {
                    direct_write_failed = true;
                }
                if made_progress(&result) {
                    progressed = true;
                }
                let mut row = dict(vec![("step", json!(turn)), ("phase", s("tool")), ("tool", s(&name)), ("ok", get(&result, "ok").clone())]);
                for key in ["reason", "path", "stage", "changed"] {
                    if py::has(&result, key) {
                        py::set(&mut row, key, result[key].clone());
                    }
                }
                self.history_push(row);
                let text_value = dt::model_tool_result(&name, &result)?;
                let mut short = Map::new();
                for key in ["ok", "reason", "path", "stage", "profile", "exit_code", "sha256"] {
                    if py::has(&result, key) {
                        short.insert(key.into(), result[key].clone());
                    }
                }
                let short = py::dumps_utf8(&Value::Object(short))?;
                pairs.push((
                    dict(vec![("role", s("tool")), ("tool_name", s(&name)), ("content", s(&text_value))]),
                    Some(dict(vec![("role", s("tool")), ("tool_name", s(&name)), ("content", s(&format!("{short} [earlier result shortened]")))])),
                ));
            }
            self.add_exchange(pairs);
            if let Some(note) = cut_note {
                self.host_note(&note);
            }
            if let Some(final_) = final_ {
                return Ok(self.with_summary(final_));
            }
            // A turn whose every call was refused or repeated, on unchanged files, changed nothing
            // (collaudo-f72833bb e4: 62 identical runs refused; e5: 39 identical plans). After
            // NO_PROGRESS_TURNS of them the job delivers what it has, as at the turn limit.
            let state_after = self.source_state(h)?;
            // The board-games job (2026-11-29, 20261129T221332791Z-fab8adc4): node_check and node_test
            // passed at turns 25-26, then one edit and only different commands that exited 0 (jest again,
            // curl, the port, the server in the foreground). Each counted as progress below, finish was
            // never called, and the job went on until the person stopped it. Once the program is
            // written and every check passed at its latest run, QUIET_TURNS_AFTER_PASS turns that change
            // no file deliver the files with the facts of what ran (finish runs the checks again on them).
            let written = self.st().tl.start_state.as_deref().is_some_and(|start| start != state_after);
            if written && green_before && state_after == state_before && self.checks_green(h)? {
                let (quiet, told) = self.tl(|t| {
                    t.quiet_turns += 1;
                    (t.quiet_turns, std::mem::replace(&mut t.quiet_told, true))
                });
                if quiet >= QUIET_TURNS_AFTER_PASS {
                    self.history_push(dict(vec![("step", json!(turn)), ("phase", s("checks_passed_quiet")), ("turns", json!(quiet))]));
                    if let Some(final_) = self.finish_at_limit(h, turn + 1, "checks_passed_quiet").await? {
                        return Ok(self.with_summary(final_));
                    }
                    // Nothing was delivered (no source with content, or a refusal): the job goes on as
                    // before, not as one at a limit.
                    self.tl(|t| {
                        t.limit_reached = None;
                        t.quiet_turns = 0;
                    });
                } else if !told {
                    self.host_note(&format!("Every check you ran passed at its last run, and your last turn changed no file. If the work is done, call finish now to deliver it. After {} more turns in a row that change no file, the job delivers the files as they are, with what ran.", QUIET_TURNS_AFTER_PASS - 1));
                }
            } else {
                self.tl(|t| t.quiet_turns = 0);
            }
            if progressed || state_after != state_before {
                self.tl(|t| t.idle_turns = 0);
            } else {
                let idle = self.tl(|t| {
                    t.idle_turns += 1;
                    t.idle_turns
                });
                if idle >= NO_PROGRESS_TURNS {
                    self.history_push(dict(vec![("step", json!(turn)), ("phase", s("no_progress")), ("turns", json!(idle))]));
                    if let Some(final_) = self.finish_at_limit(h, turn + 1, "no_progress").await? {
                        return Ok(self.with_summary(final_));
                    }
                    self.history_push(dict(vec![("step", json!(turn)), ("phase", s("source")), ("ok", json!(false)), ("reason", s("source_creation_required"))]));
                    return Ok(self.with_summary(self.stop_result("correction_limit")));
                }
                if idle == NO_PROGRESS_TURNS - 2 {
                    self.host_note(&format!("Your last {idle} turns changed nothing: every call was refused or repeated a call whose result you already have. After two more such turns the job ends and delivers the files as they are. Make a different call that moves the work on, or call finish."));
                }
            }
        }
        if let Some(final_) = self.finish_at_limit(h, max_turns + 1, "turn_limit").await? {
            return Ok(self.with_summary(final_));
        }
        Ok(self.with_summary(self.stop_result("turn_limit")))
    }
}


fn render_state(t: &ToolState) -> Vec<Value> {
    let mut view: Vec<Value> = t.opening.iter().take(2).cloned().collect();
    if t.dropped > 0 {
        let mut note = format!("[host] {} earlier steps were omitted to fit the context. Read files again for their current content.", t.dropped);
        // Elision keeps a plan (its steps are a list, never shortened); dropping its exchange does
        // not, so the plan moves here. Only then: this note changes only when it must, and the
        // prefix after it stays cached.
        if t.plan_exchange < t.dropped {
            if let Some(lines) = plan_lines(&t.plan) {
                note.push_str(&format!("\nYour current plan (keep it current with update_plan):\n{lines}"));
            }
        }
        view.push(dict(vec![("role", s("user")), ("content", s(&note))]));
    }
    for index in t.dropped..t.exchanges.len() {
        for (full, elided) in &t.exchanges[index] {
            if t.elided.contains(&index) {
                view.push(elided.clone().unwrap_or_else(|| full.clone()));
            } else {
                view.push(full.clone());
            }
        }
    }
    view
}

/// A step's diff in the chat is cut here; the whole one is in Rivedi o annulla.
pub const STEP_DIFF_BYTES: usize = 3000;

pub const PLAN_STATUSES: [&str; 3] = ["todo", "doing", "done"];

/// update_plan's steps checked: 1 to 30 steps, each a text and one of the three statuses (todo when
/// left out), at most one step doing. Later steps marked doing become todo, and the note says so.
pub fn checked_plan(steps: &Value) -> Result<(Value, Option<&'static str>), &'static str> {
    let Some(list) = steps.as_array().filter(|l| !l.is_empty() && l.len() <= 30) else {
        return Err("steps must be a list of 1 to 30 steps");
    };
    let mut plan = Vec::new();
    let mut doing = false;
    let mut demoted = false;
    for x in list {
        if !py::is_dict(x) || !py::is_str(get(x, "step")) {
            return Err("each step needs a step text");
        }
        let status = if py::has(x, "status") { get(x, "status").as_str() } else { Some("todo") };
        let Some(mut status) = status.filter(|v| PLAN_STATUSES.contains(v)) else {
            return Err("status must be todo, doing or done");
        };
        if status == "doing" {
            if doing {
                status = "todo";
                demoted = true;
            }
            doing = true;
        }
        plan.push(dict(vec![("step", s(text::head(&py::str_of(get(x, "step")), 200))), ("status", s(status))]));
    }
    let open = plan.iter().any(|x| get(x, "status").as_str() == Some("todo"));
    let note = if demoted {
        Some("Only one step can be doing: the later ones are todo.")
    } else if !doing && open {
        // Prova guidata 2026-11-27: a plan of six todo steps stayed «0 of 6 done» to the end.
        Some("Mark the step you start now as doing, and each finished step as done, with update_plan.")
    } else {
        None
    };
    Ok((Value::Array(plan), note))
}

/// Tool calls without an update after which the plan is shown again.
pub const PLAN_REMINDER_CALLS: u32 = 3;

/// The plan shown again in a tool result when `calls` calls went by without updating it and a step
/// is still open: the person reads the plan in the chat, and it ticks only when the model updates it.
pub fn plan_reminder(plan: &Value, calls: u32) -> Option<String> {
    let steps = plan.as_array()?;
    if calls < PLAN_REMINDER_CALLS || !steps.iter().any(|x| get(x, "status").as_str() != Some("done")) {
        return None;
    }
    Some(format!("Your plan, as the person sees it now:\n{}\nIf a step is finished or another started, send update_plan before the next step.", plan_lines(plan)?))
}

/// The plan as the model reads it again: one `[status] step` line per step.
fn plan_lines(plan: &Value) -> Option<String> {
    let steps = plan.as_array().filter(|l| !l.is_empty())?;
    Some(steps.iter().map(|x| format!("- [{}] {}", py::str_of(get(x, "status")), py::str_of(get(x, "step")))).collect::<Vec<_>>().join("\n"))
}

/// `float(text)` as Python parses it (surrounding whitespace, underscores between digits,
/// inf/nan spellings).
pub(crate) fn parse_float(raw: &str) -> Option<f64> {
    let t = text::strip(raw);
    let lower = t.to_ascii_lowercase();
    let plain = lower.trim_start_matches(['+', '-']);
    if ["inf", "infinity", "nan"].contains(&plain) {
        let negative = lower.starts_with('-');
        let x = if plain == "nan" { f64::NAN } else { f64::INFINITY };
        return Some(if negative { -x } else { x });
    }
    if t.contains("__") || t.starts_with('_') || t.ends_with('_') {
        return None;
    }
    let cleaned = t.replace('_', "");
    if cleaned.is_empty() || !cleaned.chars().all(|c| c.is_ascii_digit() || "+-.eE".contains(c)) {
        return None;
    }
    cleaned.parse::<f64>().ok()
}

/// A regular file's bytes (never through a link), or None.
/// Tags the host frames prompts with (the opening's person_files, the brief's request, runtime,
/// environment and attached_files).
const FRAMES: [&str; 5] = ["person_files", "attached_files", "request", "runtime", "environment"];

/// A preview cannot open or close a block the host frames it in (a file's own text saying
/// `</person_files>` would read as the host's words): the `<` of any such tag, in any case,
/// becomes `&lt;`.
fn unframed(preview: &str) -> String {
    let lower = preview.to_ascii_lowercase();
    let mut out = String::with_capacity(preview.len());
    for (i, c) in preview.char_indices() {
        if c == '<' {
            let rest = lower[i + 1..].strip_prefix('/').unwrap_or(&lower[i + 1..]);
            if FRAMES.iter().any(|tag| rest.starts_with(tag)) {
                out.push_str("&lt;");
                continue;
            }
        }
        out.push(c);
    }
    out
}

/// An attached document's summary for the opening (M1.13 rows): its kind and size in pages,
/// whether it has text, and the first lines of its first page. Returns the text, for read_file.
/// What read_file shows of a document from `start`: at most READ_CHARS characters of its pages.
fn document_reply(path: &str, sha: &str, doc: &earendel_documents::Document, start: usize, ctx: i64) -> Value {
    let read = doc.excerpt(start, earendel_documents::READ_CHARS).and_then(|excerpt| {
        if excerpt.first < excerpt.last && excerpt.text.len() > (ctx.max(0) as usize) / 2 {
            // Extracted pages are at most PAGE_CHARS Unicode scalars. A dense page stays
            // navigable even on Light; a later call reads the next one by its original number.
            doc.excerpt(start, earendel_documents::PAGE_CHARS)
        } else {
            Ok(excerpt)
        }
    });
    let excerpt = match read {
        Ok(excerpt) => excerpt,
        Err(reason) => return dict(vec![("ok", json!(false)), ("path", s(path)), ("reason", s(&reason)), ("pages", json!(doc.pages.len()))]),
    };
    let mut out = dict(vec![
        ("ok", json!(true)),
        ("path", s(path)),
        ("document", s(doc.kind.label())),
        ("pages", json!(excerpt.pages)),
        ("first_page", json!(excerpt.first)),
        ("last_page", json!(excerpt.last)),
        ("content", s(&excerpt.text)),
    ]);
    if !sha.is_empty() {
        py::set(&mut out, "sha256", s(sha));
    }
    if excerpt.cut {
        py::set(&mut out, "truncated", json!(true));
    }
    if let Some(next) = excerpt.next() {
        py::set(&mut out, "next_page", json!(next));
    }
    if !doc.has_text() {
        py::set(&mut out, "note", s("No text found: the pages may be scanned images, which read_file cannot read."));
    }
    out
}

fn describe_document(item: &mut Value, kind: Option<earendel_documents::Kind>, bytes: &[u8], lines: usize, chars: usize) -> Option<earendel_documents::Document> {
    let kind = kind?;
    py::set(item, "reference", json!(kind.is_reference()));
    match earendel_documents::extract(kind, bytes) {
        Ok(doc) => {
            py::set(item, "document", s(&doc.summary()));
            py::set(item, "has_text", json!(doc.has_text()));
            let first = doc.pages.first().map(|p| p.text.as_str()).unwrap_or("");
            let shown: Vec<&str> = py::splitlines(first).into_iter().take(lines).map(|l| text::head(l, 300)).collect();
            py::set(item, "preview", s(text::head(&shown.join("\n"), chars)));
            Some(doc)
        }
        Err(reason) => {
            py::set(item, "document", s(kind.label()));
            py::set(item, "unreadable", s(&reason));
            None
        }
    }
}

fn read_regular(path: &std::path::Path, max: usize) -> Option<Vec<u8>> {
    use std::io::Read;
    use std::os::unix::fs::OpenOptionsExt;
    let file = std::fs::OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK).open(path).ok()?;
    let meta = file.metadata().ok()?;
    if !meta.file_type().is_file() || meta.len() as usize > max {
        return None;
    }
    let mut data = Vec::new();
    file.take(max as u64 + 1).read_to_end(&mut data).ok()?;
    Some(data)
}

/// The member names of a ZIP, from its central directory; empty for anything that is not a whole
/// archive as `export_zip` writes it.
fn zip_names(bytes: &[u8]) -> Vec<String> {
    let u16_at = |at: usize| bytes.get(at..at + 2).map(|b| u16::from_le_bytes([b[0], b[1]]) as usize);
    let u32_at = |at: usize| bytes.get(at..at + 4).map(|b| u32::from_le_bytes([b[0], b[1], b[2], b[3]]) as usize);
    let Some(end) = (0..bytes.len().saturating_sub(21)).rev().find(|&i| bytes[i..].starts_with(b"PK\x05\x06")) else { return Vec::new() };
    let (Some(count), Some(mut at)) = (u16_at(end + 10), u32_at(end + 16)) else { return Vec::new() };
    let mut names = Vec::new();
    for _ in 0..count {
        if !bytes.get(at..).is_some_and(|b| b.starts_with(b"PK\x01\x02")) {
            return Vec::new();
        }
        let (Some(name), Some(extra), Some(comment)) = (u16_at(at + 28), u16_at(at + 30), u16_at(at + 32)) else { return Vec::new() };
        let Some(raw) = bytes.get(at + 46..at + 46 + name) else { return Vec::new() };
        names.push(String::from_utf8_lossy(raw).into_owned());
        at += 46 + name + extra + comment;
    }
    names
}

/// What Arc reads when it may delegate (Rust only; the delegate tool says how).
pub const TEAMWORK: &str = "<teamwork>When the request has parts that do not depend on each other, or the person asks for agents or subagents: give each part to delegate with kind build (its files and its check), all in the same turn so they are built at the same time; then integrate them, run the checks and finish. Small or tightly coupled work you do yourself: a project of a few files is faster built by you alone than handed out.</teamwork>";

/// `date.today().isoformat()` (local time).
fn today() -> String {
    // SAFETY: time and localtime_r only write into values we own.
    unsafe {
        let now = libc::time(std::ptr::null_mut());
        let mut tm: libc::tm = std::mem::zeroed();
        libc::localtime_r(&now, &mut tm);
        format!("{:04}-{:02}-{:02}", tm.tm_year + 1900, tm.tm_mon + 1, tm.tm_mday)
    }
}

fn cjk(c: char) -> bool {
    matches!(c as u32, 0x3040..=0x30ff | 0x3400..=0x4dbf | 0x4e00..=0x9fff | 0xac00..=0xd7af | 0xf900..=0xfaff)
}

/// Sources with Chinese, Japanese or Korean characters when the request has none.
pub fn foreign_script_files(sources: &[(String, String)], request: &str) -> Vec<String> {
    if request.chars().any(cjk) {
        return Vec::new();
    }
    sources.iter().filter(|(_, t)| t.chars().any(cjk)).map(|(p, _)| p.clone()).collect()
}

/// Program files whose regular expressions read words as ASCII letters only (`[a-z]+`,
/// `[A-Za-z']+`, `[^a-zA-Z]+`): on people's text they cut accented letters. Live final26:
/// `re.findall(r"[a-z]+", ...)` counted «città» as «citt» and lost «è», and neither the review nor
/// the model's own tests (ASCII words only) saw it. Live final27d: `[a-zA-Z0-9]+` cut «perché» the
/// same way, so digits and the underscore do not make a class read accents; a class with other
/// letters does. `\w` under `re.ASCII` and `in string.ascii_letters` are the same split.
pub fn ascii_word_files(sources: &[(String, String)]) -> Vec<String> {
    const CODE: [&str; 11] = ["py", "js", "mjs", "cjs", "ts", "rb", "php", "go", "java", "swift", "rs"];
    let code = |path: &str| path.rsplit_once('.').is_some_and(|(_, ext)| CODE.contains(&ext));
    sources.iter().filter(|(p, t)| code(p) && ascii_word_class(t)).map(|(p, _)| p.clone()).collect()
}

fn ascii_word_class(text: &str) -> bool {
    let ascii_flag = |l: &str| {
        l.contains("re.ASCII") || l.contains("(?a)") || ["re.A)", "re.A,", "re.A |", "re.A|", "|re.A", "| re.A"].iter().any(|f| l.contains(f))
    };
    if text.lines().any(|l| (l.contains("\\w") && ascii_flag(l)) || l.contains("in string.ascii_letters")) {
        return true;
    }
    let chars: Vec<char> = text.chars().collect();
    let mut i = 0;
    while i < chars.len() {
        if chars[i] != '[' {
            i += 1;
            continue;
        }
        let mut j = i + 1;
        if chars.get(j) == Some(&'^') {
            j += 1;
        }
        let start = j;
        while j < chars.len() && chars[j] != ']' && chars[j] != '\n' {
            j += if chars[j] == '\\' { 2 } else { 1 };
        }
        if j >= chars.len() || chars[j] != ']' {
            // Not a class (a list over several lines, a quoted «[»): go on from the line's end.
            i = j;
            continue;
        }
        let class: String = chars[start..j].iter().collect();
        let rest = class.replace("a-z", "").replace("A-Z", "").replace("\\'", "").replace("\\-", "");
        let words = rest.replace("0-9", "").replace("\\d", "").replace('_', "");
        let letters = class.contains("a-z") || class.contains("A-Z");
        let repeated = matches!(chars.get(j + 1), Some('+' | '*' | '{'));
        if letters && repeated && words.chars().all(|c| matches!(c, '\'' | '’' | '-')) {
            // With digits or «_» it may check a code or a name whole ([a-z0-9_]+ in fullmatch,
            // /^[a-z0-9-]+$/): that is not a word split.
            let line_start = chars[..i].iter().rposition(|&c| c == '\n').map_or(0, |p| p + 1);
            let line: String = chars[line_start..].iter().take_while(|&&c| c != '\n').collect();
            let whole = line.contains("fullmatch") || (i > 0 && chars[i - 1] == '^');
            if words == rest || !whole {
                return true;
            }
        }
        i = j + 1;
    }
    false
}

/// What finish does with the seeded data helper.
#[derive(Debug, PartialEq, Eq)]
pub enum HelperVerdict {
    /// A source uses it.
    Keep,
    /// Unused while a source converts numbers by hand: refuse finish once.
    Block,
    /// Unused: not delivered.
    Remove,
}

pub fn helper_verdict(name: &str, sources: &[(String, String)], blocks: i64) -> HelperVerdict {
    let module = name.trim_end_matches(".py").trim_end_matches(".js");
    let others: Vec<&String> = sources.iter().filter(|(p, _)| p != name).map(|(_, t)| t).collect();
    if others.iter().any(|t| t.contains(module)) {
        return HelperVerdict::Keep;
    }
    let by_hand = if name.ends_with(".js") { ["parseFloat(", "Number("] } else { ["float(", "Decimal("] };
    if blocks < 1 && others.iter().any(|t| by_hand.iter().any(|f| t.contains(f))) {
        HelperVerdict::Block
    } else {
        HelperVerdict::Remove
    }
}

#[cfg(test)]
mod helper_tests {
    use super::*;

    #[test]
    fn a_comment_in_another_script_is_found() {
        let sources = vec![("main.py".to_string(), "# Se il nuovo nome è uguale al vecchio,跳过\n".to_string()),
                           ("ok.py".to_string(), "# città, perché, € — ü\n".to_string())];
        assert_eq!(foreign_script_files(&sources, "rinomina le foto"), vec!["main.py".to_string()]);
        assert!(foreign_script_files(&sources, "traduci 你好 in italiano").is_empty());
    }

    #[test]
    fn words_read_as_ascii_letters_only_are_found() {
        // Live final26: re.findall(r"[a-z]+", text.lower()) counted «città» as «citt» and dropped
        // «è»; the model's review and its own tests used ASCII words only.
        let f = |path: &str, text: &str| vec![(path.to_string(), text.to_string())];
        for (path, text) in [
            ("main.py", "parole = re.findall(r\"[a-z]+\", testo.lower())"),
            ("main.py", "re.findall(r'[A-Za-z]+', t)"),
            ("main.py", "re.split(r\"[^a-zA-Z]+\", t)"),
            ("words.js", "const w = text.match(/[a-z']+/g);"),
            ("lib/count.py", "WORD = re.compile(r\"\\b[a-zA-Z-]+\\b\")"),
        ] {
            assert_eq!(ascii_word_files(&f(path, text)), vec![path.to_string()], "{text}");
        }
        for (path, text) in [
            ("main.py", "re.findall(r\"[^\\W\\d_]+\", testo.lower())"),
            ("main.py", "re.findall(r\"[a-zà-ÿ]+\", t)"),
            ("main.py", "re.fullmatch(r\"[a-f0-9]+\", digest)"),
            ("main.py", "re.fullmatch(r\"[a-z0-9_]+\", name)"),
            ("words.js", "text.match(/\\p{L}+/gu)"),
            ("README.md", "usa [a-z]+ per le parole"),
        ] {
            assert!(ascii_word_files(&f(path, text)).is_empty(), "{text}");
        }
    }

    #[test]
    fn digits_or_the_underscore_do_not_make_a_class_read_accents() {
        // Live final27d: re.findall(r"[a-zA-Z0-9]+", text.lower()) turned «perché perché» into
        // «perch 2» and lost «È è»; the 0-9 left in the class hid it from the check.
        let f = |path: &str, text: &str| vec![(path.to_string(), text.to_string())];
        for (path, text) in [
            ("main.py", "    words = re.findall(r\"[a-zA-Z0-9]+\", text.lower())"),
            ("main.py", "re.findall(r\"[a-z0-9_']+\", t)"),
            ("main.py", "re.split(r\"[^a-z\\d]+\", t)"),
            ("words.js", "const w = text.toLowerCase().match(/[a-z0-9]+/g);"),
            ("main.py", "re.findall(r\"\\w+\", t, re.ASCII)"),
            ("main.py", "WORD = re.compile(r\"\\w+\", flags=re.A)"),
            ("main.py", "pulito = ''.join(c for c in t if c in string.ascii_letters or c.isspace())"),
        ] {
            assert_eq!(ascii_word_files(&f(path, text)), vec![path.to_string()], "{text}");
        }
        for (path, text) in [
            ("main.py", "if not re.fullmatch(r\"[a-zA-Z0-9_]+\", name): raise ValueError(name)"),
            ("check.js", "if (!/^[a-z0-9-]+$/.test(slug)) throw new Error(slug);"),
            ("main.py", "re.findall(r\"\\w+\", t)"),
            ("main.py", "re.compile(r\"\\d+\", re.ASCII)"),
            ("main.py", "token = ''.join(random.choice(string.ascii_letters + string.digits) for _ in range(8))"),
        ] {
            assert!(ascii_word_files(&f(path, text)).is_empty(), "{text}");
        }
    }

    #[test]
    fn a_bracket_left_open_on_its_line_does_not_hide_the_pattern_below() {
        // A list written over several lines («STOP = [» then its items) opens a bracket the line
        // does not close: the scan must go on to the next line, not stop for the whole file.
        let text = "STOP = [\n    \"il\",\n    \"la\",\n]\nprint('[')\nparole = re.findall(r\"[a-z]+\", testo.lower())\n";
        assert_eq!(ascii_word_files(&[("main.py".to_string(), text.to_string())]), vec!["main.py".to_string()]);
    }

    #[test]
    fn an_unused_data_helper_is_used_or_not_delivered() {
        let helper = ("leggi_dati.py".to_string(), "def parse_number(t): ...".to_string());
        let uses = ("main.py".to_string(), "from leggi_dati import parse_number".to_string());
        let by_hand = ("main.py".to_string(), "voto = float(riga)".to_string());
        let plain = ("main.py".to_string(), "print(len(open(p).read().split()))".to_string());
        assert_eq!(helper_verdict("leggi_dati.py", &[helper.clone(), uses], 0), HelperVerdict::Keep);
        assert_eq!(helper_verdict("leggi_dati.py", &[helper.clone(), by_hand.clone()], 0), HelperVerdict::Block);
        assert_eq!(helper_verdict("leggi_dati.py", &[helper.clone(), by_hand], 1), HelperVerdict::Remove, "refused once only");
        assert_eq!(helper_verdict("leggi_dati.py", &[helper, plain], 0), HelperVerdict::Remove);
        let js = ("main.js".to_string(), "const v = parseFloat(x)".to_string());
        assert_eq!(helper_verdict("leggi_dati.js", &[js], 0), HelperVerdict::Block);
    }
}


#[cfg(test)]
mod delivered_tests {
    use super::*;

    /// The Artefatti page lists what was delivered: the ZIP's own entries, read back from its
    /// central directory (live test final6, job 10: the model's fixtures in build/test_files showed).
    #[test]
    fn the_delivered_files_are_the_zips_entries() {
        let mut zip = earendel_sandbox::artifacts::ZipWriter::default();
        zip.add("contatore_file.py", b"print(1)\n", 0o644).unwrap();
        zip.add("build/app", b"\xcf\xfa", 0o755).unwrap();
        zip.add("dati/città.txt", b"x", 0o644).unwrap();
        let bytes = zip.finish();
        assert_eq!(zip_names(&bytes), vec!["contatore_file.py", "build/app", "dati/città.txt"]);
        assert_eq!(zip_names(b"not a zip"), Vec::<String>::new());
        assert_eq!(zip_names(&bytes[..bytes.len() - 3]), Vec::<String>::new(), "a cut archive names nothing");
    }
}


#[cfg(test)]
mod document_window_tests {
    use super::*;

    #[test]
    fn dense_document_pages_stay_navigable_in_the_light_window() {
        let dense = earendel_documents::Document::from_text(earendel_documents::Kind::Recording, &"🦔".repeat(12000));
        let first = document_reply("a", "", &dense, 1, 32768);
        assert_eq!(first["next_page"], 2);
        assert!(first["content"].as_str().unwrap().len() <= 16384);
        assert_eq!(document_reply("a", "", &dense, 3, 32768)["last_page"], 3);
        assert_eq!(document_reply("a", "", &dense, 1, 131072)["last_page"], 3);
        let ascii = earendel_documents::Document::from_text(earendel_documents::Kind::Recording, &"a".repeat(12000));
        assert_eq!(document_reply("a", "", &ascii, 1, 32768)["last_page"], 3);
    }
}

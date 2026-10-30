//! `export_run` and the command line (`portable_verification.py export --run-id --destination`):
//! the generated allowlisted report and EAR-002's filtered events, nothing else. Synthetic
//! artifacts stay in the test workspace, never in diagnostics exports.

use crate::report::{self, clean_report, counts, grouped_timings, readable, row, suite_for};
use crate::val::{self, item, iterate, s};
use crate::zlib::{read_archive, ZipWriter};
use earendel_data::pyjson::{self, Val};
use earendel_host::resident_model::io::{self, PyExc, PyResult};
use earendel_host::runtime_diagnostics::{self, Build, NativeSeams, Store};
use std::path::{Path, PathBuf};

/// `(store or diagnostics.STORE).export(destination, run_id)`.
pub trait DiagnosticsExport {
    fn export(&self, destination: &Path, run_id: &str) -> PyResult<()>;
}

/// The default store of `runtime_diagnostics` (`STORE`), as the app's exporter uses it.
pub struct DefaultStore {
    pub build: Build,
}

impl DefaultStore {
    /// `here` is the folder holding the host sources (the bundle's Resources).
    pub fn new(here: PathBuf) -> DefaultStore {
        let context = std::env::var("EARENDEL_NUM_CTX").ok().and_then(|v| io::py_int(&v)).unwrap_or(262144);
        DefaultStore { build: Build { here, python_version: String::new(), context_tokens: Val::Int(context.into()) } }
    }
}

impl DiagnosticsExport for DefaultStore {
    fn export(&self, destination: &Path, run_id: &str) -> PyResult<()> {
        // STORE = Store(os.environ.get("EARENDEL_DIAGNOSTICS_DIR"))
        let directory = std::env::var_os("EARENDEL_DIAGNOSTICS_DIR").filter(|d| !d.is_empty()).map(PathBuf::from);
        let mut store = Store::new(directory, Val::Int(runtime_diagnostics::MAX_BYTES.into()), runtime_diagnostics::AGE);
        store.export(destination, &Val::Str(run_id.to_string()), &self.build, &NativeSeams).map(|_| ())
    }
}

/// `tempfile.TemporaryDirectory(dir=root)`: removed when dropped.
struct TempDir(PathBuf);

impl TempDir {
    fn new(root: &Path) -> PyResult<TempDir> {
        use std::os::unix::fs::DirBuilderExt;
        for _ in 0..100 {
            let name = format!("tmp{}", &io::uuid4_hex()[..8]);
            let path = root.join(name);
            match std::fs::DirBuilder::new().mode(0o700).create(&path) {
                Ok(()) => return Ok(TempDir(path)),
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(e) => return Err(PyExc::from_io(&e, Some(&path))),
            }
        }
        Err(PyExc::new("FileExistsError", "No usable temporary directory name found"))
    }
}

impl Drop for TempDir {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn csv_field(v: &Val) -> String {
    match v {
        Val::Null => String::new(),
        other => report::py_str(other),
    }
}

/// `export_run(run_id, destination, root=None, store=None)`.
pub fn export_run(run_id: &Val, destination: &Path, root: Option<&Path>, store: &dyn DiagnosticsExport) -> PyResult<()> {
    let id = match run_id {
        Val::Str(t) => t.clone(),
        _ => return Err(PyExc::new("TypeError", "expected string or bytes-like object")),
    };
    if !(id.chars().count() == 32 && id.chars().all(|c| matches!(c, 'a'..='f' | '0'..='9'))) {
        return Err(PyExc::new("ValueError", "run"));
    }
    let root = root.map(Path::to_path_buf).unwrap_or_else(report::directory);
    let source = root.join(&id).join("report.json");
    io::guard_path(&source)?;
    if std::fs::symlink_metadata(&source).map(|m| m.file_type().is_symlink()).unwrap_or(false) {
        return Err(PyExc::new("OSError", "unsafe report"));
    }
    let raw = io::loads_str(&io::read_text(&source)?)?;
    let mut report = clean_report(&raw)?;
    let mut cases = report::list_of(&item(&report, "cases")?);
    let seen: Vec<Val> = cases.iter().map(|r| item(r, "id")).collect::<PyResult<_>>()?;
    for case in iterate(&item(suite_for(&report)?, "cases")?)? {
        let id = item(&case, "id")?;
        if !seen.iter().any(|x| val::eq(x, &id)) {
            cases.push(row(&case, "unobservable", &s("not_completed_at_export"), Val::Null)?);
        }
    }
    report.set("cases", Val::List(cases.clone()));
    report.set("counts", counts(&cases)?);
    report.set("timing_groups", grouped_timings(&cases)?);
    let tmp = TempDir::new(&root)?;
    let diag = tmp.0.join("diagnostics.zip");
    store.export(&diag, &id)?;
    let incoming = std::fs::read(&diag).map_err(|e| PyExc::from_io(&e, Some(&diag)))?;
    let mut archive = ZipWriter::default();
    let stamp = || io::local_time(io::now());
    for (name, data) in read_archive(&incoming)? {
        archive.writestr(&format!("diagnostics/{name}"), &data, stamp());
    }
    archive.writestr("report.json", val::dumps_indent(&report, 2).as_bytes(), stamp());
    let fields = ["id", "case_id", "model", "repetition", "planned_idle_seconds", "outcome", "reason", "elapsed_ms", "timeout_seconds"];
    let dialect = pycompat::csv::Dialect::default();
    let mut rows = String::new();
    pycompat::csv::write_row(&mut rows, &fields, &dialect).map_err(|e| PyExc::new("Error", e.to_string()))?;
    for r in &cases {
        let line: Vec<String> = fields.iter().map(|k| val::get(r, k).map(|v| csv_field(&v))).collect::<PyResult<_>>()?;
        pycompat::csv::write_row(&mut rows, &line, &dialect).map_err(|e| PyExc::new("Error", e.to_string()))?;
    }
    archive.writestr("cases.csv", rows.as_bytes(), stamp());
    archive.writestr("LEGGIMI.txt", readable(&report)?.as_bytes(), stamp());
    report::atomic(destination, &archive.finish())?;
    drop(tmp);
    Ok(())
}

fn usage() -> &'static str {
    "usage: portable_verification.py [-h] --run-id RUN_ID --destination DESTINATION\n                                {export}\n"
}

/// argparse's long-option matching: exact, else a unique prefix.
fn option(arg: &str) -> Option<&'static str> {
    let name = arg.split('=').next().unwrap_or(arg);
    let all = ["--help", "--run-id", "--destination"];
    if let Some(exact) = all.iter().find(|o| **o == name) {
        return Some(exact);
    }
    if name.len() < 3 || !name.starts_with("--") {
        return None;
    }
    let matches: Vec<&&str> = all.iter().filter(|o| o.starts_with(name)).collect();
    (matches.len() == 1).then(|| *matches[0])
}

/// argparse's `_negative_number_matcher`: `^-\d+$|^-\d*\.\d+$`.
fn negative_number(arg: &str) -> bool {
    let Some(rest) = arg.strip_prefix('-') else { return false };
    let digits = |s: &str| !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit());
    digits(rest) || rest.split_once('.').is_some_and(|(a, b)| (a.is_empty() || digits(a)) && digits(b))
}

/// An argument argparse reads as an option string.
fn looks_like_option(arg: &str) -> bool {
    arg.starts_with('-') && arg != "-" && !negative_number(arg)
}

/// `main()`: 0 when exported, 1 when the export failed, 2 for a command line argparse refuses
/// (same messages on stderr; `-h` prints the help on stdout).
pub fn main(args: &[String], here: PathBuf) -> i32 {
    let mut command = None;
    let mut run_id = None;
    let mut destination = None;
    let mut extras: Vec<String> = Vec::new();
    let fail = |message: &str| {
        eprintln!("{}portable_verification.py: error: {message}", usage());
        2
    };
    let mut i = 0;
    let mut only_positionals = false;
    while i < args.len() {
        let arg = &args[i];
        i += 1;
        if !only_positionals && arg == "--" {
            only_positionals = true;
            continue;
        }
        if !only_positionals && looks_like_option(arg) {
            if arg == "-h" || option(arg) == Some("--help") {
                print!("{}\npositional arguments:\n  {{export}}\n\noptions:\n  -h, --help            show this help message and exit\n  --run-id RUN_ID\n  --destination DESTINATION\n", usage());
                return 0;
            }
            let Some(name) = option(arg).filter(|_| arg.starts_with("--")) else {
                extras.push(arg.clone());
                continue;
            };
            let value = match arg.split_once('=') {
                Some((_, v)) => v.to_string(),
                None => match args.get(i) {
                    Some(v) if !looks_like_option(v) && !(v == "--") => {
                        i += 1;
                        v.clone()
                    }
                    _ => return fail(&format!("argument {name}: expected one argument")),
                },
            };
            if name == "--run-id" {
                run_id = Some(value);
            } else {
                destination = Some(value);
            }
            continue;
        }
        if command.is_none() {
            if arg != "export" {
                return fail(&format!("argument command: invalid choice: '{arg}' (choose from export)"));
            }
            command = Some(arg.clone());
        } else {
            extras.push(arg.clone());
        }
    }
    let mut missing = Vec::new();
    if command.is_none() {
        missing.push("command");
    }
    if run_id.is_none() {
        missing.push("--run-id");
    }
    if destination.is_none() {
        missing.push("--destination");
    }
    if !missing.is_empty() {
        return fail(&format!("the following arguments are required: {}", missing.join(", ")));
    }
    if !extras.is_empty() {
        return fail(&format!("unrecognized arguments: {}", extras.join(" ")));
    }
    let store = DefaultStore::new(here);
    match export_run(&Val::Str(run_id.unwrap()), Path::new(&destination.unwrap()), None, &store) {
        Ok(()) => 0,
        // except (OSError, ValueError, KeyError): return 1 — and any other exception exits 1 too.
        Err(_) => 1,
    }
}

/// `json.loads` of a report file (for tooling).
pub fn load_report(path: &Path) -> PyResult<Val> {
    pyjson::loads_str(&io::read_text(path)?).map_err(|_| PyExc::new("JSONDecodeError", "report"))
}

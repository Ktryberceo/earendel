//! Port of `developer_acceptance`: acceptance by execution, before the static review (false
//! accepts, Medium baseline 2026-10-19).
//!
//! Four delivered programs passed the host checks and reviewer v2 and failed their hidden verifier.
//! None was ever run the way its user would run it: the only executed evidence was tests the model
//! wrote itself. This step runs the delivered program, independently of the model that wrote it.
//!
//! 1. spec (one structured call on the reviewer's model, reading only the request, never the code):
//!    is this a command-line program; how a person runs it; every example the request states with
//!    its exact output; and a small independent Python oracle written from the request alone, with
//!    cases that exercise the stated rules (boundaries, limits, empty and larger inputs).
//! 2. examples: the host runs the program on each stated example and compares stdout and exit code.
//!    A mismatch with the request's own example is always a failure.
//! 3. oracle: it runs jailed (no network, writes only in its own folder). It counts only if it
//!    reproduces every stated example exactly; otherwise it is discarded. The host then runs the
//!    program on the oracle's cases and reports disagreements. An oracle is a second reading, not
//!    proof: its disagreements block a finish at most once per source; if the source is unchanged
//!    on the next finish they go to the reviewer as information instead.
//!
//! Nothing here is task-specific; a request that is not a command-line program skips the step, and
//! a failed spec call never blocks a job.
//!
//! Programs run only through the injected [`Workspace`]: the project's for the delivered program,
//! a fresh one from [`WorkspaceFactory`] for the oracle (Python: `Workspace(root / 'oracle')`),
//! so the oracle is jailed by `Workspace.run_command` exactly as in Python.

use std::io;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

use earendel_core::developer_context::pyobj;
use earendel_core::py::truthy;
use earendel_core::rpc::PyObject;
use pycompat::re::I;
use pycompat::text;
use serde_json::{json, Map, Value};

use crate::developer_review_v2::{handle, pyv, Fut, PyFail};

pub const MAX_EXAMPLES: usize = 12;
pub const MAX_CASES: usize = 30;
pub const MAX_INPUT_CHARS: usize = 64 * 1024;
/// Bound on the oracle's report (D8): 30 cases of at most 40 arguments of 4,000 characters and
/// 64 KiB of input, plus their expected output, fit well within it.
pub const ORACLE_REPORT_BYTES: usize = 16 * 1024 * 1024;
pub const MAX_ORACLE_CHARS: usize = 24 * 1024;
pub const SPEC_LIMIT_S: i64 = 600;

pub const SPEC_INSTRUCTION: &str = include_str!("../texts/acceptance_spec_instruction.txt");
/// Trusted runner executed in the oracle's jail: it imports the untrusted oracle module and
/// records its answers as data. A crash of the oracle is recorded, never trusted.
/// run_command starts python with -I, so the oracle is loaded by path, not from sys.path.
pub const RUNNER: &str = include_str!("../texts/acceptance_runner.py.txt");

pub fn spec_schema() -> &'static Value {
    static CELL: OnceLock<Value> = OnceLock::new();
    CELL.get_or_init(|| serde_json::from_str(include_str!("../texts/acceptance_spec_schema.json")).expect("embedded schema"))
}

/// `Workspace.run_command`'s keyword arguments as the callers here pass them.
#[derive(Debug, Clone, Default)]
pub struct RunOptions {
    /// `cancel_event=` (passed by run_program, also when None).
    pub cancel_event: Option<Value>,
    pub timeout: Value,
    /// `stdin=` bytes (run_program).
    pub stdin: Option<Vec<u8>>,
}

/// The workspace methods acceptance uses.
pub trait Workspace {
    fn write_file<'a>(&'a self, path: &'a str, text: Value) -> Fut<'a, Result<Value, PyFail>>;
    fn run_command<'a>(&'a self, argv: Vec<Value>, options: RunOptions) -> Fut<'a, Result<Value, PyFail>>;
    /// `getattr(workspace, 'root', None)` is truthy.
    fn has_root(&self) -> Result<bool, PyFail> {
        Ok(false)
    }
    /// `hasattr(workspace, name)` (`write_output`, `remove_output`).
    fn has(&self, _name: &str) -> Result<bool, PyFail> {
        Ok(false)
    }
    /// `workspace.write_output(path, payload)`: host-written data under build/.
    fn write_output(&self, _path: &str, _payload: &[u8]) -> Result<(), PyFail> {
        Err(PyFail::raise("AttributeError", "'Workspace' object has no attribute 'write_output'"))
    }
    /// `workspace.remove_output(path)`.
    fn remove_output(&self, _path: &str) -> Result<(), PyFail> {
        Err(PyFail::raise("AttributeError", "'Workspace' object has no attribute 'remove_output'"))
    }
}

/// `Workspace(root)`.
pub trait WorkspaceFactory {
    fn open<'a>(&'a self, root: &'a Path) -> Fut<'a, Result<Box<dyn Workspace + 'a>, PyFail>>;
}

/// Lines without trailing whitespace, no trailing blank lines (what a person would compare).
pub fn normalize(value: &Value) -> String {
    let text = pyv::fstr(value).replace("\r\n", "\n");
    let lines: Vec<&str> = text.split('\n').map(text::rstrip).collect();
    lines.join("\n").trim_end_matches('\n').to_string()
}

pub const INTERPRETERS: [&str; 3] = ["python3", "python", "node"];

/// The person's command line in the workspace: {program} is the built executable, and so is a lone
/// usage name such as "app" or "wordfreq" (2026-10-25: the spec copied it from the request's usage line).
pub fn program_argv(spec: &Value, args: &Value) -> Result<Vec<Value>, PyFail> {
    let mut command: Vec<Value> = pyv::iter(pyv::idx(spec, "command")?)?;
    let mut args: Vec<Value> = pyv::iter(args)?;
    // Words of the examples: the spec model also writes example values into the command (S2 parity, both
    // hosts: `build/app regione regione importo`, `build/app 3 3 --trace`), so they are never fixed words.
    let mut example_words: Vec<String> = Vec::new();
    let examples = pyv::get_or_null(spec, "examples")?;
    if truthy(examples) {
        for example in pyv::iter(examples)? {
            let words = pyv::get_or_null(&example, "args")?;
            if truthy(words) {
                example_words.extend(pyv::iter(words)?.iter().map(pyv::fstr));
            }
        }
    }
    // Anything but an interpreter is the compiled program: "app", "./app", or the brief's "cargo run --"
    // (there is no Cargo here; Claude inside Earendel, runs 1 and 1b). Only the program name and a
    // build tool's own words go: a fixed flag or subcommand after them stays (Rust session, 4cfa1a86),
    // unless it is a source file or a word of an example.
    if !command.is_empty() && !INTERPRETERS.iter().any(|name| command[0] == *name) {
        let mut fixed = vec![json!("{program}")];
        for word in program_words(&command)? {
            // `word not in example_words`: a set lookup, so a list or dict word is unhashable.
            if matches!(word, Value::Array(_)) || (word.is_object() && pyobj::kind(&word).is_none()) {
                return Err(PyFail::raise("TypeError", format!("unhashable type: '{}'", pyv::type_name(&word))));
            }
            if word.as_str().is_some_and(|w| example_words.iter().any(|e| e == w)) {
                continue;
            }
            let lower = text::lower(pyv::str_method(&word, "lower")?);
            if !SOURCE_SUFFIXES.iter().any(|suffix| lower.ends_with(suffix)) {
                fixed.push(word);
            }
        }
        command = fixed;
    } else if command.len() > 1 && !args.is_empty() && path_name(&args[0])? == path_name(&command[command.len() - 1])? {
        args.remove(0); // `python3 kmeans.py` plus an example that starts with kmeans.py itself
    }
    let mut command: Vec<Value> = command.into_iter().map(|part| if part == "{program}" { json!("build/app") } else { part }).collect();
    command.extend(args);
    Ok(command)
}

/// `Path(value).name`: the last component, empty and '.' parts dropped; Python's TypeError for a non-str.
fn path_name(value: &Value) -> Result<String, PyFail> {
    let path = value.as_str().ok_or_else(|| {
        PyFail::raise(
            "TypeError",
            format!("argument should be a str or an os.PathLike object where __fspath__ returns a str, not '{}'", pyv::type_name(value)),
        )
    })?;
    Ok(path.split('/').rfind(|part| !part.is_empty() && *part != ".").unwrap_or("").to_string())
}

/// The words of a usage line after the program itself: `cargo run [flags] [--] X`, `npm run NAME -- X`,
/// `npm start -- X` and `go run PKG X` keep X; any other first word is the program's name.
fn program_words(command: &[Value]) -> Result<Vec<Value>, PyFail> {
    let head = &command[0];
    let rest: Vec<Value> = command[1..].to_vec();
    let tool = ["cargo", "npm", "yarn", "pnpm", "go"].iter().any(|name| head == *name);
    if tool && rest.first().is_some_and(|w| w == "run" || w == "start") {
        if let Some(at) = rest.iter().position(|w| w == "--") {
            return Ok(rest[at + 1..].to_vec());
        }
        if head == "cargo" {
            let mut kept = Vec::new();
            for word in &rest[1..] {
                if !pyv::str_method(word, "startswith")?.starts_with('-') {
                    kept.push(word.clone());
                }
            }
            return Ok(kept);
        }
        if head == "go" {
            return Ok(rest.iter().skip(2).cloned().collect()); // go run <package> words...
        }
        return Ok(Vec::new()); // npm/yarn/pnpm run NAME: the script name is not an argument
    }
    Ok(rest)
}

/// An example whose command names a data file the project does not have ("kmeans.py input.csv 2") means that
/// file holds the example's data: the host writes it under build/ and passes that path. The data stays on
/// standard input too, for programs that read it there. 2026-10-25: without the file, 14 finishes of a
/// correct k-means program were refused ("file not found", exit 2) and the job ran out of turns.
pub const INPUT_DIR: &str = "build/acceptance-in";

pub const SOURCE_SUFFIXES: [&str; 6] = [".py", ".js", ".mjs", ".cjs", ".ts", ".rs"];

/// Data files the example names. One the actor made for its own tests (a points.csv with other data)
/// must not stand in for the example's data; source files are never data.
pub fn input_file_args(args: &[String]) -> Vec<String> {
    args.iter()
        .filter(|arg| {
            !arg.starts_with('-')
                && pycompat::pyre!(r"[\w.-]+\.[A-Za-z0-9]{1,5}").is_fullmatch(arg)
                && !SOURCE_SUFFIXES.iter().any(|suffix| text::lower(arg).ends_with(suffix))
        })
        .cloned()
        .collect()
}

/// `tempfile.mkdtemp(prefix=prefix)`: a new 0700 directory in the default temporary directory.
fn mkdtemp(prefix: &str) -> io::Result<PathBuf> {
    use std::os::unix::fs::DirBuilderExt;
    let base = ["TMPDIR", "TEMP", "TMP"]
        .iter()
        .filter_map(std::env::var_os)
        .map(PathBuf::from)
        .find(|p| p.is_dir())
        .unwrap_or_else(|| PathBuf::from("/tmp"));
    let base = std::path::absolute(&base)?;
    const LETTERS: &[u8] = b"abcdefghijklmnopqrstuvwxyz0123456789_";
    for _ in 0..10_000 {
        let mut random = [0u8; 8];
        io::Read::read_exact(&mut std::fs::File::open("/dev/urandom")?, &mut random)?;
        let name: String = random.iter().map(|b| LETTERS[*b as usize % LETTERS.len()] as char).collect();
        let path = base.join(format!("{prefix}{name}"));
        match std::fs::DirBuilder::new().mode(0o700).create(&path) {
            Ok(()) => return Ok(path),
            Err(error) if error.kind() == io::ErrorKind::AlreadyExists => continue,
            Err(error) => return Err(error),
        }
    }
    Err(io::Error::new(io::ErrorKind::AlreadyExists, "No usable temporary directory name found"))
}

fn os_error(error: io::Error) -> PyFail {
    PyFail::raise("OSError", error.to_string())
}

/// What `try: ... except (OSError, ValueError): return None` lets through.
fn caught(error: &PyFail) -> bool {
    error.is("OSError") || error.is("ValueError")
}

async fn oracle_attempt(spec: &Value, timeout: &Value, factory: &dyn WorkspaceFactory, root: &Path) -> Result<Value, PyFail> {
    let folder = root.join("oracle");
    let workspace = factory.open(&folder).await?;
    workspace.write_file("oracle.py", pyv::idx(spec, "oracle")?.clone()).await?;
    workspace.write_file("runner.py", json!(RUNNER)).await?;
    let mut pending = Vec::new();
    for e in pyv::iter(pyv::idx(spec, "examples")?)? {
        pending.push(json!({"args": pyv::idx(&e, "args")?, "stdin": pyv::idx(&e, "stdin")?}));
    }
    workspace.write_file("examples.json", json!(pycompat::json::dumps(&Value::Array(pending)))).await?;
    let options = RunOptions { cancel_event: None, timeout: timeout.clone(), stdin: None };
    let result = workspace.run_command(vec![json!("python3"), json!("runner.py")], options).await?;
    // `workspace.root` is Path(root).absolute().resolve().
    if !truthy(pyv::get_or_null(&result, "ok")?) {
        return Ok(Value::Null);
    }
    // Stricter than Python (STATE.md D8): the oracle is model-written code in the same sandbox as
    // the runner, so `build/` and the report are untrusted. Python follows a symlinked `build/`
    // and reads a hard-linked report; this walks every component without following links and
    // needs a regular file with one link, at most ORACLE_REPORT_BYTES.
    let Some(bytes) = read_report(&folder) else {
        return Ok(Value::Null);
    };
    let text = String::from_utf8(bytes).map_err(|_| PyFail::raise("UnicodeDecodeError", "invalid utf-8"))?;
    // read_text() translates newlines.
    let text = text.replace("\r\n", "\n").replace('\r', "\n");
    let value = pyobj::loads(&json!(text), &pyobj::Loads::default())?;
    Ok(if truthy(pyv::get_or_null(&value, "error")?) { Value::Null } else { value })
}

/// The oracle's `build/oracle.json` under `folder`, read without following any link (D8).
pub fn read_report(folder: &std::path::Path) -> Option<Vec<u8>> {
    let root = earendel_sandbox::fsops::Root::from_resolved(std::fs::canonicalize(folder).ok()?);
    root.bytes("build/oracle.json", true, ORACLE_REPORT_BYTES).ok()
}

/// (example answers, cases) from the oracle, run in its own sandbox folder; None if it fails.
pub async fn run_oracle(spec: &Value, timeout: &Value, factory: &dyn WorkspaceFactory) -> Result<Value, PyFail> {
    let root = mkdtemp("earendel-oracle-").map_err(os_error)?;
    let result = oracle_attempt(spec, timeout, factory, &root).await;
    let _ = std::fs::remove_dir_all(&root);
    match result {
        Ok(value) => Ok(value),
        Err(error) if caught(&error) => Ok(Value::Null),
        Err(error) => Err(error),
    }
}

pub async fn run_program(workspace: &dyn Workspace, spec: &Value, args: &Value, stdin: &Value, cancel_event: &Value, timeout: &Value) -> Result<Value, PyFail> {
    let mut args: Vec<String> = pyv::iter(args)?.iter().map(pyv::fstr).collect();
    let names = if truthy(stdin) && workspace.has_root()? { input_file_args(&args) } else { Vec::new() };
    let written = !names.is_empty() && workspace.has("write_output")?;
    if written {
        workspace.write_output(&format!("{INPUT_DIR}/{}", names[0]), pyv::fstr(stdin).as_bytes())?;
        args = args.into_iter().map(|arg| if arg == names[0] { format!("{INPUT_DIR}/{arg}") } else { arg }).collect();
    }
    let options = RunOptions {
        cancel_event: Some(cancel_event.clone()),
        timeout: timeout.clone(),
        stdin: Some(pyv::fstr(stdin).into_bytes()),
    };
    let args = Value::Array(args.into_iter().map(Value::String).collect());
    let argv = program_argv(spec, &args)?;
    let result = workspace.run_command(argv.clone(), options).await;
    // finally: remove the example's data again.
    if !names.is_empty() && workspace.has("remove_output")? {
        workspace.remove_output(INPUT_DIR)?;
    }
    let result = result?;
    match result {
        Value::Object(mut m) if pyobj::kind(&Value::Object(m.clone())).is_none() => {
            m.insert("argv".into(), Value::Array(argv));
            Ok(Value::Object(m))
        }
        other => Err(PyFail::raise("TypeError", format!("'{}' object is not a mapping", pyv::type_name(&other)))),
    }
}

/// What the host really ran and what the program said on stderr (session C, Medium ml-kmeans 2026-10-26:
/// "printed '' with exit code 2" alone led to path-guessing code; the cause was on stderr).
fn evidence(result: &Value) -> Result<String, PyFail> {
    let mut shown = String::new();
    if truthy(pyv::get_or_null(result, "argv")?) {
        let mut parts = Vec::new();
        for (i, a) in pyv::iter(pyv::idx(result, "argv")?)?.iter().enumerate() {
            parts.push(
                a.as_str()
                    .ok_or_else(|| PyFail::raise("TypeError", format!("sequence item {i}: expected str instance, {} found", pyv::type_name(a))))?
                    .to_string(),
            );
        }
        shown = format!("; the host ran `{}`", parts.join(" "));
    }
    let stderr = normalize(&pyv::get(result, "stderr")?.cloned().unwrap_or_else(|| json!("")));
    if !stderr.is_empty() {
        shown += &format!("; stderr ends: {}", pyv::repr_str(text::tail(&stderr, 400)));
    }
    if truthy(pyv::get_or_null(result, "timed_out")?) {
        shown += "; it timed out";
    }
    Ok(shown)
}

fn shown(args: &Value, stdin: &Value) -> Result<String, PyFail> {
    let line = if truthy(args) {
        let mut parts = Vec::new();
        for (i, a) in pyv::iter(args)?.iter().enumerate() {
            parts.push(
                a.as_str()
                    .ok_or_else(|| PyFail::raise("TypeError", format!("sequence item {i}: expected str instance, {} found", pyv::type_name(a))))?
                    .to_string(),
            );
        }
        parts.join(" ")
    } else {
        "(no arguments)".to_string()
    };
    let data = match stdin.as_str() {
        Some(s) if text::len(s) <= 120 => s.to_string(),
        Some(s) => text::head(s, 117).to_string() + "...",
        None => return Err(PyFail::raise("TypeError", format!("object of type '{}' has no len()", pyv::type_name(stdin)))),
    };
    let input = if truthy(stdin) { format!(" with input {}", pyv::repr_str(&data)) } else { String::new() };
    Ok(format!("`{line}`{input}"))
}

fn cut(value: &Value, limit: usize) -> String {
    let text = normalize(value);
    let n = text::len(&text);
    if n <= limit {
        text
    } else {
        format!("{}... ({n} characters)", text::head(&text, limit))
    }
}

fn stdout_of(result: &Value) -> Result<Value, PyFail> {
    Ok(pyv::get(result, "stdout")?.cloned().unwrap_or_else(|| json!("")))
}

/// Use document comparison only for an explicit JSON output stream. Ambiguous
/// output and requests that specify the representation keep their text checks.
fn json_stdout_requested(request: &str) -> bool {
    let intent = earendel_core::developer_intent::normalize_developer_intent(&json!(request));
    let stream = pycompat::pyre!(concat!(
        r"\b(?:print\w*|writ\w*|emit\w*|output|scriv\w*|stamp\w*|emett\w*)\s+(?:(?:one|a|an|the|single|only|result|as|un|il|solo|unico|risultato|come|documento|oggetto|array)\s+){0,8}json(?:\s+(?:document|object|array|value))?\s+(?:su|sullo|to|on)\s+(?:stdout|standard output)\b|",
        r"\b(?:stdout|standard output)\s+(?:must (?:be|contain)|deve (?:essere|contenere))\s+(?:(?:one|a|an|single|only|un|solo|unico|documento|oggetto)\s+){0,4}json\b"), I);
    let representation = pycompat::pyre!(concat!(
        r"\b(?:literal\w*|letteral\w*|exact\w*|esatt\w*|verbatim|bytes?|indent\w*|spaces?|spazi\w*|tabs?|tabul\w*|",
        r"whitespace|newlines?|a capo|una (?:sola )?riga|single[- ]line|one line|line breaks?|multi[- ]line|compact\w*|compatt\w*|pretty|canonical\w*|canonic\w*|",
        r"formatting|formattazion\w*|escaping|escape|separators?|separator[ei]|serialization|serializzazion\w*|",
        r"field order|ordine dei campi)\b|",
        r"\b(?:keys?|chiavi|properties|proprietà|campi)\b[^.!?;]{0,40}\b(?:order\w*|ordin\w*|sort\w*|first|last|prima|dopo)\b|",
        r"\b(?:order\w*|ordin\w*|sort\w*|first|last|prima|dopo)\b[^.!?;]{0,40}\b(?:keys?|chiavi|properties|proprietà|campi)\b"), I);
    let negated = pycompat::pyre!(r"\b(?:not|never|non|mai)\s+(?:print\w*|writ\w*|emit\w*|output|scriv\w*|stamp\w*|emett\w*)\b", I);
    stream.is_search(&intent) && !representation.is_search(&intent) && !negated.is_search(&intent)
}

// An exact decimal coefficient and scale compare JSON numbers without rounding
// large integers or constructing enormous powers of ten for exponent notation.
fn decimal_parts(n: &serde_json::Number) -> Option<(bool, String, i128)> {
    let raw = n.as_str();
    let (mantissa, exponent) = match raw.split_once(['e', 'E']) {
        Some((m, e)) => (m, e.parse::<i128>().ok()?),
        None => (raw, 0),
    };
    let signed = mantissa.starts_with('-');
    let magnitude = mantissa.trim_start_matches('-');
    let (integer, fraction) = magnitude.split_once('.').unwrap_or((magnitude, ""));
    let digits = format!("{integer}{fraction}");
    let significant = digits.trim_start_matches('0');
    if significant.is_empty() { return Some((false, String::new(), 0)); }
    let coefficient = significant.trim_end_matches('0');
    let scale = exponent.checked_sub(fraction.len() as i128)?.checked_add((significant.len() - coefficient.len()) as i128)?;
    Some((signed, coefficient.to_string(), scale))
}

fn same_json(left: &Value, right: &Value) -> bool {
    if left == right { return true; }
    match (left, right) {
        (Value::Number(a), Value::Number(b)) => decimal_parts(a).zip(decimal_parts(b)).is_some_and(|(x, y)| x == y),
        (Value::Array(a), Value::Array(b)) => a.len() == b.len() && a.iter().zip(b).all(|(x, y)| same_json(x, y)),
        (Value::Object(a), Value::Object(b)) => a.len() == b.len() && a.iter().all(|(k, v)| b.get(k).is_some_and(|other| same_json(v, other))),
        _ => false,
    }
}

fn same_stdout(actual: &Value, expected: &Value, json_document: bool) -> bool {
    if !json_document { return normalize(actual) == normalize(expected); }
    // serde_json retains arbitrary-precision number literals. Independently reject
    // duplicate members, which a normal JSON map would silently overwrite.
    let parse = |value: &Value| {
        let precise = serde_json::from_str::<Value>(value.as_str()?).ok()?;
        let strict = pyobj::loads(value, &pyobj::Loads { strict_error: Some("ambiguous_json_output") }).ok()?;
        Some((precise, strict))
    };
    parse(actual).zip(parse(expected)).is_some_and(|((left, strict_left), (right, strict_right))|
        same_json(&left, &right) && same_json(&strict_left, &strict_right))
}

fn differs(result: &Value, expected: &Value, json_document: bool) -> Result<bool, PyFail> {
    Ok(!same_stdout(&stdout_of(result)?, pyv::idx(expected, "stdout")?, json_document)
        || !pyv::eq(pyv::get_or_null(result, "exit_code")?, pyv::idx(expected, "exit_code")?))
}

/// Run the program on the request's examples and on the oracle's cases.
///
/// Returns {'examples': [failures], 'disagreements': [...], 'oracle': 'used'|'unvalidated'|'rejected'|'absent',
/// 'ran': n}, plus 'unvalidated': [...] when no stated example validated the oracle, and 'oracle_reason' when it was rejected. Each failure states the command, what the program printed and what was expected.
pub async fn check(workspace: &dyn Workspace, spec: &Value, cancel_event: &Value, factory: &dyn WorkspaceFactory) -> Result<Value, PyFail> {
    check_for_request(workspace, spec, cancel_event, factory, "").await
}

pub(crate) async fn check_for_request(workspace: &dyn Workspace, spec: &Value, cancel_event: &Value, factory: &dyn WorkspaceFactory, request: &str) -> Result<Value, PyFail> {
    let json_document = json_stdout_requested(request);
    let mut examples_failed: Vec<Value> = Vec::new();
    let mut ran = 0usize;
    // report.setdefault('unvalidated', []): examples the host could not run, then (with no stated
    // example) the unvalidated oracle's disagreements.
    let mut unvalidated: Option<Vec<Value>> = None;
    let report = |examples: &[Value], disagreements: &[Value], oracle: &str, ran: usize, unvalidated: Option<&[Value]>| {
        let mut out = Map::new();
        out.insert("examples".into(), Value::Array(examples.to_vec()));
        out.insert("disagreements".into(), Value::Array(disagreements.to_vec()));
        out.insert("oracle".into(), json!(oracle));
        out.insert("ran".into(), json!(ran));
        if let Some(found) = unvalidated {
            out.insert("unvalidated".into(), Value::Array(found.to_vec()));
        }
        Value::Object(out)
    };
    let examples = pyv::iter(pyv::idx(spec, "examples")?)?;
    for example in &examples {
        let args = pyv::idx(example, "args")?;
        let stdin = pyv::idx(example, "stdin")?;
        // An example the host cannot run as written (a placeholder such as <cartella>, a command it does not
        // allow) says nothing about the program: information, never a block (2026-10-25 bench: 42 refusals).
        if pyv::iter(args)?.iter().any(|arg| pycompat::pyre!(r"<[^<>]+>").is_fullmatch(&pyv::fstr(arg))) {
            let line = format!("{} is not literal", shown(args, stdin)?);
            unvalidated.get_or_insert_with(Vec::new).push(json!(line));
            continue;
        }
        let result = run_program(workspace, spec, args, stdin, cancel_event, &json!(30)).await?;
        ran += 1;
        if truthy(pyv::get_or_null(&result, "reason")?) && pyv::get_or_null(&result, "exit_code")?.is_null() {
            let line = format!("{} could not run: {}", shown(args, stdin)?, pyv::fstr(pyv::idx(&result, "reason")?));
            unvalidated.get_or_insert_with(Vec::new).push(json!(line));
            continue;
        }
        if differs(&result, example, json_document)? {
            examples_failed.push(json!(format!(
                "the request's example {} printed {} with exit code {}; the request says {} with exit code {}",
                shown(args, stdin)?,
                pyv::repr_str(&cut(&stdout_of(&result)?, 200)),
                pyv::fstr(pyv::get_or_null(&result, "exit_code")?),
                pyv::repr_str(&cut(pyv::idx(example, "stdout")?, 200)),
                pyv::fstr(pyv::idx(example, "exit_code")?)
            ) + &evidence(&result)?));
        }
    }
    if text::strip(pyv::str_method(pyv::idx(spec, "oracle")?, "strip")?).is_empty() {
        return Ok(report(&examples_failed, &[], "absent", ran, unvalidated.as_deref()));
    }
    let answers = run_oracle(spec, &json!(60), factory).await?;
    if answers.is_null() {
        return Ok(report(&examples_failed, &[], "failed", ran, unvalidated.as_deref()));
    }
    // The oracle earns trust only by reproducing every example the request states.
    let given = pyv::iter(pyv::idx(&answers, "examples")?)?;
    // Stricter than Python (D10, security review L4): `zip()` stops at the shorter list, so an
    // oracle that answers fewer examples (none at all) counted as validated and its cases could
    // block a correct program. One answer per stated example, or the oracle is rejected.
    let rejected = |reason: String| {
        let mut out = report(&examples_failed, &[], "rejected", ran, unvalidated.as_deref());
        out.as_object_mut().expect("report is a dict").insert("oracle_reason".into(), json!(reason));
        out
    };
    if given.len() != examples.len() {
        return Ok(rejected(format!("it answered {} of the {} examples", given.len(), examples.len())));
    }
    for (example, answer) in examples.iter().zip(given.iter()) {
        let error = pyv::get_or_null(answer, "error")?;
        if truthy(error)
            || !same_stdout(pyv::idx(answer, "stdout")?, pyv::idx(example, "stdout")?, json_document)
            || !pyv::eq(pyv::idx(answer, "exit_code")?, pyv::idx(example, "exit_code")?)
        {
            // Recorded so a rejection can be judged later (S2 analysis: 9 rejections, no reason kept).
            let stdout = pyv::get(answer, "stdout")?.cloned().unwrap_or_else(|| json!(""));
            let mut reason = format!(
                "on {} it answered {} exit {}",
                shown(pyv::idx(example, "args")?, pyv::idx(example, "stdin")?)?,
                pyv::repr_str(&cut(&stdout, 200)),
                pyv::fstr(pyv::get_or_null(answer, "exit_code")?)
            );
            if truthy(error) {
                reason += &format!(" ({})", text::head(&pyv::fstr(error), 120));
            }
            return Ok(rejected(reason));
        }
    }
    // With no stated example nothing has validated it (M1.11: all 10 recorded chat specs had none, and
    // their oracles blocked 8 times out of 8 on correct readings of a file the oracle could not
    // describe). Its disagreements are then information, never a block.
    let validated = !examples.is_empty();
    let mut found: Vec<Value> = Vec::new();
    // Stricter than Python (D8): the runner caps cases at MAX_CASES and the spec bounds arguments,
    // but both run inside the oracle's sandbox; the host enforces them itself before running the
    // person's program on each case.
    for case in pyv::iter(pyv::idx(&answers, "cases")?)?.into_iter().take(MAX_CASES) {
        if truthy(pyv::get_or_null(&case, "error")?) || pyv::len(pyv::idx(&case, "stdin")?)? > MAX_INPUT_CHARS {
            continue;
        }
        // Fail closed: only a list of at most 40 strings of at most 4,000 characters runs.
        let bounded = case.get("args").and_then(Value::as_array).is_some_and(|items| {
            items.len() <= 40 && items.iter().all(|a| a.as_str().is_some_and(|t| t.chars().count() <= 4000))
        });
        if !bounded {
            continue;
        }
        let args = pyv::idx(&case, "args")?;
        let stdin = pyv::idx(&case, "stdin")?;
        let result = run_program(workspace, spec, args, stdin, cancel_event, &json!(30)).await?;
        if pyv::get_or_null(&result, "exit_code")?.is_null() && !truthy(pyv::get_or_null(&result, "timed_out")?) {
            continue; // the host could not run it: says nothing about the program (runs 1 and 1b)
        }
        ran += 1;
        if differs(&result, &case, json_document)? {
            found.push(json!(format!(
                "{} printed {} with exit code {}; an independent reading of the request expects {} with exit code {}",
                shown(args, stdin)?,
                pyv::repr_str(&cut(&stdout_of(&result)?, 200)),
                pyv::fstr(pyv::get_or_null(&result, "exit_code")?),
                pyv::repr_str(&cut(pyv::idx(&case, "stdout")?, 200)),
                pyv::fstr(pyv::idx(&case, "exit_code")?)
            ) + &evidence(&result)?));
            if found.len() >= 3 {
                break;
            }
        }
    }
    Ok(if validated {
        report(&examples_failed, &found, "used", ran, unvalidated.as_deref())
    } else {
        // No stated example, so nothing went into 'unvalidated' before: the disagreements are the list.
        report(&examples_failed, &[], "unvalidated", ran, Some(&found))
    })
}

pub fn validate_spec(value: &Value) -> Result<Value, PyFail> {
    if !truthy(pyv::get_or_null(value, "applicable")?) {
        return Ok(Value::Null);
    }
    let command = pyv::get_or_null(value, "command")?;
    let command = if truthy(command) { pyv::iter(command)? } else { Vec::new() };
    if command.is_empty() || !command.iter().all(|part| part.is_string() && truthy(part)) {
        return Ok(Value::Null);
    }
    Ok(value.clone())
}

/// Text as compared for "the request states it": typographic quotes as plain ones, spaces collapsed.
pub(crate) fn squashed(value: &str) -> String {
    let plain: String = value
        .chars()
        .map(|c| match c {
            '“' | '”' | '„' | '«' | '»' => '"',
            '‘' | '’' => '\'',
            other => other,
        })
        .collect();
    plain.split_whitespace().collect::<Vec<_>>().join(" ")
}

/// The spec's examples whose expected output the request itself states, and the dropped ones.
///
/// The spec model reads only the request, yet it filled in outputs the request never gave (live
/// test on final5, 2026-10-30: «Mancano 0 giorni alla data specificata.» for `scadenza.py
/// 2026-12-25`, and on the correction the same example with an empty output). Compared literally,
/// such a guess blocks a correct program and ends in "con riserve". An example counts only when
/// every line of its output is written in the request; an empty output never counts. The oracle,
/// which checks the rules rather than a literal text, is then unvalidated: information, not a block.
pub fn stated_examples(spec: &Value, request: &Value) -> (Value, Vec<Value>) {
    let Some(examples) = spec.get("examples").and_then(Value::as_array) else { return (spec.clone(), Vec::new()) };
    let said = squashed(request.as_str().unwrap_or(""));
    let (mut kept, mut dropped) = (Vec::new(), Vec::new());
    for example in examples {
        let expected = normalize(example.get("stdout").unwrap_or(&json!("")));
        let lines: Vec<String> = expected.split('\n').map(squashed).filter(|l| !l.is_empty()).collect();
        if !lines.is_empty() && lines.iter().all(|l| said.contains(l.as_str())) {
            kept.push(example.clone());
        } else {
            dropped.push(example.clone());
        }
    }
    let mut out = spec.clone();
    out["examples"] = Value::Array(kept);
    (out, dropped)
}

/// A value as `repr` wrote it ('…' or "…"), back to its text.
fn unquoted(value: &str) -> String {
    let inner = value.strip_prefix('\'').and_then(|v| v.strip_suffix('\''))
        .or_else(|| value.strip_prefix('"').and_then(|v| v.strip_suffix('"')))
        .unwrap_or(value);
    inner.replace("\\n", " ").replace("\\'", "'").replace("\\\\", "\\")
}

/// One failure line of [`check`] as the person reads it: plain Italian, no host wording. `None`
/// for a line in another form.
pub fn person_text(line: &str) -> Option<String> {
    let (stated, line) = match line.strip_prefix("the request's example ") {
        Some(rest) => (true, rest),
        None => (false, line),
    };
    let (shown, rest) = line.split_once(" printed ")?;
    let (got, rest) = rest.split_once(" with exit code ")?;
    let (code, rest) = rest.split_once("; ")?;
    let rest = if stated { rest.strip_prefix("the request says ")? } else { rest.strip_prefix("an independent reading of the request expects ")? };
    let (want, rest) = rest.split_once(" with exit code ")?;
    let want_code = rest.split(';').next().unwrap_or("").trim();
    let (args, input) = match shown.split_once(" with input ") {
        Some((args, input)) => (args, Some(unquoted(input))),
        None => (shown, None),
    };
    let args = if args == "`(no arguments)`" { "senza argomenti".to_string() } else { format!("con {args}") };
    let input = input.map(|t| format!(" e il testo «{t}» in ingresso")).unwrap_or_default();
    let (got, want) = (unquoted(got), unquoted(want));
    let did = if got.is_empty() && code != "0" {
        format!("il programma termina con un errore (codice {code})")
    } else if got.is_empty() {
        "il programma non scrive nulla".to_string()
    } else if got == want && code != want_code {
        format!("il programma termina con il codice {code} invece di {want_code}")
    } else {
        format!("il programma scrive «{got}»")
    };
    let wanted = if want.is_empty() { "che non scriva nulla".to_string() } else { format!("«{want}»") };
    let whose = if stated { "la richiesta indica" } else { "una seconda lettura della richiesta si aspetta" };
    Some(format!("{args}{input} {did}, mentre {whose} {wanted}"))
}

/// The reservation the delivery carries when acceptance failures were overridden.
pub fn acceptance_concern(failures: &[Value]) -> String {
    let mut parts: Vec<String> = Vec::new();
    for failure in failures {
        let part = person_text(failure.as_str().unwrap_or("")).unwrap_or_else(|| "un’altra prova non ha dato il risultato atteso".to_string());
        if !parts.contains(&part) {
            parts.push(part);
        }
    }
    let head = if failures.len() == 1 { "una prova eseguita sul programma non è passata" } else { "alcune prove eseguite sul programma non sono passate" };
    text::head(&format!("{head}: {}", parts.join("; ")), 900).to_string()
}

pub fn spec_messages(request: &Value, runtime: &Value) -> Value {
    json!([
        {"role": "system", "content": SPEC_INSTRUCTION},
        {"role": "user", "content": format!("<request>\n{}\n</request>\n<runtime>{}</runtime>", pyv::fstr(request), pyv::fstr(runtime))},
    ])
}

pub fn source_fingerprint(source: &Value) -> Result<String, PyFail> {
    let files = source.as_object().ok_or_else(|| {
        PyFail::raise("AttributeError", format!("'{}' object has no attribute 'items'", pyv::type_name(source)))
    })?;
    let mut rows: Vec<(&String, &Value)> = files.iter().collect();
    rows.sort_by(|a, b| a.0.cmp(b.0));
    let mut data = Vec::new();
    for (path, text) in rows {
        data.extend_from_slice(path.as_bytes());
        data.push(0);
        data.extend_from_slice(pyv::str_method(text, "encode")?.as_bytes());
        data.push(0);
    }
    Ok(text::sha256_hex(&data))
}

// ---------------------------------------------------------------------------------------------
// Bridge: the workspace and the Workspace class are Python objects passed as handles

pub struct PyWorkspace(pub PyObject);

fn bytes_value(data: &[u8]) -> Value {
    json!({pyobj::PY: "bytes", "hex": data.iter().map(|b| format!("{b:02x}")).collect::<String>()})
}

impl Workspace for PyWorkspace {
    fn write_file<'a>(&'a self, path: &'a str, text: Value) -> Fut<'a, Result<Value, PyFail>> {
        Box::pin(async move { Ok(self.0.call("write_file", vec![json!(path), text], Map::new())?) })
    }

    fn run_command<'a>(&'a self, argv: Vec<Value>, options: RunOptions) -> Fut<'a, Result<Value, PyFail>> {
        Box::pin(async move {
            let mut kwargs = Map::new();
            if let Some(cancel) = options.cancel_event {
                kwargs.insert("cancel_event".into(), cancel);
            }
            kwargs.insert("timeout".into(), options.timeout);
            if let Some(stdin) = options.stdin {
                kwargs.insert("stdin".into(), bytes_value(&stdin));
            }
            Ok(self.0.call("run_command", vec![Value::Array(argv)], kwargs)?)
        })
    }

    fn has_root(&self) -> Result<bool, PyFail> {
        Ok(self.0.hasattr("root")? && truthy(&self.0.getattr("root")?))
    }

    fn has(&self, name: &str) -> Result<bool, PyFail> {
        Ok(self.0.hasattr(name)?)
    }

    fn write_output(&self, path: &str, payload: &[u8]) -> Result<(), PyFail> {
        self.0.call("write_output", vec![json!(path), bytes_value(payload)], Map::new())?;
        Ok(())
    }

    fn remove_output(&self, path: &str) -> Result<(), PyFail> {
        self.0.call("remove_output", vec![json!(path)], Map::new())?;
        Ok(())
    }
}

pub struct PyWorkspaceClass(pub PyObject);

impl WorkspaceFactory for PyWorkspaceClass {
    fn open<'a>(&'a self, root: &'a Path) -> Fut<'a, Result<Box<dyn Workspace + 'a>, PyFail>> {
        Box::pin(async move {
            let made = self.0.invoke(vec![json!(root.to_string_lossy())], Map::new())?;
            let object = PyObject::from_value(&made).ok_or_else(|| PyFail::raise("TypeError", "Workspace did not return an object"))?;
            Ok(Box::new(PyWorkspace(object)) as Box<dyn Workspace + 'a>)
        })
    }
}

fn reply(result: Result<Value, PyFail>) -> Result<Value, String> {
    Ok(result.unwrap_or_else(PyFail::into_reply))
}

fn constants() -> Value {
    json!({
        "MAX_EXAMPLES": MAX_EXAMPLES, "MAX_CASES": MAX_CASES, "MAX_INPUT_CHARS": MAX_INPUT_CHARS,
        "MAX_ORACLE_CHARS": MAX_ORACLE_CHARS, "SPEC_LIMIT_S": SPEC_LIMIT_S, "SPEC_INSTRUCTION": SPEC_INSTRUCTION,
        "RUNNER": RUNNER, "SPEC_SCHEMA": spec_schema(), "INTERPRETERS": INTERPRETERS, "INPUT_DIR": INPUT_DIR,
        "SOURCE_SUFFIXES": SOURCE_SUFFIXES,
    })
}

pub fn bridge(function: &str, p: &Value, _state: &Value) -> Result<Value, String> {
    match function {
        "constants" => Ok(constants()),
        "_text" => Ok(crate::developer_review_v2::text_schema(p["limit"].as_u64().unwrap_or(0) as usize, 0)),
        "normalize" => Ok(json!(normalize(&p["text"]))),
        "program_argv" => reply(program_argv(&p["spec"], &p["args"]).map(Value::Array)),
        "input_file_args" => {
            let args: Vec<String> = p["args"].as_array().map(|a| a.iter().map(pyv::fstr).collect()).unwrap_or_default();
            Ok(json!(input_file_args(&args)))
        }
        "_shown" => reply(shown(&p["args"], &p["stdin"]).map(Value::String)),
        "_cut" => Ok(json!(cut(&p["text"], p["limit"].as_u64().unwrap_or(200) as usize))),
        "validate_spec" => reply(validate_spec(&p["value"])),
        "spec_messages" => Ok(spec_messages(&p["request"], &p["runtime"])),
        "source_fingerprint" => reply(source_fingerprint(&p["source"]).map(Value::String)),
        "run_oracle" => {
            let factory = PyWorkspaceClass(handle(p, "_workspace_class")?);
            reply(crate::bridge::block_on(run_oracle(&p["spec"], &p["timeout"], &factory)))
        }
        "run_program" => {
            let workspace = PyWorkspace(handle(p, "workspace")?);
            reply(crate::bridge::block_on(run_program(&workspace, &p["spec"], &p["args"], &p["stdin"], &p["cancel_event"], &p["timeout"])))
        }
        "check" => {
            let workspace = PyWorkspace(handle(p, "workspace")?);
            let factory = PyWorkspaceClass(handle(p, "_workspace_class")?);
            reply(crate::bridge::block_on(check(&workspace, &p["spec"], &p["cancel_event"], &factory)))
        }
        _ => Err(format!("developer_acceptance.{function} is not ported")),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalize_compares_what_a_person_sees() {
        assert_eq!(normalize(&json!("a  \r\nb\t\n\n\n")), "a\nb");
        assert_eq!(normalize(&json!(5)), "5");
    }

    #[test]
    fn program_argv_keeps_the_fixed_words_of_a_usage_line() {
        let argv = |command: Value| program_argv(&json!({"command": command}), &json!(["in.csv"])).unwrap();
        assert_eq!(argv(json!(["cargo", "run", "--release", "--", "count"])), json!(["build/app", "count", "in.csv"]).as_array().unwrap().clone());
        assert_eq!(argv(json!(["cargo", "run", "--release", "count"])), json!(["build/app", "count", "in.csv"]).as_array().unwrap().clone());
        assert_eq!(argv(json!(["npm", "run", "dev"])), json!(["build/app", "in.csv"]).as_array().unwrap().clone());
        assert_eq!(argv(json!(["go", "run", ".", "a"])), json!(["build/app", "a", "in.csv"]).as_array().unwrap().clone());
        assert_eq!(argv(json!(["./app", "--fast"])), json!(["build/app", "--fast", "in.csv"]).as_array().unwrap().clone());
        assert_eq!(argv(json!(["python3", "m.py"])), json!(["python3", "m.py", "in.csv"]).as_array().unwrap().clone());
    }

    /// tests/test_developer_acceptance.py::test_example_values_the_spec_put_in_the_command_are_not_doubled
    /// (main b55c24ad, S2 parity): example values the spec wrote into the command are not doubled.
    #[test]
    fn example_values_the_spec_put_in_the_command_are_not_doubled() {
        let spec = |command: Value, examples: Value| {
            let examples: Vec<Value> = examples.as_array().unwrap().iter().map(|a| json!({"args": a})).collect();
            json!({"command": command, "examples": examples})
        };
        let argv = |spec: Value, args: Value| Value::Array(program_argv(&spec, &args).unwrap());
        assert_eq!(argv(spec(json!(["cargo", "run", "--", "regione"]), json!([["regione", "importo"]])), json!(["regione", "importo"])),
                   json!(["build/app", "regione", "importo"]));
        let page = spec(json!(["cargo", "run", "--", "3"]), json!([["3"], ["3", "--trace"], ["1"]]));
        assert_eq!(argv(page.clone(), json!(["3", "--trace"])), json!(["build/app", "3", "--trace"]));
        assert_eq!(argv(page, json!(["1"])), json!(["build/app", "1"]));
        assert_eq!(argv(spec(json!(["rustc", "main.rs"]), json!([["encode"]])), json!(["encode"])), json!(["build/app", "encode"]));
        assert_eq!(argv(spec(json!(["python3", "kmeans.py"]), json!([["kmeans.py", "points.csv", "2"]])),
                        json!(["kmeans.py", "build/acceptance-in/points.csv", "2"])),
                   json!(["python3", "kmeans.py", "build/acceptance-in/points.csv", "2"]));
        // A fixed subcommand or flag that no example repeats stays.
        assert_eq!(argv(spec(json!(["tool", "report"]), json!([["f.csv"]])), json!(["f.csv"])), json!(["build/app", "report", "f.csv"]));
        assert_eq!(argv(spec(json!(["./app", "--fast"]), json!([["x"]])), json!(["x"])), json!(["build/app", "--fast", "x"]));
        // Python's own errors: a non-str fixed word has no .lower(), a list is unhashable, Path() wants a str.
        let fail = |spec: Value, args: Value| program_argv(&spec, &args).unwrap_err().message().to_string();
        assert_eq!(fail(json!({"command": ["app", 3]}), json!([])), "'int' object has no attribute 'lower'");
        assert_eq!(fail(json!({"command": ["app", ["x"]]}), json!([])), "unhashable type: 'list'");
        assert_eq!(fail(json!({"command": ["node", "a.js"]}), json!([3])),
                   "argument should be a str or an os.PathLike object where __fspath__ returns a str, not 'int'");
        // Path(...).name: the last component, '.' and empty parts dropped.
        assert_eq!(argv(json!({"command": ["node", "x/a.js"]}), json!(["./a.js/.", "b"])), json!(["node", "x/a.js", "b"]));
        assert_eq!(argv(json!({"command": ["node", "."]}), json!(["", "b"])), json!(["node", ".", "b"]));
    }

    #[test]
    fn a_failure_names_what_the_host_ran() {
        let tail = "e".repeat(399) + "f";
        let shown = evidence(&json!({"argv": ["build/app", "a b"], "stderr": format!("xx{tail}\n  \n"), "timed_out": true})).unwrap();
        assert_eq!(shown, format!("; the host ran `build/app a b`; stderr ends: '{tail}'; it timed out"));
        assert_eq!(evidence(&json!({"stderr": ""})).unwrap(), "");
    }

    #[test]
    fn shown_quotes_input_like_python_repr() {
        assert_eq!(shown(&json!(["encode"]), &json!("00")).unwrap(), "`encode` with input '00'");
        assert_eq!(shown(&json!([]), &json!("")).unwrap(), "`(no arguments)`");
        assert_eq!(shown(&json!(["a"]), &json!("it's")).unwrap(), "`a` with input \"it's\"");
    }

    /// Live test on final5 (2026-10-30, journal b5635843 and 1e849f71, project scadenza.py).
    const DAYS: &str = "mi scrivi un programmino in python da riga di comando che mi dice quanti giorni mancano a una data \
        che gli passo, tipo scadenza.py 2026-12-25? se la data è già passata deve dirmelo";

    fn example(args: Value, stdout: &str) -> Value {
        json!({"args": args, "stdin": "", "stdout": stdout, "exit_code": 0})
    }

    #[test]
    fn an_output_the_request_never_states_is_not_an_example() {
        // A: the spec made up «Mancano 0 giorni alla data specificata.» for `2026-12-25`; the request
        // states no output, so nothing may be compared literally (four blocks, "con riserve").
        let spec = json!({"applicable": true, "command": ["python3", "scadenza.py"], "oracle": "",
                          "examples": [example(json!(["2026-12-25"]), "Mancano 0 giorni alla data specificata.\n")]});
        let (kept, dropped) = stated_examples(&spec, &json!(DAYS));
        assert_eq!(kept["examples"], json!([]));
        assert_eq!(dropped.len(), 1);
        assert_eq!(kept["command"], spec["command"], "the rest of the spec stays");
        // An output the request does state stays, whatever its spacing, quotes or line ends.
        let stated = "il programma somma.py, per esempio `python3 somma.py 3 4`, stampa “Totale:  7”\ne poi “fine”";
        let spec = json!({"examples": [example(json!(["3", "4"]), "Totale: 7\nfine\n"), example(json!(["1", "1"]), "Totale: 2")]});
        let (kept, dropped) = stated_examples(&spec, &json!(stated));
        assert_eq!(kept["examples"], json!([example(json!(["3", "4"]), "Totale: 7\nfine\n")]));
        assert_eq!(dropped.len(), 1, "one line of a multi-line output not in the request drops it");
    }

    #[test]
    fn an_empty_expected_output_is_never_a_requirement() {
        // B: on the correction the old example came back with stdout '' and failed six times (14 minutes).
        let correction = format!("{DAYS}\n\nRichiesta successiva dell’utente:\nfunziona, grazie. però se manca un giorno solo scrive \
            “Mancano 1 giorni”: in quel caso deve scrivere “Manca 1 giorno”");
        let spec = json!({"examples": [example(json!(["2026-12-25"]), ""), example(json!(["2026-12-25"]), " \n\n")]});
        let (kept, dropped) = stated_examples(&spec, &json!(correction));
        assert_eq!((kept["examples"].clone(), dropped.len()), (json!([]), 2));
        // The output the correction states counts.
        let spec = json!({"examples": [example(json!(["2026-10-31"]), "Manca 1 giorno\n")]});
        assert_eq!(stated_examples(&spec, &json!(correction)).0["examples"].as_array().unwrap().len(), 1);
    }

    #[test]
    fn what_the_person_reads_about_a_failed_example_is_plain_italian() {
        // C: the delivery quoted "the request's example … the host ran …" to the person.
        let line = "the request's example `2026-12-25` printed 'Mancano 56 giorni alla data specificata.' with exit code 0; \
                    the request says 'Mancano 0 giorni alla data specificata.' with exit code 0; the host ran `python3 scadenza.py 2026-12-25`";
        assert_eq!(person_text(line).as_deref().unwrap(), "con `2026-12-25` il programma scrive «Mancano 56 giorni alla data specificata.», \
            mentre la richiesta indica «Mancano 0 giorni alla data specificata.»");
        let crashed = "the request's example `a b` with input 'x' printed '' with exit code 2; the request says 'ok' with exit code 0; \
                       the host ran `build/app a b`; stderr ends: 'boom'";
        assert_eq!(person_text(crashed).as_deref().unwrap(), "con `a b` e il testo «x» in ingresso il programma termina con un errore (codice 2), \
            mentre la richiesta indica «ok»");
        let oracle = "`5` printed '25' with exit code 0; an independent reading of the request expects '120' with exit code 0";
        assert_eq!(person_text(oracle).as_deref().unwrap(), "con `5` il programma scrive «25», mentre una seconda lettura della richiesta si aspetta «120»");
        let concern = acceptance_concern(&[json!(line), json!(oracle), json!("something else in English")]);
        assert!(concern.starts_with("alcune prove eseguite sul programma non sono passate: con `2026-12-25`"), "{concern}");
        assert!(acceptance_concern(&[json!(line)]).starts_with("una prova eseguita sul programma non è passata: con `2026-12-25`"));
        for english in ["the request", "the host", "printed", "exit code", "stderr", "independent", "something else"] {
            assert!(!concern.contains(english), "{english} in {concern}");
        }
    }

    #[test]
    fn spec_needs_an_applicable_command() {
        assert!(validate_spec(&json!({"applicable": true, "command": ["{program}"]})).unwrap().is_object());
        assert!(validate_spec(&json!({"applicable": true, "command": ["", "x"]})).unwrap().is_null());
        assert!(validate_spec(&json!({"applicable": false, "command": ["x"]})).unwrap().is_null());
        // Since main 1f76b12b the fixed words after the program stay (4cfa1a86 had dropped them).
        assert_eq!(program_argv(&json!({"command": ["{program}", "x"]}), &json!(["a"])).unwrap(), vec![json!("build/app"), json!("x"), json!("a")]);
    }

    #[test]
    fn a_usage_name_is_the_compiled_program_and_data_files_are_inputs() {
        // tests/test_developer_acceptance.py (main 2026-10-25).
        assert_eq!(program_argv(&json!({"command": ["app"]}), &json!(["a", "b"])).unwrap(), vec![json!("build/app"), json!("a"), json!("b")]);
        assert_eq!(program_argv(&json!({"command": ["python3", "x.py"]}), &json!(["1"])).unwrap(), vec![json!("python3"), json!("x.py"), json!("1")]);
        assert_eq!(program_argv(&json!({"command": ["node"]}), &json!([])).unwrap(), vec![json!("node")]);
        // Claude inside Earendel, runs 1 and 1b: the brief's `cargo run` reached the spec; there is no Cargo.
        assert_eq!(program_argv(&json!({"command": ["cargo", "run", "--"]}), &json!(["a"])).unwrap(), vec![json!("build/app"), json!("a")]);
        assert_eq!(program_argv(&json!({"command": ["./app"]}), &json!([])).unwrap(), vec![json!("build/app")]);
        let args: Vec<String> = ["input.csv", "--seed", "3", "count.py", "-o", "out", "2", "K.PY", "z.123456"].map(String::from).to_vec();
        assert_eq!(input_file_args(&args), vec!["input.csv".to_string()]);
    }

    #[test]
    fn fingerprint_hashes_paths_and_texts_in_order() {
        let a = source_fingerprint(&json!({"b": "2", "a": "1"})).unwrap();
        assert_eq!(a, text::sha256_hex(b"a\x001\x00b\x002\x00"));
    }
}

#[cfg(test)]
mod d8_tests {
    use super::read_report;
    use std::os::unix::fs::symlink;

    fn scratch(name: &str) -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!("earendel-d8-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn report_through_a_symlinked_build_is_refused() {
        let base = scratch("build-link");
        let outside = base.join("outside");
        std::fs::create_dir_all(&outside).unwrap();
        std::fs::write(outside.join("oracle.json"), b"{\"cases\": []}").unwrap();
        let folder = base.join("oracle");
        std::fs::create_dir_all(&folder).unwrap();
        symlink(&outside, folder.join("build")).unwrap();
        assert_eq!(read_report(&folder), None);
        std::fs::remove_dir_all(&base).unwrap();
    }

    #[test]
    fn hard_linked_or_symlinked_report_is_refused_and_a_plain_one_is_read() {
        let base = scratch("report-link");
        let folder = base.join("oracle");
        std::fs::create_dir_all(folder.join("build")).unwrap();
        let secret = base.join("secret.json");
        std::fs::write(&secret, b"{\"cases\": []}").unwrap();
        std::fs::hard_link(&secret, folder.join("build/oracle.json")).unwrap();
        assert_eq!(read_report(&folder), None);
        std::fs::remove_file(folder.join("build/oracle.json")).unwrap();
        symlink(&secret, folder.join("build/oracle.json")).unwrap();
        assert_eq!(read_report(&folder), None);
        std::fs::remove_file(folder.join("build/oracle.json")).unwrap();
        std::fs::write(folder.join("build/oracle.json"), b"{}").unwrap();
        assert_eq!(read_report(&folder), Some(b"{}".to_vec()));
        std::fs::remove_dir_all(&base).unwrap();
    }
}

#[cfg(test)]
mod d10_tests {
    use super::*;
    use std::cell::RefCell;

    /// A workspace whose oracle run writes `answers` as `build/oracle.json` and whose program
    /// prints "right".
    struct Fake {
        folder: PathBuf,
        answers: Value,
        programs: RefCell<usize>,
        program_result: Value,
    }

    impl Workspace for Fake {
        fn write_file<'a>(&'a self, path: &'a str, text: Value) -> Fut<'a, Result<Value, PyFail>> {
            Box::pin(async move {
                std::fs::write(self.folder.join(path), text.as_str().unwrap_or_default()).map_err(os_error)?;
                Ok(json!({"ok": true}))
            })
        }

        fn run_command<'a>(&'a self, argv: Vec<Value>, _options: RunOptions) -> Fut<'a, Result<Value, PyFail>> {
            Box::pin(async move {
                if argv.first() == Some(&json!("python3")) {
                    std::fs::create_dir_all(self.folder.join("build")).map_err(os_error)?;
                    std::fs::write(self.folder.join("build/oracle.json"), pycompat::json::dumps(&self.answers)).map_err(os_error)?;
                    return Ok(json!({"ok": true, "exit_code": 0, "stdout": "", "stderr": ""}));
                }
                *self.programs.borrow_mut() += 1;
                Ok(self.program_result.clone())
            })
        }
    }

    struct Factory(Value);

    impl WorkspaceFactory for Factory {
        fn open<'a>(&'a self, root: &'a Path) -> Fut<'a, Result<Box<dyn Workspace + 'a>, PyFail>> {
            Box::pin(async move {
                std::fs::create_dir_all(root).map_err(os_error)?;
                Ok(Box::new(Fake { folder: root.to_path_buf(), answers: self.0.clone(), programs: RefCell::new(0), program_result: right() }) as Box<dyn Workspace + 'a>)
            })
        }
    }

    fn right() -> Value {
        json!({"ok": true, "exit_code": 0, "stdout": "right\n", "stderr": ""})
    }

    fn verdict(answers: Value) -> Value {
        verdict_with(answers, right(), json!([{"args": [], "stdin": "", "stdout": "right", "exit_code": 0}]))
    }

    fn verdict_with(answers: Value, program_result: Value, examples: Value) -> Value {
        let spec = json!({
            "applicable": true,
            "command": ["{program}"],
            "examples": examples,
            "oracle": "print('hostile')",
        });
        let program = Fake { folder: std::env::temp_dir(), answers: Value::Null, programs: RefCell::new(0), program_result };
        crate::bridge::block_on(check(&program, &spec, &Value::Null, &Factory(answers))).unwrap()
    }

    #[test]
    fn explicit_json_stdout_compares_documents_in_all_three_acceptance_steps() {
        let original = r#"{"tray":[3,2],"open":true}"#;
        let reordered = r#"{"open": true, "tray": [3,2]}"#;
        let accepted = "Print one JSON document to stdout.";
        assert!(json_stdout_requested("Scrivi un documento JSON su stdout."));
        assert!(json_stdout_requested("Print one JSON document to stdout with keys tray and open."));
        assert!(!json_stdout_requested("Stdout must be plain text not JSON."));
        assert!(!same_stdout(&json!("{\"a\":9007199254740993}"), &json!("{\"a\":9007199254740992}"), true));
        assert!(!same_stdout(&json!("invalid"), &json!("invalid"), true));
        assert!(same_stdout(&json!("[100,-0.0]"), &json!("[1e2,0]"), true));
        assert!(!same_stdout(&json!("1.00000000000000001"), &json!("1.00000000000000002"), true));
        for (request, actual, code, equivalent) in [
            (accepted, reordered, 0, true),
            (accepted, r#"{"open":true,"tray":[2,3]}"#, 0, false),
            (accepted, r#"{"open":1,"tray":[3,2]}"#, 0, false),
            (accepted, r#"{"open":true,"tray":[3,"2"]}"#, 0, false),
            (accepted, r#"{"open":false,"open":true,"tray":[3,2]}"#, 0, false),
            (accepted, r#"{"open":true,"tray":[3,2]} extra"#, 0, false),
            (accepted, reordered, 2, false),
            ("Read JSON from stdin and write plain text to stdout.", reordered, 0, false),
            ("Do not print JSON to stdout. Print plain text.", reordered, 0, false),
            ("Print one JSON document to stdout with the keys in the given order.", reordered, 0, false),
            ("Print one JSON document to stdout with exactly two spaces of indentation.", reordered, 0, false),
        ] {
            let spec = json!({"command":["{program}"],"examples":[{"args":[],"stdin":"","stdout":original,"exit_code":0}],"oracle":"pass"});
            let program = Fake { folder: std::env::temp_dir(), answers: Value::Null, programs: RefCell::new(0),
                program_result: json!({"exit_code":code,"stdout":actual}) };
            let oracle = Factory(json!({"examples":[{"stdout":reordered,"exit_code":0}],
                "cases":[{"args":[],"stdin":"","stdout":original,"exit_code":0}]}));
            let report = crate::bridge::block_on(check_for_request(&program,&spec,&Value::Null,&oracle,request)).unwrap();
            assert_eq!(report["examples"].as_array().unwrap().is_empty(),equivalent,"{request} {actual}: {report}");
            if request == accepted {
                assert_eq!(report["oracle"],"used","{report}");
                assert_eq!(report["disagreements"].as_array().unwrap().is_empty(),equivalent,"{report}");
            } else {
                assert_eq!(report["oracle"],"rejected","{report}");
            }
        }
    }

    /// L4: an oracle that answers none of the stated examples is rejected, so its (wrong) cases
    /// never reach the verdict. Python's zip() let it count as validated: oracle 'used' with a
    /// blocking disagreement on a correct program.
    #[test]
    fn l4_oracle_with_fewer_example_answers_is_rejected() {
        let wrong = json!([{"args": ["x"], "stdin": "", "stdout": "WRONG", "exit_code": 0}]);
        let short = verdict(json!({"examples": [], "cases": wrong}));
        assert_eq!(short["oracle"], json!("rejected"), "{short}");
        assert_eq!(short["disagreements"], json!([]), "{short}");
        assert_eq!(short["oracle_reason"], json!("it answered 0 of the 1 examples"), "{short}");
        let long = verdict(json!({"examples": [{"stdout": "right", "exit_code": 0}, {"stdout": "x", "exit_code": 0}], "cases": wrong}));
        assert_eq!(long["oracle"], json!("rejected"), "{long}");
        // An honest oracle that reproduces the example is used, and its disagreement counts.
        let honest = verdict(json!({"examples": [{"stdout": "right", "exit_code": 0}], "cases": wrong}));
        assert_eq!(honest["oracle"], json!("used"), "{honest}");
        assert_eq!(honest["disagreements"].as_array().map(Vec::len), Some(1), "{honest}");
    }

    /// tests/test_acceptance_evidence.py::test_a_rejected_oracle_says_which_example_it_missed (main b55c24ad).
    #[test]
    fn a_rejected_oracle_says_which_example_it_missed() {
        let examples = json!([{"args": ["encode"], "stdin": "00", "stdout": "0101", "exit_code": 0}]);
        let program = json!({"ok": true, "exit_code": 0, "stdout": "0101\n", "stderr": ""});
        let wrong = verdict_with(json!({"examples": [{"stdout": "zz\n", "exit_code": 0}], "cases": []}), program.clone(), examples.clone());
        assert_eq!(wrong["oracle"], json!("rejected"), "{wrong}");
        assert_eq!(wrong["oracle_reason"], json!("on `encode` with input '00' it answered 'zz' exit 0"), "{wrong}");
        let crashed = verdict_with(json!({"examples": [{"error": "ValueError: x"}], "cases": []}), program.clone(), examples.clone());
        assert_eq!(crashed["oracle_reason"], json!("on `encode` with input '00' it answered '' exit None (ValueError: x)"), "{crashed}");
        let used = verdict_with(json!({"examples": [{"stdout": "0101", "exit_code": 0}], "cases": []}), program, examples);
        assert_eq!(used.get("oracle_reason"), None, "{used}");
    }

    /// tests/test_developer_acceptance.py (main 4cfa1a86): an oracle case the host could not run
    /// (no exit code, not timed out) says nothing about the program and is not counted.
    #[test]
    fn oracle_cases_the_host_cannot_run_never_count_against_the_program() {
        let answers = json!({"examples": [], "cases": [{"args": ["x"], "stdin": "a", "stdout": "1", "exit_code": 0}]});
        let skipped = verdict_with(answers.clone(), json!({"ok": false, "exit_code": null, "stdout": "", "stderr": ""}), json!([]));
        assert_eq!(skipped["disagreements"], json!([]), "{skipped}");
        assert_eq!(skipped["unvalidated"], json!([]), "{skipped}");
        assert_eq!(skipped["ran"], json!(0), "{skipped}");
        // A timed-out case still counts against the program.
        let timed_out = verdict_with(answers, json!({"ok": false, "exit_code": null, "timed_out": true, "stdout": ""}), json!([]));
        assert_eq!(timed_out["unvalidated"].as_array().map(Vec::len), Some(1), "{timed_out}");
    }
}

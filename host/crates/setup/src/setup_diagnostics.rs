//! Port of `scripts/setup_diagnostics.py`: local-only setup diagnostics. Never collect
//! environment, chats or credentials.

use crate::http::{self, Request};
use crate::py;
use crate::pyjson;
use earendel_data::pyjson::Val;
use earendel_host::resident_model::io::{self, PyExc};
use std::io::Write;
use std::path::{Path, PathBuf};

pub type PyResult<T> = Result<T, PyExc>;

/// `Path.home()` as `os.path.expanduser('~')` computes it (`$HOME` without trailing slashes).
pub fn home() -> PathBuf {
    match std::env::var("HOME") {
        Ok(h) => {
            let trimmed = h.trim_end_matches('/');
            PathBuf::from(if trimmed.is_empty() { "/" } else { trimmed })
        }
        Err(_) => io::home(),
    }
}

/// `redact(text)`
pub fn redact(text: &str) -> String {
    let home = home().to_string_lossy().into_owned();
    let mut text = if home.is_empty() { text.to_string() } else { py_replace(text, &home, "~") };
    text = pycompat::pyre!(r#"/Users/[^/\s"']+"#).sub("/Users/<user>", &text, 0);
    text = pycompat::pyre!(r"(?i)(bearer\s+)\S+").sub(r"\1[redacted]", &text, 0);
    text = keyed_values(&text, true);
    text = keyed_values(&text, false);
    text = pycompat::pyre!(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}").sub("[email]", &text, 0);
    text = pycompat::pyre!(r"(?i)(https?://)[^/\s:@]+:[^/\s@]+@").sub(r"\1[redacted]@", &text, 0);
    text
}

/// One `re.IGNORECASE` comparison of a text character with a lowercase ASCII pattern letter
/// (simple lowercase mapping, plus sre's extra equivalences `s`/`ſ` and `i`/`ı`).
fn ci_eq(x: char, c: char) -> bool {
    let lower = char::from_u32(pycompat::text::simple_lower(x as u32)).unwrap_or(x);
    lower == c || (c == 's' && lower == '\u{17f}') || (c == 'i' && lower == '\u{131}')
}

fn literal_at(s: &[char], i: usize, word: &str) -> Option<usize> {
    let mut k = i;
    for c in word.chars() {
        if k >= s.len() || !ci_eq(s[k], c) {
            return None;
        }
        k += 1;
    }
    Some(k)
}

/// A keyword of the first alternative at `k`: `password|passwd|secret|token|api[_-]?key`.
fn keyword_at(s: &[char], k: usize) -> bool {
    if ["password", "passwd", "secret", "token"].iter().any(|w| literal_at(s, k, w).is_some()) {
        return true;
    }
    match literal_at(s, k, "api") {
        Some(j) => literal_at(s, j, "key").is_some() || (s.get(j).is_some_and(|c| *c == '_' || *c == '-') && literal_at(s, j + 1, "key").is_some()),
        None => false,
    }
}

fn word_or_dash(c: char) -> bool {
    c == '-' || pycompat::text::is_word(c)
}

/// `["']?\s*[:=]\s*` at `i`: the end of group 1, if it matches.
fn separator_at(s: &[char], mut i: usize) -> Option<usize> {
    if s.get(i).is_some_and(|c| *c == '"' || *c == '\'') {
        i += 1;
    }
    while s.get(i).is_some_and(|c| pycompat::text::is_space(*c)) {
        i += 1;
    }
    if !s.get(i).is_some_and(|c| *c == ':' || *c == '=') {
        return None;
    }
    i += 1;
    while s.get(i).is_some_and(|c| pycompat::text::is_space(*c)) {
        i += 1;
    }
    Some(i)
}

/// The two keyed-value substitutions of `redact`, by the same leftmost-first rules as
/// CPython's `re.sub` with
/// `(?i)((?:[\w-]*(?:password|passwd|secret|token|api[_-]?key)[\w-]*|authorization|cookie)["']?\s*[:=]\s*)`
/// followed by `(["'])(.*?)(\2)` → `\1"[redacted]"` (`quoted`), or by
/// `(?!\[redacted\]|"\[redacted\]")[^\s,;}]+` → `\1[redacted]`. Written out because the
/// backtracking regex is quadratic in a long word run (CPython 3.12 needs 14 s for 5,000 `x`;
/// fancy-regex stops at its backtrack limit).
fn keyed_values(text: &str, quoted: bool) -> String {
    let s: Vec<char> = text.chars().collect();
    let n = s.len();
    // For every position: the end of the [\w-] run it starts, and the last keyword start in it.
    let mut run_end = vec![0usize; n + 1];
    let mut last_kw = vec![None::<usize>; n + 1];
    run_end[n] = n;
    for i in (0..n).rev() {
        if word_or_dash(s[i]) {
            run_end[i] = run_end[i + 1].max(i + 1);
            // Every keyword character is in [\w-], so a keyword at i lies inside this run.
            last_kw[i] = if keyword_at(&s, i) { Some(last_kw[i + 1].unwrap_or(i).max(i)) } else { last_kw[i + 1] };
        } else {
            run_end[i] = i;
            last_kw[i] = None;
        }
    }
    // The tail after group 1, memoised by group 1's end: the end of the whole match.
    let tail = |g1: usize| -> Option<usize> {
        if quoted {
            let q = *s.get(g1).filter(|c| **c == '"' || **c == '\'')?;
            let mut k = g1 + 1;
            while k < n && s[k] != '\n' {
                if s[k] == q {
                    return Some(k + 1);
                }
                k += 1;
            }
            None
        } else {
            if literal_at(&s, g1, "[redacted]").is_some() || literal_at(&s, g1, "\"[redacted]\"").is_some() {
                return None;
            }
            let mut k = g1;
            while k < n && !(pycompat::text::is_space(s[k]) || matches!(s[k], ',' | ';' | '}')) {
                k += 1;
            }
            (k > g1).then_some(k)
        }
    };
    let mut memo: std::collections::HashMap<usize, Option<(usize, usize)>> = std::collections::HashMap::new();
    let mut out = String::new();
    let mut i = 0;
    let mut copied = 0;
    while i < n {
        let mut found: Option<(usize, usize)> = None;
        // Alternative 1: a keyword in the run from i, then the separator at the run's end.
        if word_or_dash(s[i]) && last_kw[i].is_some() {
            let end = run_end[i];
            found = *memo.entry(end).or_insert_with(|| separator_at(&s, end).and_then(|g1| tail(g1).map(|e| (g1, e))));
        }
        if found.is_none() {
            for word in ["authorization", "cookie"] {
                if let Some(j) = literal_at(&s, i, word) {
                    if let Some(g1) = separator_at(&s, j) {
                        if let Some(e) = tail(g1) {
                            found = Some((g1, e));
                            break;
                        }
                    }
                }
            }
        }
        match found {
            Some((g1, e)) => {
                out.extend(&s[copied..g1]);
                out.push_str(if quoted { "\"[redacted]\"" } else { "[redacted]" });
                copied = e;
                i = e;
            }
            None => i += 1,
        }
    }
    out.extend(&s[copied..]);
    out
}

/// `str.replace(old, new)` (an empty `old` inserts `new` between every character).
fn py_replace(text: &str, old: &str, new: &str) -> String {
    if !old.is_empty() {
        return text.replace(old, new);
    }
    let mut out = String::from(new);
    for c in text.chars() {
        out.push(c);
        out.push_str(new);
    }
    out
}

/// `safe_data(value)`
pub fn safe_data(value: &Val) -> Val {
    match value {
        Val::Dict(pairs) => Val::Dict(
            pairs
                .iter()
                .map(|(k, v)| {
                    let secret = pycompat::pyre!(r"(?i)password|secret|token|authorization|cookie|api.?key").is_search(k);
                    (k.clone(), if secret { Val::Str("[redacted]".into()) } else { safe_data(v) })
                })
                .collect(),
        ),
        Val::List(items) => Val::List(items.iter().map(safe_data).collect()),
        Val::Str(s) => Val::Str(redact(s)),
        other => other.clone(),
    }
}

/// `platform.mac_ver()[0]`: ProductVersion of SystemVersion.plist (`''` when unreadable).
fn mac_ver() -> String {
    let Ok(data) = std::fs::read("/System/Library/CoreServices/SystemVersion.plist") else { return String::new() };
    match crate::plist::loads(&data) {
        Ok(v) => match v.get("ProductVersion") {
            Some(crate::plist::PValue::Str(s)) => s,
            Some(other) => other.py_str(),
            None => String::new(),
        },
        Err(_) => String::new(),
    }
}

/// `machine()`. `python` names this runner: the script reported the interpreter running it.
pub fn machine() -> Val {
    let architecture = {
        // SAFETY: uname fills the struct.
        let mut u: libc::utsname = unsafe { std::mem::zeroed() };
        unsafe { libc::uname(&mut u) };
        unsafe { std::ffi::CStr::from_ptr(u.machine.as_ptr()) }.to_string_lossy().into_owned()
    };
    let free = io::disk_free(&home()).map(i128::from).unwrap_or(0);
    let mut result = py::dict(vec![
        ("macOS", Val::Str(mac_ver())),
        ("architecture", Val::Str(architecture)),
        ("python", Val::Str(format!("none (earendel-setup {})", env!("CARGO_PKG_VERSION")))),
        ("disk_free_bytes", Val::Int(free.into())),
    ]);
    if let Ok(out) = io::native_check_output(&["sysctl", "-n", "hw.memsize"], Some(2.0)) {
        if let Some(n) = io::py_int_bytes(&out) {
            result.set("memory_bytes", Val::Int(n.into()));
        }
    }
    result
}

/// `service_snapshot()`: what the local services answered (`EARENDEL_DIAGNOSTIC_SERVICES_OFF=1`
/// skips the requests, as the tests' `patch(service_snapshot, return_value={})` does).
pub fn service_snapshot() -> Val {
    if std::env::var("EARENDEL_DIAGNOSTIC_SERVICES_OFF").as_deref() == Ok("1") {
        return Val::Dict(vec![]);
    }
    let mut result = Val::Dict(vec![]);
    let engine = earendel_address::url();
    for (name, url) in [
        ("ollama", format!("{engine}/api/version")),
        ("resident_models", format!("{engine}/api/ps")),
        ("chat", "http://127.0.0.1:47321/earendel/task-loop".to_string()),
    ] {
        let outcome = (|| -> PyResult<Val> {
            let mut response = http::urlopen(&Request::get(&url, 0.7))?;
            let body = pyjson::loads_bytes(&response.read_all()?)?;
            if name == "chat" {
                let Val::Dict(_) = body else {
                    return Err(PyExc::new("AttributeError", format!("'{}' object has no attribute 'get'", io::val_type(&body))));
                };
                return Ok(py::dict(vec![
                    ("upstream", body.get("upstream").cloned().unwrap_or(Val::Null)),
                    ("revision", body.get("revision").cloned().unwrap_or(Val::Null)),
                ]));
            }
            Ok(body)
        })();
        let value = match outcome {
            Ok(v) => v,
            Err(e) => py::dict(vec![("available", Val::Bool(false)), ("error_type", Val::Str(e.kind().to_string()))]),
        };
        result.set(name, value);
    }
    result
}

/// `round(x, 2)`
pub fn round2(x: f64) -> f64 {
    format!("{x:.2}").parse::<f64>().unwrap_or(x)
}

/// `datetime.now(timezone.utc).isoformat()`
fn utc_iso() -> String {
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default();
    let secs = now.as_secs() as i64;
    let micros = now.subsec_micros();
    let days = secs.div_euclid(86400);
    let rest = secs.rem_euclid(86400);
    let (y, m, d) = civil(days);
    let base = format!("{y:04}-{m:02}-{d:02}T{:02}:{:02}:{:02}", rest / 3600, rest / 60 % 60, rest % 60);
    if micros == 0 {
        format!("{base}+00:00")
    } else {
        format!("{base}.{micros:06}+00:00")
    }
}

/// Days since 1970-01-01 → (year, month, day).
fn civil(z: i64) -> (i64, i64, i64) {
    let z = z + 719468;
    let era = z.div_euclid(146097);
    let doe = z.rem_euclid(146097);
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    (if m <= 2 { y + 1 } else { y }, m, d)
}

/// `class Diagnostics`
pub struct Diagnostics {
    pub run_id: String,
    pub directory: PathBuf,
    pub started: f64,
    pub stage: Val,
    pub phase: Val,
    pub last_activity: f64,
    pub total_bytes: usize,
    pub summary: Val,
    /// `service_snapshot` (a test replaces it).
    pub services: fn() -> Val,
}

fn os(e: &std::io::Error, p: &Path) -> PyExc {
    PyExc::from_io(e, Some(p))
}

impl Diagnostics {
    pub fn new(directory: Option<&Path>) -> PyResult<Diagnostics> {
        let t = io::local_time(io::now());
        let run_id = format!("{:04}{:02}{:02}-{:02}{:02}{:02}-{}", t[0], t[1], t[2], t[3], t[4], t[5], &io::uuid4_hex()[..8]);
        let base = match directory {
            Some(d) => d.to_path_buf(),
            None => home().join("Library/Logs/Earendel/Setup"),
        };
        let dir = base.join(&run_id);
        // mkdir(parents=True, mode=0o700): parents with the default mode, the leaf 0700.
        if let Some(parent) = dir.parent() {
            std::fs::create_dir_all(parent).map_err(|e| os(&e, parent))?;
        }
        let mut builder = std::fs::DirBuilder::new();
        std::os::unix::fs::DirBuilderExt::mode(&mut builder, 0o700);
        builder.create(&dir).map_err(|e| os(&e, &dir))?;
        let started = io::monotonic();
        let summary = py::dict(vec![
            ("run_id", Val::Str(run_id.clone())),
            ("started_at", Val::Str(utc_iso())),
            ("version", Val::Str(std::env::var("EARENDEL_APP_VERSION").unwrap_or_else(|_| "development".into()))),
            ("machine", machine()),
            ("collection", Val::Str("local setup events only; no chats, files or environment".into())),
        ]);
        Ok(Diagnostics {
            run_id,
            directory: dir,
            started,
            stage: Val::Str("check".into()),
            phase: Val::Str("starting".into()),
            last_activity: started,
            total_bytes: 0,
            summary,
            services: service_snapshot,
        })
    }

    /// `event(event)`: the redacted event with `elapsed_s`, appended to events.jsonl.
    pub fn event(&mut self, event: &Val) -> PyResult<Val> {
        let mut event = safe_data(event);
        event.set("elapsed_s", Val::Float(round2(io::monotonic() - self.started)));
        if let Some(stage) = event.get("stage").filter(|v| v.truthy()) {
            self.stage = stage.clone();
        }
        if let Some(phase) = event.get("phase").filter(|v| v.truthy()) {
            self.phase = phase.clone();
        }
        self.last_activity = io::monotonic();
        let line = py::dumps(&event, false, None) + "\n";
        let is_output = event.get("kind").is_some_and(|k| earendel_data::pyjson::py_eq(k, &Val::Str("output".into())));
        if self.total_bytes < 2_000_000 || !is_output {
            let path = self.directory.join("events.jsonl");
            let mut out = std::fs::OpenOptions::new().create(true).append(true).open(&path).map_err(|e| os(&e, &path))?;
            out.write_all(line.as_bytes()).map_err(|e| os(&e, &path))?;
            self.total_bytes += line.len();
        }
        Ok(event)
    }

    pub fn finish(&mut self, code: i32) -> PyResult<PathBuf> {
        let failed = if code != 0 { self.stage.clone() } else { Val::Null };
        self.summary.set("exit_code", Val::int(i64::from(code)));
        self.summary.set("failed_stage", failed);
        self.summary.set("last_phase", self.phase.clone());
        self.summary.set("elapsed_s", Val::Float(round2(io::monotonic() - self.started)));
        self.summary.set("services", (self.services)());
        let summary = self.directory.join("summary.json");
        std::fs::write(&summary, py::dumps(&safe_data(&self.summary), false, Some(2))).map_err(|e| os(&e, &summary))?;
        let readme = self.directory.join("LEGGIMI.txt");
        std::fs::write(
            &readme,
            earendel_i18n::pick(
                "Diagnostica locale Earendel\n\nsummary.json: sistema, fase, durata, esito e stato dei servizi.\n\
                 events.jsonl: eventi e output tecnico oscurato della preparazione.\n\
                 Non include chat, documenti, file .env o credenziali. Non viene inviato automaticamente.\n",
                "Earendel local diagnostics\n\nsummary.json: system, phase, duration, outcome and state of the services.\n\
                 events.jsonl: events and the preparation's redacted technical output.\n\
                 It includes no chats, documents, .env files or credentials. It is not sent automatically.\n",
            ),
        )
        .map_err(|e| os(&e, &readme))?;
        let entries = std::fs::read_dir(&self.directory).map_err(|e| os(&e, &self.directory))?;
        for entry in entries.flatten() {
            io::chmod(&entry.path(), 0o600)?;
        }
        Ok(self.directory.clone())
    }

    pub fn export_failure(&self, destination: Option<&Path>) -> PyResult<PathBuf> {
        let targets: Vec<PathBuf> = match destination {
            Some(d) => vec![d.to_path_buf()],
            None => vec![home().join("Downloads"), home().join("Library/Application Support/Earendel/Diagnostics")],
        };
        for target in targets {
            let attempt = (|| -> PyResult<PathBuf> {
                // Test isolation: never the founder's support folder.
                earendel_host::resident_model::io::guard_path(&target)?;
                std::fs::create_dir_all(&target).map_err(|e| os(&e, &target))?;
                let archive = target.join(format!("Earendel-diagnostica-{}.zip", self.run_id));
                let files: Vec<(PathBuf, &str)> =
                    ["summary.json", "events.jsonl", "LEGGIMI.txt"].iter().map(|n| (self.directory.join(n), *n)).filter(|(p, _)| p.is_file()).collect();
                crate::zipfile::write_archive(&archive, &files)?;
                io::chmod(&archive, 0o600)?;
                Ok(archive)
            })();
            match attempt {
                Ok(a) => return Ok(a),
                Err(e) if e.is("OSError") => continue,
                Err(e) => return Err(e),
            }
        }
        Err(PyExc::new("OSError", earendel_i18n::tr("Impossibile esportare il rapporto diagnostico")))
    }
}

/// `earendel-setup redact`: a JSON list of strings on stdin, the list `redact` makes of them
/// on stdout (for checks of the redaction setup-runner applies to every line).
pub fn redact_cli() -> i32 {
    let mut data = Vec::new();
    let _ = std::io::Read::read_to_end(&mut std::io::stdin(), &mut data);
    match pyjson::loads_bytes(&data).as_ref() {
        Ok(Val::List(items)) => {
            let out: Vec<Val> = items.iter().map(|v| Val::Str(redact(&py::str_of(v)))).collect();
            println!("{}", py::dumps(&Val::List(out), false, None));
            0
        }
        Ok(_) => 2,
        Err(e) => py::exit_with(e),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::testing::TempDir;

    #[test]
    fn long_word_runs_are_linear() {
        let text = "x".repeat(200_000) + " password=hunter2";
        assert_eq!(redact(&text), "x".repeat(200_000) + " password=[redacted]");
    }

    fn no_services() -> Val {
        Val::Dict(vec![])
    }

    fn unzip_names_and_text(archive: &Path) -> (Vec<String>, String) {
        // Read our own stored archive back with the system unzip listing.
        let out = std::process::Command::new("/usr/bin/unzip").arg("-Z1").arg(archive).output().unwrap();
        let names: Vec<String> = String::from_utf8_lossy(&out.stdout).lines().map(str::to_string).collect();
        let text = std::process::Command::new("/usr/bin/unzip").arg("-p").arg(archive).output().unwrap();
        (names, String::from_utf8_lossy(&text.stdout).into_owned())
    }

    #[test]
    fn test_export_is_local_redacted_and_has_exact_files() {
        let secret = "dont-export-this-password";
        let temp = TempDir::new("diag");
        let mut report = Diagnostics::new(Some(&temp.path().join("logs"))).unwrap();
        report.services = no_services;
        let event = py::dict(vec![
            ("stage", py::s("ollama")),
            ("text", py::s(&format!("WEBUI_ADMIN_PASSWORD={secret} alice@example.com /Users/alice/private"))),
            ("nested", py::dict(vec![("access_token", py::s(secret))])),
        ]);
        report.event(&event).unwrap();
        report.finish(1).unwrap();
        let archive = report.export_failure(Some(&temp.path().join("exports"))).unwrap();
        let (mut names, text) = unzip_names_and_text(&archive);
        names.sort();
        assert_eq!(names, vec!["LEGGIMI.txt", "events.jsonl", "summary.json"]);
        for value in [secret, "alice@example.com", "/Users/alice"] {
            assert!(!text.contains(value), "{value}");
        }
        let summary = std::fs::read_to_string(report.directory.join("summary.json")).unwrap();
        assert!(summary.contains("\"failed_stage\": \"ollama\""));
        use std::os::unix::fs::PermissionsExt;
        assert_eq!(std::fs::metadata(&archive).unwrap().permissions().mode() & 0o777, 0o600);
    }

    #[test]
    fn test_each_retry_has_a_distinct_report() {
        let temp = TempDir::new("retry");
        let a = Diagnostics::new(Some(temp.path())).unwrap();
        let b = Diagnostics::new(Some(temp.path())).unwrap();
        assert_ne!(a.run_id, b.run_id);
    }
}

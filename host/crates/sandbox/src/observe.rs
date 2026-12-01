//! `observe_app`: run the built window app on the real screen with the SDK probe, and
//! `_screen_pattern_tool`, the host's screen fixture.

use std::path::{Path, PathBuf};
use std::time::Duration;

use serde_json::{json, Value};

use crate::check_profile::CheckProfile;
use crate::exec::{uuid4_hex, Event, Request};
use crate::host::{self, Detached, HostError};
use crate::policy::{Options, PyPath, Writes};
use crate::runs::mkdir;
use crate::workspace::{digest, home, which, Error, Result, Workspace};
use crate::WorkspaceError;

/// A Python `int` or `float` argument; `str()` of each differs (`7` and `7.0`).
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Number {
    Int(i64),
    Float(f64),
}

impl Number {
    fn value(self) -> f64 {
        match self {
            Number::Int(value) => value as f64,
            Number::Float(value) => value,
        }
    }

    /// `str(self + offset)`
    fn plus(self, offset: i64) -> String {
        match self {
            Number::Int(value) => (value + offset).to_string(),
            Number::Float(value) => pycompat::json::float_repr(value + offset as f64, true),
        }
    }
}

fn base(reason: &str) -> Value {
    json!({"ok": false, "frames": [], "stderr": "", "exit_code": null, "timed_out": false, "reason": reason})
}

/// `probe_lines(text)`: (frames, captures) from an observe_app probe log: a frame line holds what
/// the window drew (items), a capture line what the app's own capture_screen received
/// (earendel_macos probe_capture). At most 200 captures.
pub fn probe_lines(text: &str) -> (Vec<Value>, Vec<Value>) {
    let (mut frames, mut captures) = (Vec::new(), Vec::new());
    for line in crate::sweep::py_splitlines(text) {
        let Ok(Value::Object(value)) = serde_json::from_str::<Value>(line).map(py_numbers) else {
            continue;
        };
        if value.get("items").is_some_and(Value::is_array) {
            frames.push(Value::Object(value));
        } else if let Some(Value::Object(capture)) = value.get("capture") {
            if capture.get("colors").is_some_and(Value::is_array) {
                let field = |key: &str| capture.get(key).cloned().unwrap_or(Value::Null);
                captures.push(json!({"t": value.get("t").cloned().unwrap_or(Value::Null), "width": field("width"),
                                     "height": field("height"), "colors": field("colors")}));
            }
        }
    }
    captures.truncate(200);
    (frames, captures)
}

/// The numbers `json.loads` makes: an int stays its digits (`-0` is 0), a float becomes the
/// nearest `f64` printed as Python's `repr` (`0.40` is 0.4).
fn py_numbers(value: Value) -> Value {
    match value {
        Value::Number(number) => {
            let text = number.to_string();
            if text.contains(['.', 'e', 'E']) {
                pycompat::json::float(text.parse::<f64>().unwrap_or(f64::NAN))
            } else if text == "-0" {
                json!(0)
            } else {
                Value::Number(number)
            }
        }
        Value::Array(items) => Value::Array(items.into_iter().map(py_numbers).collect()),
        Value::Object(map) => Value::Object(
            map.into_iter()
                .map(|(key, item)| (key, py_numbers(item)))
                .collect(),
        ),
        other => other,
    }
}

/// The probe log's text: one `os.read(descriptor, 4 * 1024 * 1024)` of a regular file opened
/// without following a link, decoded with `'replace'` (empty when it cannot be opened).
fn probe_log(log: &Path) -> String {
    use rustix::fs::{Mode, OFlags};
    let Ok(descriptor) = rustix::fs::open(
        log,
        OFlags::RDONLY | OFlags::NOFOLLOW | OFlags::NONBLOCK | OFlags::CLOEXEC,
        Mode::empty(),
    ) else {
        return String::new();
    };
    let mut raw = Vec::new();
    if let Ok(info) = rustix::fs::fstat(&descriptor) {
        if rustix::fs::FileType::from_raw_mode(info.st_mode as _)
            == rustix::fs::FileType::RegularFile
        {
            let mut buffer = vec![0u8; 4 * 1024 * 1024];
            if let Ok(count) = rustix::io::read(&descriptor, &mut buffer) {
                buffer.truncate(count);
                raw = buffer;
            }
        }
    }
    String::from_utf8_lossy(&raw).into_owned()
}

/// Apple's developer tools are installed: `xcode-select -p` names a folder that exists. Without
/// them /usr/bin/swiftc is a stub that opens the «install the command line tools» dialog, so it is
/// not run at all.
fn developer_tools_installed() -> bool {
    host::run(&["/usr/bin/xcode-select", "-p"], None, Duration::from_secs(5))
        .ok()
        .filter(|output| output.code == 0)
        .and_then(|output| String::from_utf8(output.stdout).ok())
        .is_some_and(|text| Path::new(text.trim()).is_dir())
}

impl Workspace {
    /// `_screen_pattern_tool()`: the host's screen fixture (developer-support/screen_pattern.swift),
    /// compiled once into `~/Library/Caches/Earendel`.
    pub fn screen_pattern_tool(&self) -> Result<PathBuf> {
        self.swift_tool("screen_pattern", WorkspaceError::ScreenPatternUnavailable)
    }

    /// A host tool written in Swift (`developer-support/<name>.swift`), compiled once per source
    /// digest into `~/Library/Caches/Earendel`; `missing` when the source or swiftc is not there.
    pub(crate) fn swift_tool(&self, name: &str, missing: WorkspaceError) -> Result<PathBuf> {
        let Some(source) = self.support_dir.as_ref().map(|dir| dir.join(format!("{name}.swift"))).filter(|s| s.is_file()) else {
            return Err(missing.into());
        };
        let tag = digest(&std::fs::read(&source)?)[..16].to_owned();
        // The app ships it precompiled for this very source (first-install review, 2026-11-26: a
        // Mac without Apple's command line tools has only a swiftc stub, so no page could be checked).
        let shipped = source.with_file_name(format!("bin/{name}-{tag}"));
        if crate::workspace::executable_file(&shipped.to_string_lossy()) {
            return Ok(shipped);
        }
        let swiftc = which("swiftc").or_else(|| Path::new("/usr/bin/swiftc").exists().then(|| "/usr/bin/swiftc".to_owned()));
        let Some(swiftc) = swiftc.filter(|path| path != "/usr/bin/swiftc" || developer_tools_installed()) else {
            return Err(missing.into());
        };
        let cache = PathBuf::from(PyPath::new(&home()).join("Library/Caches/Earendel").as_string());
        let binary = cache.join(format!("{name}-{tag}"));
        if !binary.is_file() {
            std::fs::create_dir_all(&cache)?;
            // Built under a private name and renamed: two checks compiling at once never run a
            // half-written binary.
            let partial = cache.join(format!("{name}-{tag}.{}", crate::exec::uuid4_hex()));
            let built = host::run(&[&swiftc, "-O", &source.to_string_lossy(), "-o", &partial.to_string_lossy()], None, Duration::from_secs(300));
            match built {
                Ok(output) if output.code == 0 && partial.is_file() => std::fs::rename(&partial, &binary)?,
                Ok(_) => {
                    let _ = std::fs::remove_file(&partial);
                    return Err(missing.into());
                }
                Err(HostError::Os(errno)) => return Err(Error::Os(errno)),
                Err(HostError::Value) => return Err(Error::Value),
                Err(HostError::Timeout) => return Err(Error::Timeout),
            }
        }
        Ok(binary)
    }

    /// `async observe_app(seconds, keys, cancel_event, screen, screen_after)`: run the built window
    /// app on the real screen for `seconds` with the SDK probe, which records what every frame
    /// draws (texts, rectangles) and delivers `keys` at given times. Returns the recorded frames so
    /// the developer can see its own window (2026-10-20: an app showed a constant 100 and nothing
    /// in the loop could notice). `None` arguments are values of the wrong type.
    pub fn observe_app(
        &mut self,
        seconds: Option<Number>,
        keys: Option<&str>,
        cancel: Option<&Event>,
        screen: Option<&str>,
        screen_after: Option<&str>,
    ) -> Result<Value> {
        let Some(seconds) = seconds.filter(|s| (2.0..=20.0).contains(&s.value())) else {
            return Ok(base("invalid_seconds"));
        };
        let key_pattern = pycompat::pyre!(
            r"(|[A-Za-z0-9]{1,8}@\d{1,2}(\.\d)?(,[A-Za-z0-9]{1,8}@\d{1,2}(\.\d)?){0,9})"
        );
        let Some(keys) = keys.filter(|k| key_pattern.is_fullmatch(k)) else {
            return Ok(base("invalid_keys"));
        };
        const COLORS: &str = r"[0-9A-Fa-f]{6}(,[0-9A-Fa-f]{6}){0,11}";
        let screen_pattern = pycompat::pyre!(&format!("(|{COLORS})"));
        let Some(screen) = screen.filter(|s| screen_pattern.is_fullmatch(s)) else {
            return Ok(base("invalid_screen"));
        };
        let after_pattern = pycompat::pyre!(&format!(r"(|\d{{1,2}}(\.\d)?:{COLORS})"));
        let Some(screen_after) = screen_after
            .filter(|s| after_pattern.is_fullmatch(s) && (s.is_empty() || !screen.is_empty()))
        else {
            return Ok(base("invalid_screen_after"));
        };
        if self.tool_path("sandbox-exec").is_none() {
            return Ok(base("sandbox_unavailable"));
        }
        if self.begin(true).is_none() {
            return Ok(base("workspace_busy"));
        }
        let name = uuid4_hex();
        let private = PathBuf::from(self.path_of(&format!(".earendel-tmp/{name}")));
        let result = self.observe(&name, &private, seconds, keys, cancel, screen, screen_after);
        let _ = std::fs::remove_dir_all(&private);
        self.end();
        match result {
            Ok(value) => Ok(value),
            Err(Error::Workspace(error)) => Ok(base(error.code())),
            Err(Error::Os(_)) => Ok(base("workspace_io_error")),
            Err(error) => Err(error),
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn observe(
        &mut self,
        name: &str,
        private: &Path,
        seconds: Number,
        keys: &str,
        cancel: Option<&Event>,
        screen: &str,
        screen_after: &str,
    ) -> Result<Value> {
        self.root.mkdir(&format!(".earendel-tmp/{name}"))?;
        let before = self.source_hashes()?;
        let (commands, _) = self.commands_for(CheckProfile::LaunchGui.as_str(), "")?;
        if !self.probe(private, false, true, false, false)? {
            return Ok(base("sandbox_probe_failed"));
        }
        let step = private.join("observe");
        mkdir(&step)?;
        // Opened from the Finder the app starts in "/": here it starts in an empty folder of its
        // own, and what it leaves there is data no later run can find (2026-10-29 S4).
        let working = step.join("cwd");
        mkdir(&working)?;
        let log = step.join("probe.jsonl");
        let mut fixture = None;
        if !screen.is_empty() {
            let tool = self.screen_pattern_tool()?.to_string_lossy().into_owned();
            let mut argv = vec![tool, seconds.plus(4), screen.to_owned()];
            if let Some((at, after)) = screen_after.split_once(':') {
                let at: f64 = pycompat::text::strip(at).parse().unwrap_or(0.0);
                argv.push(pycompat::json::float_repr(at + 1.5, true));
                argv.push(after.to_owned());
            }
            let argv: Vec<&str> = argv.iter().map(String::as_str).collect();
            fixture = Some(Detached::spawn(&argv).map_err(|error| match error {
                HostError::Os(errno) => Error::Os(errno),
                _ => Error::Value,
            })?);
            // `await asyncio.sleep(1.5)`
            std::thread::sleep(Duration::from_millis(1500));
        }
        let policy = self.policy_text(
            &step,
            &Options {
                gui: true,
                writes: Writes::Private,
                screen_capture: true,
                ..Options::default()
            },
        )?;
        let mut request = Request::new(commands[0].clone(), policy, &step, seconds.value() + 15.0);
        request.cancel = self.stop_events(cancel);
        request.cwd = Some(working.clone());
        request.probe_env = vec![
            ("EARENDEL_PROBE".into(), log.to_string_lossy().into_owned()),
            ("EARENDEL_PROBE_SECONDS".into(), seconds.plus(0)),
            ("EARENDEL_PROBE_KEYS".into(), keys.to_owned()),
        ];
        let result = self.execute(request);
        if let Some(fixture) = fixture.as_mut() {
            fixture.stop();
        }
        let result = result?;
        let (frames, captures) = probe_lines(&probe_log(&log));
        if self.source_hashes()? != before {
            self.invalidate_artifacts();
            return Ok(base("sources_changed"));
        }
        for relative in self.verified.keys().cloned().collect::<Vec<_>>() {
            self.check_artifact(&relative, false)?;
        }
        let mut answer = json!({"ok": !frames.is_empty(), "frames": frames, "captures": captures, "exit_code": result.exit_code,
            "timed_out": result.timed_out, "stderr": pycompat::text::tail(&result.stderr, 2000)});
        if answer["frames"].as_array().is_some_and(Vec::is_empty) {
            answer["reason"] = json!("no_frames");
        }
        if let Some(names) = crate::runs::left_behind(&working) {
            answer["working_directory_writes"] = json!(names);
        }
        Ok(answer)
    }
}

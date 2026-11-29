//! SBPL policy text: `Workspace._policy`, `_shell_policy`, `_migration_policy` and `_quote`.
//!
//! The text must be byte-identical to the Python implementation (goldens in
//! `tests/rust_port/goldens/sbpl/`): any difference changes what a sandboxed program may do.

use std::fmt::Write as _;

use crate::sweep::py_realpath;
use crate::WorkspaceError;

/// `SHELL_COMMAND[0]`: the shell interpreter (zsh in sh emulation; macOS /bin/sh writes
/// here-documents to /tmp, LEARNINGS 2026-10-25).
pub const SHELL_INTERPRETER: &str = "/bin/zsh";

/// `_quote(value)`: SBPL string literals share the JSON string escaping required by our paths
/// (`json.dumps(str(value), ensure_ascii=True)`).
pub fn quote(value: &str) -> String {
    let mut out = String::with_capacity(value.len() + 2);
    out.push('"');
    for c in value.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{8}' => out.push_str("\\b"),
            '\u{c}' => out.push_str("\\f"),
            ' '..='~' => out.push(c),
            _ => {
                let mut units = [0u16; 2];
                for unit in c.encode_utf16(&mut units) {
                    let _ = write!(out, "\\u{unit:04x}");
                }
            }
        }
    }
    out.push('"');
    out
}

/// `str(pathlib.PurePosixPath(value))`, and `/` and `.parent` on it: enough of pathlib to build
/// the same strings Python builds from `self.root`, tool paths and `private`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PyPath {
    /// "", "/" or "//" (POSIX keeps exactly two leading slashes, collapses three or more).
    anchor: &'static str,
    parts: Vec<String>,
}

impl PyPath {
    pub fn new(value: &str) -> PyPath {
        let anchor = if value.starts_with("//") && !value.starts_with("///") {
            "//"
        } else if value.starts_with('/') {
            "/"
        } else {
            ""
        };
        PyPath {
            anchor,
            parts: Self::split(value),
        }
    }

    fn split(value: &str) -> Vec<String> {
        value
            .split('/')
            .filter(|piece| !piece.is_empty() && *piece != ".")
            .map(str::to_owned)
            .collect()
    }

    /// `self / other` for a relative `other`.
    pub fn join(&self, other: &str) -> PyPath {
        let mut joined = self.clone();
        joined.parts.extend(Self::split(other));
        joined
    }

    /// `.parent`: the logical parent; the anchor (or ".") is its own parent.
    pub fn parent(&self) -> PyPath {
        let mut parent = self.clone();
        parent.parts.pop();
        parent
    }

    pub fn as_string(&self) -> String {
        if self.anchor.is_empty() && self.parts.is_empty() {
            return ".".to_owned();
        }
        format!("{}{}", self.anchor, self.parts.join("/"))
    }
}

/// `Workspace._tools`, in its insertion order (it decides the `process-exec` literal order).
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Tools {
    pub python: String,
    pub rustc: Option<String>,
    pub cargo: Option<String>,
    pub node: Option<String>,
    pub sandbox_exec: Option<String>,
    pub clang: Option<String>,
    pub ffmpeg: Option<String>,
    pub ffprobe: Option<String>,
}

impl Tools {
    /// `self._tools.items()`, with Python truthiness (`None` and `''` are absent).
    pub fn items(&self) -> Vec<(&'static str, Option<&str>)> {
        fn present(value: &Option<String>) -> Option<&str> {
            value.as_deref().filter(|path| !path.is_empty())
        }
        vec![
            (
                "python",
                Some(self.python.as_str()).filter(|path| !path.is_empty()),
            ),
            ("rustc", present(&self.rustc)),
            ("cargo", present(&self.cargo)),
            ("node", present(&self.node)),
            ("sandbox-exec", present(&self.sandbox_exec)),
            ("clang", present(&self.clang)),
            ("ffmpeg", present(&self.ffmpeg)),
            ("ffprobe", present(&self.ffprobe)),
        ]
    }
}

/// What `_policy` reads from the workspace: its root, its tools and the live loopback leases.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Host {
    /// `str(self.root)`: resolved, absolute.
    pub root: String,
    pub tools: Tools,
    /// The ports of `_lease_snapshot()`, in its (sorted) row order.
    pub lease_ports: Vec<u16>,
}

/// `writes=`: where a sandboxed program may write.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum Writes {
    /// The whole workspace (`'workspace'`, the default).
    #[default]
    Workspace,
    /// Only the run's private directory (`'private'`, observe_app).
    Private,
    /// `build/` and the private directory (`'build'`, run_command and run_shell); Python's
    /// final `else` branch, so any other value behaves like this one.
    Build,
    /// The whole project and the private directory, and exec of what the project holds: a job's
    /// commands in the protected terminal ([`crate::terminal`]). The host's `.earendel` stays
    /// closed by the denial every policy carries.
    Project,
}

/// The keyword arguments of `_policy`.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Options {
    pub loopback: bool,
    pub gui: bool,
    pub compiler: bool,
    pub children: bool,
    pub writes: Writes,
    pub screen_capture: bool,
    /// `test_ports`; typed callers cannot pass `'40001'` or `True`: the JSON boundary must refuse
    /// non-integers (and booleans) with `invalid_test_ports` before calling this.
    pub test_ports: Vec<i64>,
}

const READS: &[&str] = &[
    "/System/Library",
    "/usr/lib",
    "/usr/bin",
    "/usr/share",
    "/usr/libexec",
    "/Library/Developer",
    "/Library/Fonts",
    "/Library/Frameworks",
    "/Applications/Xcode.app",
    "/opt/homebrew/Cellar",
    "/opt/homebrew/opt",
    "/opt/homebrew/lib",
    "/opt/homebrew/bin",
    "/opt/homebrew/Frameworks",
    "/private/etc/ssl",
];

/// Reads the Rust host adds to every policy, each as a line of its own after the read rule (the
/// SBPL goldens remove exactly these): mime.types, because pip (ensurepip, `pip install`) runs
/// mimetypes.init(), which sees the file (metadata is readable) and then may not read it, an OSError
/// that aborted every install (librerie-offline, 2026-11-25); and the curated offline libraries,
/// read and never written (outside every write rule); and the CA files of Homebrew's OpenSSL
/// (`/opt/homebrew/etc/openssl@N/cert.pem` and `certs/`, linking into `ca-certificates`), which a tool
/// linked to it (Homebrew's Node, so npm) checks every certificate against: unreadable, npm failed with
/// UNABLE_TO_GET_ISSUER_CERT_LOCALLY (check of 7d24670d). Public certificates only: OpenSSL's
/// `private/` folder and its configuration stay closed.
pub fn read_additions() -> Vec<String> {
    let mut lines = vec![
        "(allow file-read* (literal \"/private/etc/apache2/mime.types\"))".to_owned(),
        "(allow file-read* (subpath \"/opt/homebrew/etc/ca-certificates\") (regex #\"^/opt/homebrew/etc/openssl[^/]*/(cert\\.pem|certs(/.*)?)$\"))".to_owned(),
    ];
    if let Some(packages) = crate::toolchains::offline_packages() {
        lines.push(format!("(allow file-read* (subpath {}))", quote(&packages.to_string_lossy())));
    }
    lines
}
const EXTRA_EXECUTABLES: &[&str] = &[
    "/usr/bin/clang",
    "/usr/bin/cc",
    "/usr/bin/ld",
    "/usr/bin/xcrun",
    "/usr/bin/codesign",
];
const GUI_SERVICES: &[&str] = &[
    "com.apple.windowserver.active",
    "com.apple.windowserver",
    "com.apple.cfprefsd.daemon",
    "com.apple.cfprefsd.agent",
    "com.apple.FontObjectsServer",
    "com.apple.fonts",
    "com.apple.coreservices.launchservicesd",
    "com.apple.CARenderServer",
    "com.apple.windowmanager.server",
    "com.apple.tccd.system",
];

fn network_lines(lines: &mut Vec<String>, port: impl std::fmt::Display) {
    let endpoint = format!("localhost:{port}");
    lines.push(format!(
        "(allow network-inbound (local tcp {}))",
        quote(&endpoint)
    ));
    lines.push(format!(
        "(allow network-outbound (remote tcp {}))",
        quote(&endpoint)
    ));
}

/// D10 (H1, stricter than Python): a program may not rename, replace or write `.earendel-tmp`
/// itself or anything under `.earendel-tmp/data-stages`. The stage-read denial is path based, so
/// a rename of either folder (rename needs only write access to the source) used to move the
/// retained copies of the person's database out from under it (security review H1, measured).
/// Creating the stage folder (a directory or a symlink the program owns) is refused too.
pub fn stage_write_denial(root: &str) -> String {
    let root = PyPath::new(root);
    format!(
        "(deny file-write* (literal {}) (subpath {}))",
        quote(&root.join(".earendel-tmp").as_string()),
        quote(&root.join(".earendel-tmp/data-stages").as_string())
    )
}

/// The prefix of every run marker (see [`run_marker`]).
pub const RUN_MARKER_PREFIX: &str = "com.formray.earendel.run.";

/// D10 (M1): the Mach service name only the profile written for `private` may look up. No such
/// service exists and the profiles never allow registering one, so the rule grants nothing; it
/// makes this run's processes recognisable by their sandbox alone ([`crate::sweep::sweep_marker`]),
/// wherever they stand and whatever they run. Derived from the private directory, which is
/// unique per run (its `home`/`tmp` are created exclusively), so the goldens stay deterministic.
pub fn run_marker(private: &str) -> String {
    use sha2::{Digest, Sha256};
    let digest = Sha256::digest(PyPath::new(private).as_string().as_bytes());
    let hex: String = digest[..16].iter().map(|b| format!("{b:02x}")).collect();
    format!("{RUN_MARKER_PREFIX}{hex}")
}

/// The marker rule of a profile for `private`.
pub fn run_marker_line(private: &str) -> String {
    format!(
        "(allow mach-lookup (global-name {}))",
        quote(&run_marker(private))
    )
}

/// The marker a policy text names, if any (the sweep's key; host-built policies always have one).
pub fn policy_marker(policy: &str) -> Option<String> {
    policy.split('\n').find_map(|line| {
        let rest = line
            .strip_prefix("(allow mach-lookup (global-name \"")?
            .strip_suffix("\"))")?;
        (rest.starts_with(RUN_MARKER_PREFIX)
            && rest.len() == RUN_MARKER_PREFIX.len() + 32
            && rest[RUN_MARKER_PREFIX.len()..]
                .bytes()
                .all(|b| b.is_ascii_hexdigit()))
        .then(|| rest.to_owned())
    })
}

/// Every line D10 adds to Python's `_policy` text, in order, after the stage-read denial. The
/// golden test removes exactly these from the Rust text and compares the rest with Python's.
pub fn d10_lines(root: &str, private: &str) -> Vec<String> {
    vec![stage_write_denial(root), run_marker_line(private)]
}

/// `Workspace._policy(private, loopback, gui, compiler, children, writes, screen_capture, test_ports)`.
pub fn policy(host: &Host, private: &str, options: &Options) -> Result<String, WorkspaceError> {
    if !options
        .test_ports
        .iter()
        .all(|port| 0 < *port && *port < 65536)
    {
        return Err(WorkspaceError::InvalidTestPorts);
    }
    let root = PyPath::new(&host.root);
    let private = PyPath::new(private).as_string();
    let python_home = PyPath::new(&host.tools.python)
        .parent()
        .parent()
        .as_string();
    let mut reads: Vec<String> = READS.iter().map(|path| (*path).to_owned()).collect();
    reads.push(root.as_string());
    reads.push(python_home.clone());
    for (name, path) in host.tools.items() {
        if name == "rustc" || name == "cargo" {
            if let Some(path) = path {
                reads.push(PyPath::new(path).parent().parent().as_string());
            }
        }
    }
    // M2: a tool of the offline toolchain pack lives outside READS. Only a tool inside the pack
    // widens reads, and only to its own top folder in the pack (never a home found on PATH);
    // without a pack the text stays equal to Python's.
    let pack = py_realpath(&crate::toolchains::pack_dir().to_string_lossy());
    for (name, path) in host.tools.items() {
        if let (true, Some(path)) = (["node", "ffmpeg", "ffprobe"].contains(&name), path) {
            if let Some(home) = crate::toolchains::pack_read(path, &pack) {
                if !reads.contains(&home) {
                    reads.push(home);
                }
            }
        }
    }
    let mut executable: Vec<&str> = host
        .tools
        .items()
        .into_iter()
        .filter(|(name, _)| *name != "sandbox-exec")
        .filter_map(|(_, path)| path)
        .collect();
    executable.extend_from_slice(EXTRA_EXECUTABLES);
    let literals = |paths: &[&str]| {
        paths
            .iter()
            .map(|path| format!("(literal {})", quote(path)))
            .collect::<Vec<_>>()
            .join(" ")
    };
    let subpaths = |paths: &[String]| {
        paths
            .iter()
            .map(|path| format!("(subpath {})", quote(path)))
            .collect::<Vec<_>>()
            .join(" ")
    };
    let build = root.join("build").as_string();
    let mut lines: Vec<String> = vec![
        "(version 1)".into(),
        "(deny default)".into(),
        "(deny process-info-setcontrol)".into(),
        format!(
            "(allow process-exec {} (subpath {}) (subpath {}) (subpath \"/Applications/Xcode.app\"))",
            literals(&executable),
            quote(&build),
            quote(&python_home)
        ),
        "(allow sysctl-read)".into(),
        "(allow file-read-metadata)".into(),
        format!(
            "(allow file-read* {} (literal \"/\") (literal \"/dev/null\") (literal \"/dev/random\") (literal \"/dev/urandom\"))",
            subpaths(&reads)
        ),
    ];
    lines.extend(read_additions());
    lines.extend([
        match options.writes {
            Writes::Workspace => format!("(allow file-write* (subpath {}) (literal \"/dev/null\"))", quote(&root.as_string())),
            Writes::Private => format!("(allow file-write* (subpath {}) (literal \"/dev/null\"))", quote(&private)),
            Writes::Build => format!(
                "(allow file-write* (subpath {}) (subpath {}) (literal \"/dev/null\"))\n{}",
                quote(&build),
                quote(&private),
                build_write_additions(&root.as_string()).join("\n")
            ),
            Writes::Project => format!(
                "(allow file-write* (subpath {0}) (subpath {1}) (literal \"/dev/null\"))\n(allow process-exec (subpath {0}))",
                quote(&root.as_string()),
                quote(&private)
            ),
        },
        format!("(deny file-write* (subpath {}))", quote(&root.join(".earendel").as_string())),
        format!("(deny file-read* (subpath {}))", quote(&root.join(".earendel/data").as_string())),
        format!("(deny file-read* (subpath {}))", quote(&root.join(".earendel-tmp/data-stages").as_string())),
    ]);
    lines.extend(d10_lines(&host.root, &private));
    if options.compiler || options.children {
        lines.push("(allow process-fork)".into());
    }
    if options.children {
        // A test may start the real program (a server) and must be able to stop it; signals
        // reach only the run's own children, never another process (measured 2026-10-20).
        lines.push("(allow signal (target children))".into());
    }
    if options.loopback {
        for port in &host.lease_ports {
            network_lines(&mut lines, port);
        }
    }
    for port in &options.test_ports {
        network_lines(&mut lines, port);
    }
    if options.gui {
        let mut services: Vec<&str> = GUI_SERVICES.to_vec();
        if options.screen_capture {
            // Only for observe_app, so the developer can try an app that watches the screen
            // (the SDK's capture_screen). Bisected 2026-10-20 on macOS 27 as the minimum.
            // macOS does not ask again: the sandboxed child inherits the Screen Recording
            // grant of the responsible host app. Network stays denied and writes are limited
            // to the run's private directory, so captured pixels can only reach the probe log.
            services.push("com.apple.replayd");
            lines.push(
                "(allow iokit-open (iokit-user-client-class \"IOSurfaceRootUserClient\"))".into(),
            );
        }
        lines.push(format!(
            "(allow mach-lookup {})",
            services
                .iter()
                .map(|s| format!("(global-name {})", quote(s)))
                .collect::<Vec<_>>()
                .join(" ")
        ));
        // Own AX server registration lets the host inspect this app. Cross-process
        // AX lookups remain denied, even when host responsibility conveys TCC trust.
        lines.push("(allow mach-register (local-name \"com.apple.axserver\"))".into());
        lines.push("(deny appleevent-send)".into());
    }
    Ok(lines.join("\n"))
}

/// What a command may change in the project outside build/ (collaudo 2026-11-26: `mkdir tests`
/// and `chmod +x backup.sh` were refused): create a folder whose name a source listing admits, and
/// change the mode of a project file or folder (the host repairs a mode that locks it out, see
/// `Workspace::repair_modes`), and run a project script made executable (`./backup.sh`, as `bash
/// backup.sh` already could; the project can hold no binary of its own outside build/). Files still change only through write_file: a binary, a node_modules/
/// or a data file at the root would make every source listing fail.
pub fn build_write_additions(root: &str) -> Vec<String> {
    let insensitive = |name: &str| -> String {
        name.chars()
            .map(|c| match c {
                c if c.is_ascii_alphabetic() => format!("[{}{}]", c.to_ascii_lowercase(), c.to_ascii_uppercase()),
                '.' => "[.]".to_owned(),
                c => c.to_string(),
            })
            .collect()
    };
    let internal: Vec<String> = crate::paths::INTERNAL.iter().map(|n| insensitive(n)).collect();
    let secret: Vec<String> = crate::paths::SECRET_NAMES.iter().map(|n| insensitive(n)).collect();
    let suffixes: Vec<String> = crate::paths::SECRET_SUFFIXES.iter().map(|n| insensitive(n)).collect();
    let refused = format!(
        "/([.][^/]*|({})|({})([.][^/]*)?|[^/]*({}))$",
        internal.join("|"),
        secret.join("|"),
        suffixes.join("|")
    );
    vec![
        // and none `parts` refuses: a `:` or `\` in the name, a path past 240 characters (the
        // engine has no counted repetition, so the limit is written out as dots).
        format!(
            "(allow file-write-create (require-all (vnode-type DIRECTORY) (subpath {}) (require-not (regex #\"{refused}\")) (require-not (regex #\"/[^/]*[:\\\\][^/]*$\")) (require-not (regex #\"^{}\"))))",
            quote(root),
            ".".repeat(root.chars().count() + 1 + 241)
        ),
        format!("(allow file-write-mode (require-all (subpath {}) (require-not (subpath {}))))", quote(root), quote(&format!("{root}/.earendel-tmp"))),
        format!("(allow process-exec (subpath {}))", quote(root)),
    ]
}

/// `Workspace._shell_policy(private, programs, test_ports)`: run_command's sandbox plus `/bin`
/// reads and exec of the shell and exactly the PATH programs (their real paths).
pub fn shell_policy<S: AsRef<str>>(
    host: &Host,
    private: &str,
    programs: &[S],
    test_ports: &[i64],
) -> Result<String, WorkspaceError> {
    let options = Options {
        children: true,
        writes: Writes::Build,
        test_ports: test_ports.to_vec(),
        ..Options::default()
    };
    let mut allowed: Vec<&str> = programs.iter().map(AsRef::as_ref).collect();
    allowed.push(SHELL_INTERPRETER);
    allowed.sort_unstable();
    allowed.dedup();
    // npm and npx are scripts of npm's own package beside node (nvm, the official tarball): that one
    // package folder is read, nothing else of node's prefix (librerie-offline, 2026-11-25).
    let npm_reads: String = allowed
        .iter()
        .filter_map(|path| {
            let package = path.strip_suffix("/bin/npm-cli.js").or_else(|| path.strip_suffix("/bin/npx-cli.js"))?;
            package.ends_with("/node_modules/npm").then(|| format!(" (subpath {})", quote(package)))
        })
        .collect::<std::collections::BTreeSet<_>>()
        .into_iter()
        .collect();
    Ok([
        policy(host, private, &options)?,
        format!("(allow file-read* (subpath \"/bin\"){npm_reads})"),
        format!(
            "(allow process-exec {})",
            allowed
                .iter()
                .map(|path| format!("(literal {})", quote(path)))
                .collect::<Vec<_>>()
                .join(" ")
        ),
    ]
    .join("\n"))
}

/// `Workspace._migration_policy(migration)`: the default policy with every write rule and the
/// stage-read denial replaced by writes to the migration directory only, the SQL file itself
/// read-only, and no other `.earendel-tmp` read.
pub fn migration_policy(host: &Host, directory: &str, sql: &str) -> Result<String, WorkspaceError> {
    let root = PyPath::new(&host.root);
    let directory = PyPath::new(directory).as_string();
    let sql = PyPath::new(sql).as_string();
    let base = policy(host, &directory, &Options::default())?;
    let stage_denial = format!(
        "(deny file-read* (subpath {}))",
        quote(&root.join(".earendel-tmp/data-stages").as_string())
    );
    // D10 (H1): the migration writes inside its own stage, so the stage-write denial goes with
    // the stage-read denial; its writes stay limited to `directory` below.
    let stage_write_denial = stage_write_denial(&host.root);
    // `.splitlines()`: `quote` escapes every character Python splits lines on except "\n".
    let mut lines: Vec<String> = base
        .split('\n')
        .filter(|line| {
            !line.starts_with("(allow file-write*")
                && *line != stage_denial
                && *line != stage_write_denial
        })
        .map(str::to_owned)
        .collect();
    lines.push(format!(
        "(allow file-write* (subpath {}) (literal \"/dev/null\"))",
        quote(&directory)
    ));
    lines.push(format!("(deny file-write* (literal {}))", quote(&sql)));
    lines.push(format!(
        "(deny file-read* (require-all (subpath {}) (require-not (subpath {}))))",
        quote(&root.join(".earendel-tmp").as_string()),
        quote(&directory)
    ));
    Ok(lines.join("\n"))
}

/// The rules that let a migration stage run the host's migration runner (the Rust store's
/// `earendel-migrate`, `Migration::argv()[0]`), and nothing else: exec and read of that one file,
/// by its exact path. Python's runner is a script run by the interpreter the profile already
/// allows; the Rust runner is a binary beside the host, outside every allowed subpath.
pub fn runner_lines(runner: &str) -> Vec<String> {
    let runner = quote(&PyPath::new(runner).as_string());
    vec![
        format!("(allow process-exec (literal {runner}))"),
        format!("(allow file-read* (literal {runner}))"),
    ]
}

/// [`migration_policy`] plus [`runner_lines`] for `runner`: an absolute path outside the
/// workspace (inside it a program could replace the file the host then runs; it stays denied).
/// `None`, a relative path or a path in the workspace gives exactly [`migration_policy`].
pub fn migration_policy_with_runner(
    host: &Host,
    directory: &str,
    sql: &str,
    runner: Option<&str>,
) -> Result<String, WorkspaceError> {
    let mut text = migration_policy(host, directory, sql)?;
    let root = PyPath::new(&host.root).as_string();
    let outside = |path: &str| {
        let path = PyPath::new(path).as_string();
        path.starts_with('/')
            && path != root
            && !path.starts_with(&format!("{}/", root.trim_end_matches('/')))
    };
    if let Some(runner) = runner.filter(|r| outside(r)) {
        for line in runner_lines(runner) {
            text.push('\n');
            text.push_str(&line);
        }
    }
    Ok(text)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn host() -> Host {
        Host {
            root: "/w/project".into(),
            tools: Tools {
                python: "/py/bin/python3".into(),
                ..Tools::default()
            },
            lease_ports: vec![],
        }
    }

    /// M2 (2026-10-29): node and ffmpeg from the offline toolchain pack live outside the system
    /// read roots, so their install folder must be readable; Homebrew's already is, and its policy
    /// text stays byte-identical to the Python golden.
    #[test]
    fn tools_outside_the_read_roots_have_their_install_folder_readable() {
        let private = "/w/project/.earendel-tmp/policy";
        let pack = py_realpath(&crate::toolchains::pack_dir().to_string_lossy());
        let mut packed = host();
        packed.tools.node = Some(format!("{pack}/node/bin/node"));
        packed.tools.ffmpeg = Some(format!("{pack}/ffmpeg/bin/ffmpeg"));
        packed.tools.ffprobe = Some(format!("{pack}/ffmpeg/bin/ffprobe"));
        packed.tools.rustc = Some(format!("{pack}/rust/bin/rustc"));
        let text = policy(&packed, private, &Options::default()).unwrap();
        let reads = text.lines().find(|line| line.starts_with("(allow file-read* ")).unwrap();
        for home in ["node", "ffmpeg", "rust"] {
            assert_eq!(reads.matches(&format!("(subpath \"{pack}/{home}\")")).count(), 1, "{home}: {reads}");
        }
        // A node found on PATH outside the pack (here in a home folder) widens nothing.
        let mut stray = host();
        stray.tools.node = Some("/Users/someone/bin/node".into());
        let text = policy(&stray, private, &Options::default()).unwrap();
        assert!(!text.contains("(subpath \"/Users/someone\")"), "{text}");
        let mut brew = host();
        brew.tools.node = Some("/opt/homebrew/Cellar/node/26.13.0/bin/node".into());
        brew.tools.ffmpeg = Some("/opt/homebrew/Cellar/ffmpeg/9.0.2_1/bin/ffmpeg".into());
        let text = policy(&brew, private, &Options::default()).unwrap();
        assert!(!text.contains("(subpath \"/opt/homebrew/Cellar/node"), "{text}");
        assert!(!text.contains("(subpath \"/opt/homebrew/Cellar/ffmpeg"), "{text}");
    }

    /// tests/test_sandbox_test_ports.py::LeasedTestPortsTests::test_policy_names_only_the_exact_leased_ports
    #[test]
    fn policy_names_only_the_exact_leased_ports() {
        let private = "/w/project/.earendel-tmp/policy";
        let text = policy(
            &host(),
            private,
            &Options {
                test_ports: vec![40001, 40002],
                ..Options::default()
            },
        )
        .unwrap();
        let network: Vec<&str> = text
            .lines()
            .filter(|line| line.contains("network"))
            .collect();
        assert_eq!(
            network,
            [
                "(allow network-inbound (local tcp \"localhost:40001\"))",
                "(allow network-outbound (remote tcp \"localhost:40001\"))",
                "(allow network-inbound (local tcp \"localhost:40002\"))",
                "(allow network-outbound (remote tcp \"localhost:40002\"))",
            ]
        );
        assert!(!policy(&host(), private, &Options::default())
            .unwrap()
            .contains("network"));
        for invalid in [0, 70000, -1, 65536] {
            let options = Options {
                test_ports: vec![invalid],
                ..Options::default()
            };
            assert_eq!(
                policy(&host(), private, &options),
                Err(WorkspaceError::InvalidTestPorts)
            );
        }
    }

    /// tests/test_developer_workspace.py::FileSafety::test_gui_services_do_not_grant_cross_app_access_or_other_profiles
    #[test]
    fn gui_services_do_not_grant_cross_app_access_or_other_profiles() {
        let private = "/w/project/.earendel-tmp/test";
        let gui = policy(
            &host(),
            private,
            &Options {
                gui: true,
                ..Options::default()
            },
        )
        .unwrap();
        let plain = policy(&host(), private, &Options::default()).unwrap();
        let compiler = policy(
            &host(),
            private,
            &Options {
                compiler: true,
                ..Options::default()
            },
        )
        .unwrap();
        for service in [
            "com.apple.coreservices.launchservicesd",
            "com.apple.CARenderServer",
            "com.apple.windowmanager.server",
            "com.apple.tccd.system",
        ] {
            assert!(gui.contains(&format!("(global-name \"{service}\")")));
            assert!(!plain.contains(service) && !compiler.contains(service));
        }
        assert!(gui.contains("(allow mach-register (local-name \"com.apple.axserver\"))"));
        assert!(gui.contains("(deny appleevent-send)"));
        for absent in [
            "(global-name \"com.apple.axserver\")",
            "com.apple.coreservices.appleevents",
            "com.apple.hiservices-xpcservice",
            "(allow process-info-setcontrol",
            "(allow process-fork)",
        ] {
            assert!(!gui.contains(absent), "{absent}");
        }
    }

    #[test]
    fn quote_matches_json_ensure_ascii() {
        assert_eq!(
            quote("a\"b\\c\n\u{1}\u{7f}\u{e8}\u{1F600}"),
            "\"a\\\"b\\\\c\\n\\u0001\\u007f\\u00e8\\ud83d\\ude00\""
        );
    }

    #[test]
    fn pathlib_strings() {
        assert_eq!(PyPath::new("/a//b/./c/").as_string(), "/a/b/c");
        assert_eq!(PyPath::new("//a").as_string(), "//a");
        assert_eq!(PyPath::new("///a").as_string(), "/a");
        assert_eq!(PyPath::new("/a").parent().parent().as_string(), "/");
        assert_eq!(PyPath::new("").as_string(), ".");
        assert_eq!(PyPath::new("/").join("build").as_string(), "/build");
    }
}

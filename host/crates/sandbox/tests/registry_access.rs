//! Package downloads from a job's terminal (founder, 2026-11-29: the model runs offline; tools may
//! download what they need from official sources). In the protected terminal pip, npm and cargo
//! reach their registries through the host's allow-listing proxy on loopback; every other host stays
//! closed (refused by the proxy), a program's own socket to the internet is still stopped by the
//! sandbox, and without network the offline mirror is used as before. The strict sandbox (the chat,
//! the bench, the checks of a strict job) never gets the proxy.
//!
//! The fake registry is a real HTTPS server on 127.0.0.1 named `fake.test` (the proxy's test rules
//! point that name there); the fake mirror is a wheelhouse in a temporary folder
//! (`EARENDEL_OFFLINE_PACKAGES`, set once for this test binary). The last tests use the real
//! registries and are skipped when the Mac is offline.

use earendel_sandbox::registry_proxy::{self, Proxy, Reach, Rules};
use earendel_sandbox::runs::{Input, Report};
use earendel_sandbox::terminal::Terminal;
use earendel_sandbox::workspace::{HostConfig, Workspace};
use std::collections::HashMap;
use std::io::{BufRead, BufReader};
use std::net::SocketAddr;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::OnceLock;

/// `EARENDEL_TEST_PYTHON` (another interpreter, e.g. the app's 3.12), else Homebrew's or the system's.
fn python() -> String {
    if let Some(chosen) = std::env::var_os("EARENDEL_TEST_PYTHON").filter(|v| !v.is_empty()) {
        return chosen.to_string_lossy().into_owned();
    }
    ["/opt/homebrew/bin/python3", "/usr/bin/python3"].iter().find(|p| Path::new(p).exists()).expect("python3").to_string()
}

fn scratch(name: &str) -> PathBuf {
    static NEXT: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
    let n = NEXT.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
    let dir = std::env::temp_dir().join(format!("earendel-registry-{name}-{}-{n}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    dir.canonicalize().unwrap()
}

/// A wheel of one module `name` whose VALUE is `value` (made by Python's zipfile).
fn wheel(dir: &Path, name: &str, value: &str) -> PathBuf {
    let file = dir.join(format!("{name}-1.0-py3-none-any.whl"));
    let script = r#"
import sys, zipfile, hashlib, base64
path, name, value = sys.argv[1:4]
files = {f"{name}.py": f"VALUE = {value!r}\n",
         f"{name}-1.0.dist-info/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n",
         f"{name}-1.0.dist-info/WHEEL": "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n"}
record = []
with zipfile.ZipFile(path, "w") as z:
    for n, text in files.items():
        data = text.encode()
        z.writestr(n, data)
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        record.append(f"{n},sha256={digest},{len(data)}")
    record.append(f"{name}-1.0.dist-info/RECORD,,")
    z.writestr(f"{name}-1.0.dist-info/RECORD", "\n".join(record) + "\n")
"#;
    let ok = Command::new(python()).args(["-I", "-c", script]).arg(&file).args([name, value]).status().unwrap().success();
    assert!(ok, "wheel {name}");
    file
}

/// The fake offline mirror for this binary: a wheelhouse holding `tinymirror` for this Python.
fn mirror() -> &'static PathBuf {
    static MIRROR: OnceLock<PathBuf> = OnceLock::new();
    MIRROR.get_or_init(|| {
        let dir = scratch("mirror");
        let real = earendel_sandbox::sweep::py_realpath(&python());
        let tag = earendel_sandbox::offline::python_tag(&real).expect("python tag");
        let wheels = dir.join("python").join(&tag);
        std::fs::create_dir_all(&wheels).unwrap();
        wheel(&wheels, "tinymirror", "from the mirror");
        // The copy's manifest: tinymirror for this Python, tinyregistry for another one only (the copy
        // is filled per interpreter; the job's may be another).
        std::fs::write(dir.join("manifest.json"), serde_json::json!({"python": {tag.clone(): [{"name": "tinymirror", "version": "1.0"}], "cp399": [{"name": "tinyregistry", "version": "1.0"}]}, "npm": [], "crates": []}).to_string()).unwrap();
        // Read by every workspace of this binary, set before the first one exists.
        std::env::set_var("EARENDEL_OFFLINE_PACKAGES", &dir);
        dir
    })
}

/// A real HTTPS registry on 127.0.0.1 serving `tinyregistry` (PEP 503), with a certificate for
/// `fake.test`; requests are logged to `log`.
struct FakeRegistry {
    child: Child,
    port: u16,
    cert: PathBuf,
    log: PathBuf,
    dir: PathBuf,
}

impl Drop for FakeRegistry {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
        let _ = std::fs::remove_dir_all(&self.dir);
    }
}

/// A test's project folder, removed with everything a run left in it (venvs, cargo targets).
struct Top(PathBuf);

impl Drop for Top {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn fake_registry() -> FakeRegistry {
    let dir = scratch("fake-registry");
    let files = dir.join("files");
    std::fs::create_dir_all(&files).unwrap();
    wheel(&files, "tinyregistry", "from the registry");
    let made = Command::new("/usr/bin/openssl")
        .args(["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=fake.test", "-addext", "subjectAltName=DNS:fake.test,DNS:pypi.org", "-keyout"])
        .arg(dir.join("key.pem")).arg("-out").arg(dir.join("cert.pem"))
        .stdout(Stdio::null()).stderr(Stdio::null()).status().unwrap();
    assert!(made.success(), "openssl");
    let server = r#"
import http.server, ssl, sys, os
root, log = sys.argv[1], sys.argv[2]
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        open(log, "a").write(self.path + "\n")
        if self.path.rstrip("/") == "/simple/tinyregistry":
            body = b'<a href="/files/tinyregistry-1.0-py3-none-any.whl">tinyregistry-1.0-py3-none-any.whl</a>'
            kind = "text/html"
        elif self.path == "/files/tinyregistry-1.0-py3-none-any.whl":
            body = open(os.path.join(root, "files", "tinyregistry-1.0-py3-none-any.whl"), "rb").read()
            kind = "application/octet-stream"
        else:
            self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers(); return
        self.send_response(200); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a): pass
httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(os.path.join(root, "cert.pem"), os.path.join(root, "key.pem"))
httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
print(httpd.server_address[1], flush=True)
httpd.serve_forever()
"#;
    let log = dir.join("requests.log");
    let mut child = Command::new(python()).args(["-I", "-c", server]).arg(&dir).arg(&log).stdout(Stdio::piped()).spawn().unwrap();
    let mut line = String::new();
    BufReader::new(child.stdout.take().unwrap()).read_line(&mut line).unwrap();
    let port: u16 = line.trim().parse().expect("the fake registry's port");
    FakeRegistry { child, port, cert: dir.join("cert.pem"), log, dir }
}

/// A proxy whose rules allow only `fake.test:<port>`, pointed at the fake registry on 127.0.0.1.
fn test_proxy(registry: &FakeRegistry) -> u16 {
    let addr: SocketAddr = format!("127.0.0.1:{}", registry.port).parse().unwrap();
    Proxy::start(Rules { allow: vec![("fake.test".into(), registry.port)], resolve: HashMap::from([("fake.test".into(), addr)]), private_targets: true }).unwrap().port()
}

fn project(name: &str, level: Terminal, reach: Reach) -> (Top, Workspace) {
    mirror();
    let top = scratch(name);
    let mut workspace = Workspace::new(&top.join("project"), &HostConfig { python: python(), support_dir: None }).expect("workspace");
    workspace.set_terminal(level);
    workspace.set_registries(reach);
    (Top(top), workspace)
}

fn sh(workspace: &mut Workspace, line: &str) -> Report {
    workspace.run_shell(Some(line), None, 300.0, &Input::None).unwrap()
}

#[test]
fn a_package_installs_from_a_registry_through_the_proxy() {
    let registry = fake_registry();
    let (top, mut workspace) = project("install", Terminal::Protected, Reach::Through(test_proxy(&registry)));
    std::fs::copy(&registry.cert, top.0.join("project/registry-ca.pem")).unwrap();
    // pip checks the certificate through the macOS trust store, which does not know the test's own
    // certificate authority: --cert with the legacy store makes pip trust it, the TLS still end to end.
    let line = format!(
        "python3 -m venv build/venv && pip install --quiet --use-deprecated=legacy-certs --index-url https://fake.test:{}/simple --cert registry-ca.pem tinyregistry && python3 -c 'import tinyregistry; print(tinyregistry.VALUE)'",
        registry.port
    );
    let report = sh(&mut workspace, &line);
    assert!(report.ok && report.stdout.trim_end().ends_with("from the registry"), "{report:?}");
    let asked = std::fs::read_to_string(&registry.log).unwrap_or_default();
    assert!(asked.contains("/simple/tinyregistry") && asked.contains("/files/tinyregistry-1.0-py3-none-any.whl"), "the registry was reached through the proxy: {asked}");
}

/// Item 8 of 2026-11-29: the local copy holds tinyregistry for another Python only (cp399 here). At the
/// default protected level, with the registry gate, install_package named without an ecosystem asked
/// which registry («ecosystem_needed») instead of installing; it comes from PyPI through the gate (the
/// fake registry stands in for pypi.org, its certificate trusted through the venv's pip.conf).
#[test]
fn install_package_falls_through_to_the_registry_when_the_copy_has_no_wheel_for_this_python() {
    let registry = fake_registry();
    let addr: SocketAddr = format!("127.0.0.1:{}", registry.port).parse().unwrap();
    let proxy = Proxy::start(Rules { allow: vec![("pypi.org".into(), 443)], resolve: HashMap::from([("pypi.org".into(), addr)]), private_targets: true }).unwrap().port();
    let (top, mut workspace) = project("other-python", Terminal::Protected, Reach::Through(proxy));
    let made = sh(&mut workspace, "python3 -m venv build/venv");
    assert!(made.ok, "{made:?}");
    let ca = top.0.join("project/build/venv/registry-ca.pem");
    std::fs::copy(&registry.cert, &ca).unwrap();
    std::fs::write(top.0.join("project/build/venv/pip.conf"), format!("[global]\ncert = {}\nuse-deprecated = legacy-certs\n", ca.display())).unwrap();
    let installed = workspace.install_offline("tinyregistry", "", None, 300.0).unwrap();
    assert_eq!((installed["ok"].clone(), installed["ecosystem"].clone(), installed["source"].clone()), (serde_json::json!(true), serde_json::json!("pip"), serde_json::json!("registry")), "{installed}");
    let report = sh(&mut workspace, "python3 -c 'import tinyregistry; print(tinyregistry.VALUE)'");
    assert!(report.ok && report.stdout.contains("from the registry"), "{report:?}");
    let asked = std::fs::read_to_string(&registry.log).unwrap_or_default();
    assert!(asked.contains("/simple/tinyregistry"), "PyPI (the fake) was asked through the gate: {asked}");
}

#[test]
fn a_connect_to_any_other_host_is_refused_and_says_why() {
    let registry = fake_registry();
    let (_top, mut workspace) = project("refused", Terminal::Protected, Reach::Through(test_proxy(&registry)));
    // curl follows HTTPS_PROXY like pip and npm: the proxy answers 403 for a host not on the list.
    let report = sh(&mut workspace, "curl -sS -m 20 https://example.com/ 2>&1; echo \"exit=$?\"");
    assert!(report.stdout.contains("403") && !report.stdout.contains("exit=0"), "{report:?}");
    // A program that speaks to the proxy itself gets the reason and what to do. It reads until the
    // proxy closes: one recv returns what has arrived so far, which TCP may split anywhere.
    let ask = "import os, socket\nport = int(os.environ['HTTPS_PROXY'].rsplit(':', 1)[1])\ns = socket.create_connection(('127.0.0.1', port), 5)\ns.sendall(b'CONNECT example.com:443 HTTP/1.1\\r\\n\\r\\n')\nreply = b''\nwhile chunk := s.recv(4096):\n    reply += chunk\nprint(reply.decode())\n";
    workspace.write_file("ask.py", ask).unwrap();
    let report = sh(&mut workspace, "python3 ask.py");
    assert!(report.ok && report.stdout.starts_with("HTTP/1.1 403 Forbidden by Earendel") && report.stdout.contains("pypi.org") && report.stdout.contains("say so in the delivery"), "{report:?}");
}

#[test]
fn a_program_that_opens_its_own_socket_to_the_internet_is_still_blocked() {
    let registry = fake_registry();
    let (_top, mut workspace) = project("direct", Terminal::Protected, Reach::Through(test_proxy(&registry)));
    // Straight to an address, to the fake registry's own port on this Mac (not through the proxy),
    // and to a public name: all stopped by the sandbox, whatever the proxy allows.
    let direct = format!("import socket, sys\nfor host, port in [('1.1.1.1', 443), ('127.0.0.1', {}), ('pypi.org', 443)]:\n    try:\n        socket.create_connection((host, port), 5).close(); print('reached', host)\n    except OSError as e:\n        print('blocked', host, type(e).__name__)\n", registry.port);
    workspace.write_file("direct.py", &direct).unwrap();
    let report = sh(&mut workspace, "python3 direct.py");
    assert!(report.ok, "{report:?}");
    assert!(!report.stdout.contains("reached"), "a direct socket left the sandbox: {report:?}");
    assert_eq!(report.stdout.matches("blocked").count(), 3, "{report:?}");
}

#[test]
fn without_network_the_mirror_is_used() {
    let (_top, mut workspace) = project("offline", Terminal::Protected, Reach::Offline);
    let report = sh(&mut workspace, "echo \"proxy=${HTTPS_PROXY:-none}\" && python3 -m venv build/venv && pip install --quiet tinymirror && python3 -c 'import tinymirror; print(tinymirror.VALUE)'");
    assert!(report.ok && report.stdout.starts_with("proxy=none") && report.stdout.trim_end().ends_with("from the mirror"), "{report:?}");
    // Nothing is tried on the network: a name the mirror lacks is pip's «no matching distribution».
    let missing = sh(&mut workspace, "pip install tinyregistry 2>&1");
    assert!(!missing.ok && missing.stdout.contains("No matching distribution"), "{missing:?}");
}

#[test]
fn the_strict_sandbox_never_gets_the_proxy() {
    let registry = fake_registry();
    let (_top, mut workspace) = project("strict", Terminal::Strict, Reach::Through(test_proxy(&registry)));
    let report = sh(&mut workspace, "echo \"proxy=${HTTPS_PROXY:-none} index=${PIP_NO_INDEX:-unset}\"");
    assert!(report.ok && report.stdout.trim() == "proxy=none index=1", "{report:?}");
}

// --- The real registries (skipped offline) -----------------------------------------------------

fn online() -> bool {
    let up = registry_proxy::online();
    if !up {
        eprintln!("the registries do not answer from this Mac: skipped");
    }
    up
}

/// One real pip install of a tiny package that is not in the offline mirror, from pypi.org.
#[test]
fn a_real_pip_install_reaches_pypi() {
    if !online() {
        return;
    }
    let (_top, mut workspace) = project("real-pip", Terminal::Protected, Reach::Auto);
    let report = sh(&mut workspace, "python3 -m venv build/venv && pip install --quiet six && python3 -c 'import six; print(six.__version__)'");
    assert!(report.ok && report.stdout.trim().split('.').count() >= 2, "{report:?}");
}

/// npm from registry.npmjs.org: a package that is not in the offline mirror, installed and required.
#[test]
fn a_real_npm_install_reaches_the_npm_registry() {
    if !online() {
        return;
    }
    let (_top, mut workspace) = project("real-npm", Terminal::Protected, Reach::Auto);
    if !workspace.terminal_programs().contains_key("npm") {
        eprintln!("no npm here: skipped");
        return;
    }
    workspace.write_file("pad.js", "console.log(require('left-pad')('7', 3, '0'));\n").unwrap();
    let report = sh(&mut workspace, "npm install --prefix build --no-audit --no-fund left-pad && node pad.js");
    assert!(report.ok && report.stdout.trim_end().ends_with("007"), "{report:?}");
}

/// Check of 7d24670d (scripts/check.sh): with Homebrew's Node first on PATH and HOME a fresh folder,
/// npm failed with UNABLE_TO_GET_ISSUER_CERT_LOCALLY. HOME was not the cause (a run's HOME is always a
/// private folder of the job): Homebrew's Node links Homebrew's OpenSSL, which checks certificates
/// against its own CA file (`/opt/homebrew/etc/openssl@N/cert.pem`, a link into
/// `/opt/homebrew/etc/ca-certificates`), and the job's sandbox could not read it. The CA files are
/// readable now; OpenSSL's private folder beside them stays closed. No network needed.
#[test]
fn the_ca_files_homebrew_openssl_verifies_with_are_readable_in_the_sandbox() {
    let mut files: Vec<PathBuf> = std::fs::read_dir("/opt/homebrew/etc").into_iter().flatten().flatten()
        .filter(|e| e.file_name().to_string_lossy().starts_with("openssl"))
        .map(|e| e.path().join("cert.pem"))
        .filter(|p| p.exists())
        .collect();
    files.extend([PathBuf::from("/opt/homebrew/etc/ca-certificates/cert.pem")].into_iter().filter(|p| p.exists()));
    if files.is_empty() {
        eprintln!("no Homebrew OpenSSL here: skipped");
        return;
    }
    let (_top, mut workspace) = project("ca-files", Terminal::Protected, Reach::Offline);
    for file in &files {
        let report = sh(&mut workspace, &format!("grep -c 'BEGIN CERTIFICATE' '{}'", file.display()));
        assert!(report.ok && report.stdout.trim().parse::<u32>().is_ok_and(|n| n > 50), "{}: {report:?}", file.display());
    }
    for private in std::fs::read_dir("/opt/homebrew/etc").into_iter().flatten().flatten().map(|e| e.path().join("private")).filter(|p| p.is_dir()) {
        let report = sh(&mut workspace, &format!("ls '{}'", private.display()));
        assert!(!report.ok, "{} stays closed: {report:?}", private.display());
    }
}

/// The installs from the registries as on a person's clean Mac: the test binary runs again with HOME a
/// fresh folder (only ~/.cargo and ~/.rustup linked into it, as scripts/check.sh does) and the Mac's own
/// tools first on PATH (Homebrew's Node, when there is one), for npm, pip and cargo. None of them may
/// be skipped there, and none passes by turning certificate checks off.
#[test]
fn the_real_installs_work_with_a_fresh_home() {
    if std::env::var_os("EARENDEL_REGISTRY_FRESH_HOME").is_some() || !online() {
        return;
    }
    let real = PathBuf::from(std::env::var_os("HOME").unwrap());
    let home = scratch("fresh-home");
    for tool in [".cargo", ".rustup"] {
        if real.join(tool).is_dir() {
            std::os::unix::fs::symlink(real.join(tool), home.join(tool)).unwrap();
        }
    }
    let brew = Path::new("/opt/homebrew/bin/node").exists().then_some("/opt/homebrew/bin:").unwrap_or("");
    let path = format!("{brew}{}/.cargo/bin:{}", real.display(), std::env::var("PATH").unwrap_or_default());
    for name in ["a_real_npm_install_reaches_the_npm_registry", "a_real_pip_install_reaches_pypi", "a_real_crate_from_crates_io_builds_in_the_terminal_and_in_the_checks"] {
        let ran = Command::new(std::env::current_exe().unwrap())
            .args([name, "--exact", "--nocapture", "--test-threads=1"])
            .env("HOME", &home)
            .env("PATH", &path)
            .env("CARGO_HOME", real.join(".cargo"))
            .env("RUSTUP_HOME", real.join(".rustup"))
            .env("EARENDEL_REGISTRY_FRESH_HOME", "1")
            .env_remove("NODE_EXTRA_CA_CERTS")
            .env_remove("SSL_CERT_FILE")
            .output()
            .unwrap();
        let out = format!("{}{}", String::from_utf8_lossy(&ran.stdout), String::from_utf8_lossy(&ran.stderr));
        assert!(ran.status.success() && out.contains("1 passed") && !out.contains("skipped"), "{name} with a fresh HOME:\n{out}");
    }
    let _ = std::fs::remove_dir_all(&home);
}

/// cargo from crates.io: a crate that is not in the offline mirror, built in the terminal and by the
/// cargo_build and cargo_test checks the job runs at finish.
#[test]
fn a_real_crate_from_crates_io_builds_in_the_terminal_and_in_the_checks() {
    if !online() {
        return;
    }
    let (_top, mut workspace) = project("real-cargo", Terminal::Protected, Reach::Auto);
    if workspace.tools.cargo.is_none() || workspace.tools.clang.is_none() || workspace.sdk.is_none() {
        eprintln!("no cargo, clang or SDK here: skipped");
        return;
    }
    workspace.write_file("Cargo.toml", "[package]\nname = \"dice\"\nversion = \"0.1.0\"\nedition = \"2021\"\n\n[dependencies]\noorandom = \"11\"\n").unwrap();
    workspace.write_file("src/main.rs", "fn roll(seed: u64) -> u32 { oorandom::Rand32::new(seed).rand_range(1..7) }\nfn main() { println!(\"{}\", roll(7)); }\n#[cfg(test)]\nmod tests { #[test] fn in_range() { assert!((1..7).contains(&super::roll(3))); } }\n").unwrap();
    let report = sh(&mut workspace, "cargo build --quiet && cargo run --quiet");
    assert!(report.ok && report.stdout.trim().parse::<u32>().is_ok_and(|n| (1..7).contains(&n)), "{report:?}");
    // Online, every command and check shares the project's CARGO_HOME (build/.cargo-home): the next
    // command neither downloads nor compiles the crates again.
    let again = sh(&mut workspace, "touch src/main.rs && cargo build");
    assert!(again.ok && !again.stderr.contains("Downloaded") && !again.stderr.contains("Compiling oorandom"), "{again:?}");
    let built = workspace.run("cargo_build", "", None, 600.0).unwrap();
    assert!(built.ok, "the finish check builds what the terminal built: {built:?}");
    let tested = workspace.run("cargo_test", "", None, 600.0).unwrap();
    assert!(tested.ok, "{tested:?}");
}

/// install_package at the protected level, online: a name the mirror lacks comes from its registry
/// (it answered «not in the offline mirror: nothing can be downloaded here»); with no ecosystem named
/// and no mirror row to tell, the answer asks for one. The strict level still installs only from the
/// mirror.
#[test]
fn install_package_fetches_from_the_registry_when_online() {
    if !online() {
        return;
    }
    let (_top, mut workspace) = project("install-package", Terminal::Protected, Reach::Auto);
    let installed = workspace.install_offline("six", "pip", None, 300.0).unwrap();
    assert_eq!(installed["ok"], true, "{installed}");
    assert_eq!((installed["ecosystem"].as_str(), installed["source"].as_str()), (Some("pip"), Some("registry")), "{installed}");
    let report = sh(&mut workspace, "python3 -c 'import six; print(\"six ok\")'");
    assert!(report.ok && report.stdout.contains("six ok"), "{report:?}");
    let unnamed = workspace.install_offline("six", "", None, 60.0).unwrap();
    assert_eq!(unnamed["reason"], "ecosystem_needed", "{unnamed}");
    assert!(unnamed["detail"].as_str().unwrap().contains("pip, npm or cargo"), "{unnamed}");
    let crate_line = workspace.install_offline("oorandom", "cargo", None, 60.0).unwrap();
    assert_eq!(crate_line["ok"], true, "{crate_line}");
    assert!(crate_line["detail"].as_str().unwrap().contains("crates.io") && crate_line["line"] == "oorandom = \"*\"", "{crate_line}");
    for bad in ["--index-url=https://evil.example/simple", "six; rm -rf .", ""] {
        let refused = workspace.install_offline(bad, "pip", None, 60.0).unwrap();
        assert_eq!(refused["reason"], "invalid_package_name", "{bad}: {refused}");
    }
    let (_top, mut strict) = project("install-package-strict", Terminal::Strict, Reach::Auto);
    let offline = strict.install_offline("six", "pip", None, 60.0).unwrap();
    assert_eq!(offline["reason"], "not_available_offline", "{offline}");
}

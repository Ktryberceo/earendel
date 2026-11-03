//! tests/test_sandbox_test_ports.py re-implemented against the Rust lease and policy: real
//! sockets, real `sandbox-exec`, the Python test's own programs (read from that file, unchanged).
//!
//! The lease, the policy text, `_environment` and `_execute` are the Rust code under test
//! (`earendel_sandbox::exec`).
use std::collections::BTreeSet;
use std::net::{IpAddr, Ipv4Addr, Ipv6Addr, SocketAddr};
use std::os::unix::process::ExitStatusExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use earendel_sandbox::exec::{Request, Sandbox, Sweep};

use earendel_sandbox::fsops::Root;
use earendel_sandbox::policy::{Host, Options, Tools, Writes};
use earendel_sandbox::ports::{local_addresses, LocalAddress, Role, TestPorts};
use earendel_sandbox::TEST_PORT_COUNT;
use socket2::{Domain, Socket, Type};

const SANDBOX_EXEC: &str = "/usr/bin/sandbox-exec";

/// macOS has no SOCK_CLOEXEC: socket2 sets FD_CLOEXEC with fcntl after socket(), and
/// std::process::Command does not close inherited descriptors (Python's subprocess does,
/// close_fds=True). A child spawned by another thread in that window inherits a lease socket and
/// keeps its address bound (measured: 119 of 300 children of a spawning thread inherited a socket
/// created concurrently). `Sandbox::execute` closes every descriptor but pass_fds in the child
/// (tests/fd_leak.rs); the std::process::Command helpers here are still serialized with leases.
static SPAWN: std::sync::Mutex<()> = std::sync::Mutex::new(());

fn lease() -> TestPorts {
    let _guard = SPAWN.lock().unwrap_or_else(|e| e.into_inner());
    TestPorts::lease().unwrap()
}

fn spawn(command: &mut Command) -> std::process::Child {
    let _guard = SPAWN.lock().unwrap_or_else(|e| e.into_inner());
    command.spawn().unwrap()
}

fn repo() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../../..")
        .canonicalize()
        .unwrap()
}

/// A program constant of tests/test_sandbox_test_ports.py, verbatim. They hold no backslash, so
/// the literal's source text is its value.
fn python_constant(name: &str) -> String {
    let source = std::fs::read_to_string(repo().join("tests/test_sandbox_test_ports.py")).unwrap();
    for quote in ["'''", "\"\"\""] {
        let start = format!("\n{name} = {quote}");
        if let Some(at) = source.find(&start) {
            let body = &source[at + start.len()..];
            let value = &body[..body.find(quote).unwrap()];
            assert!(
                !value.contains('\\'),
                "{name} needs Python escape processing"
            );
            return value.to_owned();
        }
    }
    panic!("{name} not found");
}

fn which(name: &str) -> Option<String> {
    let output = spawn(
        Command::new("/usr/bin/which")
            .arg(name)
            .env("PATH", "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin")
            .stdout(Stdio::piped()),
    )
    .wait_with_output()
    .ok()?;
    let path = String::from_utf8(output.stdout).ok()?.trim().to_owned();
    (output.status.success() && !path.is_empty()).then(|| {
        std::fs::canonicalize(path)
            .unwrap()
            .to_string_lossy()
            .into_owned()
    })
}

struct Project {
    _temp: PathBuf,
    root: Root,
    host: Host,
    run: u32,
}

impl Project {
    fn new() -> Project {
        let mut bytes = [0u8; 8];
        std::io::Read::read_exact(
            &mut std::fs::File::open("/dev/urandom").unwrap(),
            &mut bytes,
        )
        .unwrap();
        let name: String = bytes.iter().map(|b| format!("{b:02x}")).collect();
        let temp = std::env::temp_dir().join(format!("earendel-ports-test-{name}"));
        std::fs::create_dir(&temp).unwrap();
        let root = Root::create(&temp.join("project")).unwrap();
        for directory in [".earendel", ".earendel/history", ".earendel-tmp", "build"] {
            root.mkdir(directory).unwrap();
        }
        let python = which("python3").expect("python3");
        let tools = Tools {
            python,
            node: which("node"),
            sandbox_exec: Some(SANDBOX_EXEC.into()),
            ..Tools::default()
        };
        let host = Host {
            root: root.path().to_string_lossy().into_owned(),
            tools,
            lease_ports: vec![],
        };
        Project {
            _temp: temp,
            root,
            host,
            run: 0,
        }
    }

    fn write(&self, relative: &str, text: &str) {
        self.root
            .atomic(relative, text.as_bytes(), false, 0o600)
            .unwrap();
    }

    /// `_execute` (the Rust port): the policy for this run's private directory, the ports handed
    /// over right before spawn, the leftover sweep when children are allowed (like `run`).
    fn execute(&mut self, argv: &[String], options: &Options, ports: &mut TestPorts) -> Output {
        self.run += 1;
        let private_relative = format!(".earendel-tmp/run-{}/step-0", self.run);
        self.root
            .mkdir(&format!(".earendel-tmp/run-{}", self.run))
            .unwrap();
        self.root.mkdir(&private_relative).unwrap();
        let private = self.root.path().join(&private_relative);
        let options = Options {
            test_ports: ports.ports.iter().map(|p| i64::from(*p)).collect(),
            ..options.clone()
        };
        let sandbox = Sandbox {
            root: self.root.clone(),
            host: self.host.clone(),
            sdk: None,
            arm64: cfg!(target_arch = "aarch64"),
        };
        let text = sandbox.policy(&private, &options).unwrap();
        let mut request = Request::new(argv.to_vec(), text, &private, 120.0);
        request.sweep = if options.children {
            Sweep::Homes
        } else {
            Sweep::No
        };
        request.test_ports = Some(&mut *ports);
        let result = sandbox.execute(request).unwrap();
        ports.close();
        assert_eq!(result.reason, None, "{result:?}");
        let code = result.exit_code.expect("exit code");
        // `ExitStatus` from the wait status the return code came from.
        let status = if code >= 0 { code << 8 } else { -code };
        Output {
            status: std::process::ExitStatus::from_raw(status),
            stdout: result.stdout.into_bytes(),
            stderr: result.stderr.into_bytes(),
        }
    }

    /// The python_test profile's command (`_commands`): unittest discovery of `tests/`.
    fn python_test(&mut self) -> Output {
        let code = "import sys,unittest; sys.path.insert(0,sys.argv[1]); suite=unittest.defaultTestLoader.discover(sys.argv[2]); \
                    count=suite.countTestCases(); result=unittest.TextTestRunner(verbosity=2).run(suite); \
                    sys.exit(0 if count and result.wasSuccessful() else 1)";
        let root = self.root.path().to_string_lossy().into_owned();
        let argv = [
            self.host.tools.python.clone(),
            "-I".into(),
            "-B".into(),
            "-c".into(),
            code.into(),
            root.clone(),
            format!("{root}/tests"),
        ];
        let options = Options {
            loopback: true,
            children: true,
            ..Options::default()
        };
        let since = SystemTime::now();
        let mut ports = lease();
        let leased = ports.ports.clone();
        let output = self.execute(&argv, &options, &mut ports);
        assert_released(&leased, since);
        output
    }

    fn node_test(&mut self, file: &str) -> Option<Output> {
        let node = self.host.tools.node.clone()?;
        let help = spawn(
            Command::new(&node)
                .arg("--help")
                .stdout(Stdio::piped())
                .stderr(Stdio::null()),
        )
        .wait_with_output()
        .ok()?;
        if !String::from_utf8_lossy(&help.stdout).contains("--test-isolation") {
            return None;
        }
        let argv = [
            node,
            "--test".into(),
            "--test-isolation=none".into(),
            self.root.path().join(file).to_string_lossy().into_owned(),
        ];
        let options = Options {
            loopback: true,
            children: true,
            ..Options::default()
        };
        let since = SystemTime::now();
        let mut ports = lease();
        let leased = ports.ports.clone();
        let output = self.execute(&argv, &options, &mut ports);
        assert_released(&leased, since);
        Some(output)
    }
}

impl Drop for Project {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self._temp);
    }
}

fn text(output: &Output) -> (String, String) {
    (
        String::from_utf8_lossy(&output.stdout).into_owned(),
        String::from_utf8_lossy(&output.stderr).into_owned(),
    )
}

fn tail(value: &str) -> &str {
    &value[value.len().saturating_sub(2000)..]
}

/// `assert_released`: nothing of the run holds a leased port any more. `since` is taken before
/// the lease, so every process of the run started after it.
fn assert_released(ports: &[u16], since: SystemTime) {
    assert_released_within(ports, since, GRACE);
}

/// How long a foreign connection may keep a released port's number.
const GRACE: Duration = Duration::from_secs(10);

fn assert_released_within(ports: &[u16], since: SystemTime, grace: Duration) {
    let _exclusive = SPAWN.lock().unwrap_or_else(|e| e.into_inner());
    released(ports, since, grace);
}

/// A released lease port is an ordinary ephemeral port again: any process may get the same
/// number for its own connection at once (seen under the parallel workspace run: `::1:63395 still
/// held`, a client of another test). A port the run kept stays held, by a process started after
/// the lease (or by this test process: a lease never closed); a foreign connection ends within
/// seconds or belongs to an older process.
fn assert_released_locked(ports: &[u16], since: SystemTime) {
    released(ports, since, GRACE);
}

fn released(ports: &[u16], since: SystemTime, grace: Duration) {
    let deadline = Instant::now() + grace;
    for port in ports {
        for address in [
            IpAddr::V4(Ipv4Addr::LOCALHOST),
            IpAddr::V6(Ipv6Addr::LOCALHOST),
        ] {
            let address = SocketAddr::new(address, *port);
            loop {
                let Err(error) = reusable_bind(address) else { break };
                if Instant::now() < deadline {
                    std::thread::sleep(Duration::from_millis(100));
                    continue;
                }
                let holders = holders(*port);
                let of_the_run: Vec<&(u32, Option<SystemTime>)> = holders
                    .iter()
                    .filter(|(pid, started)| *pid == std::process::id() || started.is_none_or(|t| t >= since))
                    .collect();
                assert!(of_the_run.is_empty() && !holders.is_empty(), "{address} still held: {error}; holders {holders:?}");
                break;
            }
        }
    }
}

fn reusable_bind(address: SocketAddr) -> std::io::Result<()> {
    let socket = Socket::new(Domain::for_address(address), Type::STREAM, None)?;
    socket.set_reuse_address(true)?; // closed connections may linger
    socket.bind(&address.into())
}

/// The processes with a TCP socket on `port` and when each started (`None`: unknown, counted
/// as the run's).
fn holders(port: u16) -> Vec<(u32, Option<SystemTime>)> {
    let listing = Command::new("/usr/sbin/lsof").args(["-nP", "-t", &format!("-iTCP:{port}")]).output().expect("lsof");
    String::from_utf8_lossy(&listing.stdout)
        .lines()
        .filter_map(|line| line.trim().parse::<u32>().ok())
        .map(|pid| (pid, started(pid)))
        .collect()
}

fn started(pid: u32) -> Option<SystemTime> {
    let mut info: libc::proc_bsdinfo = unsafe { std::mem::zeroed() };
    let size = std::mem::size_of::<libc::proc_bsdinfo>() as libc::c_int;
    // SAFETY: `info` is a writable proc_bsdinfo of exactly `size` bytes.
    let got = unsafe { libc::proc_pidinfo(pid as libc::c_int, libc::PROC_PIDTBSDINFO, 0, (&mut info as *mut libc::proc_bsdinfo).cast(), size) };
    (got == size).then(|| UNIX_EPOCH + Duration::from_secs(info.pbi_start_tvsec) + Duration::from_micros(info.pbi_start_tvusec))
}

/// The release check still fails for a port the run keeps: a process started after the lease
/// holding it past the grace time.
#[test]
#[should_panic(expected = "still held")]
fn a_port_kept_by_a_process_of_the_run_is_still_a_failure() {
    struct Kill(std::process::Child);
    impl Drop for Kill {
        fn drop(&mut self) {
            let _ = self.0.kill();
            let _ = self.0.wait();
        }
    }
    // A free port, not a released lease port: another test may take that number first.
    let since = SystemTime::now();
    let python = ["/opt/homebrew/bin/python3", "/usr/bin/python3"].into_iter().find(|p| Path::new(p).exists()).expect("python3");
    let code = "import socket,time; s=socket.socket(socket.AF_INET6); s.bind(('::1',0)); s.listen(); print(s.getsockname()[1],flush=True); time.sleep(60)";
    let mut holder = Kill(spawn(Command::new(python).args(["-c", code]).stdout(Stdio::piped())));
    let mut line = String::new();
    std::io::BufRead::read_line(&mut std::io::BufReader::new(holder.0.stdout.take().unwrap()), &mut line).unwrap();
    let port: u16 = line.trim().parse().expect("the holder's port");
    assert_released_within(&[port], since, Duration::from_secs(1));
}

/// And for a socket this test process never closed (a lease left open).
#[test]
#[should_panic(expected = "still held")]
fn a_port_kept_by_this_process_is_still_a_failure() {
    let since = SystemTime::now();
    let kept = strong_bind(SocketAddr::from((Ipv6Addr::LOCALHOST, 0))).unwrap();
    kept.listen(1).unwrap();
    let port = kept.local_addr().unwrap().as_socket().unwrap().port();
    assert_released_within(&[port], since, Duration::from_secs(1));
}

/// Every non-loopback address of this Mac (LAN, link-local, VPN) as a Python list of
/// `(family, address-tuple-without-port)`, like the Python test's `OTHER_ADDRESSES`.
fn other_addresses() -> (Vec<LocalAddress>, String) {
    let others: Vec<LocalAddress> = local_addresses()
        .unwrap()
        .into_iter()
        .filter(|a| {
            *a != LocalAddress::V4(Ipv4Addr::LOCALHOST)
                && *a != LocalAddress::V6(Ipv6Addr::LOCALHOST, 0)
        })
        .collect();
    let repr: Vec<String> = others
        .iter()
        .map(|a| match a {
            LocalAddress::V4(ip) => format!("({}, ('{ip}',))", libc::AF_INET),
            LocalAddress::V6(ip, scope) => format!("({}, ('{ip}', 0, {scope}))", libc::AF_INET6),
        })
        .collect();
    (others, format!("[{}]", repr.join(", ")))
}

fn strong_bind(address: SocketAddr) -> std::io::Result<Socket> {
    let socket = Socket::new(Domain::for_address(address), Type::STREAM, None)?;
    if address.is_ipv6() {
        socket.set_only_v6(true)?;
    }
    socket.set_reuse_address(true)?; // the strongest ordinary attempt
    socket.bind(&address.into())?;
    Ok(socket)
}

/// LEARNINGS 2026-10-25, measured again: a `std` listener sets SO_REUSEADDR (so the lease must not use one).
#[test]
fn std_listener_sets_reuseaddr_which_is_why_the_lease_uses_socket2() {
    let listener = std::net::TcpListener::bind("0.0.0.0:0").unwrap();
    assert!(socket2::SockRef::from(&listener).reuse_address().unwrap());
}

/// The lease's sockets as the kernel reports them: wildcards WITHOUT SO_REUSEADDR, every other
/// address and the 127.0.0.1 holder with it, IPv6 sockets IPv6-only, nothing listening.
#[test]
fn wildcard_guards_have_reuseaddr_zero_and_specific_addresses_one() {
    let lease = lease();
    assert_eq!(lease.ports.len(), TEST_PORT_COUNT);
    assert_eq!(
        lease.ports.iter().collect::<BTreeSet<_>>().len(),
        TEST_PORT_COUNT
    );
    let states = lease.sockets().unwrap();
    let (others, _) = other_addresses();
    for port in &lease.ports {
        let on_port: Vec<_> = states.iter().filter(|s| s.local.port() == *port).collect();
        let wildcards: Vec<_> = on_port
            .iter()
            .filter(|s| s.local.ip().is_unspecified())
            .collect();
        assert_eq!(wildcards.len(), 2, "0.0.0.0 and [::] on {port}");
        for state in &wildcards {
            assert_eq!(state.role, Role::Guard);
            assert!(
                !state.reuse_address,
                "SO_REUSEADDR must be 0 on wildcard {}",
                state.local
            );
        }
        let holders: Vec<_> = on_port.iter().filter(|s| s.role == Role::Holder).collect();
        assert_eq!(holders.len(), 1);
        assert_eq!(
            holders[0].local,
            SocketAddr::from((Ipv4Addr::LOCALHOST, *port))
        );
        for state in on_port.iter().filter(|s| !s.local.ip().is_unspecified()) {
            assert!(state.reuse_address, "{}", state.local);
        }
        for state in &on_port {
            assert_eq!(state.only_v6, state.local.is_ipv6().then_some(true));
        }
        // ::1 and every LAN/link-local address are guarded on the port.
        for address in others
            .iter()
            .chain([LocalAddress::V6(Ipv6Addr::LOCALHOST, 0)].iter())
        {
            let wanted = address.with_port(*port);
            assert!(
                on_port.iter().any(|s| s.local.ip() == wanted.ip()),
                "{wanted} not guarded"
            );
        }
    }
}

/// From the host itself (no sandbox), with SO_REUSEADDR set: no leased port can be bound on the
/// LAN address, a wildcard, [::1] or 127.0.0.1 before hand_over; after hand_over only
/// 127.0.0.1:P is free; after close everything is.
#[test]
fn leased_port_cannot_be_bound_on_the_lan_address_or_any_wildcard() {
    let (others, _) = other_addresses();
    assert!(!others.is_empty(), "this Mac needs a non-loopback address");
    // No spawn may run while this test creates and binds sockets (see SPAWN).
    let _exclusive = SPAWN.lock().unwrap_or_else(|e| e.into_inner());
    let since = SystemTime::now();
    let mut lease = TestPorts::lease().unwrap();
    let ports = lease.ports.clone();
    let mut denied = vec![
        SocketAddr::from((Ipv4Addr::UNSPECIFIED, 0)),
        SocketAddr::from((Ipv6Addr::UNSPECIFIED, 0)),
        SocketAddr::from((Ipv6Addr::LOCALHOST, 0)),
    ];
    denied.extend(others.iter().map(|a| a.with_port(0)));
    for port in &ports {
        for template in denied
            .iter()
            .chain([SocketAddr::from((Ipv4Addr::LOCALHOST, 0))].iter())
        {
            let mut address = *template;
            address.set_port(*port);
            let error = strong_bind(address).expect_err(&format!("{address} was bindable"));
            assert_eq!(error.raw_os_error(), Some(libc::EADDRINUSE), "{address}");
        }
    }
    lease.hand_over();
    for port in &ports {
        drop(
            strong_bind(SocketAddr::from((Ipv4Addr::LOCALHOST, *port)))
                .expect("127.0.0.1 handed over"),
        );
        for template in &denied {
            let mut address = *template;
            address.set_port(*port);
            assert!(
                strong_bind(address).is_err(),
                "{address} bindable after hand_over"
            );
        }
    }
    lease.close();
    assert_released_locked(&ports, since);
}

fn require_sandbox() -> bool {
    Path::new(SANDBOX_EXEC).exists()
}

/// tests/test_sandbox_test_ports.py::LeasedTestPortsTests::test_python_test_starts_a_real_server_on_a_leased_port
/// (inside the sandbox: binding port 0, another port, the wildcards, [::1] and every LAN address
/// on a leased port fails even with SO_REUSEADDR; a real server on 127.0.0.1 answers).
#[test]
fn python_test_starts_a_real_server_on_a_leased_port() {
    if !require_sandbox() {
        return;
    }
    let (others, repr) = other_addresses();
    assert!(!others.is_empty());
    let mut project = Project::new();
    project.write(
        "tests/test_server.py",
        &format!(
            "OTHER_ADDRESSES = {repr}\n{}",
            python_constant("PYTHON_SERVER_TEST")
        ),
    );
    let output = project.python_test();
    let (_, stderr) = text(&output);
    assert!(output.status.success(), "{}", tail(&stderr));
    assert!(stderr.contains("Ran 2 tests"), "{}", tail(&stderr));
}

/// tests/test_sandbox_test_ports.py::LeasedTestPortsTests::test_node_test_starts_a_real_server_on_a_leased_port
#[test]
fn node_test_starts_a_real_server_on_a_leased_port() {
    if !require_sandbox() {
        return;
    }
    let mut project = Project::new();
    project.write("server.test.js", &python_constant("NODE_SERVER_TEST"));
    let Some(output) = project.node_test("server.test.js") else {
        eprintln!("skipped: node with --test-isolation required");
        return;
    };
    let (stdout, stderr) = text(&output);
    assert!(
        output.status.success(),
        "{}{}",
        tail(&stdout),
        tail(&stderr)
    );
    assert!(
        stdout.contains("\u{2139} pass 2") || stdout.contains("# pass 2"),
        "{}",
        tail(&stdout)
    );
}

/// tests/test_sandbox_test_ports.py::LeasedTestPortsTests::test_run_command_gets_leased_ports_too
#[test]
fn run_command_gets_leased_ports_too() {
    if !require_sandbox() {
        return;
    }
    let mut project = Project::new();
    project.write("serve.py", &python_constant("COMMAND_SERVER"));
    // command_argv(['python3', 'serve.py']) and run_command's policy (children, writes build).
    let argv = [
        project.host.tools.python.clone(),
        "-I".into(),
        "-B".into(),
        "serve.py".into(),
    ];
    let options = Options {
        children: true,
        writes: Writes::Build,
        ..Options::default()
    };
    let since = SystemTime::now();
    let mut ports = lease();
    let leased = ports.ports.clone();
    let output = project.execute(&argv, &options, &mut ports);
    let (stdout, stderr) = text(&output);
    assert!(output.status.success(), "{}", tail(&stderr));
    assert_eq!(stdout.trim(), "status 204");
    assert_released(&leased, since);
}

/// tests/test_sandbox_test_ports.py::LeasedTestPortsTests::test_a_test_stops_its_own_child_server_but_cannot_signal_other_processes
#[test]
fn a_test_stops_its_own_child_server_but_cannot_signal_other_processes() {
    if !require_sandbox() {
        return;
    }
    let mut other = spawn(Command::new("/bin/sleep").arg("60"));
    let mut project = Project::new();
    project.write(
        "tests/test_child.py",
        &python_constant("SIGNAL_TEST").replace("OTHER_PID", &other.id().to_string()),
    );
    let output = project.python_test();
    let still_running = other.try_wait().unwrap().is_none();
    let _ = other.kill();
    let _ = other.wait();
    let (_, stderr) = text(&output);
    assert!(output.status.success(), "{}", tail(&stderr));
    assert!(still_running, "the other process was signalled");
}

/// The fenced blocks of a skill file: `## <name> (verified…)` followed by a ```js block.
fn verified_js_blocks(markdown: &str) -> Vec<(String, String)> {
    let mut blocks = Vec::new();
    let mut rest = markdown;
    while let Some(at) = rest.find("## ") {
        rest = &rest[at + 3..];
        let line_end = rest.find('\n').unwrap_or(rest.len());
        let line = &rest[..line_end];
        let name: String = line.chars().take_while(|c| !c.is_whitespace()).collect();
        if line[name.len()..].starts_with(" (verified") && rest[line_end..].starts_with("\n```js\n")
        {
            let body = &rest[line_end + 7..];
            blocks.push((name, body[..body.find("```").unwrap()].to_owned()));
        }
    }
    blocks
}

/// tests/test_sandbox_test_ports.py::LeasedTestPortsTests::test_the_node_skill_snippets_pass_in_the_sandbox
#[test]
fn the_node_skill_snippets_pass_in_the_sandbox() {
    if !require_sandbox() {
        return;
    }
    let markdown =
        std::fs::read_to_string(repo().join("scripts/developer-skills/node-http-server.md"))
            .unwrap();
    let mut blocks = verified_js_blocks(&markdown);
    blocks.sort();
    assert_eq!(
        blocks
            .iter()
            .map(|(name, _)| name.as_str())
            .collect::<Vec<_>>(),
        ["server.js", "server.test.js"]
    );
    let mut project = Project::new();
    for (name, code) in &blocks {
        project.write(name, code);
    }
    let Some(output) = project.node_test("server.test.js") else {
        eprintln!("skipped: node with --test-isolation required");
        return;
    };
    let (stdout, stderr) = text(&output);
    assert!(
        output.status.success(),
        "{}{}",
        tail(&stdout),
        tail(&stderr)
    );
    assert!(
        stdout.contains("\u{2139} pass 4") || stdout.contains("# pass 4"),
        "{}",
        tail(&stdout)
    );
}

/// tests/test_sandbox_test_ports.py::LeasedTestPortsTests::test_the_sandbox_rules_python_snippet_passes
#[test]
fn the_sandbox_rules_python_snippet_passes() {
    if !require_sandbox() {
        return;
    }
    let markdown =
        std::fs::read_to_string(repo().join("scripts/developer-skills/sandbox-rules.md")).unwrap();
    let start = markdown.find("```python\n").unwrap() + "```python\n".len();
    let code = &markdown[start..start + markdown[start..].find("```").unwrap()];
    let mut project = Project::new();
    project.write("server.py", &python_constant("PYTHON_APP"));
    project.write("tests/test_server.py", code);
    let output = project.python_test();
    let (_, stderr) = text(&output);
    assert!(output.status.success(), "{}", tail(&stderr));
}

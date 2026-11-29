//! tests/test_sandbox_test_ports.py, the three checks that go through the Workspace itself:
//! `Workspace::run("python_test")`, `Workspace::run("node_test")` and `Workspace::run_command`
//! lease the loopback ports, hand them to the program in EARENDEL_TEST_PORTS, record them in
//! `last_test_ports` and release them when the run ends. Real `sandbox-exec`, real sockets.
//!
//! tests/test_ports.rs runs the same programs one layer below (`Sandbox::policy` and
//! `Sandbox::execute` with a lease the test makes and closes itself). Here nothing is built by
//! hand: the lease, the policy, the environment and the release are the Workspace's.
//!
//! The programs are the Python test's constants, verbatim, kept here so that nothing reads the
//! Python file.
use std::net::{IpAddr, Ipv4Addr, Ipv6Addr, SocketAddr};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use earendel_sandbox::ports::{local_addresses, LocalAddress};
use earendel_sandbox::runs::{Argv, Input, Report};
use earendel_sandbox::workspace::{HostConfig, Workspace};
use earendel_sandbox::{MAX_ARCHIVE_BYTES, TEST_PORT_COUNT};
use socket2::{Domain, Socket, Type};

/// `PYTHON_SERVER_TEST` of tests/test_sandbox_test_ports.py.
const PYTHON_SERVER_TEST: &str = r#"import errno, http.server, os, socket, threading, unittest, urllib.request


class Hello(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = ('hello ' + self.path).encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class RealServer(unittest.TestCase):
    def test_server_on_a_leased_port_answers_real_requests(self):
        ports = [int(p) for p in os.environ['EARENDEL_TEST_PORTS'].split(',')]
        self.assertGreaterEqual(len(ports), 2)
        server = http.server.ThreadingHTTPServer(('127.0.0.1', ports[0]), Hello)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with urllib.request.urlopen('http://127.0.0.1:%d/x' % ports[0], timeout=5) as reply:
                self.assertEqual(reply.read(), b'hello /x')
        finally:
            server.shutdown()
            server.server_close()

    def test_any_other_port_or_address_is_denied(self):
        ports = [int(p) for p in os.environ['EARENDEL_TEST_PORTS'].split(',')]
        attempts = [(socket.AF_INET, ('127.0.0.1', 0)), (socket.AF_INET, ('127.0.0.1', max(ports) + 1)),
                    (socket.AF_INET, ('0.0.0.0', ports[1])), (socket.AF_INET6, ('::', ports[1])),
                    (socket.AF_INET6, ('::1', ports[1]))]
        attempts += [(family, (address[0], ports[1], *address[1:])) for family, address in OTHER_ADDRESSES]
        for family, address in attempts:
            with socket.socket(family) as s, self.subTest(address=address):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)    # the strongest ordinary attempt
                with self.assertRaises(OSError) as caught:
                    s.bind(address)
                self.assertIn(caught.exception.errno, (errno.EPERM, errno.EACCES, errno.EADDRINUSE))
"#;

/// `NODE_SERVER_TEST` of tests/test_sandbox_test_ports.py.
const NODE_SERVER_TEST: &str = r#"const test = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const net = require('node:net');

const ports = process.env.EARENDEL_TEST_PORTS.split(',').map(Number);

test('server on a leased port answers real requests', async () => {
  assert.ok(ports.length >= 2);
  const server = http.createServer((req, res) => {
    res.writeHead(200, { 'Content-Type': 'text/plain' });
    res.end('hello ' + req.url);
  });
  await new Promise((resolve, reject) => server.once('error', reject).listen(ports[0], '127.0.0.1', resolve));
  try {
    const reply = await fetch('http://127.0.0.1:' + ports[0] + '/x');
    assert.equal(reply.status, 200);
    assert.equal(await reply.text(), 'hello /x');
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
});

test('any other port is denied', async () => {
  for (const port of [0, Math.max(...ports) + 1]) {
    const server = net.createServer();
    const error = await new Promise((resolve) => {
      server.once('error', resolve).listen(port, '127.0.0.1', () => { server.close(); resolve(null); });
    });
    assert.ok(error && ['EPERM', 'EACCES'].includes(error.code), 'port ' + port + ': ' + (error && error.code));
  }
});
"#;

/// `COMMAND_SERVER` of tests/test_sandbox_test_ports.py.
const COMMAND_SERVER: &str = r#"import http.server, os, threading, urllib.request
port = int(os.environ['EARENDEL_TEST_PORTS'].split(',')[0])
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(204); self.end_headers()
    def log_message(self, *a): pass
server = http.server.ThreadingHTTPServer(('127.0.0.1', port), H)
threading.Thread(target=server.serve_forever, daemon=True).start()
print('status', urllib.request.urlopen('http://127.0.0.1:%d/' % port, timeout=5).status)
server.shutdown()
"#;

struct Temp(PathBuf);

impl Drop for Temp {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

/// `setUp`: `Workspace(<temp>/project)`. The terminal is left as a new Workspace has it (strict),
/// which is the sandbox the Python test ran in.
fn project() -> (Temp, Workspace) {
    static NEXT: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
    let next = NEXT.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
    let top = std::env::temp_dir().join(format!("earendel-ported-ports-{nanos:x}-{}-{next}", std::process::id()));
    std::fs::create_dir_all(&top).unwrap();
    let top = top.canonicalize().unwrap();
    let python = ["/opt/homebrew/bin/python3", "/usr/bin/python3"]
        .iter()
        .find(|p| Path::new(p).exists())
        .expect("python3")
        .to_string();
    let workspace = Workspace::new(&top.join("project"), &HostConfig { python, support_dir: None }).expect("workspace");
    (Temp(top), workspace)
}

/// `@unittest.skipUnless(SANDBOX, 'macOS sandbox required')`, said aloud.
fn sandbox() -> bool {
    let found = Path::new("/usr/bin/sandbox-exec").exists();
    if !found {
        eprintln!("skipped: macOS sandbox required");
    }
    found
}

/// `if not self.workspace._tools['node']: self.skipTest('node required')`, said aloud.
fn node(workspace: &Workspace) -> bool {
    let found = workspace.prerequisites().tools.node.as_deref().is_some_and(|path| !path.is_empty());
    if !found {
        eprintln!("skipped: node required");
    }
    found
}

fn tail(value: &str) -> &str {
    let mut start = value.len().saturating_sub(2000);
    while !value.is_char_boundary(start) {
        start += 1;
    }
    &value[start..]
}

/// How long a foreign connection may keep a released port's number.
const GRACE: Duration = Duration::from_secs(10);

/// `assert_released`: every port in `workspace.last_test_ports` can be bound again on 127.0.0.1
/// and on ::1 (with SO_REUSEADDR: closed connections may linger); the test closes nothing itself,
/// so a port the Workspace kept fails here.
///
/// A released lease port is an ordinary ephemeral port again, and any other process may get the
/// same number for its own connection at once (seen in tests/test_ports.rs). So a failed bind is
/// retried for a while, and after that it is a failure unless every holder is a process older
/// than the run (`since` is taken before the run) and not this test process.
fn assert_released(workspace: &Workspace, since: SystemTime) {
    assert!(!workspace.last_test_ports.is_empty(), "the run leased no ports");
    let deadline = Instant::now() + GRACE;
    for port in &workspace.last_test_ports {
        for address in [IpAddr::V4(Ipv4Addr::LOCALHOST), IpAddr::V6(Ipv6Addr::LOCALHOST)] {
            let address = SocketAddr::new(address, *port);
            loop {
                let Err(error) = reusable_bind(address) else { break };
                if Instant::now() < deadline {
                    std::thread::sleep(Duration::from_millis(100));
                    continue;
                }
                let holders = holders(*port);
                let of_the_run = holders
                    .iter()
                    .filter(|(pid, started)| *pid == std::process::id() || started.is_none_or(|t| t >= since))
                    .count();
                assert!(of_the_run == 0 && !holders.is_empty(), "{address} still held: {error}; holders {holders:?}");
                break;
            }
        }
    }
}

fn reusable_bind(address: SocketAddr) -> std::io::Result<()> {
    let socket = Socket::new(Domain::for_address(address), Type::STREAM, None)?;
    socket.set_reuse_address(true)?;
    socket.bind(&address.into())
}

/// The processes with a TCP socket on `port` and when each started (`None`: unknown, counted as
/// the run's).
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

/// Every non-loopback address of this Mac (LAN, link-local, VPN) as the Python list of
/// `(family, address-tuple-without-port)` the Python test wrote into `OTHER_ADDRESSES`.
fn other_addresses() -> (usize, String) {
    let repr: Vec<String> = local_addresses()
        .unwrap()
        .into_iter()
        .filter(|a| *a != LocalAddress::V4(Ipv4Addr::LOCALHOST) && *a != LocalAddress::V6(Ipv6Addr::LOCALHOST, 0))
        .map(|a| match a {
            LocalAddress::V4(ip) => format!("({}, ('{ip}',))", libc::AF_INET),
            LocalAddress::V6(ip, scope) => format!("({}, ('{ip}', 0, {scope}))", libc::AF_INET6),
        })
        .collect();
    (repr.len(), format!("[{}]", repr.join(", ")))
}

fn output(report: &Report) -> String {
    format!("{}{}\n{report:?}", tail(&report.stdout), tail(&report.stderr))
}

/// Ports tests/test_sandbox_test_ports.py::LeasedTestPortsTests::test_python_test_starts_a_real_server_on_a_leased_port
///
/// `Workspace::run("python_test")` on a project whose unittest file starts a real HTTP server on
/// 127.0.0.1 at the first port of EARENDEL_TEST_PORTS and reads `hello /x` from it, and whose
/// second test cannot bind port 0, max+1, 0.0.0.0, ::, ::1 or any LAN address on a leased port even
/// with SO_REUSEADDR. The run is ok with `Ran 2 tests`, the Workspace recorded TEST_PORT_COUNT
/// ports, and every one of them can be bound again afterwards.
#[test]
fn test_python_test_starts_a_real_server_on_a_leased_port() {
    if !sandbox() {
        return;
    }
    let (_temp, mut workspace) = project();
    let (count, others) = other_addresses();
    assert!(count > 0, "this Mac has no non-loopback address");
    workspace.write_file("tests/test_server.py", &format!("OTHER_ADDRESSES = {others}\n{PYTHON_SERVER_TEST}")).unwrap();
    let since = SystemTime::now();
    let result = workspace.run("python_test", "", None, 120.0).unwrap();
    assert!(result.ok, "{}", output(&result));
    assert!(result.stderr.contains("Ran 2 tests"), "{}", output(&result));
    assert_eq!(workspace.last_test_ports.len(), TEST_PORT_COUNT);
    assert_released(&workspace, since);
}

/// Ports tests/test_sandbox_test_ports.py::LeasedTestPortsTests::test_node_test_starts_a_real_server_on_a_leased_port
///
/// `Workspace::run("node_test", "server.test.js")`: a node http server listens on 127.0.0.1 at
/// the first leased port and answers `hello /x`; listening on port 0 or on max+1 fails with EPERM
/// or EACCES. The run is ok with `pass 2` and the leased ports can be bound again afterwards.
///
/// Ignored: a real difference. In the Rust Workspace a node server that listens on port 0 gets
/// one of the leased ports (the node preload, 2026-11-26; workspace_tests.rs
/// `a_node_server_asking_for_any_port_gets_a_leased_one`), so the program's second test fails
/// with `port 0: null` (`pass 1`, `fail 1`). The Python Workspace denied it with EPERM. Port 0 is
/// still denied one layer below (tests/test_ports.rs, same program through `Sandbox::execute`).
/// What still holds here is checked by `node_test_serves_on_a_leased_port_and_releases_the_lease`.
#[test]
#[ignore = "Workspace node_test maps listen(0) to a leased port (node preload); the Python Workspace denied port 0 with EPERM"]
fn test_node_test_starts_a_real_server_on_a_leased_port() {
    if !sandbox() {
        return;
    }
    let (_temp, mut workspace) = project();
    if !node(&workspace) {
        return;
    }
    workspace.write_file("server.test.js", NODE_SERVER_TEST).unwrap();
    let since = SystemTime::now();
    let result = workspace.run("node_test", "server.test.js", None, 120.0).unwrap();
    assert!(result.ok, "{}", output(&result));
    assert!(result.stdout.contains("\u{2139} pass 2") || result.stdout.contains("# pass 2"), "{}", output(&result));
    assert_released(&workspace, since);
}

/// The rest of test_node_test_starts_a_real_server_on_a_leased_port, which the ignored test above
/// no longer reaches. Through `Workspace::run("node_test", "server.test.js")` a node server on
/// 127.0.0.1 at the first leased port answers `hello /x`, a port past the leased ones is served on a
/// leased one (audit 2026-11-29: a fixed port failed with EPERM; the sandbox still denies it one
/// layer below, tests/test_ports.rs), the run is ok with `pass 2`, and the Workspace released the
/// leased ports.
#[test]
fn node_test_serves_on_a_leased_port_and_releases_the_lease() {
    if !sandbox() {
        return;
    }
    let (_temp, mut workspace) = project();
    if !node(&workspace) {
        return;
    }
    let denied = NODE_SERVER_TEST.find("test('any other port is denied'").unwrap();
    let program = format!(
        "{}{}",
        &NODE_SERVER_TEST[..denied],
        r#"test('any other port is served on a leased one', async () => {
  for (const port of [0, Math.max(...ports) + 1]) {
    const server = net.createServer();
    const served = await new Promise((resolve, reject) => {
      server.once('error', reject).listen(port, '127.0.0.1', () => resolve(server.address().port));
    });
    await new Promise((resolve) => server.close(resolve));
    assert.ok(ports.includes(served), 'port ' + port + ': ' + served);
  }
});
"#
    );
    assert_ne!(program, NODE_SERVER_TEST);
    workspace.write_file("server.test.js", &program).unwrap();
    let since = SystemTime::now();
    let result = workspace.run("node_test", "server.test.js", None, 120.0).unwrap();
    assert!(result.ok, "{}", output(&result));
    assert!(result.stdout.contains("\u{2139} pass 2") || result.stdout.contains("# pass 2"), "{}", output(&result));
    assert_eq!(workspace.last_test_ports.len(), TEST_PORT_COUNT);
    assert_released(&workspace, since);
}

/// Ports tests/test_sandbox_test_ports.py::LeasedTestPortsTests::test_run_command_gets_leased_ports_too
///
/// `Workspace::run_command(["python3", "serve.py"])` with the Python defaults (120 s, no cwd, the
/// archive file limit, no stdin): the command reads EARENDEL_TEST_PORTS, serves on the first
/// port, fetches itself and prints `status 204`; the leased ports can be bound again afterwards.
#[test]
fn test_run_command_gets_leased_ports_too() {
    if !sandbox() {
        return;
    }
    let (_temp, mut workspace) = project();
    workspace.write_file("serve.py", COMMAND_SERVER).unwrap();
    let since = SystemTime::now();
    let argv = Argv::Strings(vec!["python3".into(), "serve.py".into()]);
    let result = workspace.run_command(&argv, None, 120.0, "", Some(MAX_ARCHIVE_BYTES as i128), &Input::None).unwrap();
    assert!(result.ok, "{}", output(&result));
    assert_eq!(result.stdout.trim(), "status 204");
    // The strict sandbox ran it, as in the Python test, not a tolerant terminal's shell.
    assert_eq!(result.backend, None, "{result:?}");
    assert_released(&workspace, since);
}

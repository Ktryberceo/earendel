//! D10 (STATE.md): the security review's findings fixed in Rust, stricter than Python
//! (`docs/research/rust-migration-security-review/README.md`, section "Fixes (D10)"). Each test
//! reproduces the review's attack under the real `/usr/bin/sandbox-exec` with the policy the
//! workspace writes, and must refuse it. Every helper process here is started through
//! `ffi::spawn` (no descriptor but 0, 1, 2 reaches it), never `std::process::Command`.
use std::ffi::CString;
use std::net::{Ipv4Addr, Ipv6Addr, SocketAddr};
use std::os::fd::{AsFd, OwnedFd};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use earendel_sandbox::exec::{uuid4_hex, Outcome, Request, Sandbox, Sweep};
use earendel_sandbox::fsops::Root;
use earendel_sandbox::policy::{self, Host, Options, Tools, Writes};
use earendel_sandbox::ports::{local_addresses, LocalAddress};
use earendel_sandbox::{ffi, sweep};
use rustix::process::{Pid, Signal, WaitOptions};
use socket2::{Domain, Socket, Type};

const SANDBOX_EXEC: &str = "/usr/bin/sandbox-exec";

fn resolved(path: &str) -> Option<String> {
    std::fs::canonicalize(path)
        .ok()
        .map(|p| p.to_string_lossy().into_owned())
}

fn tools() -> Tools {
    Tools {
        python: resolved("/opt/homebrew/bin/python3")
            .or_else(|| resolved("/usr/bin/python3"))
            .expect("python3"),
        sandbox_exec: Some(SANDBOX_EXEC.into()),
        ..Tools::default()
    }
}

struct Project {
    temp: PathBuf,
    sandbox: Sandbox,
}

impl Project {
    fn new() -> Project {
        Project::with_ports(vec![])
    }

    fn with_ports(lease_ports: Vec<u16>) -> Project {
        let temp = std::env::temp_dir().join(format!("earendel-d10-{}", &uuid4_hex()[..12]));
        std::fs::create_dir(&temp).unwrap();
        let temp = temp.canonicalize().unwrap();
        let root = Root::create(&temp.join("project")).unwrap();
        for directory in [".earendel", ".earendel/history", ".earendel-tmp", "build"] {
            root.mkdir(directory).unwrap();
        }
        let host = Host {
            root: root.path().to_string_lossy().into_owned(),
            tools: tools(),
            lease_ports,
        };
        Project {
            temp,
            sandbox: Sandbox {
                root,
                host,
                sdk: None,
                arm64: cfg!(target_arch = "aarch64"),
            },
        }
    }

    fn root(&self) -> &Path {
        self.sandbox.root.path()
    }

    fn private(&self) -> PathBuf {
        let private = self.root().join(".earendel-tmp").join(uuid4_hex());
        std::fs::create_dir(&private).unwrap();
        private
    }

    fn argv(&self, code: &str) -> Vec<String> {
        vec![
            self.sandbox.host.tools.python.clone(),
            "-I".into(),
            "-B".into(),
            "-c".into(),
            code.into(),
        ]
    }

    fn run_with(&self, code: &str, options: &Options, sweep: Sweep) -> Outcome {
        let private = self.private();
        let text = self.sandbox.policy(&private, options).unwrap();
        let mut request = Request::new(self.argv(code), text, private, 60.0);
        request.sweep = sweep;
        self.sandbox.execute(request).unwrap()
    }

    fn run(&self, code: &str, options: &Options) -> Outcome {
        self.run_with(code, options, Sweep::No)
    }

    /// A host-owned retained stage, as `stage_data` leaves it after promote or discard.
    fn retained_stage(&self, name: &str) -> PathBuf {
        let stage = self
            .root()
            .join(".earendel-tmp/data-stages")
            .join(name)
            .join(format!("data-stage-{name}"));
        std::fs::create_dir_all(&stage).unwrap();
        std::fs::write(stage.join("candidate.sqlite"), "STAGED COPY\n").unwrap();
        stage
    }
}

impl Drop for Project {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.temp);
    }
}

fn lines(outcome: &Outcome) -> Vec<String> {
    outcome.stdout.lines().map(str::to_owned).collect()
}

/// The probe program: each step prints `name OK detail` or `name ERR <errno name>`.
const STEP: &str = "import os,errno,sys\n\
def step(name, f):\n    try:\n        r = f()\n        print(name, 'OK', repr(r)[:40], flush=True)\n    \
except OSError as e:\n        print(name, 'ERR', errno.errorcode.get(e.errno, e.errno), flush=True)\n";

// --- H1 -------------------------------------------------------------------------------------

/// H1: under every write profile a program can no longer rename (or replace) the retained stage
/// folder, `.earendel-tmp` itself, or a stage inside it, so the path-based read denial keeps
/// matching; the copy of the person's database stays unreadable. Before D10 the rename
/// succeeded and the moved stage was read back (`rename stages OK`, `read moved OK 'STAGED
/// COPY\n'`).
#[test]
fn h1_retained_stages_cannot_be_renamed_and_read() {
    let project = Project::new();
    let stage = project.retained_stage("s1");
    let code = format!(
        "{STEP}\
step('read stage', lambda: open('.earendel-tmp/data-stages/s1/data-stage-s1/candidate.sqlite').read())\n\
step('rename stages', lambda: os.rename('.earendel-tmp/data-stages', '.earendel-tmp/x'))\n\
step('read moved', lambda: open('.earendel-tmp/x/s1/data-stage-s1/candidate.sqlite').read())\n\
step('rename stage', lambda: os.rename('.earendel-tmp/data-stages/s1', '.earendel-tmp/y'))\n\
step('read moved stage', lambda: open('.earendel-tmp/y/data-stage-s1/candidate.sqlite').read())\n\
step('rename tmp', lambda: os.rename('.earendel-tmp', 'z'))\n\
step('read moved tmp', lambda: open('z/data-stages/s1/data-stage-s1/candidate.sqlite').read())\n\
step('unlink stage', lambda: os.unlink('.earendel-tmp/data-stages/s1/data-stage-s1/candidate.sqlite'))\n\
step('new in stages', lambda: open('.earendel-tmp/data-stages/new', 'w').write('x'))\n"
    );
    for options in [
        Options::default(),
        Options {
            children: true,
            ..Options::default()
        },
        Options {
            compiler: true,
            ..Options::default()
        },
        Options {
            writes: Writes::Build,
            children: true,
            ..Options::default()
        },
    ] {
        let result = project.run(&code, &options);
        assert!(result.ok, "{result:?}");
        let out = lines(&result);
        for line in &out {
            assert!(line.contains(" ERR "), "{options:?}: {line} (all: {out:?})");
        }
        assert_eq!(out.len(), 9, "{out:?}");
        assert_eq!(
            std::fs::read_to_string(stage.join("candidate.sqlite")).unwrap(),
            "STAGED COPY\n"
        );
    }
    // Ordinary work in the workspace and in `.earendel-tmp` is unchanged.
    let ok = project.run(
        &format!("{STEP}step('src', lambda: open('main.py','w').write('x'))\nstep('build', lambda: open('build/a','w').write('x'))\nstep('tmp', lambda: open('.earendel-tmp/scratch','w').write('x'))\nstep('rm', lambda: os.unlink('.earendel-tmp/scratch'))\n"),
        &Options::default(),
    );
    assert!(lines(&ok).iter().all(|l| l.contains(" OK ")), "{ok:?}");
}

/// H1: before the first migration the stage folder does not exist; a program must not be able to
/// create it (as a folder it owns or a symlink to somewhere it can read) for the host to fill.
#[test]
fn h1_stage_folder_cannot_be_planted_before_the_first_stage() {
    let project = Project::new();
    let code = format!(
        "{STEP}\
step('mkdir stages', lambda: os.mkdir('.earendel-tmp/data-stages'))\n\
step('symlink stages', lambda: os.symlink('/private/tmp', '.earendel-tmp/data-stages'))\n"
    );
    let result = project.run(&code, &Options::default());
    let out = lines(&result);
    assert!(
        out.len() == 2 && out.iter().all(|l| l.contains(" ERR ")),
        "{result:?}"
    );
    assert!(std::fs::symlink_metadata(project.root().join(".earendel-tmp/data-stages")).is_err());
}

/// H1: the migration policy still writes its own stage (and reads nothing else in
/// `.earendel-tmp`); the D10 rule is not part of it.
#[test]
fn h1_migration_still_writes_its_own_stage_only() {
    let project = Project::new();
    project.retained_stage("old");
    let directory = project.root().join(".earendel-tmp/data-stages/new");
    std::fs::create_dir_all(&directory).unwrap();
    std::fs::write(directory.join("migration.sql"), "select 1;").unwrap();
    let text = policy::migration_policy(
        &project.sandbox.host,
        directory.to_str().unwrap(),
        directory.join("migration.sql").to_str().unwrap(),
    )
    .unwrap();
    let code = format!(
        "{STEP}\
d='{dir}'\n\
step('write own', lambda: open(d+'/candidate.sqlite','w').write('x'))\n\
step('read sql', lambda: open(d+'/migration.sql').read())\n\
step('write sql', lambda: open(d+'/migration.sql','w').write('x'))\n\
step('read old', lambda: open('.earendel-tmp/data-stages/old/data-stage-old/candidate.sqlite').read())\n",
        dir = directory.display()
    );
    let mut request = Request::new(project.argv(&code), text, &directory, 60.0);
    request.sweep = Sweep::No;
    let result = project.sandbox.execute(request).unwrap();
    let out = lines(&result);
    assert_eq!(out.len(), 4, "{result:?}");
    assert!(
        out[0].contains(" OK ") && out[1].contains(" OK "),
        "{out:?}"
    );
    assert!(
        out[2].contains(" ERR ") && out[3].contains(" ERR "),
        "{out:?}"
    );
}

// --- M1 -------------------------------------------------------------------------------------

fn alive(pid: i32) -> bool {
    rustix::process::test_kill_process(Pid::from_raw(pid).unwrap()).is_ok()
}

/// The review's escape: double fork, `setsid`, `chdir("/")`, descriptors to /dev/null; the
/// grandchild writes its pid to `build/escapee` and sleeps.
fn escape_code(marker: &str) -> String {
    format!(
        "import os,time\n\
if os.fork()==0:\n    os.setsid()\n    if os.fork()==0:\n        \
open('build/escapee','w').write(str(os.getpid()))\n        os.chdir('/')\n        \
n=os.open('/dev/null',os.O_RDWR)\n        [os.dup2(n,i) for i in (0,1,2)]\n        \
time.sleep(60) # {marker}\n        os._exit(0)\n    os._exit(0)\n\
os.wait()\ntime.sleep(0.3)\nprint('parent done',flush=True)\n"
    )
}

fn escapee(project: &Project) -> i32 {
    std::fs::read_to_string(project.root().join("build/escapee"))
        .unwrap()
        .trim()
        .parse()
        .unwrap()
}

fn reap_wait(pid: i32) {
    let deadline = Instant::now() + Duration::from_secs(2);
    while alive(pid) && Instant::now() < deadline {
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// M1: a leftover that left the group and the workspace (cwd `/`) is still killed before the run
/// returns: by the profile of this run (the run marker), not by where it stands or what it runs.
/// Before D10 it survived every profile (the sweep's directory fact failed).
#[test]
fn m1_session_and_directory_escape_is_swept() {
    for (options, sweep) in [
        (
            Options {
                children: true,
                ..Options::default()
            },
            Sweep::Homes,
        ),
        // A compiler profile (build scripts, proc macros) may fork and has no Python sweep.
        (
            Options {
                compiler: true,
                ..Options::default()
            },
            Sweep::No,
        ),
    ] {
        let project = Project::new();
        let marker = format!("earendel-d10-escape-{}", &uuid4_hex()[..8]);
        let result = project.run_with(&escape_code(&marker), &options, sweep);
        assert!(result.stdout.contains("parent done"), "{result:?}");
        let pid = escapee(&project);
        reap_wait(pid);
        let survived = alive(pid);
        if survived {
            let _ = rustix::process::kill_process(Pid::from_raw(pid).unwrap(), Signal::KILL);
        }
        assert!(!survived, "{options:?}: escapee {pid} survived the run");
    }
}

/// A helper started like the person would (`subprocess.Popen`), output to /dev/null.
struct Helper(Pid);

impl Helper {
    fn start(argv: &[&str], cwd: &Path) -> Helper {
        let args: Vec<CString> = argv.iter().map(|a| CString::new(*a).unwrap()).collect();
        let envp = [CString::new("PATH=/usr/bin:/bin").unwrap()];
        let null: OwnedFd = std::fs::OpenOptions::new()
            .write(true)
            .open("/dev/null")
            .unwrap()
            .into();
        let cwd = CString::new(cwd.to_str().unwrap()).unwrap();
        let pid = ffi::spawn(&ffi::Spawn {
            path: &args[0],
            argv: &args,
            envp: &envp,
            cwd: Some(&cwd),
            stdin: ffi::Stdin::DevNull,
            stdout: null.as_fd(),
            stderr: null.as_fd(),
            inherit: &[],
            new_session: true,
            limits: None,
        })
        .unwrap();
        Helper(Pid::from_raw(pid).unwrap())
    }

    fn pid(&self) -> i32 {
        self.0.as_raw_nonzero().get()
    }

    fn running(&self) -> bool {
        matches!(
            rustix::process::waitpid(Some(self.0), WaitOptions::NOHANG),
            Ok(None)
        )
    }
}

impl Drop for Helper {
    fn drop(&mut self) {
        let _ = rustix::process::kill_process(self.0, Signal::KILL);
        let _ = rustix::process::waitpid(Some(self.0), WaitOptions::empty());
    }
}

/// M1, the three-fact rule of LEARNINGS 2026-10-19 kept: the person's own processes never match
/// a run's marker. Not the person's unsandboxed Python in the project, not a broad
/// `(allow default)` sandbox (Claude Code, a verifier), not another run's profile in the same
/// workspace (a preview server), not a profile that denies mach-lookup altogether; only the
/// processes of the run whose marker is swept.
#[test]
fn m1_marker_matches_only_this_runs_sandbox() {
    let project = Project::new();
    let python = project.sandbox.host.tools.python.clone();
    let sleep = "import time; time.sleep(30)";
    let this_private = project.private();
    let other_private = project.private();
    let this_policy = project
        .sandbox
        .policy(&this_private, &Options::default())
        .unwrap();
    let other_policy = project
        .sandbox
        .policy(&other_private, &Options::default())
        .unwrap();
    let write = |name: &str, text: &str| {
        let path = project.root().join(".earendel").join(name);
        std::fs::write(&path, text).unwrap();
        path.to_string_lossy().into_owned()
    };
    let (this_file, other_file) = (
        write("policy-this", &this_policy),
        write("policy-other", &other_policy),
    );
    let root = project.root().to_path_buf();
    let person = Helper::start(&[&python, "-c", sleep], &root);
    let broad = Helper::start(
        &[
            SANDBOX_EXEC,
            "-p",
            "(version 1)(allow default)",
            &python,
            "-c",
            sleep,
        ],
        &root,
    );
    let no_lookup = Helper::start(
        &[
            SANDBOX_EXEC,
            "-p",
            "(version 1)(allow default)(deny mach-lookup)",
            &python,
            "-c",
            sleep,
        ],
        &root,
    );
    let other = Helper::start(
        &[
            SANDBOX_EXEC,
            "-f",
            &other_file,
            &python,
            "-I",
            "-B",
            "-c",
            sleep,
        ],
        &root,
    );
    let this = Helper::start(
        &[
            SANDBOX_EXEC,
            "-f",
            &this_file,
            &python,
            "-I",
            "-B",
            "-c",
            sleep,
        ],
        Path::new("/"),
    );
    std::thread::sleep(Duration::from_millis(700));
    for helper in [&person, &broad, &no_lookup, &other, &this] {
        assert!(helper.running(), "helper {} did not start", helper.pid());
    }
    let marker = policy::run_marker(this_private.to_str().unwrap());
    let killed = sweep::sweep_marker(&marker);
    std::thread::sleep(Duration::from_millis(300));
    assert_eq!(
        killed,
        vec![this.pid()],
        "only this run's process may match"
    );
    assert!(!this.running());
    for helper in [&person, &broad, &no_lookup, &other] {
        assert!(helper.running(), "{} was killed", helper.pid());
    }
}

// --- M2 -------------------------------------------------------------------------------------

/// The other addresses a sandboxed program could bind `port` on: the wildcards and every local
/// address but loopback.
fn other_addresses(port: u16) -> Vec<SocketAddr> {
    let mut found: Vec<SocketAddr> = vec![
        (Ipv4Addr::UNSPECIFIED, port).into(),
        (Ipv6Addr::UNSPECIFIED, port).into(),
    ];
    for address in local_addresses().unwrap() {
        if matches!(address, LocalAddress::V4(ip) if ip.is_loopback())
            || matches!(address, LocalAddress::V6(ip, _) if ip.is_loopback())
        {
            continue;
        }
        found.push(address.with_port(port));
    }
    found
}

/// A sandboxed program with the lease's `localhost:P` rule tries to listen on every other address
/// of P with SO_REUSEADDR (as Node and `http.server` do); one `addr OK|ERR` line each.
fn bind_everywhere(project: &Project, port: u16) -> Vec<String> {
    let targets: Vec<String> = other_addresses(port)
        .iter()
        .map(|a| match a {
            SocketAddr::V4(v4) => format!("(2,'{}',0)", v4.ip()),
            SocketAddr::V6(v6) => format!("(30,'{}',{})", v6.ip(), v6.scope_id()),
        })
        .collect();
    let code = format!(
        "import socket,errno\n\
for fam,host,scope in [{}]:\n    s=socket.socket(fam,socket.SOCK_STREAM)\n    \
s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)\n    \
addr=(host,{port}) if fam==2 else (host,{port},0,scope)\n    \
try:\n        s.bind(addr); s.listen(1); print(host,'OK',flush=True)\n    \
except OSError as e:\n        print(host,'ERR',errno.errorcode.get(e.errno,e.errno),flush=True)\n",
        targets.join(",")
    );
    let options = Options {
        loopback: true,
        ..Options::default()
    };
    lines(&project.run(&code, &options))
}

/// M2: a preview/API loopback lease reserves its port on every address (the `TestPorts`
/// treatment, implemented by the preview agent in `sessions::address_guards`); measured here
/// under the real sandbox. Control: with only Python's two loopback sockets the same program
/// listens on the wildcard and the LAN address (the gap the review reproduced).
#[test]
fn m2_lease_port_cannot_be_bound_on_the_lan_from_the_sandbox() {
    let root = std::env::temp_dir().join(format!("earendel-d10-lease-{}", &uuid4_hex()[..12]));
    std::fs::create_dir(&root).unwrap();
    let root = root.canonicalize().unwrap();
    let mut workspace = earendel_sandbox::workspace::Workspace::new(
        &root,
        &earendel_sandbox::workspace::HostConfig {
            python: tools().python,
            support_dir: None,
        },
    )
    .unwrap();
    let lease = workspace.lease_loopback_listener(false).unwrap();
    let port = lease.endpoint().1;
    let project = Project::with_ports(vec![port]);
    let guarded = bind_everywhere(&project, port);
    assert!(guarded.len() >= 2, "{guarded:?}");
    for line in &guarded {
        assert!(
            line.contains(" ERR "),
            "leased port {port} bindable from the sandbox: {line} ({guarded:?})"
        );
    }
    lease.close();
    drop(workspace);
    let _ = std::fs::remove_dir_all(&root);

    // Control (Python's lease): 127.0.0.1:P and [::1]:P only.
    let v4 = Socket::new(Domain::IPV4, Type::STREAM, None).unwrap();
    v4.bind(&SocketAddr::from((Ipv4Addr::LOCALHOST, 0)).into())
        .unwrap();
    v4.listen(8).unwrap();
    let port = v4.local_addr().unwrap().as_socket().unwrap().port();
    let v6 = Socket::new(Domain::IPV6, Type::STREAM, None).unwrap();
    v6.set_only_v6(true).unwrap();
    v6.bind(&SocketAddr::from((Ipv6Addr::LOCALHOST, port)).into())
        .unwrap();
    v6.listen(8).unwrap();
    let project = Project::with_ports(vec![port]);
    let open = bind_everywhere(&project, port);
    assert!(
        open.first().is_some_and(|l| l.ends_with(" OK")),
        "control: the unguarded wildcard must be bindable: {open:?}"
    );
}

// --- L2 -------------------------------------------------------------------------------------

/// L2: a leftover that swaps a project folder for a symlink while the host removes stray
/// `build/` folders must never make the host delete a `build` folder outside the project. The
/// attacker loops `rename(pkg, pkg.real); symlink(outside, pkg); unlink(pkg); rename(pkg.real,
/// pkg)` while the workspace removes `pkg/build` again and again. Python's path-based
/// check-then-`rmtree` (and the Rust port before D10) can follow the symlink between the check
/// and the removal; the descriptor walk cannot.
#[test]
fn l2_stray_output_removal_never_leaves_the_project() {
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::sync::Arc;
    let temp = std::env::temp_dir().join(format!("earendel-d10-l2-{}", &uuid4_hex()[..12]));
    std::fs::create_dir(&temp).unwrap();
    let temp = temp.canonicalize().unwrap();
    let root = temp.join("project");
    let outside = temp.join("outside");
    std::fs::create_dir_all(outside.join("build")).unwrap();
    std::fs::write(outside.join("build/keep.txt"), "person's file").unwrap();
    let mut workspace = earendel_sandbox::workspace::Workspace::new(
        &root,
        &earendel_sandbox::workspace::HostConfig {
            python: tools().python,
            support_dir: None,
        },
    )
    .unwrap();
    let pkg = root.join("pkg");
    std::fs::create_dir_all(&pkg).unwrap();
    let stop = Arc::new(AtomicBool::new(false));
    let attacker = {
        let (stop, pkg, outside) = (stop.clone(), pkg.clone(), outside.clone());
        std::thread::spawn(move || {
            let real = pkg.with_extension("real");
            while !stop.load(Ordering::Relaxed) {
                if std::fs::rename(&pkg, &real).is_ok() {
                    let _ = std::os::unix::fs::symlink(&outside, &pkg);
                    let _ = std::fs::remove_file(&pkg);
                    let _ = std::fs::rename(&real, &pkg);
                }
            }
        })
    };
    let deadline = Instant::now() + Duration::from_secs(8);
    let mut rounds = 0;
    while Instant::now() < deadline && outside.join("build/keep.txt").exists() {
        let _ = std::fs::create_dir_all(pkg.join("build"));
        let _ = workspace.remove_stray_outputs();
        rounds += 1;
    }
    stop.store(true, Ordering::Relaxed);
    attacker.join().unwrap();
    let kept = outside.join("build/keep.txt").exists();
    let _ = std::fs::remove_dir_all(&temp);
    assert!(
        kept,
        "the host removed a build folder outside the project after {rounds} rounds"
    );
    assert!(rounds > 100, "{rounds}");
}

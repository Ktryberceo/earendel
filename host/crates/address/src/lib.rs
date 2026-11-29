//! The model engine's address: one setting with one default.
//!
//! The engine serves Ollama's API on loopback. Its port is 11434 ([`DEFAULT_PORT`]), the one Ollama
//! uses, unless another program (Ollama itself, most often) already holds it: then `earendel-engine
//! serve` binds the first free port from the default upward ([`bind_from`]) and records the port it
//! bound in Earendel's support folder ([`record_in`], the file [`FILE`]). Every caller reads the
//! address from that one place through [`port`] or [`url`]:
//!
//! 1. `EARENDEL_ENGINE_PORT` ([`PORT_ENV`]), when a process was given it (the engine sets it for the
//!    processes it starts; tests set it for a stand-in engine);
//! 2. else the port the engine recorded in `<support>/engine-port`;
//! 3. else 11434.
//!
//! Given to `earendel-engine serve`, `EARENDEL_ENGINE_PORT` is the first port it tries (it moves up
//! when that one is taken, like the default); given to any other process it is the engine's port.
//! The engine therefore hands its children the port it bound, and records it, never the one it was
//! given.
//!
//! The same rule is written once per language: `engine_port` in `scripts/mac-setup.sh`,
//! `scripts/engine_address.py`, `packaging/EngineAddress.swift`.

use std::io;
use std::net::TcpListener;
use std::path::{Path, PathBuf};

/// The engine's default port, Ollama's.
pub const DEFAULT_PORT: u16 = 11434;
/// The variable that gives a process the engine's port.
pub const PORT_ENV: &str = "EARENDEL_ENGINE_PORT";
/// The file in the support folder that holds the port the engine bound.
pub const FILE: &str = "engine-port";
/// How many ports the engine tries from the default upward before it gives up.
pub const SCAN: u16 = 64;

/// Earendel's support folder: `EARENDEL_SUPPORT_DIR` when set (tests), else
/// `~/Library/Application Support/Earendel`.
pub fn support_dir() -> PathBuf {
    if let Some(d) = std::env::var_os("EARENDEL_SUPPORT_DIR").filter(|d| !d.is_empty()) {
        return PathBuf::from(d);
    }
    let home = std::env::var_os("HOME").filter(|h| !h.is_empty()).unwrap_or_else(|| "/".into());
    PathBuf::from(home).join("Library/Application Support/Earendel")
}

/// A port written as text: digits, 1 to 65535.
pub fn parse(text: &str) -> Option<u16> {
    text.trim().parse::<u16>().ok().filter(|p| *p > 0)
}

/// The port recorded in `dir`, if the file is there and holds one.
pub fn recorded_in(dir: &Path) -> Option<u16> {
    std::fs::read_to_string(dir.join(FILE)).ok().as_deref().and_then(parse)
}

/// The rule, with its inputs given: `env` (the value of [`PORT_ENV`]), then the record in `dir`,
/// then the default.
pub fn resolve(env: Option<&str>, dir: &Path) -> u16 {
    env.and_then(parse).or_else(|| recorded_in(dir)).unwrap_or(DEFAULT_PORT)
}

/// The engine's port for this process, read at each call (the engine may have moved since).
pub fn port() -> u16 {
    resolve(std::env::var(PORT_ENV).ok().as_deref(), &support_dir())
}

/// The engine's base URL, `http://127.0.0.1:<port>`.
pub fn url() -> String {
    format!("http://127.0.0.1:{}", port())
}

/// Writes `port` as the engine's in `dir` (a whole file or nothing: written aside, then renamed).
pub fn record_in(dir: &Path, port: u16) -> io::Result<()> {
    std::fs::create_dir_all(dir)?;
    let tmp = dir.join(format!(".{FILE}.{}.tmp", std::process::id()));
    std::fs::write(&tmp, format!("{port}\n"))?;
    std::fs::rename(&tmp, dir.join(FILE)).inspect_err(|_| {
        let _ = std::fs::remove_file(&tmp);
    })
}

/// The ports a test must never reach: the default and the one the engine recorded in the account's
/// real support folder (whatever `HOME` or `EARENDEL_SUPPORT_DIR` say), where the person's own
/// engine may be serving.
pub fn live_ports() -> Vec<u16> {
    let mut ports = vec![DEFAULT_PORT];
    if let Some(p) = account_home().map(|h| h.join("Library/Application Support/Earendel")).as_deref().and_then(recorded_in) {
        if p != DEFAULT_PORT {
            ports.push(p);
        }
    }
    ports
}

/// Whether `port` is one of [`live_ports`].
pub fn is_live(port: u16) -> bool {
    live_ports().contains(&port)
}

/// The account's home from the password database.
fn account_home() -> Option<PathBuf> {
    let mut buf = vec![0 as libc::c_char; 16 * 1024];
    let mut pwd: libc::passwd = unsafe { std::mem::zeroed() };
    let mut out: *mut libc::passwd = std::ptr::null_mut();
    // SAFETY: getpwuid_r writes into `pwd` and `buf`, both owned here and large enough.
    let rc = unsafe { libc::getpwuid_r(libc::getuid(), &mut pwd, buf.as_mut_ptr(), buf.len(), &mut out) };
    if rc != 0 || out.is_null() || pwd.pw_dir.is_null() {
        return None;
    }
    // SAFETY: pw_dir points into `buf`, NUL-terminated by getpwuid_r.
    let dir = unsafe { std::ffi::CStr::from_ptr(pwd.pw_dir) };
    Some(PathBuf::from(std::ffi::OsStr::new(&*String::from_utf8_lossy(dir.to_bytes()))))
}

/// Binds 127.0.0.1 on the first free port of `first .. first + tries`.
///
/// A port is free when the loopback bind succeeds and no other program holds it on every address
/// (`0.0.0.0` or `::`, as Ollama does with `OLLAMA_HOST=0.0.0.0`): on macOS the loopback bind
/// alone would succeed there and take that program's loopback traffic. The error, when every port
/// is taken, names the range.
pub fn bind_from(first: u16, tries: u16) -> io::Result<TcpListener> {
    let last = first.saturating_add(tries.max(1) - 1);
    for port in first..=last {
        match TcpListener::bind(("127.0.0.1", port)) {
            Ok(listener) if !wildcard_held(port) => return Ok(listener),
            Ok(_) => continue,
            Err(e) if e.kind() == io::ErrorKind::AddrInUse => continue,
            Err(e) => return Err(e),
        }
    }
    let range = if first == last { format!("port {first} is") } else { format!("ports {first} to {last} are all") };
    Err(io::Error::new(io::ErrorKind::AddrInUse, format!("{range} in use by other programs on 127.0.0.1")))
}

/// Whether another socket holds `port` on the IPv4 wildcard address. Probed by a bind with
/// `SO_REUSEADDR` and no listen (nothing is exposed): it fails only while someone else holds
/// `0.0.0.0:port` (or `[::]:port`, which covers IPv4 too).
fn wildcard_held(port: u16) -> bool {
    // SAFETY: plain socket calls on a descriptor owned and closed here.
    unsafe {
        let fd = libc::socket(libc::AF_INET, libc::SOCK_STREAM, 0);
        if fd < 0 {
            return false;
        }
        let one: libc::c_int = 1;
        libc::setsockopt(fd, libc::SOL_SOCKET, libc::SO_REUSEADDR, (&one as *const libc::c_int).cast(), std::mem::size_of::<libc::c_int>() as libc::socklen_t);
        let mut addr: libc::sockaddr_in = std::mem::zeroed();
        #[cfg(any(target_os = "macos", target_os = "ios", target_os = "freebsd"))]
        {
            addr.sin_len = std::mem::size_of::<libc::sockaddr_in>() as u8;
        }
        addr.sin_family = libc::AF_INET as libc::sa_family_t;
        addr.sin_port = port.to_be();
        addr.sin_addr = libc::in_addr { s_addr: libc::INADDR_ANY };
        let rc = libc::bind(fd, (&addr as *const libc::sockaddr_in).cast(), std::mem::size_of::<libc::sockaddr_in>() as libc::socklen_t);
        let errno = io::Error::last_os_error().raw_os_error();
        libc::close(fd);
        rc != 0 && errno == Some(libc::EADDRINUSE)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn scratch(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("earendel-address-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    /// The tests that bind run one at a time: a run found free must stay free for its test.
    static PORTS: std::sync::Mutex<()> = std::sync::Mutex::new(());

    /// A port nobody holds, with the next ones free as well (an ephemeral one, never 11434).
    fn free_run(len: u16) -> u16 {
        'search: loop {
            let first = TcpListener::bind(("127.0.0.1", 0)).unwrap().local_addr().unwrap().port();
            if first > u16::MAX - len {
                continue;
            }
            for p in first..first + len {
                if TcpListener::bind(("127.0.0.1", p)).is_err() || wildcard_held(p) {
                    continue 'search;
                }
            }
            return first;
        }
    }

    #[test]
    fn the_default_is_11434_and_nothing_changes_while_nothing_is_recorded() {
        let dir = scratch("default");
        assert_eq!(DEFAULT_PORT, 11434);
        assert_eq!(resolve(None, &dir), 11434);
        assert_eq!(resolve(Some(""), &dir), 11434);
        assert_eq!(resolve(Some("not a port"), &dir), 11434);
    }

    #[test]
    fn the_recorded_port_is_read_and_the_variable_wins_over_it() {
        let dir = scratch("recorded");
        record_in(&dir, 11435).unwrap();
        assert_eq!(std::fs::read_to_string(dir.join(FILE)).unwrap(), "11435\n");
        assert_eq!(resolve(None, &dir), 11435);
        assert_eq!(resolve(Some("40001"), &dir), 40001);
        // A damaged file is not a port: the default.
        std::fs::write(dir.join(FILE), "eleven\n").unwrap();
        assert_eq!(resolve(None, &dir), 11434);
        std::fs::write(dir.join(FILE), "0").unwrap();
        assert_eq!(resolve(None, &dir), 11434);
    }

    #[test]
    fn with_the_first_port_taken_the_next_free_one_is_bound() {
        let _one = PORTS.lock().unwrap_or_else(|e| e.into_inner());
        let first = free_run(3);
        let held = TcpListener::bind(("127.0.0.1", first)).unwrap();
        let bound = bind_from(first, SCAN).unwrap();
        assert_eq!(bound.local_addr().unwrap().port(), first + 1);
        drop(held);
    }

    #[test]
    fn with_the_first_port_free_it_is_the_one_bound() {
        let _one = PORTS.lock().unwrap_or_else(|e| e.into_inner());
        let first = free_run(2);
        assert_eq!(bind_from(first, SCAN).unwrap().local_addr().unwrap().port(), first);
    }

    /// A socket bound to every address on `port`, as another program's would be; never listening,
    /// so nothing is exposed while the test runs.
    struct Held(libc::c_int);

    impl Drop for Held {
        fn drop(&mut self) {
            unsafe { libc::close(self.0) };
        }
    }

    fn hold_every_address(port: u16, v6: bool) -> Held {
        unsafe {
            if v6 {
                let fd = libc::socket(libc::AF_INET6, libc::SOCK_STREAM, 0);
                let mut a: libc::sockaddr_in6 = std::mem::zeroed();
                a.sin6_len = std::mem::size_of::<libc::sockaddr_in6>() as u8;
                a.sin6_family = libc::AF_INET6 as libc::sa_family_t;
                a.sin6_port = port.to_be();
                assert_eq!(libc::bind(fd, (&a as *const libc::sockaddr_in6).cast(), std::mem::size_of::<libc::sockaddr_in6>() as libc::socklen_t), 0);
                Held(fd)
            } else {
                let fd = libc::socket(libc::AF_INET, libc::SOCK_STREAM, 0);
                let mut a: libc::sockaddr_in = std::mem::zeroed();
                a.sin_len = std::mem::size_of::<libc::sockaddr_in>() as u8;
                a.sin_family = libc::AF_INET as libc::sa_family_t;
                a.sin_port = port.to_be();
                a.sin_addr = libc::in_addr { s_addr: libc::INADDR_ANY };
                assert_eq!(libc::bind(fd, (&a as *const libc::sockaddr_in).cast(), std::mem::size_of::<libc::sockaddr_in>() as libc::socklen_t), 0);
                Held(fd)
            }
        }
    }

    #[test]
    fn a_program_on_every_address_is_not_shared_on_loopback() {
        let _one = PORTS.lock().unwrap_or_else(|e| e.into_inner());
        for v6 in [false, true] {
            let first = free_run(3);
            let held = hold_every_address(first, v6);
            assert!(wildcard_held(first), "v6={v6}");
            assert_eq!(bind_from(first, SCAN).unwrap().local_addr().unwrap().port(), first + 1, "v6={v6}");
            drop(held);
        }
    }

    #[test]
    fn every_port_taken_names_the_range() {
        let _one = PORTS.lock().unwrap_or_else(|e| e.into_inner());
        let first = free_run(2);
        let (_a, _b) = (TcpListener::bind(("127.0.0.1", first)).unwrap(), TcpListener::bind(("127.0.0.1", first + 1)).unwrap());
        let e = bind_from(first, 2).unwrap_err();
        assert_eq!(e.kind(), io::ErrorKind::AddrInUse);
        assert_eq!(e.to_string(), format!("ports {first} to {} are all in use by other programs on 127.0.0.1", first + 1));
        let e = bind_from(first, 1).unwrap_err();
        assert_eq!(e.to_string(), format!("port {first} is in use by other programs on 127.0.0.1"));
    }

    #[test]
    fn port_and_url_read_the_record_through_the_environment() {
        // The only test here that sets variables (none of the others reads them).
        let _one = PORTS.lock().unwrap_or_else(|e| e.into_inner());
        let dir = scratch("environment");
        std::env::set_var("EARENDEL_SUPPORT_DIR", &dir);
        std::env::remove_var(PORT_ENV);
        assert_eq!(support_dir(), dir);
        assert_eq!((port(), url()), (11434, "http://127.0.0.1:11434".to_string()));
        record_in(&dir, 11435).unwrap();
        assert_eq!((port(), url()), (11435, "http://127.0.0.1:11435".to_string()));
        std::env::set_var(PORT_ENV, "40004");
        assert_eq!(port(), 40004);
        std::env::remove_var(PORT_ENV);
        std::env::remove_var("EARENDEL_SUPPORT_DIR");
    }

    #[test]
    fn the_default_is_always_a_live_port() {
        assert!(is_live(DEFAULT_PORT));
        assert_eq!(live_ports()[0], DEFAULT_PORT);
    }
}

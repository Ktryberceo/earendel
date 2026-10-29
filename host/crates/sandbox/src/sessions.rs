//! What the host sessions over a workspace (seam S4: `developer_preview.FrontendPreview`,
//! `developer_api.OwnedAPI`) reach in the Workspace beyond its own Python methods: the lease
//! checks of `_validate_lease` and `_binding`, the lease retirement of `OwnedAPI._run`, the source
//! identities of `OwnedAPI._source_identities`, `_mkdir`, and `_probe`/`_policy`/`_execute`
//! without holding the workspace (Python's API thread runs them outside `ws._lock`).
//!
//! Security review M2 (decision D10, Rust stricter than Python): [`address_guards`]. A lease
//! reserves its port on every other local address too, as [`crate::ports::TestPorts`] does, so a
//! sandboxed program whose policy names the leased port (`(local tcp "localhost:P")` admits P on
//! every address, LEARNINGS 2026-10-20) cannot bind P on the LAN address or a wildcard.

use std::io;
use std::net::{Ipv4Addr, Ipv6Addr, SocketAddr};

use rustix::fs::{Mode, OFlags};
use socket2::{Domain, Socket, Type};

use crate::exec::Sandbox;
use crate::fsops::Failure;
use crate::leases::LoopbackLease;
use crate::ports::{local_addresses, LocalAddress};
use crate::workspace::{Error, ProbeKey, Result, Row, Workspace};
use crate::WorkspaceError;

/// `FrontendPreview._binding(lease)`: `(token, fileno, guard fileno, host, port)` and the
/// `(st_dev, st_ino)` of both listening descriptors.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LeaseBinding {
    pub token: String,
    pub listener_fd: i32,
    pub guard_fd: i32,
    pub host: String,
    pub port: u16,
    pub descriptors: [(u64, u64); 2],
}

/// One row of `OwnedAPI._source_identities()`:
/// `(path, st_dev, st_ino, st_size, st_mtime_ns, st_ctime_ns, st_mode)`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SourceIdentity {
    pub path: String,
    pub dev: u64,
    pub ino: u64,
    pub size: i64,
    pub mtime_ns: i128,
    pub ctime_ns: i128,
    pub mode: u32,
}

impl Workspace {
    /// `str(self.root)`
    pub fn root_text(&self) -> &str {
        &self.root_text
    }

    /// The part of `_validate_lease` that needs the workspace: `lease._workspace is ws and
    /// ws._loopback_leases.get(lease._token) is lease and not lease._revoked` and its
    /// `(token, fileno, guard fileno, *endpoint)` in `ws._lease_snapshot()`. Returns the endpoint.
    pub fn current_lease(&self, lease: &LoopbackLease) -> Option<(String, u16)> {
        if !lease.belongs_to(&self.shared) || lease.revoked() {
            return None;
        }
        let current = self
            .shared()
            .loopback_leases
            .iter()
            .any(|(token, sockets)| token == lease.token() && lease.is_sockets(sockets));
        if !current {
            return None;
        }
        let (host, port) = lease.endpoint();
        let (listener_fd, guard_fd) = (lease.fileno(), lease.guard_fileno());
        let listed = self.lease_snapshot().into_iter().any(|row| {
            row.token == lease.token()
                && row.listener_fd == listener_fd
                && row.guard_fd == guard_fd
                && row.host == host
                && row.port == port
        });
        listed.then_some((host, port))
    }

    /// `FrontendPreview._binding(lease)`; `None` where Python's `os.fstat` raises.
    pub fn lease_binding(lease: &LoopbackLease) -> Option<LeaseBinding> {
        let descriptors = lease.descriptor_ids()?;
        let (host, port) = lease.endpoint();
        Some(LeaseBinding {
            token: lease.token().to_owned(),
            listener_fd: lease.fileno(),
            guard_fd: lease.guard_fileno(),
            host,
            port,
            descriptors,
        })
    }

    /// The `finally` of `OwnedAPI._run` (and its `_rollback_allocation`): `lease._revoked = True`,
    /// close both sockets, `ws._api_sessions.pop(token)`, `ws._loopback_leases.pop(token)`,
    /// `ws._probe_cache.clear()`.
    pub fn retire_lease(&self, lease: &LoopbackLease) {
        lease.retire();
        let mut state = self.shared();
        state
            .api_sessions
            .retain(|(token, _)| token != lease.token());
        state
            .loopback_leases
            .retain(|(token, _)| token != lease.token());
        state.probe_cache.clear();
    }

    /// `_mkdir(relative)` (internal paths).
    pub fn mkdir_internal(&self, relative: &str) -> Result<()> {
        Ok(self.root.mkdir(relative)?)
    }

    /// `OwnedAPI._source_identities()` over `rows`: each file opened no-follow through `_parent`,
    /// a regular file with one link, else `unsafe_path`.
    pub fn source_identities(&self, rows: &[Row]) -> Result<Vec<SourceIdentity>> {
        let mut result = Vec::with_capacity(rows.len());
        for row in rows {
            let identity = self.root.parent(&row.path, false, false, |parent, name| {
                let fd = rustix::fs::openat(
                    parent,
                    name,
                    OFlags::RDONLY | OFlags::NOFOLLOW | OFlags::CLOEXEC,
                    Mode::empty(),
                )?;
                let info = rustix::fs::fstat(&fd)?;
                let mode = info.st_mode as u32;
                if mode & libc::S_IFMT as u32 != libc::S_IFREG as u32 || info.st_nlink != 1 {
                    return Err(Failure::Workspace(WorkspaceError::UnsafePath));
                }
                let nanos = |seconds: i64, fraction: i64| {
                    i128::from(seconds) * 1_000_000_000 + i128::from(fraction)
                };
                Ok(SourceIdentity {
                    path: row.path.clone(),
                    dev: info.st_dev as u64,
                    ino: info.st_ino,
                    size: info.st_size,
                    mtime_ns: nanos(info.st_mtime, info.st_mtime_nsec),
                    ctime_ns: nanos(info.st_ctime, info.st_ctime_nsec),
                    mode,
                })
            })?;
            result.push(identity);
        }
        Ok(result)
    }

    /// What `_policy`, `_probe` and `_execute` read, taken under the owner's lock so the long
    /// run itself does not hold the workspace (Python's API thread awaits them unlocked).
    pub fn sandbox_snapshot(&self) -> Sandbox {
        self.sandbox()
    }

    /// The `_probe` cache key `(loopback, gui, False, False, lease snapshot if loopback)`, and
    /// whether that key is cached.
    pub(crate) fn probe_lookup(&self, loopback: bool, gui: bool) -> (ProbeKey, bool) {
        let key = (
            loopback,
            gui,
            false,
            false,
            if loopback {
                self.lease_snapshot()
            } else {
                Vec::new()
            },
        );
        let cached = self.shared().probe_cache.contains(&key);
        (key, cached)
    }

    /// `self._probe_cache.add(key)` after a verified probe.
    pub(crate) fn probe_remember(&self, key: ProbeKey) {
        self.shared().probe_cache.insert(key);
    }
}

/// `_probe(private, loopback, gui)` with the workspace lock held only around its cache: `lock`
/// returns the workspace guard (the owner's mutex). Errors of the canary run are `False`, as
/// Python's `_probe` maps them; an escaping policy write error is passed on.
pub fn probe_unlocked<G: std::ops::Deref<Target = Workspace>>(
    lock: impl Fn() -> G,
    private: &std::path::Path,
    loopback: bool,
    gui: bool,
) -> Result<bool> {
    let (key, sandbox) = {
        let workspace = lock();
        let (key, cached) = workspace.probe_lookup(loopback, gui);
        if cached {
            return Ok(true);
        }
        (key, workspace.sandbox_snapshot())
    };
    let verified = match crate::probe::probe(&sandbox, private, loopback, gui, false, false, &[]) {
        Ok(verified) => verified,
        Err(crate::exec::ExecError::Policy(error)) => return Err(Error::from(error)),
        Err(_) => false,
    };
    if verified {
        lock().probe_remember(key);
    }
    Ok(verified)
}

/// Review M2 (D10): sockets bound on `port` at the wildcards `0.0.0.0` and `[::]` and at every local address
/// but the loopbacks (the lease holds 127.0.0.1 and [::1] itself). Each sets `SO_REUSEADDR` (so it
/// can share the port with the lease's exact-address listener) and none listens, so a stray
/// connection is refused. On BSD sockets an exact address already bound cannot be bound again
/// without `SO_REUSEPORT` on both sockets, which these never set: a sandboxed program can then
/// bind the leased port nowhere but on the lease's own socket. An address that appears after the
/// lease was taken is not covered (the residual risk `_TestPorts` documents too). Unlike
/// `_TestPorts`, whose wildcards are bound first and without `SO_REUSEADDR`, these come after the
/// lease's 127.0.0.1 listener (bound without it, as in Python), and BSD refuses a wildcard without
/// `SO_REUSEADDR` next to an exact address on the same port; the exact-address rule gives the same
/// protection (measured: `d10_m2_*` tests, `tests/rust_port/preview/lease_lan.py`).
pub(crate) fn address_guards(port: u16) -> io::Result<Vec<Socket>> {
    let mut addresses: Vec<SocketAddr> = vec![
        (Ipv4Addr::UNSPECIFIED, port).into(),
        (Ipv6Addr::UNSPECIFIED, port).into(),
    ];
    for address in local_addresses()? {
        if address == LocalAddress::V4(Ipv4Addr::LOCALHOST)
            || address == LocalAddress::V6(Ipv6Addr::LOCALHOST, 0)
        {
            continue;
        }
        addresses.push(address.with_port(port));
    }
    let mut guards = Vec::with_capacity(addresses.len());
    for address in addresses {
        let socket = Socket::new(
            if address.is_ipv6() {
                Domain::IPV6
            } else {
                Domain::IPV4
            },
            Type::STREAM,
            None,
        )?;
        if address.is_ipv6() {
            socket.set_only_v6(true)?;
        }
        socket.set_reuse_address(true)?;
        match socket.bind(&address.into()) {
            Ok(()) => guards.push(socket),
            // Not bindable by anyone: nothing to guard.
            Err(error) if error.raw_os_error() == Some(libc::EADDRNOTAVAIL) => {}
            Err(error) => return Err(error),
        }
    }
    Ok(guards)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn bind(address: SocketAddr, reuse: bool) -> io::Result<Socket> {
        let socket = Socket::new(
            if address.is_ipv6() {
                Domain::IPV6
            } else {
                Domain::IPV4
            },
            Type::STREAM,
            None,
        )?;
        if address.is_ipv6() {
            socket.set_only_v6(true)?;
        }
        socket.set_reuse_address(reuse)?;
        socket.bind(&address.into())?;
        Ok(socket)
    }

    /// Review M2: with the guards a program setting SO_REUSEADDR (as Node does)
    /// binds the leased port on no other address; without them it can (the Python gap).
    #[test]
    fn d10_m2_leased_port_cannot_be_bound_on_other_addresses() {
        let held = bind((Ipv4Addr::LOCALHOST, 0).into(), false).unwrap();
        let port = held.local_addr().unwrap().as_socket().unwrap().port();
        let mut others: Vec<SocketAddr> = vec![
            (Ipv4Addr::UNSPECIFIED, port).into(),
            (Ipv6Addr::UNSPECIFIED, port).into(),
        ];
        others.extend(
            local_addresses()
                .unwrap()
                .into_iter()
                .filter(|a| {
                    !matches!(a, LocalAddress::V4(ip) if ip.is_loopback())
                        && !matches!(a, LocalAddress::V6(ip, _) if ip.is_loopback())
                })
                .map(|a| a.with_port(port)),
        );
        // The gap: without guards the wildcard is bindable next to 127.0.0.1:P.
        assert!(
            bind(others[0], true).is_ok(),
            "the unguarded wildcard must be bindable (Python's behaviour)"
        );
        let guards = address_guards(port).unwrap();
        assert!(guards.len() >= 2);
        for address in &others {
            match bind(*address, true) {
                Ok(_) => panic!("{address} was bindable under the guards"),
                Err(error) => assert!(
                    matches!(
                        error.raw_os_error(),
                        Some(libc::EADDRINUSE) | Some(libc::EADDRNOTAVAIL)
                    ),
                    "{address}: {error}"
                ),
            }
        }
        drop(guards);
        drop(held);
    }
}

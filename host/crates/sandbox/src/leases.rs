//! Loopback leases: `_LoopbackLease`, `_lease_loopback_listener`, `_lease_snapshot`,
//! `_release_loopback_leases` and the `_api_sessions` bookkeeping.
//!
//! A lease is a host-only listener capability, never constructed from planner ports. SBPL
//! accepts localhost, not numeric host addresses, so a lease reserves BOTH families on its port
//! so the allowed port cannot name an unrelated IPv4/IPv6 server. While a run uses it, closing
//! it only revokes it (the run is cancelled through `_lease_cancel`); its sockets close when the
//! run releases its leases.

use std::net::{Ipv4Addr, Ipv6Addr, SocketAddr};
use std::os::fd::AsRawFd;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, Weak};

use socket2::{Domain, Socket, Type};

use crate::exec::uuid4_hex;
use crate::workspace::{Error, Result, Shared, Workspace};
use crate::WorkspaceError;

/// One row of `_lease_snapshot()`: `(token, listener fd, guard fd, host, port)`.
#[derive(Debug, Clone, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub struct SnapshotRow {
    pub token: String,
    pub listener_fd: i32,
    pub guard_fd: i32,
    pub host: String,
    pub port: u16,
}

/// The sockets of one lease, shared by the holder's [`LoopbackLease`] and the workspace.
#[derive(Debug)]
pub struct LeaseSockets {
    token: String,
    listener: Mutex<Option<Socket>>,
    guard: Mutex<Option<Socket>>,
    /// `self._endpoint`: `('127.0.0.1' | '::1', port)`.
    endpoint: (String, u16),
    revoked: AtomicBool,
    /// Review M2 (D10, Rust only): the port held on the wildcards and every other local address
    /// ([`crate::sessions::address_guards`]); closed with the listener and the guard.
    address_guards: Mutex<Vec<Socket>>,
}

impl LeaseSockets {
    fn open(ipv6: bool) -> std::io::Result<LeaseSockets> {
        let (domain, other) = if ipv6 {
            (Domain::IPV6, Domain::IPV4)
        } else {
            (Domain::IPV4, Domain::IPV6)
        };
        let listener = Socket::new(domain, Type::STREAM, None)?;
        let guard = Socket::new(other, Type::STREAM, None)?;
        if ipv6 { &listener } else { &guard }.set_only_v6(true)?;
        let local: SocketAddr = if ipv6 {
            (Ipv6Addr::LOCALHOST, 0).into()
        } else {
            (Ipv4Addr::LOCALHOST, 0).into()
        };
        listener.bind(&local.into())?;
        let port = listener
            .local_addr()?
            .as_socket()
            .map(|a| a.port())
            .ok_or(std::io::ErrorKind::InvalidData)?;
        let other_address: SocketAddr = if ipv6 {
            (Ipv4Addr::LOCALHOST, port).into()
        } else {
            (Ipv6Addr::LOCALHOST, port).into()
        };
        guard.bind(&other_address.into())?;
        listener.listen(8)?;
        guard.listen(8)?;
        let address_guards = crate::sessions::address_guards(port)?;
        Ok(LeaseSockets {
            token: uuid4_hex(),
            listener: Mutex::new(Some(listener)),
            guard: Mutex::new(Some(guard)),
            endpoint: (if ipv6 { "::1" } else { "127.0.0.1" }.to_owned(), port),
            revoked: AtomicBool::new(false),
            address_guards: Mutex::new(address_guards),
        })
    }

    fn close_sockets(&self) {
        self.listener
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .take();
        self.guard.lock().unwrap_or_else(|e| e.into_inner()).take();
        self.address_guards
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .clear();
    }

    fn fd(slot: &Mutex<Option<Socket>>) -> i32 {
        slot.lock()
            .unwrap_or_else(|e| e.into_inner())
            .as_ref()
            .map_or(-1, |s| s.as_raw_fd())
    }

    fn name(slot: &Mutex<Option<Socket>>) -> Option<(String, u16)> {
        let held = slot.lock().unwrap_or_else(|e| e.into_inner());
        let address = held.as_ref()?.local_addr().ok()?.as_socket()?;
        Some((address.ip().to_string(), address.port()))
    }
}

/// `_LoopbackLease`: the holder's handle.
#[derive(Debug, Clone)]
pub struct LoopbackLease {
    inner: Arc<LeaseSockets>,
    shared: Weak<Mutex<Shared>>,
}

impl LoopbackLease {
    /// `lease._token`
    pub fn token(&self) -> &str {
        &self.inner.token
    }

    /// `lease._endpoint`
    pub fn endpoint(&self) -> (String, u16) {
        self.inner.endpoint.clone()
    }

    /// `lease.fileno()`: the listener's descriptor, -1 once closed.
    pub fn fileno(&self) -> i32 {
        LeaseSockets::fd(&self.inner.listener)
    }

    /// `lease._guard.fileno()`
    pub fn guard_fileno(&self) -> i32 {
        LeaseSockets::fd(&self.inner.guard)
    }

    /// `lease._revoked`
    pub fn revoked(&self) -> bool {
        self.inner.revoked.load(Ordering::SeqCst)
    }

    /// Run `body` with the real listener (future host API servers accept on it), if still open.
    /// The body gets a duplicate descriptor of it, so a blocking `accept` never holds the lease's
    /// state (the snapshot and `close` stay immediate); the duplicate closes when the body ends.
    pub fn with_listener<T>(&self, body: impl FnOnce(&Socket) -> T) -> Option<T> {
        let duplicate = self
            .inner
            .listener
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .as_ref()?
            .try_clone()
            .ok()?;
        Some(body(&duplicate))
    }

    /// `lease.listener.close()` alone (tests: a closed descriptor must not keep the capability).
    #[cfg(test)]
    pub(crate) fn close_listener_only(&self) {
        self.inner
            .listener
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .take();
    }

    /// `close()`: keep the port reserved until a running sandbox has been terminated.
    pub fn close(&self) {
        let Some(shared) = self.shared.upgrade() else {
            return;
        };
        let api_cancel = {
            let mut state = shared.lock().unwrap_or_else(|e| e.into_inner());
            let current = state.loopback_leases.iter().any(|(token, lease)| {
                *token == self.inner.token && Arc::ptr_eq(lease, &self.inner)
            });
            if !current || self.revoked() {
                return;
            }
            self.inner.revoked.store(true, Ordering::SeqCst);
            state.probe_cache.clear();
            let api_cancel = state
                .api_sessions
                .iter()
                .find(|(token, _)| *token == self.inner.token)
                .map(|(_, cancel)| cancel.clone());
            if api_cancel.is_none() {
                if state.running {
                    if let Some(cancel) = &state.lease_cancel {
                        cancel.set();
                    }
                } else {
                    self.inner.close_sockets();
                    state
                        .loopback_leases
                        .retain(|(token, _)| *token != self.inner.token);
                }
            }
            api_cancel
        };
        // Python calls it under its re-entrant lock; here after releasing the mutex, so a
        // callback that touches the workspace cannot deadlock.
        if let Some(cancel) = api_cancel {
            cancel();
        }
    }
}

impl Workspace {
    /// `_lease_loopback_listener(ipv6)`: allocate a one-run host capability, retaining its real
    /// listener/FD. Future host API servers may use listener directly; close via the lease,
    /// never close/rebind its socket while a sandbox is using the capability. No caller/model
    /// port, address or persisted receipt grants this authority.
    pub fn lease_loopback_listener(&mut self, ipv6: bool) -> Result<LoopbackLease> {
        let mut state = self.shared();
        if state.running {
            return Err(WorkspaceError::WorkspaceBusy.into());
        }
        let mut opened = None;
        for _ in 0..8 {
            if let Ok(sockets) = LeaseSockets::open(ipv6) {
                opened = Some(sockets);
                break;
            }
        }
        let sockets =
            Arc::new(opened.ok_or(Error::Workspace(WorkspaceError::LoopbackLeaseUnavailable))?);
        state
            .loopback_leases
            .push((sockets.token.clone(), sockets.clone()));
        state.probe_cache.clear();
        Ok(LoopbackLease {
            inner: sockets,
            shared: Arc::downgrade(&self.shared),
        })
    }

    /// `_lease_snapshot()`: the live, unrevoked leases whose sockets still have their endpoints.
    pub fn lease_snapshot(&self) -> Vec<SnapshotRow> {
        let state = self.shared();
        let mut rows: Vec<SnapshotRow> = Vec::new();
        for (token, lease) in &state.loopback_leases {
            if lease.revoked.load(Ordering::SeqCst) {
                continue;
            }
            let other = if lease.endpoint.0 == "127.0.0.1" {
                "::1"
            } else {
                "127.0.0.1"
            };
            let (listener_fd, guard_fd) = (
                LeaseSockets::fd(&lease.listener),
                LeaseSockets::fd(&lease.guard),
            );
            if listener_fd < 0
                || guard_fd < 0
                || LeaseSockets::name(&lease.listener) != Some(lease.endpoint.clone())
                || LeaseSockets::name(&lease.guard) != Some((other.to_owned(), lease.endpoint.1))
            {
                continue;
            }
            rows.push(SnapshotRow {
                token: token.clone(),
                listener_fd,
                guard_fd,
                host: lease.endpoint.0.clone(),
                port: lease.endpoint.1,
            });
        }
        rows.sort();
        rows
    }

    /// `_release_loopback_leases()`: revoke every lease; close those no API session holds.
    pub fn release_loopback_leases(&self) {
        let callbacks: Vec<Arc<dyn Fn() + Send + Sync>> = {
            let mut state = self.shared();
            let had_leases = !state.loopback_leases.is_empty();
            let mut callbacks = Vec::new();
            for (token, lease) in &state.loopback_leases {
                lease.revoked.store(true, Ordering::SeqCst);
                if let Some((_, cancel)) = state.api_sessions.iter().find(|(t, _)| t == token) {
                    callbacks.push(cancel.clone());
                    continue;
                }
                lease.close_sockets();
            }
            let sessions: Vec<String> = state.api_sessions.iter().map(|(t, _)| t.clone()).collect();
            state
                .loopback_leases
                .retain(|(token, _)| sessions.contains(token));
            if had_leases {
                state.probe_cache.clear();
            }
            callbacks
        };
        for cancel in callbacks {
            cancel();
        }
    }

    /// `self._api_sessions[token] = cancel`: an owned API server holds the lease `token`.
    pub fn register_api_session(&self, token: &str, cancel: Arc<dyn Fn() + Send + Sync>) {
        let mut state = self.shared();
        state.api_sessions.retain(|(t, _)| t != token);
        state.api_sessions.push((token.to_owned(), cancel));
    }

    /// `self._api_sessions.pop(token, None)`
    pub fn remove_api_session(&self, token: &str) {
        self.shared().api_sessions.retain(|(t, _)| t != token);
    }

    /// The tokens of `self._loopback_leases`, in insertion order.
    pub fn lease_tokens(&self) -> Vec<String> {
        self.shared()
            .loopback_leases
            .iter()
            .map(|(token, _)| token.clone())
            .collect()
    }

    /// `bool(self._api_sessions)`
    pub fn has_api_sessions(&self) -> bool {
        !self.shared().api_sessions.is_empty()
    }

    /// `len(self._probe_cache)` (tests).
    pub fn probe_cache_len(&self) -> usize {
        self.shared().probe_cache.len()
    }

    /// `self._probe_cache.clear()`
    pub fn clear_probe_cache(&self) {
        self.shared().probe_cache.clear();
    }
}

// ---------------------------------------------------------------------------------------------
// For crate::sessions (preview and owned API, S4)

impl LoopbackLease {
    /// `lease._workspace is ws`
    pub(crate) fn belongs_to(&self, shared: &Arc<Mutex<Shared>>) -> bool {
        std::ptr::eq(self.shared.as_ptr(), Arc::as_ptr(shared))
    }

    /// `ws._loopback_leases.get(token) is lease`
    pub(crate) fn is_sockets(&self, sockets: &Arc<LeaseSockets>) -> bool {
        Arc::ptr_eq(&self.inner, sockets)
    }

    /// `(st_dev, st_ino)` of the listener and the guard (`os.fstat`), while both are open.
    pub(crate) fn descriptor_ids(&self) -> Option<[(u64, u64); 2]> {
        let id = |slot: &Mutex<Option<Socket>>| -> Option<(u64, u64)> {
            let held = slot.lock().unwrap_or_else(|e| e.into_inner());
            let info = rustix::fs::fstat(held.as_ref()?).ok()?;
            Some((info.st_dev as u64, info.st_ino))
        };
        Some([id(&self.inner.listener)?, id(&self.inner.guard)?])
    }

    /// `lease._revoked = True; lease.listener.close(); lease._guard.close()`
    pub(crate) fn retire(&self) {
        self.inner.revoked.store(true, Ordering::SeqCst);
        self.inner.close_sockets();
    }

    /// `lease.listener.close()` alone, without revoking (Python callers may close the socket
    /// directly; the capability must then be refused). The M2 guards go with the last socket.
    pub fn close_listener(&self) {
        self.inner
            .listener
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .take();
        self.drop_guards_when_closed();
    }

    /// `lease._guard.close()` alone, without revoking.
    pub fn close_guard(&self) {
        self.inner
            .guard
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .take();
        self.drop_guards_when_closed();
    }

    fn drop_guards_when_closed(&self) {
        if self.fileno() < 0 && self.guard_fileno() < 0 {
            self.inner
                .address_guards
                .lock()
                .unwrap_or_else(|e| e.into_inner())
                .clear();
        }
    }
}

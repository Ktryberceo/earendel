//! Parity tooling only: Rust Workspaces held together with their preview and owned-API sessions,
//! driven by JSON lines on stdin, so the unchanged `test_developer_preview` and
//! `test_developer_api` run against Rust (`tests/rust_port/preview/`). Preview, API and
//! Workspace live in this one process: the lease's listener and the workspace's directory
//! descriptors are shared in process, as in Python.
//!
//! The protocol is the whole protocol of `earendel-sandbox-helper` (its source is compiled into
//! this binary as a module, so every `RustWorkspace` method works unchanged; the copied-data
//! store is the Rust one, as in `earendel-workspace-helper`, unless `new` asks for
//! `"store": "python"`), plus:
//! - `lease_fds {handle, token}`: a duplicate of the lease's listener goes to the proxy over the
//!   descriptor channel (`$EARENDEL_PREVIEW_FD_CHANNEL`, a Unix socket, SCM_RIGHTS), so Python
//!   test servers can accept on it; `lease_close_listener` / `lease_close_guard` close one
//!   socket without revoking (Python's `lease.listener.close()`).
//! - `preview_new {handle, api}`, `preview_call {preview, method}`, `thread_alive`/`thread_join {thread}`;
//! - `api_new {handle}`, `api_call {api, method, startup, lifetime}`; `object_drop {object}`;
//! - `lease_info {handle, token}` (with the guard's descriptor), `lease_tokens {handle}` (waits
//!   for the workspace lock, unlike `state`).
//!
//! JSON boundary: `api` is `{"handle", "token"}` naming a lease object the proxy handed out
//! (identity-checked on the Python side), or anything else, which is not a lease: Python's
//! `type(lease) is not _LoopbackLease` (`invalid_preview_capability`). A preview over something
//! that is not a workspace proxy is `invalid_preview_workspace`, as `type(workspace) is not
//! Workspace`. Every request runs on its own thread; replies carry the request id.

use std::collections::HashMap;
use std::io::BufRead;
use std::os::fd::{AsRawFd, RawFd};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

use earendel_host::developer_api::{ApiError, Limits, OwnedApi};
use earendel_host::developer_preview::{FrontendPreview, PreviewError, ThreadFlag};
use earendel_sandbox::leases::LoopbackLease;
use serde_json::{json, Value};

#[allow(dead_code, unused_imports)]
#[path = "../../../sandbox/src/bin/earendel-sandbox-helper.rs"]
mod sandbox_helper;

use sandbox_helper::{error_json, failure, Held, Link, Registry};

// The Rust copied-data store (earendel-data), as in earendel-workspace-helper: one helper then
// serves every Workspace of a combined run (the removed tests/rust_port/run_all.py), previews and data alike.
use sandbox_helper as helper;
#[path = "../../../data/src/bin/support/store_ops.rs"]
mod store_ops;

enum Object {
    Preview(Arc<FrontendPreview>, u64),
    Api(Arc<OwnedApi>, u64),
    Thread(Arc<ThreadFlag>),
}

/// What this helper adds to the sandbox helper's registry.
struct Sessions {
    workspaces: Arc<Registry>,
    link: Arc<Link>,
    objects: Mutex<HashMap<u64, Arc<Object>>>,
    next: AtomicU64,
    channel: Option<RawFd>,
    channel_lock: Mutex<()>,
}

fn preview_error(error: &PreviewError) -> Value {
    match error {
        PreviewError::Preview(code) => failure("PreviewError", code),
        PreviewError::Workspace(error) => error_json(error),
    }
}

fn api_error(error: &ApiError) -> Value {
    match error {
        ApiError::Api(code) => failure("OwnedAPIError", code),
        ApiError::Workspace(error) => error_json(error),
    }
}

fn lease_json(lease: &LoopbackLease) -> Value {
    let (host, port) = lease.endpoint();
    json!({"token": lease.token(), "endpoint": [host, port], "fileno": lease.fileno(), "guard_fileno": lease.guard_fileno(), "revoked": lease.revoked()})
}

impl Sessions {
    fn held(&self, handle: &Value) -> Result<Arc<Held>, Value> {
        self.workspaces.held(handle)
    }

    fn object(&self, id: &Value) -> Result<Arc<Object>, Value> {
        let id = id.as_u64().unwrap_or(0);
        self.objects.lock().unwrap_or_else(|e| e.into_inner()).get(&id).cloned().ok_or_else(|| failure("ValueError", "unknown object"))
    }

    fn put(&self, object: Object) -> u64 {
        let id = self.next.fetch_add(1, Ordering::SeqCst) + 1;
        self.objects.lock().unwrap_or_else(|e| e.into_inner()).insert(id, Arc::new(object));
        id
    }

    /// Remember a lease so Python proxies can name it by `(handle, token)`.
    fn remember(&self, handle: u64, lease: &LoopbackLease) {
        if let Ok(held) = self.held(&json!(handle)) {
            held.leases.lock().unwrap_or_else(|e| e.into_inner()).insert(lease.token().to_owned(), lease.clone());
        }
    }

    fn lease(&self, handle: &Value, token: &Value) -> Option<LoopbackLease> {
        let held = self.held(handle).ok()?;
        let leases = held.leases.lock().unwrap_or_else(|e| e.into_inner());
        leases.get(token.as_str()?).cloned()
    }
}

/// Send one descriptor over the channel (SCM_RIGHTS).
fn send_fd(channel: RawFd, fd: RawFd) -> std::io::Result<()> {
    let mut byte = *b"F";
    let mut iov = libc::iovec { iov_base: byte.as_mut_ptr().cast(), iov_len: 1 };
    // SAFETY: CMSG_SPACE is a pure size computation.
    let space = unsafe { libc::CMSG_SPACE(std::mem::size_of::<RawFd>() as u32) } as usize;
    let mut control = vec![0u8; space];
    // SAFETY: an all-zero msghdr is valid; the fields set below point at live buffers.
    let mut message: libc::msghdr = unsafe { std::mem::zeroed() };
    message.msg_iov = &mut iov;
    message.msg_iovlen = 1;
    message.msg_control = control.as_mut_ptr().cast();
    message.msg_controllen = space as libc::socklen_t;
    // SAFETY: `control` holds CMSG_SPACE(sizeof fd) bytes, so the first header and its data fit.
    unsafe {
        let header = libc::CMSG_FIRSTHDR(&message);
        (*header).cmsg_level = libc::SOL_SOCKET;
        (*header).cmsg_type = libc::SCM_RIGHTS;
        (*header).cmsg_len = libc::CMSG_LEN(std::mem::size_of::<RawFd>() as u32) as libc::socklen_t;
        std::ptr::write_unaligned(libc::CMSG_DATA(header).cast::<RawFd>(), fd);
    }
    // SAFETY: `message` describes valid buffers for the duration of the call.
    let sent = unsafe { libc::sendmsg(channel, &message, 0) };
    if sent < 0 {
        return Err(std::io::Error::last_os_error());
    }
    Ok(())
}

fn preview_call(sessions: &Sessions, preview: &FrontendPreview, handle: u64, method: &str) -> Result<Value, Value> {
    Ok(match method {
        "start" => preview.start().map_err(|e| preview_error(&e))?.to_json(),
        "stop" => {
            preview.stop().map_err(|e| preview_error(&e))?;
            Value::Null
        }
        "busy" => json!(preview.busy()),
        "_lease" => match preview.lease() {
            Some(lease) => {
                sessions.remember(handle, &lease);
                lease_json(&lease)
            }
            None => Value::Null,
        },
        "_thread" => match preview.thread() {
            Some(flag) => json!(sessions.put(Object::Thread(flag))),
            None => Value::Null,
        },
        "_connections" => json!(preview.connection_count()),
        other => return Err(failure("AttributeError", other)),
    })
}

fn api_call(sessions: &Sessions, api: &OwnedApi, handle: u64, method: &str, request: &Value) -> Result<Value, Value> {
    Ok(match method {
        "start" => {
            let mut limits = Limits::default();
            if let Some(startup) = request["startup"].as_f64() {
                limits.startup = startup;
            }
            if let Some(lifetime) = request["lifetime"].as_f64() {
                limits.lifetime = lifetime;
            }
            let lease = api.start(limits).map_err(|e| api_error(&e))?;
            sessions.remember(handle, &lease);
            lease_json(&lease)
        }
        "stop" => {
            api.stop().map_err(|e| api_error(&e))?;
            Value::Null
        }
        "busy" => json!(api.busy()),
        "lease" => {
            let lease = api.lease().map_err(|e| api_error(&e))?;
            sessions.remember(handle, &lease);
            lease_json(&lease)
        }
        "_process" => match api.process() {
            Some(process) => json!({"pid": process.pid, "exited": process.exited}),
            None => Value::Null,
        },
        "_reason" => json!(api.reason()),
        "result" => api.result().unwrap_or(Value::Null),
        "source_fingerprint" => json!(api.source_fingerprint()),
        "_ready" => {
            let (reader, writer) = api.ready_descriptors();
            json!({"reader": reader, "writer": writer})
        }
        other => return Err(failure("AttributeError", other)),
    })
}

/// One of this helper's own operations; `None` for the sandbox helper's.
fn own(sessions: &Sessions, request: &Value) -> Option<Result<Value, Value>> {
    let op = request["op"].as_str().unwrap_or("");
    let handle = request["handle"].as_u64().unwrap_or(0);
    Some((|| match op {
        "lease_info" => Ok(sessions.lease(&request["handle"], &request["token"]).map(|l| lease_json(&l)).unwrap_or(Value::Null)),
        "lease_tokens" => {
            let held = sessions.held(&request["handle"])?;
            let tokens = held.workspace.lock().unwrap_or_else(|e| e.into_inner()).lease_tokens();
            Ok(json!(tokens))
        }
        "lease_close_listener" | "lease_close_guard" => Ok(sessions
            .lease(&request["handle"], &request["token"])
            .map(|lease| {
                if op == "lease_close_listener" {
                    lease.close_listener();
                } else {
                    lease.close_guard();
                }
                lease_json(&lease)
            })
            .unwrap_or(Value::Null)),
        "lease_fds" => {
            let lease = sessions.lease(&request["handle"], &request["token"]).ok_or_else(|| failure("ValueError", "unknown lease"))?;
            let channel = sessions.channel.ok_or_else(|| failure("ValueError", "no descriptor channel"))?;
            let _held = sessions.channel_lock.lock().unwrap_or_else(|e| e.into_inner());
            match lease.with_listener(|listener| send_fd(channel, listener.as_raw_fd())) {
                Some(Ok(())) => Ok(json!(true)),
                Some(Err(error)) => Err(json!({"type": "OSError", "errno": error.raw_os_error().unwrap_or(libc::EIO)})),
                None => Ok(json!(false)),
            }
        }
        "preview_new" => {
            let Ok(held) = sessions.held(&request["handle"]) else { return Err(failure("PreviewError", "invalid_preview_workspace")) };
            let api = match &request["api"] {
                Value::Null => None,
                reference => Some(sessions.lease(&reference["handle"], &reference["token"]).ok_or_else(|| failure("PreviewError", "invalid_preview_capability"))?),
            };
            let preview = FrontendPreview::new(held.workspace.clone(), api).map_err(|e| preview_error(&e))?;
            Ok(json!(sessions.put(Object::Preview(Arc::new(preview), handle))))
        }
        "preview_call" => match &*sessions.object(&request["preview"])? {
            Object::Preview(preview, handle) => preview_call(sessions, preview, *handle, request["method"].as_str().unwrap_or("")),
            _ => Err(failure("ValueError", "not a preview")),
        },
        "thread_alive" => match &*sessions.object(&request["thread"])? {
            Object::Thread(flag) => Ok(json!(flag.is_alive())),
            _ => Err(failure("ValueError", "not a thread")),
        },
        "thread_join" => match &*sessions.object(&request["thread"])? {
            Object::Thread(flag) => Ok(json!(flag.wait(std::time::Duration::from_secs_f64(request["timeout"].as_f64().unwrap_or(0.0).clamp(0.0, 3600.0))))),
            _ => Err(failure("ValueError", "not a thread")),
        },
        "api_new" => {
            let held = sessions.held(&request["handle"]).map_err(|_| failure("OwnedAPIError", "invalid_api_workspace"))?;
            Ok(json!(sessions.put(Object::Api(Arc::new(OwnedApi::new(held.workspace.clone())), handle))))
        }
        "api_call" => match &*sessions.object(&request["api"])? {
            Object::Api(api, handle) => api_call(sessions, api, *handle, request["method"].as_str().unwrap_or(""), request),
            _ => Err(failure("ValueError", "not an API")),
        },
        "object_drop" => {
            let removed = sessions.objects.lock().unwrap_or_else(|e| e.into_inner()).remove(&request["object"].as_u64().unwrap_or(0));
            drop(removed); // a preview or API stops when dropped
            Ok(Value::Null)
        }
        _ => Err(Value::Null),
    })())
    .filter(|result| !matches!(result, Err(Value::Null)))
}

fn main() {
    sandbox_helper::use_rust_store(store_ops::factory);
    let channel = std::env::var("EARENDEL_PREVIEW_FD_CHANNEL").ok().and_then(|v| v.parse::<RawFd>().ok());
    let link = Arc::new(Link { out: Mutex::new(std::io::stdout()), next_callback: AtomicU64::new(1), waiting: Mutex::new(HashMap::new()) });
    let sessions = Arc::new(Sessions {
        workspaces: Arc::new(Registry::default()),
        link: link.clone(),
        objects: Mutex::new(HashMap::new()),
        next: AtomicU64::new(1_000_000),
        channel,
        channel_lock: Mutex::new(()),
    });
    for line in std::io::stdin().lock().lines() {
        let Ok(line) = line else { break };
        if line.trim().is_empty() {
            continue;
        }
        let request: Value = match serde_json::from_str(&line) {
            Ok(request) => request,
            Err(error) => {
                link.send(&json!({"id": 0, "error": failure("ValueError", &error.to_string())}));
                continue;
            }
        };
        let sessions = sessions.clone();
        // Own operations block (start waits for the runner, stop joins threads): each runs on
        // its own thread; the sandbox helper's operations keep their own threading.
        if ["lease_info", "lease_tokens", "lease_close_listener", "lease_close_guard", "lease_fds", "preview_new", "preview_call", "thread_alive", "thread_join", "api_new", "api_call", "object_drop"]
            .contains(&request["op"].as_str().unwrap_or(""))
        {
            std::thread::spawn(move || {
                let id = request["id"].as_u64().unwrap_or(0);
                if let Some(result) = own(&sessions, &request) {
                    let reply = match result {
                        Ok(value) => json!({"id": id, "ok": value}),
                        Err(error) => json!({"id": id, "error": error}),
                    };
                    sessions.link.send(&reply);
                }
            });
        } else {
            sandbox_helper::handle(&sessions.workspaces, &sessions.link, request);
        }
    }
}

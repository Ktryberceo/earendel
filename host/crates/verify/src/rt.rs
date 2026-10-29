//! What the runner needs from asyncio, in blocking Rust:
//!
//! * [`Turn`]: cooperative scheduling. Python's runner and backend run on one event loop, so the
//!   code between two `await`s is atomic (two concurrent `start()` calls cannot both pass the busy
//!   check). Rust keeps that property with one process-wide lock held by every asynchronous entry
//!   point and released around each await point ([`Turn::wait`]). Synchronous entry points
//!   (`status`, `sample`, `busy`) never take it: in Python they cannot interleave with an await,
//!   and a synchronous Python callback may call them while the lock is held.
//! * [`Cancel`]: where Python would raise `CancelledError` (a `wait_for` deadline, a cancelled
//!   caller), checked at every await point, sleeps included.
//! * [`Raise`]: the exceptions the runner distinguishes (`CaseResult`, timeouts, cancellation,
//!   any other exception).
//! * [`Attrs`]: instance attributes. In the app they live in Rust ([`MemAttrs`]); in the test
//!   bridge they are the Python object's own attributes, so unchanged tests can read and replace
//!   them.

use earendel_data::pyjson::Val;
use earendel_host::resident_model::io::{self, PyExc, PyResult};
use std::sync::{Mutex, MutexGuard};

static LOOP: Mutex<()> = Mutex::new(());

fn lock() -> MutexGuard<'static, ()> {
    LOOP.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// Why a coroutine stopped early.
#[derive(Debug, Clone)]
pub enum Raise {
    /// `CaseResult(outcome, reason)`.
    Case(String, Val),
    /// `asyncio.TimeoutError` from a `wait_for` around the call.
    Timeout,
    /// `asyncio.CancelledError` (not an `Exception`: `except Exception` does not catch it).
    Cancelled,
    /// Any other exception.
    Exc(PyExc),
}

impl From<PyExc> for Raise {
    fn from(e: PyExc) -> Raise {
        Raise::Exc(e)
    }
}

impl Raise {
    pub fn case(outcome: &str, reason: &str) -> Raise {
        Raise::Case(outcome.to_string(), Val::Str(reason.to_string()))
    }

    /// `except asyncio.TimeoutError` (the builtin `TimeoutError` in 3.11+).
    pub fn is_timeout(&self) -> bool {
        matches!(self, Raise::Timeout) || matches!(self, Raise::Exc(e) if e.is("TimeoutError"))
    }

    /// `except Exception`.
    pub fn is_exception(&self) -> bool {
        match self {
            Raise::Cancelled => false,
            Raise::Exc(e) => !e.is("KeyboardInterrupt") && !e.is("SystemExit"),
            _ => true,
        }
    }

    /// `except (OSError, ValueError, KeyError)` and similar tuples.
    pub fn is_any(&self, kinds: &[&str]) -> bool {
        match self {
            Raise::Exc(e) => kinds.iter().any(|k| e.is(k)),
            Raise::Timeout => kinds.iter().any(|k| matches!(*k, "TimeoutError" | "OSError" | "Exception")),
            Raise::Case(..) => kinds.contains(&"Exception"),
            Raise::Cancelled => false,
        }
    }
}

pub type Res<T> = Result<T, Raise>;

/// Where a cancellation comes from.
#[derive(Default)]
pub struct Cancel {
    /// A `wait_for` deadline on the monotonic clock.
    pub deadline: Option<f64>,
    /// The caller's cancellation (the bridge: the awaiting task was cancelled).
    pub flag: Option<Box<dyn Fn() -> bool + Send + Sync>>,
}

impl Cancel {
    pub fn none() -> Cancel {
        Cancel::default()
    }

    pub fn until(deadline: f64) -> Cancel {
        Cancel { deadline: Some(deadline), flag: None }
    }

    pub fn cancelled(&self) -> bool {
        self.deadline.is_some_and(|d| io::monotonic() >= d) || self.flag.as_ref().is_some_and(|f| f())
    }
}

/// One coroutine's turn on the (emulated) event loop.
pub struct Turn {
    guard: Option<MutexGuard<'static, ()>>,
    pub cancel: Cancel,
}

impl Turn {
    /// An asynchronous entry point: holds the loop between await points.
    pub fn enter(cancel: Cancel) -> Turn {
        Turn { guard: Some(lock()), cancel }
    }

    /// A synchronous entry point, or code already running inside a turn's await.
    pub fn free(cancel: Cancel) -> Turn {
        Turn { guard: None, cancel }
    }

    /// Run `f` as an await point: other coroutines may run meanwhile.
    pub fn wait<T>(&mut self, f: impl FnOnce() -> T) -> T {
        let held = self.guard.take().is_some();
        let out = f();
        if held {
            self.guard = Some(lock());
        }
        out
    }

    /// `await <operation>`: the operation, then `CancelledError` if cancellation arrived.
    pub fn awaited<T>(&mut self, f: impl FnOnce() -> Res<T>) -> Res<T> {
        let out = self.wait(f)?;
        self.check()?;
        Ok(out)
    }

    pub fn check(&self) -> Res<()> {
        if self.cancel.cancelled() {
            return Err(Raise::Cancelled);
        }
        Ok(())
    }

    /// `await asyncio.wait_for(f(), timeout)`: `f` sees the deadline at its await points; a
    /// cancellation caused by the deadline becomes `TimeoutError`.
    pub fn wait_for<T>(&mut self, timeout: f64, f: impl FnOnce(&mut Turn) -> Res<T>) -> Res<T> {
        let saved = self.cancel.deadline;
        let deadline = io::monotonic() + timeout;
        self.cancel.deadline = Some(saved.map_or(deadline, |d| d.min(deadline)));
        let out = f(self);
        self.cancel.deadline = saved;
        let outer = self.cancel.cancelled();
        match out {
            Err(Raise::Cancelled) if !outer && io::monotonic() >= deadline => Err(Raise::Timeout),
            other => other,
        }
    }

    /// After a `CancelledError` was delivered, later awaits run normally (the request is consumed).
    pub fn consume_cancel(&mut self) {
        self.cancel = Cancel::none();
    }

    /// `await asyncio.sleep(seconds)`.
    pub fn sleep(&mut self, seconds: f64) -> Res<()> {
        self.check()?;
        let until = io::monotonic() + seconds.max(0.0);
        let cancel = &self.cancel;
        let interrupted = {
            let held = self.guard.take().is_some();
            let mut interrupted = false;
            loop {
                let left = until - io::monotonic();
                if left <= 0.0 {
                    break;
                }
                std::thread::sleep(std::time::Duration::from_secs_f64(left.min(0.02)));
                if cancel.cancelled() {
                    interrupted = true;
                    break;
                }
            }
            if held {
                self.guard = Some(lock());
            }
            interrupted
        };
        if interrupted {
            return Err(Raise::Cancelled);
        }
        Ok(())
    }
}

/// Instance attributes (`self.<name>`).
pub trait Attrs: Send + Sync {
    fn get(&self, name: &str) -> PyResult<Val>;
    fn set(&self, name: &str, value: Val) -> PyResult<()>;
}

/// Attributes held in Rust.
#[derive(Default)]
pub struct MemAttrs(Mutex<Vec<(String, Val)>>);

impl MemAttrs {
    pub fn new(pairs: Vec<(&str, Val)>) -> MemAttrs {
        MemAttrs(Mutex::new(pairs.into_iter().map(|(k, v)| (k.to_string(), v)).collect()))
    }
}

impl Attrs for MemAttrs {
    fn get(&self, name: &str) -> PyResult<Val> {
        let pairs = self.0.lock().unwrap_or_else(|p| p.into_inner());
        pairs
            .iter()
            .find(|(k, _)| k == name)
            .map(|(_, v)| v.clone())
            .ok_or_else(|| PyExc::new("AttributeError", format!("object has no attribute '{name}'")))
    }

    fn set(&self, name: &str, value: Val) -> PyResult<()> {
        let mut pairs = self.0.lock().unwrap_or_else(|p| p.into_inner());
        match pairs.iter_mut().find(|(k, _)| k == name) {
            Some(slot) => slot.1 = value,
            None => pairs.push((name.to_string(), value)),
        }
        Ok(())
    }
}

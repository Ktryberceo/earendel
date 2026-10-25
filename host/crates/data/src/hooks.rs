//! Test-only fault injection, the Rust form of the Python tests' `mock.patch.object(data.os,
//! ...)` and `mock.patch.object(data, '_read' | '_publish' | '_inspect_database', ...)`.
//! Hooks are per thread (each Rust test runs on its own thread).

use std::cell::RefCell;
use std::os::fd::BorrowedFd;

use crate::fsx::Identity;
use crate::pyjson::Val;
use crate::pypath::PyPath;
use crate::DataError;

type Boxed<T> = Option<Box<T>>;
type ChunkHook = Boxed<dyn FnMut(&[u8])>;
type ReadFileHook = Boxed<dyn FnMut(&PyPath, &mut Identity)>;
type InspectHook = Boxed<dyn FnMut(&PyPath, &Val)>;

#[derive(Default)]
pub struct Hooks {
    pub uid: Option<u32>,
    /// `os.read` side effect, after a chunk was read.
    pub read: ChunkHook,
    /// `os.fsync` side effect, after the real fsync.
    pub fsync: Boxed<dyn FnMut(BorrowedFd<'_>)>,
    /// `os.replace` raising OSError when this returns true.
    pub replace: Boxed<dyn FnMut() -> bool>,
    /// `_read` wrapper: may alter the returned identity.
    pub read_file: ReadFileHook,
    /// `_publish` wrapper: an error to raise after the real publication.
    pub publish: Boxed<dyn FnMut() -> Option<DataError>>,
    /// `_inspect_database` wrapper: observes the result.
    pub inspect: InspectHook,
}

thread_local! {
    pub static HOOKS: RefCell<Hooks> = RefCell::new(Hooks::default());
}

/// Install hooks for the current thread; they are cleared when the guard drops.
pub fn install(f: impl FnOnce(&mut Hooks)) -> Reset {
    HOOKS.with(|h| f(&mut h.borrow_mut()));
    Reset
}

pub struct Reset;

impl Drop for Reset {
    fn drop(&mut self) {
        HOOKS.with(|h| *h.borrow_mut() = Hooks::default());
    }
}

macro_rules! call {
    ($field:ident, $default:expr, |$f:ident| $body:expr) => {{
        let taken = HOOKS.with(|h| h.borrow_mut().$field.take());
        match taken {
            None => $default,
            Some(mut $f) => {
                let out = $body;
                HOOKS.with(|h| {
                    let mut h = h.borrow_mut();
                    if h.$field.is_none() {
                        h.$field = Some($f);
                    }
                });
                out
            }
        }
    }};
}

pub fn uid() -> Option<u32> {
    HOOKS.with(|h| h.borrow().uid)
}

pub fn after_read(chunk: &[u8]) {
    call!(read, (), |f| f(chunk))
}

pub fn after_fsync(fd: BorrowedFd<'_>) {
    call!(fsync, (), |f| f(fd))
}

pub fn replace_fails() -> bool {
    call!(replace, false, |f| f())
}

pub fn after_read_file(path: &PyPath, identity: &mut Identity) {
    call!(read_file, (), |f| f(path, identity))
}

pub fn after_publish() -> Option<DataError> {
    call!(publish, None, |f| f())
}

pub fn after_inspect(path: &PyPath, metadata: &Val) {
    call!(inspect, (), |f| f(path, metadata))
}

//! Parity tooling only: the sandbox crate's `earendel-sandbox-helper` (the same source file, as
//! a module) with the Rust copied-data store installed, so `RustWorkspace` runs the Rust
//! `Workspace` on the Rust `DataStore` and the real `earendel-migrate` runner. The sandbox crate
//! cannot build this itself: `earendel-data` depends on `earendel-sandbox`.
//!
//! `{"op": "new", ..., "store": "python"}` keeps the Python callback store; `"migrate"` names the
//! runner (default: `earendel-migrate` next to this binary).

#[path = "../../../sandbox/src/bin/earendel-sandbox-helper.rs"]
mod helper;

#[path = "support/store_ops.rs"]
mod store_ops;

fn main() {
    helper::main_with_rust_store(store_ops::factory);
}

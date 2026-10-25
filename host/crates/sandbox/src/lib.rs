//! Earendel's workspace security boundary (seam S2), ported from `scripts/developer_workspace.py`.
//!
//! "No model-provided command, environment, absolute path or compiler flag is accepted."
//!
//! Slice ported so far, each with parity proof against the Python implementation:
//! - [`paths::parts`]: workspace path validation (`Workspace._parts`).
//! - [`fsops`]: no-follow, directory-descriptor file operations (`_parent`, `_mkdir`, `_bytes`,
//!   `_atomic`).
//! - [`policy`]: SBPL policy text (`_policy`, `_shell_policy`, `_migration_policy`, `_quote`).
//! - [`ports`]: the run-scoped test-port lease (`_TestPorts`, `_local_addresses`).
//! - [`exec`]: `_execute` and `_environment` (spawn, rlimits, descriptors, drains, timeout,
//!   cancellation, outcome mapping).
//! - [`sweep`]: `_sweep` with `_working_directories`, `_program_path`, `_sandboxed`.
//! - [`probe`]: `_probe` (the canary run, without the workspace's cache).
//!
//! `unsafe` code lives only in [`ffi`].
#![deny(unsafe_code)]
#![deny(unsafe_op_in_unsafe_fn)]

#[allow(unsafe_code)]
pub mod ffi;
pub mod exec;
pub mod fsops;
pub mod paths;
pub mod policy;
pub mod ports;
pub mod probe;
pub mod sweep;

use std::fmt;

/// `MAX_FILE_BYTES = 128 * 1024`
pub const MAX_FILE_BYTES: usize = 128 * 1024;
/// `MAX_ARCHIVE_BYTES = 64 * 1024 * 1024`
pub const MAX_ARCHIVE_BYTES: usize = 64 * 1024 * 1024;
/// `TEST_PORT_COUNT = 3`: loopback ports a test run or run_command may listen on and connect to.
pub const TEST_PORT_COUNT: usize = 3;
/// `TEST_PORTS_ENV`: their numbers reach the program in this variable.
pub const TEST_PORTS_ENV: &str = "EARENDEL_TEST_PORTS";

/// Closed reasons suitable for job feedback without provider exception text
/// (`class WorkspaceError(ValueError)`). [`WorkspaceError::code`] is the Python message.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum WorkspaceError {
    UnsafePath,
    RestrictedFile,
    FileNotFound,
    FileTooLarge,
    InvalidTestPorts,
    TestPortsUnavailable,
}

impl WorkspaceError {
    /// The exact `str(WorkspaceError)` of the Python implementation.
    pub fn code(self) -> &'static str {
        match self {
            WorkspaceError::UnsafePath => "unsafe_path",
            WorkspaceError::RestrictedFile => "restricted_file",
            WorkspaceError::FileNotFound => "file_not_found",
            WorkspaceError::FileTooLarge => "file_too_large",
            WorkspaceError::InvalidTestPorts => "invalid_test_ports",
            WorkspaceError::TestPortsUnavailable => "test_ports_unavailable",
        }
    }
}

impl fmt::Display for WorkspaceError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.code())
    }
}

impl std::error::Error for WorkspaceError {}

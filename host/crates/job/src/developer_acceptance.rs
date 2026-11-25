//! What is left of `developer_acceptance` (acceptance by execution): the interpreters and source
//! suffixes other modules use to recognise a script.
//!
//! The acceptance step itself (a spec of the request's examples, an independent oracle, the host
//! running the program on both) was removed with the founder decision of 2026-11-25: the host no
//! longer judges whether the work is right; it delivers the facts of what ran and the person
//! decides. The removed code is in git history (before the commit that deleted it).

/// Programs that run a script file named after them (`python3 main.py`).
pub const INTERPRETERS: [&str; 3] = ["python3", "python", "node"];

/// File suffixes that are program sources, never inputs or outputs.
pub const SOURCE_SUFFIXES: [&str; 6] = [".py", ".js", ".mjs", ".cjs", ".ts", ".rs"];

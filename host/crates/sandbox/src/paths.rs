//! Workspace path validation: `Workspace._parts` and the name rules around it.

use crate::WorkspaceError;

/// `_INTERNAL`: host-owned directory names a model path may never name.
pub const INTERNAL: &[&str] = &[
    ".earendel",
    ".earendel-tmp",
    "build",
    "__pycache__",
    "node_modules",
    "target",
];
/// `_SECRET_NAMES`
pub const SECRET_NAMES: &[&str] = &[
    "credentials",
    "secrets",
    "id_rsa",
    "id_ed25519",
    "id_dsa",
    "authorized_keys",
    "known_hosts",
    "keychain",
    "keychains",
];
/// `_SECRET_SUFFIXES`
pub const SECRET_SUFFIXES: &[&str] = &[".pem", ".key", ".p12", ".pfx", ".keychain", ".keychain-db"];

/// `pathlib.PurePath(name).suffix` for one component (no `/`), CPython 3.12 (D6): from the last
/// `.` when it is neither the first nor the last character (`'foo.'` has none, `'..x'` has `'.x'`).
/// Python 3.13+ changed this rule; the app ships 3.12.
pub fn py_suffix(name: &str) -> &str {
    match name.rfind('.') {
        Some(i) if 0 < i && i + 1 < name.len() => &name[i..],
        _ => "",
    }
}

/// `pathlib.PurePath(name).stem` for one component (no `/`), CPython 3.12: the name before
/// [`py_suffix`], or the whole name when it has no suffix.
pub fn py_stem(name: &str) -> &str {
    match name.rfind('.') {
        Some(i) if 0 < i && i + 1 < name.len() => &name[..i],
        _ => name,
    }
}

/// True when one path piece is refused outside internal (host) use: hidden files, host-owned
/// directories, secret names and secret suffixes (case-insensitive via Python `str.lower`).
pub fn restricted_piece(piece: &str) -> bool {
    // Python `str.lower()`: full Unicode lowercase with final-sigma context, the same mapping as
    // Rust's `str::to_lowercase` (both Unicode 17.0.0 on the development Mac; differential run).
    let lower = piece.to_lowercase();
    piece.starts_with('.')
        || INTERNAL.contains(&lower.as_str())
        || SECRET_NAMES.contains(&lower.as_str())
        || SECRET_NAMES.contains(&py_stem(&lower))
        || lower.starts_with(".env")
        || SECRET_SUFFIXES.contains(&py_suffix(&lower))
}

/// `Workspace._parts(relative, internal)`: split a workspace-relative path into its pieces, or
/// refuse it. `unsafe_path` for anything that could leave the workspace or be ambiguous;
/// `restricted_file` (only when `internal` is false) for hidden, internal and secret names.
pub fn parts(relative: &str, internal: bool) -> Result<Vec<&str>, WorkspaceError> {
    // `len(relative) > 240` counts code points.
    if relative.is_empty()
        || relative.contains('\\')
        || relative.contains('\0')
        || relative.chars().count() > 240
        || relative.starts_with('/')
        || relative.contains(':')
    {
        return Err(WorkspaceError::UnsafePath);
    }
    let pieces: Vec<&str> = relative.split('/').collect();
    if pieces.iter().any(|piece| matches!(*piece, "" | "." | "..")) {
        return Err(WorkspaceError::UnsafePath);
    }
    if !internal && pieces.iter().any(|piece| restricted_piece(piece)) {
        return Err(WorkspaceError::RestrictedFile);
    }
    Ok(pieces)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// tests/test_developer_workspace.py::FileSafety::test_paths_secrets_and_internal_names_fail_without_touching_outside
    /// (the path half; the "outside unchanged" half is in fsops tests).
    #[test]
    fn paths_secrets_and_internal_names_fail() {
        for path in [
            "../outside",
            "/tmp/x/outside",
            "a/../../outside",
            "a\\b",
            "a//b",
            "./a",
            ".env",
            "folder/.env.local",
            "id_rsa",
            "credentials",
            "credentials.json",
            "secrets.json",
            "cert.pem",
            "build/app",
            ".earendel/history/a",
            "node_modules/a",
            "target/a",
            "a:b",
        ] {
            assert!(parts(path, false).is_err(), "{path}");
        }
        assert_eq!(parts("src/main.rs", false), Ok(vec!["src", "main.rs"]));
        assert_eq!(
            parts(".earendel/history/a", true),
            Ok(vec![".earendel", "history", "a"])
        );
        assert_eq!(parts("a//b", true), Err(WorkspaceError::UnsafePath));
        assert_eq!(
            parts("ID_RSA.pub", false),
            Err(WorkspaceError::RestrictedFile)
        );
        // Kelvin sign lowercases to ASCII k, as in Python.
        assert_eq!(
            parts("\u{212A}eychain", false),
            Err(WorkspaceError::RestrictedFile)
        );
        assert_eq!(parts(&"a".repeat(240), false).map(|p| p.len()), Ok(1));
        assert_eq!(
            parts(&"\u{e9}".repeat(241), false),
            Err(WorkspaceError::UnsafePath)
        );
    }

    #[test]
    fn pathlib_suffix_and_stem() {
        for (name, stem, suffix) in [
            ("a.", "a.", ""),
            ("a..", "a..", ""),
            ("...", "...", ""),
            ("a...pem", "a..", ".pem"),
            (".pem", ".pem", ""),
            ("..x", ".", ".x"),
            ("foo.", "foo.", ""),
            (".a.b", ".a", ".b"),
            ("a.keychain-db", "a", ".keychain-db"),
            ("id_rsa.pub", "id_rsa", ".pub"),
            ("a.b c", "a", ".b c"),
            ("ab", "ab", ""),
            ("..", "..", ""),
        ] {
            assert_eq!((py_stem(name), py_suffix(name)), (stem, suffix), "{name}");
        }
    }
}

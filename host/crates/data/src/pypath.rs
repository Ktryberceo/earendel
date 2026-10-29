//! `pathlib.PurePosixPath` semantics the store relies on: parsing (`//` root kept, `.` and
//! empty parts dropped, `..` kept), `str()`, `.parts`, `.name`, `/`, `.parents`, `as_uri()`.

use std::ffi::{OsStr, OsString};
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::path::{Path, PathBuf};

/// A normalized POSIX path, compared like `PurePosixPath` (by its string form).
#[derive(Clone, Debug, PartialEq, Eq, Hash)]
pub struct PyPath {
    root: &'static [u8],
    parts: Vec<Vec<u8>>,
}

impl PyPath {
    pub fn new(path: impl AsRef<OsStr>) -> PyPath {
        let raw = path.as_ref().as_bytes();
        let root: &'static [u8] = if raw.starts_with(b"//") && !raw.starts_with(b"///") {
            b"//"
        } else if raw.starts_with(b"/") {
            b"/"
        } else {
            b""
        };
        let parts = raw
            .split(|b| *b == b'/')
            .filter(|p| !p.is_empty() && *p != b".")
            .map(|p| p.to_vec())
            .collect();
        PyPath { root, parts }
    }

    pub fn is_absolute(&self) -> bool {
        !self.root.is_empty()
    }

    /// `path.parts` without the root entry.
    pub fn rel_parts(&self) -> &[Vec<u8>] {
        &self.parts
    }

    /// `path.name` (`''` for the root or `.`).
    pub fn name(&self) -> &[u8] {
        self.parts.last().map(|p| p.as_slice()).unwrap_or(b"")
    }

    pub fn name_str(&self) -> String {
        String::from_utf8_lossy(self.name()).into_owned()
    }

    pub fn join(&self, part: impl AsRef<OsStr>) -> PyPath {
        let other = PyPath::new(part);
        if other.is_absolute() {
            return other;
        }
        let mut parts = self.parts.clone();
        parts.extend(other.parts);
        PyPath { root: self.root, parts }
    }

    /// `path.parent` (the path itself for the root or `.`).
    pub fn parent(&self) -> PyPath {
        let mut parts = self.parts.clone();
        parts.pop();
        PyPath { root: self.root, parts }
    }

    /// `other in path.parents`.
    pub fn has_parent(&self, other: &PyPath) -> bool {
        self.root == other.root
            && other.parts.len() < self.parts.len()
            && self.parts[..other.parts.len()] == other.parts[..]
    }

    /// `str(path)` as bytes.
    pub fn as_bytes(&self) -> Vec<u8> {
        let mut out = self.root.to_vec();
        for (i, part) in self.parts.iter().enumerate() {
            if i > 0 {
                out.push(b'/');
            }
            out.extend_from_slice(part);
        }
        if out.is_empty() {
            out.push(b'.');
        }
        out
    }

    pub fn to_os_string(&self) -> OsString {
        OsString::from_vec(self.as_bytes())
    }

    pub fn to_path_buf(&self) -> PathBuf {
        PathBuf::from(self.to_os_string())
    }

    /// `Path.as_uri()` for an absolute path: `file://` + percent-encoding with `/` safe.
    pub fn as_uri(&self) -> String {
        let mut out = String::from("file://");
        for b in self.as_bytes() {
            if b.is_ascii_alphanumeric() || b"_.-~/".contains(&b) {
                out.push(b as char);
            } else {
                out.push_str(&format!("%{b:02X}"));
            }
        }
        out
    }
}

impl From<&Path> for PyPath {
    fn from(path: &Path) -> PyPath {
        PyPath::new(path.as_os_str())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_like_pure_posix_path() {
        assert_eq!(PyPath::new("/a//b/./c/").as_bytes(), b"/a/b/c");
        assert_eq!(PyPath::new("//a/b").as_bytes(), b"//a/b");
        assert_eq!(PyPath::new("///a").as_bytes(), b"/a");
        assert_eq!(PyPath::new("").as_bytes(), b".");
        assert_eq!(PyPath::new("/").name(), b"");
        assert!(PyPath::new("/a/../b").rel_parts().iter().any(|p| p == b".."));
        assert!(PyPath::new("/a/b/c").has_parent(&PyPath::new("/a")));
        assert!(!PyPath::new("/a").has_parent(&PyPath::new("/a")));
        assert_eq!(PyPath::new("/a b/ü?").as_uri(), "file:///a%20b/%C3%BC%3F");
    }
}

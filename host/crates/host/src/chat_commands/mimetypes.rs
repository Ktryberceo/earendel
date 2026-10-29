//! The strict part of Python's `mimetypes` as `chat_commands` uses it: `guess_type(name)[0]` for
//! sandbox-safe names and `guess_extension(type)`.
//!
//! As CPython 3.12 does on first use: the built-in tables ([`super::mime_defaults`]), then every
//! existing file of `knownfiles` read in order (`/etc/apache2/mime.types` on macOS), each line
//! `type ext ext …` with `#` comments, later entries replacing earlier extensions and appending
//! to a type's extension list.

use super::mime_defaults::{ENCODINGS, KNOWN_FILES, SUFFIXES, TYPES};
use pycompat::text;
use serde_json::Map;
use std::sync::OnceLock;

struct Db {
    types: Map<String, serde_json::Value>,
    inverse: Map<String, serde_json::Value>,
}

impl Db {
    fn add_type(&mut self, kind: &str, ext: &str) {
        if kind.is_empty() {
            return;
        }
        self.types.insert(ext.to_string(), kind.into());
        let exts = self.inverse.entry(kind.to_string()).or_insert_with(|| serde_json::Value::Array(Vec::new()));
        if let serde_json::Value::Array(list) = exts {
            if !list.iter().any(|e| e.as_str() == Some(ext)) {
                list.push(ext.into());
            }
        }
    }

    /// `MimeTypes.readfp`; a file that is not UTF-8 stops being read where Python would raise.
    fn read(&mut self, path: &str) {
        let Ok(raw) = std::fs::read(path) else { return };
        let content = match std::str::from_utf8(&raw) {
            Ok(text) => text.to_string(),
            Err(e) => String::from_utf8_lossy(&raw[..e.valid_up_to()]).to_string(),
        };
        let content = content.replace("\r\n", "\n").replace('\r', "\n");
        for line in content.split_inclusive('\n') {
            let mut words = text::split_ws(line);
            if let Some(i) = words.iter().position(|w| w.starts_with('#')) {
                words.truncate(i);
            }
            if words.is_empty() {
                continue;
            }
            for suffix in &words[1..] {
                self.add_type(words[0], &format!(".{suffix}"));
            }
        }
    }
}

fn db() -> &'static Db {
    static DB: OnceLock<Db> = OnceLock::new();
    DB.get_or_init(|| {
        let mut db = Db { types: Map::new(), inverse: Map::new() };
        for (ext, kind) in TYPES {
            db.add_type(kind, ext);
        }
        for file in KNOWN_FILES {
            if std::path::Path::new(file).is_file() {
                db.read(file);
            }
        }
        db
    })
}

/// `posixpath.splitext`.
pub fn splitext(path: &str) -> (&str, &str) {
    let sep = path.rfind('/').map(|i| i + 1).unwrap_or(0);
    if let Some(dot) = path.rfind('.') {
        if dot >= sep && path[sep..dot].bytes().any(|b| b != b'.') {
            return (&path[..dot], &path[dot..]);
        }
    }
    (path, "")
}

/// `mimetypes.guess_type(name)[0]` for a name without `:` (no URL scheme, as safe names are).
pub fn guess_type(name: &str) -> Option<String> {
    let suffix = |ext: &str| SUFFIXES.iter().find(|(s, _)| *s == ext).map(|(_, v)| *v);
    let (mut base, mut ext) = {
        let (b, e) = splitext(name);
        (b.to_string(), e.to_string())
    };
    while let Some(replacement) = suffix(&text::lower(&ext)) {
        let joined = format!("{base}{replacement}");
        let (b, e) = splitext(&joined);
        (base, ext) = (b.to_string(), e.to_string());
    }
    if ENCODINGS.iter().any(|(e, _)| *e == ext) {
        let (_, e) = splitext(&base);
        ext = e.to_string();
    }
    db().types.get(&text::lower(&ext)).and_then(|v| v.as_str()).map(str::to_string)
}

/// `mimetypes.guess_extension(type)` (strict).
pub fn guess_extension(kind: &str) -> Option<String> {
    db().inverse.get(&text::lower(kind)).and_then(|v| v.as_array()).and_then(|a| a.first()).and_then(|v| v.as_str()).map(str::to_string)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn chat_mimetypes_follow_python() {
        assert_eq!(splitext(".hidden"), (".hidden", ""));
        assert_eq!(splitext("..a.b"), ("..a", ".b"));
        assert_eq!(splitext("a."), ("a", "."));
        assert_eq!(splitext("..."), ("...", ""));
        assert_eq!(guess_type("a.txt").as_deref(), Some("text/plain"));
        assert_eq!(guess_type("a.tar.gz").as_deref(), Some("application/x-tar"));
        assert_eq!(guess_type("noext"), None);
        assert_eq!(guess_extension("image/png").as_deref(), Some(".png"));
        assert_eq!(guess_extension("IMAGE/PNG").as_deref(), Some(".png"));
    }
}

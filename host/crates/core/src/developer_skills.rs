//! Port of `scripts/developer_skills.py`.
//!
//! Skills Arc can consult during a developer job: short, practical guides in developer-skills/.
//!
//! Each skill is one Markdown file whose first line is `description: <one line>`. The host lists
//! index() in the opening message and returns read(name) when the model asks for one skill.
//! Names come from the model, so read() accepts only the exact name of a file in the folder, or of a
//! learned skill the bench promoted (developer_skill_learning, M1.24).
//!
//! The folder is read at call time, like the Python module (`SKILLS_DIR` is passed in), so the
//! texts the model reads are the files themselves, byte for byte.

use crate::developer_context::pyobj::{self, PyErr, PyResult};
use pycompat::{pyre, text};
use serde_json::Value;
use std::fs;
use crate::developer_skill_learning::Ctx;
use std::path::{Path, PathBuf};

const PREFIX: &str = "description:";

fn name_re() -> &'static pycompat::re::Re {
    pyre!(r"[a-z0-9]+(?:-[a-z0-9]+)*")
}

/// `Path.read_text(encoding='utf-8')`: strict UTF-8 with universal newlines.
fn read_text(path: &Path) -> PyResult<String> {
    let bytes = fs::read(path).map_err(|e| PyErr::new("OSError", e.to_string()))?;
    let text = String::from_utf8(bytes).map_err(|e| PyErr::value(format!("'utf-8' codec can't decode: {e}")))?;
    Ok(text.replace("\r\n", "\n").replace('\r', "\n"))
}

fn names(dir: &Path) -> Vec<String> {
    let mut out: Vec<String> = fs::read_dir(dir)
        .map(|entries| {
            entries
                .filter_map(|e| e.ok())
                .filter_map(|e| {
                    let path = e.path();
                    let file = path.file_name()?.to_str()?.to_string();
                    let stem = file.strip_suffix(".md")?.to_string();
                    let is_symlink = fs::symlink_metadata(&path).map(|m| m.file_type().is_symlink()).unwrap_or(false);
                    let is_file = fs::metadata(&path).map(|m| m.is_file()).unwrap_or(false);
                    (is_file && !is_symlink && name_re().is_fullmatch(&stem)).then_some(stem)
                })
                .collect()
        })
        .unwrap_or_default();
    out.sort();
    out
}

fn description(text_value: &str) -> PyResult<String> {
    let first = text_value.split('\n').next().unwrap_or("");
    match first.strip_prefix(PREFIX) {
        Some(rest) if !text::strip(rest).is_empty() => Ok(text::strip(rest).to_string()),
        _ => Err(PyErr::value("skill file must start with \"description: ...\"")),
    }
}

pub fn hand_written(dir: &Path) -> Vec<String> {
    names(dir)
}

fn os_or_value(kind: &str) -> bool {
    matches!(
        kind,
        "OSError" | "FileNotFoundError" | "FileExistsError" | "PermissionError" | "NotADirectoryError"
            | "IsADirectoryError" | "ValueError" | "UnicodeDecodeError" | "JSONDecodeError"
    )
}

/// {name: path} of skills learned from verified jobs and promoted by the bench (M1.24); a hand-written
/// skill of the same name always wins. A broken learned folder never breaks the index.
fn learned(dir: &Path, ctx: &Ctx) -> PyResult<Vec<(String, PathBuf)>> {
    let found = match crate::developer_skill_learning::promoted(ctx) {
        Ok(found) => found,
        Err(e) if os_or_value(e.kind) => return Ok(vec![]),
        Err(e) => return Err(e),
    };
    let own = names(dir);
    Ok(found.into_iter().filter(|(name, _)| !own.contains(name) && name_re().is_fullmatch(name)).collect())
}

/// `_paths()`: the hand-written skills, then the learned ones.
fn paths(dir: &Path, ctx: &Ctx) -> PyResult<Vec<(String, PathBuf)>> {
    let mut out: Vec<(String, PathBuf)> = names(dir).into_iter().map(|n| (n.clone(), dir.join(format!("{n}.md")))).collect();
    out.extend(learned(dir, ctx)?);
    Ok(out)
}

/// What developer_skill_learning reads from this process (the folder's parent is the scripts folder).
fn env_ctx(dir: &Path) -> Ctx {
    Ctx::from_env(dir.parent().unwrap_or(dir), "")
}

/// [(name, one-line description)] for every skill, sorted by name.
pub fn index(dir: &Path) -> PyResult<Vec<(String, String)>> {
    index_with(dir, &env_ctx(dir))
}

pub fn index_with(dir: &Path, ctx: &Ctx) -> PyResult<Vec<(String, String)>> {
    let mut all = paths(dir, ctx)?;
    all.sort_by(|a, b| a.0.cmp(&b.0));
    let mut rows = Vec::new();
    for (name, path) in all {
        match read_text(&path).and_then(|t| description(&t)) {
            // A skill from a document the person chose is reference, not instructions.
            Ok(d) if path.parent() != Some(dir) && crate::developer_skill_learning::sources::is_reference(&path) => {
                rows.push((name, crate::developer_skill_learning::sources::reference_line(&d)))
            }
            Ok(d) => rows.push((name, d)),
            Err(e) if os_or_value(e.kind) && path.parent() != Some(dir) => {}
            Err(e) => return Err(e),
        }
    }
    Ok(rows)
}

/// The full text of one skill. ValueError for an unknown name or anything path-like.
pub fn read(dir: &Path, name: &Value) -> PyResult<String> {
    read_with(dir, name, &env_ctx(dir))
}

pub fn read_with(dir: &Path, name: &Value, ctx: &Ctx) -> PyResult<String> {
    let all = paths(dir, ctx)?;
    match name.as_str().and_then(|n| all.iter().find(|(a, _)| a == n).filter(|_| name_re().is_fullmatch(n))) {
        Some((_, path)) if path.parent() != Some(dir) => read_text(path).map(|t| crate::developer_skill_learning::sources::as_reference(path, t)),
        Some((_, path)) => read_text(path),
        None => {
            let mut available: Vec<String> = all.into_iter().map(|(n, _)| n).collect();
            available.sort();
            let shown: Vec<u32> = pyobj::str_units(name).into_iter().take(80).collect();
            Err(PyErr::value(format!(
                "unknown skill: {}; available: {}",
                pyobj::repr_units(&shown),
                available.join(", ")
            )))
        }
    }
}

pub fn bridge(function: &str, params: &Value, _state: &Value) -> Result<Value, String> {
    let dir = params["_skills_dir"].as_str().ok_or("_skills_dir missing")?;
    let dir = Path::new(dir);
    let ctx = match &params["_ctx"] {
        Value::Null => env_ctx(dir),
        v => crate::developer_skill_learning::ctx_from(v),
    };
    match function {
        "index" => pyobj::reply(index_with(dir, &ctx).map(|rows| {
            Value::Array(rows.into_iter().map(|(n, d)| Value::Array(vec![Value::String(n), Value::String(d)])).collect())
        })),
        "read" => pyobj::reply(read_with(dir, &params["name"], &ctx).map(Value::String)),
        _ => Err(format!("developer_skills.{function} is not ported")),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn dir() -> std::path::PathBuf {
        Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../scripts/developer-skills")
    }

    #[test]
    fn index_reads_every_skill_and_read_returns_the_file() {
        let rows = index(&dir()).unwrap();
        assert!(!rows.is_empty());
        for (name, description) in rows {
            assert!(!description.contains('\n'));
            let text_value = read(&dir(), &json!(name)).unwrap();
            assert_eq!(text_value, fs::read_to_string(dir().join(format!("{name}.md"))).unwrap());
        }
    }

    #[test]
    fn read_rejects_path_tricks_with_python_repr() {
        let e = read(&dir(), &json!("../AGENTS")).unwrap_err();
        assert!(e.msg.starts_with("unknown skill: '../AGENTS'; available: "), "{}", e.msg);
        assert!(read(&dir(), &json!(["debugging"])).unwrap_err().msg.starts_with("unknown skill: \"['debugging']\""));
        assert!(read(&dir(), &json!(null)).unwrap_err().msg.starts_with("unknown skill: 'None'"));
    }
}

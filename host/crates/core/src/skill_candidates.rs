//! Port of `scripts/skill_candidates.py`.
//!
//! Community skills (agentskills.io / Hermes Agent SKILL.md) as quarantined candidates for Arc.
//!
//! A candidate is never visible to Arc: developer_skills.py reads only scripts/developer-skills/.
//! This module converts one SKILL.md to Arc's format (first line `description: ...`), records where
//! it came from (repository, pinned ref, path, sha256, licence) and runs the blocking static checks.
//! A candidate that passes them is only *eligible*: it reaches Arc only through the verified
//! promotion rule (the affected bench subset with it does not score lower than without it,
//! AGENTS.md §3). Failing checks are recorded with the candidate, not hidden.
//!
//! Text is compared after [`normalise`] (NFKC, format characters dropped, casefold) and words
//! mixing scripts are refused, so zero-width, soft-hyphen, fullwidth and look-alike disguises do
//! not hide bench text (Rust session finding 2026-10-26, Python fix 3354e401). Unicode data:
//! pycompat's 15.0 tables plus `skill_candidates/unicode.rs` (Cf, isalpha, first name token).
//!
//! Inputs Python can hold and the bridge cannot (lone surrogates in texts, non-str meta names
//! or descriptions) raise a bridge error instead of reproducing Python (D4).

pub(crate) mod unicode;

use crate::developer_context::pyobj::{self, Detail, PyErr, PyResult};
use crate::skill_usage::{os_error, pyval::Py};
use pycompat::{pyre, text};
use serde_json::{Map, Value};
use std::collections::HashSet;
use std::path::{Path, PathBuf};

pub const LICENCES: &[&str] = &["MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD"];
/// tests/test_developer_skills.py: readable in one call.
pub const MAX_LINES: usize = 151;
pub const MIN_LINES: usize = 60;
pub const MAX_DESCRIPTION: usize = 200;
/// Words; a shared 8-word run with a bench request means task content leaked.
pub const SHINGLE: usize = 8;

/// `ROOT / 'bench' / 'tasks'` — never bench/gate (AGENTS.md §4).
pub fn bench_tasks(root: &Path) -> PathBuf {
    root.join("bench").join("tasks")
}

/// `ROOT / 'output' / 'skill-candidates'`.
pub fn default_out(root: &Path) -> PathBuf {
    root.join("output").join("skill-candidates")
}

fn name_re() -> &'static pycompat::re::Re {
    pyre!(r"[a-z0-9]+(?:-[a-z0-9]+)*")
}

/// Things Arc's sandbox does not have: network, package installs, other agents' tools.
fn unavailable() -> [(&'static pycompat::re::Re, &'static str); 4] {
    [
        (pyre!(r"\b(curl|wget)\b|https?://(?!localhost|127\.0\.0\.1)"), "network"),
        (pyre!(r"\b(pip|pip3|uv|npm|pnpm|yarn|brew|apt|apt-get|cargo)\s+(install|add)\b"), "package install"),
        (pyre!(r"\bgit\s+(clone|push|pull|fetch)\b|\bgh\s+\w+"), "remote git"),
        (
            pyre!(concat!(
                r"\b(delegate_task|web_search|web_extract|browser_\w+|skill_view|skill_manage|",
                r"session_search|memory\(|todo_list|execute_code|tool_search)\b"
            )),
            "Hermes-only tool",
        ),
    ]
}

fn repr(s: &str) -> String {
    pyobj::repr_units(&s.chars().map(|c| c as u32).collect::<Vec<_>>())
}

/// Frontmatter: top-level scalar keys in insertion order (a repeated key keeps its first place).
pub type Meta = Vec<(String, String)>;

fn is_format(c: char) -> bool {
    text::in_ranges(unicode::FORMAT, c as u32)
}

/// NFKC (folds fullwidth), drop format characters (zero-width, soft hyphen), casefold: text that
/// reads the same compares the same (Rust session finding, 2026-10-26).
pub fn normalise(text_value: &str) -> String {
    let nfkc = text::nfc(&text::nfkd(text_value));
    let kept: String = nfkc.chars().filter(|&c| !is_format(c)).collect();
    text::casefold(&kept)
}

pub fn words(text_value: &str) -> Vec<String> {
    pyre!(r"\w+").findall(&normalise(text_value)).into_iter().map(|f| f.one().to_string()).collect()
}

/// The first token of `unicodedata.name(c)` for an alphabetic character; CJK, HIRAGANA and
/// KATAKANA are one script (written together in one word, legitimately).
fn script(c: char) -> Option<&'static str> {
    let u = c as u32;
    let at = unicode::ALPHA.partition_point(|&(_, last, _)| last < u);
    let &(first, _, index) = unicode::ALPHA.get(at)?;
    if u < first || index == 0 {
        return None;
    }
    match unicode::TOKENS[index as usize] {
        "CJK" | "HIRAGANA" | "KATAKANA" => Some("CJK"),
        token => Some(token),
    }
}

/// Words whose letters come from more than one script (e.g. Latin with Cyrillic look-alikes).
pub fn mixed_script_words(text_value: &str) -> Vec<String> {
    words(text_value)
        .into_iter()
        .filter(|word| word.chars().filter_map(script).collect::<HashSet<_>>().len() > 1)
        .collect()
}

/// `bytes.decode('utf-8')` (strict), with Python's UnicodeDecodeError fields.
fn decode_utf8(bytes: Vec<u8>) -> PyResult<String> {
    String::from_utf8(bytes).map_err(|e| {
        let err = e.utf8_error();
        let bytes = e.into_bytes();
        let start = err.valid_up_to();
        let first = bytes[start];
        let (end, reason) = match err.error_len() {
            _ if matches!(first, 0x80..=0xC1 | 0xF5..=0xFF) => (start + 1, "invalid start byte"),
            None => (bytes.len(), "unexpected end of data"),
            Some(n) => (start + n, "invalid continuation byte"),
        };
        let mut extra = Map::new();
        extra.insert("encoding".into(), Value::String("utf-8".into()));
        extra.insert("object".into(), Value::String(bytes.iter().map(|b| format!("{b:02x}")).collect()));
        extra.insert("start".into(), Value::from(start));
        extra.insert("end".into(), Value::from(end));
        let detail = Detail { extra: Some(Value::Object(extra)), ..Detail::default() };
        PyErr { kind: "UnicodeDecodeError", msg: reason.into(), detail: Some(Box::new(detail)) }
    })
}

/// `Path.read_text(encoding='utf-8')`: strict UTF-8 with universal newlines.
fn read_text(path: &Path) -> PyResult<String> {
    let bytes = std::fs::read(path).map_err(|e| os_error(&e, path))?;
    Ok(decode_utf8(bytes)?.replace("\r\n", "\n").replace('\r', "\n"))
}

/// The bench shingles a candidate is compared with: 8-word runs as word vectors.
#[derive(Debug, Clone, Default)]
pub struct Shingles {
    pub runs: HashSet<Vec<String>>,
    /// The container is not one `in` can search: Python raises this TypeError at the first run.
    pub not_searchable: Option<String>,
}

impl Shingles {
    fn contains(&self, run: &[String]) -> PyResult<bool> {
        match &self.not_searchable {
            Some(message) => Err(PyErr::type_error(message.clone())),
            None => Ok(self.runs.contains(run)),
        }
    }
}

fn runs(words: &[String]) -> impl Iterator<Item = &[String]> {
    words.windows(SHINGLE)
}

pub fn bench_shingles(tasks_dir: &Path) -> PyResult<Shingles> {
    // sorted(tasks_dir.glob('*/request.txt')): every entry (dot names too) that is a directory
    // (symlinks followed) holding a `request.txt` entry of any kind, even a dangling link.
    let mut requests: Vec<(String, PathBuf)> = Vec::new();
    if let Ok(entries) = std::fs::read_dir(tasks_dir) {
        for entry in entries.flatten() {
            let folder = entry.path();
            if !folder.is_dir() {
                continue;
            }
            let request = folder.join("request.txt");
            if std::fs::symlink_metadata(&request).is_ok() {
                requests.push((entry.file_name().to_string_lossy().into_owned(), request));
            }
        }
    }
    requests.sort();
    let mut shingles = Shingles::default();
    for (_, request) in requests {
        let words = words(&read_text(&request)?);
        shingles.runs.extend(runs(&words).map(|run| run.to_vec()));
    }
    Ok(shingles)
}

/// A frontmatter value read with `meta.get(key, default)`.
fn meta_str<'a>(meta: &'a Py, key: &str, default: &'a str) -> PyResult<Option<String>> {
    match meta.get(key, Py::s(default))? {
        Py::Str(s) => Ok(Some(s)),
        Py::None if key == "license" => Ok(None),
        other => Err(PyErr::unsupported(format!("a {} meta[{key:?}] is not reproduced", other.type_name()))),
    }
}

/// Blocking problems, as short sentences; empty means eligible for promotion measurement.
pub fn check(meta: &Py, body: &str, shingles: &Shingles) -> PyResult<Vec<String>> {
    let mut problems = Vec::new();
    let name = meta_str(meta, "name", "")?.unwrap_or_default();
    let description = meta_str(meta, "description", "")?.unwrap_or_default();
    if !name_re().is_fullmatch(&name) {
        problems.push(format!("name {} is not lowercase-with-dashes", repr(text::head(&name, 40))));
    }
    if description.is_empty() || text::len(&description) > MAX_DESCRIPTION || description.contains('\n') {
        problems.push(format!("description must be one line of 1-{MAX_DESCRIPTION} characters"));
    }
    let licence = meta.get("license", Py::None)?;
    if !licence.hashable() {
        return Err(crate::skill_usage::pyval::unhashable(&licence));
    }
    if !LICENCES.iter().any(|l| licence.py_eq(&Py::s(l))) {
        problems.push(format!(
            "licence {} is not in the AGPL-compatible allowlist",
            pyobj::repr(&licence.to_value())
        ));
    }
    let lines = body.matches('\n').count() + 2; // plus the description line
    if !(MIN_LINES..=MAX_LINES).contains(&lines) {
        problems.push(format!("{lines} lines; Arc skills are {MIN_LINES}-{MAX_LINES} lines"));
    }
    let normalised = normalise(body);
    for (pattern, what) in unavailable() {
        if let Some(found) = pattern.search(&normalised) {
            problems.push(format!(
                "assumes {what} ({}), which Arc's sandbox does not have",
                repr(found.as_str())
            ));
        }
    }
    let mixed = mixed_script_words(body);
    if let Some(first) = mixed.first() {
        problems.push(format!(
            "{} words mix scripts (look-alike letters, e.g. {})",
            mixed.len(),
            repr(first)
        ));
    }
    let words = words(body);
    for run in runs(&words) {
        if shingles.contains(run)? {
            problems.push(format!("shares text with a bench request ({})", repr(&run.join(" "))));
            break;
        }
    }
    Ok(problems)
}

/// `meta` as the Python dict `parse_skill` returns.
pub fn meta_py(meta: &Meta) -> Py {
    Py::Dict(meta.iter().map(|(k, v)| (Py::s(k), Py::s(v))).collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    const REQUEST: &str = "scrivi un programma che legge un file csv dallo standard input e stampa un \
                           riepilogo raggruppato per ogni valore distinto della colonna gruppo";

    fn meta() -> Py {
        meta_py(&vec![
            ("name".into(), "careful-steps".into()),
            ("description".into(), "Work in small verified steps.".into()),
            ("license".into(), "MIT".into()),
        ])
    }

    fn body(extra: &str) -> String {
        let lines: Vec<String> =
            (0..70).map(|i| format!("- Step {i}: read the first error, change one thing, rebuild.")).collect();
        format!("# Careful steps\n\n{}\n{extra}\n", lines.join("\n"))
    }

    fn bench() -> Shingles {
        let words = words(REQUEST);
        Shingles { runs: runs(&words).map(|r| r.to_vec()).collect(), not_searchable: None }
    }

    fn disguised(f: impl Fn(&str) -> String) -> String {
        REQUEST.split(' ').enumerate().map(|(i, w)| if i % 7 == 3 { f(w) } else { w.to_string() }).collect::<Vec<_>>().join(" ")
    }

    fn assert_caught(extra: &str) {
        let problems = check(&meta(), &body(extra), &bench()).unwrap();
        assert!(problems.iter().any(|p| p.contains("bench request") || p.contains("mix scripts")), "{problems:?}");
    }

    #[test]
    fn a_clean_body_has_no_problems_and_bench_text_is_refused() {
        assert_eq!(check(&meta(), &body(""), &bench()).unwrap(), Vec::<String>::new());
        assert_caught(REQUEST);
    }

    #[test]
    fn every_seventh_word_with_a_zero_width_space_is_caught() {
        assert_caught(&disguised(|w| format!("{}\u{200b}{}", text::head(w, 2), &w[text::byte_at(w, 2.min(text::len(w)))..])));
    }

    #[test]
    fn every_seventh_word_with_a_soft_hyphen_is_caught() {
        assert_caught(&disguised(|w| format!("{}\u{ad}{}", text::head(w, 2), &w[text::byte_at(w, 2.min(text::len(w)))..])));
    }

    #[test]
    fn every_seventh_word_in_fullwidth_letters_is_caught() {
        assert_caught(&disguised(|w| w.chars().map(|c| char::from_u32(c as u32 + 0xFEE0).unwrap()).collect()));
    }

    #[test]
    fn every_seventh_word_with_cyrillic_look_alikes_is_caught() {
        let problems = check(
            &meta(),
            &body(&disguised(|w| w.replace('a', "\u{430}").replace('e', "\u{435}").replace('o', "\u{43e}"))),
            &bench(),
        )
        .unwrap();
        assert!(problems.iter().any(|p| p.contains("words mix scripts")), "{problems:?}");
    }

    #[test]
    fn a_zero_width_curl_is_still_network() {
        let problems = check(&meta(), &body("Run `cu\u{200b}rl` against the server."), &Shingles::default()).unwrap();
        assert!(problems.iter().any(|p| p == "assumes network ('curl'), which Arc's sandbox does not have"), "{problems:?}");
    }

    #[test]
    fn ordinary_non_latin_text_is_not_refused() {
        let extra = "Пример: прочитать файл и вывести сумму. Ελληνικά λόγια. 日本語のテキスト.";
        assert_eq!(check(&meta(), &body(extra), &Shingles::default()).unwrap(), Vec::<String>::new());
        assert_eq!(script('日'), Some("CJK"));
        assert_eq!(script('テ'), Some("CJK"));
        assert_eq!(script('1'), None);
    }
}

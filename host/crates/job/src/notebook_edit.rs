//! `notebook_edit`: change one cell of a project's Jupyter notebook (docs/design/tool-parity.md G6,
//! Claude Code's NotebookEdit). The model never rewrites the notebook's JSON by hand: it names a
//! cell by number and the host writes valid nbformat through the guarded writer, as write_file.

use crate::refusals::Reason;
use serde_json::{json, Map, Value};
use std::sync::OnceLock;

pub const NAME: &str = "notebook_edit";
/// (required, optional), all strings.
pub const ARGUMENTS: (&[&str], &[&str]) = (&["path", "cell", "mode"], &["source", "cell_type"]);
/// The cells listed after an edit, and the characters of each one's first line.
const LISTED_CELLS: usize = 40;
const FIRST_LINE_CHARS: usize = 80;

pub fn tool() -> &'static Value {
    static CELL: OnceLock<Value> = OnceLock::new();
    CELL.get_or_init(|| {
        json!({"type": "function", "function": {
            "name": NAME,
            "description": "Change one cell of a Jupyter notebook (.ipynb) in the project: replace its source, insert a new cell after it, or delete it. Returns the notebook's cells, numbered from 1. A replaced code cell loses its old outputs.",
            "parameters": {"type": "object", "properties": {
                "path": {"type": "string", "description": "Workspace-relative path of the .ipynb file."},
                "cell": {"type": "string", "description": "Cell number from 1; with insert, 0 puts the new cell first."},
                "mode": {"type": "string", "enum": ["replace", "insert", "delete"]},
                "source": {"type": "string", "description": "The cell's complete new source (replace, insert)."},
                "cell_type": {"type": "string", "enum": ["code", "markdown"], "description": "For insert (default code); for replace, to change the type."}
            }, "required": ["path", "cell", "mode"]}}})
    })
}

/// nbformat's line list: every line keeps its "\n" but the last.
fn lines(source: &str) -> Value {
    Value::Array(source.split_inclusive('\n').map(|l| json!(l)).collect())
}

fn source_text(cell: &Value) -> String {
    match &cell["source"] {
        Value::Array(parts) => parts.iter().filter_map(Value::as_str).collect(),
        Value::String(text) => text.clone(),
        _ => String::new(),
    }
}

fn new_cell(kind: &str, source: &str, with_id: bool, id: &str) -> Value {
    // In nbformat's own (sorted) key order.
    let mut cell = Map::new();
    cell.insert("cell_type".into(), json!(kind));
    if kind == "code" {
        cell.insert("execution_count".into(), Value::Null);
    }
    if with_id {
        cell.insert("id".into(), json!(id));
    }
    cell.insert("metadata".into(), json!({}));
    if kind == "code" {
        cell.insert("outputs".into(), json!([]));
    }
    cell.insert("source".into(), lines(source));
    Value::Object(cell)
}

/// The cells as the model reads them: number, type and first line.
pub fn summary(notebook: &Value) -> Value {
    let cells = notebook["cells"].as_array().cloned().unwrap_or_default();
    let shown: Vec<String> = cells
        .iter()
        .take(LISTED_CELLS)
        .enumerate()
        .map(|(i, c)| {
            let first: String = source_text(c).lines().next().unwrap_or("").chars().take(FIRST_LINE_CHARS).collect();
            format!("{} {}: {}", i + 1, c["cell_type"].as_str().unwrap_or("?"), first)
        })
        .collect();
    json!({"cells": shown, "cell_count": cells.len()})
}

/// The notebook `text` with the edit applied, as nbformat writes it (1-space indent, sorted keys,
/// final newline). `id` is the new cell's id when the notebook's format has cell ids (4.5 and later).
pub fn edit(text: &str, cell: &str, mode: &str, source: Option<&str>, cell_type: Option<&str>, id: &str) -> Result<String, (&'static str, String)> {
    let mut notebook: Value = serde_json::from_str(text.trim_start_matches('\u{feff}')).map_err(|e| (Reason::NotANotebook.as_str(), e.to_string()))?;
    let with_id = notebook["nbformat"].as_u64() == Some(4) && notebook["nbformat_minor"].as_u64().is_some_and(|m| m >= 5);
    let Some(cells) = notebook.get_mut("cells").and_then(Value::as_array_mut) else {
        return Err((Reason::NotANotebook.as_str(), "No cells list: is this a Jupyter notebook?".into()));
    };
    let count = cells.len();
    let number: usize = cell.trim().parse().map_err(|_| (Reason::InvalidCell.as_str(), format!("cell is a number from 1 to {count}.")))?;
    let kind = match cell_type.map(str::trim).filter(|k| !k.is_empty()) {
        None => None,
        Some(k @ ("code" | "markdown")) => Some(k),
        Some(_) => return Err((Reason::InvalidCellType.as_str(), "cell_type is code or markdown.".into())),
    };
    let in_range = (1..=count).contains(&number);
    match mode {
        "replace" | "delete" if !in_range => return Err((Reason::CellOutOfRange.as_str(), format!("The notebook has {count} cells, numbered from 1."))),
        "insert" if number > count => return Err((Reason::CellOutOfRange.as_str(), format!("Insert after a cell from 0 to {count}."))),
        "replace" | "insert" if source.is_none() => return Err((Reason::SourceRequired.as_str(), "Give the cell's complete source.".into())),
        "replace" => {
            let at = &mut cells[number - 1];
            let current = at["cell_type"].as_str().unwrap_or("code").to_string();
            let target = kind.unwrap_or(current.as_str()).to_string();
            if target != current || target == "code" {
                // A changed type, or a code cell whose outputs no longer match its source.
                let keep_id = at.get("id").and_then(Value::as_str).map(str::to_string);
                *at = new_cell(&target, source.unwrap_or(""), with_id && keep_id.is_some(), keep_id.as_deref().unwrap_or(""));
            } else {
                at["source"] = lines(source.unwrap_or(""));
            }
        }
        "insert" => cells.insert(number, new_cell(kind.unwrap_or("code"), source.unwrap_or(""), with_id, id)),
        "delete" => {
            cells.remove(number - 1);
        }
        _ => return Err((Reason::InvalidMode.as_str(), "mode is replace, insert or delete.".into())),
    }
    let mut out = Vec::new();
    let formatter = serde_json::ser::PrettyFormatter::with_indent(b" ");
    let mut writer = serde_json::Serializer::with_formatter(&mut out, formatter);
    serde::Serialize::serialize(&notebook, &mut writer).map_err(|e| (Reason::NotANotebook.as_str(), e.to_string()))?;
    let mut text = String::from_utf8(out).unwrap_or_default();
    text.push('\n');
    Ok(text)
}

#[cfg(test)]
mod tests {
    use super::*;

    const NOTEBOOK: &str = r##"{"cells": [{"cell_type": "markdown", "id": "a1", "metadata": {}, "source": ["# Analisi\n", "dei dati"]},
        {"cell_type": "code", "execution_count": 3, "id": "b2", "metadata": {}, "outputs": [{"output_type": "stream", "name": "stdout", "text": ["6\n"]}], "source": ["print(1 + 5)"]}],
        "metadata": {"kernelspec": {"name": "python3"}}, "nbformat": 4, "nbformat_minor": 5}"##;

    fn parsed(text: &str) -> Value {
        serde_json::from_str(text).unwrap()
    }

    #[test]
    fn replace_keeps_the_id_and_drops_stale_outputs() {
        let out = parsed(&edit(NOTEBOOK, "2", "replace", Some("total = sum([1, 2])\nprint(total)"), None, "new").unwrap());
        let cell = &out["cells"][1];
        assert_eq!((cell["id"].clone(), cell["outputs"].clone(), cell["execution_count"].clone()), (json!("b2"), json!([]), Value::Null));
        assert_eq!(cell["source"], json!(["total = sum([1, 2])\n", "print(total)"]));
        let markdown = parsed(&edit(NOTEBOOK, "1", "replace", Some("# Titolo"), None, "x").unwrap());
        assert_eq!(markdown["cells"][0]["source"], json!(["# Titolo"]));
        assert_eq!(out["metadata"], json!({"kernelspec": {"name": "python3"}}), "the rest is kept");
    }

    #[test]
    fn insert_and_delete_by_number() {
        let first = parsed(&edit(NOTEBOOK, "0", "insert", Some("import csv"), None, "c3").unwrap());
        assert_eq!((first["cells"][0]["id"].clone(), first["cells"][0]["cell_type"].clone(), first["cells"].as_array().unwrap().len()), (json!("c3"), json!("code"), 3));
        let last = parsed(&edit(NOTEBOOK, "2", "insert", Some("## Fine"), Some("markdown"), "d4").unwrap());
        assert_eq!((last["cells"][2]["cell_type"].clone(), last["cells"][2].get("outputs").is_none()), (json!("markdown"), true));
        let deleted = parsed(&edit(NOTEBOOK, "1", "delete", None, None, "").unwrap());
        assert_eq!(deleted["cells"][0]["id"], json!("b2"));
        assert_eq!(summary(&deleted), json!({"cells": ["1 code: print(1 + 5)"], "cell_count": 1}));
    }

    #[test]
    fn bad_edits_are_refused_with_a_reason() {
        assert_eq!(edit(NOTEBOOK, "3", "replace", Some("x"), None, "").unwrap_err().0, "cell_out_of_range");
        assert_eq!(edit(NOTEBOOK, "3", "insert", Some("x"), None, "").unwrap_err().0, "cell_out_of_range");
        assert_eq!(edit(NOTEBOOK, "one", "delete", None, None, "").unwrap_err().0, "invalid_cell");
        assert_eq!(edit(NOTEBOOK, "1", "replace", None, None, "").unwrap_err().0, "source_required");
        assert_eq!(edit(NOTEBOOK, "1", "move", None, None, "").unwrap_err().0, "invalid_mode");
        assert_eq!(edit(NOTEBOOK, "1", "insert", Some("x"), Some("raw"), "").unwrap_err().0, "invalid_cell_type");
        assert_eq!(edit("print(1)", "1", "delete", None, None, "").unwrap_err().0, "not_a_notebook");
    }

    #[test]
    fn the_file_is_written_as_nbformat_does() {
        let text = edit(NOTEBOOK, "1", "replace", Some("# A"), None, "").unwrap();
        assert!(text.starts_with("{\n \"cells\": [\n  {\n   \"cell_type\": \"markdown\"") && text.ends_with("}\n"), "{text}");
        // An older notebook (no cell ids) gets none.
        let old = NOTEBOOK.replace("\"nbformat_minor\": 5", "\"nbformat_minor\": 2");
        assert!(parsed(&edit(&old, "0", "insert", Some("x"), None, "zz").unwrap())["cells"][0].get("id").is_none());
    }
}

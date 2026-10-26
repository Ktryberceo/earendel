//! Port of `developer_brief`: spec first (M1.8), a structured brief before any project code.
//!
//! The first step of a project job turns the person's request into a brief: goal, numbered
//! requirements, interfaces, constraints, acceptance checks and open questions. The original
//! request is never replaced: the developer and the reviewer read both, and the request stays
//! authoritative. The chat shows "Ecco cosa preparo: …". When an open question would change what
//! gets built and has no reasonable default, the job asks before writing code; every other gap
//! gets a stated default.
//!
//! One local-model call with structured output, on the job's model. If it fails or times out the
//! job continues from the request alone: the brief helps, it never blocks.

use std::sync::OnceLock;

use earendel_core::developer_context::pyobj;
use earendel_core::py::truthy;
use pycompat::json::Dumps;
use pycompat::text;
use serde_json::{json, Map, Value};

use crate::developer_review_v2::{handle, pyv, Chat, ChatCall, PyChat, PyFail};

/// Medium writes about 8-10 tokens/s (LEARNINGS 2026-10-16); a full brief is a few hundred
/// tokens, so 4 minutes is ample and still small next to a 20-40 minute project.
pub const BRIEF_LIMIT_S: i64 = 240;
pub const BRIEF_TOKENS: i64 = 3000;
pub const MAX_ITEMS: usize = 30;

pub const BRIEF_INSTRUCTION: &str = include_str!("../texts/brief_instruction.txt");

pub fn brief_schema() -> &'static Value {
    static CELL: OnceLock<Value> = OnceLock::new();
    CELL.get_or_init(|| serde_json::from_str(include_str!("../texts/brief_schema.json")).expect("embedded schema"))
}

/// `ENVIRONMENT`: defaults shown to the user must be buildable here.
pub const ENVIRONMENT: [(&str, &str); 3] = [
    ("rust", include_str!("../texts/brief_environment_rust.txt")),
    ("python", include_str!("../texts/brief_environment_python.txt")),
    ("node", include_str!("../texts/brief_environment_node.txt")),
];

const ITALIAN: [&str; 23] = [
    "che", "il", "la", "di", "per", "con", "una", "un", "mi", "non", "voglio", "deve", "gli", "dei", "delle", "nella",
    "sono", "fammi", "scrivi", "serve", "cartella", "quando", "anche",
];
const ENGLISH: [&str; 20] = [
    "the", "and", "with", "that", "for", "should", "must", "write", "want", "need", "from", "each", "when", "into",
    "which", "file", "make", "build", "this", "every",
];

/// The language the person wrote in (2026-10-20: Heavy answered Italian requests in English
/// although the prompt said "the language of the request"; naming it is followed far better).
pub fn request_language(text: &Value) -> Option<&'static str> {
    let lowered = text::lower(&pyv::fstr(text));
    let words: Vec<&str> = pycompat::pyre!(r"[a-zàèéìòù]+").finditer(&lowered).iter().map(|m| m.as_str()).collect();
    let scores = [
        ("Italian", words.iter().filter(|w| ITALIAN.contains(w)).count()),
        ("English", words.iter().filter(|w| ENGLISH.contains(w)).count()),
    ];
    // max() keeps the first of equal scores, as Python's max does.
    let (best, top) = scores.iter().fold(scores[0], |best, &item| if item.1 > best.1 { item } else { best });
    let low = scores.iter().map(|s| s.1).min().unwrap_or(0);
    // scores[best] > 1.5 * min(...), in integers.
    if top >= 3 && 2 * top > 3 * low {
        Some(best)
    } else {
        None
    }
}

/// `brief_messages(request, runtime, files)`, reading `EARENDEL_BRIEF_LANGUAGE` from the
/// environment, which lets the bench compare another language than English.
pub fn brief_messages(request: &Value, runtime: &Value, files: &Value) -> Result<Value, PyFail> {
    let written = std::env::var("EARENDEL_BRIEF_LANGUAGE").ok();
    brief_messages_with(request, runtime, files, written.as_deref())
}

/// files: [(path, first lines)] of the files attached to the request (M1.13), or None.
/// `written`: the value of `EARENDEL_BRIEF_LANGUAGE`.
pub fn brief_messages_with(request: &Value, runtime: &Value, files: &Value, written: Option<&str>) -> Result<Value, PyFail> {
    // Defaults shown to the user must be buildable here (2026-10-20: a brief promised egui).
    let mut environment = match runtime.as_str() {
        Some(name) => ENVIRONMENT.iter().find(|(k, _)| *k == name).map(|(_, v)| v.to_string()).unwrap_or_default(),
        None => String::new(),
    };
    let language = request_language(request);
    // The brief guides the work in English, whatever the person's language: on Italian requests it passed
    // 2 of 3 comparable bench pairs where the Italian brief passed none, and did not invent a rule the
    // Italian one did (2026-10-25). What the person reads (summary, questions) stays in their language.
    // EARENDEL_BRIEF_LANGUAGE lets the bench compare another language.
    let written = written.filter(|w| !w.is_empty()).unwrap_or("English");
    match language {
        Some(language) if written == language => {
            environment += &format!(" The person writes in {language}: write every field of the brief in {language}.");
        }
        _ => {
            let language = language.unwrap_or("the language of the request");
            environment += &format!(
                " The person writes in {language}: write the brief in {written}, except the summary and the open \
                 questions (question and default) in {language}: those are shown to the person."
            );
        }
    }
    let mut attached = String::new();
    if truthy(files) {
        let mut entries = Vec::new();
        for item in pyv::iter(files)? {
            let parts = pyv::iter(&item)?;
            if parts.len() != 2 {
                return Err(PyFail::raise("ValueError", unpack_message(parts.len())));
            }
            entries.push(format!("{}, first lines:\n{}", pyv::fstr(&parts[0]), pyv::fstr(&parts[1])));
        }
        attached = "\n<attached_files note=\"The user's real files; the program reads them.\">\n".to_string()
            + &entries.join("\n")
            + "\n</attached_files>";
    }
    let mut user = format!("<request>\n{}\n</request>\n<runtime>{}</runtime>", pyv::fstr(request), pyv::fstr(runtime));
    if !environment.is_empty() {
        user += &format!("\n<environment>{environment} Every default you choose must fit this environment.</environment>");
    }
    user += &attached;
    Ok(json!([{"role": "system", "content": BRIEF_INSTRUCTION}, {"role": "user", "content": user}]))
}

fn unpack_message(n: usize) -> String {
    if n > 2 {
        "too many values to unpack (expected 2)".into()
    } else {
        format!("not enough values to unpack (expected 2, got {n})")
    }
}

fn invalid() -> PyFail {
    PyFail::raise("ValueError", "invalid_brief")
}

/// `text(item, limit)`: the stripped, cut string, or None for a non-string.
fn clean(item: &Value, limit: usize) -> Value {
    match item.as_str() {
        Some(s) => Value::String(text::head(text::strip(s), limit).to_string()),
        None => match pyobj::py_str(item) {
            // A str with lone surrogates (bridge only): strip and cut code points.
            Some(s) => {
                let units = s.units();
                let is_space = |u: &u32| char::from_u32(*u).is_some_and(text::is_space);
                let start = units.iter().position(|u| !is_space(u)).unwrap_or(units.len());
                let end = units.iter().rposition(|u| !is_space(u)).map(|i| i + 1).unwrap_or(start);
                let cut: Vec<u32> = units[start..end].iter().take(limit).copied().collect();
                pyobj::units_value(cut)
            }
            None => Value::Null,
        },
    }
}

/// A complete brief with clean strings, or ValueError('invalid_brief').
pub fn validate(value: &Value) -> Result<Value, PyFail> {
    if !pyobj::is_dict(value) {
        return Err(invalid());
    }
    let get = |key: &str| -> Value { pyv::get_or_null(value, key).cloned().unwrap_or(Value::Null) };
    let mut brief = Map::new();
    brief.insert("goal".into(), clean(&get("goal"), 400));
    let summary = clean(&get("summary"), 600);
    if truthy(&summary) {
        brief.insert("summary".into(), summary);
    }
    for (key, limit) in [("requirements", MAX_ITEMS), ("interfaces", 12), ("constraints", 12), ("acceptance", 12)] {
        let Value::Array(items) = get(key) else { return Err(invalid()) };
        let kept: Vec<Value> = items.iter().take(limit).map(|item| clean(item, 400)).filter(truthy).collect();
        brief.insert(key.into(), Value::Array(kept));
    }
    let Value::Array(questions) = get("open_questions") else { return Err(invalid()) };
    let mut asked = Vec::new();
    for q in questions.iter().take(5) {
        if !pyobj::is_dict(q) {
            continue;
        }
        let field = |key: &str| pyv::get_or_null(q, key).cloned().unwrap_or(Value::Null);
        let question = clean(&field("question"), 300);
        if !truthy(&question) {
            continue;
        }
        let default = clean(&field("default"), 300);
        asked.push(json!({
            "question": question,
            "changes_result": field("changes_result") == Value::Bool(true),
            "default": if truthy(&default) { default } else { json!("") },
        }));
    }
    brief.insert("open_questions".into(), Value::Array(asked));
    if !truthy(&brief["goal"]) || !truthy(&brief["requirements"]) {
        return Err(invalid());
    }
    Ok(Value::Object(brief))
}

/// (brief, metrics); raises ValueError('invalid_brief') or the transport's error.
pub async fn make_brief(model: &Value, request: &Value, runtime: &Value, timeout: &Value, chat: &dyn Chat, files: &Value, written: Option<&str>) -> Result<(Value, Value), PyFail> {
    let call = ChatCall {
        timeout: timeout.clone(),
        timeout_keyword: false,
        port: None,
        format_schema: brief_schema().clone(),
        think: None,
        num_predict: json!(BRIEF_TOKENS),
    };
    let messages = brief_messages_with(request, runtime, files, written)?;
    let (reply, metrics) = chat.chat(model, messages, json!([]), call).await?;
    let content = pyv::get_or_null(&reply, "content")?;
    let content = if truthy(content) { content.clone() } else { json!("") };
    let value = match pyobj::loads(&content, &pyobj::Loads::default()) {
        Ok(value) => value,
        Err(error) if PyFail::from(error.clone()).is("ValueError") => return Err(invalid()),
        Err(error) => return Err(error.into()),
    };
    Ok((validate(&value)?, metrics))
}

fn questions(brief: &Value) -> Result<Vec<Value>, PyFail> {
    match pyv::get(brief, "open_questions")? {
        Some(v) => pyv::iter(v),
        None => Ok(Vec::new()),
    }
}

pub fn blocking_questions(brief: &Value) -> Result<Vec<Value>, PyFail> {
    let brief = if truthy(brief) { brief.clone() } else { json!({}) };
    let mut out = Vec::new();
    for q in questions(&brief)? {
        if truthy(pyv::get_or_null(&q, "changes_result")?) {
            out.push(q);
        }
    }
    Ok(out)
}

fn concat(prefix: &str, value: &Value) -> Result<String, PyFail> {
    let s = value.as_str().ok_or_else(|| {
        PyFail::raise("TypeError", format!("can only concatenate str (not \"{}\") to str", pyv::type_name(value)))
    })?;
    Ok(format!("{prefix}{s}"))
}

/// The chat line: "Ecco cosa preparo: …" with the goal and the numbered requirements.
pub fn understood(brief: &Value, limit: i128) -> Result<String, PyFail> {
    let mut lines;
    if truthy(pyv::get_or_null(brief, "summary")?) {
        lines = vec![concat("Ecco cosa preparo: ", pyv::idx(brief, "summary")?)?];
    } else {
        lines = vec![concat("Ecco cosa preparo: ", pyv::idx(brief, "goal")?)?];
        let requirements = pyv::idx(brief, "requirements")?;
        for (i, item) in pyv::head_items(requirements, limit)?.iter().enumerate() {
            lines.push(format!("{}. {}", i + 1, pyv::fstr(item)));
        }
        let total = pyv::len(requirements)? as i128;
        if total > limit {
            lines.push(format!("… e altri {} requisiti.", total - limit));
        }
    }
    let mut assumed = Vec::new();
    for q in questions(brief)? {
        if !truthy(pyv::get_or_null(&q, "changes_result")?) && truthy(pyv::get_or_null(&q, "default")?) {
            assumed.push(q);
        }
    }
    if !assumed.is_empty() {
        let mut defaults = Vec::new();
        for (i, q) in assumed.iter().enumerate() {
            let d = pyv::idx(q, "default")?;
            defaults.push(
                d.as_str()
                    .ok_or_else(|| PyFail::raise("TypeError", format!("sequence item {i}: expected str instance, {} found", pyv::type_name(d))))?
                    .to_string(),
            );
        }
        lines.push(format!("Dove non l’hai detto, scelgo: {}.", defaults.join("; ")));
    }
    Ok(lines.join("\n"))
}

pub fn questions_text(brief: &Value) -> Result<String, PyFail> {
    let asked = blocking_questions(brief)?;
    let mut lines = vec![understood(brief, 10)?, String::new(), "Prima di scrivere il codice mi serve sapere:".to_string()];
    for (i, q) in asked.iter().enumerate() {
        let mut line = format!("{}. {}", i + 1, pyv::fstr(pyv::idx(q, "question")?));
        let default = pyv::get_or_null(q, "default")?;
        if truthy(default) {
            line += &format!(" (altrimenti: {})", pyv::fstr(pyv::idx(q, "default")?));
        }
        lines.push(line);
    }
    lines.push("Rispondi qui e riprendo da questa richiesta.".to_string());
    Ok(lines.join("\n"))
}

/// The brief as the developer and the reviewer read it, after the original request.
pub fn render_for_model(brief: &Value) -> Result<String, PyFail> {
    let mut out = Map::new();
    for key in ["goal", "requirements", "interfaces", "constraints", "acceptance"] {
        out.insert(key.into(), pyv::idx(brief, key)?.clone());
    }
    let mut defaults = Vec::new();
    let list = match pyv::get(brief, "open_questions")? {
        Some(v) => pyv::iter(v)?,
        None => Vec::new(),
    };
    for q in list {
        if truthy(pyv::get_or_null(&q, "default")?) {
            defaults.push(pyv::idx(&q, "default")?.clone());
        }
    }
    out.insert("assumed_defaults".into(), Value::Array(defaults));
    Ok(Dumps::new().ascii(false).indent(1).dumps(&pyv::json_ready(&Value::Object(out))))
}

fn reply(result: Result<Value, PyFail>) -> Result<Value, String> {
    Ok(result.unwrap_or_else(PyFail::into_reply))
}

fn constants() -> Value {
    json!({
        "BRIEF_LIMIT_S": BRIEF_LIMIT_S, "BRIEF_TOKENS": BRIEF_TOKENS, "MAX_ITEMS": MAX_ITEMS,
        "BRIEF_INSTRUCTION": BRIEF_INSTRUCTION, "BRIEF_SCHEMA": brief_schema(),
        "ENVIRONMENT": Value::Object(ENVIRONMENT.iter().map(|(k, v)| (k.to_string(), json!(v))).collect()),
        "_WORDS": {"Italian": ITALIAN, "English": ENGLISH},
    })
}

pub fn bridge(function: &str, p: &Value, _state: &Value) -> Result<Value, String> {
    match function {
        "constants" => Ok(constants()),
        "request_language" => Ok(json!(request_language(&p["text"]))),
        "brief_messages" => reply(brief_messages_with(&p["request"], &p["runtime"], &p["files"], p["_brief_language"].as_str())),
        "validate" => reply(validate(&p["value"])),
        "make_brief" => {
            let chat = PyChat { obj: handle(p, "chat")?, schema: Some(p["_schema"].clone()) };
            reply(crate::bridge::block_on(async {
                let (brief, metrics) =
                    make_brief(&p["model"], &p["request"], &p["runtime"], &p["timeout"], &chat, &p["files"], p["_brief_language"].as_str()).await?;
                Ok(json!([brief, metrics]))
            }))
        }
        "blocking_questions" => reply(blocking_questions(&p["brief"]).map(Value::Array)),
        "understood" => reply((|| {
            let limit = pyobj::int_i128(&p["limit"]).ok_or_else(|| PyFail::raise("TypeError", "limit must be an int"))?;
            understood(&p["brief"], limit).map(Value::String)
        })()),
        "questions_text" => reply(questions_text(&p["brief"]).map(Value::String)),
        "render_for_model" => reply(render_for_model(&p["brief"]).map(Value::String)),
        _ => Err(format!("developer_brief.{function} is not ported")),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn brief() -> Value {
        json!({"goal": "Uno strumento che conta i colori.", "requirements": ["Legge lo schermo due volte al secondo.",
            "Mostra il conteggio in una finestra."], "interfaces": ["finestra"], "constraints": ["offline"],
            "acceptance": ["Su quattro colori mostra 4."], "open_questions": [
                {"question": "Che tema?", "changes_result": false, "default": "tema scuro"}]})
    }

    #[test]
    fn test_validation_keeps_complete_briefs_and_rejects_empty_ones() {
        assert_eq!(validate(&brief()).unwrap()["requirements"], brief()["requirements"]);
        let mut cleaned = brief();
        cleaned["open_questions"] = json!([{"question": " Q? ", "changes_result": "yes"}, "x"]);
        assert_eq!(validate(&cleaned).unwrap()["open_questions"], json!([{"question": "Q?", "changes_result": false, "default": ""}]));
        let mut bad = brief();
        bad["acceptance"] = json!("x");
        assert!(validate(&bad).is_err());
        assert!(validate(&Value::Null).is_err());
    }

    #[test]
    fn test_chat_texts_show_the_understanding_and_ask_only_blocking_questions() {
        let text = understood(&brief(), 10).unwrap();
        assert!(text.starts_with("Ecco cosa preparo: Uno strumento che conta i colori."));
        assert!(text.contains("tema scuro"));
        assert!(blocking_questions(&brief()).unwrap().is_empty());
    }

    #[test]
    fn test_italian_is_named() {
        let text = json!("Mi fai uno script Python che prende una cartella di foto e le rinomina con la data?");
        assert_eq!(request_language(&text), Some("Italian"));
        assert_eq!(request_language(&json!("ok")), None);
        let messages = brief_messages_with(&text, &json!("python"), &Value::Null, None).unwrap();
        let content = messages[1]["content"].as_str().unwrap();
        assert!(content.contains("The person writes in Italian"));
        assert!(content.contains("write the brief in English"));
        assert!(content.contains("the summary and the open questions (question and default) in Italian"));
        let messages = brief_messages_with(&text, &json!("python"), &Value::Null, Some("Italian")).unwrap();
        assert!(messages[1]["content"].as_str().unwrap().contains("write every field of the brief in Italian"));
    }

    #[test]
    fn test_the_chat_shows_the_summary_in_the_persons_language() {
        let brief = validate(&json!({"goal": "Rename photos by date.", "summary": "Rinomino le foto con la data.",
            "requirements": ["Read EXIF dates."], "interfaces": [], "constraints": [], "acceptance": [], "open_questions": []}))
        .unwrap();
        let shown = understood(&brief, 10).unwrap();
        assert!(shown.contains("Rinomino le foto con la data."));
        assert!(!shown.contains("Read EXIF dates."));
        let without = validate(&json!({"goal": "G", "requirements": ["R"], "interfaces": [], "constraints": [],
            "acceptance": [], "open_questions": []}))
        .unwrap();
        assert!(understood(&without, 10).unwrap().contains("1. R"));
    }

    #[test]
    fn test_technical_choices_are_never_asked() {
        assert!(BRIEF_INSTRUCTION.contains("never\n  about how to build it"));
    }
}
